# -*- coding: utf-8 -*-
"""抖音极速版应用档案及实现装配。"""
from __future__ import annotations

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


DOUYIN = AppProfile(
    key="douyin",
    label=config.APP_NAME,
    package=config.APP_PACKAGE,
    aliases=("dy", "douyin", "抖音", "抖音极速版", "aweme", "aweme-lite"),
    spec=config,
    cli_arguments=add_arguments,
    cli_task_params=TASK_PARAM_CLI,
    build_modules=build_modules,
    build_overlays=_build_overlays,
    build_views=build_views,
    detect_overlays=detect_overlays,
    # 起点页 = 赚钱任务面板第一屏（所有任务的起点和终点）：开始和结束
    # 都要回到面板并回顶。首页信息流是普通模块，离开时点入口打开面板。
    home_module=ModuleId.EARN,
    unknown_module=ModuleId.OTHER,
    transitional_modules=(ModuleId.OTHER,),
    tasks=TASK_SPECS,
    task_declarations=TASK_DECLARATIONS,
    home_activity_hint=config.HOME_ACTIVITY_HINT,
    visual_skip_activity_hints=config.LANDING_ACTIVITY_HINTS,
    # 金币→人民币汇率：10000 金币 = 1 元（用户确认，2027-01-01）。
    coins_per_yuan=10000,
)
