# -*- coding: utf-8 -*-
"""河马剧场「每天打卡白拿现金」：福利中心 → 去领取 → H5 活动页 → 每日签到。

入口
    福利中心（``WelfareActivity``，本应用起点页）「日常任务」列表里的
    「每天打卡白拿现金」行 + 右侧「去领取」按钮（描述「再打卡29天拿走
    12元现金」随天数/金额变化）。入口身份由
    ``spec.TASK_TITLE_RULES["daily-cash"]`` 声明，统一走
    ``WelfareTaskLocator``（渲染等待 → 回顶 → 小步扫描 → OCR 兜底）。
    打卡后重新进入福利中心，该行按钮变为完成类文案「明日再来」。

组合结构（对齐快手 checkin-phone）
    点击「去领取」进入通用 H5（``WebActivity``）打卡活动页：
    - 进度锚点「今日打卡任务 X/Y」；
    - 今日子任务行：左侧标题 + 下方提示 + 右侧按钮，当前只有「每日签到」
      （「点击按钮签到」+「去签到」），点击后变「已完成今日签到」+
      「已完成」、进度 1/1；
    - 子任务分流 ``_run_pending``：默认分支「点一下 → 等该行变已完成」；
      后续新增看视频 / 看广告 / 下载体验等跳转子任务时，按标题关键字加
      handler（下载体验类本次跳过，仅剩它时 ``limit.incomplete``）。

打卡成功浮层
    点击「去签到」后弹出「今日打卡已完成」浮层（累计打卡天数 /
    「看视频最高再领 N积分」/「5s自动领积分 | 取消」+ 右上角匿名 X）：
    只点「取消」或 X；不处理 5 秒后会自动进入激励广告，因此确认与关闭都
    走短轮询（``poll_interval``）。被带进广告时放弃奖励返回（跳过 →
    残忍离开），回来后若弹「再看一个视频即可获得 双倍 金币」浮层也只点
    「取消」。绝不点「看视频最高再领…」/「领取」。

结束条件与结果语义
    - 子任务完成、进度 X/Y 满 → ``TaskResult.done("每日签到完成")``
      （``done.completed``）；
    - 福利中心行按钮已是完成类文案（如「明日再来」）→
      ``TaskResult.done("今日已打卡", code="done.already_done")``；
    - 扫描到底未见到该任务行 → 抛 ``TaskUnavailableError``
      （``unavailable.entry_missing``；当前账号/版本没有该任务时也走这里）；
    - 入口按钮不在白名单 → ``failed.unsupported``；
    - 活动页已打开但识别不到进度/子任务 → ``failed.rule_mismatch``；
    - 子任务按钮不在白名单 → ``failed.unsupported``；
    - 无法进入/离开福利中心、扫描未确认、活动页未出现、子任务多次尝试
      未完成 → ``TaskResult.blocked(...)`` + 证据（框架恢复）；
    - 调试上限 ``max_rounds`` → ``TaskResult.limited(..., code="limit.cap")``。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules import ad, welfare
from ..modules.ids import ModuleId
from .base import (adb_dump_mode, can_start_from_home,
                   evidence as _evidence, set_task_entry, welfare_view)
from .... import timing
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)


def _visible_texts(screen) -> list[str]:
    return [node.text.strip() for node in (getattr(screen, "nodes", ()) or ())
            if node.text and node.bounds and node.area > 0]


def _page_evidence(screen, state: str, **extra) -> dict:
    texts = _visible_texts(screen)
    title = next((t for t in texts
                  if any(hint in t for hint in config.DAILY_CASH_PAGE_HINTS)),
                 "")
    description = next((t for t in texts
                        if t.startswith("已坚持") or "挑战进度" in t), "")
    button = ""
    if any(config.DAILY_CASH_MODAL_HINT in t for t in texts):
        button = config.DAILY_CASH_MODAL_HINT
    progress = welfare.daily_cash_progress(screen)
    subtasks = welfare.daily_cash_subtasks(screen)
    data = _evidence(
        title=title,
        description=description,
        button=button,
        state=state,
        activity=getattr(screen, "activity", "") or "",
    )
    if progress is not None:
        data["progress"] = list(progress)
    if subtasks:
        data["subtasks"] = [
            {"title": s.title, "button": s.button_text} for s in subtasks
        ]
    data.update(extra)
    return data


def _lookup_evidence(lookup, state: str, **extra) -> dict:
    row = lookup.row
    if row is None:
        data = _evidence(state=state)
    else:
        data = _evidence(
            title=row.title,
            description=row.description,
            button=row.button_text,
            state=state,
            source=row.source,
        )
        if row.row_bounds is not None:
            data["row_bounds"] = list(row.row_bounds)
    data["task_key"] = welfare.DAILY_CASH_TASK_KEY
    report = lookup.report
    if report is not None:
        data.update({
            "pages": report.pages,
            "readable_pages": report.readable_pages,
            "unreadable_pages": report.unreadable_pages,
            "reached_bottom": report.reached_bottom,
            "stuck": report.stuck,
            "dom_present": report.dom_present,
            "saw_task_list": report.saw_task_list,
        })
    data.update(extra)
    return data


class DailyCashTask(BaseTask):
    """福利中心「每天打卡白拿现金」每日打卡（当前子任务：每日签到）。"""

    name = "每天打卡白拿现金"

    def __init__(self,
                 enter_timeout: float = config.DAILY_CASH_ENTER_TIMEOUT,
                 page_timeout: float = config.DAILY_CASH_PAGE_TIMEOUT,
                 action_timeout: float = config.DAILY_CASH_ACTION_TIMEOUT,
                 close_timeout: float = config.DAILY_CASH_CLOSE_TIMEOUT,
                 poll_interval: float = config.DAILY_CASH_POLL_INTERVAL,
                 max_attempts: int = config.DAILY_CASH_MAX_ATTEMPTS,
                 max_rounds: int = config.DAILY_CASH_MAX_ROUNDS,
                 max_scrolls: int = config.DAILY_CASH_MAX_SCROLLS,
                 scroll_interval: float = config.DAILY_CASH_SCROLL_INTERVAL):
        if enter_timeout < 0 or page_timeout < 0 or action_timeout < 0:
            raise ValueError("打卡超时参数不能为负数")
        if close_timeout < 0 or scroll_interval < 0 or poll_interval <= 0:
            raise ValueError("close_timeout / scroll_interval 不能为负数，"
                             "poll_interval 必须 > 0")
        if max_attempts < 1:
            raise ValueError("max_attempts 必须 >= 1")
        if max_rounds < 0:
            raise ValueError("max_rounds 不能为负数")
        if max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")

        self.enter_timeout = enter_timeout
        self.page_timeout = page_timeout
        self.action_timeout = action_timeout
        self.close_timeout = close_timeout
        self.poll_interval = poll_interval
        self.max_attempts = max_attempts
        self.max_rounds = max_rounds
        self.max_scrolls = max_scrolls
        self.scroll_interval = scroll_interval

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在河马剧场里就可尝试；打卡状态由 run 进入福利中心后判断。"""
        return can_start_from_home(ctx)

    def is_done(self, ctx) -> bool | None:
        """只读探测：当前屏能看到该行时给结论，否则 None。

        - 看到「去领取」→ False；
        - 行还在但按钮已是完成类文案 → True；
        - 当前屏没看到该行（可能打卡后整行消失，也可能在屏幕外）→ None，
          交给 run 严格扫描全列表。
        """
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_center_screen(screen):
            return None
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        state, _ = welfare.daily_cash_state_with_locator(locator, screen)
        if state == "pending":
            return False
        if state == "done":
            return True
        return None

    def start(self, ctx) -> bool:
        """进入福利中心；失败返回 False（瞬态 BLOCKED，可由框架恢复）。"""
        if welfare_view(ctx, self.enter_timeout) is None:
            log.warning("无法进入福利中心，无法执行每天打卡白拿现金")
            return False
        log.info("已进入福利中心")
        return True

    def run(self, ctx) -> TaskResult:
        view = self._view(ctx)
        if view is None:
            return TaskResult.blocked(
                "福利中心页面门面缺失", **_evidence(state="no_view"))
        if not view.is_visible() and not self.start(ctx):
            return TaskResult.blocked(
                "无法进入福利中心", **_evidence(state="enter_failed"))

        last_evidence = _evidence(state="init")
        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "每天打卡白拿现金")
            if not view.is_visible():
                log.warning("打卡过程中离开福利中心，尝试重新进入")
                if not self.start(ctx):
                    return TaskResult.blocked(
                        "打卡过程中离开福利中心且无法重新进入",
                        **_evidence(state="left", attempt=attempt))

            # 福利中心长 H5 列表：u2 滚动后丢 H5 节点，定位/点击入口期间切 adb dump。
            with adb_dump_mode(ctx.device):
                locator = welfare.WelfareTaskLocator(ctx.device, view=view)
                lookup = welfare.locate_task_entry(
                    view, welfare.DAILY_CASH_TASK_KEY, locator=locator,
                    max_scrolls=self.max_scrolls,
                    settle=(self.scroll_interval if self.scroll_interval > 0
                            else config.WELFARE_SCAN_SETTLE),
                    allow_ocr=True, ensure_top=True,
                    display_name=config.DAILY_CASH_ROW_TEXT)
                if lookup.state == "left":
                    return TaskResult.blocked(
                        "定位每天打卡白拿现金入口时离开福利中心",
                        **lookup.evidence())
                if lookup.state == "not_found":
                    report = lookup.report
                    evidence = {
                        "task": config.DAILY_CASH_ROW_TEXT,
                        "task_key": welfare.DAILY_CASH_TASK_KEY,
                        "reason": "未找到任务入口",
                        "saw_task_list": bool(report is not None
                                              and report.saw_task_list),
                        **lookup.evidence(),
                    }
                    log.warning("福利中心未发现每天打卡白拿现金任务入口: %s",
                                evidence)
                    raise TaskUnavailableError(
                        "未找到任务入口", evidence,
                        code="unavailable.entry_missing")
                if not lookup.found:
                    return TaskResult.blocked(
                        "无法确认每天打卡白拿现金入口状态",
                        **lookup.evidence())

                row = lookup.row
                set_task_entry(ctx, lookup.entry)
                row_state = welfare.daily_cash_row_state(row)
                if row_state == "done":
                    log.info("福利中心「%s」行按钮为「%s」，今日已打卡，不重复点击",
                             row.title, row.button_text)
                    return TaskResult.done(
                        "今日已打卡", code="done.already_done",
                        **_lookup_evidence(lookup, "done"))
                if row_state != "pending":
                    log.warning("福利中心「%s」行按钮「%s」不在白名单，不点击",
                                row.title, row.button_text)
                    return TaskResult.failed(
                        "打卡入口按钮未定义", code="failed.unsupported",
                        **_lookup_evidence(lookup, "unsupported"))
                if not self._click_entry(ctx, locator, view, lookup):
                    return TaskResult.blocked(
                        "打卡入口不在安全点击区或被遮挡",
                        **_lookup_evidence(lookup, "unsafe_click"))

            result, failure = self._handle_activity_page(ctx, view, attempt)
            if result is not None:
                return result
            last_evidence = failure
            self._leave_activity_page(ctx, view)
            time.sleep(1.0)

        log.warning("每天打卡白拿现金尝试 %d 次仍未完成", self.max_attempts)
        return TaskResult.blocked(
            f"每天打卡白拿现金尝试 {self.max_attempts} 次仍未完成",
            **last_evidence)

    def finish(self, ctx) -> None:
        """收尾前先关掉打卡浮层，再由基类导航回起点页（福利中心）。"""
        try:
            view = self._view(ctx)
            if view is not None:
                screen = view.snapshot()
                if (welfare.in_daily_cash_page(screen)
                        or welfare.daily_cash_modal_open(screen)
                        or self._in_ad(ctx)):
                    self._close_modals(ctx, view)
        except Exception:
            log.debug("收尾关闭打卡浮层失败（忽略）", exc_info=True)
        super().finish(ctx)

    # ---------- 入口 / 活动页 ----------
    def _click_entry(self, ctx, locator, view, lookup) -> bool:
        row = lookup.row
        log.info("点击「%s」的「%s」@ %s", config.DAILY_CASH_ROW_TEXT,
                 row.button_text or config.DAILY_CASH_ENTRY_TEXT,
                 row.button_bounds)
        return bool(locator.click(
            row, query=welfare.DAILY_CASH_QUERY,
            screen=view.snapshot()))

    def _handle_activity_page(self, ctx, view, attempt: int):
        """等待活动页并完成今日打卡子任务。

        返回 ``(TaskResult | None, evidence)``：结果为终态直接返回；结果为
        ``None`` 表示本轮未确认成功，由调用方回福利中心后重试。
        """
        ready = timing.wait_until(
            lambda: welfare.daily_cash_page_state(view.snapshot())[0]
            in ("pending", "done"),
            self.page_timeout, interval=self.poll_interval,
            desc="等待每天打卡白拿现金活动页")
        screen = view.snapshot()
        if not ready:
            if welfare.in_daily_cash_page(screen):
                state, _ = welfare.daily_cash_page_state(screen)
                if state == "unsupported":
                    log.warning("活动页子任务按钮不在白名单: %s",
                                [s.title for s in
                                 welfare.daily_cash_subtasks(screen)])
                    return (TaskResult.failed(
                        "打卡子任务按钮未定义",
                        code="failed.unsupported",
                        **_page_evidence(screen, "subtask_unsupported")), None)
                log.warning("已进入每天打卡白拿现金活动页但识别不到进度/子任务")
                return (TaskResult.failed(
                    "无法识别打卡活动页进度/子任务",
                    code="failed.rule_mismatch",
                    **_page_evidence(screen, "page_unrecognized")), None)
            log.warning("点击「%s」后未进入打卡活动页（第 %d/%d 次）",
                        config.DAILY_CASH_ENTRY_TEXT, attempt,
                        self.max_attempts)
            return None, _page_evidence(screen, "page_timeout",
                                        attempt=attempt)

        state, progress = welfare.daily_cash_page_state(screen)
        if state == "done":
            log.info("打卡活动页今日任务已完成 %s，今日已打卡", progress)
            self._close_modals(ctx, view)
            self._leave_activity_page(ctx, view)
            return (TaskResult.done(
                "今日已打卡", code="done.already_done",
                **_page_evidence(screen, "page_done")), None)

        result, failure = self._run_subtasks(ctx, view, attempt)
        if result is not None:
            return result, None
        return None, failure

    def _run_subtasks(self, ctx, view, attempt: int):
        """今日子任务循环（对齐快手 checkin-phone）。"""
        rounds = 0
        attempts: dict[str, int] = {}
        idle = 0
        last_evidence = _page_evidence(view.snapshot(), "init",
                                       attempt=attempt)
        while True:
            task_progress(ctx, "打卡子任务")
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 次，结束「%s」",
                         self.max_rounds, self.name)
                data = {**last_evidence, "rounds": rounds}
                return (TaskResult.limited(
                    "达到调试上限", code="limit.cap", **data), None)

            screen = view.snapshot()
            if not welfare.in_daily_cash_page(screen):
                log.warning("已离开打卡活动页，尝试返回")
                if not self._escape_ad(ctx, view):
                    return (TaskResult.blocked(
                        "已离开打卡活动页",
                        **_page_evidence(screen, "left_page", rounds=rounds)),
                        None)
                screen = view.snapshot()

            state, progress = welfare.daily_cash_page_state(screen)
            if state == "done":
                log.info("今日打卡任务 %s，所有子任务已完成，结束「%s」",
                         progress, self.name)
                self._close_modals(ctx, view)
                return (TaskResult.done(
                    "今日打卡已完成", code="done.completed",
                    **_page_evidence(screen, "finished", rounds=rounds)), None)

            pending = welfare.daily_cash_pending_subtasks(screen)
            if not pending:
                if state == "unsupported":
                    log.warning("打卡子任务按钮未定义: %s",
                                [s.title for s in
                                 welfare.daily_cash_subtasks(screen)])
                    return (TaskResult.failed(
                        "打卡子任务按钮未定义", code="failed.unsupported",
                        **_page_evidence(screen, "subtask_unsupported",
                                         rounds=rounds)), None)
                idle += 1
                if idle >= config.DAILY_CASH_IDLE_LIMIT:
                    log.warning("没有待完成的打卡子任务（进度 %s）", progress)
                    return (TaskResult.blocked(
                        "没有待完成的打卡子任务",
                        **_page_evidence(screen, "no_pending",
                                         rounds=rounds)), None)
                time.sleep(self.poll_interval)
                continue
            idle = 0

            subtask = self._pick(pending, attempts)
            if subtask is None:
                remaining = [s.title for s in pending]
                log.warning("剩余打卡子任务多次尝试仍未完成：%s",
                            "、".join(remaining))
                data = {**_page_evidence(screen, "attempts_exhausted",
                                         rounds=rounds),
                        "remaining": remaining,
                        "attempts": dict(attempts)}
                return (TaskResult.blocked(
                    "剩余打卡子任务多次尝试仍未完成", **data), None)

            attempts[subtask.key] = attempts.get(subtask.key, 0) + 1
            rounds += 1
            last_evidence = _page_evidence(
                screen, "subtask_run", attempt=attempt, rounds=rounds,
                subtask=subtask.title, subtask_button=subtask.button_text)
            if not self._run_pending(ctx, view, subtask):
                log.warning("子任务「%s」本次未完成（%d/%d）",
                            subtask.title, attempts[subtask.key],
                            self.max_attempts)
            time.sleep(self.poll_interval)

    def _pick(self, pending, attempts):
        """选一个还允许重试的待完成子任务。"""
        for subtask in pending:
            if attempts.get(subtask.key, 0) < self.max_attempts:
                return subtask
        return None

    # ---------- 子任务执行 ----------
    def _run_pending(self, ctx, view, subtask) -> bool:
        """按子任务行标题分流；当前「每日签到」走默认分支（点一下完成）。

        后续新增子任务时：需要跳转页面的（看视频 / 看广告 / 下载体验）按
        标题关键字加 handler；只是点一下完成的继续走默认分支。
        """
        return self._run_tap_subtask(ctx, view, subtask)

    def _run_tap_subtask(self, ctx, view, subtask) -> bool:
        button = subtask.button
        if button is None or not button.bounds:
            return False
        x1, y1, x2, y2 = button.bounds
        x, y = (x1 + x2) // 2, (y1 + y2) // 2
        log.info("点击打卡子任务「%s」的「%s」@ (%d, %d)",
                 subtask.title, subtask.button_text, x, y)
        ctx.device.tap(x, y)

        confirmed = timing.wait_until(
            lambda: self._subtask_confirmed(view.snapshot(), subtask),
            self.action_timeout, interval=self.poll_interval,
            desc=f"等待子任务「{subtask.title}」完成")
        if not confirmed:
            screen = view.snapshot()
            if not welfare.in_daily_cash_page(screen):
                self._escape_ad(ctx, view)
                screen = view.snapshot()
            if welfare.daily_cash_modal_open(screen):
                # 浮层已出现：先关掉，再看进度是否已推进
                self._close_modals(ctx, view)
                screen = view.snapshot()
                if welfare.daily_cash_page_state(screen)[0] == "done":
                    return True
            log.warning("点击「%s」后未确认子任务完成", subtask.button_text)
            return False

        # 关闭打卡成功浮层 / 双倍追加浮层（只点「取消」或右上角 X）
        if not self._close_modals(ctx, view):
            log.warning("打卡浮层未能关闭")
            return False
        return True

    @staticmethod
    def _subtask_confirmed(screen, subtask) -> bool:
        """子任务完成信号：浮层出现、进度 X/Y 满，或该行按钮已变已完成。"""
        if not welfare.in_daily_cash_page(screen):
            return False
        if welfare.daily_cash_modal_open(screen):
            return True
        state, _ = welfare.daily_cash_page_state(screen)
        if state == "done":
            return True
        row = welfare.daily_cash_subtask(screen, subtask.title)
        return bool(row is not None and row.is_done)

    # ---------- 浮层 / 广告 ----------
    def _close_modals(self, ctx, view, max_steps: int = None) -> bool:
        """关闭打卡成功浮层 / 双倍追加浮层：只点「取消」或右上角 X。

        浮层有自动倒计时（成功浮层 5 秒、双倍浮层 2 秒），超时会自动进入
        激励广告；每轮用短轮询立即处理，若已被带进广告则放弃奖励返回。
        绝不点「看视频最高再领…」/「领取」。
        """
        max_steps = (config.DAILY_CASH_MAX_CLOSE_STEPS
                     if max_steps is None else max_steps)
        for _ in range(max_steps):
            if self._in_ad(ctx):
                if not self._escape_ad(ctx, view):
                    return False
                continue
            screen = view.snapshot()
            if not welfare.in_daily_cash_page(screen):
                if not self._escape_ad(ctx, view):
                    return False
                continue
            cancel = welfare.daily_cash_modal_cancel(screen)
            if cancel is not None:
                log.info("关闭打卡浮层「%s」@ %s",
                         config.DAILY_CASH_MODAL_CANCEL_TEXT, cancel.bounds)
                ctx.device.click_bounds(cancel.bounds)
            elif welfare.daily_cash_modal_open(screen):
                node = welfare.find_modal_close(screen,
                                                ctx.device.window_size())
                if node is None:
                    log.warning("打卡浮层既无「取消」也无关闭 X")
                    return False
                log.info("关闭打卡浮层 X @ %s", node.bounds)
                ctx.device.click_bounds(node.bounds)
            else:
                return True
            timing.wait_until(
                lambda: (not self._in_ad(ctx))
                and not welfare.daily_cash_modal_open(view.snapshot()),
                self.close_timeout, interval=self.poll_interval,
                desc="等待打卡浮层关闭")
        screen = view.snapshot()
        return (not self._in_ad(ctx)
                and not welfare.daily_cash_modal_open(screen))

    @staticmethod
    def _in_ad(ctx) -> bool:
        try:
            pkg, activity = ctx.device.app_current()
        except Exception:
            return False
        if pkg != config.APP_PACKAGE:
            return True
        return ad.is_ad_activity(activity)

    def _escape_ad(self, ctx, view) -> bool:
        """被浮层自动带进广告/外部应用时放弃奖励返回活动页。

        只点放弃类控件（跳过 → 残忍离开 / 放弃福利 / 关闭广告等，复用 ad
        模块识别），绝不点「继续试玩 / 立即前往 / 领取」；返回键兜底有次数
        上限。超时返回 False，由上层按 blocked 交框架重启恢复。
        """
        deadline = time.time() + config.DAILY_CASH_AD_TIMEOUT
        backs = 0
        last_back = 0.0
        while time.time() < deadline:
            task_progress(ctx, "等待打卡广告关闭")
            try:
                pkg, activity = ctx.device.app_current()
            except Exception:
                pkg, activity = "", ""
            if pkg == config.APP_PACKAGE:
                screen = view.snapshot()
                if welfare.in_daily_cash_page(screen):
                    return True
                w, h = ctx.device.window_size()
                action = ad.find_abandon_confirm_action(screen)
                if action is None:
                    action = ad.find_skip_action(screen, (w, h))
                if action is None:
                    action = ad.find_direct_abandon_action(screen)
                if action is None:
                    action = ad.find_resume_action(screen, activity)
                if action is None:
                    action = ad.find_labeled_close_action(screen)
                if action is None:
                    candidates = ad.find_ad_close_candidates(screen, (w, h))
                    action = candidates[0] if candidates else None
                if action is not None:
                    log.info("广告页放弃/关闭「%s」@ %s", action[0], action[1])
                    ctx.device.click_bounds(action[1])
                    time.sleep(0.6)
                    continue
            # 兜底：返回键（外部应用 / 广告页），限次数与冷却
            if (backs < config.DAILY_CASH_MAX_AD_BACKS
                    and time.time() - last_back
                    >= config.DAILY_CASH_AD_BACK_COOLDOWN):
                log.info("按返回离开广告/外部页面")
                ctx.device.press_back()
                backs += 1
                last_back = time.time()
            time.sleep(self.poll_interval)
        log.warning("放弃打卡广告超时")
        return False

    def _leave_activity_page(self, ctx, view) -> None:
        """从活动页按返回回到福利中心本体（供重试/幂等收尾用）。"""
        try:
            screen = view.snapshot()
            if (not welfare.in_welfare_center_screen(screen)
                    and welfare.in_daily_cash_page(screen)):
                ctx.device.press_back()
                timing.wait_until(
                    lambda: welfare.in_welfare_center_screen(view.snapshot()),
                    config.DAILY_CASH_BACK_TIMEOUT, interval=0.5,
                    desc="返回福利中心")
        except Exception:
            log.debug("离开打卡活动页失败（忽略）", exc_info=True)

    @staticmethod
    def _view(ctx):
        try:
            return ctx.nav.view(ModuleId.WELFARE)
        except Exception:
            log.debug("获取福利中心页面门面失败", exc_info=True)
            return None
