# -*- coding: utf-8 -*-
"""小任务：连续签到X天得X元。

入口
    任务中心「日常任务」列表中标题形如「连续签到14天得0.1元」的任务行
    （天数和金额会随活动/账号变化）。真机实测：

    - 待签到：右侧按钮「立即签到」/「去签到」，行描述可能是
      「12.4-12.17 | 点击领取今天奖励」或「12.4-12.17 | 看广告领取今天奖励」；
    - 已签到：行描述变为「12.4-12.17 | 已签到12/14天」，按钮变为
      「查看日历」。

    行描述是运营文案，不稳定；因此行识别采用「标题格式 + 同一行右侧按钮」，
    只有按钮/描述都识别不了时才视为未知状态（例如快照处于懒加载/滚动过渡态，
    或任务中心入口弹窗的标题也以「连续签到」开头）。未知状态会重抓快照重试，
    不会当成「今日已完成」。

    点击该行**标题**即可直接完成签到（不进入独立活动页，也没有广告），
    金币到账后同一行状态立即更新。已签到的行不能重复点击，否则可能打开
    日历页，所以点击前先按右侧按钮/描述判断状态。

流程
    1. ``start()`` 在任务中心查找处于待签到状态的任务行；当前屏没有时
       回顶后逐屏下滑查找；
    2. ``run()`` 点击标题左侧区域一次，等待同一行变为「已签到 / 查看日历」；
    3. 如果只看到已签到的行，记录今日已完成并直接跳过。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..overlays.daily_task_entry import (
    DailyTaskEntryOverlay, title_click_bounds)
from .... import timing
from ....tasks.base import BaseTask, task_progress

log = logging.getLogger(__name__)

STATE_PENDING = "pending"
STATE_DONE = "done"
STATE_UNKNOWN = "unknown"
STATE_EMPTY = "empty"


class ContinuousSigninTask(BaseTask):
    name = "连续签到X天得X元"

    def __init__(self, entry_scrolls: int = None, action_timeout: float = None,
                 max_attempts: int = None, poll_interval: float = None,
                 state_retries: int = None):
        """
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        action_timeout: 点击标题后等待行状态变为已签到的秒数
        max_attempts: 同一行最多点击尝试次数
        poll_interval: 等待状态更新的轮询间隔（秒）
        state_retries: 行状态未知时重抓快照的次数
        """
        self.entry_scrolls = (config.CONTINUOUS_SIGNIN_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.action_timeout = (config.CONTINUOUS_SIGNIN_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.max_attempts = (config.CONTINUOUS_SIGNIN_MAX_ATTEMPTS
                             if max_attempts is None else max_attempts)
        self.poll_interval = (config.CONTINUOUS_SIGNIN_POLL_INTERVAL
                              if poll_interval is None else poll_interval)
        self.state_retries = (config.CONTINUOUS_SIGNIN_STATE_RETRIES
                              if state_retries is None else state_retries)
        self._row = None
        self._already_done = False
        self._saw_rows = False
        self._saw_done = False
        self._saw_unknown = False

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        if not ctx.center.is_task_center():
            return False
        state, row = self._screen_state(self._rows_on_screen(ctx))
        if state == STATE_PENDING:
            return True
        if state == STATE_DONE:
            log.info("连续签到任务今日已完成（%s），跳过", row.title)
            return False
        if state == STATE_UNKNOWN:
            # 可能是懒加载/弹窗等过渡态，交给 start() 重试确认，不能直接跳过
            self._log_unknown(row, "开始条件检查")
            return True
        return True

    def is_done(self, ctx) -> bool | None:
        if not ctx.center.is_task_center():
            return None
        state, _ = self._screen_state(self._rows_on_screen(ctx))
        if state == STATE_PENDING:
            return False
        if state == STATE_DONE:
            return True
        return None

    def start(self, ctx) -> bool:
        self._row = None
        self._already_done = False
        self._saw_rows = False
        self._saw_done = False
        self._saw_unknown = False
        if not ctx.center.ensure():
            return False
        row = self._find_pending_row(ctx)
        if row is None:
            if self._saw_done and not self._saw_unknown:
                log.info("连续签到任务今日已完成，跳过")
                self._already_done = True
                return True
            if self._saw_unknown:
                log.warning("连续签到行状态无法确认，不判定为已完成")
                ctx.center.scroll_to_top(times=3)
                return False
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
            if current is not None and self._row_state(current) == STATE_DONE:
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
    def _is_candidate(row) -> bool:
        """是否是连续签到任务行。

        首选标题正则；标题格式变化时退回到「连续签到」前缀，但要求已经
        配对到同一行右侧按钮，避免把只有标题的弹窗/过渡节点当成任务行。
        """
        title = (row.title or "").strip()
        if not title.startswith(config.CONTINUOUS_SIGNIN_TITLE_PREFIX):
            return False
        if re.match(config.CONTINUOUS_SIGNIN_TITLE_RE, title):
            return True
        return bool((row.button_text or "").strip())

    @classmethod
    def _row_state(cls, row) -> str | None:
        """返回 ``pending`` / ``done`` / ``unknown``；非候选行返回 None。"""
        if not cls._is_candidate(row):
            return None
        button = (row.button_text or "").strip()
        desc = (row.description or "").strip()
        if (button in config.CONTINUOUS_SIGNIN_DONE_BUTTONS
                or re.search(config.CONTINUOUS_SIGNIN_SIGNED_RE, desc)):
            return STATE_DONE
        if button in config.CONTINUOUS_SIGNIN_PENDING_BUTTONS:
            return STATE_PENDING
        if button and "签到" in button and "已" not in button:
            return STATE_PENDING
        return STATE_UNKNOWN

    @classmethod
    def _is_pending(cls, row) -> bool:
        """兼容旧调用：只判断是否为明确的待签到状态。"""
        return cls._row_state(row) == STATE_PENDING

    @classmethod
    def _screen_state(cls, rows):
        """汇总当前屏候选行的状态，返回 ``(state, row)``。

        只要有明确的待签到行就返回它；只有全部候选行都明确已签到才返回
        ``done``；存在无法识别的候选行（例如弹窗标题、半成品快照）时返回
        ``unknown``，调用方不得据此判定今日已完成。
        """
        candidates = []
        for row in rows:
            state = cls._row_state(row)
            if state is not None:
                candidates.append((row, state))
        for row, state in candidates:
            if state == STATE_PENDING:
                return STATE_PENDING, row
        if candidates and all(state == STATE_DONE for _, state in candidates):
            return STATE_DONE, candidates[0][0]
        if candidates:
            row = next(row for row, state in candidates
                       if state == STATE_UNKNOWN)
            return STATE_UNKNOWN, row
        return STATE_EMPTY, None

    @staticmethod
    def _log_unknown(row, where: str) -> None:
        log.warning("%s：连续签到行状态未识别（标题=%r 描述=%r 按钮=%r）",
                    where, row.title, row.description, row.button_text)

    def _evaluate(self, ctx):
        rows = self._overlay(ctx).find_rows_by_title_prefix(
            config.CONTINUOUS_SIGNIN_TITLE_PREFIX,
            screen=ctx.nav.snapshot())
        return self._screen_state(rows)

    def _evaluate_settled(self, ctx):
        """状态未知时等待并重抓快照，避免滚动/懒加载过渡态误判。"""
        state, row = self._evaluate(ctx)
        retries = max(0, int(self.state_retries))
        for attempt in range(1, retries + 1):
            if state != STATE_UNKNOWN:
                return state, row
            log.debug("连续签到行状态未识别，等待后重试（%d/%d）",
                      attempt, retries)
            if self.poll_interval:
                time.sleep(self.poll_interval)
            state, row = self._evaluate(ctx)
        return state, row

    def _find_pending_row(self, ctx):
        def handle(state, row):
            if state == STATE_PENDING:
                self._saw_rows = True
                return row
            if state == STATE_DONE:
                self._saw_rows = True
                self._saw_done = True
                log.info("连续签到任务已签到（%s | %s | %s）",
                         row.title, row.description, row.button_text)
            elif state == STATE_UNKNOWN:
                self._saw_rows = True
                self._saw_unknown = True
                self._log_unknown(row, "查找连续签到入口")
            return None

        state, row = self._evaluate_settled(ctx)
        found = handle(state, row)
        if found is not None or state == STATE_DONE:
            return found
        if state == STATE_UNKNOWN:
            return None
        for _ in range(3):
            ctx.center.scroll_to_top()
            state, row = self._evaluate_settled(ctx)
            found = handle(state, row)
            if found is not None or state == STATE_DONE:
                return found
            if state == STATE_UNKNOWN:
                return None
        for _ in range(self.entry_scrolls):
            ctx.center.scroll_up_once()
            state, row = self._evaluate_settled(ctx)
            found = handle(state, row)
            if found is not None or state == STATE_DONE:
                return found
            if state == STATE_UNKNOWN:
                return None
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
            return bool(matches) and all(
                self._row_state(row) == STATE_DONE for row in matches)

        return timing.wait_until(
            done, self.action_timeout, interval=self.poll_interval,
            desc=f"等待连续签到「{title}」完成")
