# -*- coding: utf-8 -*-
"""「惊喜活动 金币不停」页：无倒计时的全屏活动页。

实测仍是 ``AwardVideoPlayActivity``，大标题是图片，但
「完成全部任务可得」「金币会场」「到底啦！」在无障碍树里。
右上角是「广告 | ✕」胶囊，点它再关确认弹窗即可退出。
"""
from __future__ import annotations

import time

from .. import spec as config
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId


class SurpriseActivityModule(BaseModule):
    id = ModuleId.SURPRISE_ACTIVITY
    priority = 74

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        # 有有效倒计时就说明是普通广告，不是活动页
        countdown = screen.find_rid(config.AD_COUNTDOWN_RID)
        if countdown is not None and any(
                h in (countdown.text or "") for h in config.AD_VALID_HINTS):
            return None

        hits = [h for h in config.AD_SURPRISE_HINTS
                if screen.contains_text(h)]
        if not hits:
            return None
        return ModuleMatch(self.id, 82, [f"text:{h}" for h in hits])

    def leave_step(self, nav) -> bool:
        """退出惊喜活动页：确认框 close_view → 「广告 | ✕」胶囊 → 返回。"""
        close = nav.overlays.close_button

        cand = close.find(kinds=("close_view",))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True

        cand = close.find(kinds=("surprise",))
        if cand is not None:
            close.click(cand)
            time.sleep(1.5)
            return True

        nav.device.press_back()
        time.sleep(1.5)
        return True
