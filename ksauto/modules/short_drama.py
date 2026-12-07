# -*- coding: utf-8 -*-
"""短剧频道 / 短剧详情页（看短剧领金币任务的基础页面）。

两条进入路径
    1. 任务中心「日常任务」→「看短剧领金币」→「去领取」。进入短剧频道
       （HomeActivity），左上角有「看短剧」红包控件，胶囊外圈黄色进度弧
       就是领金币进度。**只有这条路径有「看短剧」/领金币控件**。
    2. 任意信息流左下角「看全集」→ 短剧详情页（PhotoDetailActivity）。
       这条路径没有「看短剧」控件，用「第N集」/「全M集」判断进度。

识别
    短剧频道可能落在 ``HomeActivity``，详情页落在 ``PhotoDetailActivity``，
    两者都还带着普通视频流的「暂停视频/未点赞/评论/分享」，所以识别不能
    只看 Activity：
    - 左上角 ``text="看短剧"``（准确命中领金币控件，70 分）；
    - 详情页标题 ``nasa_detail_title_serial_info``（无控件时的主锚点，68 分）；
    - ``element_caption_label`` 的「第N集」（66 分）；
    - 底部/浮层「…完整短剧…继续…」按钮（62 分兜底）。

切集与分享浮层
    当前集播完时 App 可能先切到广告/推荐视频（仍是 ``PhotoDetailActivity``，
    底部提示「上滑继续观看短剧」），详情页锚点会消失；上滑即可回到下一集，
    这不是本剧结束。该页面上的点击/上滑**必须**走 adb（``input tap`` /
    ``input swipe``）：uiautomator2 的注入式手势会被识别成长按，弹出
    「分享给朋友」浮层（分享到微信/不感兴趣/举报/倍速），浮层会盖住
    标题和集数锚点，「看全集」等点击也会被吃掉（见 ``Device.tap`` /
    ``Device.swipe``）。

完成
    左上角红包控件文案从「看短剧」变成「查看收益」时，说明今日短剧任务
    已完成；``find_earnings_widget`` / ``ShortDramaView.reward_finished``
    负责识别，任务据此立即结束，不再切换下一部短剧。

退出
    短剧频道没有底部「去赚钱」标签。返回时会出现「确定要离开吗」挽留弹窗，
    必须点「狠心离开」才真正回到任务中心；详情页按一次返回则回到信息流。
"""
from __future__ import annotations

import logging
import re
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


def _find_top_left_text(screen: Screen, text: str):
    w, h = _screen_size(screen)
    for node in screen.nodes:
        if node.text.strip() != text or not node.bounds:
            continue
        x1, y1, x2, y2 = node.bounds
        if x1 < w * _WIDGET_X_RATIO and y2 < h * _WIDGET_Y_RATIO:
            return node
    return None


def find_drama_widget(screen: Screen):
    """左上角「看短剧」领金币控件节点；没有返回 None。"""
    return _find_top_left_text(screen, config.SHORT_DRAMA_WIDGET_TEXT)


def find_earnings_widget(screen: Screen):
    """左上角红包控件变成「查看收益」时的节点；没有返回 None。

    这是短剧任务的**完成状态**：红包不再显示「看短剧」和进度弧，而是
    「查看收益」，此时应结束任务。
    """
    return _find_top_left_text(screen, config.SHORT_DRAMA_EARNINGS_TEXT)


def find_drama_cta(screen: Screen):
    """「查看完整短剧继续计时」/「观看完整短剧，继续领金币」按钮节点。"""
    for node in screen.nodes:
        label = node.text + " " + node.desc
        if config.SHORT_DRAMA_CTA_HINT in label and node.bounds:
            return node
    return None


def find_share_panel(screen: Screen):
    """详情页「分享给朋友」浮层节点；没有返回 None。

    浮层由长按视频/注入式 swipe 触发，会盖住标题和集数锚点。它不是
    「离开详情页」，关掉后应继续观看。
    """
    node = screen.find_rid(config.SHORT_DRAMA_SHARE_PANEL_RID)
    if node is not None:
        return node
    for n in screen.nodes:
        if n.text.strip() == config.SHORT_DRAMA_SHARE_PANEL_TEXT:
            return n
    return None


