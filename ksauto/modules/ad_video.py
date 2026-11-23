# -*- coding: utf-8 -*-
"""奖励视频页（AwardVideoPlayActivity）：看广告得金币的普通形态。

左上角 ``video_countdown`` 先显示「Xs后可领取」，结束后变成「已成功领取」。
"""
from __future__ import annotations

from .. import config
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
