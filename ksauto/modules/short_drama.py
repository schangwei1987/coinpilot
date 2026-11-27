# -*- coding: utf-8 -*-
"""短剧频道（看短剧领金币任务的基础页面）。

进入方式
    任务中心「日常任务」→「看短剧领金币」→「去领取」。点击后可能直接进入
    短剧频道，也可能先出现「观看完整短剧，继续领金币」按钮；两者都在
    ``TaskCenter`` 的入口状态机里处理。

识别
    不看 Activity：短剧频道可能落在 ``HomeActivity``，也可能落在
    ``PhotoDetailActivity``。唯一稳定锚点是左上角的 ``text="看短剧"``
    小控件；剧集结束时底部还会出现「观看完整短剧，继续领金币」。
    普通视频流的「暂停视频/未点赞/评论/分享」在短剧页同样存在，所以短剧
    得分必须高于 ``VIDEO_FEED``。

退出
    短剧频道没有底部「去赚钱」标签。返回时会出现「确定要离开吗」挽留弹窗，
    必须点「狠心离开」才真正回到任务中心；直接按返回只会退到上一集/频道页。
"""
from __future__ import annotations

import logging
import time

from .. import config, timing
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch

log = logging.getLogger(__name__)

# 控件必须在屏幕左上角，避免把别处的「看短剧」文案误当成进度控件
_WIDGET_X_RATIO = 0.35
_WIDGET_Y_RATIO = 0.45


def _screen_size(screen: Screen):
    """从控件树估算屏幕尺寸（根节点的 bounds 就是整屏）。"""
    w = h = 0
    for node in screen.nodes:
        b = node.bounds
        if not b:
            continue
        w = max(w, b[2])
        h = max(h, b[3])
    # 单测/转场时的残缺层级没有整屏根节点，用实机分辨率兜底
    return (w if w >= 720 else 1080), (h if h >= 1280 else 2340)


def find_drama_widget(screen: Screen):
    """左上角「看短剧」控件节点；没有返回 None。"""
    w, h = _screen_size(screen)
    for node in screen.nodes:
        if node.text.strip() != config.SHORT_DRAMA_WIDGET_TEXT or not node.bounds:
            continue
        x1, y1, x2, y2 = node.bounds
        if x1 < w * _WIDGET_X_RATIO and y2 < h * _WIDGET_Y_RATIO:
            return node
    return None


def find_drama_cta(screen: Screen):
    """剧集结束后的「观看完整短剧，继续领金币」按钮节点；没有返回 None。"""
    for node in screen.nodes:
        if config.SHORT_DRAMA_CTA_HINT in node.text and node.bounds:
            return node
    return None


class ShortDramaModule(BaseModule):
    id = ModuleId.SHORT_DRAMA
    priority = 50

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        widget = find_drama_widget(screen)
        if widget is not None:
            return ModuleMatch(self.id, 70,
                               [f"text:{config.SHORT_DRAMA_WIDGET_TEXT}"])

        # 剧集结束时控件仍在；这里兜底「只有 CTA、控件暂时没渲染」的转场
        cta = find_drama_cta(screen)
        if cta is not None:
            return ModuleMatch(self.id, 62,
                               [f"text:{config.SHORT_DRAMA_CTA_HINT}"])
        return None

    def leave_step(self, nav) -> bool:
        """退出短剧页：挽留弹窗 → 顶部返回 → 返回键。

        返回时会弹「确定要离开吗」；必须点「狠心离开」，否则会一直停在
        短剧频道。弹窗文字在无障碍树里，可直接按 bounds 点击。
        """
        screen = nav.snapshot()

        leave = None
        for node in screen.nodes:
            label = node.text + " " + node.desc
            if config.SHORT_DRAMA_LEAVE_TEXT in label and node.bounds:
                leave = node
                break
        if leave is not None:
            log.info("短剧页挽留弹窗：点击「%s」", config.SHORT_DRAMA_LEAVE_TEXT)
            nav.device.click_bounds(leave.bounds)
            time.sleep(1.5)
            return True

        w, h = _screen_size(screen)
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if "返回" not in node.desc and "返回" not in node.text:
                continue
            x1, y1, x2, y2 = node.bounds
            if x1 < w * 0.25 and y2 < h * 0.30:
                nav.device.click_bounds(node.bounds)
                time.sleep(1.5)
                return True

        nav.device.press_back()
        time.sleep(1.5)
        return True


class ShortDramaView:
    """短剧频道操作门面：控件/进度/结束按钮。

    进度弧是当前剧集的播放进度（约 60~70 秒填满，切集归零），由
    ``ShortDramaRingOverlay.measure`` 读取；无进展/播完由任务用
    ``FeedSampler`` 判定。
    """

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav
        self.ring = nav.overlays.drama_ring

    # ---------- 识别 ----------
    def is_visible(self) -> bool:
        """短剧页：左上角「看短剧」控件存在。"""
        return self.ring.visible()

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = config.SHORT_DRAMA_ENTER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_visible, timeout, interval=0.5,
                                 desc="等待短剧页出现")

    def cta_node(self, screen: Screen = None):
        return find_drama_cta(screen or Screen.capture(self.device))

    def has_cta(self) -> bool:
        return self.cta_node() is not None

    # ---------- 进度 ----------
    def bounds(self, screen: Screen = None):
        return self.ring.bounds(screen)

    def progress(self, bounds=None, screen: Screen = None):
        """当前剧集进度弧角度（0~360°）；控件不可见返回 None。"""
        return self.ring.measure(bounds, screen)

    # ---------- 动作 ----------
    def tap_cta(self) -> bool:
        """点击「观看完整短剧，继续领金币」（剧集结束后的继续按钮）。"""
        node = self.cta_node()
        if node is None:
            return False
        log.info("点击「%s」@ %s", config.SHORT_DRAMA_CTA_HINT, node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(1.5)
        return True
