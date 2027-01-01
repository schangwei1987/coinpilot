# -*- coding: utf-8 -*-
"""
抖音极速版「看广告赚金币」：赚钱任务面板 → 激励广告页 → 等广告结束 → 关闭。

入口
    赚钱任务面板「限时任务」里的看广告行（身份由
    ``spec.TASK_TITLE_RULES["watch-ad"]`` 声明）：
    - 待观看：标题「看广告赚金币」+ 同行「最高20000」，按钮「去观看」，
      描述「看20秒指定视频任务，单日最高可赚」/「20000金币」；
    - 冷却中：按钮变成「MM:SS」倒计时（20 分钟看一次），描述
      「20分钟看一次广告，最高20000金币」；冷却结束变回「去观看」。
    面板是自绘 View，行定位走 OCR（``EarnView.locate_row``）。

流程
    1. 回面板第一屏 → 逐屏找行；
    2. 行状态：
       - ``done``（按钮是倒计时 / 完成文案，或描述是「20分钟看一次广告…」）
         → 已看过，DONE ``done.already_done``；
       - ``pending``（「去观看」）→ 点按钮进入激励广告页
         （``ExcitingVideoActivity``）→ 等广告播完：右上角出现奖励状态胶囊
         「领取成功 ×」/「已领取 ×」（OCR）→ 点胶囊右端的 × → 弹挽留弹窗
         「再看一个视频额外获得 +N金币」：
         - 金额 N > ``retention_threshold``（默认 500）且还没到 ``max_rounds``
           （默认 4 条）→ 点「领取奖励」再看一条广告（金币收益最大化），
           回到「等广告播完」继续；
         - 否则（含金额读不到）→ 点「坚持退出」→ 回到赚钱任务面板；
       - 广告中途弹「继续观看 / 继续互动」→ 点它继续看（别白看）；
       - 广告结束直接弹挽留弹窗（没经过胶囊）→ 直接按上面的金额规则处理；
       - 广告自动关闭回到面板 → 直接进入复核；
    3. 回面板可能弹「恭喜累计获得奖励」弹窗，点右上角 X 关掉 → 回面板复核
       行状态（按钮变成 MM:SS 倒计时）→ DONE ``done.completed``。

结束条件与结果语义
    - 看完广告并确认行进入冷却（倒计时）→ ``done.completed``；
    - 行已在冷却 / 已完成 → ``done.already_done``；
    - 扫到底无此行 → ``TaskUnavailableError``（``unavailable.entry_missing``）；
    - 缺少 OCR 依赖 → ``TaskFailedError(code="failed.env")``；
    - 读不到按钮且描述不足 / 打不开面板 / 广告页未打开 / 等广告结束超时 /
      点关闭后未弹挽留弹窗也未回面板 / 点「领取奖励」后下一条广告未就绪 /
      挽留弹窗找不到「坚持退出」/ 点「坚持退出」后未回面板 /
      回面板后无法复核 → ``blocked``；
    - 按钮不在白名单 → ``failed.unsupported``，不点；
    - 已看完广告但面板行仍显示「去观看」或无法确认冷却 →
      ``failed.side_effect_unconfirmed``，绝不重投（广告已看、冷却可能已起算）。

不点广告素材/「立即下载」/「进入直播间」，不点奖励弹窗里的「评价并收下金币」
（只点弹窗右上角 X）。
"""
from __future__ import annotations

import logging

from .. import spec as config
from ..modules import home
from ..modules.ad import is_ad_page
from ..modules.earn import ad_row_state
from .base import ad_view, can_start_from_app, earn_view, evidence, row_evidence
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                            TaskUnavailableError)

log = logging.getLogger(__name__)


