# -*- coding: utf-8 -*-
"""河马剧场叠加控件注册表。"""
from __future__ import annotations

from ....overlays.base import BaseOverlay
from .ring import RingWidget, WelfareRingOverlay, detect_overlays
from .welfare_popups import (
    DEFAULT_WELFARE_POPUP_RULES, PopupRule, UNKNOWN_POPUP_RULE,
    WelfarePopupGuard, match_xml_rules)

__all__ = [
    "BaseOverlay",
    "OverlayRegistry",
    "RingWidget",
    "WelfareRingOverlay",
    "WelfarePopupGuard",
    "DEFAULT_WELFARE_POPUP_RULES",
    "PopupRule",
    "UNKNOWN_POPUP_RULE",
    "detect_overlays",
    "match_xml_rules",
]


class OverlayRegistry:
    def __init__(self, device):
        self.device = device
        self.welfare_ring = WelfareRingOverlay(device)
        self.welfare_popups = WelfarePopupGuard(device)
        # Navigator 通用钩子名：home_popups / clear_home_popups。
        self.home_popups = self.welfare_popups

    def __getitem__(self, key: str):
        for value in vars(self).values():
            if getattr(value, "key", None) == key:
                return value
        raise KeyError(key)

    def dismiss_blocking(self, screen=None) -> bool:
        """v1 没有需要前置关闭的弹窗；保留接口给 Navigator。

        福利中心入口弹窗守卫只在 Navigator 到达起点页时通过
        ``clear_home_popups`` 调用，不放进每轮无条件清理。
        """
        return False

    def clear_home_popups(self, screen=None, timeout: float = None,
                          settle: float = None, visual: bool = True,
                          incident=None) -> bool:
        """清空福利中心入口弹窗；返回是否已无阻塞弹窗。"""
        return self.welfare_popups.clear(
            screen=screen, timeout=timeout, settle=settle,
            visual=visual, incident=incident)
