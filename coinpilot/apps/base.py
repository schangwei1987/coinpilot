# -*- coding: utf-8 -*-
"""应用档案：把同一套引擎适配到不同 App。

每个应用提供包名、常量命名空间、视觉模块、页面模块、叠加控件和任务注册表。
引擎（device / navigator / runner）只依赖这些接口，不再写死快手。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Hashable, Mapping

if TYPE_CHECKING:
    from ..modules.base import BaseModule
    from ..screen import Screen
    from ..tasks.registry import TaskSpec


@dataclass(frozen=True)
class AppProfile:
    key: str                         # 规范键，如 kuaishou
    label: str                       # 中文名，用于日志
    package: str                     # Android 包名
    aliases: tuple[str, ...] = ()    # 额外别名（大小写不敏感）
    spec: object = None              # 该应用的常量命名空间
    vision: object = None            # 该应用的视觉识别模块
    build_modules: Callable[[], list["BaseModule"]] = None
    build_overlays: Callable[[object], object] = None
    build_views: Callable[
        [object, object, object], Mapping[Hashable, object]
    ] | None = None
    detect_overlays: Callable[["Screen"], set[str]] | None = None
    home_module: Hashable | None = None
    unknown_module: Hashable = "other"
    transitional_modules: tuple[Hashable, ...] = ("other", "activity_page")
    tasks: Mapping[str, "TaskSpec"] = field(default_factory=dict)
    home_activity_hint: str = "HomeActivity"
    visual_skip_activity_hints: tuple[str, ...] = ()

    def task_spec(self, key: str) -> "TaskSpec | None":
        return self.tasks.get(key)