class WatchAdTask(BaseTask):
    """赚钱任务面板「看广告赚金币」。"""

    name = config.AD_ROW_TEXT

    def __init__(self,
                 enter_timeout: float = config.EARN_PANEL_ENTER_TIMEOUT,
                 ad_timeout: float = config.AD_TIMEOUT,
                 close_timeout: float = config.AD_CLOSE_TIMEOUT,
                 popup_timeout: float = config.AD_POPUP_TIMEOUT,
                 retention_threshold: int = config.AD_RETENTION_THRESHOLD,
                 max_rounds: int = config.AD_MAX_ROUNDS,
                 scan_swipes: int = config.EARN_PANEL_SCAN_SWIPES,
                 scroll_interval: float = config.EARN_PANEL_SCROLL_INTERVAL):
        if (enter_timeout < 0 or ad_timeout < 0 or close_timeout < 0
                or popup_timeout < 0):
            raise ValueError("看广告超时参数不能为负数")
        if retention_threshold < 0:
            raise ValueError("retention_threshold 不能为负数")
        if max_rounds < 1:
            raise ValueError("max_rounds 至少为 1")
        if scan_swipes < 0:
            raise ValueError("scan_swipes 不能为负数")
        if scroll_interval < 0:
            raise ValueError("scroll_interval 不能为负数")

        self.enter_timeout = enter_timeout
        self.ad_timeout = ad_timeout
        self.close_timeout = close_timeout
        self.popup_timeout = popup_timeout
        self.retention_threshold = retention_threshold
        self.max_rounds = max_rounds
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
        row = view.find_row(config.AD_TASK_KEY, screen=screen)
        if row is None:
            return None
        state = ad_row_state(row)
        if state == "done":
            return True
        if state == "pending":
            return False
        return None

    def start(self, ctx) -> bool:
        """回到赚钱任务面板第一屏（所有任务的起点/终点）；导航瞬态失败返回 False。"""
        view = earn_view(ctx)
        if view is None:
            log.error("抖音极速版缺少赚钱任务页面门面，无法执行看广告赚金币")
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
            config.AD_TASK_KEY, ad_row_state,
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
                "task": config.AD_ROW_TEXT,
                "task_key": config.AD_TASK_KEY,
                "reason": "未找到任务入口",
                "pages": lookup.pages,
                "reached_bottom": lookup.reached_bottom,
            }, code="unavailable.entry_missing")

        row = lookup.row
        data = row_evidence(row, lookup.state, pages=lookup.pages)
        if lookup.state == "unknown":
            log.warning("无法确认看广告行状态（读不到按钮或行不完整）: %s", row)
            return TaskResult.blocked("无法确认看广告赚金币入口状态", **data)
        if lookup.state == "unsupported":
            return TaskResult.failed(
                f"看广告赚金币入口按钮无法识别：{row.button_text}",
                code="failed.unsupported", **data)
        if lookup.state == "done":
            log.info("看广告赚金币冷却中（按钮为「%s」），不重复观看",
                     row.button_text)
            return TaskResult.done(
                "看广告冷却中，稍后再来", code="done.already_done", **data)

        ad = ad_view(ctx)
        if ad is None:
            return TaskResult.blocked(
                "激励广告页面门面缺失", **{**data, "state": "no_ad_view"})
        return self._run_watch(ctx, view, ad, row, data)

    def finish(self, ctx) -> None:
        """收尾：退出广告页/挽留弹窗、关奖励弹窗，再回赚钱任务面板第一屏。"""
        try:
            ad = ad_view(ctx)
            if ad is not None:
                if is_ad_page(ctx.nav.snapshot()):
                    ad.leave_to_panel(self.close_timeout)
                ad.dismiss_reward_popup(0)
        except Exception:
            log.debug("收尾退出广告页失败（忽略）", exc_info=True)
        super().finish(ctx)
        try:
            view = earn_view(ctx)
            if view is not None and view.is_visible():
                view.scroll_to_top()
        except Exception:
            log.debug("收尾回到面板第一屏失败（忽略）", exc_info=True)

    # ---------- 观看流程 ----------
    def _run_watch(self, ctx, view, ad, row, data) -> TaskResult:
        log.info("点击「%s」的「%s」", row.title, row.button_text)
        view.click_row(row)
        if not ad.wait_visible(timeout=self.enter_timeout):
            return TaskResult.blocked(
                f"点击「{row.button_text}」后未进入激励广告页",
                **{**data, "state": "page_not_opened"})
        progress = getattr(ctx, "progress", None)
        pills = []
        retentions = []
        rounds = 0
        while True:
            rounds += 1
            if callable(progress):
                progress(f"第 {rounds} 条广告")
            log.info("▶ 第 %d/%d 条广告，等待广告结束", rounds, self.max_rounds)
            result = self._watch_one(ctx, ad, rounds, pills, retentions,
                                     progress)
            if result is not None:
                if isinstance(result, TaskResult):
                    return result
                break   # "panel"：广告自动关闭回面板 / 点「坚持退出」回面板

        base = {**data, "state": "watched", "rounds": rounds,
                "pills": pills, "retentions": retentions}
        try:
            if ad.dismiss_reward_popup(self.popup_timeout):
                base["reward_popup"] = config.AD_REWARD_POPUP_TITLE
        except Exception:
            log.debug("关闭奖励弹窗失败（忽略）", exc_info=True)

        verify_state, verify_row, extra = self._return_and_verify(view)
        if not extra.get("panel_returned"):
            log.warning("看完广告后未能回到赚钱任务面板")
            return TaskResult.blocked(
                "看完广告后未能回到赚钱任务面板",
                **{**base, "state": "panel_not_returned", **extra})
        if verify_state == "done":
            log.info("看广告赚金币完成（面板按钮「%s」）",
                     verify_row.button_text if verify_row else "")
            return TaskResult.done(
                "看广告奖励已领取", code="done.completed",
                **{**base, "state": "watched", **extra})
        log.warning("已看完广告但面板行复核为 %s", verify_state or "unavailable")
        return TaskResult.failed(
            "已看完广告但未确认冷却/奖励到账",
            code="failed.side_effect_unconfirmed",
            **{**base, "state": "unconfirmed", **extra})

    def _watch_one(self, ctx, ad, rounds, pills, retentions, progress):
        """看一条广告：等结束 → 点关闭 → 处理挽留弹窗。

        返回 ``None`` 表示点了「领取奖励」继续看下一条（外层循环再来一轮）；
        返回 ``"panel"`` 表示已回到面板；返回 ``TaskResult`` 表示终止。
        """
        def ev(**kw):
            # 每次返回时按当前已看轮次重新取证（pills/retentions 是累积列表）
            return {"round": rounds, "pills": list(pills),
                    "retentions": list(retentions), **kw}

        end = ad.wait_ad_end(timeout=self.ad_timeout, progress=progress)
        state = end.get("state")
        if state == "no_ocr":
            raise TaskFailedError(
                "缺少 OCR 依赖（rapidocr_onnxruntime），无法识别激励广告页",
                evidence(state="no_ocr"), code="failed.env")
        if state == "left":
            return TaskResult.blocked(
                "广告页跳出了抖音极速版",
                **ev(state="left", foreground=end.get("text")))
        if state == "timeout":
            return TaskResult.blocked(
                "等待广告结束超时（未出现奖励胶囊或挽留弹窗）",
                **ev(state="ad_timeout", ad_timeout=self.ad_timeout))
        if state == "panel":
            log.info("广告自动关闭回到面板")
            return "panel"

        if state == "ended":
            pills.append(end.get("text", ""))
            ad.tap_pill_close(end["line"], end.get("lines"))
            after = ad.wait_retention_or_panel(timeout=self.close_timeout)
            after_state = after.get("state")
            if after_state == "no_ocr":
                raise TaskFailedError(
                    "缺少 OCR 依赖（rapidocr_onnxruntime），无法识别挽留弹窗",
                    evidence(state="no_ocr"), code="failed.env")
            if after_state == "timeout":
                return TaskResult.blocked(
                    "点击广告关闭后未出现挽留弹窗，也未回到赚钱任务面板",
                    **ev(state="close_timeout"))
            if after_state == "panel":
                return "panel"

        # state == "retention" 或点关闭后出现挽留弹窗：等弹窗稳定并读金额
        dialog = ad.wait_retention_dialog(timeout=self.close_timeout)
        if dialog.get("state") == "no_ocr":
            raise TaskFailedError(
                "缺少 OCR 依赖（rapidocr_onnxruntime），无法识别挽留弹窗",
                evidence(state="no_ocr"), code="failed.env")
        exit_line = dialog.get("exit_line")
        reward_line = dialog.get("reward_line")
        amount = dialog.get("amount")
        retentions.append({
            "round": rounds,
            "amount": amount,
            "source": dialog.get("amount_source", ""),
            "text": dialog.get("text", ""),
        })
        if exit_line is None and reward_line is None:
            return TaskResult.blocked(
                "挽留弹窗未找到「坚持退出」/「领取奖励」按钮",
                **ev(state="retention_missing"))
        # 金币收益最大化：额外奖励高于阈值且还有轮次 → 点「领取奖励」再看一条
        if (amount is not None and amount > self.retention_threshold
                and rounds < self.max_rounds and reward_line is not None):
            log.info("挽留弹窗额外奖励 %d 金币 > 阈值 %d（第 %d/%d 条）→ "
                     "点「领取奖励」继续看", amount, self.retention_threshold,
                     rounds, self.max_rounds)
            ad.tap_retention_reward(reward_line)
            if not ad.wait_next_ad(timeout=self.close_timeout):
                return TaskResult.blocked(
                    "点「领取奖励」后未进入下一条广告",
                    **ev(state="next_ad_timeout", amount=amount))
            return None
        if exit_line is None:
            return TaskResult.blocked(
                "挽留弹窗未找到「坚持退出」按钮",
                **ev(state="exit_missing", amount=amount))
        log.info("挽留弹窗额外奖励 %s 金币（阈值 %d）→ 点「坚持退出」",
                 amount, self.retention_threshold)
        ad.tap_retention_exit(exit_line)
        if not ad.wait_panel(timeout=self.close_timeout):
            return TaskResult.blocked(
                "点击「坚持退出」后未回到赚钱任务面板",
                **ev(state="exit_timeout", amount=amount))
        return "panel"

    # ---------- 回面板复核 ----------
    def _return_and_verify(self, view):
        """回赚钱任务面板第一屏并复核行状态。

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
            config.AD_TASK_KEY, ad_row_state,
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
