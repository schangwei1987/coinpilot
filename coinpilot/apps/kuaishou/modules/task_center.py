# -*- coding: utf-8 -*-
"""任务中心（去赚钱）：所有任务的起点。

包含两部分：

- ``TaskCenterModule``：只读识别（供 Recognizer 使用）；
- ``TaskCenter``：任务中心的操作门面（视觉起点按钮、日常任务行）。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..task_matching import task_title_rule
from .. import vision
from ..overlays import OverlayRegistry
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)

_DIGITS_RE = re.compile(r"\d+")


def _visible_nodes(screen: Screen):
    for node in getattr(screen, "nodes", ()) or ():
        if node.bounds and node.area > 0:
            yield node


def _node_text(node) -> str:
    return f"{node.text or ''} {node.desc or ''}"


def is_task_center_bottom(screen: Screen) -> bool:
    """任务中心列表是否已滑到底（底部锚点「查看活动规则」在可见节点中）。"""
    hint = config.TASK_CENTER_BOTTOM_HINT
    return any(hint in _node_text(node) for node in _visible_nodes(screen))


def is_task_center_top(screen: Screen) -> bool:
    """任务中心列表是否已回到顶部（顶部区域锚点可见）。"""
    hints = config.TASK_CENTER_TOP_HINTS
    return any(any(hint in _node_text(node) for hint in hints)
               for node in _visible_nodes(screen))


def screen_signature(screen: Screen) -> tuple:
    """界面稳定指纹：节点位置 + 文本形态（数字归一化，忽略倒计时/余额跳动）。

    用于判断一次滚动是否真的让画面移动了：画面移动时节点 bounds 会变，
    指纹不同；到顶 / 到底 / 滑不动时指纹相同。
    """
    parts = []
    for node in _visible_nodes(screen):
        parts.append((node.bounds,
                      _DIGITS_RE.sub("#", node.text or ""),
                      _DIGITS_RE.sub("#", node.desc or "")))
    return tuple(sorted(parts))


def _capture_stuck(incident, label: str, screens: int) -> None:
    """只在异常卡住（滚动后画面仍无变化）时采证，正常找不到入口不截屏。"""
    if incident is None:
        return
    try:
        incident.capture("任务中心列表滑不动", task=label or "task_center",
                         suffix="stuck", extra={"screens": screens})
    except Exception as e:
        log.debug("保存卡住现场失败（忽略）: %s", e)


def search_task_center(center, snapshot, finder, scrolls: int = None,
                       *, label: str = "", incident=None):
    """APP 级统一任务入口查找：当前屏 → 回顶到真正顶部 → 逐屏下滑。

    - ``center`` 提供 ``scroll_to_top()`` / ``scroll_up_once()``；
    - ``snapshot()`` 返回一次 ``Screen``；
    - ``finder(screen)`` 返回命中结果或 ``None``；
    - 回顶由 ``center.scroll_to_top`` 保证一直拉到顶部；
    - 下滑时遇到底部锚点、达到 ``scrolls`` 上限、或连续
      ``TASK_SCROLL_STUCK_LIMIT`` 次画面无变化（异常卡住）即停止。
      正常到底/找不到入口不截屏，只有异常卡住才通过 ``incident`` 采证。
    """
    scrolls = config.TASK_ENTRY_SCROLLS if scrolls is None else scrolls
    screen = snapshot()
    result = finder(screen)
    if result is not None or scrolls <= 0:
        return result

    center.scroll_to_top()
    screen = snapshot()
    result = finder(screen)
    if result is not None:
        return result

    prev_sig = screen_signature(screen)
    stuck = 0
    scanned = 1
    for _ in range(scrolls):
        center.scroll_up_once()
        screen = snapshot()
        scanned += 1
        result = finder(screen)
        if result is not None:
            return result
        if is_task_center_bottom(screen):
            log.info("已到任务中心列表底部（%s），停止查找", label or "入口")
            break
        sig = screen_signature(screen)
        if sig and sig == prev_sig:
            stuck += 1
            if stuck >= config.TASK_SCROLL_STUCK_LIMIT:
                log.warning("任务中心列表滑不动（连续 %d 次画面无变化），"
                            "停止查找「%s」", stuck, label or "入口")
                _capture_stuck(incident, label, scanned)
                break
        else:
            stuck = 0
        prev_sig = sig
    return None


class TaskCenterModule(BaseModule):
    id = ModuleId.TASK_CENTER
    priority = 60

    def detect(self, screen: Screen) -> ModuleMatch | None:
        # 「日常任务」是任务中心列表的锚点；GrowthRnActivity 版本的任务中心
        # 顶部标题是「任务中心」，列表标题可能还没渲染出来，用标题兜底。
        # 注意「任务中心」必须精确匹配节点文本：短剧挽留弹窗里有一句
        # 「可在任务中心继续完成任务哦」，子串包含会把弹窗误判成任务中心。
        hints = []
        if screen.contains_text(config.TASK_CENTER_HINT):
            hints.append(config.TASK_CENTER_HINT)
        for node in screen.nodes:
            if node.text.strip() == config.TASK_CENTER_TITLE:
                hints.append(config.TASK_CENTER_TITLE)
                break
        if not hints:
            return None

        score = (60 if config.TASK_CENTER_HINT in hints else 58)
        match = ModuleMatch(self.id, score,
                            [f"text:{hint}" for hint in hints])

        for n in screen.nodes:
            text = n.text.strip()
            if n.clickable and text.startswith(config.CHEST_CLAIM_PREFIX):
                match.add_signal("chest")
                break
        if screen.find_text(config.AD_CLAIM_TEXT) is not None:
            match.add_signal(f"text:{config.AD_CLAIM_TEXT}")
        return match

    def leave_step(self, nav) -> bool:
        """任务中心是起点：不再退出（否则会退出应用或进入首页）。

        上层如果要从任务中心去别的模块，必须走「进入任务」的动作，
        而不是 leave()。
        """
        return False


class TaskCenter:
    """任务中心操作门面：所有任务从这里开始、结束后回到这里。

    页面导航/重启委托 Navigator；本类只保留任务中心专用的读取与进入动作。
    """

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.overlays = overlays if overlays is not None else OverlayRegistry(device)

    # ---------- 对齐到起点 ----------
    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        return self.nav.ensure(ModuleId.TASK_CENTER, timeout=timeout,
                               restarts=restarts)

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(ModuleId.TASK_CENTER, timeout=timeout)

    # ---------- 识别 ----------
    def action_point(self):
        """找到「连续看视频」区块的操作按钮（领金币 / 去看视频）。"""
        return vision.find_start_action(self.device.screenshot())

    def is_start_page(self) -> bool:
        """起点页判定（视觉锚点）；Navigator 用它兜底任务中心文本锚点。"""
        return self.action_point() is not None

    def is_task_center(self) -> bool:
        return self.nav.identify().module is ModuleId.TASK_CENTER

    # ---------- 日常任务入口 ----------
    def find_task_rows(self, task_key: str, screen: Screen = None):
        """Parse current-screen rows matching a registered task title rule."""
        rule = task_title_rule(task_key)
        screen = screen or Screen.capture(self.device)
        app = getattr(self.nav, "app", None)
        task_spec = (app.task_spec(task_key)
                     if app is not None and hasattr(app, "task_spec")
                     else None)
        if task_spec is None:
            from ..tasks.registry import TASK_SPECS
            task_spec = TASK_SPECS.get(task_key)
        display_name = task_spec.label if task_spec is not None else task_key
        return self.overlays.daily_task_entry.find_rows_by_rule(
            rule, task_key, display_name, screen=screen)

    def find_task_row(self, task_key: str, scrolls: int = 0,
                      clear_popups: bool = True):
        """Find one task row by title, independent of its action button state.

        The returned row carries the raw title, action, description and bounds
        for task-specific state handling and title-click navigation.
        """
        if clear_popups:
            self.clear_popups(visual=False)

        def find(screen):
            rows = self.find_task_rows(task_key, screen=screen)
            if len(rows) > 1:
                log.warning("「%s」标题规则命中多行，拒绝选择入口", task_key)
                return None
            return rows[0] if rows else None

        def centered(screen):
            row = find(screen)
            if row is None:
                return None
            return self._settle_title(row.title, find, screen, row)

        return self.search_entry(centered, scrolls=scrolls, label=task_key)

    def daily_task_progress(self, title: str, screen: Screen = None):
        """读指定日常任务行描述里的 ``(X, Y)`` 进度（不滚动）。"""
        return self.overlays.daily_task_entry.progress(title, screen=screen)

    def daily_task_done(self, title: str, screen: Screen = None,
                        hints=None):
        """当前屏任务行是否显示「明日再来」等完成提示（不滚动）。

        找到行返回 bool，当前屏找不到标题行返回 None。
        """
        method = getattr(self.overlays.daily_task_entry, "is_done_hint", None)
        if method is None:
            return False
        return method(title, screen=screen, hints=hints)

    def find_task_done(self, title: str, scrolls: int = 0, hints=None) -> bool:
        """查找任务行的完成提示；当前屏没有时回顶后逐屏下滑查找。

        ``scrolls <= 0`` 只读当前屏；滚动查找时不居中标题，避免多余拖拽。
        """
        def find(screen):
            return self.daily_task_done(title, screen=screen, hints=hints)

        return bool(self.search_entry(find, scrolls=scrolls, label=title))

    def clear_popups(self, visual: bool = False, timeout: float = None) -> bool:
        """关闭任务中心上的入口弹窗（默认只做 XML 轻量检测）。"""
        clear = getattr(self.overlays, "clear_task_center_popups", None)
        if clear is None:
            return True
        return bool(clear(visual=visual, timeout=timeout, settle=0.0))

    # ---------- 入口查找：标题居中 ----------
    def settle_title_screen(self, title: str, screen: Screen = None) -> Screen:
        """标题不在屏幕中部时滚动到中部，返回滚动后的最新快照。

        供调用方自行命中任务行后使用：行停在屏幕底部时可能被底部导航栏
        遮挡或被截断，直接解析按钮容易误命中底栏节点。
        """
        screen = screen or Screen.capture(self.device)
        bounds = self.overlays.daily_task_entry.title_bounds(
            title, screen=screen)
        if bounds is None or self._title_in_center(bounds):
            return screen
        self._scroll_title_to_center(bounds)
        return Screen.capture(self.device)

    def _title_in_center(self, bounds) -> bool:
        _, h = self.device.window_size()
        cy = (bounds[1] + bounds[3]) / 2.0
        return (h * config.TASK_TITLE_CENTER_MIN_RATIO
                <= cy
                <= h * config.TASK_TITLE_CENTER_MAX_RATIO)

    def _scroll_title_to_center(self, bounds) -> None:
        """按标题当前位置反向滚动，把它带到屏幕中间附近。"""
        w, h = self.device.window_size()
        cy = (bounds[1] + bounds[3]) // 2
        target = int(h * config.TASK_TITLE_CENTER_TARGET_RATIO)
        delta = cy - target
        if delta == 0:
            return
        x = w // 2
        if delta > 0:
            # 标题偏下：上滑让内容上移 delta 像素
            start_y = int(h * 0.72)
            end_y = max(int(h * 0.18), start_y - delta)
        else:
            # 标题偏上：下滑让内容下移
            start_y = int(h * 0.30)
            end_y = min(int(h * 0.82), start_y - delta)
        log.info("任务标题不在屏幕中间（y=%d），滚动到中部", cy)
        self._drag(x, start_y, x, end_y)
        time.sleep(config.TASK_TITLE_CENTER_WAIT)

    def _settle_title(self, title, finder, screen, result):
        """找到入口后确认标题位于中间区域；否则滚动后再重新定位。"""
        for _ in range(config.TASK_TITLE_CENTER_MAX_ATTEMPTS):
            node_bounds = self.overlays.daily_task_entry.title_bounds(
                title, screen=screen)
            if node_bounds is None or self._title_in_center(node_bounds):
                return result
            self._scroll_title_to_center(node_bounds)
            screen = Screen.capture(self.device)
            result = finder(screen)
            if result is None:
                # 滚动动画/重绘期间行可能短暂消失，等稳定后再补抓一次
                time.sleep(config.TASK_TITLE_CENTER_WAIT)
                screen = Screen.capture(self.device)
                result = finder(screen)
                if result is None:
                    return None
            if (self.overlays.daily_task_entry.title_bounds(
                    title, screen=screen) == node_bounds):
                # 拖拽后位置没变：已到列表顶部/底部，继续滚动也无效
                log.info("标题无法继续移动（已在列表边界），保持当前位置")
                return result
        return result

    def _centered(self, title, finder):
        """把 finder 包一层：命中后把标题滚到屏幕中间区域再返回结果。"""

        def check(screen):
            result = finder(screen)
            if result is None:
                return None
            return self._settle_title(title, finder, screen, result)

        return check

    def search_entry(self, finder, scrolls: int = None, *, label: str = ""):
        """APP 级统一入口查找：当前屏 → 回顶到真正顶部 → 逐屏下滑。

        ``finder(screen)`` 返回命中结果或 ``None``。滚动/到底/卡住判定统一由
        :func:`search_task_center` 处理，所有快手任务共用这一条查找路径。
        """
        incident = getattr(self.nav, "incident", None)
        return search_task_center(
            self, lambda: Screen.capture(self.device), finder,
            scrolls=scrolls, label=label, incident=incident)

    def find_task_progress(self, title: str, scrolls: int = 0):
        """读任务行 ``X/Y`` 进度；当前屏没有时回顶后逐屏下滑查找。

        与 ``find_task_row`` 同样处理懒加载长列表。``scrolls=0`` 时只读
        当前屏（不滚动、不改变界面状态），适合作 ``is_done``/``can_start``
        的只读探测；任务主体可以传入较大的 ``scrolls`` 以便在列表任意位置
        取进度。
        """
        finder = lambda screen: self.daily_task_progress(title, screen=screen)
        if scrolls > 0:
            finder = self._centered(title, finder)
        return self.search_entry(finder, scrolls=scrolls, label=title)

    def find_task_progress_any(self, titles, scrolls: int = 0):
        """按多个候选标题读任务行 ``X/Y`` 进度（兼容任务行改名）。

        只读语义与 ``find_task_progress`` 一致：``scrolls=0`` 不滚动。
        """
        titles = tuple(titles)

        def find(screen):
            for title in titles:
                progress = self.daily_task_progress(title, screen=screen)
                if progress is not None:
                    return progress
            return None

        return self.search_entry(find, scrolls=scrolls, label="入口进度")

    def _drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        """无惯性拖拽滚动；优先走 Device.scroll_drag，假设备回退 swipe。"""
        drag = getattr(self.device, "scroll_drag", None)
        if drag is not None:
            drag(x1, y1, x2, y2,
                 duration=config.TASK_SCROLL_DRAG_DURATION,
                 hold=config.TASK_SCROLL_DRAG_HOLD)
        else:
            self.device.swipe(x1, y1, x2, y2,
                              duration=config.TASK_SCROLL_DRAG_DURATION
                              + config.TASK_SCROLL_DRAG_HOLD)

    def scroll_to_top(self, times: int = None) -> bool:
        """手指下拉回到页面顶部：一直拖到真正到顶（顶部锚点可见或画面不再
        变化）或达到上限，返回是否确认到顶。

        ``times`` 为最多下拉次数，默认 ``TASK_SCROLL_TOP_MAX``。
        """
        limit = (config.TASK_SCROLL_TOP_MAX if times is None
                 else max(1, times))
        w, h = self.device.window_size()
        screen = Screen.capture(self.device)
        if is_task_center_top(screen):
            return True
        prev = screen_signature(screen)
        for _ in range(limit):
            self._drag(w // 2, int(h * 0.30), w // 2, int(h * 0.82))
            time.sleep(config.TASK_SCROLL_WAIT)
            screen = Screen.capture(self.device)
            if is_task_center_top(screen):
                return True
            sig = screen_signature(screen)
            # 签名非空才比较：无障碍树为空（WebView 区域未暴露节点）时
            # 看不出画面是否移动，不能据此提前判定到顶。
            if sig and sig == prev:
                return True
            prev = sig
        log.warning("回顶达到上限 %d 次仍未确认到顶", limit)
        return False

    def scroll_up_once(self) -> None:
        """手指上滑 = 内容向上，露出更下方的「日常任务」列表。

        每次约移动 0.38 屏且无惯性，与上一屏有大量重叠，避免跳过入口行。
        """
        w, h = self.device.window_size()
        self._drag(w // 2, int(h * 0.72), w // 2, int(h * 0.34))
        time.sleep(config.TASK_SCROLL_WAIT)
