# -*- coding: utf-8 -*-
"""叠加控件注册表。

所有页面共用同一份控件实例，保证「找 X」「找入口」只有一种实现。
"""
from __future__ import annotations

import logging

from .base import BaseOverlay
from .close_button import CloseButtonOverlay, CloseCandidate
from .daily_task_entry import DailyTaskEntryOverlay
from .reward_modal import RewardModalOverlay

log = logging.getLogger(__name__)

__all__ = [
    "BaseOverlay",
    "CloseButtonOverlay",
    "CloseCandidate",
    "DailyTaskEntryOverlay",
    "OverlayRegistry",
    "RewardModalOverlay",
]


class OverlayRegistry:
    def __init__(self, device):
        self.device = device
        self.close_button = CloseButtonOverlay(device)
        self.reward_modal = RewardModalOverlay(device, self.close_button)
        self.daily_task_entry = DailyTaskEntryOverlay(device)

    def __getitem__(self, key: str):
        for value in vars(self).values():
            if isinstance(value, BaseOverlay) and value.key == key:
                return value
        # 非 BaseOverlay 子类（DailyTaskEntryOverlay）也按 key 暴露
        for value in vars(self).values():
            if getattr(value, "key", None) == key:
                return value
        raise KeyError(key)

    def dismiss_blocking(self, screen=None) -> bool:
        """关闭会挡住后续操作的弹窗（目前是宝箱奖励弹窗）。"""
        if not self.reward_modal.visible(screen):
            return False
        log.info("检测到宝箱奖励弹窗，点 X 关闭")
        self.reward_modal.dismiss()
        return True
