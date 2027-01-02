# -*- coding: utf-8 -*-
"""
抖音极速版「看视频赚金币」：首页信息流连续看视频 + 定期回面板领当日奖励。

起点与控件

    起点是首页信息流（``ModuleId.HOME``）：右上角有一个圆形控件，环内数字是
    「今日看视频已赚金币」累计值（**不是倒计时**），数字不进无障碍树，只能在
    环内区域 OCR；控件本身（进度环 ``:id/progress`` / 外层可点击容器）能进
    无障碍树，所以「控件还在不在」不消 OCR。

    2027-01-02 202（PCT-AL10，Android 10，1080×2310，41.7.0）实测：
    同一视频 35 秒内读数恒定；上滑换视频后每 5 秒 +40 金币直到单视频封顶；
    另一些视频（读到 1079 / 494）全程不涨；控件在广告/直播/详情页上消失。

流程

    1. ``start``：回到首页信息流并等右上角控件渲染（等不到按瞬态返回 False）；
    2. ``run``：循环
       - 上滑后先等 ``grace`` 秒（新视频开始计费）；
       - 每 ``sample_interval`` 秒读一次控件金币累计值：Δ ≥ epsilon 视为有产出；
         Δ 连续 ``stall_samples`` 次不足 → 该视频无产出，上滑；控件丢失同样
         立即上滑；单视频最长 ``max_watch_per_video`` 秒（安全阀）；
       - 每看 ``claim_every_videos`` 个视频回一次赚钱任务面板第一屏看
         「连续看视频N天赚M元」卡片（行定位走 OCR，``watch_row_state``）：
         按钮「立即领取」→ 点它 → 弹窗「恭喜获得看视频奖励」→ 点「开心收下」；
         按钮「去看视频」→ 今日已领，只记录证据，不点击；
         连续 ``claim_max_empty`` 次没有可领奖励 → 本次不再打断视频流；
       - 结束条件：``max_videos``（调试上限）/ ``max_minutes``（时长安全阀）→
         ``limit.cap``；连续 ``max_dead_videos`` 个视频无产出 →
         ``limit.incomplete``。
    3. 每轮都调 ``task_progress``（长循环防 watchdog 误判）。

结束条件与结果语义

    这个任务**没有完成态**（当日看视频收益只在 24 点清零，随时可看）：

    - 达到配置上限 → ``TaskResult.limited(code="limit.cap")``；
    - 连续无产出视频达到上限 → ``TaskResult.limited(code="limit.incomplete")``；
    - 点了「立即领取」但弹窗和行状态都没确认到账 →
      ``failed.side_effect_unconfirmed``（当日只能领一次，绝不重投）；
    - 缺 ``rapidocr_onnxruntime`` → ``TaskFailedError(code="failed.env")``；
    - 回不到首页信息流 / 控件持续缺失 / 面板打不开 → ``blocked``（交框架重启）；
    - 卡片按钮不在白名单 → 只记录证据、不点击，继续看视频。

不点「看广告再赚N」（会再看广告），不点卡片里的其它元素。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules.earn import watch_row_state
from .base import (can_start_from_app, earn_view, evidence, home_view,
                   row_evidence)
from .... import timing
from ....sampler import FeedSampler, Probe
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                            task_progress)

log = logging.getLogger(__name__)


class WatchVideoTask(BaseTask):
    """首页信息流「看视频赚金币」。"""

    name = config.WATCH_ROW_TEXT

    def __init__(self,
                 enter_timeout: float = config.EARN_PANEL_ENTER_TIMEOUT,
                 sample_interval: float = config.WATCH_SAMPLE_INTERVAL,
                 epsilon: int = config.WATCH_PROGRESS_EPSILON,
                 stall_samples: int = config.WATCH_STALL_SAMPLES,
                 grace: float = config.WATCH_VIDEO_GRACE,
                 max_watch_per_video: float = config.WATCH_MAX_WATCH_PER_VIDEO,
                 max_videos: int = config.WATCH_MAX_VIDEOS,
                 max_minutes: float = config.WATCH_MAX_MINUTES,
                 max_dead_videos: int = config.WATCH_MAX_DEAD_VIDEOS,
                 claim_every_videos: int = config.WATCH_CLAIM_EVERY_VIDEOS,
                 claim_max_empty: int = config.WATCH_CLAIM_MAX_EMPTY,
                 scan_swipes: int = config.EARN_PANEL_SCAN_SWIPES,
                 scroll_interval: float = config.EARN_PANEL_SCROLL_INTERVAL,
                 swipe_delay_min: float = config.WATCH_SWIPE_DELAY_MIN,
                 swipe_delay_max: float = config.WATCH_SWIPE_DELAY_MAX):
        """
        enter_timeout: 回首页/打开面板/领取后复核的等待（秒）
        sample_interval: 读右上角金币控件的间隔（秒）
        epsilon: 两次读数差小于该值即无产出（金币每 5 秒涨 40 左右）
        stall_samples: 连续多少次无产出判定该视频结束
        grace: 上滑后等新视频开始计费的秒数
        max_watch_per_video: 单视频最长观看时间（秒，安全阀）
        max_videos: 调试上限（0 = 不限）
        max_minutes: 本次任务最长观看分钟数（0 = 不限）
        max_dead_videos: 连续多少个无产出视频后结束
        claim_every_videos: 每看多少个视频回面板看一次「立即领取」（0 = 不查）
        claim_max_empty: 连续多少次没有可领奖励后不再检查
        scan_swipes: 面板里找不到卡片时最多下滑几屏
        scroll_interval: 面板每滑一屏后的等待（秒）
        swipe_delay_min / swipe_delay_max: 判定无产出到上滑之间的随机延时
        """
        if enter_timeout < 0:
            raise ValueError("enter_timeout 不能为负数")
        if sample_interval <= 0:
            raise ValueError("sample_interval 必须大于 0")
        if epsilon < 0:
            raise ValueError("epsilon 不能为负数")
        if stall_samples < 1:
            raise ValueError("stall_samples 至少为 1")
        if grace < 0:
            raise ValueError("grace 不能为负数")
        if max_watch_per_video <= 0:
            raise ValueError("max_watch_per_video 必须大于 0")
        if max_videos < 0 or max_minutes < 0 or max_dead_videos < 1:
            raise ValueError("观看上限参数非法")
        if claim_every_videos < 0 or claim_max_empty < 1:
            raise ValueError("领取检查参数非法")
        if scan_swipes < 0 or scroll_interval < 0:
            raise ValueError("面板滑动参数不能为负数")

        self.enter_timeout = enter_timeout
        self.sample_interval = sample_interval
        self.epsilon = epsilon
        self.stall_samples = stall_samples
        self.grace = grace
        self.max_watch_per_video = max_watch_per_video
        self.max_videos = max_videos
        self.max_minutes = max_minutes
        self.max_dead_videos = max_dead_videos
        self.claim_every_videos = claim_every_videos
        self.claim_max_empty = claim_max_empty
        self.scan_swipes = scan_swipes
        self.scroll_interval = scroll_interval
        self.swipe_delay_min = swipe_delay_min
        self.swipe_delay_max = swipe_delay_max
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = (
                self.swipe_delay_max, self.swipe_delay_min)
        # 金币累计值只增不减，不存在进度环那种「归零重置」：把 reset_drop
        # 设到不可能达到的负值，任何不增长都按无产出计入 stall。
        self.sampler = FeedSampler(
            interval=self.sample_interval,
            epsilon=self.epsilon,
            max_watch=self.max_watch_per_video,
            reset_drop=-10 ** 9,
            stall_confirm=self.stall_samples,
        )

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return can_start_from_app(ctx)

    def start(self, ctx) -> bool:
        """回到首页信息流并等右上角金币控件渲染；瞬态失败返回 False。"""
        view = home_view(ctx)
        if view is None:
            log.error("抖音极速版缺少首页信息流页面门面，无法执行看视频任务")
            return False
        if not view.ensure(timeout=self.enter_timeout, restarts=0):
            log.warning("未能回到首页信息流")
            return False
        if not view.wait_watch_widget(self.enter_timeout):
            log.warning("首页右上角金币控件未渲染，交由框架重启重进")
            return False
        log.info("已回到首页信息流，右上角金币控件可见")
        return True

    def run(self, ctx) -> TaskResult:
        view = home_view(ctx)
        if view is None:
            return TaskResult.blocked(
                "首页信息流页面门面缺失", **evidence(state="no_view"))
        if view.ocr_engine() is None:
            raise TaskFailedError(
                "缺少 OCR 依赖（rapidocr_onnxruntime），无法读取右上角金币控件",
                evidence(state="no_ocr"), code="failed.env")
        if not (view.is_visible() and view.has_watch_widget()):
            if not self.start(ctx):
                return TaskResult.blocked(
                    "无法回到首页信息流（右上角金币控件不可见）",
                    **evidence(state="open_failed"))

        videos = 0
        dead_streak = 0
        claims = 0
        empty_claims = 0
        claim_disabled = False
        claim_evidence: dict = {}
        started_at = time.monotonic()
        while True:
            videos += 1
            task_progress(ctx, f"第 {videos} 个视频")
            log.info("▶ 第 %d 个视频（连续无产出 %d/%d）",
                     videos, dead_streak, self.max_dead_videos)

            # 等新视频开始计费，否则会把「刚上滑还没开始计费」误判为无产出
            time.sleep(self.grace)
            productive = self._watch_one(view, videos)
            if productive:
                dead_streak = 0
            else:
                dead_streak += 1
                log.info("  该视频无产出，连续无产出 %d/%d",
                         dead_streak, self.max_dead_videos)
            if dead_streak >= self.max_dead_videos:
                log.info("连续 %d 个视频没有产生金币，结束「%s」",
                         dead_streak, self.name)
                return TaskResult.limited(
                    "连续无产出视频达到上限，任务未完成",
                    code="limit.incomplete",
                    videos=videos, dead_streak=dead_streak, claims=claims,
                    claim=claim_evidence)

            if (not claim_disabled and self.claim_every_videos
                    and videos % self.claim_every_videos == 0):
                task_progress(ctx, f"检查可领取奖励（第 {videos} 个视频后）")
                outcome = self._claim_if_any(ctx, view)
                if isinstance(outcome, TaskResult):
                    return outcome
                claim_evidence = outcome
                if outcome.get("outcome") == "claimed":
                    claims += 1
                    empty_claims = 0
                    log.info("已领取看视频奖励（第 %d 次）", claims)
                else:
                    empty_claims += 1
                    if empty_claims >= self.claim_max_empty:
                        claim_disabled = True
                        log.info("连续 %d 次没有可领奖励，本次不再检查面板",
                                 empty_claims)

            stats = {"videos": videos, "dead_streak": dead_streak,
                     "claims": claims}
            if self.max_videos and videos >= self.max_videos:
                log.info("达到调试上限 %d 个视频，结束", self.max_videos)
                return TaskResult.limited(
                    "达到调试视频数上限", code="limit.cap",
                    **{**stats, "claim": claim_evidence})
            if (self.max_minutes
                    and time.monotonic() - started_at >= self.max_minutes * 60):
                log.info("达到观看时长上限 %.0f 分钟，结束", self.max_minutes)
                return TaskResult.limited(
                    "达到观看时长上限", code="limit.cap",
                    **{**stats, "claim": claim_evidence})

            timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                         "  %.1fs 后切换到下一个视频")
            if not self._swipe_next(view):
                log.warning("上滑后未能回到首页信息流，结束")
                return TaskResult.blocked(
                    "上滑后未能回到首页信息流",
                    **{**stats, "claim": claim_evidence, "state": "feed_lost"})

    # ---------- 单个视频 ----------
    def _watch_one(self, view, videos: int) -> bool:
        """看一个视频：采样右上角金币累计值，返回是否产生金币。"""
        has_widget, value = view.watch_probe(view.capture())
        if not has_widget:
            log.warning("  右上角金币控件不存在，按无产出处理")
            return False
        if value is None:
            log.info("  未读到金币累计值，按 0 处理")
            value = 0
        log.info("  初始金币累计值: %d 金币", value)

        def probe():
            ok, current = view.watch_probe()
            if not ok:
                return Probe(stop="widget_missing")
            return Probe(angle=current)

        result = self.sampler.sample(value, probe)
        self._log_sample(result, videos)
        return result.productive

    def _log_sample(self, result, videos: int) -> None:
        if result.reason == "widget_missing":
            log.info("  右上角金币控件消失（广告/直播/详情页），切换到下一个视频")
        elif result.reason == "stalled":
            log.info("  两次采样金币累计值差 < %d，判定第 %d 个视频无产出",
                     self.epsilon, videos)
        elif result.reason == "timeout":
            log.info("  达到单视频最长观看 %.0fs，切换到下一个视频",
                     self.max_watch_per_video)
        elif result.reason == "no_ring":
            log.info("  读不到金币控件，按无产出处理")

    # ---------- 领取 ----------
    def _claim_if_any(self, ctx, view):
        """回赚钱任务面板看「连续看视频」卡片。

        返回状态字典（``outcome`` 为 claimed / pending_watch / not_found /
        unknown / unsupported / panel_not_opened 等），或用 ``TaskResult``
        直接终止任务。
        """
        earn = earn_view(ctx)
        if earn is None:
            log.warning("赚钱任务页面门面缺失，跳过本次领取检查")
            return {"outcome": "no_view"}
        if not view.open_panel_by_widget(self.enter_timeout):
            log.warning("未能打开赚钱任务面板，跳过本次领取检查")
            return {"outcome": "panel_not_opened"}

        lookup = earn.locate_row(
            config.WATCH_TASK_KEY, watch_row_state,
            max_swipes=self.scan_swipes, interval=self.scroll_interval)
        if lookup.state == "no_ocr":
            raise TaskFailedError(
                "缺少 OCR 依赖（rapidocr_onnxruntime），无法读取赚钱任务面板",
                evidence(state="no_ocr", pages=lookup.pages),
                code="failed.env")
        if lookup.state == "left":
            log.warning("读取看视频卡片时离开赚钱任务面板")
            return {"outcome": "left", "pages": lookup.pages}

        row = lookup.row
        info = {"outcome": lookup.state, "pages": lookup.pages}
        if row is not None:
            info.update(row_evidence(row, lookup.state, pages=lookup.pages))
            info["outcome"] = lookup.state

        if lookup.state == "not_found":
            log.info("赚钱任务面板里没有「连续看视频」卡片")
            self._back_to_feed(view)
            return info
        if lookup.state == "unknown":
            log.warning("无法确认看视频卡片状态（读不到按钮或行不完整）: %s", row)
            self._back_to_feed(view)
            return info
        if lookup.state == "unsupported":
            log.warning("看视频卡片按钮无法识别：%s（不点击）",
                        row.button_text if row else "")
            self._back_to_feed(view)
            return info
        if lookup.state in ("pending_watch", "done"):
            log.info("今日看视频奖励已领取（按钮「%s」），继续看视频",
                     row.button_text if row else "")
            self._back_to_feed(view)
            return info

        return self._claim_pending(view, earn, row, info)

    def _claim_pending(self, view, earn, row, info):
        """点「立即领取」→ 弹窗 → 「开心收下」→ 重开面板复核。"""
        log.info("点击「%s」的「%s」", row.title, row.button_text)
        earn.click_row(row)
        popup = earn.wait_watch_popup(self.enter_timeout)
        if popup:
            log.info("出现领取弹窗：%s", popup)
            earn.tap_popup_accept()
            if not earn.wait_watch_popup_gone(self.enter_timeout):
                log.warning("领取弹窗未关闭，按返回键兜底")
                earn.close_popup(self.enter_timeout)
        else:
            log.warning("点击「立即领取」后没有读到领取弹窗，重开面板复核行状态")

        # 实测关弹窗后按钮不会立刻刷新，必须退回首页重新打开面板才能读到
        # 「去看视频」，所以复核一律重开面板。
        verify_state, verify_row, extra = self._verify_claimed(view, earn)
        result_info = {**info, "popup": popup, **extra}
        if popup:
            result_info["outcome"] = "claimed"
            if verify_state not in ("pending_watch", "done", ""):
                log.warning("弹窗已确认领取，面板复核为 %s（刷新延迟，按已领取处理）",
                            verify_state)
            return result_info
        if verify_state in ("pending_watch", "done"):
            log.info("已领取看视频奖励（复核按钮「%s」）",
                     verify_row.button_text if verify_row else "")
            result_info["outcome"] = "claimed"
            return result_info

        log.warning("已点击「立即领取」但未确认奖励到账（复核：%s）",
                    verify_state or "unavailable")
        return TaskResult.failed(
            "已点击「立即领取」但未确认奖励到账",
            code="failed.side_effect_unconfirmed",
            **{**result_info, "state": "unconfirmed"})

    def _verify_claimed(self, view, earn):
        """退回首页并重开面板，复核卡片状态；返回 (state, row, extra)。"""
        if not self._back_to_feed(view):
            log.warning("领取后未能回到首页信息流")
            return "", None, {"panel_reopened": False}
        if not view.open_panel_by_widget(self.enter_timeout):
            log.warning("领取后未能重新打开赚钱任务面板")
            return "", None, {"panel_reopened": False}
        lookup = earn.locate_row(
            config.WATCH_TASK_KEY, watch_row_state,
            max_swipes=self.scan_swipes, interval=self.scroll_interval)
        extra = {"panel_reopened": True, "verify_state": lookup.state,
                 "verify_pages": lookup.pages}
        if lookup.row is not None:
            extra.update({
                "verify_title": lookup.row.title,
                "verify_button": lookup.row.button_text,
                "verify_description": lookup.row.description,
            })
        self._back_to_feed(view)
        return lookup.state, lookup.row, extra

    # ---------- 导航 ----------
    @staticmethod
    def _back_to_feed(view) -> bool:
        """关掉面板/浮层，回到首页信息流。"""
        try:
            return view.ensure_home_tab()
        except Exception:
            log.debug("返回首页信息流失败", exc_info=True)
            return False

    def _swipe_next(self, view) -> bool:
        """上滑下一个视频；广告/直播/详情页等打断后尝试恢复信息流。"""
        view.device.swipe_up()
        time.sleep(1.5)
        if view.is_visible():
            return True
        for _ in range(8):
            time.sleep(1.0)
            if view.is_visible():
                return True

        log.info("上滑后不在首页信息流，按返回键恢复")
        try:
            view.device.press_back()
        except Exception:
            log.debug("按返回键失败", exc_info=True)
        time.sleep(1.5)
        if view.is_visible():
            return True
        return self._back_to_feed(view) and view.is_visible()
