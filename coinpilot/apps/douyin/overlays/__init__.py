# -*- coding: utf-8 -*-
"""抖音极速版叠加控件注册表。"""
from __future__ import annotations

from ....overlays.base import BaseOverlay
from .ad_skip import AdSkipOverlay, ad_skip_bounds
from .detection import detect_overlays

__all__ = [
    "AdSkipOverlay",
    "BaseOverlay",
    "OverlayRegistry",
    "ad_skip_bounds",
    "detect_overlays",
]


class OverlayRegistry:
    """所有页面共用同一份控件实例。"""

    def __init__(self, device):
        self.device = device
        self.ad_skip = AdSkipOverlay(device)

    def __getitem__(self, key: str):
        for value in vars(self).values():
            if getattr(value, "key", None) == key:
                return value
        raise KeyError(key)

    def dismiss_blocking(self, screen=None) -> bool:
        """每轮导航前调用：开屏/激励广告的「跳过」先点掉。"""
        return self.ad_skip.dismiss(screen)

    def clear_home_popups(self, screen=None, timeout: float = None,
                          settle: float = None, visual: bool = True,
                          incident=None) -> bool:
        """首页暂不登记入口弹窗；保留 Navigator 通用钩子。"""
        return True
