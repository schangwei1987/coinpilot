# -*- coding: utf-8 -*-
"""观看直播赚海量金币（watch-live）。

流程（43.122 实测）：
1. 任务中心精确匹配标题「观看直播赚海量金币」，点标题左侧区域进入
   ``LiveSlideActivity`` 直播间（不点右侧里程碑挂件）。
2. 直播间内任务挂件 ``kem_activity_task_pendant`` 的状态节点
   ``pendant_task_status`` 文案为「倒计时14:51」（mm:ss）。
   每 30 秒读取一次，直到文案变为「已完成」即完成本任务。
   注意：任务行下方还有 15/45/90/150 分钟里程碑卡片，首个倒计时完成并不代表
   整行按钮变为「已完成」，因此以挂件「已完成」为准，完成后退出直播间收尾，
   不自动接着等下一档倒计时。
3. 异常情况：时间控件消失（或读不出倒计时/完成态）或连续 ``stall_polls``
   次（默认 3 次）读数不变 → 退出直播间，回到任务中心从原入口重新进入。
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata

from .. import spec as config
from .base import bring_app_back
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)

STATE_COUNTDOWN = "countdown"
STATE_DONE = "done"
STATE_UNKNOWN = "unknown"

ENTRY_DONE_BUTTONS = ("已完成", "明日再来", "明日继续", "已领取")


def find_pendant_text(screen) -> str:
    """直播间任务挂件 ``pendant_task_status`` 文本；没有返回 ""。"""
    if screen is None:
        return ""
    for node in screen.nodes:
        rid = node.rid or ""
        if (rid == config.LIVE_PENDANT_STATUS_RID
                or rid.endswith(":id/pendant_task_status")):
            return (node.text or node.desc or "").strip()
    return ""


def parse_pendant_state(text: str):
    """解析挂件状态：返回 ``(state, 剩余秒数)``。"""
    normalized = unicodedata.normalize("NFKC", text or "")
    compact = re.sub(r"\s+", "", normalized)
    if not compact:
        return STATE_UNKNOWN, None
    if any(hint in compact for hint in config.LIVE_DONE_TEXTS):
        return STATE_DONE, None
    m = re.search(config.LIVE_COUNTDOWN_RE, compact)
    if m:
        return STATE_COUNTDOWN, int(m.group(1)) * 60 + int(m.group(2))
    return STATE_UNKNOWN, None


def is_live_room(screen=None, activity: str = "") -> bool:
    """是否处于直播间页面。"""
    if config.LIVE_ACTIVITY_HINT in (activity or ""):
        return True
    if screen is not None:
        act = getattr(screen, "activity", "") or ""
        if config.LIVE_ACTIVITY_HINT in act:
            return True
        for node in screen.nodes:
            rid = node.rid or ""
            if rid.endswith(":id/live_slide_view_pager"):
                return True
    return False


class WatchLiveTask(BaseTask):
    name = config.LIVE_TASK_TITLE
    title = config.LIVE_TASK_TITLE

    def __init__(self, sample_interval: float = 30.0,
                 stall_polls: int = 3,
                 max_reentries: int = 0,
                 max_minutes: float = 0.0,
                 entry_scrolls: int = 30,
                 enter_timeout: float = 12.0,
                 recovery_attempts: int = 5,
                 missing_grace: float = None):
        """
        sample_interval: 直播间时间控件读取间隔（秒），默认 30
        stall_polls: 连续多少次时间控件读数不变判定异常，默认 3
        max_reentries: 整场任务异常重进直播间的总次数上限；0 = 不限制
        max_minutes: 调试用累计最长执行分钟数；0 = 不限制，直到挂件完成
        entry_scrolls: 任务中心查找入口最多下滑屏数
        enter_timeout: 点击入口后等待进入直播间的秒数
        recovery_attempts: 单次异常恢复中连续尝试重进直播间的最大次数
        missing_grace: 刚进入直播间尚未读到倒计时时的挂件挂载宽限秒数
            （读到倒计时后控件再消失立即按异常退出重进）
        """
        self.sample_interval = sample_interval
        self.stall_polls = stall_polls
        self.max_reentries = max_reentries
        self.max_minutes = max_minutes
        self.entry_scrolls = entry_scrolls
        self.enter_timeout = enter_timeout
        self.recovery_attempts = recovery_attempts
        self.missing_grace = (config.LIVE_MISSING_GRACE
                              if missing_grace is None else missing_grace)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return ctx.center is not None and ctx.center.is_task_center()

    def is_done(self, ctx) -> bool | None:
        # 行下方有多个分钟里程碑，行按钮状态不代表首个倒计时是否完成
        return None

    def start(self, ctx) -> bool | TaskResult:
        if not ctx.center.ensure():
            log.warning("未能进入任务中心，观看直播任务暂不执行")
            return False
        entry = ctx.center.find_task_row(
            "watch-live", scrolls=self.entry_scrolls)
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

        target = entry.title_click_bounds or entry.title_bounds
        log.info("▶ 点击「%s」标题 @ %s（按钮=%r）",
                 entry.title, target, entry.button_text)
        ctx.device.click_bounds(target)
        if self._wait_live_room(ctx, self.enter_timeout):
            return True

        # 标题点击未跳转时再试点右侧「去观看」按钮
        if entry.button_bounds and entry.button_bounds != target:
            log.info("点标题未进入直播间，改点按钮「%s」@ %s",
                     entry.button_text, entry.button_bounds)
            ctx.device.click_bounds(entry.button_bounds)
            return self._wait_live_room(ctx, self.enter_timeout)
        return False

    def run(self, ctx) -> TaskResult:
        started = time.monotonic()
        limit = self.max_minutes * 60.0 if self.max_minutes else 0.0
        total_reentries = 0
        last_pendant = ""

        while True:
            task_progress(ctx, "观看直播赚金币")
            if limit and time.monotonic() - started >= limit:
                log.warning("观看直播达到调试时长上限 %.1f 分钟，结束", self.max_minutes)
                self._exit_live(ctx)
                return TaskResult.limited(
                    "达到调试观看时长上限", code="limit.cap",
                    reentries=total_reentries,
                    last_pendant=last_pendant)

            if not self._in_live(ctx):
                log.warning("当前不在直播间，准备从任务中心重新进入")
                rec = self._recover_reenter(ctx, limit, started, total_reentries)
                if rec == "done":
                    return TaskResult.done(
                        "今日已完成", code="done.already_done",
                        reentries=total_reentries)
                if rec != "ok":
                    return TaskResult.blocked(
                        "直播异常后无法重新进入直播间",
                        reentries=total_reentries, last_pendant=last_pendant)
                total_reentries += 1

            # 单次直播间观看循环
            room_since = time.monotonic()
            seen_countdown = False
            last_seconds = None
            stall = 0
            missing_since = None
            first_text = ""
            abnormal_reason = ""

            while True:
                task_progress(ctx, "观看直播赚金币")
                if limit and time.monotonic() - started >= limit:
                    break

                if not self._in_live(ctx):
                    abnormal_reason = "离开直播间页面"
                    log.warning("直播中不在 LiveSlideActivity（可能跳转其它页面）")
                    break

                text = self._pendant_text(ctx)
                state, seconds = parse_pendant_state(text)
                if not first_text and text:
                    first_text = text
                last_pendant = text or last_pendant

                if state == STATE_DONE:
                    log.info("✔ 直播时间控件已变为「%s」，本任务完成", text)
                    self._exit_live(ctx)
                    return TaskResult.done(
                        "直播间时间控件已完成",
                        pendant=text or "已完成",
                        first_pendant=first_text,
                        reentries=total_reentries,
                        watched_seconds=round(time.monotonic() - started))

                if state == STATE_COUNTDOWN:
                    seen_countdown = True
                    if seconds == last_seconds:
                        stall += 1
                        log.info("直播倒计时未变（%s，第 %d/%d 次）",
                                 text, stall, self.stall_polls)
                    else:
                        stall = 0
                        last_seconds = seconds
                        log.info("直播挂件倒计时：%s（剩余 %d 秒）", text, seconds)
                    if self.stall_polls and stall >= self.stall_polls:
                        abnormal_reason = (
                            f"倒计时连续 {stall} 次不变（{text}）")
                        break
                else:
                    # 刚进直播间挂件可能晚几秒挂载；偶发 uiautomator 树缺节点也会自愈，
                    # 在宽限期（missing_grace 秒）内每 2 秒重读，宽限后仍读不到才判异常。
                    if not text:
                        now = time.monotonic()
                        anchor = room_since if not seen_countdown else missing_since
                        if anchor is None:
                            missing_since = now
                            anchor = now
                        elapsed_missing = now - anchor
                        if elapsed_missing < self.missing_grace:
                            log.info("时间控件暂未读到（已等待 %.1fs / 宽限 %.1fs），2 秒后重读",
                                     elapsed_missing, self.missing_grace)
                            time.sleep(min(2.0, self.missing_grace - elapsed_missing))
                            continue
                    abnormal_reason = (
                        "时间控件消失" if not text
                        else f"时间控件文案无法识别（{text!r}）")
                    log.warning("直播%s", abnormal_reason)
                    break
                missing_since = None

                # 若下一次采样前已到达调试上限，不必多等一个完整间隔
                sleep_for = self.sample_interval
                if limit:
                    remaining_budget = limit - (time.monotonic() - started)
                    sleep_for = max(0.0, min(sleep_for, remaining_budget))
                time.sleep(sleep_for)

            if not abnormal_reason and limit and time.monotonic() - started >= limit:
                continue  # 交由外层 limit 分支统一返回 limited

            # 异常处理：退出直播间，重新进入
            log.warning("直播异常（%s），退出直播间并重新进入", abnormal_reason)
            self._exit_live(ctx)
            if self.max_reentries and total_reentries >= self.max_reentries:
                log.warning("直播异常重进次数已达上限（%d/%d）",
                            total_reentries, self.max_reentries)
                return TaskResult.blocked(
                    "直播异常重进次数已达上限", cause=abnormal_reason,
                    reentries=total_reentries, last_pendant=last_pendant)
            rec = self._recover_reenter(ctx, limit, started, total_reentries)
            if rec == "done":
                return TaskResult.done(
                    "今日已完成", code="done.already_done",
                    reentries=total_reentries)
            if rec != "ok":
                return TaskResult.blocked(
                    "直播异常退出后重新进入失败", cause=abnormal_reason,
                    reentries=total_reentries, last_pendant=last_pendant)
            total_reentries += 1

    # ---------- 直播间判定与挂件读取 ----------
    def _in_live(self, ctx) -> bool:
        activity = ""
        try:
            _, activity = ctx.device.app_current()
        except Exception as e:
            log.debug("读取前台 Activity 失败（忽略）: %s", e)
        if config.LIVE_ACTIVITY_HINT in (activity or ""):
            return True
        try:
            snap = ctx.nav.snapshot() if ctx.nav is not None else None
        except Exception:
            snap = None
        return is_live_room(snap, activity or "")

    def _pendant_text(self, ctx) -> str:
        try:
            snap = ctx.nav.snapshot() if ctx.nav is not None else None
        except Exception as e:
            log.debug("直播快照读取失败: %s", e)
            return ""
        return find_pendant_text(snap)

    def _wait_live_room(self, ctx, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if self._in_live(ctx):
                activity = ""
                try:
                    activity = ctx.device.app_current()[1]
                except Exception:
                    pass
                log.info("已进入直播间（%s）", activity)
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.5)

    # ---------- 重新进入与退出 ----------
    def _recover_reenter(self, ctx, limit: float, started: float,
                         total_reentries: int) -> str:
        """重新进入直播间；返回 ``"ok"`` / ``"done"``（行已完成）/ ``"failed"``。"""
        attempts = max(1, int(self.recovery_attempts or 1))
        for attempt in range(1, attempts + 1):
            if limit and time.monotonic() - started >= limit:
                return "failed"
            if self.max_reentries and total_reentries >= self.max_reentries:
                return "failed"
            if self._in_live(ctx):
                self._exit_live(ctx)

            log.info("尝试从任务中心重新进入直播间（第 %d/%d 次）",
                     attempt, attempts)
            try:
                ctx.center.ensure()
            except Exception as e:
                log.debug("任务中心 ensure 异常: %s", e)
            row = None
            try:
                row = ctx.center.find_task_row(
                    "watch-live", scrolls=self.entry_scrolls)
            except Exception as e:
                log.debug("重新查找直播入口失败: %s", e)
            if row is None:
                log.warning("任务中心未找到直播入口，返回后重试")
                bring_app_back(ctx)
                time.sleep(config.LIVE_REENTER_SETTLE)
                continue
            ctx.task_entry = row
            if self._entry_done(row):
                log.info("重新进入前发现任务行已完成（%s | %s），结束任务",
                         row.button_text, row.description)
                return "done"

            target = row.title_click_bounds or row.title_bounds
            log.info("▶ 重新点击「%s」入口 @ %s", row.title, target)
            ctx.device.click_bounds(target)
            time.sleep(config.LIVE_REENTER_SETTLE)
            if self._wait_live_room(ctx, self.enter_timeout):
                # 刚进入直播间时挂件可能尚未挂载，短轮询等首次状态出现
                deadline = time.monotonic() + min(self.enter_timeout, 10.0)
                while time.monotonic() < deadline:
                    text = self._pendant_text(ctx)
                    state, _ = parse_pendant_state(text)
                    if state in (STATE_COUNTDOWN, STATE_DONE):
                        log.info("重新进入直播间，挂件状态：%s", text)
                        return "ok"
                    time.sleep(0.5)
                # 挂件在指定宽限内没出来：交给下一轮循环按「时间控件消失」处理
                log.warning("重新进入直播间后暂未读到时间控件，交由监控循环处理")
                return "ok"
        return "failed"

    def _exit_live(self, ctx) -> bool:
        """退出直播间：优先按返回键（LiveSlideActivity 实测可退），再试 X 和右滑。"""
        # 先试返回键（最多 2 次，可顺带关掉「帮我点个关注吧」等浮层）
        for _ in range(2):
            if not self._in_live(ctx):
                break
            log.info("退出直播间：按返回键")
            ctx.device.press_back()
            if self._wait_left_live(ctx, 2.0):
                self._after_exit_settle(ctx)
                return True

        if self._in_live(ctx):
            snap = None
            try:
                snap = ctx.nav.snapshot() if ctx.nav is not None else None
            except Exception:
                pass
            close_bounds = self._find_close_bounds(snap)
            if close_bounds is not None:
                log.info("退出直播间：点击右上角关闭按钮 @ %s", close_bounds)
                ctx.device.click_bounds(close_bounds)
                if self._wait_left_live(ctx, 2.0):
                    self._after_exit_settle(ctx)
                    return True

        for _ in range(2):
            if not self._in_live(ctx):
                break
            log.info("退出直播间：左缘右滑返回")
            w, h = ctx.device.window_size()
            ctx.device.swipe(int(w * 0.01), int(h * 0.52),
                             int(w * 0.65), int(h * 0.52), duration=0.25)
            if self._wait_left_live(ctx, 2.0):
                break

        self._after_exit_settle(ctx)
        if self._in_live(ctx):
            log.warning("尝试多种方式后仍停留在直播间页面")
            return False
        return True

    @staticmethod
    def _find_close_bounds(screen):
        if screen is None:
            return None
        best = None
        for node in screen.nodes:
            rid = node.rid or ""
            b = node.bounds
            if not b or not rid.endswith(":id/live_close"):
                continue
            x1, y1, x2, y2 = b
            if x1 > 800 and y2 < 320:
                best = b
                break
        return best

    def _wait_left_live(self, ctx, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if not self._in_live(ctx):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.3)

    def _after_exit_settle(self, ctx) -> None:
        time.sleep(config.LIVE_EXIT_SETTLE)
        # 退出直播间偶尔弹挽留弹窗；若存在明确「退出/离开」按钮则点掉
        try:
            snap = ctx.nav.snapshot() if ctx.nav is not None else None
        except Exception:
            return
        if snap is None or is_live_room(snap):
            return
        for node in snap.nodes:
            text = (node.text or "").strip()
            if text in ("退出直播间", "离开直播间", "狠心离开", "确认离开"):
                log.info("关闭直播挽留弹窗「%s」@ %s", text, node.bounds)
                ctx.device.click_bounds(node.bounds)
                time.sleep(1.0)
                break

    # ---------- 入口行完成态 ----------
    @staticmethod
    def _entry_done(entry) -> bool:
        button = (entry.button_text or "").strip()
        desc = (entry.description or "").strip()
        if button in ENTRY_DONE_BUTTONS or button.startswith("已完成"):
            return True
        # 描述出现「已完成 X/Y」且按钮不可用，或明确今日完成文案
        return "今日已完成" in desc or "明日再来" in desc

    @staticmethod
    def _entry_evidence(entry) -> dict:
        return {"title": entry.title, "button": entry.button_text,
                "description": entry.description}

    def finish(self, ctx) -> None:
        # 默认收尾会先 nav.ensure 回任务中心；若仍在直播间先显式退出，避免导航卡住
        if self._in_live(ctx):
            self._exit_live(ctx)
        super().finish(ctx)
