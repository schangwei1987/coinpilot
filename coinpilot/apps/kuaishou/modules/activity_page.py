# -*- coding: utf-8 -*-
"""通用 H5 / 活动页兜底模块。

快手内除任务中心、视频流、广告页之外的页面（收益页、金币商城、
活动落地页等）。识别得分低，任何已知模块命中时都会让位。
Phase 2 里它的退出策略是「先找右上角关闭，再按返回」。
"""
from __future__ import annotations

import time

from .. import spec as config
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId


class ActivityPageModule(BaseModule):
    id = ModuleId.ACTIVITY_PAGE
    priority = 30

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None
        return ModuleMatch(self.id, 30, ["app_foreground"])

    def leave_step(self, nav) -> bool:
        """退出 H5 / 活动页：先找 close_view 或具名关闭，再按返回。"""
        close = nav.overlays.close_button
        cand = close.find(kinds=("close_view", "label"))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True
        nav.device.press_back()
        time.sleep(1.5)
        return True
