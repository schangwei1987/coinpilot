# -*- coding: utf-8 -*-
"""抖音极速版任务键、别名与任务规格。"""
from __future__ import annotations

from ....tasks.registry import build_aliases
from ....tasks.spec import TaskSpec
from .signin import SigninTask

TASK_SPECS: dict[str, TaskSpec] = {
    spec.key: spec for spec in (
        TaskSpec(
            "signin",
            "新人签到领金币",
            SigninTask,
            aliases=("sign-in", "signin", "checkin", "新人签到",
                     "新人签到领金币", "抖音签到"),
            resume_policy="checkpoint",
            # 点「去签到」即到账，不可逆：不允许框架重启后重试。
            max_recoveries=0,
            # 成功/已签到证据随作业输出持久化，仅 blocked/failed 采证。
            capture_policy="on_blocked",
        ),
    )
}

TASK_LABELS = {key: spec.label for key, spec in TASK_SPECS.items()}
TASK_ALIASES = build_aliases(TASK_SPECS)
