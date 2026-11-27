# -*- coding: utf-8 -*-
"""任务中心（去赚钱）：所有任务的起点。

包含两部分：

- ``TaskCenterModule``：只读识别（供 Recognizer 使用）；
- ``TaskCenter``：任务中心的操作门面（视觉起点按钮、日常任务行、进视频流）。
"""
from __future__ import annotations

import logging
import time

from .. import config, timing, vision
from ..overlays import OverlayRegistry
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch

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

    def is_watch_feed(self) -> bool:
        return self.nav.identify().module is ModuleId.VIDEO_FEED

    def is_task_center(self) -> bool:
        return self.nav.identify().module is ModuleId.TASK_CENTER

    # ---------- 日常任务入口 ----------
    def find_daily_task_action(self, title: str, button_text: str):
        """在任务中心找指定日常任务行右侧的按钮（不滚动）。"""
        return self.overlays.daily_task_entry.find(title, button_text)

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

    def scroll_to_top(self) -> None:
        """手指下拉 = 页面回到顶部；只在找不到锚点时用一次，避免触发刷新。"""
        w, h = self.device.window_size()
        self.device.swipe(w // 2, int(h * 0.35), w // 2, int(h * 0.75), duration=0.4)
        time.sleep(1.0)

    def scroll_up_once(self) -> None:
        """手指上滑 = 内容向上，露出更下方的「日常任务」列表。"""
        w, h = self.device.window_size()
        self.device.swipe(w // 2, int(h * 0.72), w // 2, int(h * 0.34), duration=0.35)
        time.sleep(1.0)

    # ---------- 开始条件：领金币 → 去看视频 ----------
    def enter_watch_task(self, max_attempts: int = 3) -> bool:
        """执行「领金币（如有）→ 去看视频」，进入看视频小任务页。

        状态机：
          - 按钮是「领金币」：点击后出现奖励弹窗，点「继续赚钱」会直接进入看视频页；
          - 按钮是「去看视频」：点击后直接进入看视频页；
          - 两种情况都用「是否出现红包挂件」来确认，不做文字识别。
        """
        for attempt in range(1, max_attempts + 1):
            if self.is_watch_feed():
                log.info("已进入看视频页")
                return True
            if not self.ensure():
                return False

            pos = self.action_point()
            if pos is None:
                self.scroll_to_top()
                pos = self.action_point()
            if pos is None:
                log.warning("未找到起点页的「领金币/去看视频」按钮")
                continue

            log.info("点击起点页按钮（领金币或去看视频）@ %s", pos)
            self.device.tap(*pos)
            if self._wait_feed_or_modal(timeout=8.0):
                return True
            log.info("第 %d 次尝试未进入看视频页，重试", attempt)

        log.warning("多次尝试后仍未进入看视频页")
        return False

    def _wait_feed_or_modal(self, timeout: float) -> bool:
        def step():
            time.sleep(config.POST_TAP_WAIT)
            if self.is_watch_feed():
                log.info("已进入看视频页")
                return True

            pos = vision.find_modal_continue(self.device.screenshot())
            if pos is None:
                return None

            log.info("检测到「任务完成奖励」弹窗，点击「继续赚钱」@ %s", pos)
            self.device.tap(*pos)
            ok = timing.wait_until(self.is_watch_feed, config.FEED_TIMEOUT,
                                   interval=config.POST_TAP_WAIT,
                                   desc="进入看视频页")
            if ok:
                log.info("已进入看视频页")
            return ok

        return bool(timing.poll(step, timeout, interval=0,
                                desc="进入看视频页"))
