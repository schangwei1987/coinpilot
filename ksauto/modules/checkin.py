# -*- coding: utf-8 -*-
"""打卡活动页（连续打卡白拿新款手机）。

入口
    任务中心列表「连续打卡白拿新款手机」→「去领取」，点击后在
    ``KwaiYodaWebViewActivity`` 里打开 H5 打卡活动页（标题
    「完成365天打卡任务 白拿好礼」）。

与任务中心顶部自绘区块不同，这个 H5 的文案**会进入无障碍树**，所以不需要
OCR / 视觉标定：

    「今日打卡任务」 + 「X/Y」        → 今日打卡子任务进度
    class=android.widget.Button       → 每个子任务行右侧的按钮
        待完成 text="去签到"（实测）/「去观看」……（以「去」开头）
        完成后 text="已完成"

组合任务
    每日签到只是第一个子任务；看广告、看视频等后续按需补进来时，仍然复用
    ``find_pending_buttons`` / ``CheckinView``，任务层只增加「点击后怎么
    驱动」的分支。

结束条件
    ``X == Y``（今日所有打卡子任务都已完成）。
"""
from __future__ import annotations

import logging
import re
import time

from .. import config, timing
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch

log = logging.getLogger(__name__)


def is_checkin_page(screen: Screen) -> bool:
    """是否是打卡活动页（H5 文案锚点）。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    return screen.contains_text(config.CHECKIN_PAGE_HINT,
                                config.CHECKIN_PAGE_TITLE_HINT)


def find_progress_node(screen: Screen):
    """「今日打卡任务」同一行右侧的「X/Y」节点；没有返回 None。"""
    pattern = re.compile(config.CHECKIN_PROGRESS_RE)
    anchor = screen.find_text(config.CHECKIN_PAGE_HINT)
    if anchor is not None and anchor.bounds:
        ay1, ay2 = anchor.bounds[1], anchor.bounds[3]
        for node in screen.nodes:
            if not node.bounds or not pattern.fullmatch(node.text.strip()):
                continue
            overlap = min(ay2, node.bounds[3]) - max(ay1, node.bounds[1])
            if overlap > 0:
                return node
    # 锚点不在屏幕内（页面滚动后）时退回第一个 X/Y
    for node in screen.nodes:
        if pattern.fullmatch(node.text.strip()):
            return node
    return None


def parse_progress(text: str):
    """把「1/1」解析成 ``(1, 1)``；格式不对返回 None。"""
    m = re.fullmatch(config.CHECKIN_PROGRESS_RE, (text or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def find_pending_buttons(screen: Screen):
    """当前页所有待完成的打卡子任务按钮（按从上到下排序）。

    只认 ``android.widget.Button`` 且文案以「去」开头：页面上其他可点击
    元素（「更多」「更换好礼」「查看」）都不属于子任务。
    """
    result = []
    for node in screen.nodes:
        if node.cls != config.CHECKIN_BUTTON_CLASS or not node.bounds:
            continue
        text = node.text.strip()
        if not text.startswith(config.CHECKIN_PENDING_PREFIX):
            continue
        result.append(node)
    result.sort(key=lambda n: n.bounds[1])
    return result


def _row_overlap(a, b) -> int:
    """两个 bounds 在 y 轴上的重叠像素数（同一行判定）。"""
    if not a or not b:
        return 0
    return min(a[3], b[3]) - max(a[1], b[1])


class CheckinModule(BaseModule):
    id = ModuleId.CHECKIN
    priority = 62

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        if config.CHECKIN_PAGE_HINT in screen.xml:
            match = ModuleMatch(self.id, 66,
                                [f"text:{config.CHECKIN_PAGE_HINT}"])
        elif config.CHECKIN_PAGE_TITLE_HINT in screen.xml:
            # H5 还在渲染、子任务区没出来时的兜底
            match = ModuleMatch(self.id, 64,
                                [f"text:{config.CHECKIN_PAGE_TITLE_HINT}"])
        else:
            return None

        if find_pending_buttons(screen):
            match.add_signal("checkin_pending")
        return match

    def leave_step(self, nav) -> bool:
        """退出打卡 H5：返回一次即回到任务中心。"""
        log.info("从打卡活动页返回任务中心")
        nav.device.press_back()
        time.sleep(1.5)
        return True


class CheckinView:
    """打卡活动页操作门面：进度、待完成子任务、点击与完成等待。"""

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_checkin_page(self, screen: Screen = None) -> bool:
        return is_checkin_page(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = (config.CHECKIN_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_checkin_page, timeout, interval=0.5,
                                 desc="等待打卡活动页")

    # ---------- 进度 ----------
    def progress(self, screen: Screen = None):
        """今日打卡任务进度 ``(done, total)``；读不到返回 None。"""
        node = find_progress_node(screen or self.snapshot())
        return parse_progress(node.text) if node is not None else None

    def is_finished(self, screen: Screen = None) -> bool:
        """今日所有打卡子任务都已完成（X == Y）。"""
        progress = self.progress(screen)
        if progress is None:
            return False
        done, total = progress
        return total > 0 and done >= total

    # ---------- 子任务 ----------
    def pending(self, screen: Screen = None):
        """待完成的子任务按钮列表。"""
        return find_pending_buttons(screen or self.snapshot())

    def pending_at(self, bounds, screen: Screen = None):
        """与给定按钮同一行、仍在待完成的按钮；没有返回 None。"""
        for node in self.pending(screen):
            if _row_overlap(node.bounds, bounds) > 0:
                return node
        return None

    def tap(self, node) -> bool:
        """点击子任务按钮（如「去签到」）。"""
        if node is None or not node.bounds:
            return False
        log.info("  点击打卡子任务「%s」@ %s", node.text, node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(0.8)
        return True

    def wait_action_done(self, bounds, timeout: float = None) -> bool:
        """等待刚才点击的子任务变成已完成（同一行不再有待完成按钮）。"""
        timeout = (config.CHECKIN_ACTION_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(lambda: self.pending_at(bounds) is None,
                                 timeout, interval=0.5,
                                 desc="等待打卡子任务完成")
