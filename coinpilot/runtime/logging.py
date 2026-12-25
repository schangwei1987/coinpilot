# -*- coding: utf-8 -*-
"""日志与事件输出：控制台 + run.log + events.jsonl + 内存 ring buffer。

每次运行在 ``logs/<device>/<date>/<plan_key>/<run_id>/`` 下生成：

- ``run.log``       人读日志（UTF-8，按大小轮转）
- ``events.jsonl``  每条日志一行 JSON，方便后续分析/升级程序
- ``summary.json``  运行结束摘要（P0 先记录退出码和起止时间）

任务级结构化事件（task_start / task_progress / task_stuck / ...）在后续
阶段由 runner 接入；本模块先把 handler 和目录规范固定下来。
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .context import ContextFilter, current_context

_SAFE_RE = re.compile(r"[^\w.-]+", re.UNICODE)
_FILE_FORMAT = ("%(asctime)s [%(levelname)s] "
                "[%(device)s][%(app)s][%(task)s] %(message)s")


def safe_name(text: str, max_len: int = 80) -> str:
    value = _SAFE_RE.sub("_", str(text or "")).strip("._") or "unknown"
    return value[:max_len]


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class ContextConsoleFormatter(logging.Formatter):
    """控制台格式：绑定任务上下文后输出 ``[app/task]`` 英文键前缀。

    子进程 stdout 会作为任务日志上传控制面，因此每行都带任务归属，
    前端据此渲染标签（未绑定任务的日志不输出前缀）。
    """

    def format(self, record: logging.LogRecord) -> str:
        app = getattr(record, "app", "-")
        task = getattr(record, "task", "-")
        parts = [value for value in (app, task) if value and value != "-"]
        record.context_tag = "[" + "/".join(parts) + "] " if parts else ""
        try:
            return super().format(record)
        finally:
            try:
                del record.context_tag
            except AttributeError:
                pass


class RingBufferHandler(logging.Handler):
    """保留最近 N 条格式化日志，供事故包直接取用。"""

    def __init__(self, capacity: int = 500):
        super().__init__()
        self._lines: deque[str] = deque(maxlen=max(1, int(capacity)))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._lines.append(self.format(record))
        except Exception:
            self.handleError(record)

    def lines(self, limit: int | None = None) -> list[str]:
        items = list(self._lines)
        if limit is not None and limit > 0:
            return items[-limit:]
        return items


class JsonlHandler(logging.Handler):
    """每条日志写一行 JSON，便于后续分析/升级程序。"""

    def __init__(self, path: Path):
        super().__init__()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._stream = open(self.path, "a", encoding="utf-8")

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ctx = current_context()
            data = {
                "ts": datetime.fromtimestamp(record.created).astimezone()
                      .isoformat(timespec="seconds"),
                "level": record.levelname,
                "logger": record.name,
                "event": "log",
                "message": record.getMessage(),
                "device": ctx.get("device", "-"),
                "app": ctx.get("app", "-"),
                "round": ctx.get("round", "-"),
                "item_id": ctx.get("item_id", "-"),
                "task": ctx.get("task", "-"),
            }
            if record.exc_info:
                data["exception"] = self.formatException(record.exc_info)
            self._stream.write(json.dumps(data, ensure_ascii=False) + "\n")
            self._stream.flush()
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        try:
            self._stream.close()
        finally:
            super().close()


@dataclass
class RunLog:
    """一次运行的日志句柄。"""

    run_id: str
    run_dir: Path | None
    plan_key: str
    started_at: str
    ring: RingBufferHandler
    handlers: list[logging.Handler] = field(default_factory=list)
    _closed: bool = False

    def recent(self, limit: int = 200) -> list[str]:
        """最近 N 条日志（事故包用）。limit <= 0 表示全部。"""
        return self.ring.lines(limit)

    def finish(self, exit_code: int = 0) -> None:
        """写 summary.json 并释放 handler；可重复调用。"""
        if self._closed:
            return
        if self.run_dir is not None:
            summary = {
                "schema": 1,
                "run_id": self.run_id,
                "plan_key": self.plan_key,
                "started_at": self.started_at,
                "finished_at": _now_iso(),
                "exit_code": int(exit_code),
                "log_dir": str(self.run_dir),
            }
            tmp = self.run_dir / "summary.json.tmp"
            try:
                tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                               encoding="utf-8")
                os.replace(tmp, self.run_dir / "summary.json")
            except OSError:
                pass
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        root = logging.getLogger()
        for handler in self.handlers:
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass
        self.handlers.clear()
        self._closed = True


def setup_logging(device: str = "auto", root_dir: str | Path = "logs",
                  plan_key: str = "", level: int = logging.INFO,
                  console: bool = True, file: bool = True, jsonl: bool = True,
                  ring_size: int = 500, run_id: str | None = None,
                  max_bytes: int = 10 * 1024 * 1024,
                  backup_count: int = 10, force: bool = True,
                  run_dir: str | Path | None = None) -> RunLog:
    """初始化根 logger，返回本次运行的日志句柄。

    ``run_dir`` 指定时直接作为本次运行目录，不再按设备/日期/方案拼接。
    ``force=True`` 会移除已有 handler（CLI 启动时使用），测试里也便于隔离。
    文件目录创建失败时自动退化为仅控制台，不阻断任务。
    """
    now = datetime.now()
    run_id = run_id or f"{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    started_at = _now_iso()
    root = logging.getLogger()
    if force:
        for handler in list(root.handlers):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass

    handlers: list[logging.Handler] = []
    ring = RingBufferHandler(ring_size)
    ring.setFormatter(logging.Formatter(_FILE_FORMAT, datefmt="%Y-%m-%d %H:%M:%S"))
    ring.addFilter(ContextFilter())
    handlers.append(ring)

    if console:
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(ContextConsoleFormatter(
            "%(asctime)s [%(levelname)s] %(context_tag)s%(message)s",
            datefmt="%H:%M:%S"))
        ch.addFilter(ContextFilter())
        handlers.append(ch)

    run_dir_path: Path | None = None
    if file or jsonl:
        try:
            if run_dir is not None:
                run_dir_path = Path(run_dir)
            else:
                run_dir_path = (Path(root_dir) / safe_name(device)
                                / f"{now:%Y-%m-%d}")
                if plan_key:
                    run_dir_path = run_dir_path / safe_name(plan_key)
                run_dir_path = run_dir_path / run_id
            run_dir_path.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            run_dir_path = None
            if console:
                logging.getLogger(__name__).warning(
                    "创建日志目录失败，改为仅控制台: %s", e)

    if run_dir_path is not None and file:
        fh = RotatingFileHandler(run_dir_path / "run.log",
                                 maxBytes=max(0, int(max_bytes)),
                                 backupCount=max(0, int(backup_count)),
                                 encoding="utf-8")
        fh.setFormatter(logging.Formatter(_FILE_FORMAT, datefmt="%Y-%m-%d %H:%M:%S"))
        fh.addFilter(ContextFilter())
        handlers.append(fh)

    if run_dir_path is not None and jsonl:
        try:
            handlers.append(JsonlHandler(run_dir_path / "events.jsonl"))
        except OSError as e:
            logging.getLogger(__name__).warning("无法写入 events.jsonl: %s", e)

    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)

    run_log = RunLog(run_id=run_id, run_dir=run_dir_path, plan_key=plan_key,
                     started_at=started_at, ring=ring, handlers=handlers)
    logging.getLogger(__name__).debug(
        "日志初始化：%s", run_dir_path or "(仅控制台)")
    return run_log
