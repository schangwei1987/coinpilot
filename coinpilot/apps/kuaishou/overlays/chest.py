# -*- coding: utf-8 -*-
"""任务中心宝箱叠加控件。

宝箱挂件在无障碍树里：
  可领取：text="点击领176"，clickable=true
  倒计时：text="19:55 领58"（不可领取）

领取后的奖励弹窗由 ``RewardModalOverlay`` 负责关闭（匿名右上角 X）。
"""
from __future__ import annotations

import logging

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....overlays.base import BaseOverlay

log = logging.getLogger(__name__)


class ChestOverlay(BaseOverlay):
    key = "chest"

    def __init__(self, device, reward_modal=None):
        self.device = device
        self.reward_modal = reward_modal

    def detect(self, screen: Screen) -> bool:
        return self.find_claim(screen) is not None

    # ---------- 宝箱入口 ----------
    def find_claim(self, screen: Screen = None):
        """找「点击领XXX」的宝箱按钮；没有可领取宝箱返回 None。"""
        screen = screen or Screen.capture(self.device)
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            text = node.text.strip()
            if not text.startswith(config.CHEST_CLAIM_PREFIX):
                continue
            if not any(ch.isdigit() for ch in text):
                continue
            x1, y1, x2, y2 = node.bounds
            if x2 <= x1 or y2 <= y1:
                continue
            return node.bounds
        return None

    def claim_text(self, screen: Screen = None) -> str:
        """可领取宝箱的文案（如「点击领176」）；没有返回 ""。"""
        screen = screen or Screen.capture(self.device)
        for node in screen.nodes:
            text = node.text.strip()
            if node.clickable and text.startswith(config.CHEST_CLAIM_PREFIX):
                return text
        return ""

    # ---------- 奖励弹窗 ----------
    def reward_visible(self, screen: Screen = None) -> bool:
        screen = screen or Screen.capture(self.device)
        return config.CHEST_REWARD_TITLE in screen.xml

    def wait_reward(self, timeout: float = None) -> bool:
        timeout = config.CHEST_REWARD_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.reward_visible, timeout, interval=0.5,
                                 desc="等待宝箱奖励弹窗")

    def close_reward(self, timeout: float = None) -> bool:
        """点 X 关闭奖励弹窗，直到标题消失。"""
        if self.reward_modal is not None:
            return self.reward_modal.dismiss(timeout)
        return not self.reward_visible()
