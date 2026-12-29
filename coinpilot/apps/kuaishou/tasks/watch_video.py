# -*- coding: utf-8 -*-
"""小任务一：连续看视频。

开始条件（任意有底部导航的页面）：
    直接点击底部「首页」标签进入视频流，不再经过任务中心的
    「领金币 / 去看视频」入口，减少进入步骤。

结束条件（在看视频页）：
    连续 MAX_DEAD_VIDEOS 个视频都没有产生进度（不产生金币）。

单个视频的判定：
    每 SAMPLE_INTERVAL 秒测量一次左上角红包挂件外圈进度弧的角度；
    相邻两次角度差 < PROGRESS_EPSILON（默认 1°）即视为该视频无产出，上滑下一个；
    若当前视频页面根本没有进度条，直接记一次无产出并上滑。
"""
import logging
import time

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from ....sampler import FeedSampler, Probe
from ....tasks.base import TaskResult, task_progress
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
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if feed.is_visible():
            return True
        if feed.home_tab_bounds() is not None:
            return True
        log.info("未找到视频流或底部「首页」标签，跳过")
        return False

    def start(self, ctx) -> bool:
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if not feed.is_visible() and not feed.enter_from_home_tab():
            return False
        if feed.has_widget():
            return True
        # 已经进入视频流但红包挂件没渲染：返回 False，由框架按 BLOCKED
        # 策略重启应用并重新进入，不再在任务内自建重启循环。
        log.warning("红包进度挂件不可见，交由框架重启重进")
        return False

    def run(self, ctx) -> TaskResult:
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        bounds = feed.ring_bounds()
        videos = 0
        dead_streak = 0
        no_widget_streak = 0

        while True:
            videos += 1
            task_progress(ctx, f"第 {videos} 个视频")
            log.info("▶ 第 %d 个视频（连续无产出 %d/%d）", videos, dead_streak, self.max_dead)

            # 等新视频加载完成，避免读到上一个视频的满格进度
            time.sleep(config.VIDEO_LOAD_WAIT)

            productive = False
            if not feed.has_widget():
                # 当前视频没有红包进度条：记一次无产出，直接切下一个
                no_widget_streak += 1
                log.warning("  当前页面无进度条，按无产出处理（连续 %d/%d）",
                            no_widget_streak, self.max_dead)
            else:
                no_widget_streak = 0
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
                no_widget_streak = 0
            else:
                dead_streak += 1
                log.info("  该视频无产出，连续无产出 %d/%d", dead_streak, self.max_dead)

            if dead_streak >= self.max_dead:
                if no_widget_streak >= self.max_dead:
                    # 连续多个视频都看不到红包挂件，更像页面异常而不是正常的
                    # “视频无产出”，不能按任务自然完成处理。
                    log.warning("连续 %d 个视频都没有红包进度挂件，按页面异常结束",
                                no_widget_streak)
                    return TaskResult.blocked(
                        "连续无产出视频且红包进度挂件缺失",
                        dead_streak=dead_streak, videos=videos,
                        no_widget_streak=no_widget_streak)
                log.info("连续 %d 个视频无法产生金币，结束「%s」", self.max_dead, self.name)
                return TaskResult.limited(
                    "连续无产出视频达到上限，未达完成条件",
                    code="limit.incomplete",
                    dead_streak=dead_streak, videos=videos)

            if self.max_videos and videos >= self.max_videos:
                log.info("达到调试上限 %d 个视频，结束", self.max_videos)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap",
                                          videos=videos)

            timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                         "  %.1fs 后切换到下一个视频")

            if not self._swipe_next(ctx):
                log.warning("滑动后未回到看视频页，尝试点击底部「首页」重新进入")
                if not feed.enter_from_home_tab():
                    log.warning("重新进入失败，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "滑动后未能回到看视频页",
                        videos=videos, dead_streak=dead_streak)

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
        # 上滑与恢复逻辑收敛在 VideoFeedView（打卡视频子任务也共用）。
        return ctx.nav.view(ModuleId.VIDEO_FEED).swipe_next()
