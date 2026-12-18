# -*- coding: utf-8 -*-
"""快手极速版应用档案及实现装配。"""
from __future__ import annotations

from . import vision
from .cli import INTERACTION_PARAMS, TASK_PARAM_CLI, add_arguments
from .modules import build_modules, build_views
from .overlays import OverlayRegistry
from .overlays.detection import detect_overlays
from .tasks.declarations import TASK_DECLARATIONS
from .tasks.registry import TASK_SPECS
from ..base import AppProfile
from .modules.ids import ModuleId
from . import spec as config


def _build_overlays(device):
    return OverlayRegistry(device)


KUAISHOU = AppProfile(
    key="kuaishou",
    label=config.APP_NAME,
    package=config.APP_PACKAGE,
    aliases=("ks", "kuaishou", "快手", "快手极速版"),
    spec=config,
    vision=vision,
    cli_arguments=add_arguments,
    cli_task_params=TASK_PARAM_CLI,
    cli_interaction_params=INTERACTION_PARAMS,
    cli_interaction_disable_dest="no_interact",
    build_modules=build_modules,
    build_overlays=_build_overlays,
    build_views=build_views,
    detect_overlays=detect_overlays,
    home_module=ModuleId.TASK_CENTER,
    unknown_module=ModuleId.OTHER,
    transitional_modules=(ModuleId.OTHER, ModuleId.ACTIVITY_PAGE),
    tasks=TASK_SPECS,
    task_declarations=TASK_DECLARATIONS,
    home_activity_hint="HomeActivity",
    visual_skip_activity_hints=(
        config.AD_ACTIVITY_HINT,
        config.AD_VIDEO_ACTIVITY_HINT,
        config.CHECKIN_ACTIVITY_HINT,
        *config.NOVEL_ACTIVITY_HINTS,
        config.SEARCH_ACTIVITY_HINT,
    ),
    coins_per_yuan=10000,
)
