# -*- coding: utf-8 -*-
"""直播形态广告（实测落在 PhotoDetailActivity + live_audience_plugin）。

没有 ``video_countdown``，观看约 30 秒后右上角才出现关闭按钮；
按返回键通常退不出去，必须点 X。
"""
from __future__ import annotations

from .. import config
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class LiveModule(BaseModule):
    id = ModuleId.LIVE
    priority = 80

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        signals = []
        for n in screen.nodes:
            if n.rid in config.AD_LIVE_CLOSE_RIDS:
                signals.append(f"rid:{n.rid}")
                break
        if "live_audience_plugin" in screen.xml:
            signals.append("text:live_audience_plugin")

        if not signals:
            return None
        return ModuleMatch(self.id, 80, signals)
