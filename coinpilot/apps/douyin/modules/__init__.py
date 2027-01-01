"""抖音极速版页面模块与页面门面。"""
from __future__ import annotations

from .ad import AdModule, AdView, is_ad_page
from .earn import EarnModule, EarnRow, EarnView, RowLookup, rows_from_ocr
from .home import HomeModule, HomeView
from .ids import ModuleId
from .other import OtherModule
from .reserve import ReserveModule, ReserveView, is_reserve_page
from ....modules.base import BaseModule, ModuleMatch

__all__ = [
    "AdModule",
    "AdView",
    "BaseModule",
    "EarnModule",
    "EarnRow",
    "EarnView",
    "HomeModule",
    "HomeView",
    "ModuleId",
    "ModuleMatch",
    "OtherModule",
    "ReserveModule",
    "ReserveView",
    "RowLookup",
    "build_modules",
    "build_views",
    "is_ad_page",
    "is_reserve_page",
    "rows_from_ocr",
]


def build_modules() -> list[BaseModule]:
    # 顺序不影响结果：识别按 (得分, 优先级) 取最高，未命中回落 OTHER。
    return [AdModule(), ReserveModule(), EarnModule(), HomeModule(),
            OtherModule()]


def build_views(device, nav, overlays) -> dict[ModuleId, object]:
    return {
        ModuleId.HOME: HomeView(device, nav, overlays),
        ModuleId.EARN: EarnView(device, nav, overlays),
        ModuleId.RESERVE: ReserveView(device, nav, overlays),
        ModuleId.AD: AdView(device, nav, overlays),
    }
