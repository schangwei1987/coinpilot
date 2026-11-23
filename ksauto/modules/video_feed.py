# -*- coding: utf-8 -*-
"""普通视频推荐流（看视频任务所在的模块）。

优先用红包进度挂件识别；挂件偶尔不渲染，此时用视频流特征控件兜底，
并且必须在前台 HomeActivity 里，避免把任务中心 WebView 误判成视频流。
"""
from __future__ import annotations

import logging
import time

from .. import config
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch

log = logging.getLogger(__name__)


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

    def leave_step(self, nav) -> bool:
        """退出视频流：优先点底部「去赚钱」，其次按返回。

        在 HomeActivity 里识别不到底栏时先等转场稳定；此时按返回会直接
        退出应用，所以不能按。
        """
        screen = nav.snapshot()
        for node in screen.nodes:
            if (config.START_TAB_DESC in node.label
                    and node.clickable and node.bounds):
                log.info("当前在看视频页，切换到「去赚钱」")
                nav.device.click_bounds(node.bounds)
                time.sleep(2.0)
                return True

        if (screen.pkg == config.APP_PACKAGE
                and "HomeActivity" in screen.activity):
            # 转场/广告期间短暂识别不到底栏，等界面稳定
            time.sleep(2.0)
            return False

        nav.device.press_back()
        time.sleep(1.5)
        return True
