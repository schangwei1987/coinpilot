# -*- coding: utf-8 -*-
"""普通视频推荐流（看视频任务所在的模块）。

优先用红包进度挂件识别；挂件偶尔不渲染，此时用视频流特征控件兜底，
并且必须在前台 HomeActivity 里，避免把任务中心 WebView 误判成视频流。
"""
from __future__ import annotations

from .. import config
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class VideoFeedModule(BaseModule):
    id = ModuleId.VIDEO_FEED
    priority = 55

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.find_desc(config.RED_PACKET_DESC) is not None:
            return ModuleMatch(self.id, 56, [f"desc:{config.RED_PACKET_DESC}"])

        if screen.pkg != config.APP_PACKAGE or "HomeActivity" not in screen.activity:
            return None

        hints = [h for h in config.FEED_HINTS if h in screen.xml]
        if not hints:
            return None
        return ModuleMatch(self.id, 52, [f"feed_hint:{h}" for h in hints])
