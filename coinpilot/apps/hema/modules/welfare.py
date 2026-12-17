# -*- coding: utf-8 -*-
"""河马剧场福利中心（``WelfareActivity``）页面模块与操作门面。

福利中心的「日常任务」列表里，第一行通常是「今日签到」：

    今日签到 3888          [去签到]
    已连签4/7天

点击「去签到」会弹出一个原生浮层「连续签到得金币」，底部按钮文案为
``立即签到 +3888金币``。点击后当天签到完成，浮层变为「明日签到可领」，
按钮变成「看小视频最高再领N金币」，同时 ``日常任务`` 里的「今日签到」
整行消失。

签到状态判定（``signin_state``）：

- 找到「去签到」按钮                → ``pending``；
- 没按钮但「今日签到」行还在          → ``done``（按钮已变成明日再来）；
- 行和按钮都没有，但能看到「日常任务」→ ``done``（整行已移除）；
- 以上都没有（页面还在渲染）          → ``unknown``。

浮层不在 ``resource-id`` 之外另有标记，但它的标题/按钮文案会进入无障碍树，
关闭 X 是右上角一个无文案的可点击 ``Image``，因此按「右上方 + 近方形 +
无 text/desc/rid」定位。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..rids import find_rid
from .... import timing
from ....screen import Node, Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId
from .welfare_locator import (
    OcrLine, TaskQuery, WelfareScanReport, WelfareTaskLocator,
    WelfareTaskRow, default_ocr_engine, is_h5_ready, rows_from_nodes,
    rows_from_ocr_lines,
)

log = logging.getLogger(__name__)


# ---------- 页面/活动判断 ----------
def in_welfare_activity(activity: str) -> bool:
    """福利中心及其 H5 页面（看剧任务的领取也走 WebActivity）。"""
    activity = activity or ""
    return (config.WELFARE_ACTIVITY in activity
            or config.WEB_ACTIVITY in activity)


def in_welfare_device(device) -> bool:
    _, activity = device.app_current()
    return in_welfare_activity(activity)


def in_welfare(ctx) -> bool:
    return in_welfare_device(ctx.device)


def in_welfare_screen(screen: Screen) -> bool:
    return (screen is not None
            and screen.pkg == config.APP_PACKAGE
            and in_welfare_activity(screen.activity))


def in_welfare_center_screen(screen: Screen) -> bool:
    """严格判断是否停在福利中心本体（日常任务列表所在页面）。"""
    return (screen is not None
            and screen.pkg == config.APP_PACKAGE
            and config.WELFARE_ACTIVITY in (screen.activity or ""))


# ---------- 进入/退出 ----------
def entry_bounds(screen: Screen, ring=None):
    """看剧页上打开福利中心的入口（金币文案/容器/环均可点）。"""
    for rid in (config.WELFARE_TEXT_RID,
                config.WELFARE_CONTAINER_RID,
                config.WELFARE_RING_RID,
                config.WELFARE_BKG_RID):
        node = find_rid(screen, rid)
        if node is not None and node.bounds:
            return node.bounds
    if ring is not None:
        widget = ring.find(screen)
        if widget is not None and widget.bounds:
            return widget.bounds
    return None


def wait_welfare(device, timeout: float = None) -> bool:
    """等待当前 Activity 切到福利中心/其 H5 页面。"""
    return bool(timing.wait_until(
        lambda: in_welfare_device(device),
        config.WELFARE_ENTER_WAIT if timeout is None else timeout,
        interval=0.5, desc="等待福利中心"))


def enter_welfare_device(device, nav=None, ring=None, timeout: float = None,
                         screen: Screen = None) -> bool:
    """基于 device/nav 的进入福利中心辅助（供模块与页面门面共用）。"""
    if in_welfare_device(device):
        return True
    if screen is None:
        screen = nav.snapshot() if nav is not None else Screen.capture(device)
    bounds = entry_bounds(screen, ring)
    if bounds is None:
        log.warning("未找到金币控件，无法进入福利中心")
        return False
    log.info("点击金币控件进入福利中心 @ %s", bounds)
    device.click_bounds(bounds)
    return wait_welfare(device, timeout)


def enter_welfare(ctx, ring=None, timeout: float = None) -> bool:
    """从看剧页点击金币控件进入福利中心；已在福利中心直接返回 True。"""
    if in_welfare(ctx):
        return True
    screen = ctx.nav.snapshot()
    return enter_welfare_device(ctx.device, ctx.nav, ring, timeout,
                                screen=screen)


def h5_ready(screen: Screen) -> bool:
    """福利中心 H5 日常任务文本是否已进入无障碍树。

    旧 Android 上 WebView 默认不暴露 H5 DOM，dump 里只有 WebView 外壳和
    标题；看到日常任务/看剧领金币/今日签到任一文案才说明页面已可识别。
    """
    return is_h5_ready(screen)


# ---------- 统一定位（方案 A） ----------
SIGNIN_QUERY = TaskQuery(
    key="daily-signin",
    title_contains=(config.SIGNIN_ROW_TEXT,),
    button_texts=(config.SIGNIN_ENTRY_TEXT,),
)

SIGNIN_ROW_QUERY = TaskQuery(
    key="daily-signin-row",
    title_contains=(config.SIGNIN_ROW_TEXT,),
)

DRAMA_CLAIM_QUERY = TaskQuery(
    key="watch-drama-reward",
    title_contains=(config.WELFARE_DRAMA_ROW_TEXT,),
    button_texts=(config.WELFARE_CLAIM_TEXT,),
)


def find_task_rows(screen: Screen, locator: WelfareTaskLocator = None,
                   allow_ocr: bool = True) -> list[WelfareTaskRow]:
    """按统一定位器解析当前屏可见任务行（无障碍优先，缺失时 OCR 兜底）。"""
    if locator is not None:
        return locator.visible_rows(screen, allow_ocr=allow_ocr)
    rows = rows_from_nodes(screen.nodes)
    if rows or not allow_ocr:
        return rows
    engine = default_ocr_engine()
    if engine is None:
        return []
    image = getattr(screen, "image", None)
    if image is None:
        return []
    try:
        lines = engine.recognize(image)
    except Exception as e:
        log.warning("OCR 识别福利中心任务失败（忽略）: %s", e)
        return []
    return rows_from_ocr_lines(lines)


def find_task_row(screen: Screen, query: TaskQuery,
                  locator: WelfareTaskLocator = None,
                  allow_ocr: bool = True) -> WelfareTaskRow | None:
    for row in find_task_rows(screen, locator=locator, allow_ocr=allow_ocr):
        if query.matches(row):
            return row.with_key(query.key)
    return None


def signin_state_with_locator(locator: WelfareTaskLocator, screen: Screen):
    """签到状态（严格版：只看当前屏实际找到的「今日签到」行）。

    - 有「今日签到」行 + 「去签到」按钮 → ``pending``；
    - 有「今日签到」行但按钮不是「去签到」→ ``done``；
    - 没看到「今日签到」行 → ``unknown``（不能仅凭「日常任务」标题判 done，
      需要继续扫描全列表，见 ``DailySignInTask._locate_entry``）。

    返回 ``(state, target)``；``target`` 对 ``pending`` 可能是 Node
    或 ``WelfareTaskRow``，两者都有可点击的 ``bounds``。
    """
    button = find_signin_entry(screen)
    if button is not None:
        return "pending", button
    if _find_row_anchor(screen) is not None:
        return "done", None
    rows = locator.visible_rows(screen, allow_ocr=True)
    for row in rows:
        if config.SIGNIN_ROW_TEXT in row.title:
            if row.button_text.strip() == config.SIGNIN_ENTRY_TEXT:
                return "pending", row.with_key(SIGNIN_QUERY.key)
            return "done", None
    return "unknown", None


def leave_welfare(ctx) -> None:
    """退出福利中心：最多按 ``WELFARE_LEAVE_BACKS`` 次返回。"""
    for _ in range(config.WELFARE_LEAVE_BACKS):
        if not in_welfare(ctx):
            return
        ctx.device.press_back()
        time.sleep(1.0)
    if in_welfare(ctx):
        log.warning("多次返回后仍在福利中心")


# ---------- 滚动 ----------
def scroll_welfare_down(ctx) -> None:
    """在福利中心里向下翻（看后面的任务行）。"""
    w, h = ctx.device.window_size()
    ctx.device.swipe(
        w // 2, int(h * config.WELFARE_SCROLL_FROM_RATIO),
        w // 2, int(h * config.WELFARE_SCROLL_TO_RATIO),
        duration=0.4)


def scroll_welfare_to_top(ctx, times: int = None) -> None:
    """向下拖拽内容回到「日常任务」附近（今日签到在列表最前面）。"""
    times = config.SIGNIN_MAX_SCROLLS if times is None else times
    w, h = ctx.device.window_size()
    for _ in range(times):
        ctx.device.swipe(
            w // 2, int(h * config.SIGNIN_SCROLL_TOP_FROM_RATIO),
            w // 2, int(h * config.SIGNIN_SCROLL_TOP_TO_RATIO),
            duration=0.4)
        time.sleep(config.SIGNIN_SCROLL_WAIT)


# ---------- 今日签到节点 ----------
def _row_overlap(a, b) -> int:
    if not a or not b:
        return 0
    return min(a[3], b[3]) - max(a[1], b[1])


def _visible(node: Node) -> bool:
    return bool(node.bounds) and node.area > 0


def _find_row_anchor(screen: Screen) -> Node | None:
    for node in screen.nodes:
        if node.text and config.SIGNIN_ROW_TEXT in node.text and _visible(node):
            return node
    return None


def _has_daily_tasks_header(screen: Screen) -> bool:
    return any(config.DAILY_TASKS_HEADER in (node.text or "")
               and _visible(node) for node in screen.nodes)


def find_signin_entry(screen: Screen) -> Node | None:
    """「今日签到」同一行右侧的「去签到」按钮；没有返回 None。"""
    row = _find_row_anchor(screen)
    candidates = []
    for node in screen.nodes:
        if (not node.clickable or not node.bounds
                or node.text.strip() != config.SIGNIN_ENTRY_TEXT):
            continue
        if row is not None and row.bounds:
            if _row_overlap(row.bounds, node.bounds) <= 0:
                continue
        candidates.append(node)
    return min(candidates, key=lambda n: n.bounds[1]) if candidates else None


def signin_state(screen: Screen):
    """返回 ``("pending", button)`` / ``("done", None)`` / ``("unknown", None)``。"""
    button = find_signin_entry(screen)
    if button is not None:
        return "pending", button
    if _find_row_anchor(screen) is not None:
        # 行还在、按钮已不是「去签到」（如明日再来/已签到）。
        return "done", None
    if _has_daily_tasks_header(screen):
        # 签到成功后整行被移除；以「日常任务」标题确认页面已渲染完成。
        return "done", None
    return "unknown", None


def find_signin_confirm(screen: Screen) -> Node | None:
    """签到浮层底部「立即签到 +N金币」按钮。"""
    for node in screen.nodes:
        if (node.clickable and node.bounds
                and node.text.strip().startswith(config.SIGNIN_CONFIRM_TEXT)):
            return node
    return None


def signin_modal_open(screen: Screen) -> bool:
    xml = screen.xml or ""
    return (config.SIGNIN_MODAL_HINT in xml
            or config.SIGNIN_DONE_TEXT in xml
            or find_signin_confirm(screen) is not None)


def find_signin_modal_close(screen: Screen, window_size):
    """签到浮层右上角无文案的可点击关闭 X。"""
    w, h = window_size
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        if node.text or node.desc or node.rid:
            continue
        if "Image" not in node.cls:
            continue
        x1, y1, x2, y2 = node.bounds
        if x1 < w * config.SIGNIN_CLOSE_X_RATIO_MIN:
            continue
        if y1 > h * config.SIGNIN_CLOSE_Y_RATIO_MAX:
            continue
        return node
    return None


class WelfareModule(BaseModule):
    id = ModuleId.WELFARE
    priority = 55

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not in_welfare_center_screen(screen):
            return None
        score = 66
        signals = [f"activity:{screen.activity}"]
        if _has_daily_tasks_header(screen):
            signals.append(f"text:{config.DAILY_TASKS_HEADER}")
            score = 70
        return ModuleMatch(self.id, score, signals)

    def leave_step(self, nav) -> bool:
        """福利中心按一次返回即可回到首页/看剧页。"""
        nav.device.press_back()
        time.sleep(1.0)
        return True


class WelfareView:
    """福利中心操作门面：进入、回顶、签到入口、统一任务定位与浮层。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.ring = getattr(overlays, "welfare_ring", None)

    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    # ---------- 统一定位（方案 A） ----------
    def locator(self, **kwargs) -> WelfareTaskLocator:
        return WelfareTaskLocator(self.device, view=self, **kwargs)

    def wait_ready(self, timeout: float = None, poll: float = None):
        return self.locator().wait_ready(timeout=timeout, poll=poll)

    def ensure_top(self, max_swipes: int = None, settle: float = None) -> bool:
        return self.locator().scroll_to_top(max_swipes=max_swipes,
                                            settle=settle)

    def visible_tasks(self, screen: Screen = None,
                      allow_ocr: bool = True) -> list[WelfareTaskRow]:
        return self.locator().visible_rows(screen=screen,
                                           allow_ocr=allow_ocr)

    def locate_task(self, query: TaskQuery, screen: Screen = None,
                    **kwargs) -> WelfareTaskRow | None:
        return self.locator().locate(query, screen=screen, **kwargs)

    def find_task(self, query: TaskQuery, screen: Screen = None,
                  allow_ocr: bool = True) -> WelfareTaskRow | None:
        return self.locator().find(query, screen=screen,
                                   allow_ocr=allow_ocr)

    def click_task(self, row: WelfareTaskRow, query: TaskQuery = None,
                   screen: Screen = None,
                   verify=None) -> bool:
        return self.locator().click(row, query=query, screen=screen,
                                    verify=verify)

    # ---------- 页面 ----------
    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        return self.nav.ensure(ModuleId.WELFARE, timeout=timeout,
                               restarts=restarts)

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(ModuleId.WELFARE, timeout=timeout)

    def is_visible(self, screen: Screen = None) -> bool:
        return in_welfare_center_screen(screen or self.snapshot())

    def is_start_page(self) -> bool:
        """福利中心是本应用的起点页；无需视觉识别。"""
        return self.is_visible()

    def enter(self, timeout: float = None) -> bool:
        return enter_welfare(self, self.ring, timeout)

    def scroll_down(self) -> None:
        scroll_welfare_down(self)

    def scroll_to_top(self, times: int = None) -> None:
        scroll_welfare_to_top(self, times)

    # ---------- 今日签到 ----------
    def signin_state(self, screen: Screen = None):
        return signin_state(screen or self.snapshot())

    def find_signin_entry(self, screen: Screen = None):
        return find_signin_entry(screen or self.snapshot())

    def wait_signin_modal(self, timeout: float = None):
        timeout = config.SIGNIN_MODAL_TIMEOUT if timeout is None else timeout
        return timing.poll(lambda: find_signin_confirm(self.snapshot()),
                           timeout, interval=0.5, desc="等待签到浮层")

    def wait_signin_done(self, timeout: float = None) -> bool:
        timeout = (config.SIGNIN_CONFIRM_TIMEOUT
                   if timeout is None else timeout)

        def done():
            screen = self.snapshot()
            if not in_welfare_center_screen(screen):
                return False
            if find_signin_confirm(screen) is not None:
                return False
            return config.SIGNIN_DONE_TEXT in (screen.xml or "")

        return timing.wait_until(done, timeout, interval=0.5,
                                 desc="等待签到成功")

    def close_modal(self, timeout: float = None) -> bool:
        screen = self.snapshot()
        if not signin_modal_open(screen):
            return True
        node = find_signin_modal_close(screen, self.device.window_size())
        if node is not None:
            log.info("关闭签到浮层 @ %s", node.bounds)
            self.device.click_bounds(node.bounds)
        else:
            # 兜底：返回键通常只关 H5 浮层；即使直接退出福利中心，
            # 后续导航也会把它当作离开页面处理。
            self.device.press_back()
        return timing.wait_until(
            lambda: not signin_modal_open(self.snapshot()),
            config.SIGNIN_CLOSE_TIMEOUT if timeout is None else timeout,
            interval=0.5, desc="关闭签到浮层")
