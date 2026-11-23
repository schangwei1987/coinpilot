# -*- coding: utf-8 -*-
"""小任务一：连续看视频。

开始条件（在起点页）：
    找到「连续看视频 * 天 ...」区块的操作按钮。
    若按钮是「领金币」，点击并通过弹窗的「继续赚钱」进入看视频页；
    若已被领空、按钮变成「去看视频」，直接点击进入。

结束条件（在看视频页）：
    连续 MAX_DEAD_VIDEOS 个视频都没有产生进度（不产生金币）。

单个视频的判定：
    每 SAMPLE_INTERVAL 秒测量一次左上角红包挂件外圈进度弧的角度；
    相邻两次角度差 < PROGRESS_EPSILON（默认 1°）即视为该视频无产出，上滑下一个；
    若当前视频页面根本没有进度条，直接记一次无产出并上滑。
"""
import logging
import time

from .. import config, timing
from ..modules import ModuleId
from ..sampler import FeedSampler, Probe
from .base import VideoTaskBase

log = logging.getLogger(__name__)


class WatchVideoTask(VideoTaskBase):
    name = "看视频任务"

    def __init__(self, max_videos: int = 0, sample_interval: float = None,
                 epsilon: float = None, max_dead: int = None,
                 max_watch_per_video: float = None,
                 like_prob: float = None, comment_prob: float = None,
                 favorite_prob: float = None, swipe_delay_min: float = None,
                 swipe_delay_max: float = None):
        """
        max_videos: 调试用，最多看多少个视频后结束（0 = 不限制，按结束条件退出）
        sample_interval: 进度采样间隔（秒）
        epsilon: 两次进度差小于该角度即判定无产出
        max_dead: 连续多少个无产出视频后结束任务
        max_watch_per_video: 单视频最长观看时间（安全阀）
        like_prob / comment_prob / favorite_prob: 每个视频执行互动的概率
        swipe_delay_min / swipe_delay_max: 切换下一个视频前的随机延时范围
        """
        self.max_videos = max_videos
        self.sample_interval = sample_interval or config.SAMPLE_INTERVAL
        self.epsilon = epsilon if epsilon is not None else config.PROGRESS_EPSILON
        self.max_dead = max_dead or config.MAX_DEAD_VIDEOS
        self.max_watch_per_video = max_watch_per_video or config.MAX_WATCH_PER_VIDEO
        self.like_prob = config.LIKE_PROBABILITY if like_prob is None else like_prob
        self.comment_prob = config.COMMENT_PROBABILITY if comment_prob is None else comment_prob
        self.favorite_prob = config.FAVORITE_PROBABILITY if favorite_prob is None else favorite_prob
        self.swipe_delay_min = config.SWIPE_DELAY_MIN if swipe_delay_min is None else swipe_delay_min
        self.swipe_delay_max = config.SWIPE_DELAY_MAX if swipe_delay_max is None else swipe_delay_max
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = self.swipe_delay_max, self.swipe_delay_min
        self.sampler = FeedSampler(
            interval=self.sample_interval,
            epsilon=self.epsilon,
            max_watch=self.max_watch_per_video,
        )

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        if ctx.nav.view(ModuleId.VIDEO_FEED).is_visible():
            return True
        if not ctx.center.is_task_center():
            return False
        if ctx.center.action_point() is not None:
            return True
        log.info("起点页未找到「连续看视频」操作按钮，跳过")
        return False

    def start(self, ctx) -> bool:
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if feed.is_visible() and feed.has_widget():
            return True

        if not feed.is_visible():
            if not ctx.center.enter_watch_task():
                return False

        if feed.has_widget():
            return True
        # 已经进入视频流，但红包挂件没渲染出来
        return self._recover_widget(ctx)

    def _recover_widget(self, ctx) -> bool:
        """刚进入看视频页、挂件没渲染时：重启应用 → 回起点 → 重新进入小任务。

        只在任务开始阶段使用。运行中某个视频没有进度条时不重启，
        按无产出处理直接切下一个（见 run()）。
        """
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        for attempt in range(1, config.RECOVER_ATTEMPTS + 1):
            log.warning("红包进度挂件不可见，重启应用后重新进入（第 %d/%d 次）",
                        attempt, config.RECOVER_ATTEMPTS)
            restarted = (ctx.nav.restart(ModuleId.TASK_CENTER)
                         if ctx.nav is not None else ctx.center.restart())
            if not restarted:
                continue
            if not ctx.center.enter_watch_task():
                continue
            if feed.wait_widget():
                log.info("红包挂件已恢复")
                return True
            log.warning("重启后仍未看到红包挂件")

        log.error("多次重启后红包挂件仍不可见")
        return False

    def run(self, ctx) -> None:
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        bounds = feed.ring_bounds()
        videos = 0
        dead_streak = 0

        while True:
            videos += 1
            log.info("▶ 第 %d 个视频（连续无产出 %d/%d）", videos, dead_streak, self.max_dead)

            # 等新视频加载完成，避免读到上一个视频的满格进度
            time.sleep(config.VIDEO_LOAD_WAIT)

            productive = False
            if not feed.has_widget():
                # 当前视频没有红包进度条：记一次无产出，直接切下一个
                log.warning("  当前页面无进度条，按无产出处理")
            else:
                # 随机互动（点赞/收藏/评论），评论会短暂打开面板
                self.interact(ctx)

                bounds = feed.ring_bounds() or bounds
                p0 = feed.progress(bounds)
                if p0 is None:
                    log.info("  未读到红包进度环，按 0 处理")
                    p0 = 0
                log.info("  初始进度: %d°", p0)

                def probe():
                    p1 = feed.progress(bounds)
                    if p1 is None:
                        # 挂件在但圆弧还没出现 → 按 0；挂件都没了 → 无进度条
                        return Probe(angle=None, ring_visible=feed.has_widget())
                    return Probe(angle=p1, ring_visible=True)

                result = self.sampler.sample(
                    p0, probe,
                    on_tick=lambda p1, delta, prev: self._log_tick(p1, delta, prev))
                productive = result.productive
                self._log_result(result)

            # ---- 结束条件：连续 N 个视频无产出 ----
            if productive:
                dead_streak = 0
            else:
                dead_streak += 1
                log.info("  该视频无产出，连续无产出 %d/%d", dead_streak, self.max_dead)

            if dead_streak >= self.max_dead:
                log.info("连续 %d 个视频无法产生金币，结束「%s」", self.max_dead, self.name)
                return

            if self.max_videos and videos >= self.max_videos:
                log.info("达到调试上限 %d 个视频，结束", self.max_videos)
                return

            timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                         "  %.1fs 后切换到下一个视频")

            if not self._swipe_next(ctx):
                log.warning("滑动后未回到看视频页，尝试重新进入任务")
                if not ctx.center.enter_watch_task():
                    log.warning("重新进入失败，结束「%s」", self.name)
                    return

    # ---------- 工具 ----------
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
            log.warning("  进度条消失，按无产出处理")
        elif result.reason == "stalled":
            log.info("  两次采样进度差小于 %.0f°，判定当前视频无产出",
                     self.epsilon)

    def _swipe_next(self, ctx) -> bool:
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        ctx.device.swipe_up()
        time.sleep(1.5)
        if feed.is_visible():
            return True

        # 转场、广告、无线抖动都可能让页面短暂识别不到，先多等一会儿
        for _ in range(14):
            time.sleep(1.0)
            if feed.is_visible():
                return True

        if ctx.nav is None:
            log.warning("没有 Navigator，无法自动恢复视频流")
            return False

        # 弹了其他页面/广告：按模块策略退出回视频流；已经回到任务中心则直接失败，
        # 由上层重新进入看视频任务（退出流程不负责「进入任务」）。
        log.info("看视频页暂时不可见，按模块策略恢复")
        ctx.nav.leave(ModuleId.VIDEO_FEED, timeout=5.0)
        if feed.is_visible():
            return True
        log.warning("滑动后在首页内未识别到视频页")
        return False
