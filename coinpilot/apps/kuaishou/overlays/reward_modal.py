# -*- coding: utf-8 -*-
"""奖励弹窗叠加控件。

目前识别两类：

- 宝箱领取后的「开宝箱奖励已到账」弹窗：右上角是匿名 Image，只能用
  位置/class 定位，且不能用返回键关闭；
- 通用 ``close_view`` 弹窗（由调用方显式选择）。

它只负责关弹窗，不负责领取；领取仍由任务/宝箱控件驱动。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....overlays.base import BaseOverlay

log = logging.getLogger(__name__)


class RewardModalOverlay(BaseOverlay):
    key = "reward_modal"

    def __init__(self, device, close_button):
        self.device = device
        self.close_button = close_button

    def detect(self, screen: Screen) -> bool:
        return self.visible(screen)

    def visible(self, screen: Screen = None) -> bool:
        screen = screen or Screen.capture(self.device)
        return config.CHEST_REWARD_TITLE in screen.xml

    def dismiss(self, timeout: float = None) -> bool:
        """点右上角 X 直到奖励弹窗标题消失。"""
        timeout = config.CHEST_CLOSE_TIMEOUT if timeout is None else timeout

        def step():
            if not self.visible():
                return True
            cand = self.close_button.find(kinds=("anonymous",))
            if cand is not None:
                self.close_button.click(cand)
                time.sleep(config.CLOSE_TAP_WAIT)
            return None

        return bool(timing.poll(step, timeout, interval=0.5,
                                desc="关闭奖励弹窗"))
