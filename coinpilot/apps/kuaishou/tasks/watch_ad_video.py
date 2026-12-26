# -*- coding: utf-8 -*-
"""小任务：刷广告视频赚金币（旧 X/50 形态）。

开始条件（任务中心「日常任务」）：
    「刷广告视频赚金币」行右侧的「领福利」按钮存在；点击进入
    PhotoDetailActivity 广告视频流（左上角进度环 + X/Y 计数）。

注意：它与「连续刷广告得金币」是**两个独立任务**，入口文案不同：
    刷广告视频赚金币：标题「刷广告视频赚金币」+ 按钮「领福利」→ 本任务
    连续刷广告得金币：标题「连续刷广告得金币」+ 按钮「领金币」→
                      tasks/watch_continuous_ad.py

进度判定：
    左上角 icon_container 是进度环，award_shopping_count_text_view 显示
    「已完成/总数」（如 3/50）。每 AD_VIDEO_SAMPLE_INTERVAL 秒测一次圆弧角度，
    相邻两次差值小于阈值（默认 1°）→ 当前广告视频无进度 → 上滑下一个；
    当前视频页面没有进度条时，同样记一次无进度并上滑。

结束条件：
    进度计数达到总数（如 50/50，完成任务），或连续多个视频无进度。

随机互动：
    与看视频任务共用 VideoInteractor（点赞 / 收藏 / 评论），三者独立随机。
"""
import logging
import time

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from ....sampler import FeedSampler, Probe
from ....tasks.base import TaskResult, task_progress
from .base import VideoTaskBase, require_task_entry

log = logging.getLogger(__name__)