def find_full_series(screen: Screen):
    """信息流左下角「看全集」按钮节点；没有返回 None。"""
    for node in screen.nodes:
        if node.text.strip() == config.SHORT_DRAMA_FULL_SERIES_TEXT and node.bounds:
            return node
    return None


def find_episode_node(screen: Screen):
    """详情页「第N集｜…」节点；没有返回 None。"""
    for node in screen.nodes:
        if (node.rid == config.SHORT_DRAMA_CAPTION_RID
                and re.search(config.SHORT_DRAMA_EPISODE_RE, node.text)):
            return node
    return None


def has_episode_info(screen: Screen) -> bool:
    """是否有详情页集数锚点（无 rid 的换肤/转场用双锚点兜底）。

    信息流底部也有「第N集 / 全M集」（``tube_panel_episode_name``），
    必须先排除，否则会把信息流误判成详情页。
    """
    if screen.find_rid(config.SHORT_DRAMA_FEED_EPISODE_RID) is not None:
        return False
    if find_episode_node(screen) is not None:
        return True
    has_episode = any(re.search(config.SHORT_DRAMA_EPISODE_RE, n.text)
                      for n in screen.nodes)
    has_total = any(re.search(config.SHORT_DRAMA_TOTAL_RE, n.text)
                    for n in screen.nodes)
    return has_episode and has_total


def _episode_number(text: str):
    m = re.search(config.SHORT_DRAMA_EPISODE_RE, text or "")
    return int(m.group(1)) if m else None


def _total_number(text: str):
    m = re.search(config.SHORT_DRAMA_TOTAL_RE, text or "")
    return int(m.group(1)) if m else None


def find_episode(screen: Screen):
    """当前集数 / 总集数；解析不到的部分返回 None。"""
    current = total = None

    caption = None
    for node in screen.nodes:
        if node.rid == config.SHORT_DRAMA_CAPTION_RID:
            caption = node
            break
    if caption is not None:
        current = _episode_number(caption.text)
    if current is None:
        for node in screen.nodes:
            current = _episode_number(node.text)
            if current is not None:
                break

    for node in screen.nodes:
        if node.rid == config.SHORT_DRAMA_TOTAL_RID:
            total = _total_number(node.text)
            if total is not None:
                break
    if total is None:
        for node in screen.nodes:
            total = _total_number(node.text)
            if total is not None:
                break
    return current, total


