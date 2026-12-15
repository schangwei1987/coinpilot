# -*- coding: utf-8 -*-
"""控制面日志文件存储：按执行尝试接收编号日志并记录确认位置。

日志正文写入控制面文件卷，不进入主数据库。每个代理和尝试使用独立目录；
接收块时必须连续覆盖从确认位置到本块结束序号的所有序号，缺口用 gap
显式声明。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .store import ControlError


def _key(value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_"
                   for ch in value)[:48] or "unknown"
    return f"{safe}_{digest}"


class LogStore:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _attempt_dir(self, agent_id: str, attempt_id: str) -> Path:
        return self.root / _key(agent_id) / _key(attempt_id)

    @staticmethod
    def _meta_path(directory: Path) -> Path:
        return directory / "meta.json"

    def _load_meta(self, directory: Path, attempt_id: str) -> dict[str, Any]:
        path = self._meta_path(directory)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("acked_seq", 0)
                    data.setdefault("gaps", [])
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return {"attempt_id": attempt_id, "acked_seq": 0, "gaps": []}

    @staticmethod
    def _save_meta(directory: Path, meta: dict[str, Any]) -> None:
        path = directory / "meta.json"
        temp = path.with_name(
            f".meta.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
        with open(temp, "x", encoding="utf-8") as stream:
            json.dump(meta, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp, path)

    @staticmethod
    def _int(value: Any, name: str, minimum: int = 1) -> int:
        if (isinstance(value, bool) or not isinstance(value, int)
                or value < minimum):
            raise ControlError(f"{name} 必须是 >= {minimum} 的整数")
        return value

    def accept_chunk(self, agent_id: str, payload: dict[str, Any]
                     ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ControlError("日志块必须是对象")
        attempt_id = payload.get("attempt_id")
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise ControlError("attempt_id 不能为空")
        start_seq = self._int(payload.get("start_seq"), "start_seq")
        end_seq = self._int(payload.get("end_seq"), "end_seq")
        if end_seq < start_seq:
            raise ControlError("end_seq 不能小于 start_seq")
        entries = payload.get("entries") or []
        gaps = payload.get("gaps") or []
        if not isinstance(entries, list) or not isinstance(gaps, list):
            raise ControlError("entries 和 gaps 必须是数组")

        clean_entries: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ControlError("日志条目必须是对象")
            seq = self._int(entry.get("seq"), "entries.seq")
            if seq < start_seq or seq > end_seq:
                raise ControlError("日志条目序号超出块范围")
            text = entry.get("text")
            if not isinstance(text, str):
                raise ControlError("日志 text 必须是字符串")
            clean_entries.append({
                "seq": seq, "ts": str(entry.get("ts") or ""),
                "stream": str(entry.get("stream") or "output"),
                "text": text,
            })
        clean_gaps: list[tuple[int, int]] = []
        for gap in gaps:
            if not isinstance(gap, dict):
                raise ControlError("gap 必须是对象")
            g_from = self._int(gap.get("from"), "gap.from")
            g_to = self._int(gap.get("to"), "gap.to")
            if g_to < g_from or g_from < start_seq or g_to > end_seq:
                raise ControlError("gap 范围非法")
            clean_gaps.append((g_from, g_to))

        with self._lock:
            directory = self._attempt_dir(agent_id, attempt_id)
            directory.mkdir(parents=True, exist_ok=True)
            meta = self._load_meta(directory, attempt_id)
            acked = int(meta["acked_seq"])
            if end_seq <= acked:
                return {"attempt_id": attempt_id, "acked_seq": acked}

            # 检查从旧确认位置到本块结束的序号是否被条目和缺口连续覆盖。
            ranges = [(e["seq"], e["seq"]) for e in clean_entries]
            ranges.extend(clean_gaps)
            ranges.sort()
            cursor = acked + 1
            for lo, hi in ranges:
                if hi < cursor:
                    continue
                if lo > cursor:
                    raise ControlError(
                        f"日志块序号不连续，缺少 {cursor}~{lo - 1}")
                cursor = max(cursor, hi + 1)
            if cursor <= end_seq:
                raise ControlError(
                    f"日志块序号不连续，缺少 {cursor}~{end_seq}")

            seqs = [e["seq"] for e in clean_entries]
            if len(seqs) != len(set(seqs)):
                raise ControlError("同一日志块包含重复序号")

            new_entries = [e for e in clean_entries if e["seq"] > acked]
            if new_entries:
                log_path = directory / "log.jsonl"
                with open(log_path, "a", encoding="utf-8") as stream:
                    for entry in sorted(new_entries,
                                        key=lambda item: item["seq"]):
                        stream.write(json.dumps(
                            entry, ensure_ascii=False,
                            separators=(",", ":")) + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())

            recorded_gaps = list(meta.get("gaps") or [])
            for g_from, g_to in clean_gaps:
                g_from = max(g_from, acked + 1)
                if g_to >= g_from:
                    recorded_gaps.append({"from": g_from, "to": g_to})
            meta["acked_seq"] = end_seq
            meta["gaps"] = recorded_gaps
            meta["updated_at"] = time.time()
            self._save_meta(directory, meta)
            return {"attempt_id": attempt_id, "acked_seq": end_seq}

    def delete_attempt(self, agent_id: str, attempt_id: str) -> bool:
        """删除一个尝试的日志目录；调用方必须先确认作业已终态且过期。"""
        with self._lock:
            directory = self._attempt_dir(agent_id, attempt_id)
            resolved = directory.resolve()
            root = self.root.resolve()
            if root != resolved and root not in resolved.parents:
                return False
            if not resolved.exists():
                return False
            shutil.rmtree(resolved, ignore_errors=True)
            return not resolved.exists()

    def get_meta(self, agent_id: str, attempt_id: str) -> dict[str, Any]:
        with self._lock:
            directory = self._attempt_dir(agent_id, attempt_id)
            return self._load_meta(directory, attempt_id)

    def stats(self) -> dict[str, Any]:
        """汇总日志卷占用；只遍历目录，不读取日志内容。"""
        total_bytes = 0
        attempts = 0
        with self._lock:
            if self.root.exists():
                for path in self.root.rglob("*"):
                    try:
                        if path.is_file():
                            total_bytes += path.stat().st_size
                        if (path.is_dir()
                                and (path / "meta.json").exists()):
                            attempts += 1
                    except OSError:
                        continue
        return {
            "attempts": attempts,
            "bytes": total_bytes,
        }

    def read_log(self, agent_id: str, attempt_id: str) -> list[dict[str, Any]]:
        with self._lock:
            path = self._attempt_dir(agent_id, attempt_id) / "log.jsonl"
            if not path.exists():
                return []
            entries = []
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
            return entries
