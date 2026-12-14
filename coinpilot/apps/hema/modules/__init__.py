"""河马剧场页面模块和页面门面。"""
from __future__ import annotations

from .ad import AdModule
from .drama import DramaModule, DramaView
from .ids import ModuleId
from .other import OtherModule
from .welfare import WelfareModule, WelfareView
from ....modules.base import BaseModule, ModuleMatch

__all__ = [
    "AdModule",
    "BaseModule",
    "DramaModule",
    "DramaView",
    "ModuleId",
    "ModuleMatch",
    "WelfareModule",
    "WelfareView",
    "build_modules",
    "build_views",
]


def build_modules() -> list[BaseModule]:
    return [AdModule(), DramaModule(), WelfareModule(), OtherModule()]


def build_views(device, nav, overlays) -> dict[ModuleId, object]:
    return {
        ModuleId.DRAMA: DramaView(device, nav, overlays),
        ModuleId.WELFARE: WelfareView(device, nav, overlays),
    }
