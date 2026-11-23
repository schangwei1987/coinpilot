# -*- coding: utf-8 -*-
"""广告视频流（PhotoDetailActivity + 左上角进度环 + X/Y 计数）。

与直播广告共用 PhotoDetailActivity，所以识别必须看锚点：
``icon_container``（进度环）或 ``award_shopping_count_text_view``（X/Y）。
得分略高于直播，保证同帧两者都命中时优先识别为广告视频流。
"""
from __future__ import annotations

import re

from .. import config
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class AdVideoFeedModule(BaseModule):
    id = ModuleId.AD_VIDEO_FEED
    priority = 82

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        # 新形态（连续刷广告得金币）：PhotoDetailActivity + commercial_neo 播放器
        root = screen.find_rid(config.AD_VIDEO_FEED_ROOT_RID)
        player = screen.find_rid(config.AD_VIDEO_FEED_PLAYER_RID)
        if root is not None or player is not None:
            signals = []
            if root is not None:
                signals.append(f"rid:{config.AD_VIDEO_FEED_ROOT_RID}")
            if player is not None:
                signals.append(f"rid:{config.AD_VIDEO_FEED_PLAYER_RID}")
            if re.search(config.AD_VIDEO_FEED_COUNTDOWN_RE, screen.joined_text()):
                signals.append("countdown_text")
            return ModuleMatch(self.id, 86, signals)

        # 旧形态：左上角 icon_container + X/Y 计数
        ring = screen.find_rid(config.AD_VIDEO_WIDGET_RID)
        counter = screen.find_rid(config.AD_VIDEO_COUNTER_RID)
        if ring is None and counter is None:
            return None

        in_activity = config.AD_VIDEO_ACTIVITY_HINT in screen.activity
        signals = []
        if ring is not None:
            signals.append(f"rid:{config.AD_VIDEO_WIDGET_RID}")
        if counter is not None:
            signals.append(f"rid:{config.AD_VIDEO_COUNTER_RID}")
        if in_activity:
            signals.append(f"activity:{config.AD_VIDEO_ACTIVITY_HINT}")
        return ModuleMatch(self.id, 82 if in_activity else 76, signals)
