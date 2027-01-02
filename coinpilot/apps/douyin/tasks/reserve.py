# -*- coding: utf-8 -*-
"""
抖音极速版「预约领金币 / 领金币」：赚钱任务面板 → 天天预约领金币 H5 页。

入口
    赚钱任务面板「限时任务」里的预约行（三态标题由
    ``spec.TASK_TITLE_RULES["reserve"]`` 声明）：
    - 第一天（未预约）：标题「预约领金币」+ 按钮「去预约」+ 描述「今日预约，明日领金币」；
    - 预约后当天：标题「明日0点领金币」+ 按钮「已预约」+ 描述「已预约，HH:MM:SS后可领取」；
    - 第二天（可领取）：标题「领金币」+ 按钮「去领取」+ 描述「已预约，24点前可领取」。
    面板是自绘 View，行定位走 OCR（``EarnView.locate_row``）；行描述同时在
    无障碍树里，可作状态佐证（按钮被浮标遮挡时仍能判「已预约」）。

流程
    1. 回面板第一屏 → 逐屏找行；
    2. 行状态：
       - ``reserved``（已预约）→ 今日无事可做，DONE ``done.already_done``；
       - ``pending_reserve``（去预约）→ 点按钮进入「天天预约领金币」页 →
         点「立即预约领取」→ 等预约成功（倒计时 desc / 「恭喜预约成功」弹窗）→
         点「不用提醒我也能来」→ 回面板复核行状态 → DONE ``done.completed``；
       - ``pending_claim``（去领取）→ 点按钮进入领取页 → 默认
         「看视频10秒领」（金币收益最大化；``claim_mode="direct"`` 降级为
         「直接领」）；领取页是新变体（只有单个「领取金币」主按钮，上方
         「看视频奖金 N金币」，2027-01-02 201 实测）时点「领取金币」→
         等「金币领取成功」弹窗 → 点「继续预约明日金币」
         直接完成明日预约 → 等预约成功 → 点「不用提醒我也能来」→
         回面板复核行状态 → DONE ``done.completed``；
       - 领奖弹窗里没有「继续预约明日金币」时：回面板复核，行是「去预约」
         则复用预约流程补约；行已是「已预约」也算完成。

结束条件与结果语义
    - 预约成功 / 领奖并续约成功（面板行复核为已预约）→ ``done.completed``；
    - 行已是「已预约」→ ``done.already_done``；
    - 扫到底无此行 → ``TaskUnavailableError``（``unavailable.entry_missing``）；
    - 缺少 OCR 依赖 → ``TaskFailedError(code="failed.env")``；
    - 读不到按钮且描述不足以判已预约 / 行不完整 / 离开面板 / 打不开面板 /
      进入预约页失败 → ``blocked``；
    - 按钮不在白名单 → ``failed.unsupported``，不点；
    - 已点击「立即预约领取」或领奖按钮但未确认成功 → ``failed.side_effect_unconfirmed``，
      绝不重投（领奖不可逆）；
    - 领奖成功但未完成明日预约 → ``blocked``（下次运行看到「去预约」会补约，
      不会重复领奖）。

不点「提醒我来领」（避免通知权限弹窗）、不点广告弹窗里的「领取奖励」/
「立即购买」、不点页面右上「看20秒视频」红包。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules import home
from ..modules.earn import reserve_row_state
from .base import (can_start_from_app, earn_view, evidence, reserve_view,
                   row_evidence)
from .... import timing
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                            TaskUnavailableError)

log = logging.getLogger(__name__)


class ReserveTask(BaseTask):
    """赚钱任务面板「预约领金币 / 领金币」。"""

    name = config.RESERVE_ROW_TEXT

    def __init__(self,
                 enter_timeout: float = config.EARN_PANEL_ENTER_TIMEOUT,
                 popup_timeout: float = config.RESERVE_POPUP_TIMEOUT,
                 close_timeout: float = config.RESERVE_CLOSE_TIMEOUT,
                 scan_swipes: int = config.EARN_PANEL_SCAN_SWIPES,
                 scroll_interval: float = config.EARN_PANEL_SCROLL_INTERVAL,
                 claim_mode: str = config.CLAIM_MODE_VIDEO,
                 video_timeout: float = config.RESERVE_VIDEO_TIMEOUT):
        if (enter_timeout < 0 or popup_timeout < 0 or close_timeout < 0
                or video_timeout < 0):
            raise ValueError("预约领金币超时参数不能为负数")
        if scan_swipes < 0:
            raise ValueError("scan_swipes 不能为负数")
        if scroll_interval < 0:
            raise ValueError("scroll_interval 不能为负数")
        if claim_mode not in config.CLAIM_MODES:
            raise ValueError(
                f"claim_mode 必须是 {config.CLAIM_MODES} 之一: {claim_mode!r}")

        self.enter_timeout = enter_timeout
        self.popup_timeout = popup_timeout
        self.close_timeout = close_timeout
        self.scan_swipes = scan_swipes
        self.scroll_interval = scroll_interval
        self.claim_mode = claim_mode
        self.video_timeout = video_timeout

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
        row = view.find_row(config.RESERVE_TASK_KEY, screen=screen)
        if row is None:
            return None
        state = reserve_row_state(row)
        if state == "reserved":
            return True
        if state in ("pending_reserve", "pending_claim"):
            return False
        return None

    def start(self, ctx) -> bool:
        """回到赚钱任务面板第一屏（所有任务的起点/终点）；导航瞬态失败返回 False。"""
        view = earn_view(ctx)
        if view is None:
            log.error("抖音极速版缺少赚钱任务页面门面，无法执行预约领金币")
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
            config.RESERVE_TASK_KEY, reserve_row_state,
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
                "task": config.RESERVE_ROW_TEXT,
                "task_key": config.RESERVE_TASK_KEY,
                "reason": "未找到任务入口",
                "pages": lookup.pages,
                "reached_bottom": lookup.reached_bottom,
            }, code="unavailable.entry_missing")

        row = lookup.row
        data = row_evidence(row, lookup.state, pages=lookup.pages)
        if lookup.state == "unknown":
            log.warning("无法确认预约领金币行状态（读不到按钮或行不完整）: %s",
                        row)
            return TaskResult.blocked("无法确认预约领金币入口状态", **data)
        if lookup.state == "unsupported":
            return TaskResult.failed(
                f"预约领金币入口按钮无法识别：{row.button_text}",
                code="failed.unsupported", **data)
        if lookup.state == "reserved":
            log.info("预约领金币今日已预约（按钮为「%s」），不重复点击",
                     row.button_text)
            return TaskResult.done(
                "今日已预约，明日0点后可领取", code="done.already_done", **data)

        page = reserve_view(ctx)
        if page is None:
            return TaskResult.blocked(
                "预约领金币页面门面缺失", **{**data, "state": "no_page_view"})
        if lookup.state == "pending_reserve":
            return self._run_reserve(ctx, view, page, row, data)
        if lookup.state == "pending_claim":
            return self._run_claim(ctx, view, page, row, data)
        return TaskResult.failed(
            f"预约领金币行状态无法识别：{lookup.state}",
            code="failed.unsupported", **data)

    def finish(self, ctx) -> None:
        """收尾：关弹窗（若还在），再回到赚钱任务面板第一屏（所有任务的起点/终点）。"""
        try:
            page = reserve_view(ctx)
            if page is not None and page.is_visible():
                page.dismiss_reserve_popup(self.close_timeout)
        except Exception:
            log.debug("收尾关闭预约弹窗失败（忽略）", exc_info=True)
        super().finish(ctx)
        try:
            view = earn_view(ctx)
            if view is not None and view.is_visible():
                view.scroll_to_top()
        except Exception:
            log.debug("收尾回到面板第一屏失败（忽略）", exc_info=True)

    # ---------- 预约流程 ----------
    def _run_reserve(self, ctx, view, page, row, data) -> TaskResult:
        log.info("点击「%s」的「%s」", row.title, row.button_text)
        view.click_row(row)
        if not page.wait_page(timeout=self.enter_timeout):
            return TaskResult.blocked(
                f"点击「{row.button_text}」后未进入「{config.RESERVE_PAGE_TITLE}」页",
                **{**data, "state": "page_not_opened"})

        tapped, popup = self._reserve_on_page(ctx, page)
        if not tapped:
            log.warning("预约页未找到「%s」按钮", config.RESERVE_CONFIRM_TEXT)
            return TaskResult.blocked(
                f"预约页未找到「{config.RESERVE_CONFIRM_TEXT}」按钮",
                **{**data, "state": "confirm_button_missing"})
        if not popup:
            log.warning("已点击「立即预约领取」但未确认预约成功")
            return TaskResult.failed(
                "已点击「立即预约领取」但未确认预约成功",
                code="failed.side_effect_unconfirmed",
                **{**data, "state": "unconfirmed"})

        page.dismiss_reserve_popup(self.close_timeout)
        verify_state, _verify_row, extra = self._return_and_verify(view)
        if verify_state == "reserved":
            log.info("预约领金币成功（%s）", popup)
            return TaskResult.done(
                "预约成功，明日0点后可领取", code="done.completed",
                **{**data, "state": "reserved", "popup": popup, **extra})
        log.warning("预约已确认（%s）但面板行复核为 %s，按已确认结果结束",
                    popup, verify_state or "unavailable")
        return TaskResult.done(
            "预约成功（面板行未复核）", code="done.completed",
            **{**data, "state": "reserved", "popup": popup,
               "verified": False, **extra})

    def _reserve_on_page(self, ctx, page):
        """在预约页点「立即预约领取」并等预约成功。

        返回 ``(tapped, evidence)``：``tapped=False`` 表示没找到按钮、什么都没点；
        ``tapped=True`` 且 ``evidence`` 为空表示点了但未确认。
        """
        state = page.page_state()
        if state == "reserved":
            return True, "page:reserved"
        if state != "reserve_ready":
            timing.wait_until(
                lambda: page.page_state() == "reserve_ready",
                self.enter_timeout, interval=0.5,
                desc=f"等待「{config.RESERVE_CONFIRM_TEXT}」按钮")
        if not page.tap_confirm_reserve():
            return False, ""
        progress = getattr(ctx, "progress", None)
        confirmed = page.wait_reserve_success(
            timeout=self.popup_timeout, progress=progress)
        if confirmed:
            return True, confirmed
        # 点击可能没命中：页面仍是未预约态时补点一次（预约本身幂等）
        if page.page_state() == "reserve_ready":
            log.warning("点击「%s」后未确认，补点一次",
                        config.RESERVE_CONFIRM_TEXT)
            if page.tap_confirm_reserve():
                return True, page.wait_reserve_success(
                    timeout=self.popup_timeout, progress=progress)
        return True, ""

    # ---------- 领取 + 续约流程 ----------
    def _run_claim(self, ctx, view, page, row, data) -> TaskResult:
        log.info("点击「%s」的「%s」", row.title, row.button_text)
        view.click_row(row)
        if not page.wait_page(timeout=self.enter_timeout):
            return TaskResult.blocked(
                f"点击「{row.button_text}」后未进入「{config.RESERVE_PAGE_TITLE}」页",
                **{**data, "state": "page_not_opened"})
        timing.wait_until(
            lambda: page.page_state() == "claim_ready",
            self.enter_timeout, interval=0.5, desc="等待领金币按钮就绪")
        if page.page_state() != "claim_ready":
            return TaskResult.blocked(
                "未识别到领金币按钮（看视频10秒领 / 直接领）",
                **{**data, "state": "claim_page_unready",
                   "page_state": page.page_state()})

        mode = self.claim_mode
        action = ""
        if mode == config.CLAIM_MODE_VIDEO:
            if page.tap_claim_video():
                action = config.CLAIM_VIDEO_TEXT
            elif page.tap_claim_button():
                # 2027-01-02 201 新领取页变体：只有单个「领取金币」主按钮
                # （上方「看视频奖金 N金币」），点它直接到账
                action = config.CLAIM_BUTTON_TEXT
                log.info("领取页只有「%s」主按钮（看视频奖金），直接点它",
                         action)
            else:
                log.warning("未找到「%s」/「%s」，降级为「%s」",
                            config.CLAIM_VIDEO_TEXT, config.CLAIM_BUTTON_TEXT,
                            config.CLAIM_DIRECT_TEXT)
                mode = config.CLAIM_MODE_DIRECT
        if not action and mode == config.CLAIM_MODE_DIRECT:
            if page.tap_claim_direct():
                action = config.CLAIM_DIRECT_TEXT
            elif page.tap_claim_button():
                action = config.CLAIM_BUTTON_TEXT
                log.info("领取页只有「%s」主按钮，直接点它", action)
            else:
                return TaskResult.blocked(
                    f"未找到「{config.CLAIM_DIRECT_TEXT}」按钮",
                    **{**data, "state": "claim_button_missing"})
        progress = getattr(ctx, "progress", None)
        if action == config.CLAIM_DIRECT_TEXT:
            log.info("直接领取（%s）", action)
            claimed = page.wait_claim_success(
                timeout=self.popup_timeout, progress=progress)
        else:
            log.info("看视频领取（%s）", action)
            claimed = page.wait_claim_success(
                timeout=self.video_timeout, tap_reward=True, progress=progress)
        if not claimed:
            log.warning("已点击领金币但未确认奖励到账（mode=%s, action=%s）",
                        mode, action)
            return TaskResult.failed(
                "已点击领金币但未确认奖励到账",
                code="failed.side_effect_unconfirmed",
                **{**data, "state": "unconfirmed", "claim_mode": mode,
                   "claim_action": action})

        base = {**data, "claimed": claimed, "claim_mode": mode,
                "claim_action": action}
        # 领奖成功弹窗里「继续预约明日金币」：直接完成明日预约（201 实测）。
        reserve_evidence = ""
        if page.tap_continue_reserve():
            reserve_evidence = page.wait_reserve_success(
                timeout=self.popup_timeout, progress=progress)
            if reserve_evidence:
                page.dismiss_reserve_popup(self.close_timeout)
        if reserve_evidence:
            verify_state, _verify_row, extra = self._return_and_verify(view)
            if verify_state == "reserved":
                log.info("领金币成功（%s）并已预约明日（%s）",
                         claimed, reserve_evidence)
                return TaskResult.done(
                    "领金币成功并已预约明日", code="done.completed",
                    **{**base, "state": "claimed_reserved",
                       "popup": reserve_evidence, **extra})
            log.warning("续约已确认（%s）但面板行复核为 %s，按已确认结果结束",
                        reserve_evidence, verify_state or "unavailable")
            return TaskResult.done(
                "领金币成功并已预约明日（面板行未复核）", code="done.completed",
                **{**base, "state": "claimed_reserved",
                   "popup": reserve_evidence, "verified": False, **extra})

        # 没有「继续预约明日金币」或续约未确认：回面板复核，必要时走预约流程补约。
        log.warning("领奖成功（%s）但未确认明日预约，回面板复核", claimed)
        try:
            if page.tap_desc(config.CLAIM_ACCEPT_TEXT):
                time.sleep(0.8)
        except Exception:
            log.debug("关闭领奖弹窗失败（忽略）", exc_info=True)
        verify_state, verify_row, extra = self._return_and_verify(view)
        if verify_state == "reserved":
            return TaskResult.done(
                "领金币成功（明日已预约）", code="done.completed",
                **{**base, "state": "claimed_reserved", **extra})
        if verify_state == "pending_reserve" and verify_row is not None:
            data2 = row_evidence(verify_row, verify_state,
                                 pages=extra.get("verify_pages"))
            result = self._run_reserve(ctx, view, page, verify_row, data2)
            result.evidence.update({"claimed": claimed, "claim_mode": mode,
                                    "claim_action": action})
            return result
        return TaskResult.blocked(
            "领奖已成功但未完成明日预约", code="blocked.reserve_unconfirmed",
            **{**base, "state": "claimed_not_reserved", **extra})

    # ---------- 回面板复核 ----------
    def _return_and_verify(self, view):
        """从预约页回赚钱任务面板第一屏并复核行状态。

        返回 ``(verify_state, verify_row, extra_evidence)``；面板回不去时
        verify_state 为空串、verify_row 为 None。
        """
        try:
            returned = view.ensure(timeout=self.enter_timeout, restarts=0)
        except Exception:
            log.debug("返回赚钱任务面板失败", exc_info=True)
            returned = False
        if not returned:
            return "", None, {"panel_returned": False}
        lookup = view.locate_row(
            config.RESERVE_TASK_KEY, reserve_row_state,
            max_swipes=self.scan_swipes, interval=self.scroll_interval)
        extra = {"panel_returned": True, "verify_state": lookup.state,
                 "verify_pages": lookup.pages}
        if lookup.row is not None:
            extra.update({
                "verify_title": lookup.row.title,
                "verify_button": lookup.row.button_text,
                "verify_description": lookup.row.description,
            })
        return lookup.state, lookup.row, extra
