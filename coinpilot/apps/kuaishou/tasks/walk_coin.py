# -*- coding: utf-8 -*-
"""小任务：走路赚金币。

流程
    任务中心「日常任务」行「走路赚金币」→ 右侧「去走路」，点击进入 H5
    活动页（``KwaiYodaWebViewActivity``）。页面按当天步数里程碑展示奖励：

    - 达到里程碑且尚未领取时，主按钮为「领取X金币」（一次领取全部已达标的
      奖励），点击后直接到账（无广告），按钮变为「再走N步领X金币」；
    - 未达到下一里程碑时按钮文案以「再走」开头，不是可领取状态；
    - 连续打卡天数在领取当天奖励后自动 +1。

    本任务进入活动页后，循环点击可领取按钮直到没有可领取按钮，然后结束。
    当天步数额外增长后可再次运行领取新增里程碑奖励。

结束条件
    活动页没有可点击的「领取」按钮；或达到调试上限/连续失败上限。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules.ids import ModuleId
from ..modules.walk import (all_milestones_claimed, node_label,
                            remaining_milestone_texts)
from .base import require_task_entry
from .... import timing
from ....screen import Screen
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)


class WalkCoinTask(BaseTask):
    name = "走路赚金币"

    def __init__(self, max_rounds: int = None, max_failures: int = None,
                 entry_scrolls: int = None, action_timeout: float = None,
                 round_delay_min: float = None,
                 round_delay_max: float = None):
        """
        max_rounds: 调试用，最多领取多少次后结束（0 = 直到没有可领取按钮）
        max_failures: 连续多少次未确认领取完成则结束
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        action_timeout: 点击「领取X金币」后等待按钮变化/已领取提示的秒数
        round_delay_min / round_delay_max: 两次领取之间的随机间隔
        """
        self.max_rounds = (config.WALK_MAX_ROUNDS
                           if max_rounds is None else max_rounds)
        self.max_failures = (config.WALK_MAX_FAILURES
                             if max_failures is None else max_failures)
        self.entry_scrolls = (config.WALK_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.action_timeout = (config.WALK_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.round_delay_min = (config.WALK_ROUND_DELAY_MIN
                                if round_delay_min is None
                                else round_delay_min)
        self.round_delay_max = (config.WALK_ROUND_DELAY_MAX
                                if round_delay_max is None
                                else round_delay_max)
        if self.round_delay_min > self.round_delay_max:
            self.round_delay_min, self.round_delay_max = (
                self.round_delay_max, self.round_delay_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.WALK)
        if page is not None and page.is_visible():
            screen = page.snapshot()
            if page.claim_actions(screen):
                return True
            remaining = remaining_milestone_texts(screen)
            if all_milestones_claimed(screen):
                return TaskResult.done(
                    "今日里程碑奖励已全部领取", code="done.completed")
            return TaskResult.limited(
                "尚有里程碑未达标或未领取", code="limit.incomplete",
                remaining=remaining)
        if not ctx.center.is_task_center():
            return False
        # 入口按钮始终是「去走路」，是否还有可领奖励需进入页面后判断
        return True

    def is_done(self, ctx) -> bool | None:
        page = ctx.nav.view(ModuleId.WALK)
        if page is not None and page.is_visible():
            return all_milestones_claimed(page.snapshot())
        return None

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.WALK)
        if page is not None and page.is_visible():
            return True
        entry = require_task_entry(
            ctx, "walk-coin", config.WALK_TASK_TITLE,
            scrolls=self.entry_scrolls)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)

        if page.wait_visible(config.WALK_ENTER_TIMEOUT):
            log.info("已进入走路赚金币活动页")
            return True
        log.warning("点击后未识别到走路赚金币活动页")
        return False

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.WALK)
        rounds = 0
        failures = 0

        while True:
            task_progress(ctx, "走路赚金币")
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 次领取，结束「%s」",
                         self.max_rounds, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", rounds=rounds)

            screen = page.snapshot()
            if not page.is_visible(screen):
                log.warning("当前不在走路赚金币活动页，结束「%s」", self.name)
                return TaskResult.blocked("当前不在走路赚金币活动页",
                                          rounds=rounds)

            actions = page.claim_actions(screen)
            if not actions:
                if all_milestones_claimed(screen):
                    log.info("今日里程碑奖励已全部领取，结束「%s」", self.name)
                    return TaskResult.done(
                        "今日里程碑奖励已全部领取",
                        code="done.completed", rounds=rounds)
                remaining = remaining_milestone_texts(screen)
                log.info("尚有里程碑未达标或未领取（%s），结束「%s」",
                         remaining, self.name)
                return TaskResult.limited(
                    "尚有里程碑未达标或未领取", code="limit.incomplete",
                    remaining=remaining, rounds=rounds)

            target = actions[0]
            text = node_label(target)
            log.info("▶ 第 %d 次：点击「%s」@ %s",
                     rounds + 1, text, target.bounds)
            ctx.device.click_bounds(target.bounds)
            rounds += 1

            if self._wait_claim_done(ctx, page, text):
                failures = 0
                log.info("「%s」领取完成", text)
            else:
                failures += 1
                log.warning("「%s」未确认领取完成（连续失败 %d/%d）",
                            text, failures, self.max_failures)
                if failures >= self.max_failures:
                    log.warning("连续 %d 次未确认领取，结束「%s」",
                                failures, self.name)
                    return TaskResult.blocked(
                        "连续未确认走路奖励领取", failures=failures,
                        last_text=text, rounds=rounds)

            timing.pause(self.round_delay_min, self.round_delay_max)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.WALK)
        if page is not None and page.is_visible():
            log.info("收尾：从走路赚金币活动页返回任务中心")
        super().finish(ctx)

    # ---------- 领取确认 ----------
    def _wait_claim_done(self, ctx, page, claimed_text: str) -> bool:
        """等待点击的「领取X金币」按钮消失/变为「再走...」或出现已领取提示。"""
        deadline = time.monotonic() + self.action_timeout
        while True:
            task_progress(ctx, f"等待走路奖励「{claimed_text}」到账")
            try:
                screen = page.snapshot()
            except Exception:
                screen = None
            if screen is not None and page.is_visible(screen):
                remaining = page.claim_actions(screen)
                if not any(node_label(n) == claimed_text
                           for n in remaining):
                    return True
                # 有些版本按钮文案保持不变，但页面出现已领取提示
                if ("已领取" in screen.joined_text()
                        and not remaining):
                    return True
                self._close_popup_if_any(ctx, screen)
            if time.monotonic() >= deadline:
                return False
            time.sleep(config.WALK_POLL_INTERVAL)

    def _close_popup_if_any(self, ctx, screen: Screen) -> bool:
        for text in config.WALK_POPUP_OK_TEXTS:
            node = screen.find_text(text)
            if node is not None and node.clickable and node.bounds:
                log.info("关闭走路奖励弹窗「%s」", text)
                ctx.device.click_bounds(node.bounds)
                time.sleep(0.8)
                return True
        return False
