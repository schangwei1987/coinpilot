# -*- coding: utf-8 -*-
"""看直播90秒（watch-live-90s）。

入口
    任务中心任务行标题「看直播90秒」，右侧按钮「看精彩直播领金币」；点击
    按钮（失败再点标题）进入 ``LiveSlideActivity`` 直播间。

行状态（标题规则 ``spec.LIVE_90S_TASK_TITLE_RULE``，按钮只做状态/动作）
    - ``pending``：按钮为 ``LIVE_90S_PENDING_BUTTONS``（看精彩直播领金币 / …）；
    - ``done``：按钮为 ``LIVE_90S_DONE_BUTTONS``（已完成 / 明日再来 / …）
      或描述命中 ``LIVE_90S_DONE_HINTS``；
    - ``unsupported``：行完整但按钮不在白名单 → 终态 ``TaskFailedError``，不点击；
    - ``unknown``：行不完整（按钮未配对）或过渡态 → 重抓快照有限次，仍不明确
      按瞬态处理，不能当作已完成。

流程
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

结果语义
    - 任务行已完成（按钮/描述）→ ``done.already_done``；
    - 任务入口消失或再次查找无待执行行 → ``done.completed``；
    - 达到轮次上限且仍有待执行行 → ``limited(code="limit.cap")``；
    - 未检测到任何一轮完成、等待倒计时超时 → ``limited(code="limit.fallback")``；
    - 入口缺失 → ``TaskUnavailableError``（``unavailable.entry_missing``）；
    - 行完整但按钮未定义 → ``TaskFailedError``（``failed.unsupported``）；
    - 回任务中心 / 进直播间 / 退直播间失败、行状态无法确认 → 瞬态 ``blocked``。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..overlays.page_popups import LivePopupGuard
from .base import search_task_entry
from .watch_live import (STATE_COUNTDOWN, STATE_DONE, WatchLiveTask,
                         parse_pendant_state)
from ....tasks.base import (TaskFailedError, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)

TASK_KEY = "watch-live-90s"

STATE_PENDING = "pending"
STATE_DONE = "done"
STATE_UNSUPPORTED = "unsupported"
STATE_UNKNOWN = "unknown"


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
                 round_settle: float = config.LIVE_90S_ROUND_SETTLE,
                 state_retries: int = config.LIVE_90S_STATE_RETRIES,
                 poll_interval: float = config.LIVE_90S_POLL_INTERVAL):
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
        state_retries: 行不完整/过渡态时重抓快照的次数
        poll_interval: 重抓快照前的等待间隔（秒）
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
        if state_retries < 0:
            raise ValueError("state_retries 不能为负数")
        if poll_interval < 0:
            raise ValueError("poll_interval 不能为负数")
        # 复用父类的直播间判定/挂件读取/退出兜底方法，补齐其依赖的属性。
        super().__init__(sample_interval=sample_interval,
                         entry_scrolls=entry_scrolls,
                         enter_timeout=enter_timeout)
        self.max_rounds = max_rounds
        self.end_threshold = end_threshold
        self.end_extra_wait = end_extra_wait
        self.missing_confirm_wait = missing_confirm_wait
        self.timeout_buffer = timeout_buffer
        self.default_seconds = default_seconds
        self.exit_timeout = exit_timeout
        self.round_settle = round_settle
        self.state_retries = state_retries
        self.poll_interval = poll_interval
        self._done_rows = []
        self._unsupported_row = None
        self._unknown_row = None

    # ---------- 行状态 ----------
    @classmethod
    def _row_state(cls, entry) -> str:
        """返回 ``pending`` / ``done`` / ``unsupported`` / ``unknown``。"""
        button = (entry.button_text or "").strip()
        description = (entry.description or "").strip()
        if (button in config.LIVE_90S_DONE_BUTTONS
                or any(hint in description
                       for hint in config.LIVE_90S_DONE_HINTS)):
            return STATE_DONE
        if not button or entry.button_bounds is None:
            return STATE_UNKNOWN
        if button in config.LIVE_90S_PENDING_BUTTONS:
            return STATE_PENDING
        return STATE_UNSUPPORTED

    @staticmethod
    def _evidence(entry, state: str) -> dict:
        return {"title": entry.title, "description": entry.description,
                "button": entry.button_text, "state": state}

    @staticmethod
    def _unsupported_reason(entry) -> str:
        return (f"看直播90秒动作未定义：按钮={entry.button_text!r}"
                f"（标题={entry.title!r}）")

    @classmethod
    def _raise_unsupported(cls, entry, where: str):
        log.error("%s：%s（描述=%r）", where, cls._unsupported_reason(entry),
                  entry.description)
        raise TaskFailedError(
            cls._unsupported_reason(entry),
            evidence=cls._evidence(entry, STATE_UNSUPPORTED),
            code="failed.unsupported",
        )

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
        try:
            entry = self._find_entry(ctx)
        except Exception as e:
            log.warning("查找「%s」入口失败: %s", self.title, e)
            return False
        if entry is None:
            if self._unsupported_row is not None:
                self._raise_unsupported(self._unsupported_row,
                                        "查看看直播90秒入口")
            if self._unknown_row is not None:
                log.warning("「%s」行状态无法确认（标题=%r 按钮=%r），"
                            "不判定为已完成", self.title,
                            self._unknown_row.title,
                            self._unknown_row.button_text)
                return False
            if self._done_rows:
                row = self._done_rows[0]
                log.info("「%s」入口已是完成态（按钮=%r，描述=%r），跳过",
                         row.title, row.button_text, row.description)
                return TaskResult.done(
                    "今日已完成", code="done.already_done",
                    **self._evidence(row, STATE_DONE))
            log.warning("未找到任务入口「%s」", self.title)
            raise TaskUnavailableError(
                "未找到任务入口",
                {"task": self.title, "task_key": TASK_KEY},
                code="unavailable.entry_missing",
            )
        ctx.task_entry = entry
        log.info("找到看直播90秒入口「%s」（按钮=%r 描述=%r）",
                 entry.title, entry.button_text, entry.description)
        if not self._enter_live(ctx, entry):
            log.warning("点击「%s」后未进入直播间", entry.title)
            return False
        return True

    def run(self, ctx) -> TaskResult:
        completed = 0
        timeouts = 0
        rounds = 0
        last_pendant = ""
        last_entry = ctx.task_entry

        while True:
            task_progress(ctx, "看直播90秒")
            if rounds > 0:
                if self.max_rounds and rounds >= self.max_rounds:
                    break
                if not self._ensure_center(ctx):
                    log.warning("未能回到任务中心查找「%s」入口", self.title)
                    return TaskResult.blocked(
                        "未能回到任务中心", rounds=rounds,
                        completed=completed, timeouts=timeouts,
                        last_pendant=last_pendant,
                        **self._last_evidence(last_entry))
                try:
                    entry = self._find_entry(ctx)
                except Exception as e:
                    log.warning("查找「%s」入口失败: %s", self.title, e)
                    return TaskResult.blocked(
                        "查找任务入口失败", rounds=rounds,
                        completed=completed, timeouts=timeouts,
                        last_pendant=last_pendant,
                        **self._last_evidence(last_entry))
                result = self._check_entry_result(
                    entry, last_entry, rounds, completed, timeouts,
                    last_pendant)
                if result is not None:
                    return result
                ctx.task_entry = entry
                last_entry = entry
                if not self._enter_live(ctx, entry):
                    log.warning("第 %d 轮进入直播间失败", rounds + 1)
                    return TaskResult.blocked(
                        "进入直播间失败", rounds=rounds,
                        completed=completed, timeouts=timeouts,
                        last_pendant=last_pendant,
                        **self._evidence(entry, STATE_PENDING))

            entry = ctx.task_entry
            last_entry = entry
            rounds += 1
            expected = self._entry_seconds(entry)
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
                    timeouts=timeouts, last_pendant=last_pendant,
                    **self._evidence(entry, STATE_PENDING))
            if self.round_settle > 0:
                time.sleep(self.round_settle)

        # 达到轮次上限：再看一眼任务行是否已完成/入口已消失
        if not self._ensure_center(ctx):
            log.warning("未能回到任务中心核对「%s」入口", self.title)
            return TaskResult.blocked(
                "未能回到任务中心", rounds=rounds, completed=completed,
                timeouts=timeouts, last_pendant=last_pendant,
                **self._last_evidence(last_entry))
        try:
            entry = self._find_entry(ctx)
        except Exception as e:
            log.warning("查找「%s」入口失败: %s", self.title, e)
            return TaskResult.blocked(
                "查找任务入口失败", rounds=rounds, completed=completed,
                timeouts=timeouts, last_pendant=last_pendant,
                **self._last_evidence(last_entry))
        result = self._check_entry_result(
            entry, last_entry, rounds, completed, timeouts, last_pendant)
        if result is not None:
            return result
        state = self._row_state(entry)
        if completed == 0 and timeouts >= rounds:
            log.info("达到轮次上限 %d，等待直播倒计时均超时，按兜底结束",
                     self.max_rounds)
            return TaskResult.limited(
                "等待直播倒计时超时", code="limit.fallback",
                rounds=rounds, completed=completed, timeouts=timeouts,
                last_pendant=last_pendant,
                **self._evidence(entry, state))
        log.info("达到轮次上限 %d，仍有待执行任务行（%s）",
                 self.max_rounds, entry.title)
        return TaskResult.limited(
            "达到轮次上限", code="limit.cap",
            rounds=rounds, completed=completed, timeouts=timeouts,
            last_pendant=last_pendant,
            **self._evidence(entry, state))

    def _check_entry_result(self, entry, last_entry, rounds, completed,
                            timeouts, last_pendant):
        """按扫描结果给出终态结果；仍可继续执行（有待执行行）返回 None。"""
        common = dict(rounds=rounds, completed=completed,
                      timeouts=timeouts, last_pendant=last_pendant)
        if self._unsupported_row is not None:
            row = self._unsupported_row
            log.error("查看看直播90秒入口：%s（描述=%r）",
                      self._unsupported_reason(row), row.description)
            return TaskResult.failed(
                self._unsupported_reason(row), code="failed.unsupported",
                **common, **self._evidence(row, STATE_UNSUPPORTED))
        if self._unknown_row is not None:
            row = self._unknown_row
            log.warning("「%s」行状态无法确认（标题=%r 按钮=%r），不判定为完成",
                        self.title, row.title, row.button_text)
            return TaskResult.blocked(
                "任务行状态无法确认", **common,
                **self._evidence(row, STATE_UNKNOWN))
        if entry is not None:
            return None
        if self._done_rows:
            row = self._done_rows[0]
            log.info("「%s」任务行已完成（按钮=%r，描述=%r），结束",
                     row.title, row.button_text, row.description)
            return TaskResult.done(
                "今日已完成", code="done.already_done", **common,
                **self._evidence(row, STATE_DONE))
        log.info("任务中心未找到「%s」入口，结束", self.title)
        evidence = (self._evidence(last_entry, "entry_gone")
                    if last_entry is not None else {})
        return TaskResult.done(
            "任务入口已消失，视为完成", code="done.completed",
            **common, **evidence)

    @staticmethod
    def _last_evidence(entry) -> dict:
        if entry is None:
            return {}
        return WatchLive90sTask._evidence(entry, STATE_PENDING)

    def _ensure_center(self, ctx) -> bool:
        try:
            return bool(ctx.center.ensure())
        except Exception as e:
            log.debug("任务中心 ensure 异常: %s", e)
            return False

    # ---------- 入口 ----------
    def _find_entry(self, ctx):
        """在任务中心查找「看直播90秒」入口（回顶后逐屏下滑）。

        扫描期间记录已完成 / 未定义按钮 / 状态未确认行，供调用方区分
        「全部已完成」「动作未定义」「无入口」与「无法确认」。
        """
        self._done_rows = []
        self._unsupported_row = None
        self._unknown_row = None

        def finder(screen):
            rows = ctx.center.find_task_rows(TASK_KEY, screen=screen)
            if not rows:
                return None
            screen, states = self._classify(ctx, screen, rows)
            pending = None
            for row, state in states:
                if state == STATE_PENDING:
                    if pending is None:
                        pending = row
                elif state == STATE_UNSUPPORTED:
                    if self._unsupported_row is None:
                        self._unsupported_row = row
                elif state == STATE_DONE:
                    if row not in self._done_rows:
                        self._done_rows.append(row)
                elif state == STATE_UNKNOWN:
                    if self._unknown_row is None:
                        self._unknown_row = row
            if pending is None:
                return None
            return self._settle_row(ctx, pending, screen)

        return search_task_entry(ctx, finder, scrolls=self.entry_scrolls,
                                 label=self.title)

    def _classify(self, ctx, screen, rows):
        """对当前屏候选行分类；存在不完整行时重抓快照有限次。"""
        states = [(row, self._row_state(row)) for row in rows]
        for attempt in range(1, max(0, int(self.state_retries)) + 1):
            if not any(state == STATE_UNKNOWN for _, state in states):
                break
            log.debug("看直播90秒行状态未识别，等待后重抓（%d/%d）",
                      attempt, self.state_retries)
            if self.poll_interval > 0:
                time.sleep(self.poll_interval)
            try:
                screen = ctx.nav.snapshot() if ctx.nav is not None else screen
                refreshed = ctx.center.find_task_rows(
                    TASK_KEY, screen=screen)
            except Exception as e:
                log.debug("重抓任务行失败（忽略）: %s", e)
                break
            if not refreshed:
                break
            rows = refreshed
            states = [(row, self._row_state(row)) for row in rows]
        return screen, states

    def _settle_row(self, ctx, row, screen):
        """找到行后把标题滚到屏幕中部，避免行被底栏遮挡导致点击失效。"""
        settle = getattr(ctx.center, "settle_title_screen", None)
        if not callable(settle):
            return row
        try:
            settled = settle(row.title, screen)
            if settled is None or settled is screen:
                return row
            rows = ctx.center.find_task_rows(TASK_KEY, screen=settled)
        except Exception as e:
            log.debug("任务行标题居中失败（忽略）: %s", e)
            return row
        for candidate in rows:
            if (candidate.title == row.title
                    and self._row_state(candidate) == STATE_PENDING):
                return candidate
        return row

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
