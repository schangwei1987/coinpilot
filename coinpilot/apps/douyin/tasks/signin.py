# -*- coding: utf-8 -*-
"""
抖音极速版「新人签到领金币」：底部「赚钱」浮标 → 赚钱任务面板 → 去签到。

入口
    首页底部「赚钱」浮标点开全屏「赚钱任务」面板，面板「限时任务」首行
    是「新人签到领金币」+ 右侧「去签到」。行身份由
    ``spec.TASK_TITLE_RULES["signin"]`` 声明；面板是自绘 View，除无障碍
    树里的任务描述外全部靠 OCR，所以行定位走 ``EarnView.locate_row``。

流程
    1. 回首页（关盖层）→ 点浮标打开面板；
    2. 面板回顶后逐屏下滑找行：
       - 有右侧「去签到」→ 点它；
       - 按钮已变成「去查看」（标题/描述不变）→ 今日已签到；
    3. 点击后等浮层文案（「明日签到」/「签到奖励」）确认到账，再按返回
       关闭浮层。

结束条件与结果语义
    - 签到成功 → ``done.completed``；
    - 按钮已是「去查看」/ 其它已完成文案 → ``done.already_done``；
    - 扫到底确认无此行 → ``TaskUnavailableError``
      （``unavailable.entry_missing``，框架输出 UNAVAILABLE）；
    - 缺少 OCR 依赖 → ``TaskFailedError(code="failed.env")``；
    - 读不到按钮（可能 OCR 漏读）或行不完整 → ``blocked``（不当作已完成）；
    - 右侧按钮不在白名单 → ``failed.unsupported``，不点；
    - 已点击但未确认到账 → ``failed.side_effect_unconfirmed``，绝不重投
      （实测点下即到账，重投就是重复领奖风险）。

不点「新人1元提现」「看广告赚金币」等其它行，不进入外部应用。
"""
from __future__ import annotations

import logging

from .. import spec as config
from ..modules import home
from ..modules.earn import signin_row_state
from .base import can_start_from_app, earn_view, evidence, row_evidence
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                            TaskUnavailableError)

log = logging.getLogger(__name__)


class SigninTask(BaseTask):
    """赚钱任务面板「新人签到领金币」。"""

    name = config.SIGNIN_ROW_TEXT

    def __init__(self,
                 enter_timeout: float = config.EARN_PANEL_ENTER_TIMEOUT,
                 popup_timeout: float = config.SIGNIN_POPUP_TIMEOUT,
                 close_timeout: float = config.SIGNIN_POPUP_CLOSE_TIMEOUT,
                 scan_swipes: int = config.EARN_PANEL_SCAN_SWIPES,
                 scroll_interval: float = config.EARN_PANEL_SCROLL_INTERVAL):
        if enter_timeout < 0 or popup_timeout < 0 or close_timeout < 0:
            raise ValueError("签到超时参数不能为负数")
        if scan_swipes < 0:
            raise ValueError("scan_swipes 不能为负数")
        if scroll_interval < 0:
            raise ValueError("scroll_interval 不能为负数")

        self.enter_timeout = enter_timeout
        self.popup_timeout = popup_timeout
        self.close_timeout = close_timeout
        self.scan_swipes = scan_swipes
        self.scroll_interval = scroll_interval

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return can_start_from_app(ctx)

    def is_done(self, ctx) -> bool | None:
        """只读探测：面板已打开且行状态明确时给结论。"""
        view = earn_view(ctx)
        if view is None:
            return None
        screen = ctx.nav.snapshot()
        if not home.panel_visible(screen):
            return None
        row = view.find_row(config.SIGNIN_TASK_KEY, screen=screen)
        if row is None:
            return None
        state = signin_row_state(row)
        if state == "pending":
            return False
        if state == "done":
            return True
        return None

    def start(self, ctx) -> bool:
        """回到赚钱任务面板第一屏（所有任务的起点/终点）；导航瞬态失败返回 False。"""
        view = earn_view(ctx)
        if view is None:
            log.error("抖音极速版缺少赚钱任务页面门面，无法执行新人签到")
            return False
        if not view.ensure(timeout=self.enter_timeout, restarts=0):
            log.warning("未能回到「赚钱任务」面板第一屏")
            return False
        log.info("已回到赚钱任务面板第一屏")
        return True

    def run(self, ctx) -> TaskResult:
        view = earn_view(ctx)
        if view is None:
            return TaskResult.blocked(
                "赚钱任务页面门面缺失", **evidence(state="no_view"))
        if not view.is_visible() and not self.start(ctx):
            return TaskResult.blocked(
                "无法打开赚钱任务面板", **evidence(state="open_failed"))

        lookup = view.locate_row(
            config.SIGNIN_TASK_KEY, signin_row_state,
            max_swipes=self.scan_swipes, interval=self.scroll_interval)
        if lookup.state == "no_ocr":
            raise TaskFailedError(
                "缺少 OCR 依赖（rapidocr_onnxruntime），无法读取赚钱任务面板",
                evidence(state="no_ocr", pages=lookup.pages),
                code="failed.env")
        if lookup.state == "left":
            return TaskResult.blocked(
                "读取任务行时离开赚钱任务面板",
                **evidence(state="left", pages=lookup.pages))
        if lookup.state == "not_found":
            raise TaskUnavailableError("未找到任务入口", {
                "task": config.SIGNIN_ROW_TEXT,
                "task_key": config.SIGNIN_TASK_KEY,
                "reason": "未找到任务入口",
                "pages": lookup.pages,
                "reached_bottom": lookup.reached_bottom,
            }, code="unavailable.entry_missing")

        row = lookup.row
        data = row_evidence(row, lookup.state, pages=lookup.pages)
        if lookup.state == "unknown":
            log.warning("无法确认签到行状态（读不到按钮或行不完整）: %s", row)
            return TaskResult.blocked("无法确认新人签到入口状态", **data)
        if lookup.state == "done":
            log.info("新人签到今日已完成（按钮为「%s」），不重复点击",
                     row.button_text)
            return TaskResult.done("今日已签到", code="done.already_done", **data)
        if lookup.state != "pending":
            return TaskResult.failed(
                f"签到入口按钮无法识别：{row.button_text}",
                code="failed.unsupported", **data)

        # pending：点击即到账，不可逆，只点一次。
        log.info("点击「%s」的「%s」", row.title, row.button_text)
        view.click_row(row)
        popup = view.wait_signin_popup(self.popup_timeout)
        view.close_popup(self.close_timeout)
        if popup:
            log.info("新人签到成功（浮层：%s）", popup)
            return TaskResult.done("新人签到成功",
                                   **{**data, "state": "signed", "popup": popup})
        log.warning("已点击「%s」但未读到签到浮层", row.button_text)
        return TaskResult.failed(
            "已点击「去签到」但未确认奖励到账",
            code="failed.side_effect_unconfirmed",
            **{**data, "state": "unconfirmed"})

    def finish(self, ctx) -> None:
        """收尾：关浮层（若还在），再回到赚钱任务面板第一屏（所有任务的起点/终点）。"""
        try:
            view = earn_view(ctx)
            # 浮层还在才按返回：空按返回会把整个面板关掉（起点页就丢了）
            if view is not None and view.wait_signin_popup(0):
                view.close_popup(self.close_timeout)
        except Exception:
            log.debug("收尾关闭签到浮层失败（忽略）", exc_info=True)
        super().finish(ctx)
        try:
            view = earn_view(ctx)
            if view is not None and view.is_visible():
                view.scroll_to_top()
        except Exception:
            log.debug("收尾回到面板第一屏失败（忽略）", exc_info=True)
