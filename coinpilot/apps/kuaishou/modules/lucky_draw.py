# -*- coding: utf-8 -*-
"""快手「天天抽大奖」活动页（KwaiYodaWebViewActivity）。

中心文案两态（真机实测 2026-12-29）：
    「抽奖800金币/次」 = 获取抽奖机会阶段，绝不能点中心；
    「抽奖可抽N次」    = 抽奖阶段，点中心抽奖。

活动页底部「邀好友得抽奖机会」按钮在无障碍树里没有文字，只能按
可点击节点的位置/尺寸定位（底部大按钮）；抽奖结果弹窗「开心收下」
在无障碍树里可读。
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from .. import spec as config
from ..overlays.page_popups import LuckyDrawPopupGuard
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId
from .tabs import screen_height, screen_width

log = logging.getLogger(__name__)

_COST_RE = re.compile(config.LUCKY_DRAW_CENTER_COST_RE)
_CHANCE_RE = re.compile(config.LUCKY_DRAW_CENTER_CHANCE_RE)


@dataclass(frozen=True)
class LuckyDrawState:
    kind: str          # "cost" | "chances" | "unknown"
    value: int = 0
    node: object = None
    text: str = ""


def is_lucky_draw_page(screen: Screen) -> bool:
    if screen.pkg != config.APP_PACKAGE:
        return False
    if config.LUCKY_DRAW_ACTIVITY_HINT not in (screen.activity or ""):
        return False
    return screen.contains_text(*config.LUCKY_DRAW_PAGE_HINTS)


def parse_state(screen: Screen) -> LuckyDrawState:
    for node in screen.nodes:
        text = (node.text or "").strip()
        if not text:
            continue
        m = _COST_RE.search(text)
        if m:
            return LuckyDrawState("cost", int(m.group(1)), node, text)
    for node in screen.nodes:
        text = (node.text or "").strip()
        if not text:
            continue
        m = _CHANCE_RE.search(text)
        if m:
            return LuckyDrawState("chances", int(m.group(1)), node, text)
    return LuckyDrawState("unknown", 0, None, "")


def find_share_button(screen: Screen):
    """活动页底部「邀好友得抽奖机会」按钮（无文字的大可点击节点）。"""
    width = screen_width(screen)
    height = screen_height(screen)
    candidates = []
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        text = (node.text or node.desc or "").strip()
        if text and config.LUCKY_DRAW_SHARE_BUTTON_TEXT not in text:
            continue
        x1, y1, x2, y2 = node.bounds
        w = x2 - x1
        h = y2 - y1
        if w < width * config.LUCKY_DRAW_SHARE_BUTTON_MIN_WIDTH_RATIO:
            continue
        if h < height * 0.07:
            continue
        if y1 < height * config.LUCKY_DRAW_SHARE_BUTTON_MIN_Y_RATIO:
            continue
        if y2 > height * config.LUCKY_DRAW_SHARE_BUTTON_MAX_Y_RATIO:
            continue
        candidates.append(node)
    if not candidates:
        return None
    return max(candidates, key=lambda n: (n.bounds[2] - n.bounds[0])
               * (n.bounds[3] - n.bounds[1]))


def find_draw_button(screen: Screen):
    """抽奖阶段的中心圆圈节点；非抽奖阶段返回 None。"""
    state = parse_state(screen)
    if state.kind != "chances" or state.value <= 0:
        return None
    return state.node


def has_draw_popup(screen: Screen) -> bool:
    return screen.contains_text(*config.LUCKY_DRAW_DRAW_POPUP_HINTS)


def find_draw_popup_claim(screen: Screen):
    """抽奖结果弹窗的「开心收下」按钮；找不到时退回右上角关闭 X。"""
    label = screen.find_text(config.LUCKY_DRAW_DRAW_CLAIM_TEXT)
    if label is not None and label.bounds:
        if label.clickable:
            return label
        containers = [n for n in screen.nodes
                      if n.clickable and n.bounds
                      and n.bounds[0] <= label.bounds[0]
                      and n.bounds[1] <= label.bounds[1]
                      and n.bounds[2] >= label.bounds[2]
                      and n.bounds[3] >= label.bounds[3]]
        if containers:
            return min(containers,
                       key=lambda n: (n.bounds[2] - n.bounds[0])
                       * (n.bounds[3] - n.bounds[1]))
        return label
    width = screen_width(screen)
    height = screen_height(screen)
    best = None
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        if (node.text or node.desc or "").strip():
            continue
        x1, y1, x2, y2 = node.bounds
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        if cx < width * 0.80:
            continue
        if not (height * 0.15 <= cy <= height * 0.35):
            continue
        if (x2 - x1) > width * 0.16 or (y2 - y1) > height * 0.10:
            continue
        best = node
        break
    return best


class LuckyDrawModule(BaseModule):
    id = ModuleId.LUCKY_DRAW
    priority = 66

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_lucky_draw_page(screen):
            return None
        return ModuleMatch(
            self.id, 66,
            [f"activity:{config.LUCKY_DRAW_ACTIVITY_HINT}",
             f"text:{config.LUCKY_DRAW_PAGE_HINTS[0]}"])

    def leave_step(self, nav) -> bool:
        nav.device.press_back()
        time.sleep(1.0)
        return True


class LuckyDrawView:
    """活动页操作门面：状态解析、分享入口、抽奖与弹窗。"""

    def __init__(self, device, nav, timeout: float = None,
                 poll_interval: float = None):
        self.device = device
        self.nav = nav
        self.timeout = (config.LUCKY_DRAW_ACTION_TIMEOUT
                        if timeout is None else timeout)
        self.poll_interval = (config.LUCKY_DRAW_POLL_INTERVAL
                              if poll_interval is None else poll_interval)

    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    def is_visible(self, screen=None) -> bool:
        return is_lucky_draw_page(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = self.timeout if timeout is None else timeout
        return timing.wait_until(
            lambda: is_lucky_draw_page(self.snapshot()), timeout,
            interval=self.poll_interval)

    def state(self, screen=None) -> LuckyDrawState:
        return parse_state(screen or self.snapshot())

    def wait_state(self, timeout: float = None) -> LuckyDrawState:
        timeout = self.timeout if timeout is None else timeout
        result = {"state": LuckyDrawState("unknown", 0, None, "")}

        def ready():
            result["state"] = parse_state(self.snapshot())
            return result["state"].kind != "unknown"

        timing.wait_until(ready, timeout, interval=self.poll_interval)
        return result["state"]

    def share_button(self, screen=None):
        return find_share_button(screen or self.snapshot())

    def click_draw(self) -> bool:
        screen = self.snapshot()
        button = find_draw_button(screen)
        if button is None:
            log.warning("当前不在抽奖阶段，拒绝点击中心")
            return False
        log.info("点击抽奖中心 @ %s", button.bounds)
        self.device.click_bounds(button.bounds)
        return True

    def wait_draw_popup(self, timeout: float = None):
        timeout = self.timeout if timeout is None else timeout
        result = {"screen": None}

        def found():
            screen = self.snapshot()
            if has_draw_popup(screen) or screen.find_text(
                    config.LUCKY_DRAW_DRAW_CLAIM_TEXT) is not None:
                result["screen"] = screen
                return True
            return False

        timing.wait_until(found, timeout, interval=self.poll_interval)
        return result["screen"]

    def claim_draw_result(self, screen=None) -> bool:
        """关闭抽奖结果弹窗（规则表：开心收下 / 外层可点击容器 / 右上角 X）。"""
        screen = screen or self.snapshot()
        overlays = getattr(self.nav, "overlays", None)
        close_button = (getattr(overlays, "close_button", None)
                        if overlays is not None else None)
        guard = LuckyDrawPopupGuard(self.device,
                                    close_button=close_button)
        if not guard.clear(screen=screen, settle=0.0):
            log.warning("抽奖结果弹窗未能按规则关闭")
            return False
        return guard.last_cleared_count > 0
