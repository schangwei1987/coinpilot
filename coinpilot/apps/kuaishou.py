# -*- coding: utf-8 -*-
"""快手极速版应用档案：包装现有 config / modules / overlays / tasks。"""
from __future__ import annotations

from .. import config, vision
from ..modules import build_modules
from ..overlays import OverlayRegistry
from ..tasks.registry import TASK_SPECS
from .base import AppProfile


def _build_overlays(device):
    return OverlayRegistry(device)


KUAISHOU = AppProfile(
    key="kuaishou",
    label=config.APP_NAME,
    package=config.APP_PACKAGE,
    aliases=("ks", "kuaishou", "快手", "快手极速版"),
    spec=config,
    vision=vision,
    build_modules=build_modules,
    build_overlays=_build_overlays,
    tasks=TASK_SPECS,
    home_activity_hint="HomeActivity",
    visual_skip_activity_hints=(
        config.AD_ACTIVITY_HINT,
        config.AD_VIDEO_ACTIVITY_HINT,
        config.CHECKIN_ACTIVITY_HINT,
        *config.NOVEL_ACTIVITY_HINTS,
    ),
)
