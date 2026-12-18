# -*- coding: utf-8 -*-
"""小任务：连续刷广告得金币（新形态，与「刷广告视频赚金币」是两个独立任务）。

开始条件（任务中心「日常任务」）：
    行标题「连续刷广告得金币」、右侧按钮「领金币」存在；
    点击进入 PhotoDetailActivity 的 commercial_neo 奖励视频页。

单条广告流程：
    底部倒计时「观看 23 秒后 可得 19 金币」→ 出现「恭喜～金币已到手」→
    提示「继续上滑得更多金币」→ 上滑进入下一条。

退出：
    左上角 video_close_icon 会弹「别走！上滑1个」挽留框，
    点其 close_view 连广告页一起退出回任务中心。
    领取 toast 期间顶栏会消失约 2 秒，所以关闭前先等关闭按钮恢复。
"""
import logging
import time

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)


class WatchContinuousAdTask(BaseTask):
    name = "连续刷广告得金币"

    def __init__(self, max_videos: int = 0,
                 swipe_delay_min: float = None,
                 swipe_delay_max: float = None):
        """
        max_videos: 调试用，最多看多少条广告后结束（0 = 按结束条件）
        swipe_delay_min / swipe_delay_max: 上滑下一条前的随机延时
        """
        self.max_videos = max_videos
        self.swipe_delay_min = (config.SWIPE_DELAY_MIN if swipe_delay_min is None
                                else swipe_delay_min)
        self.swipe_delay_max = (config.SWIPE_DELAY_MAX if swipe_delay_max is None
                                else swipe_delay_max)
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = (
                self.swipe_delay_max, self.swipe_delay_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)
        if page.form() == "feed":
            return True
        if not ctx.center.is_task_center():
            return False
        if ctx.center.find_task_row(
                "watch-continuous-ad", clear_popups=False) is not None:
            return True
        log.info("任务中心未找到「%s」入口，跳过", config.CONTINUOUS_AD_TASK_TITLE)
        return False

    def is_done(self, ctx) -> bool | None:
        """任务中心行进度达到 X/Y 时视为今天已完成。"""
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.daily_task_progress(
            config.CONTINUOUS_AD_TASK_TITLE)
        if progress is None:
            return None
        return progress[0] >= progress[1]

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)
        if page.form() == "feed":
            return True
        entry = require_task_entry(
            ctx, "watch-continuous-ad", config.CONTINUOUS_AD_TASK_TITLE)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)

        if timing.wait_until(lambda: page.form() == "feed",
                             config.AD_VIDEO_ENTER_TIMEOUT, interval=0.5,
                             desc="进入连续刷广告页"):
            log.info("已进入连续刷广告页")
            return True
        log.warning("点击后未进入连续刷广告页")
        return False

    def run(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)
        videos = 0
        failures = 0

        while True:
            if not page.feed_state().in_activity:
                log.info("已不在广告视频页，结束「%s」", self.name)
                return TaskResult.blocked("已不在广告视频页", videos=videos)

            videos += 1
            task_progress(ctx, f"第 {videos} 条广告")
            log.info("▶ 第 %d 条广告（连续未完成 %d/%d）",
                     videos, failures, config.AD_VIDEO_FEED_MAX_FAILURES)

            status = self._watch_one(page)
            if status == "left":
                log.info("已离开广告视频页，结束「%s」", self.name)
                return TaskResult.blocked("已离开广告视频页", videos=videos)
            if status == "finished":
                log.info("页面提示今日任务已结束")
                return TaskResult.done("页面提示今日任务已结束",
                                       videos=videos)
            if status == "claimed":
                failures = 0
            else:
                failures += 1
                log.warning("  本条未确认领取（连续 %d/%d）",
                            failures, config.AD_VIDEO_FEED_MAX_FAILURES)
                if failures >= config.AD_VIDEO_FEED_MAX_FAILURES:
                    log.info("连续 %d 条广告未完成，结束「%s」", failures, self.name)
                    return TaskResult.blocked(
                        "连续广告未确认领取", failures=failures,
                        videos=videos)

            if self.max_videos and videos >= self.max_videos:
                log.info("达到调试上限 %d 条广告，结束", self.max_videos)
                return TaskResult.limited("达到调试上限", videos=videos)
            if videos >= config.AD_VIDEO_FEED_SAFETY_MAX:
                log.info("达到单次运行上限 %d 条，结束",
                         config.AD_VIDEO_FEED_SAFETY_MAX)
                return TaskResult.limited("达到单次运行上限",
                                          videos=videos)

            if not self._next_ad(ctx, page):
                log.info("没有下一条广告，结束「%s」", self.name)
                return TaskResult.done("没有下一条广告", videos=videos)

    def finish(self, ctx) -> None:
        try:
            if ctx.nav.view(ModuleId.AD_VIDEO_FEED).in_activity():
                log.info("收尾：按模块策略退出连续刷广告页")
                if ctx.nav is not None:
                    if not ctx.nav.leave(ModuleId.TASK_CENTER):
                        log.info("未能自动退出广告视频页，交给通用导航")
                else:
                    log.info("没有 Navigator，交给通用导航")
        finally:
            super().finish(ctx)

    # ---------- 单条广告 ----------
    def _watch_one(self, page) -> str:
        """等当前这条广告看完（出现「金币已到手」或「继续上滑」）。"""
        last = [None]

        def step():
            st = page.feed_state()
            # 领取 toast 的瞬时锚点缺失不算离开；只有 Activity 变了才退出
            if not st.in_activity:
                return "left"
            if st.finished:
                return "finished"
            if st.claimed or st.can_continue:
                log.info("  本条广告已完成")
                return "claimed"
            if st.seconds is not None and st.seconds != last[0]:
                log.info("  还剩 %ds（可得 %s 金币）", st.seconds,
                         st.coins if st.coins is not None else "?")
                last[0] = st.seconds
            return None

        status = timing.poll(step, config.AD_VIDEO_FEED_MAX_WATCH,
                             interval=config.AD_VIDEO_FEED_SAMPLE_INTERVAL,
                             desc="等待本条广告完成")
        if status is None:
            log.warning("  等待 %.0fs 仍未确认领取", config.AD_VIDEO_FEED_MAX_WATCH)
            return "timeout"
        return status

    def _wait_settled(self, page) -> bool:
        """等领取 toast 结束、页面恢复出「继续上滑」或新倒计时。

        toast 期间直接上滑会被动画吞掉，所以先等页面稳定。
        """
        def step():
            st = page.feed_state()
            if not st.in_activity:
                return False
            if st.can_continue or st.seconds is not None:
                return True
            return None

        return bool(timing.poll(step, config.AD_VIDEO_FEED_CLOSE_WAIT,
                                interval=0.5, desc="等待广告页稳定"))

    def _next_ad(self, ctx, page) -> bool:
        if not self._wait_settled(page):
            return False
        timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                     "  %.1fs 后上滑看下一条")
        ctx.device.swipe_up()
        time.sleep(2.0)

        def step():
            st = page.feed_state()
            if not st.in_activity or st.finished:
                return False
            if st.seconds is not None:
                log.info("  下一条广告开始：%ds，可得 %s 金币", st.seconds,
                         st.coins if st.coins is not None else "?")
                return True
            return None

        result = timing.poll(step, config.AD_VIDEO_FEED_NEXT_TIMEOUT,
                             interval=1.0, desc="等待下一条广告")
        if result is None:
            log.warning("  上滑后未出现新广告倒计时")
        return bool(result)
