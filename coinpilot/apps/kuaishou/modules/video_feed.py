# -*- coding: utf-8 -*-
"""普通视频推荐流（看视频任务所在的模块）。

优先用红包进度挂件识别；挂件偶尔不渲染，此时用视频流特征控件兜底，
并且必须在前台 HomeActivity 里，避免把任务中心 WebView 误判成视频流。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def _bottom_tab_node(screen: Screen, label: str):
    """底部导航栏标签节点；排除侧边栏里同名但不可见的节点。

    首页的侧边栏（``sideBarScroller``）里也有「去赚钱」，它的 bounds 在
    屏幕上方，先于底部标签出现在控件树里；直接取第一个匹配会点到隐藏
    的侧边栏节点，导致反复点不到任务中心。
    """
    h = max((n.bounds[3] for n in screen.nodes if n.bounds), default=0)
    if h < 1280:
        h = 2340
    candidates = []
    for node in screen.nodes:
        if not (label in node.label and node.clickable and node.bounds):
            continue
        x1, y1, x2, y2 = node.bounds
        if (y1 + y2) / 2.0 >= h * 0.85:
            candidates.append(node)
    if not candidates:
        return None
    return max(candidates, key=lambda n: n.bounds[3])


class VideoFeedModule(BaseModule):
    id = ModuleId.VIDEO_FEED
    priority = 55

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.find_desc(config.RED_PACKET_DESC) is not None:
            return ModuleMatch(self.id, 56, [f"desc:{config.RED_PACKET_DESC}"])

        if screen.pkg != config.APP_PACKAGE or "HomeActivity" not in screen.activity:
            return None

        hints = [h for h in config.FEED_HINTS if screen.contains_text(h)]
        if not hints:
            return None
        return ModuleMatch(self.id, 52, [f"feed_hint:{h}" for h in hints])

    def leave_step(self, nav) -> bool:
        """退出视频流：优先点底部「去赚钱」，其次按返回。

        在 HomeActivity 里识别不到底栏时先等转场稳定；此时按返回会直接
        退出应用，所以不能按。
        """
        screen = nav.snapshot()
        tab = _bottom_tab_node(screen, config.START_TAB_DESC)
        if tab is not None:
            log.info("当前在看视频页，切换到「去赚钱」")
            nav.device.click_bounds(tab.bounds)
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
        tab = _bottom_tab_node(screen, config.HOME_TAB_DESC)
        return tab.bounds if tab is not None else None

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

    # ---------- 活动任务挂件（宝箱奖励视频等） ----------
    def task_pendant_text(self, screen: Screen = None) -> str:
        """右侧任务挂件 ``pendant_task_status`` 的文案（已去空白）。

        实测宝箱奖励视频显示 ``00:17``；部分版本会显示 ``倒计时 04:55``。
        挂件不存在时返回空字符串。
        """
        screen = screen or self.nav.snapshot()
        node = screen.find_rid(config.CHEST_VIDEO_PENDANT_RID)
        if node is None:
            return ""
        return re.sub(r"\s+", "", node.text or "")

    def task_pendant_seconds(self, screen: Screen = None):
        """挂件倒计时 ``mm:ss`` → 剩余秒数；不是倒计时返回 None。"""
        m = re.fullmatch(config.CHEST_VIDEO_COUNTDOWN_RE,
                         self.task_pendant_text(screen))
        if not m:
            return None
        return int(m.group(1)) * 60 + int(m.group(2))

    def task_pendant_done(self, screen: Screen = None) -> bool:
        """倒计时结束后的「已完成」状态。"""
        text = self.task_pendant_text(screen)
        return any(text.startswith(hint)
                   for hint in config.CHEST_VIDEO_DONE_TEXTS)

    def task_pendant_bounds(self, screen: Screen = None):
        """可点击的任务挂件容器 bounds；挂件不存在返回 None。"""
        screen = screen or self.nav.snapshot()
        node = screen.find_rid(config.CHEST_VIDEO_PENDANT_CONTAINER_RID)
        if node is None or not node.bounds:
            node = screen.find_rid(config.CHEST_VIDEO_PENDANT_RID)
        return node.bounds if node is not None else None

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
