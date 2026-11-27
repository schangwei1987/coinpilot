# -*- coding: utf-8 -*-
"""小任务：看短剧领金币。

开始条件（任务中心）：
    日常任务行「看短剧领金币」+ 右侧「去领取」存在；点击进入短剧频道。
    进入后如果出现「观看完整短剧，继续领金币」，点击它继续进入/切集。

单集判定（短剧频道）：
    左上角「看短剧」控件外圈有一条黄色进度弧，代表**当前剧集**的播放进度，
    约 60~70 秒填满，切集后归零。每 ``sample_interval``（默认 5s）测一次
    圆弧角度：

    - Δ 大于阈值（默认 1°）→ 正在播放，继续看；
    - Δ 小于阈值 → 当前集无进展（暂停/播完）→ 上滑下一集；
    - Δ < -90° → 进度重置（已自动切集），按现有采样器逻辑重新计时；
    - 单集超过 ``max_watch_per_episode`` → 安全阀，切下一集。

    页面上没有「看短剧」控件时，可能是广告或非短剧内容 → 直接上滑。

结束条件：
    1. 累计观看时长达到 ``max_minutes``（默认 150 分钟，0 = 不限）；
    2. 连续 ``max_dead``（默认 5）次没有出现「看短剧」控件；
    3. 调试参数 ``max_episodes`` > 0 时，达到集数上限。
"""
import logging
import time

from .. import config, timing
from ..modules import ModuleId
from ..sampler import FeedSampler, Probe
from .base import BaseTask

log = logging.getLogger(__name__)


