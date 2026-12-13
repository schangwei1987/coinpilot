# -*- coding: utf-8 -*-
"""河马剧场叠加控件注册表。"""
from __future__ import annotations

from ....overlays.base import BaseOverlay
from .ring import RingWidget, WelfareRingOverlay, detect_overlays

__all__ = [
    "BaseOverlay",
    "OverlayRegistry",
    "RingWidget",
    "WelfareRingOverlay",
    "detect_overlays",
]


class OverlayRegistry:
    def __init__(self, device):
        self.device = device
        self.welfare_ring = WelfareRingOverlay(device)

    def __getitem__(self, key: str):
        for value in vars(self).values():
            if getattr(value, "key", None) == key:
                return value
        raise KeyError(key)

    def dismiss_blocking(self, screen=None) -> bool:
        """v1 没有需要前置关闭的弹窗；保留接口给 Navigator。"""
        return False
