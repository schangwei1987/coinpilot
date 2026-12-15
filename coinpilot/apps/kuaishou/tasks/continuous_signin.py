# -*- coding: utf-8 -*-
"""小任务：连续签到X天得X元。

入口
    任务中心「日常任务」列表中标题以「连续签到」开头的任务行，例如
    「连续签到14天得0.1元」（天数和金额会随活动变化）。真机实测：

    - 待签到：行描述「12.4-12.17 | 点击领取今天奖励」，右侧按钮
      「立即签到」；
    - 已签到：行描述变为「12.4-12.17 | 已签到12/14天」，按钮变为
      「查看日历」。

    点击该行**标题**即可直接完成签到（不进入独立活动页，也没有广告），
    金币到账后同一行状态立即更新。已签到的行不能重复点击，否则可能打开
    日历页，所以点击前先按行描述/按钮判断是否仍待签到。

流程
    1. ``start()`` 在任务中心查找标题以「连续签到」开头且处于待签到状态
       的任务行；当前屏没有时回顶后逐屏下滑查找；
    2. ``run()`` 点击标题左侧区域一次，等待同一行变为「已签到 / 查看日历」；
    3. 如果只有已签到的行，记录今日已完成并直接跳过。
"""
from __future__ import annotations

import logging

from .. import spec as config
from ..overlays.daily_task_entry import (
    DailyTaskEntryOverlay, title_click_bounds)
from .... import timing
from ....tasks.base import BaseTask, task_progress

log = logging.getLogger(__name__)


class ContinuousSigninTask(BaseTask):
    name = "连续签到X天得X元"

    def __init__(self, entry_scrolls: int = None, action_timeout: float = None,
                 max_attempts: int = None, poll_interval: float = None):
        """
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        action_timeout: 点击标题后等待行状态变为已签到的秒数
        max_attempts: 同一行最多点击尝试次数
        poll_interval: 等待状态更新的轮询间隔（秒）
        """
        self.entry_scrolls = (config.CONTINUOUS_SIGNIN_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.action_timeout = (config.CONTINUOUS_SIGNIN_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.max_attempts = (config.CONTINUOUS_SIGNIN_MAX_ATTEMPTS
                             if max_attempts is None else max_attempts)
        self.poll_interval = (config.CONTINUOUS_SIGNIN_POLL_INTERVAL
                              if poll_interval is None else poll_interval)
        self._row = None
        self._already_done = False
        self._saw_rows = False

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        if not ctx.center.is_task_center():
            return False
        rows = self._rows_on_screen(ctx)
        if not rows:
            # 入口可能在长列表屏幕外，交给 start() 滚动查找
            return True
        if not any(self._is_pending(row) for row in rows):
            log.info("连续签到任务今日已完成（%s），跳过", rows[0].title)
            return False
        return True

    def is_done(self, ctx) -> bool | None:
        if not ctx.center.is_task_center():
            return None
        rows = self._rows_on_screen(ctx)
        if not rows:
            return None
        return not any(self._is_pending(row) for row in rows)

    def start(self, ctx) -> bool:
        self._row = None
        self._already_done = False
        self._saw_rows = False
        if not ctx.center.ensure():
            return False
        row = self._find_pending_row(ctx)
        if row is None:
            if self._saw_rows:
                log.info("连续签到任务今日已完成，跳过")
                self._already_done = True
                return True
            log.info("未找到以「%s」开头的任务入口",
                     config.CONTINUOUS_SIGNIN_TITLE_PREFIX)
            ctx.center.scroll_to_top(times=3)
            return False
        self._row = row
        log.info("找到连续签到入口「%s」（%s）",
                 row.title, row.button_text or row.description)
        return True

    def run(self, ctx) -> None:
        if self._already_done:
            return
        row = self._row
        if row is None:
            log.warning("连续签到入口未定位，结束「%s」", self.name)
            return

        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "连续签到")
            current = self._find_same_row(ctx, row)
            if current is not None and not self._is_pending(current):
                log.info("「%s」今日已签到，跳过", current.title)
                return
            target = current or row
            bounds = title_click_bounds(target.title_bounds)
            log.info("▶ 点击连续签到标题「%s」完成签到 @ %s",
                     target.title, bounds)
            ctx.device.click_bounds(bounds)
            if self._wait_signed(ctx, target.title):
                log.info("「%s」签到完成", target.title)
                return
            log.warning("点击「%s」后未观察到已签到状态（%d/%d）",
                        target.title, attempt, self.max_attempts)
        log.warning("「%s」未能确认签到完成，结束「%s」", row.title, self.name)

    # ---------- 查找与状态 ----------
    @staticmethod
    def _overlay(ctx):
        return DailyTaskEntryOverlay(ctx.device)

    def _rows_on_screen(self, ctx):
        return self._overlay(ctx).find_rows_by_title_prefix(
            config.CONTINUOUS_SIGNIN_TITLE_PREFIX,
            screen=ctx.nav.snapshot())

    @staticmethod
    def _is_pending(row) -> bool:
        text = row.text
        if any(hint in text for hint in config.CONTINUOUS_SIGNIN_DONE_HINTS):
            return False
        if any(hint in text for hint in config.CONTINUOUS_SIGNIN_PENDING_HINTS):
            return True
        button = (row.button_text or "").strip()
        return bool(button and "签到" in button and "已" not in button)

    def _find_pending_row(self, ctx):
        self._saw_rows = False
        overlay = self._overlay(ctx)

        def check():
            """返回 (待签到行, 是否已看完当前屏的连续签到行)。"""
            rows = overlay.find_rows_by_title_prefix(
                config.CONTINUOUS_SIGNIN_TITLE_PREFIX,
                screen=ctx.nav.snapshot())
            if rows:
                self._saw_rows = True
            for row in rows:
                if self._is_pending(row):
                    return row, True
            # 同一屏已有连续签到行且全部已签到：本次活动通常只有一行，
            # 直接判定今日完成，不再把整个任务中心翻到底。
            return None, bool(rows)

        row, done = check()
        if done:
            return row
        for _ in range(3):
            ctx.center.scroll_to_top()
            row, done = check()
            if done:
                return row
        for _ in range(self.entry_scrolls):
            ctx.center.scroll_up_once()
            row, done = check()
            if done:
                return row
        return None

    def _find_same_row(self, ctx, row):
        for candidate in self._rows_on_screen(ctx):
            if candidate.title == row.title:
                return candidate
        return None

    def _wait_signed(self, ctx, title: str) -> bool:
        def done():
            matches = [row for row in self._rows_on_screen(ctx)
                       if row.title == title]
            return bool(matches) and not any(
                self._is_pending(row) for row in matches)

        return timing.wait_until(
            done, self.action_timeout, interval=self.poll_interval,
            desc=f"等待连续签到「{title}」完成")
