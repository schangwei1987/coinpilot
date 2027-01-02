# -*- coding: utf-8 -*-
"""看直播90秒（watch-live-90s）。

流程（按 90second.py 脚本整理并接入框架）：
1. 任务中心任务行标题「看直播90秒」，点击右侧按钮「看精彩直播领金币」
   进入直播间（标题点击兜底）；
2. 直播间挂件 ``pendant_task_status`` 每 ``sample_interval`` 秒读取一次：
   - 倒计时剩余秒数 ≤ ``end_threshold`` 时，额外等待 ``end_extra_wait`` 秒
     判定本轮完成；
   - 此前读到过倒计时、之后控件消失时，等待 ``missing_confirm_wait`` 秒
     判定本轮完成；
   - 挂件文案变为「已完成」立即判定完成；
   - 兜底超时 = 预计秒数（从标题提取，失败用 ``default_seconds``）
     + ``timeout_buffer``；
3. 退出直播间：按返回键后关闭「退出直播间」确认框（LivePopupGuard），
   再兜底按一次返回键并复用直播退出的关闭按钮/右滑策略；
4. 最多执行 ``max_rounds`` 轮（0 = 直到任务行完成或入口消失）。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..overlays.page_popups import LivePopupGuard
from .watch_live import (STATE_COUNTDOWN, STATE_DONE, WatchLiveTask,
                         parse_pendant_state)
from ....tasks.base import TaskResult, TaskUnavailableError, task_progress

log = logging.getLogger(__name__)

TASK_KEY = "watch-live-90s"
ENTRY_DONE_BUTTONS = ("已完成", "明日再来", "明日继续", "已领取")


class WatchLive90sTask(WatchLiveTask):
    """看直播90秒：倒计时结束即完成一轮，可配置多轮。"""

    name = config.LIVE_90S_TASK_TITLE
    title = config.LIVE_90S_TASK_TITLE

    def __init__(self,
                 max_rounds: int = config.LIVE_90S_MAX_ROUNDS,
                 sample_interval: float = config.LIVE_90S_SAMPLE_INTERVAL,
                 end_threshold: int = config.LIVE_90S_END_THRESHOLD,
                 end_extra_wait: float = config.LIVE_90S_END_EXTRA_WAIT,
                 missing_confirm_wait: float = (
                     config.LIVE_90S_MISSING_CONFIRM_WAIT),
                 timeout_buffer: float = config.LIVE_90S_TIMEOUT_BUFFER,
                 default_seconds: int = config.LIVE_90S_DEFAULT_SECONDS,
                 entry_scrolls: int = config.LIVE_90S_ENTRY_SCROLLS,
                 enter_timeout: float = config.LIVE_90S_ENTER_TIMEOUT,
                 exit_timeout: float = config.LIVE_90S_EXIT_TIMEOUT,
                 round_settle: float = config.LIVE_90S_ROUND_SETTLE):
        """
        max_rounds: 最多执行轮数；0 = 直到任务行完成或入口消失
        sample_interval: 直播间倒计时读取间隔（秒）
        end_threshold: 倒计时剩余秒数不大于该值时判定接近结束
        end_extra_wait: 到达阈值后额外等待的秒数
        missing_confirm_wait: 读到过倒计时后控件消失时的确认等待（秒）
        timeout_buffer: 兜底超时在预计时长基础上额外增加的秒数
        default_seconds: 无法从任务标题提取秒数时使用的默认时长
        entry_scrolls: 任务中心查找入口最多下滑屏数
        enter_timeout: 点击入口后等待进入直播间的秒数
        exit_timeout: 退出直播间时等待离开页面的秒数
        round_settle: 退出直播间后到下一轮开始前的等待秒数
        """
        if max_rounds < 0:
            raise ValueError("max_rounds 不能为负数")
        if sample_interval <= 0:
            raise ValueError("sample_interval 必须大于 0")
        if end_threshold < 0:
            raise ValueError("end_threshold 不能为负数")
        if end_extra_wait < 0:
            raise ValueError("end_extra_wait 不能为负数")
        if missing_confirm_wait < 0:
            raise ValueError("missing_confirm_wait 不能为负数")
        if timeout_buffer < 0:
            raise ValueError("timeout_buffer 不能为负数")
        if default_seconds <= 0:
            raise ValueError("default_seconds 必须大于 0")
        if entry_scrolls < 0:
            raise ValueError("entry_scrolls 不能为负数")
        if enter_timeout <= 0:
            raise ValueError("enter_timeout 必须大于 0")
        if exit_timeout <= 0:
            raise ValueError("exit_timeout 必须大于 0")
        if round_settle < 0:
            raise ValueError("round_settle 不能为负数")
        self.max_rounds = max_rounds
        self.sample_interval = sample_interval
        self.end_threshold = end_threshold
        self.end_extra_wait = end_extra_wait
        self.missing_confirm_wait = missing_confirm_wait
        self.timeout_buffer = timeout_buffer
        self.default_seconds = default_seconds
        self.entry_scrolls = entry_scrolls
        self.enter_timeout = enter_timeout
        self.exit_timeout = exit_timeout
        self.round_settle = round_settle

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return ctx.center is not None and ctx.center.is_task_center()

    def is_done(self, ctx) -> bool | None:
        # 任务行按钮状态不代表多轮是否全部完成，交给 start()/run() 判断
        return None

    def start(self, ctx) -> bool | TaskResult:
        if not ctx.center.ensure():
            log.warning("未能进入任务中心，看直播90秒任务暂不执行")
            return False
        entry = ctx.center.find_task_row(TASK_KEY, scrolls=self.entry_scrolls)
        if entry is None:
            log.warning("未找到任务入口「%s」", self.title)
            raise TaskUnavailableError("未找到任务入口", {"task": self.title})
        ctx.task_entry = entry
        if self._entry_done(entry):
            log.info("「%s」入口已是完成态（按钮=%r，描述=%r），跳过",
                     entry.title, entry.button_text, entry.description)
            return TaskResult.done(
                "今日已完成", code="done.already_done",
                **self._entry_evidence(entry))
        return self._enter_live(ctx, entry)

    def run(self, ctx) -> TaskResult:
        completed = 0
        timeouts = 0
        rounds = 0
        last_pendant = ""

        while True:
            task_progress(ctx, "看直播90秒")
            if rounds > 0:
                if self.max_rounds and rounds >= self.max_rounds:
                    break
                center_ok, row = self._locate_entry(ctx)
                if not center_ok:
                    log.warning("未能回到任务中心查找「%s」入口", self.title)
                    return TaskResult.blocked(
                        "未能回到任务中心", rounds=rounds, completed=completed,
                        timeouts=timeouts, last_pendant=last_pendant)
                if row is None:
                    log.info("任务中心未找到「%s」入口，结束", self.title)
                    return TaskResult.done(
                        "任务入口已消失，视为完成", code="done.completed",
                        rounds=rounds, completed=completed,
                        timeouts=timeouts, last_pendant=last_pendant)
                ctx.task_entry = row
                if self._entry_done(row):
                    log.info("「%s」任务行已完成（按钮=%r，描述=%r），结束",
                             row.title, row.button_text, row.description)
                    return TaskResult.done(
                        "今日已完成", code="done.already_done",
                        rounds=rounds, completed=completed,
                        timeouts=timeouts, last_pendant=last_pendant,
                        **self._entry_evidence(row))
                if not self._enter_live(ctx, row):
                    log.warning("第 %d 轮进入直播间失败", rounds + 1)
                    return TaskResult.blocked(
                        "进入直播间失败", rounds=rounds, completed=completed,
                        timeouts=timeouts, last_pendant=last_pendant)

            rounds += 1
            expected = self._entry_seconds(ctx.task_entry)
            log.info("========== 看直播90秒 第 %d 轮（预计 %d 秒）==========",
                     rounds, expected)
            outcome, last_pendant = self._wait_finish(ctx, expected)
            if outcome == "done":
                completed += 1
            else:
                timeouts += 1
                log.warning("第 %d 轮未检测到倒计时完成（%s），继续下一轮",
                            rounds, outcome)
            if not self._exit_live(ctx):
                return TaskResult.blocked(
                    "无法退出直播间", rounds=rounds, completed=completed,
                    timeouts=timeouts, last_pendant=last_pendant)
            if self.round_settle > 0:
                time.sleep(self.round_settle)

        # 达到轮次上限：再看一眼任务行是否已完成/入口已消失
        center_ok, row = self._locate_entry(ctx)
        if not center_ok:
            log.warning("未能回到任务中心核对「%s」入口", self.title)
            return TaskResult.blocked(
                "未能回到任务中心", rounds=rounds, completed=completed,
                timeouts=timeouts, last_pendant=last_pendant)
        if row is None:
            return TaskResult.done(
                "任务入口已消失，视为完成", code="done.completed",
                rounds=rounds, completed=completed, timeouts=timeouts,
                last_pendant=last_pendant)
        if self._entry_done(row):
            return TaskResult.done(
                "今日已完成", code="done.already_done",
                rounds=rounds, completed=completed, timeouts=timeouts,
                last_pendant=last_pendant, **self._entry_evidence(row))
        if completed:
            return TaskResult.limited(
                "达到轮次上限", code="limit.rounds",
                rounds=rounds, completed=completed, timeouts=timeouts,
                last_pendant=last_pendant)
        return TaskResult.limited(
            "等待直播倒计时超时", code="limit.timeout",
            rounds=rounds, completed=completed, timeouts=timeouts,
            last_pendant=last_pendant)

    # ---------- 入口 ----------
    def _locate_entry(self, ctx):
        """回到任务中心并查找入口，返回 ``(是否在任务中心, 入口行或 None)``。

        导航/查找异常按瞬态处理（``False``），不能误判为「入口消失，视为
        完成」；只有在任务中心确认找不到入口时才返回 ``(True, None)``。
        """
        try:
            center_ok = bool(ctx.center.ensure())
        except Exception as e:
            log.debug("任务中心 ensure 异常: %s", e)
            center_ok = False
        if not center_ok:
            return False, None
        try:
            return True, ctx.center.find_task_row(
                TASK_KEY, scrolls=self.entry_scrolls)
        except Exception as e:
            log.warning("查找「%s」入口失败: %s", self.title, e)
            return False, None

    def _enter_live(self, ctx, entry) -> bool:
        """点击入口进入直播间：优先点右侧「看精彩直播领金币」按钮，标题兜底。"""
        targets = []
        if entry.button_bounds:
            targets.append(("按钮", entry.button_text or config.LIVE_90S_ENTRY_BUTTON,
                            entry.button_bounds))
        title_target = entry.title_click_bounds or entry.title_bounds
        if title_target and all(title_target != bounds
                                for _, _, bounds in targets):
            targets.append(("标题", entry.title, title_target))
        for kind, label, bounds in targets:
            log.info("▶ 点击「%s」%s「%s」@ %s", entry.title, kind, label, bounds)
            ctx.device.click_bounds(bounds)
            if self._wait_live_room(ctx, self.enter_timeout):
                return True
            log.info("点击%s未进入直播间，尝试下一个点击目标", kind)
        return False

    def _entry_seconds(self, entry) -> int:
        title = (getattr(entry, "title", "") or "")
        match = re.search(r"(\d+)", title)
        if match:
            return max(1, int(match.group(1)))
        log.info("未能从「%s」提取秒数，使用默认值 %d",
                 title, self.default_seconds)
        return self.default_seconds

    # ---------- 等待倒计时结束 ----------
    def _wait_finish(self, ctx, expected_seconds: int):
        """等待本轮直播倒计时结束；返回 ``(结果, 最后挂件文案)``。

        结果：``"done"`` / ``"timeout"`` / ``"left"``。
        """
        started = time.monotonic()
        timeout = max(0.0, float(expected_seconds) + self.timeout_buffer)
        seen_countdown = False
        last_text = ""

        while time.monotonic() - started < timeout:
            task_progress(ctx, "看直播90秒")
            if not self._in_live(ctx):
                log.warning("观看中已不在直播间页面")
                return "left", last_text

            text = self._pendant_text(ctx)
            state, remaining = parse_pendant_state(text)
            if text:
                last_text = text

            if state == STATE_DONE:
                log.info("直播挂件已变为「%s」，本轮完成", text)
                return "done", last_text

            if state == STATE_COUNTDOWN:
                seen_countdown = True
                if remaining <= self.end_threshold:
                    log.info("倒计时：%s，剩余 %d 秒，额外等待 %.1f 秒后判定完成",
                             text, remaining, self.end_extra_wait)
                    if self.end_extra_wait > 0:
                        time.sleep(self.end_extra_wait)
                    return "done", last_text
                log.info("倒计时：%s（剩余 %d 秒）", text, remaining)
            else:
                if seen_countdown:
                    log.info("倒计时控件消失（此前已读到倒计时），"
                             "等待 %.1f 秒后判定完成", self.missing_confirm_wait)
                    if self.missing_confirm_wait > 0:
                        time.sleep(self.missing_confirm_wait)
                    return "done", last_text
                if text:
                    log.info("挂件文案暂无法识别：%s", text)
                else:
                    log.debug("暂未读到直播倒计时控件，继续等待")

            elapsed = time.monotonic() - started
            sleep_for = min(self.sample_interval, max(0.0, timeout - elapsed))
            if sleep_for <= 0:
                break
            time.sleep(sleep_for)

        log.warning("等待直播倒计时超时（%.0f 秒），强制继续", timeout)
        return "timeout", last_text

    # ---------- 退出直播间 ----------
    def _exit_live(self, ctx) -> bool:
        """退出直播间：返回键 → 关闭「退出直播间」确认框 → 再返回 → 复用父类兜底。"""
        if not self._in_live(ctx):
            return True

        log.info("退出直播间：按返回键")
        ctx.device.press_back()
        time.sleep(config.LIVE_90S_EXIT_BACK_SETTLE)

        if self._dismiss_exit_dialog(ctx):
            if self._wait_left_live(ctx, self.exit_timeout):
                self._after_exit_settle(ctx)
                return True

        if not self._in_live(ctx):
            self._after_exit_settle(ctx)
            return True

        log.info("退出直播间：再按一次返回键")
        ctx.device.press_back()
        if self._wait_left_live(ctx, self.exit_timeout):
            self._after_exit_settle(ctx)
            return True

        log.warning("返回键未退出直播间，改用关闭按钮/右滑兜底")
        return super()._exit_live(ctx)

    def _dismiss_exit_dialog(self, ctx) -> bool:
        try:
            snap = ctx.nav.snapshot() if ctx.nav is not None else None
        except Exception as e:
            log.debug("退出直播间确认框快照失败: %s", e)
            return False
        guard = LivePopupGuard(ctx.device)
        if guard.clear(screen=snap, settle=0.0) and guard.last_cleared_count:
            log.info("点击「退出直播间」确认退出")
            return True
        return False

    def finish(self, ctx) -> None:
        if self._in_live(ctx):
            self._exit_live(ctx)
        super().finish(ctx)
