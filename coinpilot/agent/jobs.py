# -*- coding: utf-8 -*-
"""代理作业执行：设备槽位、子进程、日志暂存和控制面续传。"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..runtime.state import DeviceLockError, device_lock, safe_name

log = logging.getLogger(__name__)

_MAIN_PATH = Path(__file__).resolve().parents[2] / "main.py"
_RESULT_STATUSES = ("succeeded", "failed", "cancelled")
_LEASE_LOST_CODES = {
    "lease_mismatch", "invalid_transition", "lease_expired", "not_found",
    "lease_unavailable",
}
_PERMANENT_RESULT_ERRORS = {
    "lease_mismatch", "invalid_transition", "not_found", "stale_attempt",
}
_PERMANENT_ATTACHMENT_ERRORS = {
    "lease_mismatch", "invalid_transition", "not_found",
    "stale_attempt", "bad_attachment", "attachment_store_unavailable",
}
_MAX_ATTACHMENTS_PER_ATTEMPT = 50
_MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024
_ATTACHMENT_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".xml": "application/xml",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
}


def _snapshot_files(root: Path | None) -> dict[str, tuple[int, int]]:
    if root is None:
        return {}
    result: dict[str, tuple[int, int]] = {}
    try:
        if not root.exists():
            return result
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
                rel = path.relative_to(root).as_posix()
            except OSError:
                continue
            result[rel] = (stat.st_size, stat.st_mtime_ns)
    except OSError:
        return result
    return result


def _attachment_content_type(name: str) -> str:
    suffix = Path(name).suffix.lower()
    return _ATTACHMENT_CONTENT_TYPES.get(suffix, "application/octet-stream")


class JobStartError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def _path_key(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{safe_name(value, 64)}_{digest}"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class JobSpec:
    job_id: str
    attempt_id: str
    device_id: str
    device_address: str
    resume: str
    definition: dict[str, Any]
    lease_token: int | None = None


def parse_job_start(payload: dict[str, Any]) -> JobSpec:
    if not isinstance(payload, dict):
        raise JobStartError("invalid_job", "作业描述必须是对象")
    job_id = payload.get("job_id")
    attempt_id = payload.get("attempt_id")
    resume = payload.get("resume", "continue")
    device = payload.get("device")
    if not isinstance(job_id, str) or not job_id.strip():
        raise JobStartError("invalid_job", "job_id 不能为空")
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise JobStartError("invalid_job", "attempt_id 不能为空")
    if resume not in ("continue", "fresh"):
        raise JobStartError("invalid_job", "resume 只能是 continue 或 fresh")
    lease_token = payload.get("lease_token")
    if lease_token is not None:
        if (isinstance(lease_token, bool)
                or not isinstance(lease_token, int) or lease_token < 1):
            raise JobStartError("invalid_job", "lease_token 必须是正整数")
    if not isinstance(device, dict):
        raise JobStartError("invalid_job", "device 必须是对象")
    device_id = device.get("id")
    device_address = device.get("address")
    if not isinstance(device_id, str) or not device_id.strip():
        raise JobStartError("invalid_job", "device.id 不能为空")
    if (not isinstance(device_address, str)
            or not device_address.strip()):
        raise JobStartError("invalid_job", "device.address 不能为空")
    has_tasks = "tasks" in payload
    has_plan = "plan" in payload
    if has_tasks == has_plan:
        raise JobStartError("invalid_job", "必须且只能提供 tasks 或 plan 之一")
    if has_tasks:
        tasks = payload["tasks"]
        if not isinstance(tasks, list) or not tasks:
            raise JobStartError("invalid_job", "tasks 必须是非空数组")
        definition = {"tasks": tasks}
    else:
        plan = payload["plan"]
        if not isinstance(plan, dict):
            raise JobStartError("invalid_job", "plan 必须是对象")
        definition = {"plan": plan}
    return JobSpec(job_id=job_id.strip(), attempt_id=attempt_id.strip(),
                   device_id=device_id.strip(),
                   device_address=device_address.strip(),
                   resume=resume, definition=definition,
                   lease_token=lease_token)


class AgentLogSpool:
    """有上限的本地日志暂存；按序号续传，超出容量记录缺口。"""

    def __init__(self, path: str | Path, *, max_lines: int, max_bytes: int):
        self.path = Path(path)
        self.max_lines = int(max_lines)
        self.max_bytes = int(max_bytes)
        self._lock = threading.Lock()
        self._stream = open(self.path, "x", encoding="utf-8")
        self._lines: dict[int, dict[str, Any]] = {}
        self._gaps: list[tuple[int, int]] = []
        self._next_seq = 1
        self._acked_seq = 0
        self._stored_lines = 0
        self._stored_bytes = 0

    @property
    def next_seq(self) -> int:
        with self._lock:
            return self._next_seq

    @property
    def acked_seq(self) -> int:
        with self._lock:
            return self._acked_seq

    def append(self, text: str, stream: str = "output") -> int:
        with self._lock:
            seq = self._next_seq
            self._next_seq += 1
            record = {"seq": seq, "ts": _now_iso(),
                      "stream": stream, "text": text}
            line = json.dumps(record, ensure_ascii=False,
                              separators=(",", ":")) + "\n"
            size = len(line.encode("utf-8"))
            if (self._stored_lines >= self.max_lines
                    or self._stored_bytes + size > self.max_bytes):
                self._add_gap(seq)
                return seq
            try:
                self._stream.write(line)
                self._stream.flush()
            except OSError:
                self._add_gap(seq)
                return seq
            self._lines[seq] = record
            self._stored_lines += 1
            self._stored_bytes += size
            return seq

    def _add_gap(self, seq: int) -> None:
        if self._gaps and self._gaps[-1][1] + 1 == seq:
            self._gaps[-1] = (self._gaps[-1][0], seq)
        else:
            self._gaps.append((seq, seq))

    def pending_chunk(self, max_lines: int, max_bytes: int
                      ) -> dict[str, Any] | None:
        with self._lock:
            desired = self._acked_seq + 1
            entries: list[dict[str, Any]] = []
            gaps: list[dict[str, int]] = []
            used = 0
            while True:
                if entries and (len(entries) >= max_lines
                                or used >= max_bytes):
                    break
                gap = next((item for item in self._gaps
                            if item[1] >= desired), None)
                if gap is not None and gap[0] <= desired <= gap[1]:
                    gaps.append({"from": desired, "to": gap[1]})
                    desired = gap[1] + 1
                    continue
                record = self._lines.get(desired)
                if record is None:
                    break
                size = len(record["text"].encode("utf-8"))
                if entries and used + size > max_bytes:
                    break
                entries.append(dict(record))
                used += size
                desired += 1
            end_seq = desired - 1
            if end_seq <= self._acked_seq:
                return None
            return {
                "start_seq": self._acked_seq + 1,
                "end_seq": end_seq,
                "entries": entries,
                "gaps": gaps,
            }

    def mark_acked(self, seq: int) -> None:
        with self._lock:
            target = min(int(seq), self._next_seq - 1)
            if target <= self._acked_seq:
                return
            self._acked_seq = target
            for key in [key for key in self._lines if key <= target]:
                self._lines.pop(key, None)
            remaining: list[tuple[int, int]] = []
            for start, end in self._gaps:
                if end <= target:
                    continue
                remaining.append((max(start, target + 1), end))
            self._gaps = remaining

    def has_pending(self) -> bool:
        with self._lock:
            return self._next_seq - 1 > self._acked_seq

    def close(self) -> None:
        with self._lock:
            if not self._stream.closed:
                self._stream.close()


class JobExecution:
    def __init__(self, manager: "AgentJobManager", spec: JobSpec,
                 run_dir: Path, job_path: Path, command: list[str],
                 spool: AgentLogSpool, incident_dir: Path | None = None,
                 incident_baseline: dict[str, tuple[int, int]] | None = None):
        self.manager = manager
        self.spec = spec
        self.run_dir = run_dir
        self.job_path = job_path
        self.command = command
        self.spool = spool
        self.incident_dir = incident_dir
        self.incident_baseline = dict(incident_baseline or {})
        self.process: subprocess.Popen | None = None
        self._wake = threading.Event()
        self._abort = threading.Event()
        self._lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None
        self._monitor_thread: threading.Thread | None = None
        self._renew_thread: threading.Thread | None = None
        self._lease_lost = threading.Event()
        self.cancel_requested = False
        self.cancel_reason = ""
        self._cancel_deadline: float | None = None
        self._shutdown_flag = False
        self.done = threading.Event()
        self.outcome: str | None = None
        self.start_info: dict[str, Any] = {}
        self._events_offset = 0

    # ------------------------------------------------------------ 启动
    def spawn(self, env: dict[str, str]) -> subprocess.Popen:
        kwargs: dict[str, Any] = {
            "cwd": str(self.run_dir),
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "posix":
            kwargs["start_new_session"] = True
        else:
            kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self.process = subprocess.Popen(self.command, **kwargs)
        return self.process

    def start_threads(self) -> None:
        self._reader_thread = threading.Thread(
            target=self._read_output, name="job-output", daemon=True)
        self._monitor_thread = threading.Thread(
            target=self._monitor, name="job-monitor", daemon=True)
        self._reader_thread.start()
        self._monitor_thread.start()
        if self.spec.lease_token is not None:
            # 续租独立成线程：日志上传/步骤上报等待控制面响应（最长
            # request_timeout）时不能拖延续租，否则一次 I/O 抖动就会让
            # 租约过期、作业被判结果未知。
            self._renew_thread = threading.Thread(
                target=self._renew_loop, name="job-renew", daemon=True)
            self._renew_thread.start()

    def _read_output(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            return
        try:
            while True:
                raw = process.stdout.readline()
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                self.spool.append(text)
                self._wake.set()
        finally:
            try:
                process.stdout.close()
            except OSError:
                pass

    # ------------------------------------------------------------ 取消和停止
    def request_cancel(self, reason: str = "") -> None:
        with self._lock:
            if self.cancel_requested or self.process is None:
                return
            if self.process.poll() is not None:
                return
            self.cancel_requested = True
            self.cancel_reason = reason
            self._cancel_deadline = (
                time.monotonic() + self.manager.config.cancel_grace_seconds)
        self._signal_graceful()
        self._wake.set()

    def _signal_graceful(self) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            else:
                if hasattr(signal, "CTRL_BREAK_EVENT"):
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    process.terminate()
        except Exception:
            try:
                process.terminate()
            except Exception:
                pass

    def _kill_tree(self) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            else:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True, timeout=5, check=False)
        except Exception:
            pass
        try:
            if process.poll() is None:
                process.kill()
        except Exception:
            pass

    def shutdown(self, grace: float = 2.0) -> None:
        with self._lock:
            self._shutdown_flag = True
            if (self.process is not None
                    and self.process.poll() is None
                    and not self.cancel_requested):
                self.cancel_requested = True
                self.cancel_reason = "代理停止"
                self._cancel_deadline = time.monotonic() + grace
        if self.cancel_requested:
            self._signal_graceful()
        self._wake.set()
        if not self.done.wait(grace):
            self._abort.set()
            self._kill_tree()
            self._wake.set()
            self.done.wait(2.0)

    # ------------------------------------------------------------ 步骤进度
    def _drain_progress(self) -> None:
        """增量读取 run-events.jsonl，把 step 事件边跑边上报控制面。"""
        client = self.manager.client
        if not client.connected:
            return
        path = self.run_dir / "run-events.jsonl"
        try:
            with open(path, "rb") as stream:
                stream.seek(self._events_offset)
                data = stream.read()
        except OSError:
            return
        if not data:
            return
        last_newline = data.rfind(b"\n")
        if last_newline < 0:
            return
        chunk = data[:last_newline + 1]
        events: list[dict[str, Any]] = []
        for line in chunk.decode("utf-8", errors="replace").splitlines():
            text = line.strip()
            if not text:
                continue
            try:
                event = json.loads(text)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("event") not in ("step_started", "step_finished"):
                continue
            events.append(event)
        if not events:
            self._events_offset += len(chunk)
            return
        payload = {
            "attempt_id": self.spec.attempt_id,
            "lease_token": self.spec.lease_token,
            "events": events,
        }
        try:
            client.send_job_progress(payload)
        except Exception as e:
            log.debug("步骤进度上传中断，稍后重试: %s", e)
            return
        self._events_offset += len(chunk)

    # ------------------------------------------------------------ 日志和结果
    def _drain_logs(self) -> bool:
        client = self.manager.client
        if not client.connected:
            return not self.spool.has_pending()
        while client.connected:
            chunk = self.spool.pending_chunk(
                self.manager.config.log_chunk_lines,
                max(1024, self.manager.config.log_spool_max_bytes // 8))
            if chunk is None:
                return True
            payload = {"attempt_id": self.spec.attempt_id, **chunk}
            try:
                ack = client.send_log_chunk(payload)
            except Exception as e:
                log.debug("日志上传中断，保留暂存待续传: %s", e)
                return False
            acked = ack.get("acked_seq")
            if isinstance(acked, bool) or not isinstance(acked, int):
                return False
            self.spool.mark_acked(acked)
        return not self.spool.has_pending()

    # ------------------------------------------------------------ 失败附件
    def _collect_attachments(self) -> list[dict[str, Any]]:
        if self.incident_dir is None:
            return []
        current = _snapshot_files(self.incident_dir)
        entries: list[dict[str, Any]] = []
        skipped_large = 0
        for rel in sorted(current):
            size, mtime = current[rel]
            if self.incident_baseline.get(rel) == (size, mtime):
                continue
            if size > _MAX_ATTACHMENT_BYTES:
                skipped_large += 1
                continue
            parts = rel.split("/")
            if len(parts) < 2:
                incident_id = "_incident"
                relative_path = rel
            else:
                incident_id = parts[0]
                relative_path = "/".join(parts[1:])
            if len(entries) >= _MAX_ATTACHMENTS_PER_ATTEMPT:
                log.warning("失败附件数量超过上限 %d，其余不上传",
                            _MAX_ATTACHMENTS_PER_ATTEMPT)
                break
            entries.append({
                "incident_id": incident_id,
                "relative_path": relative_path,
                "file_name": Path(relative_path).name,
                "content_type": _attachment_content_type(relative_path),
                "path": self.incident_dir / rel,
            })
        if skipped_large:
            log.warning("跳过 %d 个超过单文件上限的失败附件", skipped_large)
        return entries

    def _cleanup_uploaded(self, paths: list[Path]) -> None:
        root = self.incident_dir
        if root is None:
            return
        stop_at = root.parent
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
            parent = path.parent
            while parent != stop_at and parent != root.parent:
                try:
                    parent.rmdir()
                except OSError:
                    break
                if parent == root:
                    break
                parent = parent.parent

    def _upload_attachments(self) -> None:
        pending = self._collect_attachments()
        if not pending:
            return
        client = self.manager.client
        uploaded: list[Path] = []
        while pending and not self._abort.is_set():
            entry = pending[0]
            if not client.connected:
                self._abort.wait(self.manager.config.log_flush_interval)
                continue
            try:
                data = entry["path"].read_bytes()
            except OSError as e:
                log.warning("读取失败附件失败，跳过 %s: %s",
                            entry["relative_path"], e)
                pending.pop(0)
                continue
            if len(data) > _MAX_ATTACHMENT_BYTES:
                log.warning("失败附件过大，跳过 %s", entry["relative_path"])
                pending.pop(0)
                continue
            payload = {
                "attempt_id": self.spec.attempt_id,
                "incident_id": entry["incident_id"],
                "relative_path": entry["relative_path"],
                "file_name": entry["file_name"],
                "content_type": entry["content_type"],
                "content_base64": base64.b64encode(data).decode("ascii"),
            }
            try:
                ack = client.send_attachment(payload)
                if not ack.get("accepted"):
                    raise RuntimeError("控制面未确认附件")
            except Exception as e:
                if getattr(e, "code", None) in _PERMANENT_ATTACHMENT_ERRORS:
                    log.warning("控制面拒绝失败附件，跳过 %s: %s",
                                entry["relative_path"], e)
                    pending.pop(0)
                    continue
                log.debug("附件上传中断，保留现场待重试: %s", e)
                self._abort.wait(self.manager.config.log_flush_interval)
                continue
            pending.pop(0)
            uploaded.append(entry["path"])
        self._cleanup_uploaded(uploaded)

    def _read_result(self) -> tuple[str, dict[str, Any] | None, str]:
        path = self.run_dir / "result.json"
        if not path.exists():
            return "unknown", None, "结果文件缺失"
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            return "unknown", None, f"结果文件无法解析: {e}"
        if not isinstance(result, dict):
            return "unknown", None, "结果文件格式错误"
        status = result.get("status")
        if status not in _RESULT_STATUSES:
            return "unknown", result, f"结果状态无效: {status!r}"
        return status, result, str(result.get("error") or "")

    def _read_events(self) -> list[dict[str, Any]]:
        path = self.run_dir / "run-events.jsonl"
        if not path.exists():
            return []
        events: list[dict[str, Any]] = []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict):
                events.append(event)
        return events

    def _send_result(self, payload: dict[str, Any]) -> bool:
        client = self.manager.client
        while not self._abort.is_set():
            if client.connected:
                try:
                    client.send_job_result(payload)
                    return True
                except Exception as e:
                    if getattr(e, "code", None) in _PERMANENT_RESULT_ERRORS:
                        log.warning("控制面拒绝该结果，停止重试: %s", e)
                        return False
                    log.debug("结果上传中断，等待重试: %s", e)
            self._abort.wait(self.manager.config.log_flush_interval)
        return False

    # ------------------------------------------------------------ 续租线程
    def _renew_loop(self) -> None:
        """独立续租：与日志/进度上传解耦，避免上传等待拖垮租约。"""
        interval = max(0.05, float(self.manager.config.lease_renew_interval))
        retry_delay = min(interval, 2.0)
        next_due = time.monotonic() + interval
        while not self.done.is_set() and not self._lease_lost.is_set():
            process = self.process
            if process is None or process.poll() is not None:
                break
            now = time.monotonic()
            if now >= next_due:
                if self._renew_once():
                    next_due = now + interval
                else:
                    next_due = now + retry_delay
            self.done.wait(min(0.2, interval))

    def _renew_once(self) -> bool:
        try:
            self.manager.client.renew_attempt(
                self.spec.attempt_id, self.spec.lease_token)
            return True
        except Exception as e:
            if getattr(e, "code", None) in _LEASE_LOST_CODES:
                log.warning("作业租约失效，停止进程: %s", e)
                self._lease_lost.set()
                self.request_cancel("租约失效")
            else:
                log.debug("续租暂时失败，稍后重试: %s", e)
            return False

    # ------------------------------------------------------------ 监控线程
    def _monitor(self) -> None:
        try:
            while True:
                process = self.process
                if (process is not None and process.poll() is None
                        and self.cancel_requested
                        and self._cancel_deadline is not None
                        and time.monotonic() >= self._cancel_deadline):
                    self._kill_tree()
                self._drain_logs()
                self._drain_progress()
                exited = process is not None and process.poll() is not None
                reader_done = (self._reader_thread is not None
                               and not self._reader_thread.is_alive())
                if exited and reader_done:
                    if self._shutdown_flag:
                        break
                    if self._drain_logs() and not self.spool.has_pending():
                        self._upload_attachments()
                        break
                if self._shutdown_flag and exited:
                    break
                self._wake.wait(self.manager.config.log_flush_interval)
                self._wake.clear()

            if self._shutdown_flag:
                return
            process = self.process
            exit_code = process.wait() if process is not None else -1
            if self._reader_thread is not None:
                self._reader_thread.join(timeout=2.0)
            outcome, result, error = self._read_result()
            if outcome == "unknown" and self.cancel_requested:
                # 取消宽限到期后进程被强杀，来不及写 result.json：按取消
                # 上报，不让作业进入「结果未知」等人工处理。
                log.warning("取消后未拿到结果文件，按 cancelled 上报: %s",
                            error or "结果文件缺失")
                outcome = "cancelled"
                error = "用户中断"
            self.outcome = outcome
            payload = {
                "job_id": self.spec.job_id,
                "attempt_id": self.spec.attempt_id,
                "device_id": self.spec.device_id,
                "outcome": outcome,
                "exit_code": exit_code,
                "result": result,
                "result_missing": result is None,
                "events": self._read_events(),
                "lease_token": self.spec.lease_token,
                "error": error,
            }
            if not self._abort.is_set():
                self._send_result(payload)
        finally:
            if self.process is not None and self.process.poll() is None:
                self._kill_tree()
            self.spool.close()
            self.manager._release(self)
            self.done.set()


class AgentJobManager:
    """每台设备最多一个作业进程；独立线程上传日志和结果。"""

    def __init__(self, client, config, backend, *,
                 command_builder: Callable[[Path], list[str]] | None = None):
        self.client = client
        self.config = config
        self.backend = backend
        self.command_builder = command_builder or self._default_command
        self._lock = threading.RLock()
        self._slots: dict[str, JobExecution] = {}
        self._attempts: dict[str, JobExecution] = {}
        self._finished: dict[str, dict[str, Any]] = {}
        self._starting: set[str] = set()
        self._closed = False
        self._draining = False

    def begin_drain(self) -> None:
        with self._lock:
            self._draining = True

    @staticmethod
    def _default_command(job_path: Path) -> list[str]:
        return [sys.executable, str(_MAIN_PATH), "--job-file", str(job_path)]

    def _device_state_dir(self, device_id: str) -> Path:
        return (Path(self.config.state_root).expanduser().resolve()
                / _path_key(device_id))

    def _device_incident_dir(self, device_id: str) -> Path:
        return (Path(self.config.incident_root).expanduser().resolve()
                / _path_key(device_id))

    def _attempt_dir(self, device_id: str, attempt_id: str) -> Path:
        return (Path(self.config.run_root).expanduser().resolve()
                / _path_key(device_id) / _path_key(attempt_id))

    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        spec = parse_job_start(payload)
        with self._lock:
            if self._closed:
                raise JobStartError("agent_stopping", "代理正在停止")
            active = self._attempts.get(spec.attempt_id)
            if active is not None:
                return {**active.start_info, "duplicate": True}
            finished = self._finished.get(spec.attempt_id)
            if finished is not None:
                return {**finished, "duplicate": True}
            if self._draining:
                raise JobStartError("agent_draining", "代理正在排空，暂停接收新作业")
            if spec.device_id in self._slots or spec.device_id in self._starting:
                raise JobStartError("device_busy", "设备已有作业在运行")
            self._starting.add(spec.device_id)
        execution: JobExecution | None = None
        try:
            try:
                states = self.backend.list_devices()
            except Exception as e:
                raise JobStartError(
                    "device_unavailable", f"无法核对设备: {e}") from e
            if states.get(spec.device_address) != "device":
                raise JobStartError("device_unavailable", "设备当前不在线")
            try:
                identity = self.backend.read_identity(spec.device_address)
            except Exception as e:
                raise JobStartError(
                    "device_unavailable", f"无法核对设备: {e}") from e
            if identity != spec.device_id:
                raise JobStartError(
                    "device_identity_mismatch",
                    f"地址上的设备身份 {identity!r} 与作业目标不一致")
            state_dir = self._device_state_dir(spec.device_id)
            try:
                with device_lock(root=state_dir, device=spec.device_id,
                                 timeout=0):
                    pass
            except DeviceLockError as e:
                raise JobStartError("device_locked",
                                    "设备已有另一个进程在运行") from e

            run_dir = self._attempt_dir(spec.device_id, spec.attempt_id)
            try:
                run_dir.mkdir(parents=True, exist_ok=False)
            except FileExistsError as e:
                raise JobStartError(
                    "attempt_exists",
                    "该执行尝试目录已存在，不能重复启动") from e
            job_path = run_dir / "job.json"
            job_doc = {
                "schema": 1,
                "job_id": spec.job_id,
                "attempt_id": spec.attempt_id,
                "device": {
                    "address": spec.device_address,
                    "identity": spec.device_id,
                },
                "resume": spec.resume,
                "runtime": {
                    "state_dir": str(state_dir),
                    "incident_dir": str(
                        self._device_incident_dir(spec.device_id)),
                },
                **spec.definition,
            }
            try:
                with open(job_path, "x", encoding="utf-8") as stream:
                    json.dump(job_doc, stream, ensure_ascii=False, indent=2)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                spool = AgentLogSpool(
                    run_dir / "agent-output.jsonl",
                    max_lines=self.config.log_spool_max_lines,
                    max_bytes=self.config.log_spool_max_bytes)
            except OSError as e:
                raise JobStartError("run_dir_error",
                                    f"无法准备执行目录: {e}") from e
            command = self.command_builder(job_path)
            incident_dir = self._device_incident_dir(spec.device_id)
            execution = JobExecution(
                self, spec, run_dir, job_path, command, spool,
                incident_dir=incident_dir,
                incident_baseline=_snapshot_files(incident_dir))
            env = {key: value for key, value in os.environ.items()
                   if key != "COINPILOT_AGENT_TOKEN"}
            env["PYTHONUTF8"] = "1"
            env["PYTHONUNBUFFERED"] = "1"
            try:
                execution.spawn(env)
            except OSError as e:
                spool.close()
                raise JobStartError("spawn_failed",
                                    f"启动作业进程失败: {e}") from e
            start_info = {
                "accepted": True,
                "job_id": spec.job_id,
                "attempt_id": spec.attempt_id,
                "device_id": spec.device_id,
                "run_dir": str(run_dir),
                "pid": execution.process.pid,
            }
            execution.start_info = dict(start_info)
            with self._lock:
                closed_after_spawn = self._closed
                if not closed_after_spawn:
                    self._slots[spec.device_id] = execution
                    self._attempts[spec.attempt_id] = execution
            if closed_after_spawn:
                execution._kill_tree()
                try:
                    execution.process.wait(timeout=1.5)
                except Exception:
                    pass
                spool.close()
                raise JobStartError("agent_stopping", "代理正在停止")
            execution.start_threads()
            return start_info
        finally:
            with self._lock:
                self._starting.discard(spec.device_id)

    def cancel(self, attempt_id: str, reason: str = "") -> dict[str, Any]:
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise JobStartError("invalid_job", "attempt_id 不能为空")
        with self._lock:
            target = next((item for item in self._slots.values()
                           if item.spec.attempt_id == attempt_id), None)
        if target is None:
            raise JobStartError("unknown_attempt", "没有正在执行的该尝试")
        target.request_cancel(reason or "控制面取消")
        return {"accepted": True, "attempt_id": attempt_id}

    def _release(self, execution: JobExecution) -> None:
        with self._lock:
            if self._slots.get(execution.spec.device_id) is execution:
                self._slots.pop(execution.spec.device_id, None)
            if self._attempts.get(execution.spec.attempt_id) is execution:
                self._attempts.pop(execution.spec.attempt_id, None)
                if execution.start_info:
                    if len(self._finished) >= 256:
                        self._finished.pop(next(iter(self._finished)), None)
                    self._finished[execution.spec.attempt_id] = dict(
                        execution.start_info)

    def active_count(self) -> int:
        with self._lock:
            return len(self._slots)

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            executions = list(self._slots.values())
        deadline = time.monotonic() + max(
            self.config.cancel_grace_seconds, 1.0)
        for execution in executions:
            execution.request_cancel("代理停止")
        for execution in executions:
            remaining = max(0.0, deadline - time.monotonic())
            execution.done.wait(remaining)
            if not execution.done.is_set():
                execution.shutdown(grace=0.5)
        with self._lock:
            self._slots.clear()
