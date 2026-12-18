# -*- coding: utf-8 -*-
"""应用档案：把同一套引擎适配到不同 App。

每个应用提供包名、页面实现、任务注册表和可选的 CLI 参数定义。
引擎只依赖这些注入的能力，不直接依赖某个应用的实现。
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from types import ModuleType
from typing import TYPE_CHECKING, Callable, Hashable, Mapping

if TYPE_CHECKING:
    from ..modules.base import BaseModule
    from ..screen import Screen
    from ..tasks.declaration import TaskDeclaration
    from ..tasks.spec import TaskSpec


@dataclass(frozen=True)
class AppProfile:
    key: str                         # 规范键，如 kuaishou
    label: str                       # 中文名，用于日志
    package: str                     # Android 包名
    aliases: tuple[str, ...] = ()    # 额外别名（大小写不敏感）
    spec: ModuleType | None = None   # 该应用的常量命名空间
    vision: ModuleType | None = None # 该应用的视觉识别模块
    build_modules: Callable[[], list["BaseModule"]] | None = None
    build_overlays: Callable[[object], object] | None = None
    build_views: Callable[
        [object, object, object], Mapping[Hashable, object]
    ] | None = None
    cli_arguments: Callable[[argparse.ArgumentParser], None] | None = None
    cli_task_params: Mapping[str, Mapping[str, str]] = field(
        default_factory=dict)
    cli_interaction_params: tuple[str, ...] = ()
    cli_interaction_disable_dest: str | None = None
    detect_overlays: Callable[["Screen"], set[str]] | None = None
    home_module: Hashable | None = None
    unknown_module: Hashable = "other"
    transitional_modules: tuple[Hashable, ...] = ("other", "activity_page")
    tasks: Mapping[str, "TaskSpec"] = field(default_factory=dict)
    task_declarations: Mapping[str, "TaskDeclaration"] = field(
        default_factory=dict)
    home_activity_hint: str = "HomeActivity"
    visual_skip_activity_hints: tuple[str, ...] = ()
    webview_accessibility: bool = False  # 启动前确保 H5 DOM 可被 dump
    # 金币余额折算人民币的汇率（多少金币 = 1 元）；None 表示不参与收益统计。
    coins_per_yuan: int | None = None

    def __post_init__(self):
        if self.coins_per_yuan is not None and (
                isinstance(self.coins_per_yuan, bool)
                or not isinstance(self.coins_per_yuan, int)
                or self.coins_per_yuan <= 0):
            raise ValueError(
                f"应用 {self.key!r} 的 coins_per_yuan 必须是正整数")
        if self.cli_task_params and self.cli_arguments is None:
            raise ValueError(
                f"应用 {self.key!r} 定义了 CLI 参数映射但没有 cli_arguments")
        if (self.cli_interaction_params
                and self.cli_interaction_disable_dest is None):
            raise ValueError(
                f"应用 {self.key!r} 定义了互动参数但没有禁用选项")

        for task_key, mapping in self.cli_task_params.items():
            spec = self.tasks.get(task_key)
            if spec is None:
                raise ValueError(
                    f"应用 {self.key!r} 的 CLI 参数映射引用了未知任务 "
                    f"{task_key!r}")
            unknown = sorted(set(mapping) - set(spec.param_names()))
            if unknown:
                raise ValueError(
                    f"应用 {self.key!r} 的任务 {task_key!r} 不支持 CLI 参数: "
                    f"{', '.join(unknown)}")
        mapped_params = {
            name for mapping in self.cli_task_params.values()
            for name in mapping
        }
        unknown_interaction = sorted(
            set(self.cli_interaction_params) - mapped_params)
        if unknown_interaction:
            raise ValueError(
                f"应用 {self.key!r} 的互动参数未映射到 CLI: "
                f"{', '.join(unknown_interaction)}")

    def task_spec(self, key: str) -> "TaskSpec | None":
        return self.tasks.get(key)
