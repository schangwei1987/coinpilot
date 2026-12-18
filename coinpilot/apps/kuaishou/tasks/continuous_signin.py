# -*- coding: utf-8 -*-
"""小任务：连续签到X天得X元。

入口
    任务中心「日常任务」列表中标题形如「连续签到14天得0.1元」的任务行
    （天数和金额会随活动/账号变化）。真机实测：

    - 待签到：右侧按钮「立即签到」/「去签到」，行描述可能是
      「12.4-12.17 | 点击领取今天奖励」或「12.4-12.17 | 看广告领取今天奖励」；
    - 已签到：行描述变为「12.4-12.17 | 已签到12/14天」，按钮变为
      「查看日历」；
    - 看视频领取：2026-12 起部分账号待领取按钮变为「去看视频」，行描述
      「12.5-12.18 | 看视频2分钟领取今天奖励」。点击右侧按钮进入视频流，
      任务挂件 ``pendant_task_status`` 显示倒计时（``mm:ss`` / ``倒计时
      mm:ss``），看完后挂件显示「已完成」/自动返回；回到任务中心后同一行
      先变为「立即签到 / 点击领取今天奖励」，需要再点击标题领取，随后同一行
      变为已签到；
    - 其他未定义按钮：行是完整的（标题 + 同一行右侧按钮），但动作策略
      尚未实现。此时明确返回终态失败（TaskFailedError /
      TaskResult.failed），采证一次后不再重启重试，避免框架把文案变化
      误当成瞬态故障反复恢复。

    行描述是运营文案，不稳定；因此行识别采用「标题格式 + 同一行右侧按钮」。
    行不完整（标题命中但右侧按钮未配对，例如懒加载快照或任务中心入口弹窗
    标题也以「连续签到」开头）属于瞬态未知状态：重抓快照重试，仍不明确时
    交给框架恢复，不会当成「今日已完成」，也不会误判为未定义动作失败。

    点击该行**标题**即可直接完成签到（不进入独立活动页，也没有广告），
    金币到账后同一行状态立即更新。已签到的行不能重复点击，否则可能打开
    日历页，所以点击前先按右侧按钮/描述判断状态。

    找不到任务行（回顶并逐屏下滑后仍无匹配）视为「入口不存在」，返回
    TaskUnavailableError（框架输出 UNAVAILABLE，原因区分于「今日已签到」）。

流程
    1. ``start()`` 在任务中心查找处于待领取状态的任务行；当前屏没有时
       回顶后逐屏下滑查找；
    2. ``run()`` 按行状态分流：
       - 待签到（立即签到/去签到）：点击标题左侧区域一次，等待同一行变为
         「已签到 / 查看日历」；
       - 看视频领取（去看视频）：点击右侧按钮进入视频流，等待挂件倒计时
         归零/显示已完成；回任务中心后若行变为待签到则点击标题领取，等待
         同一行变为已签到；
    3. 如果只看到已签到的行，记录今日已完成并直接跳过。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..modules.ids import ModuleId
from ..overlays.daily_task_entry import title_click_bounds
from ..task_matching import task_title_rule
from .... import timing
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                           TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)

STATE_PENDING = "pending"
STATE_PENDING_VIDEO = "pending_video"  # 待领取，需先观看视频
STATE_DONE = "done"
STATE_UNSUPPORTED = "unsupported"   # 行完整但按钮动作未定义（终态失败）
STATE_UNKNOWN = "unknown"           # 行不完整/未渲染（瞬态，可重抓）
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
        self._done_title = ""
        self._saw_rows = False
        self._saw_done = False
        self._saw_unknown = False
        self._unsupported_row = None

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        if not ctx.center.is_task_center():
            return False
        state, row = self._screen_state(self._rows_on_screen(ctx))
        if state in (STATE_PENDING, STATE_PENDING_VIDEO):
            return True
        if state == STATE_DONE:
            log.info("连续签到任务今日已完成（%s），跳过", row.title)
            return False
        if state == STATE_UNKNOWN:
            # 可能是懒加载/弹窗等过渡态，交给 start() 重试确认，不能直接跳过
            self._log_unknown(row, "开始条件检查")
            return True
        if state == STATE_UNSUPPORTED:
            # 行完整但按钮动作未定义：交给 start() 统一返回终态失败并采证
            return True
        return True

    def is_done(self, ctx) -> bool | None:
        if not ctx.center.is_task_center():
            return None
        state, _ = self._screen_state(self._rows_on_screen(ctx))
        if state in (STATE_PENDING, STATE_PENDING_VIDEO):
            return False
        if state == STATE_DONE:
            return True
        return None

    def start(self, ctx) -> bool:
        self._row = None
        self._already_done = False
        self._done_title = ""
        self._saw_rows = False
        self._saw_done = False
        self._saw_unknown = False
        self._unsupported_row = None
        if not ctx.center.ensure():
            return False
        row = self._find_pending_row(ctx)
        if row is None:
            if self._unsupported_row is not None:
                self._raise_unsupported(self._unsupported_row,
                                        "查找连续签到入口")
            if self._saw_done and not self._saw_unknown:
                log.info("连续签到任务今日已完成，跳过")
                self._already_done = True
                return True
            if self._saw_unknown:
                log.warning("连续签到行状态无法确认，不判定为已完成")
                ctx.center.scroll_to_top(times=3)
                return False
            log.warning("未找到任务入口「%s」", self.name)
            ctx.center.scroll_to_top(times=3)
            raise TaskUnavailableError("未找到任务入口",
                                       {"task": self.name})
        self._row = row
        ctx.task_entry = row
        log.info("找到连续签到入口「%s」（按钮=%r 描述=%r）",
                 row.title, row.button_text, row.description)
        return True

    def run(self, ctx) -> TaskResult:
        if self._already_done:
            evidence = {"title": self._done_title} if self._done_title else {}
            return TaskResult.unavailable("今日已签到", **evidence)
        row = self._row
        if row is None:
            log.warning("连续签到入口未定位，结束「%s」", self.name)
            return TaskResult.blocked("连续签到入口未定位")

        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "连续签到")
            current = self._find_same_row(ctx, row)
            target = current or row
            state = self._row_state(target)
            if current is not None and state == STATE_DONE:
                log.info("「%s」今日已签到，跳过", current.title)
                return TaskResult.unavailable("今日已签到",
                                              title=current.title)
            if state == STATE_PENDING_VIDEO:
                log.info("「%s」需看视频领取（按钮=%r 描述=%r）",
                         target.title, target.button_text,
                         target.description)
                return self._run_watch_video(ctx, target)
            if state == STATE_UNSUPPORTED:
                self._log_unsupported(target, "执行连续签到")
                return TaskResult.failed(
                    self._unsupported_reason(target),
                    title=target.title,
                    description=target.description,
                    button=target.button_text)
            if self._click_title_and_wait(ctx, target):
                return TaskResult.done("签到完成", title=target.title)
            log.warning("点击「%s」后未观察到已签到状态（%d/%d）",
                        target.title, attempt, self.max_attempts)
        log.warning("「%s」未能确认签到完成，结束「%s」", row.title, self.name)
        return TaskResult.blocked(
            "未能确认连续签到完成", title=row.title,
            attempts=self.max_attempts)

    # ---------- 查找与状态 ----------
    def _rows_on_screen(self, ctx):
        return ctx.center.find_task_rows(
            "continuous-signin", screen=ctx.nav.snapshot())

    @staticmethod
    def _is_candidate(row) -> bool:
        """是否是连续签到任务行（按任务入口标题规则判断）。"""
        return task_title_rule("continuous-signin").matches(
            row.title, row.button_text, row.description)

    @classmethod
    def _row_state(cls, row) -> str | None:
        """返回 ``pending`` / ``pending_video`` / ``done`` / ``unsupported``
        / ``unknown``；非候选行返回 None。

        ``pending_video`` 表示按钮为「去看视频」，需先观看视频再领取；
        ``unsupported`` 表示行完整（标题 + 同一行右侧按钮）但按钮文案不在
        已定义动作里；``unknown`` 表示行不完整（按钮未配对）或处于过渡态。
        """
        if not cls._is_candidate(row):
            return None
        button = (row.button_text or "").strip()
        desc = (row.description or "").strip()
        if (button in config.CONTINUOUS_SIGNIN_DONE_BUTTONS
                or re.search(config.CONTINUOUS_SIGNIN_SIGNED_RE, desc)):
            return STATE_DONE
        if button in config.CONTINUOUS_SIGNIN_PENDING_BUTTONS:
            return STATE_PENDING
        if button in config.CONTINUOUS_SIGNIN_VIDEO_BUTTONS:
            return STATE_PENDING_VIDEO
        if button and "签到" in button and "已" not in button:
            return STATE_PENDING
        if not button or row.button_bounds is None:
            return STATE_UNKNOWN
        return STATE_UNSUPPORTED

    @classmethod
    def _is_pending(cls, row) -> bool:
        """兼容旧调用：是否为明确的待领取状态。"""
        return cls._row_state(row) in (STATE_PENDING, STATE_PENDING_VIDEO)

    @classmethod
    def _screen_state(cls, rows):
        """汇总当前屏候选行的状态，返回 ``(state, row)``。

        优先级：明确待签到 → 待看视频领取 → 行完整但动作未定义 →
        全部明确已签到 → 存在不完整/过渡态行。只有全部候选行都明确已签到
        才返回 ``done``；``unknown``/``unsupported`` 都不得据此判定今日已完成。
        """
        candidates = []
        for row in rows:
            state = cls._row_state(row)
            if state is not None:
                candidates.append((row, state))
        for row, state in candidates:
            if state == STATE_PENDING:
                return STATE_PENDING, row
        for row, state in candidates:
            if state == STATE_PENDING_VIDEO:
                return STATE_PENDING_VIDEO, row
        for row, state in candidates:
            if state == STATE_UNSUPPORTED:
                return STATE_UNSUPPORTED, row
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

    @staticmethod
    def _unsupported_reason(row) -> str:
        return (f"连续签到动作未定义：按钮={row.button_text!r}"
                f"（标题={row.title!r}）")

    @classmethod
    def _log_unsupported(cls, row, where: str) -> None:
        log.error("%s：%s（描述=%r）", where, cls._unsupported_reason(row),
                  row.description)

    @classmethod
    def _raise_unsupported(cls, row, where: str):
        cls._log_unsupported(row, where)
        raise TaskFailedError(
            cls._unsupported_reason(row),
            evidence={"title": row.title, "description": row.description,
                      "button": row.button_text, "state": STATE_UNSUPPORTED},
        )

    def _evaluate(self, ctx):
        rows = self._rows_on_screen(ctx)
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
        terminal = (STATE_DONE, STATE_UNKNOWN, STATE_UNSUPPORTED)

        def handle(state, row):
            if state in (STATE_PENDING, STATE_PENDING_VIDEO):
                self._saw_rows = True
                return row
            if state == STATE_DONE:
                self._saw_rows = True
                self._saw_done = True
                self._done_title = row.title
                log.info("连续签到任务已签到（%s | %s | %s）",
                         row.title, row.description, row.button_text)
            elif state == STATE_UNSUPPORTED:
                self._saw_rows = True
                self._unsupported_row = row
            elif state == STATE_UNKNOWN:
                self._saw_rows = True
                self._saw_unknown = True
                self._log_unknown(row, "查找连续签到入口")
            return None

        state, row = self._evaluate_settled(ctx)
        found = handle(state, row)
        if found is not None or state in terminal:
            return found
        for _ in range(3):
            ctx.center.scroll_to_top()
            state, row = self._evaluate_settled(ctx)
            found = handle(state, row)
            if found is not None or state in terminal:
                return found
        for _ in range(self.entry_scrolls):
            ctx.center.scroll_up_once()
            state, row = self._evaluate_settled(ctx)
            found = handle(state, row)
            if found is not None or state in terminal:
                return found
        return None

    def _find_same_row(self, ctx, row):
        for candidate in self._rows_on_screen(ctx):
            if candidate.title == row.title:
                return candidate
        return None

    def _locate_row(self, ctx, title: str):
        """在当前屏或回顶/逐屏下滑后查找同一标题行。"""
        def find():
            for candidate in self._rows_on_screen(ctx):
                if candidate.title == title:
                    return candidate
            return None

        row = find()
        if row is not None:
            return row
        for _ in range(3):
            ctx.center.scroll_to_top()
            row = find()
            if row is not None:
                return row
        for _ in range(self.entry_scrolls):
            ctx.center.scroll_up_once()
            row = find()
            if row is not None:
                return row
        return None

    # ---------- 看视频领取 ----------
    @staticmethod
    def _parse_video_seconds(text: str):
        m = re.search(config.CONTINUOUS_SIGNIN_VIDEO_COUNTDOWN_RE,
                      text or "")
        if not m:
            return None
        return int(m.group(1)) * 60 + int(m.group(2))

    @staticmethod
    def _video_pendant_done(text: str) -> bool:
        text = (text or "").strip()
        return any(text.startswith(hint)
                   for hint in config.CONTINUOUS_SIGNIN_VIDEO_DONE_TEXTS)

    @staticmethod
    def _video_required_seconds(row) -> int:
        m = re.search(config.CONTINUOUS_SIGNIN_VIDEO_DURATION_RE,
                      row.description or "")
        if not m:
            return 0
        value = int(m.group(1))
        return value * 60 if m.group(2) == "分钟" else value

    @staticmethod
    def _format_seconds(seconds) -> str:
        if seconds is None:
            return "未知"
        seconds = int(seconds)
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _wait_video_pendant(self, ctx, feed, timeout: float) -> str:
        """等待任务挂件出现，返回首次读到的文案；超时返回 ""。"""
        found = [""]

        def step():
            text = feed.task_pendant_text(ctx.nav.snapshot())
            if text:
                found[0] = text
                return True
            return False

        if timing.wait_until(step, timeout, interval=0.5,
                             desc="等待连续签到视频挂件"):
            return found[0]
        return ""

    def _run_watch_video(self, ctx, row) -> TaskResult:
        bounds = row.button_bounds
        if bounds is None:
            log.error("连续签到「%s」按钮不可点击", row.title)
            return TaskResult.failed(
                "连续签到看视频按钮不可点击", title=row.title,
                button=row.button_text)
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if feed is None:
            log.error("无法获取视频流页面门面")
            return TaskResult.blocked("无法获取视频流页面")
        started = time.time()
        log.info("▶ 点击连续签到「%s」按钮「%s」@ %s",
                 row.title, row.button_text, bounds)
        ctx.device.click_bounds(bounds)

        text = self._wait_video_pendant(
            ctx, feed, config.CONTINUOUS_SIGNIN_VIDEO_ENTER_TIMEOUT)
        if not text:
            log.warning("点击「%s」后未检测到视频任务挂件", row.button_text)
            return TaskResult.blocked(
                "点击去看视频后未检测到视频任务挂件",
                title=row.title, button=row.button_text,
                in_task_center=bool(ctx.center.is_task_center()))

        required = self._video_required_seconds(row)
        first = self._parse_video_seconds(text)
        base = max(required, first or 0)
        if base:
            budget = min(config.CONTINUOUS_SIGNIN_VIDEO_MAX_WAIT,
                         base + config.CONTINUOUS_SIGNIN_VIDEO_EXTRA_BUFFER)
        else:
            budget = config.CONTINUOUS_SIGNIN_VIDEO_MAX_WAIT
        deadline = started + budget
        log.info("开始观看连续签到视频（挂件=%r，任务时长=%s，上限=%s）",
                 text,
                 self._format_seconds(required) if required else "未知",
                 self._format_seconds(budget))

        last = None
        stall = 0
        missing = 0
        zero_since = None
        while time.time() < deadline:
            task_progress(ctx, "连续签到看视频")
            screen = ctx.nav.snapshot()
            text = feed.task_pendant_text(screen)
            if self._video_pendant_done(text):
                log.info("连续签到视频挂件已完成")
                break
            seconds = self._parse_video_seconds(text)
            if seconds is not None:
                missing = 0
                if seconds <= 0:
                    if zero_since is None:
                        zero_since = time.time()
                        log.info("连续签到视频倒计时归零，等待挂件完成")
                    elif (time.time() - zero_since
                          >= config.CONTINUOUS_SIGNIN_VIDEO_ZERO_GRACE):
                        log.info("连续签到视频倒计时归零后 %.0fs 仍未出现"
                                 "已完成，结束观看",
                                 time.time() - zero_since)
                        break
                    last = 0
                    stall = 0
                elif seconds == last:
                    stall += 1
                    replay = (config.CONTINUOUS_SIGNIN_VIDEO_REPLAY_HINT
                              in (screen.xml or ""))
                    if (replay or stall
                            >= config.CONTINUOUS_SIGNIN_VIDEO_STALL_POLLS):
                        log.info("连续签到视频倒计时停滞（%s）%s，上滑换视频",
                                 self._format_seconds(seconds),
                                 "（点击重播）" if replay else "")
                        if not feed.swipe_next():
                            log.warning("上滑后未能回到视频流")
                        last = None
                        stall = 0
                        missing = 0
                        time.sleep(
                            config.CONTINUOUS_SIGNIN_VIDEO_SWIPE_WAIT)
                        continue
                else:
                    if last is None:
                        log.info("连续签到视频倒计时：%s",
                                 self._format_seconds(seconds))
                    stall = 0
                    zero_since = None
                    last = seconds
            else:
                if last == 0 or ctx.center.is_task_center():
                    log.info("连续签到视频倒计时结束后离开视频流")
                    break
                replay = (config.CONTINUOUS_SIGNIN_VIDEO_REPLAY_HINT
                          in (screen.xml or ""))
                if replay:
                    log.info("连续签到视频显示「点击重播」，上滑换视频")
                    if not feed.swipe_next():
                        log.warning("上滑后未能回到视频流")
                    last = None
                    stall = 0
                    missing = 0
                    time.sleep(config.CONTINUOUS_SIGNIN_VIDEO_SWIPE_WAIT)
                    continue
                missing += 1
                if missing >= config.CONTINUOUS_SIGNIN_VIDEO_MISSING_POLLS:
                    log.warning("连续签到视频挂件连续 %d 次不可见，结束观看",
                                missing)
                    break
            time.sleep(config.CONTINUOUS_SIGNIN_VIDEO_SAMPLE_INTERVAL)
        else:
            log.warning("观看连续签到视频超时（%s）",
                        self._format_seconds(budget))

        elapsed = time.time() - started
        if not ctx.center.ensure():
            log.warning("观看连续签到视频后无法回到任务中心")
            return TaskResult.blocked(
                "观看视频后无法回到任务中心", title=row.title,
                watched_seconds=round(elapsed))
        final = self._locate_row(ctx, row.title)
        if final is None:
            log.warning("观看视频后未找到连续签到任务行「%s」", row.title)
            return TaskResult.blocked(
                "观看视频后未找到连续签到任务行", title=row.title,
                watched_seconds=round(elapsed))
        state = self._row_state(final)
        if state == STATE_DONE:
            log.info("「%s」看视频签到完成", final.title)
            return TaskResult.done(
                "看视频签到完成", title=final.title,
                watched_seconds=round(elapsed))
        if state == STATE_UNSUPPORTED:
            self._log_unsupported(final, "观看视频后校验")
            return TaskResult.failed(
                self._unsupported_reason(final), title=final.title,
                description=final.description, button=final.button_text,
                watched_seconds=round(elapsed))
        if state == STATE_PENDING:
            # 实测：看完视频后行变为「立即签到 / 点击领取今天奖励」，
            # 还需要再点击标题领取当天奖励才算完成。
            log.info("观看视频后「%s」变为待签到（按钮=%r），点击标题领取",
                     final.title, final.button_text)
            for attempt in range(1, self.max_attempts + 1):
                task_progress(ctx, "连续签到")
                if self._click_title_and_wait(ctx, final):
                    return TaskResult.done(
                        "看视频签到完成", title=final.title,
                        watched_seconds=round(elapsed))
                log.warning("看视频后点击「%s」未确认签到（%d/%d）",
                            final.title, attempt, self.max_attempts)
            return TaskResult.blocked(
                "看视频后未能确认签到完成", title=row.title,
                state=state, button=final.button_text,
                watched_seconds=round(elapsed))
        if self._wait_signed(ctx, row.title):
            log.info("「%s」看视频签到完成", row.title)
            return TaskResult.done(
                "看视频签到完成", title=row.title,
                watched_seconds=round(elapsed))
        log.warning("观看视频后「%s」仍未确认已签到（状态=%s 按钮=%r）",
                    row.title, state, final.button_text)
        return TaskResult.blocked(
            "观看视频后未确认签到完成", title=row.title, state=state,
            button=final.button_text, watched_seconds=round(elapsed))

    def _click_title_and_wait(self, ctx, row) -> bool:
        bounds = title_click_bounds(row.title_bounds)
        log.info("▶ 点击连续签到标题「%s」完成签到 @ %s",
                 row.title, bounds)
        ctx.device.click_bounds(bounds)
        if self._wait_signed(ctx, row.title):
            log.info("「%s」签到完成", row.title)
            return True
        return False

    def _wait_signed(self, ctx, title: str) -> bool:
        def done():
            matches = [row for row in self._rows_on_screen(ctx)
                       if row.title == title]
            return bool(matches) and all(
                self._row_state(row) == STATE_DONE for row in matches)

        return timing.wait_until(
            done, self.action_timeout, interval=self.poll_interval,
            desc=f"等待连续签到「{title}」完成")
