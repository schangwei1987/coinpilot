# -*- coding: utf-8 -*-
"""广告视频流（PhotoDetailActivity + 左上角进度环 + X/Y 计数）。

与直播广告共用 PhotoDetailActivity，所以识别必须看锚点：
``icon_container``（进度环）或 ``award_shopping_count_text_view``（X/Y）。
得分略高于直播，保证同帧两者都命中时优先识别为广告视频流。
"""
from __future__ import annotations

import re
import time

from .. import config, timing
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

    def leave_step(self, nav) -> bool:
        """退出广告视频流。

        新形态：左上角 video_close_icon → 「别走」挽留框 → close_view；
        旧形态：按返回 → 挽留框 → close_view。
        领取 toast 期间顶栏会消失约 2 秒，所以等关闭按钮恢复再判定。
        """
        screen = nav.snapshot()
        close = nav.overlays.close_button

        # 1) 挽留框 / 「再看1个」弹窗
        cand = close.find(screen=screen, kinds=("close_view",))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True

        # 2) 新形态：左上角 video_close_icon
        is_feed = (screen.find_rid(config.AD_VIDEO_FEED_ROOT_RID) is not None
                   or screen.find_rid(config.AD_VIDEO_FEED_PLAYER_RID) is not None)
        if is_feed:
            cand = close.find(screen=screen, kinds=("feed_rid",))
            if cand is not None:
                close.click(cand)
                time.sleep(1.5)
                return True
            bounds = timing.poll(
                lambda: nav.device.find_bounds_by_resource_id(
                    config.AD_VIDEO_FEED_CLOSE_RID),
                config.AD_VIDEO_FEED_CLOSE_WAIT, interval=0.5,
                desc="等待广告视频关闭按钮")
            if bounds is not None:
                nav.device.click_bounds(bounds)
                time.sleep(1.5)
                return True

        # 3) 旧形态，或关闭控件异常：返回键唤起挽留框，再轮询 close_view。
        #    弹窗动画约 1~2 秒，不能连续按返回（会把挽留框按掉）。
        nav.device.press_back()
        time.sleep(1.0)
        cand = timing.poll(lambda: close.find(kinds=("close_view",)),
                           config.AD_POPUP_TIMEOUT, interval=0.5,
                           desc="等待广告视频挽留弹窗")
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
        return True
