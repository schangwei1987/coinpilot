# -*- coding: utf-8 -*-
"""普通视频推荐流（看视频任务所在的模块）。

优先用红包进度挂件识别；挂件偶尔不渲染，此时用视频流特征控件兜底，
并且必须在前台 HomeActivity 里，避免把任务中心 WebView 误判成视频流。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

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


class VideoFeedView:
    """看视频任务页：普通推荐流 + 左上角红包进度挂件。"""

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav
        self.ring = nav.overlays.video_ring

    def is_visible(self) -> bool:
        return self.nav.identify().module is ModuleId.VIDEO_FEED

    def home_tab_bounds(self):
        """底部「首页」标签的 bounds；当前页面没有底栏时返回 None。"""
        screen = self.nav.snapshot()
        if screen.pkg != config.APP_PACKAGE:
            return None
        for node in screen.nodes:
            if (config.HOME_TAB_DESC in node.label
                    and node.clickable and node.bounds):
                return node.bounds
        return None

    def enter_from_home_tab(self) -> bool:
        """点底部「首页」直接进入视频流；已在视频流直接返回 True。"""
        if self.is_visible():
            return True

        bounds = self.home_tab_bounds()
        if bounds is None:
            log.warning("当前页面没有底部「首页」标签，无法直接进入视频流")
            return False

        log.info("点击底部「首页」进入视频流 @ %s", bounds)
        self.device.click_bounds(bounds)
        if timing.wait_until(self.is_visible, config.FEED_TIMEOUT,
                             interval=0.5, desc="等待视频流"):
            return True
        log.warning("点击「首页」后未识别到视频流")
        return False

    def has_widget(self) -> bool:
        """红包进度挂件是否真的渲染出来了。"""
        return self.ring.visible()

    def wait_widget(self, timeout: float = config.WIDGET_WAIT) -> bool:
        return timing.wait_until(self.has_widget, timeout, interval=0.5,
                                 desc="等待红包挂件渲染")

    def ring_bounds(self):
        """红包挂件的 bounds；取不到时用实机标定的默认值。"""
        return self.ring.bounds()

    def progress(self, bounds=None):
        """当前红包进度（圆弧角度 0~360）；进度环不可见返回 None。"""
        return self.ring.measure(bounds)

    def swipe_next(self) -> bool:
        """上滑切换下一个视频，并在转场/误入其它页面后恢复视频流。

        看视频任务和打卡视频子任务共用：上滑后页面可能短暂识别不到，
        也可能弹出详情/广告；先多等一会儿，仍不在视频流再按模块策略退出
        回视频流。退出流程不负责「进入任务」，失败由上层重新进入。
        """
        self.device.swipe_up()
        time.sleep(1.5)
        if self.is_visible():
            return True

        # 转场、广告、无线抖动都可能让页面短暂识别不到，先多等一会儿
        for _ in range(14):
            time.sleep(1.0)
            if self.is_visible():
                return True

        if self.nav is None:
            log.warning("没有 Navigator，无法自动恢复视频流")
            return False

        log.info("看视频页暂时不可见，按模块策略恢复")
        self.nav.leave(ModuleId.VIDEO_FEED, timeout=5.0)
        if self.is_visible():
            return True
        log.warning("滑动后在首页内未识别到视频页")
        return False
