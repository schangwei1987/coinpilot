# -*- coding: utf-8 -*-
"""河马剧场「今日签到」：福利中心 → 日常任务 → 去签到 → 立即签到。

入口
    福利中心（``WelfareActivity``，本应用的起点页）「日常任务」第一行是
    「今日签到 N」+「去签到」；若当前在看剧页，导航器会点击金币控件进入。
    入口身份由 ``spec.TASK_TITLE_RULES["daily-signin"]`` 声明，统一走
    ``WelfareTaskLocator``（H5 渲染等待 → 回顶 → 小步扫描 → OCR 兜底 →
    扫描报告）。

流程
    1. 找到「今日签到」行右侧的「去签到」并点击；
    2. 等待「连续签到得金币」浮层，点击「立即签到 +N金币」；
    3. 浮层变成「明日签到可领」即视为成功，点右上角 X 关闭。

结束条件与结果语义
    - 签到成功 → ``TaskResult.done("今日签到成功")``；
    - 行还在但按钮已不是「去签到」，或扫到底确认整行消失（全部可读）
      → ``TaskResult.unavailable("今日已签到")``；
    - 扫描到底但未见到日常任务列表 → 抛 ``TaskUnavailableError``
      （框架输出 UNAVAILABLE，原因「未找到任务入口」）；
    - 无法进入/离开福利中心、扫描未到底、存在不可读屏（H5 节点缺失且无
      OCR）、浮层未出现/确认超时/尝试耗尽 → ``TaskResult.blocked(...)``
      + 证据（含 title/description/button/state 与扫描报告）；
    - 浮层已打开但无法识别确认按钮 → ``TaskResult.failed(...)``。

不点「看小视频最高再领」、不领其它奖励、不进入外部应用。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from .. import spec as config
from ..modules import welfare
from ..modules.ids import ModuleId
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SigninLookup:
    """签到入口定位结果（区分 pending/done/not_found/unconfirmed/left）。"""

    state: str
    target: object | None = None
    evidence: dict = field(default_factory=dict)


def _evidence(title: str = "", description: str = "", button: str = "",
              state: str = "", **extra) -> dict:
    data = {
        "title": title,
        "description": description,
        "button": button,
        "state": state,
    }
    data.update(extra)
    return data


def _row_evidence(row, state: str, **extra) -> dict:
    data = _evidence(
        title=row.title,
        description=row.description,
        button=row.button_text,
        state=state,
        source=row.source,
    )
    if row.row_bounds is not None:
        data["row_bounds"] = list(row.row_bounds)
    data.update(extra)
    return data


def _entry_evidence(entry, state: str, **extra) -> dict:
    data = _evidence(
        title=entry.title,
        description=entry.description,
        button=entry.button_text,
        state=state,
        source=entry.source,
    )
    if entry.row_bounds is not None:
        data["row_bounds"] = list(entry.row_bounds)
    data.update(extra)
    return data


def _report_evidence(report, state: str, row=None, **extra) -> dict:
    if row is not None:
        data = _row_evidence(row, state)
    else:
        data = _evidence(title=config.SIGNIN_ROW_TEXT, state=state)
    data.update({
        "pages": report.pages,
        "readable_pages": report.readable_pages,
        "unreadable_pages": report.unreadable_pages,
        "reached_bottom": report.reached_bottom,
        "saw_task_list": report.saw_task_list,
    })
    data.update(extra)
    return data


class DailySignInTask(BaseTask):
    """福利中心「日常任务 · 今日签到」。"""

    name = "今日签到"

    def __init__(self,
                 enter_timeout: float = config.SIGNIN_ENTER_TIMEOUT,
                 modal_timeout: float = config.SIGNIN_MODAL_TIMEOUT,
                 confirm_timeout: float = config.SIGNIN_CONFIRM_TIMEOUT,
                 close_timeout: float = config.SIGNIN_CLOSE_TIMEOUT,
                 max_attempts: int = config.SIGNIN_MAX_ATTEMPTS,
                 max_scrolls: int = config.SIGNIN_MAX_SCROLLS,
                 scroll_interval: float = config.SIGNIN_SCROLL_WAIT):
        if enter_timeout < 0 or modal_timeout < 0 or confirm_timeout < 0:
            raise ValueError("签到超时参数不能为负数")
        if close_timeout < 0 or scroll_interval < 0:
            raise ValueError("close_timeout / scroll_interval 不能为负数")
        if max_attempts < 1:
            raise ValueError("max_attempts 必须 >= 1")
        if max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")

        self.enter_timeout = enter_timeout
        self.modal_timeout = modal_timeout
        self.confirm_timeout = confirm_timeout
        self.close_timeout = close_timeout
        self.max_attempts = max_attempts
        self.max_scrolls = max_scrolls
        self.scroll_interval = scroll_interval

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在河马剧场里就可尝试；签到状态由 run 进入福利中心后判断。"""
        screen = ctx.nav.snapshot()
        if screen.pkg != config.APP_PACKAGE:
            return False
        if welfare.in_welfare_screen(screen):
            return True
        return (ctx.nav.identify_screen(screen).module
                is ModuleId.DRAMA)

    def is_done(self, ctx) -> bool | None:
        """只读探测：只在当前屏能确认「今日签到」行状态时给结论。

        - 看到「去签到」→ False；
        - 看到「今日签到」行但按钮已不是「去签到」→ True；
        - 只看到「日常任务」标题、没有该行 → None（交给 run 严格扫描全列表）。
        """
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_center_screen(screen):
            return None
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        state, _ = welfare.signin_state_with_locator(locator, screen)
        if state == "pending":
            return False
        if state == "done":
            return True
        return None

    def start(self, ctx) -> bool:
        """进入福利中心；失败返回 False（瞬态 BLOCKED，可由框架恢复）。"""
        view = self._view(ctx)
        if view is None:
            log.error("河马剧场缺少福利中心页面门面，无法执行今日签到")
            return False
        if view.is_visible():
            return True
        if ctx.nav.ensure(ModuleId.WELFARE, timeout=self.enter_timeout,
                          restarts=0):
            log.info("已进入福利中心")
            return True
        if not view.enter(timeout=self.enter_timeout):
            log.warning("进入福利中心失败，无法执行今日签到")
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
        unrecognized_modal = False
        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "今日签到")
            if not view.is_visible():
                log.warning("签到过程中离开福利中心，尝试重新进入")
                if not self.start(ctx):
                    return TaskResult.blocked(
                        "签到过程中离开福利中心且无法重新进入",
                        **_evidence(state="left", attempt=attempt))

            lookup = self._locate_entry(ctx, view)
            if lookup.state == "left":
                return TaskResult.blocked(
                    "定位签到入口时离开福利中心", **lookup.evidence)
            if lookup.state == "unconfirmed":
                return TaskResult.blocked(
                    "无法确认今日签到入口状态", **lookup.evidence)
            if lookup.state == "not_found":
                evidence = dict(lookup.evidence)
                log.warning("福利中心未发现日常任务列表/今日签到入口: %s",
                            evidence)
                raise TaskUnavailableError("未找到任务入口", {
                    "task": config.SIGNIN_ROW_TEXT,
                    "task_key": welfare.SIGNIN_TASK_KEY,
                    "reason": "未找到任务入口",
                    **evidence,
                })
            if lookup.state == "done":
                log.info("今日已签到（按钮已变或行已移除），不重复点击")
                return TaskResult.unavailable("今日已签到",
                                              **lookup.evidence)

            entry = lookup.target
            last_evidence = dict(lookup.evidence)
            log.info("点击「%s」的「%s」@ %s", config.SIGNIN_ROW_TEXT,
                     entry.button_text or config.SIGNIN_ENTRY_TEXT,
                     entry.button_bounds)
            ctx.device.click_bounds(entry.button_bounds)

            confirm = view.wait_signin_modal(self.modal_timeout)
            if confirm is None:
                screen = view.snapshot()
                if (config.SIGNIN_DONE_TEXT in (screen.xml or "")
                        and welfare.find_signin_confirm(screen) is None):
                    # 浮层已显示「明日签到可领」：今天已经签过。
                    log.info("签到浮层显示今日已签到")
                    view.close_modal(self.close_timeout)
                    evidence = dict(last_evidence)
                    evidence.update(state="done",
                                    button=config.SIGNIN_DONE_TEXT)
                    return TaskResult.unavailable("今日已签到", **evidence)
                if welfare.signin_modal_open(screen):
                    log.warning("签到浮层状态异常（未找到「%s」），关闭后重试",
                                config.SIGNIN_CONFIRM_TEXT)
                    unrecognized_modal = True
                    last_evidence = {
                        **last_evidence, "state": "modal_unrecognized"}
                    view.close_modal(self.close_timeout)
                    continue
                unrecognized_modal = False
                log.warning("点击「%s」后未出现签到浮层（第 %d/%d 次）",
                            config.SIGNIN_ENTRY_TEXT, attempt,
                            self.max_attempts)
                last_evidence = {**last_evidence, "state": "modal_missing",
                                 "attempt": attempt}
                time.sleep(1.0)
                continue

            button_text = confirm.text.strip()
            log.info("点击「%s」@ %s", button_text, confirm.bounds)
            ctx.device.click_bounds(confirm.bounds)

            if view.wait_signin_done(self.confirm_timeout):
                log.info("今日签到成功")
                view.close_modal(self.close_timeout)
                evidence = dict(last_evidence)
                evidence.update(state="signed", button=button_text)
                return TaskResult.done("今日签到成功", **evidence)
            log.warning("点击「%s」后未确认签到成功（第 %d/%d 次）",
                        config.SIGNIN_CONFIRM_TEXT, attempt, self.max_attempts)
            last_evidence = {**last_evidence, "state": "confirm_failed",
                             "button": button_text, "attempt": attempt}
            view.close_modal(self.close_timeout)
            time.sleep(1.0)

        log.warning("今日签到尝试 %d 次仍未完成", self.max_attempts)
        if unrecognized_modal:
            return TaskResult.failed(
                "签到浮层无法识别确认按钮", **last_evidence)
        return TaskResult.blocked(
            f"今日签到尝试 {self.max_attempts} 次仍未完成", **last_evidence)

    def finish(self, ctx) -> None:
        """收尾前先关掉签到浮层，再由基类导航回看剧页。"""
        try:
            view = self._view(ctx)
            if view is not None:
                view.close_modal(self.close_timeout)
        except Exception:
            log.debug("收尾关闭签到浮层失败（忽略）", exc_info=True)
        super().finish(ctx)

    # ---------- 定位 ----------
    def _locate_entry(self, ctx, view) -> SigninLookup:
        """严格定位「今日签到」入口并返回结构化状态与证据。

        步骤：
        1. 轮询等待 H5 文本进入无障碍树（超时可走 OCR）；
        2. 当前屏若直接看到「今日签到」行，按行状态返回 pending/done；
        3. 否则用 ``WelfareTaskLocator.scan_query`` 逐屏小步下滑，
           H5 节点缺失时用 OCR 兜底，并用截图对比/「活动规则」确认到底；
        4. 扫到底且每屏可读：有日常任务列表 → 整行消失即今日已签到（done）；
           没有列表 → not_found；存在不可读屏或未扫到底 → unconfirmed。
        """
        locator = welfare.WelfareTaskLocator(ctx.device, view=view)
        screen = view.snapshot()
        if welfare.in_welfare_center_screen(screen):
            screen = locator.wait_ready(
                timeout=config.WELFARE_CONTENT_WAIT,
                poll=config.WELFARE_CONTENT_POLL,
                screen=screen)
        if not welfare.in_welfare_center_screen(screen):
            log.warning("已离开福利中心，停止定位签到入口")
            return SigninLookup("left", evidence=_evidence(state="left"))

        state, node = welfare.signin_state_with_locator(locator, screen)
        if state == "pending":
            entry = welfare.signin_target_entry(node, screen)
            return SigninLookup(
                "pending", entry, _entry_evidence(entry, "pending"))
        if state == "done":
            row = welfare.find_task_row(
                screen, welfare.SIGNIN_ROW_QUERY, locator=locator)
            log.info("当前屏「%s」行按钮已不是「%s」，今日已签到",
                     config.SIGNIN_ROW_TEXT, config.SIGNIN_ENTRY_TEXT)
            evidence = (_row_evidence(row, "done") if row is not None
                        else _evidence(title=config.SIGNIN_ROW_TEXT,
                                       state="done"))
            return SigninLookup("done", evidence=evidence)

        report = locator.scan_query(
            welfare.SIGNIN_ROW_QUERY,
            max_swipes=self.max_scrolls,
            settle=self.scroll_interval if self.scroll_interval > 0
            else config.WELFARE_SCAN_SETTLE,
            allow_ocr=True,
            ensure_top=True)
        if report.row is not None:
            row = report.row
            if welfare.signin_row_state(row) == "pending":
                entry = welfare._row_to_entry(
                    row, welfare.SIGNIN_TASK_KEY, config.SIGNIN_ROW_TEXT)
                return SigninLookup(
                    "pending", entry,
                    _report_evidence(report, "pending", row=row))
            log.info("列表中找到「%s」行，但按钮是「%s」，今日已签到",
                     row.title, row.button_text)
            return SigninLookup(
                "done", evidence=_report_evidence(report, "done", row=row))
        if report.reached_bottom:
            if report.unreadable_pages:
                log.warning("已扫描到底部但其中 %d 屏 H5 节点缺失且未启用 OCR，"
                            "无法确认「%s」入口（共 %d 屏）",
                            report.unreadable_pages, config.SIGNIN_ENTRY_TEXT,
                            report.pages)
                return SigninLookup(
                    "unconfirmed",
                    evidence=_report_evidence(report, "unconfirmed"))
            if report.saw_task_list:
                log.info("已遍历福利中心任务列表到底部：共扫描 %d 屏，"
                         "未发现「%s」行，今日已签到",
                         report.pages, config.SIGNIN_ROW_TEXT)
                return SigninLookup(
                    "done",
                    evidence=_report_evidence(report, "done"))
            log.info("已遍历 %d 屏到底部，未发现日常任务列表/「%s」入口",
                     report.pages, config.SIGNIN_ROW_TEXT)
            return SigninLookup(
                "not_found",
                evidence=_report_evidence(report, "not_found"))
        log.warning("福利中心任务列表未扫描到底部（已扫描 %d 屏，上限 %d），"
                    "无法确认「%s」入口",
                    report.pages, self.max_scrolls, config.SIGNIN_ENTRY_TEXT)
        return SigninLookup(
            "unconfirmed",
            evidence=_report_evidence(report, "unconfirmed"))

    @staticmethod
    def _view(ctx):
        try:
            return ctx.nav.view(ModuleId.WELFARE)
        except Exception:
            log.debug("获取福利中心页面门面失败", exc_info=True)
            return None
