# -*- coding: utf-8 -*-
"""河马剧场「平分金币」：福利中心 → 去打卡 → H5 活动页打卡 → 关闭成功浮层。

入口
    福利中心（``WelfareActivity``，本应用起点页）「日常任务」列表里的
    「平分金币 66亿」行 +「去打卡」；打卡成功后重新进入福利中心该行变为
    「已打卡」。入口身份由 ``spec.TASK_TITLE_RULES["split-coin"]`` 声明，
    统一走 ``WelfareTaskLocator``（渲染等待 → 回顶 → 小步扫描 → OCR 兜底）。

流程
    1. 找到「平分金币」行并确认按钮是「去打卡」（按钮不是它 → 今日已打卡）；
    2. 点击后等待 ``WebActivity`` 上的 H5 活动页（「连续打卡7天」「准时开奖」）；
    3. 页面已显示「明天再来」→ 今日已打卡；否则点击居中大号打卡按钮
       （43.1 实测无文案，按几何定位）；
    4. 出现「已完成今日打卡」浮层（或背景按钮变为「明天再来」）即成功，
       点浮层右上角匿名 X 关闭。

结束条件与结果语义
    - 打卡成功 → ``TaskResult.done("平分金币打卡成功")``（``done.completed``）；
    - 福利中心行按钮已非「去打卡」（如「已打卡」），或活动页显示「明天再来」
      → ``TaskResult.done("今日已打卡", code="done.already_done")``；
    - 扫描到底但未见到该任务行 → 抛 ``TaskUnavailableError``（
      ``unavailable.entry_missing``，框架输出 UNAVAILABLE，原因「未找到任务入口」）；
    - 无法进入/离开福利中心、扫描未确认、页面加载超时、浮层未出现/确认
      超时/尝试耗尽 → ``TaskResult.blocked(...)`` + 证据；
    - 活动页已打开但无法识别打卡按钮 → ``TaskResult.failed(..., code="failed.rule_mismatch")``。

不点浮层里的「看视频最高再领 N 金币」、不点「开启活动提醒」、不点「规则」、
不领取其它奖励、不进入外部应用。
"""
from __future__ import annotations

import logging
import time
from contextlib import nullcontext

from .. import spec as config
from ..modules import welfare
from ..modules.ids import ModuleId
from .base import (can_start_from_home, evidence as _evidence,
                   set_task_entry, welfare_view)
from .... import timing
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)


def _adb_dump_mode(device):
    """福利中心 H5 列表定位期间临时切到 adb dump（不支持时为空操作）。"""
    fn = getattr(device, "adb_dump_mode", None)
    return fn() if callable(fn) else nullcontext()


def _visible_texts(screen) -> list[str]:
    return [node.text.strip() for node in (getattr(screen, "nodes", ()) or ())
            if node.text and node.bounds and node.area > 0]


def _page_evidence(screen, state: str, **extra) -> dict:
    texts = _visible_texts(screen)
    title = next((t for t in texts
                  if any(hint in t for hint in config.SPLIT_COIN_PAGE_HINTS)),
                 "")
    description = next(
        (t for t in texts if t.startswith(config.SPLIT_COIN_PAGE_DESC_PREFIX)),
        "")
    button = ""
    if any(config.SPLIT_COIN_MODAL_HINT in t for t in texts):
        button = config.SPLIT_COIN_MODAL_HINT
    elif any(config.SPLIT_COIN_PAGE_DONE_TEXT in t for t in texts):
        button = config.SPLIT_COIN_PAGE_DONE_TEXT
    data = _evidence(
        title=title,
        description=description,
        button=button,
        state=state,
        activity=getattr(screen, "activity", "") or "",
    )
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
    data["task_key"] = welfare.SPLIT_COIN_TASK_KEY
    report = lookup.report
    if report is not None:
        data.update({
            "pages": report.pages,
            "readable_pages": report.readable_pages,
            "unreadable_pages": report.unreadable_pages,
            "reached_bottom": report.reached_bottom,
            "stuck": report.stuck,
            "dom_present": report.dom_present,
        })
    data.update(extra)
    return data


