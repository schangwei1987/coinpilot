# -*- coding: utf-8 -*-
"""
抖音极速版首页（推荐信息流）模块与页面门面。

首页与赚钱任务面板、签到浮层共用 ``SplashActivity``，只看 Activity 区分
不了页面，所以：

- 首页 = 底部导航 + 顶部 tab 同时存在，且没有覆盖层；
- 覆盖层（面板 / 浮层）用「全屏可点击 root_view」或面板特有的
  「距N月N日签到结束还剩N天」描述只读判定，不需要 OCR，成本低；
- 首页的 ``scroll_to_top`` 语义是「关掉覆盖层、回到首页 tab」：
  信息流本身没有传统滚动容器，不能上滑。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from .... import timing
from ....modules.base import BaseModule, ModuleMatch
from ....screen import Screen
from .ids import ModuleId

log = logging.getLogger(__name__)


def _nodes(screen: Screen):
    return getattr(screen, "nodes", ()) or ()


def screen_size(screen: Screen) -> tuple[int, int]:
    """从可见节点推算屏幕尺寸（避免额外 window_size 查询）。"""
    width = height = 0
    for node in _nodes(screen):
        bounds = node.bounds or (0, 0, 0, 0)
        width = max(width, int(bounds[2]))
        height = max(height, int(bounds[3]))
    return width, height


def labels_of(screen: Screen) -> set[str]:
    """当前快照里所有节点 text / content-desc 的集合（已去空白）。"""
    labels: set[str] = set()
    for node in _nodes(screen):
        for value in (node.text, node.desc):
            text = (value or "").strip()
            if text:
                labels.add(text)
    return labels


def is_home_screen(screen: Screen) -> bool:
    """是否停在首页（底部导航 + 顶部 tab 同时存在，且没有覆盖层）。

    43.1 实测：赚钱任务面板打开时底部导航与顶部 tab 仍然在无障碍树里，
    只看锚点会把面板误判成首页，所以必须排除覆盖层。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    if panel_visible(screen):
        return False
    labels = labels_of(screen)
    if not any(label in labels for label in config.HOME_TAB_LABELS):
        return False
    return any(label in labels for label in config.HOME_TOP_TAB_LABELS)


def panel_overlay_bounds(screen: Screen):
    """覆盖层（赚钱任务面板 / 签到浮层）的全屏可点击 root_view。"""
    if screen.pkg != config.APP_PACKAGE:
        return None
    width, height = screen_size(screen)
    if not width or not height:
        return None
    for node in _nodes(screen):
        rid = (node.rid or "").rsplit("/", 1)[-1]
        if rid != config.EARN_PANEL_ROOT_RID or not node.clickable:
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 - x1 >= width * 0.9 and y2 - y1 >= height * 0.9:
            return node.bounds
    return None


def panel_visible(screen: Screen) -> bool:
    """赚钱任务面板（或盖在上面的签到浮层）是否可见。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    if panel_overlay_bounds(screen) is not None:
        return True
    pattern = re.compile(config.EARN_PANEL_DESC_PATTERN)
    return any(pattern.match((node.desc or "").strip())
               for node in _nodes(screen))


def float_bounds(screen: Screen):
    """右下「开宝箱」浮标的可点击 bounds；取区域内面积最小的无文案可点击节点。"""
    width, height = screen_size(screen)
    if not width or not height:
        return None
    x_min, x_max = config.EARN_FLOAT_X_RANGE
    y_min, y_max = config.EARN_FLOAT_Y_RANGE
    best = None
    for node in _nodes(screen):
        if not node.clickable:
            continue
        if (node.text or node.desc or "").strip():
            continue
        x1, y1, x2, y2 = node.bounds
        cx = (x1 + x2) / 2 / width
        cy = (y1 + y2) / 2 / height
        if not (x_min <= cx <= x_max and y_min <= cy <= y_max):
            continue
        if best is None or node.area < best[0]:
            best = (node.area, node.bounds)
    return best[1] if best else None


def tab_bounds(screen: Screen, label: str):
    """底部 tab 的可点击区域：包住文字中心的最小可点击节点。"""
    target = None
    for node in _nodes(screen):
        if (node.text or "").strip() == label:
            target = node
            break
    if target is None:
        return None
    x1, y1, x2, y2 = target.bounds
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    best = None
    for node in _nodes(screen):
        if not node.clickable:
            continue
        bx1, by1, bx2, by2 = node.bounds
        if not (bx1 <= cx <= bx2 and by1 <= cy <= by2):
            continue
        if best is None or node.area < best[0]:
            best = (node.area, node.bounds)
    return best[1] if best else target.bounds


class HomeModule(BaseModule):
    id = ModuleId.HOME
    priority = 50

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_home_screen(screen):
            return None
        labels = labels_of(screen)
        score = 40
        signals = [f"activity:{screen.activity}"]
        if any(label in labels for label in config.HOME_TOP_TAB_LABELS):
            score = 55
            signals.append("tab:recommend")
        return ModuleMatch(self.id, score, signals)

    def leave_step(self, nav) -> bool:
        """首页是起点页：再按返回会退出应用，这里不主动离开。"""
        return False


class HomeView:
    """首页页面门面：回首页 / 关闭覆盖层 / 打开赚钱任务面板。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.overlays = overlays

    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    def is_visible(self, screen: Screen = None) -> bool:
        return is_home_screen(screen or self.snapshot())

    def is_start_page(self) -> bool:
        return self.is_visible()

    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        if not self.nav.ensure(ModuleId.HOME, timeout=timeout,
                               restarts=restarts):
            return False
        return self.ensure_home_tab()

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(ModuleId.HOME, timeout=timeout)

    def ensure_home_tab(self) -> bool:
        """关掉覆盖层并停在「首页」tab。"""
        for _ in range(3):
            screen = self.snapshot()
            if panel_visible(screen):
                log.info("关闭赚钱任务覆盖层（返回键）")
                self.device.press_back()
                time.sleep(1.2)
                continue
            if is_home_screen(screen):
                return True
            bounds = tab_bounds(screen, config.HOME_TAB_TEXT)
            if bounds is None:
                return False
            log.info("点击底部「%s」tab @ %s", config.HOME_TAB_TEXT, bounds)
            self.device.click_bounds(bounds)
            time.sleep(1.2)
        return is_home_screen(self.snapshot())

    def scroll_to_top(self, times: int = None) -> None:
        """首页没有滚动容器：回顶 = 关掉覆盖层 + 回首页 tab。"""
        self.ensure_home_tab()

    def open_earn_panel(self, timeout: float = None) -> bool:
        """点击右下「开宝箱」浮标，打开赚钱任务面板。"""
        screen = self.snapshot()
        if panel_visible(screen):
            return True
        bounds = float_bounds(screen)
        if bounds is not None:
            log.info("点击「开宝箱」浮标 @ %s", bounds)
            self.device.click_bounds(bounds)
        else:
            width, height = screen_size(screen)
            if not width or not height:
                log.warning("未识别屏幕尺寸，无法定位「开宝箱」浮标")
                return False
            point = (int(width * config.EARN_FLOAT_POINT[0]),
                     int(height * config.EARN_FLOAT_POINT[1]))
            log.info("未找到浮标节点，按几何位置点击 %s", point)
            self.device.tap(*point)
        return timing.wait_until(
            lambda: panel_visible(self.snapshot()),
            config.EARN_PANEL_ENTER_TIMEOUT if timeout is None else timeout,
            interval=config.EARN_PANEL_ENTER_POLL,
            desc="打开赚钱任务面板")
