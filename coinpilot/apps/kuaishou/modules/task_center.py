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


class TaskCenterModule(BaseModule):
    id = ModuleId.TASK_CENTER
    priority = 60

    def detect(self, screen: Screen) -> ModuleMatch | None:
        # 「日常任务」是任务中心列表的锚点；GrowthRnActivity 版本的任务中心
        # 顶部标题是「任务中心」，列表标题可能还没渲染出来，用标题兜底。
        hints = [hint for hint in (config.TASK_CENTER_HINT,
                                   config.TASK_CENTER_TITLE)
                 if hint in screen.xml]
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
    def find_daily_task_action(self, title: str, button_text: str):
        """在任务中心找指定日常任务行右侧的按钮（不滚动）。"""
        return self.overlays.daily_task_entry.find(title, button_text)

    def daily_task_progress(self, title: str):
        """读指定日常任务行描述里的 ``(X, Y)`` 进度（不滚动）。"""
        return self.overlays.daily_task_entry.progress(title)

    def clear_popups(self, visual: bool = False, timeout: float = None) -> bool:
        """关闭任务中心上的入口弹窗（默认只做 XML 轻量检测）。"""
        clear = getattr(self.overlays, "clear_task_center_popups", None)
        if clear is None:
            return True
        return bool(clear(visual=visual, timeout=timeout, settle=0.0))

    def find_task_entry(self, title: str, button_text: str, scrolls: int = 0):
        """找任务行右侧按钮；就地找不到时回顶，再逐屏下滑查找。

        任务中心列表很长且是懒加载，入口位置会随版本/账号变化
        （实测「连续打卡白拿新款手机」有时在 1 屏、有时在列表底部）。
        ``scrolls`` 控制最多向下翻几屏。
        """
        self.clear_popups(visual=False)
        bounds = self.find_daily_task_action(title, button_text)
        if bounds is not None or scrolls <= 0:
            return bounds
        # 先快速回到顶部（列表可能很长），回顶途中也可能顺手找到
        for _ in range(3):
            self.scroll_to_top()
            bounds = self.find_daily_task_action(title, button_text)
            if bounds is not None:
                return bounds
        for _ in range(scrolls):
            self.scroll_up_once()
            bounds = self.find_daily_task_action(title, button_text)
            if bounds is not None:
                return bounds
        return None

    def find_task_entry_any(self, title: str, button_texts, scrolls: int = 0):
        """按多个候选按钮文案找任务行入口。

        返回 ``(button_text, bounds)``；找不到返回 ``None``。任务行按钮文案会
        随状态变化（如「去补签」/「去查看」），一次快照内依次尝试候选文案，
        避免为每个候选重复 dump。滚动策略与 ``find_task_entry`` 一致。
        """
        button_texts = tuple(button_texts)
        self.clear_popups(visual=False)

        def find(screen):
            for text in button_texts:
                bounds = self.overlays.daily_task_entry.find(
                    title, text, screen=screen)
                if bounds is not None:
                    return text, bounds
            return None

        screen = Screen.capture(self.device)
        found = find(screen)
        if found is not None or scrolls <= 0:
            return found
        for _ in range(3):
            self.scroll_to_top()
            screen = Screen.capture(self.device)
            found = find(screen)
            if found is not None:
                return found
        for _ in range(scrolls):
            self.scroll_up_once()
            screen = Screen.capture(self.device)
            found = find(screen)
            if found is not None:
                return found
        return None

    def find_task_progress(self, title: str, scrolls: int = 0):
        """读任务行 ``X/Y`` 进度；当前屏没有时回顶后逐屏下滑查找。

        与 ``find_task_entry`` 同样处理懒加载长列表。``scrolls=0`` 时只读
        当前屏（不改变界面状态），适合作 ``is_done``/``can_start`` 的只读
        探测；任务主体可以传入较大的 ``scrolls`` 以便在列表任意位置取进度。
        """
        progress = self.daily_task_progress(title)
        if progress is not None or scrolls <= 0:
            return progress
        for _ in range(3):
            self.scroll_to_top()
            progress = self.daily_task_progress(title)
            if progress is not None:
                return progress
        for _ in range(scrolls):
            self.scroll_up_once()
            progress = self.daily_task_progress(title)
            if progress is not None:
                return progress
        return None

    def find_ad_entry(self, scrolls: int = 3):
        """找「看广告得金币」行的「领福利」按钮；找不到时上滑页面继续找。"""
        for i in range(scrolls + 1):
            bounds = self.find_daily_task_action(config.AD_TASK_TITLE,
                                                 config.AD_CLAIM_TEXT)
            if bounds:
                return bounds
            if i < scrolls:
                self.scroll_up_once()
        return None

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