class SplitCoinTask(BaseTask):
    """福利中心「平分金币」每日打卡。"""

    name = "平分金币"

    def __init__(self,
                 enter_timeout: float = config.SPLIT_COIN_ENTER_TIMEOUT,
                 page_timeout: float = config.SPLIT_COIN_PAGE_TIMEOUT,
                 confirm_timeout: float = config.SPLIT_COIN_CONFIRM_TIMEOUT,
                 close_timeout: float = config.SPLIT_COIN_CLOSE_TIMEOUT,
                 max_attempts: int = config.SPLIT_COIN_MAX_ATTEMPTS,
                 max_scrolls: int = config.SPLIT_COIN_MAX_SCROLLS,
                 scroll_interval: float = config.SPLIT_COIN_SCROLL_INTERVAL):
        if enter_timeout < 0 or page_timeout < 0 or confirm_timeout < 0:
            raise ValueError("平分金币超时参数不能为负数")
        if close_timeout < 0 or scroll_interval < 0:
            raise ValueError("close_timeout / scroll_interval 不能为负数")
        if max_attempts < 1:
            raise ValueError("max_attempts 必须 >= 1")
        if max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")

        self.enter_timeout = enter_timeout
        self.page_timeout = page_timeout
        self.confirm_timeout = confirm_timeout
        self.close_timeout = close_timeout
        self.max_attempts = max_attempts
        self.max_scrolls = max_scrolls
        self.scroll_interval = scroll_interval

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在河马剧场里就可尝试；打卡状态由 run 进入福利中心后判断。"""
        return can_start_from_home(ctx)

    def is_done(self, ctx) -> bool | None:
        """只读探测：当前屏能看到「平分金币」行时给结论，否则 None。"""
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_center_screen(screen):
            return None
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        state, _ = welfare.split_coin_state_with_locator(locator, screen)
        if state == "pending":
            return False
        if state == "done":
            return True
        return None

    def start(self, ctx) -> bool:
        """进入福利中心；失败返回 False（瞬态 BLOCKED，可由框架恢复）。"""
        if welfare_view(ctx, self.enter_timeout) is None:
            log.warning("无法进入福利中心，无法执行平分金币")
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
            task_progress(ctx, "平分金币")
            if not view.is_visible():
                log.warning("打卡过程中离开福利中心，尝试重新进入")
                if not self.start(ctx):
                    return TaskResult.blocked(
                        "打卡过程中离开福利中心且无法重新进入",
                        **_evidence(state="left", attempt=attempt))

            # 福利中心长 H5 列表：u2 滚动后丢 H5 节点，定位/点击入口期间切 adb dump。
            with _adb_dump_mode(ctx.device):
                locator = welfare.WelfareTaskLocator(ctx.device, view=view)
                lookup = welfare.locate_task_entry(
                    view, welfare.SPLIT_COIN_TASK_KEY, locator=locator,
                    max_scrolls=self.max_scrolls,
                    settle=(self.scroll_interval if self.scroll_interval > 0
                            else config.WELFARE_SCAN_SETTLE),
                    allow_ocr=True, ensure_top=True,
                    display_name=config.SPLIT_COIN_ROW_TEXT)
                if lookup.state == "left":
                    return TaskResult.blocked(
                        "定位平分金币入口时离开福利中心", **lookup.evidence())
                if lookup.state == "not_found":
                    evidence = {
                        "task": config.SPLIT_COIN_ROW_TEXT,
                        "task_key": welfare.SPLIT_COIN_TASK_KEY,
                        "reason": "未找到任务入口",
                        **lookup.evidence(),
                    }
                    log.warning("福利中心未发现平分金币任务入口: %s", evidence)
                    raise TaskUnavailableError(
                        "未找到任务入口", evidence,
                        code="unavailable.entry_missing")
                if not lookup.found:
                    return TaskResult.blocked(
                        "无法确认平分金币入口状态", **lookup.evidence())

                row = lookup.row
                entry = lookup.entry
                set_task_entry(ctx, entry)
                if welfare.split_coin_row_state(row) != "pending":
                    log.info(
                        "福利中心「%s」行按钮为「%s」，今日已打卡，不重复点击",
                        row.title, row.button_text)
                    return TaskResult.done(
                        "今日已打卡", code="done.already_done",
                        **_lookup_evidence(lookup, "done"))
                if not self._click_entry(ctx, locator, view, lookup):
                    return TaskResult.blocked(
                        "平分金币入口不在安全点击区或被遮挡",
                        **_lookup_evidence(lookup, "unsafe_click"))

            result, failure = self._check_in_page(ctx, view, attempt)
            if result is not None:
                return result
            last_evidence = failure
            self._leave_split_page(ctx, view)
            time.sleep(1.0)

        log.warning("平分金币尝试 %d 次仍未完成", self.max_attempts)
        return TaskResult.blocked(
            f"平分金币尝试 {self.max_attempts} 次仍未完成", **last_evidence)

    def finish(self, ctx) -> None:
        """收尾前先关掉打卡成功浮层，再由基类导航回起点页（福利中心）。"""
        try:
            view = self._view(ctx)
            if (view is not None
                    and welfare.split_coin_modal_open(view.snapshot())):
                view.close_modal(self.close_timeout,
                                 is_open=welfare.split_coin_modal_open)
        except Exception:
            log.debug("收尾关闭平分金币浮层失败（忽略）", exc_info=True)
        super().finish(ctx)

    # ---------- 入口 / 活动页 ----------
    def _click_entry(self, ctx, locator, view, lookup) -> bool:
        row = lookup.row
        log.info("点击「%s」的「%s」@ %s", config.SPLIT_COIN_ROW_TEXT,
                 row.button_text or config.SPLIT_COIN_ENTRY_TEXT,
                 row.button_bounds)
        return bool(locator.click(
            row, query=welfare.SPLIT_COIN_QUERY,
            screen=view.snapshot()))

    def _check_in_page(self, ctx, view, attempt: int):
        """等待活动页并完成打卡。

        返回 ``(TaskResult | None, evidence)``：结果为终态时直接返回；结果为
        ``None`` 表示本轮未确认成功，由调用方回到福利中心后重试。
        """
        window_size = ctx.device.window_size()

        def page_state():
            return welfare.split_coin_page_state(view.snapshot(), window_size)

        ready = timing.wait_until(
            lambda: page_state()[0] in ("pending", "done"),
            self.page_timeout, interval=0.5, desc="等待平分金币活动页")
        screen = view.snapshot()
        if not ready:
            if welfare.in_split_coin_page(screen):
                log.warning("已进入平分金币活动页但未识别到打卡按钮")
                return (TaskResult.failed(
                    "无法识别平分金币打卡按钮",
                    code="failed.rule_mismatch",
                    **_page_evidence(screen, "button_unrecognized")), None)
            log.warning("点击「%s」后未进入平分金币活动页（第 %d/%d 次）",
                        config.SPLIT_COIN_ENTRY_TEXT, attempt,
                        self.max_attempts)
            return (None, _page_evidence(screen, "page_timeout",
                                         attempt=attempt))

        state, button = page_state()
        if state == "done":
            log.info("平分金币活动页显示「%s」，今日已打卡",
                     config.SPLIT_COIN_PAGE_DONE_TEXT)
            self._leave_split_page(ctx, view)
            return (TaskResult.done(
                "今日已打卡", code="done.already_done",
                **_page_evidence(screen, "page_done")), None)

        log.info("点击平分金币打卡按钮 @ %s", button.bounds)
        ctx.device.click_bounds(button.bounds)
        confirmed = timing.wait_until(
            lambda: welfare.split_coin_confirmed(view.snapshot()),
            self.confirm_timeout, interval=0.5, desc="等待平分金币打卡结果")
        screen = view.snapshot()
        if confirmed:
            modal = welfare.split_coin_modal_open(screen)
            if modal:
                view.close_modal(self.close_timeout,
                                 is_open=welfare.split_coin_modal_open)
            log.info("平分金币打卡成功")
            return (TaskResult.done(
                "平分金币打卡成功",
                **_page_evidence(screen, "checked_in", attempt=attempt,
                                 modal=bool(modal))), None)
        log.warning("点击打卡按钮后未确认成功（第 %d/%d 次）",
                    attempt, self.max_attempts)
        return (None, _page_evidence(screen, "confirm_failed",
                                     attempt=attempt))

    def _leave_split_page(self, ctx, view) -> None:
        """从活动页按返回回到福利中心本体（供重试/幂等收尾用）。"""
        try:
            screen = view.snapshot()
            if not welfare.in_welfare_screen(screen):
                return
            if welfare.in_welfare_center_screen(screen):
                return
            ctx.device.press_back()
            timing.wait_until(
                lambda: welfare.in_welfare_center_screen(view.snapshot()),
                config.SPLIT_COIN_BACK_TIMEOUT, interval=0.5,
                desc="返回福利中心")
        except Exception:
            log.debug("离开平分金币活动页失败（忽略）", exc_info=True)

    @staticmethod
    def _view(ctx):
        try:
            return ctx.nav.view(ModuleId.WELFARE)
        except Exception:
            log.debug("获取福利中心页面门面失败", exc_info=True)
            return None
