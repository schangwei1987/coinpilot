# -*- coding: utf-8 -*-
"""抖音极速版叠加控件识别（纯只读，只用本应用常量）。"""
from __future__ import annotations

from ....screen import Screen
from .ad_skip import ad_skip_bounds


# 复用公共键名：ad_skip = 开屏/激励广告顶部「跳过」。
def detect_overlays(screen: Screen) -> set[str]:
    keys: set[str] = set()
    if ad_skip_bounds(screen) is not None:
        keys.add("ad_skip")
    return keys
