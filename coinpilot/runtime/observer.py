# -*- coding: utf-8 -*-
"""运行过程的只读观察回调。

执行器在任务和轮次边界发出通知，后续作业模式据此收集结构化结果。
观察者异常不能改变任务执行流程。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)

# 步骤结果；与断点状态、TaskOutcome 的取值保持一致，跳过单独记录。
STEP_DONE = "done"
STEP_FAILED = "failed"
STEP_SKIPPED = "skipped"
STEP_UNAVAILABLE = "unavailable"
STEP_INTERRUPTED = "interrupted"
STEP_LIMIT = "limit"


@dataclass(frozen=True)
class StepRef:
    """一个任务的稳定引用，用于关联观察结果。"""

    app: str = ""
    task: str = ""
    name: str = ""
    item_id: str = ""
    round_no: int | None = None


class ExecutionObserver(Protocol):
    """执行过程观察者；实现其中关心的回调即可。"""

    def on_round_start(self, round_no: int, total: int | None) -> None: ...

    def on_round_end(self, round_no: int, ok: bool,
                     reason: str = "") -> None: ...

    def on_step_begin(self, step: StepRef) -> None: ...

    def on_step_end(self, step: StepRef, outcome: str, *,
                    attempted: bool = False, reason: str = "",
                    error: str = "") -> None: ...


def notify(observer, method: str, *args, **kwargs) -> None:
    """调用观察者回调；缺失或异常都只记日志，不影响执行。"""
    if observer is None:
        return
    callback = getattr(observer, method, None)
    if callback is None:
        return
    try:
        callback(*args, **kwargs)
    except Exception:
        log.warning("执行观察回调失败: %s", method, exc_info=True)
