# -*- coding: utf-8 -*-
"""任务级状态存储与设备锁。

状态按「设备 / 方案 / 自然日」分别保存；同一天内续跑，跨天自动换文件。
写入使用临时文件 + fsync + os.replace，避免进程中断留下半截 JSON。
设备锁只允许同一台手机被一个进程操作（多设备 fleet 各自独立）。

本模块在 P0 先提供可测试的骨架，P2 由 PlanRunner/TaskRunner 接入。
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

_SAFE_RE = re.compile(r"[^\w.-]+", re.UNICODE)


class StateError(RuntimeError):
    """状态文件读写错误。"""


class DeviceLockError(StateError):
    """同一台设备已有另一个进程在运行。"""


def safe_name(text: str, max_len: int = 80) -> str:
    value = _SAFE_RE.sub("_", str(text or "")).strip("._") or "unknown"
    return value[:max_len]


def state_date(now: datetime | None = None, reset_hour: int = 0) -> str:
    """返回状态所属的自然日；``reset_hour > 0`` 时把凌晨算作前一天。"""
    value = now or datetime.now()
    if reset_hour and value.hour < reset_hour:
        value -= timedelta(days=1)
    return value.date().isoformat()


class StateStore:
    """单设备、单方案、单自然日的任务状态。"""

    def __init__(self, root: str | Path = "state", device: str = "auto",
                 plan_key: str = "default", date: str | None = None):
        self.root = Path(root)
        self.device = device
        self.plan_key = plan_key
        self.date = date or state_date()
        self.dir = self.root / safe_name(device) / safe_name(plan_key)
        self.path = self.dir / f"{self.date}.json"
        self._data: dict[str, Any] | None = None

    def load(self) -> dict[str, Any]:
        if self._data is not None:
            return self._data
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            self._data = {}
            return self._data
        except OSError as e:
            raise StateError(f"无法读取状态文件 {self.path}: {e}") from e
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise StateError(f"状态文件不是合法 JSON {self.path}: {e}") from e
        if not isinstance(data, dict):
            raise StateError(f"状态文件顶层必须是对象: {self.path}")
        self._data = data
        return data

    def save(self, data: dict[str, Any] | None = None) -> Path:
        payload = self._data if data is None else data
        if payload is None:
            payload = {}
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
        with open(tmp, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)
        self._data = payload
        return self.path

    def exists(self) -> bool:
        return self.path.exists()

    def reset(self, archive: bool = True) -> Path | None:
        """清空当天状态；默认把旧文件改名为 .bak-时间戳。"""
        if not self.path.exists():
            self._data = None
            return None
        self._data = None
        if not archive:
            self.path.unlink()
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = self.path.with_name(f"{self.path.name}.bak-{stamp}")
        os.replace(self.path, backup)
        return backup

    @staticmethod
    def find(root: str | Path, plan_key: str, date: str) -> list[Path]:
        """查找某方案某天所有设备的状态文件。"""
        base = Path(root)
        pattern = f"*/{safe_name(plan_key)}/{date}.json"
        return sorted(base.glob(pattern))


def _try_lock(stream) -> None:
    stream.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(stream) -> None:
    try:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def _acquire(stream, timeout: float) -> None:
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            _try_lock(stream)
            return
        except OSError as e:
            if time.monotonic() >= deadline:
                raise DeviceLockError(
                    "设备已有另一个进程在运行（state 目录下的 .device.lock）。"
                    "如确认无其他进程，可删除该锁文件后重试。") from e
            time.sleep(0.2)


@contextmanager
def device_lock(root: str | Path = "state", device: str = "auto",
                timeout: float = 0.0) -> Iterator[Path]:
    """持有设备锁；超时（默认立即）抛 ``DeviceLockError``。"""
    path = Path(root) / safe_name(device) / ".device.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(path, "a+", encoding="utf-8")
    try:
        if path.stat().st_size == 0:
            stream.write(" ")
            stream.flush()
        _acquire(stream, timeout)
        stream.seek(0)
        stream.truncate()
        stream.write(f"pid={os.getpid()} ts={datetime.now().isoformat(timespec='seconds')}\n")
        stream.flush()
        yield path
    finally:
        _unlock(stream)
        stream.close()


class DayState:
    """按 设备 / 自然日 / 应用 持久化的轻量 KV。

    用于任务跨运行记录当日累计值（如宝箱「已开到第几个」）；与方案断点
    无关，同一设备同一天同一应用的所有运行共享。文件写入沿用临时文件 +
    fsync + os.replace 的原子方式。
    """

    def __init__(self, root: str | Path, device: str, app: str,
                 date: str | None = None, reset_hour: int = 0):
        self.root = Path(root)
        self.device = device
        self.app = app
        self.date = date or state_date(reset_hour=reset_hour)
        self.path = (self.root / "day-state" / safe_name(device)
                     / safe_name(app) / f"{self.date}.json")
        self._data: dict[str, Any] | None = None

    def load(self) -> dict[str, Any]:
        if self._data is not None:
            return self._data
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        self._data = data
        return self._data

    def save(self) -> Path:
        payload = self.load()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(
            f".{self.path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
        try:
            with open(temp, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        return self.path

    def section(self, task_key: str) -> dict[str, Any]:
        data = self.load()
        section = data.get(task_key)
        if not isinstance(section, dict):
            section = {}
            data[task_key] = section
        return section

    def get(self, task_key: str, key: str, default: Any = None) -> Any:
        return self.section(task_key).get(key, default)

    def set(self, task_key: str, key: str, value: Any) -> Any:
        self.section(task_key)[key] = value
        self.save()
        return value

    def update(self, task_key: str, **values: Any) -> dict[str, Any]:
        section = self.section(task_key)
        section.update(values)
        self.save()
        return dict(section)
