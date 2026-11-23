# -*- coding: utf-8 -*-
"""奖励视频页（AwardVideoPlayActivity）：看广告得金币的普通形态。

左上角 ``video_countdown`` 先显示「Xs后可领取」，结束后变成「已成功领取」。
"""
from __future__ import annotations

import time

from .. import config, timing
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class AdVideoModule(BaseModule):
    id = ModuleId.AD_VIDEO
    priority = 75

    def detect(self, screen: Screen) -> ModuleMatch | None:
        in_activity = (screen.pkg == config.APP_PACKAGE
                       and config.AD_ACTIVITY_HINT in screen.activity)
        node = screen.find_rid(config.AD_COUNTDOWN_RID)

        if node is not None:
            text = (node.text or "").strip()
            signals = [f"rid:{config.AD_COUNTDOWN_RID}"]
            if any(h in text for h in config.AD_VALID_HINTS):
                signals.append(f"text:{text}")
            return ModuleMatch(self.id, 78 if in_activity else 70, signals)

        if in_activity:
            # Activity 已进入但倒计时控件还没渲染出来
            return ModuleMatch(self.id, 55,
                               [f"activity:{config.AD_ACTIVITY_HINT}"])
        return None

    def leave_step(self, nav) -> bool:
        """退出奖励视频页：点挽留框 close_view，没有就按一次返回再轮询。

        按返回会弹出「再看1个」挽留框，弹窗动画约 1~2 秒，所以按完必须
        轮询 close_view 而不是继续按返回——连续按返回会把刚弹出的挽留框
        按掉，导致一直退不出去。
        """
        close = nav.overlays.close_button

        cand = close.find(kinds=("close_view",))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True

        nav.device.press_back()
        time.sleep(1.0)
        cand = timing.poll(lambda: close.find(kinds=("close_view",)),
                           config.AD_POPUP_TIMEOUT, interval=0.5,
                           desc="等待广告挽留弹窗")
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
        return True