def find_drama_title(screen: Screen):
    """详情页顶部的短剧标题；没有返回 None。"""
    for node in screen.nodes:
        if node.rid == config.SHORT_DRAMA_DETAIL_TITLE_RID:
            text = node.text.strip()
            if text:
                return text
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

        # 任务已完成：红包控件变成「查看收益」，页面上仍有短剧内容
        earnings = find_earnings_widget(screen)
        if earnings is not None:
            return ModuleMatch(self.id, 70,
                               [f"text:{config.SHORT_DRAMA_EARNINGS_TEXT}"])

        # 没有红包控件（信息流「看全集」进入）时，用详情页标题/集数识别
        title = find_drama_title(screen)
        if title is not None:
            return ModuleMatch(self.id, 68,
                               [f"rid:{config.SHORT_DRAMA_DETAIL_TITLE_RID}"])
        if has_episode_info(screen):
            return ModuleMatch(self.id, 66,
                               ["text:第N集"])

        # 剧集结束/计时上限浮层的兜底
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
    """短剧页操作门面：控件/进度/集数/「看全集」入口。

    进度弧是当前剧集/奖励周期的播放进度，由
    ``ShortDramaRingOverlay.measure`` 读取；没有「看短剧」控件时（信息流
    「看全集」进入的详情页）改用「第N集」变化判断播放进度。
    """

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav
        self.ring = nav.overlays.drama_ring

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_visible(self, screen: Screen = None) -> bool:
        """短剧频道：左上角「看短剧」领金币控件存在。"""
        return self.ring.visible(screen)

    def has_widget(self, screen: Screen = None) -> bool:
        """当前页是否有「看短剧」领金币控件（只有任务入口才有）。"""
        return self.ring.visible(screen)

    def reward_finished(self, screen: Screen = None) -> bool:
        """红包控件是否已变成「查看收益」——短剧任务完成，应结束。"""
        return find_earnings_widget(screen or self.snapshot()) is not None

    def share_panel(self, screen: Screen = None):
        return find_share_panel(screen or self.snapshot())

    def has_share_panel(self, screen: Screen = None) -> bool:
        return self.share_panel(screen) is not None

    def dismiss_share_panel(self) -> bool:
        """按返回关闭「分享给朋友」浮层；没有浮层返回 False。"""
        if not self.has_share_panel():
            return False
        log.info("出现「%s」浮层，按返回关闭后继续观看",
                 config.SHORT_DRAMA_SHARE_PANEL_TEXT)
        self.device.press_back()
        time.sleep(1.2)
        return True

    def in_detail(self, screen: Screen = None) -> bool:
        """是否在短剧详情页（有标题/集数锚点）。"""
        screen = screen or self.snapshot()
        if find_drama_title(screen) is not None:
            return True
        return has_episode_info(screen)

    def is_drama_page(self, screen: Screen = None) -> bool:
        screen = screen or self.snapshot()
        return self.is_visible(screen) or self.in_detail(screen)

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = config.SHORT_DRAMA_ENTER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_drama_page, timeout, interval=0.5,
                                 desc="等待短剧页出现")

    def wait_detail(self, timeout: float = None) -> bool:
        timeout = (config.SHORT_DRAMA_FULL_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.in_detail, timeout, interval=0.5,
                                 desc="等待短剧详情页")

    def wait_left_detail(self, timeout: float = None) -> bool:
        timeout = (config.SHORT_DRAMA_NEXT_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(lambda: not self.in_detail(), timeout,
                                 interval=0.5, desc="退出短剧详情页")

    def title(self, screen: Screen = None):
        return find_drama_title(screen or self.snapshot())

    def episode(self, screen: Screen = None):
        """(当前集数, 总集数)；解析不到的部分为 None。"""
        return find_episode(screen or self.snapshot())

    def end_hint(self, screen: Screen = None) -> bool:
        """页面是否出现「已完结/下一部」等剧终文案。"""
        screen = screen or self.snapshot()
        return any(hint in (node.text + node.desc)
                   for node in screen.nodes
                   for hint in config.SHORT_DRAMA_END_HINTS)

    def timer_capped(self, screen: Screen = None) -> bool:
        """是否出现「计时已达上限」。"""
        screen = screen or self.snapshot()
        return any(config.SHORT_DRAMA_TIMER_CAP_HINT in node.text
                   for node in screen.nodes)

    def cta_node(self, screen: Screen = None):
        return find_drama_cta(screen or Screen.capture(self.device))

    def has_cta(self, screen: Screen = None) -> bool:
        return self.cta_node(screen) is not None

    def full_series_node(self, screen: Screen = None):
        return find_full_series(screen or Screen.capture(self.device))

    def has_full_series(self, screen: Screen = None) -> bool:
        return self.full_series_node(screen) is not None

    # ---------- 进度 ----------
    def bounds(self, screen: Screen = None):
        return self.ring.bounds(screen)

    def progress(self, bounds=None, screen: Screen = None):
        """当前剧集进度弧角度（0~360°）；控件不可见/截图不可用返回 None。"""
        try:
            return self.ring.measure(bounds, screen)
        except Exception as e:
            log.debug("读取短剧进度弧失败（忽略）: %s", e)
            return None

    # ---------- 动作 ----------
    def enter_full_series(self, screen: Screen = None) -> bool:
        """点击信息流左下角「看全集」进入短剧详情页。"""
        node = self.full_series_node(screen)
        if node is None:
            # 信息流切换的瞬间旧快照可能没有按钮，重抓一次
            time.sleep(0.5)
            node = self.full_series_node()
        if node is None:
            return False
        log.info("点击「%s」@ %s", config.SHORT_DRAMA_FULL_SERIES_TEXT, node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(1.5)
        return self.wait_detail()

    def tap_cta(self, screen: Screen = None) -> bool:
        """点击「查看完整短剧继续计时」/「观看完整短剧，继续领金币」。"""
        node = self.cta_node(screen)
        if node is None:
            return False
        log.info("点击「%s」@ %s", config.SHORT_DRAMA_CTA_HINT, node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(1.5)
        return True

    def tap_center(self) -> None:
        """点视频中间：暂停/继续播放的兜底动作。"""
        w, h = self.device.window_size()
        self.device.tap(w // 2, h // 2)
        time.sleep(0.5)