class WatchShortDramaTask(BaseTask):
    name = "看短剧领金币"

    def __init__(self, max_minutes: float = None, max_episodes: int = 0,
                 sample_interval: float = None, epsilon: float = None,
                 max_dead: int = None,
                 max_watch_per_episode: float = None,
                 swipe_delay_min: float = None,
                 swipe_delay_max: float = None):
        """
        max_minutes: 累计观看多少分钟后结束（0 = 不限）
        max_episodes: 调试用，最多看多少集后结束（0 = 按结束条件）
        sample_interval: 进度环采样间隔（秒）
        epsilon: 两次进度差小于该角度即判定当前集无进展
        max_dead: 连续多少次没有「看短剧」控件后结束
        max_watch_per_episode: 单集最长观看时间（安全阀，秒）
        swipe_delay_min / swipe_delay_max: 上滑下一集前的随机延时
        """
        self.max_minutes = (config.SHORT_DRAMA_MAX_MINUTES
                            if max_minutes is None else max_minutes)
        self.max_episodes = max_episodes
        self.sample_interval = (config.SHORT_DRAMA_SAMPLE_INTERVAL
                                if sample_interval is None else sample_interval)
        self.epsilon = (config.SHORT_DRAMA_PROGRESS_EPSILON
                        if epsilon is None else epsilon)
        self.max_dead = (config.SHORT_DRAMA_MAX_DEAD
                         if max_dead is None else max_dead)
        self.max_watch_per_episode = (
            config.SHORT_DRAMA_MAX_WATCH_PER_EPISODE
            if max_watch_per_episode is None else max_watch_per_episode)
        self.swipe_delay_min = (config.SWIPE_DELAY_MIN
                                if swipe_delay_min is None else swipe_delay_min)
        self.swipe_delay_max = (config.SWIPE_DELAY_MAX
                                if swipe_delay_max is None else swipe_delay_max)
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = (
                self.swipe_delay_max, self.swipe_delay_min)

        self.sampler = FeedSampler(
            interval=self.sample_interval,
            epsilon=self.epsilon,
            max_watch=self.max_watch_per_episode,
        )

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.is_visible():
            return True
        if not ctx.center.is_task_center():
            return False
        if ctx.center.find_daily_task_action(config.SHORT_DRAMA_TASK_TITLE,
                                             config.SHORT_DRAMA_CLAIM_TEXT):
            return True
        log.info("任务中心未找到「%s」入口，跳过", config.SHORT_DRAMA_TASK_TITLE)
        return False

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.is_visible():
            return True
        if not ctx.center.ensure():
            return False

        bounds = ctx.center.find_daily_task_action(
            config.SHORT_DRAMA_TASK_TITLE, config.SHORT_DRAMA_CLAIM_TEXT)
        if bounds is None:
            log.info("未找到「%s」的「%s」按钮",
                     config.SHORT_DRAMA_TASK_TITLE,
                     config.SHORT_DRAMA_CLAIM_TEXT)
            return False

        log.info("点击「%s」的「%s」@ %s", config.SHORT_DRAMA_TASK_TITLE,
                 config.SHORT_DRAMA_CLAIM_TEXT, bounds)
        ctx.device.click_bounds(bounds)

        if self._wait_ready(page, config.SHORT_DRAMA_ENTER_TIMEOUT):
            log.info("已进入短剧频道")
            return True

        # 点击可能先落到广告/非短剧内容（没有「看短剧」控件）。只要已经
        # 离开任务中心，就交给 run() 按「无控件 → 上滑下一条」处理。
        if not ctx.center.is_task_center():
            log.warning("未识别到短剧控件，但已离开任务中心（可能是广告页），"
                        "交由任务主循环处理")
            return True
        log.warning("点击后仍在任务中心，未进入短剧频道")
        return False

    def run(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        bounds = page.bounds()
        watched = 0.0
        episodes = 0
        dead_streak = 0
        limit = self.max_minutes * 60.0 if self.max_minutes else 0.0

        while True:
            if limit and watched >= limit:
                log.info("累计观看 %.1f 分钟，达到 %.1f 分钟上限，结束「%s」",
                         watched / 60.0, self.max_minutes, self.name)
                return
            if self.max_episodes and episodes >= self.max_episodes:
                log.info("达到调试上限 %d 集，结束「%s」", self.max_episodes,
                         self.name)
                return

            started = time.monotonic()

            # ---- 没有「看短剧」控件：大概率是广告，滑到下一个 ----
            if not page.is_visible():
                dead_streak += 1
                log.warning("  未出现「看短剧」控件（可能是广告），"
                            "上滑下一条（连续 %d/%d）", dead_streak,
                            self.max_dead)
                if dead_streak >= self.max_dead:
                    log.info("连续 %d 次没有短剧控件，结束「%s」",
                             self.max_dead, self.name)
                    return
                self._go_next(ctx, page)
                continue

            dead_streak = 0
            episodes += 1
            log.info("▶ 第 %d 集（已观看 %.1f 分钟）", episodes, watched / 60.0)

            # 等播放器加载，避免读到上一集的残留进度
            time.sleep(config.SHORT_DRAMA_VIDEO_LOAD_WAIT)
            if not page.is_visible():
                dead_streak += 1
                log.warning("  切换后「看短剧」控件消失（可能是广告），上滑下一条")
                if dead_streak >= self.max_dead:
                    return
                self._go_next(ctx, page)
                continue

            bounds = page.bounds() or bounds
            p0 = page.progress(bounds)
            if p0 is None:
                log.info("  未读到进度弧，按 0 处理")
                p0 = 0
            log.info("  初始进度: %d°", p0)

            def probe():
                if (limit and
                        watched + (time.monotonic() - started) >= limit):
                    return Probe(stop="watched")
                p1 = page.progress(bounds)
                return Probe(angle=p1, ring_visible=page.is_visible())

            result = self.sampler.sample(p0, probe,
                                         on_tick=self._log_tick)
            watched += time.monotonic() - started
            self._log_result(result)

            if result.reason == "watched":
                log.info("累计观看 %.1f 分钟，达到 %.1f 分钟上限，结束「%s」",
                         watched / 60.0, self.max_minutes, self.name)
                return

            if result.reason == "no_ring":
                dead_streak += 1
                log.warning("  当前屏没有「看短剧」控件（连续 %d/%d）",
                            dead_streak, self.max_dead)
                if dead_streak >= self.max_dead:
                    log.info("连续 %d 次没有短剧控件，结束「%s」",
                             self.max_dead, self.name)
                    return

            self._go_next(ctx, page)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page is not None and page.is_visible():
            log.info("收尾：按模块策略退出短剧页")
        super().finish(ctx)

    # ---------- 单集 ----------
    def _wait_ready(self, page, timeout: float) -> bool:
        """等待短剧页出现；若先出现「观看完整短剧」按钮则点击它。"""

        def step():
            if page.is_visible():
                return "widget"
            if page.has_cta():
                return "cta"
            return None

        result = timing.poll(step, timeout, interval=0.5,
                             desc="进入短剧频道")
        if result == "cta":
            page.tap_cta()
            return timing.wait_until(page.is_visible,
                                     config.SHORT_DRAMA_ENTER_TIMEOUT,
                                     interval=0.5, desc="等待短剧页")
        return result == "widget"

    def _go_next(self, ctx, page) -> bool:
        """切到下一集：优先点「观看完整短剧」，否则上滑。"""
        if page.has_cta() and page.tap_cta():
            if timing.wait_until(page.is_visible,
                                 config.SHORT_DRAMA_NEXT_TIMEOUT,
                                 interval=0.5, desc="等待下一集"):
                return True
            log.info("  点击「%s」后未出现新一集，改用上滑",
                     config.SHORT_DRAMA_CTA_HINT)

        timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                     "  %.1fs 后上滑下一集")
        ctx.device.swipe_up()
        time.sleep(1.5)
        if timing.wait_until(page.is_visible, 5.0, interval=0.5,
                             desc="等待下一集"):
            return True
        log.info("  下一屏没有出现「看短剧」控件")
        return False

    # ---------- 日志 ----------
    @staticmethod
    def _log_tick(p1: int, delta: int, p0: int) -> None:
        log.info("  进度: %d° (Δ%+d°)", p1, delta)
        if delta < -90:
            log.info("  进度重置 %d° → %d°，已切到下一集", p0, p1)

    def _log_result(self, result) -> None:
        if result.reason == "timeout":
            log.info("  达到单集最长观看时间 %.0fs，切换下一集",
                     self.max_watch_per_episode)
        elif result.reason == "no_ring":
            log.warning("  进度控件消失")
        elif result.reason == "stalled":
            log.info("  两次采样进度差小于 %.0f°，判定当前集暂停/播完，切换下一集",
                     self.epsilon)
