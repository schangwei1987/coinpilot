# -*- coding: utf-8 -*-
"""河马剧场任务键、别名与任务规格。"""
from __future__ import annotations

from ....tasks.registry import build_aliases
from ....tasks.spec import TaskSpec
from .watch_drama import WatchDramaTask


TASK_SPECS: dict[str, TaskSpec] = {
    spec.key: spec for spec in (
        TaskSpec(
            "watch-drama",
            "看剧任务",
            WatchDramaTask,
            aliases=("watch_drama", "drama", "hema-watch-drama",
                     "看剧", "看剧任务", "河马看剧"),
            resume_policy="always",
        ),
    )
}

TASK_LABELS = {key: spec.label for key, spec in TASK_SPECS.items()}
TASK_ALIASES = build_aliases(TASK_SPECS)
