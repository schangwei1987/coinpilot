# -*- coding: utf-8 -*-
"""任务中心（去赚钱）：所有任务的起点。

包含两部分：

- ``TaskCenterModule``：只读识别（供 Recognizer 使用）；
- ``TaskCenter``：任务中心的操作门面（视觉起点按钮、日常任务行）。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .. import vision
from ..overlays import OverlayRegistry
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def is_task_center_bottom(screen: Screen) -> bool:
    """任务中心列表是否已滑到底（底部锚点「查看活动规则」出现）。"""
    return screen.contains_text(config.TASK_CENTER_BOTTOM_HINT)


class TaskCenterModule(BaseModule):
    id = ModuleId.TASK_CENTER
    priority = 60

    def detect(self, screen: Screen) -> ModuleMatch | None:
        # 「日常任务」是任务中心列表的锚点；GrowthRnActivity 版本的任务中心
        # 顶部标题是「任务中心」，列表标题可能还没渲染出来，用标题兜底。
        hints = [hint for hint in (config.TASK_CENTER_HINT,
                                   config.TASK_CENTER_TITLE)
                 if screen.contains_text(hint)]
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
    def find_daily_task_action(self, title: str, button_text: str,
                               screen: Screen = None):
        """在任务中心找指定日常任务行的点击目标（不滚动）。

        优先返回标题左侧区域的 bounds（整行可点，且能避开右侧宝箱/按钮
        遮挡）；行不存在或按钮文案不匹配时返回 None。
        """
        return self.overlays.daily_task_entry.target_bounds(
            title, button_text, screen=screen)

    def daily_task_progress(self, title: str, screen: Screen = None):
        """读指定日常任务行描述里的 ``(X, Y)`` 进度（不滚动）。"""
        return self.overlays.daily_task_entry.progress(title, screen=screen)

    def clear_popups(self, visual: bool = False, timeout: float = None) -> bool:
        """关闭任务中心上的入口弹窗（默认只做 XML 轻量检测）。"""
        clear = getattr(self.overlays, "clear_task_center_popups", None)
        if clear is None:
            return True
        return bool(clear(visual=visual, timeout=timeout, settle=0.0))

    # ---------- 入口查找：标题居中 ----------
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
        self.device.swipe(x, start_y, x, end_y, duration=0.35)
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
                return None
        return result

    def _centered(self, title, finder):
        """把 finder 包一层：命中后把标题滚到屏幕中间区域再返回结果。"""

        def check(screen):
            result = finder(screen)
            if result is None:
                return None
            return self._settle_title(title, finder, screen, result)

        return check

    def _search_entry(self, finder, scrolls: int = 0):
        """当前屏查找；找不到时回顶后逐屏下滑。

        ``finder(screen)`` 返回结果或 ``None``；需要居中的调用方自己用
        ``_centered`` 包装。
        """
        result = finder(Screen.capture(self.device))
        if result is not None or scrolls <= 0:
            return result
        # 先快速回到顶部（列表可能很长），回顶途中也可能顺手找到
        for _ in range(3):
            self.scroll_to_top()
            result = finder(Screen.capture(self.device))
            if result is not None:
                return result
        for _ in range(scrolls):
            self.scroll_up_once()
            screen = Screen.capture(self.device)
            result = finder(screen)
            if result is not None:
                return result
            if is_task_center_bottom(screen):
                break
        return None

    def find_task_entry(self, title: str, button_text: str, scrolls: int = 0):
        """找任务行入口；就地找不到时回顶，再逐屏下滑查找。

        返回点击目标 bounds（标题左侧区域）。任务中心列表很长且是懒加载，
        入口位置会随版本/账号变化（实测「连续打卡白拿新款手机」有时在
        1 屏、有时在列表底部）。``scrolls`` 控制最多向下翻几屏；命中后
        会把标题滚到屏幕中间区域，避免停在底部显示不完整。
        """
        self.clear_popups(visual=False)
        return self._search_entry(
            self._centered(title,
                           lambda screen: self.find_daily_task_action(
                               title, button_text, screen=screen)),
            scrolls=scrolls)

    def find_task_entry_any(self, title: str, button_texts, scrolls: int = 0):
        """按多个候选按钮文案找任务行入口。

        返回 ``(button_text, click_bounds)``；找不到返回 ``None``。任务行
        按钮文案会随状态变化（如「去补签」/「去查看」），一次快照内依次
        尝试候选文案，避免为每个候选重复 dump。滚动/居中策略与
        ``find_task_entry`` 一致。
        """
        button_texts = tuple(button_texts)
        self.clear_popups(visual=False)

        def find(screen):
            for text in button_texts:
                bounds = self.find_daily_task_action(
                    title, text, screen=screen)
                if bounds is not None:
                    return text, bounds
            return None

        return self._search_entry(self._centered(title, find), scrolls=scrolls)

    def find_task_entry_any_title(self, titles, button_texts, scrolls: int = 0):
        """按多个候选标题 × 多个候选按钮文案找任务行入口。

        返回 ``(title, button_text, click_bounds)``；找不到返回 ``None``。
        任务行会改名（如「连续打卡白拿新款手机」→「连续打卡 白拿好礼」，
        按钮同步从「去领取」变成「去打卡」），一次快照内把新旧文案都试一遍，
        新老版本客户端都能进入。
        """
        titles = tuple(titles)
        button_texts = tuple(button_texts)
        self.clear_popups(visual=False)

        def find(screen):
            for title in titles:
                for text in button_texts:
                    bounds = self.find_daily_task_action(
                        title, text, screen=screen)
                    if bounds is not None:
                        return title, text, bounds
            return None

        def check(screen):
            result = find(screen)
            if result is None:
                return None
            return self._settle_title(result[0], find, screen, result)

        return self._search_entry(check, scrolls=scrolls)

    def find_task_progress(self, title: str, scrolls: int = 0):
        """读任务行 ``X/Y`` 进度；当前屏没有时回顶后逐屏下滑查找。

        与 ``find_task_entry`` 同样处理懒加载长列表。``scrolls=0`` 时只读
        当前屏（不滚动、不改变界面状态），适合作 ``is_done``/``can_start``
        的只读探测；任务主体可以传入较大的 ``scrolls`` 以便在列表任意位置
        取进度。
        """
        finder = lambda screen: self.daily_task_progress(title, screen=screen)
        if scrolls > 0:
            finder = self._centered(title, finder)
        return self._search_entry(finder, scrolls=scrolls)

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

        return self._search_entry(find, scrolls=scrolls)

    def find_ad_entry(self, scrolls: int = 3):
        """找「看广告得金币」行的入口点击目标；找不到时上滑页面继续找。"""
        return self.find_task_entry(config.AD_TASK_TITLE,
                                    config.AD_CLAIM_TEXT, scrolls=scrolls)

    def scroll_to_top(self, times: int = 1) -> None:
        """手指下拉 = 页面回到顶部。

        任务中心可能很长（实测连续打卡入口在列表底部），用短时快速滑动
        （fling）一次跨多屏；``times`` 控制最多滑几次。
        """
        w, h = self.device.window_size()
        for _ in range(max(1, times)):
            self.device.swipe(w // 2, int(h * 0.30), w // 2, int(h * 0.82),
                              duration=0.15)
            time.sleep(1.0)

    def scroll_up_once(self) -> None:
        """手指上滑 = 内容向上，露出更下方的「日常任务」列表。"""
        w, h = self.device.window_size()
        self.device.swipe(w // 2, int(h * 0.72), w // 2, int(h * 0.34), duration=0.35)
        time.sleep(1.0)
