# -*- coding: utf-8 -*-
"""通用 H5 / 活动页兜底模块。

快手内除任务中心、视频流、广告页之外的页面（收益页、金币商城、
活动落地页等）。识别得分低，任何已知模块命中时都会让位。
Phase 2 里它的退出策略是「先找右上角关闭，再按返回」。
"""
from __future__ import annotations

from .. import config
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class ActivityPageModule(BaseModule):
    id = ModuleId.ACTIVITY_PAGE
    priority = 30

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None
        return ModuleMatch(self.id, 30, ["app_foreground"])
