"""抖音极速版页面模块与页面门面。"""
from __future__ import annotations

from .earn import EarnModule, EarnRow, EarnView, RowLookup, rows_from_ocr
from .home import HomeModule, HomeView
from .ids import ModuleId
from .other import OtherModule
from ....modules.base import BaseModule, ModuleMatch

__all__ = [
    "BaseModule",
    "EarnModule",
    "EarnRow",
    "EarnView",
    "HomeModule",
    "HomeView",
    "ModuleId",
    "ModuleMatch",
    "OtherModule",
    "RowLookup",
    "build_modules",
    "build_views",
    "rows_from_ocr",
]


def build_modules() -> list[BaseModule]:
    # 顺序不影响结果：识别按 (得分, 优先级) 取最高，未命中回落 OTHER。
    return [EarnModule(), HomeModule(), OtherModule()]


def build_views(device, nav, overlays) -> dict[ModuleId, object]:
    return {
        ModuleId.HOME: HomeView(device, nav, overlays),
        ModuleId.EARN: EarnView(device, nav, overlays),
    }
