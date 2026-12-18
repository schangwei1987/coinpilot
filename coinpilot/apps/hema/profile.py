# -*- coding: utf-8 -*-
"""河马剧场应用档案及实现装配。"""
from __future__ import annotations

from . import vision
from . import spec as config
from .cli import TASK_PARAM_CLI, add_arguments
from .modules import build_modules, build_views
from .modules.ids import ModuleId
from .overlays import OverlayRegistry, detect_overlays
from .tasks.declarations import TASK_DECLARATIONS
from .tasks.registry import TASK_SPECS
from ..base import AppProfile


def _build_overlays(device):
    return OverlayRegistry(device)


HEMA = AppProfile(
    key="hema",
    label=config.APP_NAME,
    package=config.APP_PACKAGE,
    aliases=("hema", "河马", "河马剧场", "hmjc"),
    spec=config,
    vision=vision,
    cli_arguments=add_arguments,
    cli_task_params=TASK_PARAM_CLI,
    build_modules=build_modules,
    build_overlays=_build_overlays,
    build_views=build_views,
    detect_overlays=detect_overlays,
    home_module=ModuleId.WELFARE,
    unknown_module=ModuleId.OTHER,
    transitional_modules=(),
    tasks=TASK_SPECS,
    task_declarations=TASK_DECLARATIONS,
    home_activity_hint="MainActivity",
    visual_skip_activity_hints=(
        config.PLAYER_ACTIVITY,
        config.WELFARE_ACTIVITY,
        config.WEB_ACTIVITY,
    ),
    webview_accessibility=True,
    coins_per_yuan=33000,
)
