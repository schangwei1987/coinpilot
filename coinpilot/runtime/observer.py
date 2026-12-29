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

# 步骤最终结果：只使用 done / unavailable / limit / failed 四个值；
# skipped / blocked / interrupted 仅用于兼容历史结果。
STEP_DONE = "done"
STEP_FAILED = "failed"
STEP_SKIPPED = "skipped"
STEP_UNAVAILABLE = "unavailable"
STEP_INTERRUPTED = "interrupted"
STEP_LIMIT = "limit"
STEP_BLOCKED = "blocked"

# 进入过任务执行体且可能已经做了领取/签到等动作的结果集合。
# unavailable 表示进入后确认今日已完成/无可操作，本次没有做动作；
# skipped 是未执行；其余进入过 run() 的结果一律保守视为可能有副作用。
SIDE_EFFECT_OUTCOMES = (
    STEP_DONE, STEP_LIMIT, STEP_BLOCKED, STEP_FAILED, STEP_INTERRUPTED,
)


def may_have_side_effects(outcome: str, entered: bool) -> bool:
    """按新结果语义推导「可能已产生副作用」，不再等于 attempted。"""
    return bool(entered) and outcome in SIDE_EFFECT_OUTCOMES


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
                    attempted: bool = False, entered: bool | None = None,
                    reason: str = "", error: str = "",
                    evidence: dict | None = None, recoveries: int = 0,
                    incidents: list[str] | None = None,
                    code: str = "") -> None: ...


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
