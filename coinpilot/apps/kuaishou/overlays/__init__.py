# -*- coding: utf-8 -*-
"""快手叠加控件注册表。

所有页面共用同一份控件实例，保证「找 X」「找入口」「读倒计时」只有一种实现。
"""
from __future__ import annotations

import logging

from .. import spec as config
from ....overlays.base import BaseOverlay
from .chest import ChestOverlay
from .close_button import CloseButtonOverlay, CloseCandidate
from .countdown import CountdownOverlay
from .daily_task_entry import DailyTaskEntryOverlay
from .hot_drama_countdown import HotDramaCountdownOverlay
from .novel_popups import NovelPopupGuard
from .progress_ring import ProgressRingOverlay
from .reward_modal import RewardModalOverlay
from .short_drama_popups import ShortDramaPopupGuard
from .short_drama_ring import ShortDramaRingOverlay
from .task_center_popups import (
    DEFAULT_POPUP_RULES, PopupRule, TaskCenterPopupGuard, UNKNOWN_POPUP_RULE)

log = logging.getLogger(__name__)

__all__ = [
    "BaseOverlay",
    "ChestOverlay",
    "CloseButtonOverlay",
    "CloseCandidate",
    "CountdownOverlay",
    "DailyTaskEntryOverlay",
    "HotDramaCountdownOverlay",
    "NovelPopupGuard",
    "OverlayRegistry",
    "DEFAULT_POPUP_RULES",
    "PopupRule",
    "ProgressRingOverlay",
    "RewardModalOverlay",
    "ShortDramaPopupGuard",
    "ShortDramaRingOverlay",
    "TaskCenterPopupGuard",
    "UNKNOWN_POPUP_RULE",
]


class OverlayRegistry:
    def __init__(self, device):
        self.device = device
        self.close_button = CloseButtonOverlay(device)
        self.reward_modal = RewardModalOverlay(device, self.close_button)
        self.daily_task_entry = DailyTaskEntryOverlay(device)
        self.chest = ChestOverlay(device, self.reward_modal)
        self.countdown = CountdownOverlay(device)
        self.video_ring = ProgressRingOverlay(
            device, desc=config.RED_PACKET_DESC,
            default_bounds=config.DEFAULT_RED_PACKET_BOX)
        self.drama_ring = ShortDramaRingOverlay(device)
        self.hot_drama_countdown = HotDramaCountdownOverlay(device)
        self.task_center_popups = TaskCenterPopupGuard(
            device, self.close_button)
        self.novel_popups = NovelPopupGuard(device, self.close_button)
        self.short_drama_popups = ShortDramaPopupGuard(device, self.close_button)

    def __getitem__(self, key: str):
        for value in vars(self).values():
            if isinstance(value, BaseOverlay) and value.key == key:
                return value
        # 非 BaseOverlay 子类（DailyTaskEntryOverlay）也按 key 暴露
        for value in vars(self).values():
            if getattr(value, "key", None) == key:
                return value
        raise KeyError(key)

    def dismiss_blocking(self, screen=None, task_center: bool = False,
                         visual: bool = True) -> bool:
        """关闭会挡住后续操作的弹窗。

        - 宝箱奖励弹窗：全局兜底，返回 True 表示曾尝试关闭并应重新快照；
        - ``task_center=True``：额外清理任务中心入口弹窗（调用方确认当前
          处于任务中心上下文时才开启，避免误关其它页面的弹窗）。
        """
        if self.reward_modal.visible(screen):
            log.info("检测到宝箱奖励弹窗，点 X 关闭")
            self.reward_modal.dismiss()
            return True
        if not task_center:
            return False
        guard = self.task_center_popups
        match = guard.detect(screen, visual=visual)
        if match is None:
            return False
        guard.clear(screen=screen, settle=0.0, visual=visual)
        return guard.last_cleared_count > 0

    def clear_task_center_popups(self, screen=None, timeout: float = None,
                                 settle: float = None,
                                 visual: bool = True,
                                 incident=None) -> bool:
        """清空任务中心入口弹窗；返回是否已无阻塞弹窗。"""
        return self.task_center_popups.clear(
            screen=screen, timeout=timeout, settle=settle,
            visual=visual, incident=incident)
