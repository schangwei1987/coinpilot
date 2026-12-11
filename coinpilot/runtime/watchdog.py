# -*- coding: utf-8 -*-
"""卡死检测：IO 超时与业务进度超时。

P0 先提供可独立测试的骨架；P4 把 ``touch_io`` 接到 Device 操作、
``touch_progress`` 接到任务推进点，并在安全点调用 ``check()``。
"""
from __future__ import annotations

import time


class RecoveryRequested(BaseException):
    """任务需要退出重进/恢复；带原因与空闲时长。

    继承 BaseException（而非 Exception），避免任务/模块里的
    ``except Exception`` 把恢复信号吞掉；执行器会显式捕获它。
    """

    def __init__(self, reason: str, idle_seconds: float, kind: str = "progress"):
        super().__init__(f"{reason}（{kind} 无活动 {idle_seconds:.0f}s）")
        self.reason = reason
        self.idle_seconds = idle_seconds
        self.kind = kind


class Watchdog:
    """两个时钟：

    - ``last_io``：最近一次设备操作（点击/滑动/dump/截图）的时间；
    - ``last_progress``：最近一次业务推进（任务主动调用）的时间。

    任一超过阈值，``check()`` 抛 ``RecoveryRequested``。watchdog 本身
    不访问设备，避免与任务线程/进程产生 ADB 竞争。
    """

    def __init__(self, io_timeout: float = 120.0,
                 progress_timeout: float = 600.0, clock=time.monotonic):
        self.io_timeout = float(io_timeout)
        self.progress_timeout = float(progress_timeout)
        self._clock = clock
        now = clock()
        self.last_io = now
        self.last_progress = now
        self.last_label = ""

    def touch_io(self) -> None:
        self.last_io = self._clock()

    def touch_progress(self, label: str = "") -> None:
        now = self._clock()
        self.last_io = now
        self.last_progress = now
        self.last_label = label

    def reset(self) -> None:
        now = self._clock()
        self.last_io = now
        self.last_progress = now
        self.last_label = ""

    def overdue(self) -> tuple[str, float] | None:
        now = self._clock()
        if self.io_timeout > 0 and now - self.last_io > self.io_timeout:
            return "io", now - self.last_io
        if (self.progress_timeout > 0
                and now - self.last_progress > self.progress_timeout):
            return "progress", now - self.last_progress
        return None

    def check(self) -> None:
        hit = self.overdue()
        if hit is None:
            return
        kind, idle = hit
        raise RecoveryRequested(f"{kind}_timeout", idle, kind)