class WatchAdVideoTask(VideoTaskBase):
    name = "刷广告视频赚金币"

    def __init__(self, max_videos: int = 0, sample_interval: float = None,
                 epsilon: float = None, max_dead: int = None,
                 max_watch_per_video: float = None,
                 like_prob: float = None, comment_prob: float = None,
                 favorite_prob: float = None,
                 swipe_delay_min: float = None, swipe_delay_max: float = None):
        """
        max_videos: 调试用，最多看多少个广告视频后结束（0 = 按结束条件）
        sample_interval: 进度采样间隔（秒）
        epsilon: 两次进度差小于该角度即判定看完
        max_dead: 连续多少个无进度视频后结束
        max_watch_per_video: 单视频最长观看时间（安全阀）
        like_prob / comment_prob / favorite_prob: 每个视频执行互动的概率
        swipe_delay_min / swipe_delay_max: 切换视频前的随机延时
        """
        self.max_videos = max_videos
        self.sample_interval = (config.AD_VIDEO_SAMPLE_INTERVAL if sample_interval is None
                                else sample_interval)
        self.epsilon = (config.AD_VIDEO_PROGRESS_EPSILON if epsilon is None
                        else epsilon)
        self.max_dead = config.AD_VIDEO_MAX_DEAD if max_dead is None else max_dead
        self.max_watch_per_video = (config.AD_VIDEO_MAX_WATCH if max_watch_per_video is None
                                    else max_watch_per_video)
        self.like_prob = config.LIKE_PROBABILITY if like_prob is None else like_prob
        self.comment_prob = config.COMMENT_PROBABILITY if comment_prob is None else comment_prob
        self.favorite_prob = config.FAVORITE_PROBABILITY if favorite_prob is None else favorite_prob
        self.swipe_delay_min = config.SWIPE_DELAY_MIN if swipe_delay_min is None else swipe_delay_min
        self.swipe_delay_max = config.SWIPE_DELAY_MAX if swipe_delay_max is None else swipe_delay_max
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = (
                self.swipe_delay_max, self.swipe_delay_min)
        self.sampler = FeedSampler(
            interval=self.sample_interval,
            epsilon=self.epsilon,
            max_watch=self.max_watch_per_video,
        )

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)
        if page.form() == "legacy":
            return True
        if not ctx.center.is_task_center():
            return False
        # 任务中心列表懒加载，入口可能不在当前屏；交给 start() 回顶逐屏
        # 查找，确实找不到再按「未找到任务入口」处理。
        return True

    def is_done(self, ctx) -> bool | None:
        """任务中心行进度达到 X/Y 时视为今天已完成。"""
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.daily_task_progress(config.AD_VIDEO_TASK_TITLE)
        if progress is None:
            return None
        return progress[0] >= progress[1]

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)
        if page.form() == "legacy":
            return True
        entry = require_task_entry(
            ctx, "watch-ad-video", config.AD_VIDEO_TASK_TITLE,
            scrolls=config.AD_VIDEO_ENTRY_SCROLLS)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)
        if timing.wait_until(lambda: page.form() == "legacy",
                             config.AD_VIDEO_ENTER_TIMEOUT, interval=0.5,
                             desc="进入旧版广告视频页"):
            log.info("已进入广告视频页")
            return True
        log.warning("点击后未进入旧版广告视频页")
        return False

    def run(self, ctx) -> TaskResult:
        if ctx.nav.view(ModuleId.AD_VIDEO_FEED).form() != "legacy":
            log.warning("当前不是旧版广告视频页，结束「%s」", self.name)
            return TaskResult.blocked("当前不是旧版广告视频页")
        return self._run_legacy(ctx)

    def _run_legacy(self, ctx):
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)

        videos = 0
        dead_streak = 0

        _, done, total = page.state()
        log.info("广告视频进度: %s", f"{done}/{total}" if done is not None else "未知")
        if self._finished(done, total):
            log.info("已达到总数 %d/%d，任务已完成", done, total)
            return TaskResult.done("已达到总数", done=done, total=total)

        while True:
            videos += 1
            task_progress(ctx, f"第 {videos} 个广告视频")
            log.info("▶ 第 %d 个广告视频（连续无进度 %d/%d）",
                     videos, dead_streak, self.max_dead)

            # 等新视频加载，避免读到上一个视频的满格进度
            time.sleep(config.VIDEO_LOAD_WAIT)

            productive = False
            bounds, done, total = page.state()
            if self._finished(done, total):
                log.info("已达到总数 %d/%d，任务已完成", done, total)
                return TaskResult.done("已达到总数", done=done, total=total)
            if bounds is None:
                if not page.in_activity():
                    log.warning("已离开广告视频页，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "已离开广告视频页", videos=videos,
                        dead_streak=dead_streak)
                # 当前视频没有进度条：记一次无进度，直接刷下一个
                log.warning("  当前页面无进度条，按无进度处理")
            else:
                self.interact(ctx)
                if done is not None:
                    log.info("  当前进度: %d/%d", done, total)

                p0 = page.progress(bounds)
                if p0 is None:
                    log.info("  未读到进度环，按 0 处理")
                    p0 = 0
                log.info("  初始进度: %d°", p0)

                latest = {"bounds": bounds, "done": done, "total": total}

                def probe():
                    b, d, t = page.state()
                    latest.update(bounds=b, done=d, total=t)
                    if self._finished(d, t):
                        return Probe(stop="finished")
                    if b is None:
                        if not page.in_activity():
                            return Probe(ring_visible=False, stop="left_page")
                        return Probe(angle=None, ring_visible=False)
                    return Probe(angle=page.progress(b), ring_visible=True)

                result = self.sampler.sample(
                    p0, probe,
                    on_tick=lambda p1, delta, prev: self._log_tick(p1, delta, prev))
                productive = result.productive
                done, total = latest["done"], latest["total"]

                if result.reason == "finished":
                    log.info("已达到总数 %d/%d，任务已完成", done, total)
                    return TaskResult.done("已达到总数", done=done,
                                           total=total)
                if result.reason == "left_page":
                    log.warning("  已离开广告视频页，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "已离开广告视频页", videos=videos,
                        dead_streak=dead_streak)
                self._log_result(result)

            if self.max_videos and videos >= self.max_videos:
                log.info("达到调试上限 %d 个广告视频，结束", self.max_videos)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", videos=videos)

            if productive:
                dead_streak = 0
            else:
                dead_streak += 1
                log.info("  该视频无进度，连续无进度 %d/%d", dead_streak, self.max_dead)
                if dead_streak >= self.max_dead:
                    log.info("连续 %d 个广告视频无进度，结束「%s」",
                             self.max_dead, self.name)
                    return TaskResult.limited(
                        "连续广告视频无进度，未达完成条件",
                        code="limit.incomplete", videos=videos,
                        dead_streak=dead_streak)

            timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                         "  %.1fs 后刷下一个")

            if not self._swipe_next(ctx):
                log.info("滑动后不在广告视频页，任务结束「%s」", self.name)
                return TaskResult.blocked(
                    "滑动后不在广告视频页", videos=videos,
                    dead_streak=dead_streak)

    # ---------- 工具 ----------
    @staticmethod
    def _finished(done, total) -> bool:
        return done is not None and total is not None and total > 0 and done >= total

    @staticmethod
    def _log_tick(p1: int, delta: int, p0: int) -> None:
        log.info("  进度: %d° (Δ%+d°)", p1, delta)
        if delta < -90:
            log.info("  进度重置 %d° → %d°，重新计时", p0, p1)

    def _log_result(self, result) -> None:
        if result.reason == "timeout":
            log.info("  达到单视频最长观看时间 %.0fs，切换下一个",
                     self.max_watch_per_video)
        elif result.reason == "no_ring":
            log.warning("  进度条消失，按无进度处理")
        elif result.reason == "stalled":
            log.info("  两次采样进度差小于 %.0f°，刷下一个", self.epsilon)

    def _swipe_next(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.AD_VIDEO_FEED)
        ctx.device.swipe_up()

        time.sleep(1.5)
        if page.is_visible():
            return True
        for _ in range(10):
            time.sleep(1.0)
            if page.is_visible():
                return True
            if not page.in_activity():
                return False
        return False
