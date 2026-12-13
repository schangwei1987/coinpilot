# -*- coding: utf-8 -*-
"""河马剧场「看剧任务」：首页/播放页看剧，监测金币控件环形动画。

实测金币控件外圈的黄色圆弧是一段**快速填充/重置**的动画（视觉上像在转圈），
不是从 12 点线性增长的长期进度条。金币在正常观看时持续到账，圆弧一直在动；
暂停/广告/风控拦截时圆弧停在原地。因此本任务不做“首尾角度差”，而是在
30~45 秒窗口内多次采样，看环角度是否发生变化：

- 环角度最大-最小 >= epsilon → 本集有产出；
- 连续 5 个剧集环角度都不变 → 记录异常并结束；
- 金币控件丢失 → 上滑下一集；连续 5 次丢失 → 记录异常并结束。

不点击金币控件、不领奖、不点广告。
"""
from __future__ import annotations

import logging
import random
import time

from .. import spec as config
from ..modules.ids import ModuleId
from .... import timing
from ....tasks.base import BaseTask, task_progress

log = logging.getLogger(__name__)


class WatchDramaTask(BaseTask):
    """默认首页看剧：只上滑和测量金币控件，异常即停。"""

    name = "看剧任务"

    def __init__(self,
                 min_watch_seconds: float = config.WATCH_MIN_SECONDS,
                 max_watch_seconds: float = config.WATCH_MAX_SECONDS,
                 sample_interval_min: float = config.SAMPLE_INTERVAL_MIN,
                 sample_interval_max: float = config.SAMPLE_INTERVAL_MAX,
                 min_samples: int = config.MIN_SAMPLES,
                 max_samples: int = config.MAX_SAMPLES,
                 max_dead_videos: int = config.MAX_DEAD_VIDEOS,
                 max_missing_videos: int = config.MAX_MISSING_VIDEOS,
                 epsilon: float = config.PROGRESS_EPSILON,
                 max_episodes: int = config.MAX_EPISODES,
                 max_minutes: float = config.MAX_MINUTES,
                 post_swipe_min: float = config.POST_SWIPE_MIN,
                 post_swipe_max: float = config.POST_SWIPE_MAX,
                 outside_wait: float = config.OUTSIDE_WAIT,
                 settle_seconds: float = config.P0_SETTLE_SECONDS):
        if min_watch_seconds < 0 or max_watch_seconds < min_watch_seconds:
            raise ValueError("观看时长需满足 0 <= min <= max")
        if (sample_interval_min < 0
                or sample_interval_max < sample_interval_min):
            raise ValueError("采样间隔需满足 0 <= min <= max")
        if min_samples < 2 or max_samples < min_samples:
            raise ValueError("采样数需满足 2 <= min_samples <= max_samples")
        if max_dead_videos < 1 or max_missing_videos < 1:
            raise ValueError("max_dead_videos / max_missing_videos 必须 >= 1")
        if epsilon < 0:
            raise ValueError("epsilon 不能为负数")
        if max_episodes < 0 or max_minutes < 0:
            raise ValueError("max_episodes / max_minutes 不能为负数")
        if settle_seconds < 0:
            raise ValueError("settle_seconds 不能为负数")

        self.min_watch_seconds = min_watch_seconds
        self.max_watch_seconds = max_watch_seconds
        self.sample_interval_min = sample_interval_min
        self.sample_interval_max = sample_interval_max
        self.min_samples = min_samples
        self.max_samples = max_samples
        self.max_dead_videos = max_dead_videos
        self.max_missing_videos = max_missing_videos
        self.epsilon = epsilon
        self.max_episodes = max_episodes
        self.max_minutes = max_minutes
        self.post_swipe_min = post_swipe_min
        self.post_swipe_max = post_swipe_max
        self.outside_wait = outside_wait
        self.settle_seconds = settle_seconds

        self._dead = 0
        self._missing = 0
        self._episodes = 0
        self._started = 0.0

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return self._at_drama(ctx)

    def start(self, ctx) -> bool:
        if self._ring_or_none(ctx) is None:
            log.error("河马剧场未提供 welfare_ring 控件，无法执行看剧任务")
            return False
        if not self._at_drama(ctx):
            if not ctx.nav.ensure(ModuleId.DRAMA,
                                  timeout=config.ENTRY_TIMEOUT,
                                  restarts=0):
                log.warning("未能进入河马剧场看剧页，跳过看剧任务")
                return False
        if not self._wait_widget(ctx):
            log.warning("进入看剧页但未等待到金币控件，任务循环中按丢失处理")
        return True

    def run(self, ctx) -> None:
        self._dead = 0
        self._missing = 0
        self._episodes = 0
        self._started = time.monotonic()

        while True:
            if self._caps_reached():
                return
            task_progress(ctx, "看剧")

            screen = ctx.nav.snapshot()
            if ctx.nav.identify_screen(screen).module is not ModuleId.DRAMA:
                if self._wait_drama(ctx):
                    continue
                if not self._on_missing(ctx, "离开看剧页", screen=screen):
                    return
                self._swipe_next(ctx)
                continue

            ring = self._ring(ctx)
            widget = ring.find(screen)
            if widget is None:
                if not self._on_missing(ctx, "金币控件丢失", screen=screen):
                    return
                self._swipe_next(ctx)
                continue
            self._missing = 0
            if self.settle_seconds > 0:
                # 刚切集/刚跳过广告时画面还在转场，先等稳定再取基线。
                time.sleep(self.settle_seconds)
                screen = ctx.nav.snapshot()
                if (ctx.nav.identify_screen(screen).module
                        is not ModuleId.DRAMA
                        or ring.find(screen) is None):
                    if not self._on_missing(
                            ctx, "取基线前控件消失", screen=screen):
                        return
                    self._swipe_next(ctx)
                    continue

            values, uncertain, reason = self._sample_window(ctx, ring, screen)
            if values is None:
                if not self._on_missing(
                        ctx, reason or "金币环无法测量", screen=screen):
                    return
                self._swipe_next(ctx)
                continue

            spread = max(values) - min(values)
            if not self._judge(ctx, values, spread, uncertain, screen):
                return

            self._episodes += 1
            if self._caps_reached():
                return
            self._swipe_next(ctx)

    def finish(self, ctx) -> None:
        if self._at_drama(ctx):
            return
        if not ctx.nav.ensure(ModuleId.DRAMA,
                              timeout=config.FINISH_TIMEOUT,
                              restarts=0):
            log.warning("看剧任务结束后未回到看剧页")

    # ---------- 判定 ----------
    def _sample_window(self, ctx, ring, screen):
        """在随机观看窗口内多次采样环角度。

        返回 ``(values, uncertain, reason)``；``values is None`` 表示控件丢失/
        页面离开/有效样本不足，调用方按“控件丢失”处理并上滑。
        """
        values = []
        uncertain = False

        first = self._measure(ctx, ring, screen)
        if first is None:
            return None, False, "金币环无法测量"
        values.append(first.degrees)
        uncertain |= first.uncertain

        duration = random.uniform(self.min_watch_seconds,
                                  self.max_watch_seconds)
        deadline = time.monotonic() + duration
        log.info("第 %d 集采样窗口 %.1fs（最多 %d 次）",
                 self._episodes + 1, duration, self.max_samples)

        while len(values) < self.max_samples:
            remaining = deadline - time.monotonic()
            if remaining <= 0 and len(values) >= self.min_samples:
                break
            interval = random.uniform(self.sample_interval_min,
                                      self.sample_interval_max)
            delay = interval if remaining <= 0 else min(interval, remaining)
            if delay > 0:
                time.sleep(delay)
            task_progress(ctx, "采样剧集")

            snap = ctx.nav.snapshot()
            if ctx.nav.identify_screen(snap).module is not ModuleId.DRAMA:
                if self._wait_drama(ctx):
                    continue
                return None, uncertain, "采样期间离开看剧页"
            if ring.find(snap) is None:
                return None, uncertain, "采样期间金币控件丢失"

            sample = self._measure(ctx, ring, snap)
            if sample is None:
                # 单次截图失败不立刻判丢失；继续采样，样本不足时再退出。
                log.debug("第 %d 集单次环采样失败，跳过", self._episodes + 1)
                continue
            values.append(sample.degrees)
            uncertain |= sample.uncertain

        if len(values) < self.min_samples:
            return None, uncertain, "有效采样不足"
        return values, uncertain, ""

    def _judge(self, ctx, values, spread, uncertain, screen) -> bool:
        """返回 True 继续，False 表示已异常结束。"""
        if spread >= self.epsilon:
            self._dead = 0
            log.info("第 %d 集金币环采样 %d 次，角度 %d°~%d°（跨度 %d°）",
                     self._episodes + 1, len(values),
                     min(values), max(values), spread)
            return True

        self._dead += 1
        suffix = "（末端位于礼包遮挡区，测量不确定）" if uncertain else ""
        log.warning("第 %d 集金币环角度不变 %d°~%d°（跨度 %d°）"
                    "连续 %d/%d%s",
                    self._episodes + 1, min(values), max(values), spread,
                    self._dead, self.max_dead_videos, suffix)
        if self._dead >= self.max_dead_videos:
            self._record_anomaly(
                ctx,
                f"连续 {self.max_dead_videos} 个剧集金币环角度不变",
                screen=screen,
                ring={"samples": values, "spread": spread,
                      "uncertain": uncertain},
            )
            return False
        return True

    # ---------- 辅助 ----------
    def _at_drama(self, ctx) -> bool:
        try:
            return ctx.nav.identify().module is ModuleId.DRAMA
        except Exception:
            return False

    def _wait_drama(self, ctx) -> bool:
        try:
            return ctx.nav.wait_module(
                ModuleId.DRAMA, timeout=self.outside_wait) is not None
        except Exception:
            return False

    def _wait_widget(self, ctx) -> bool:
        ring = self._ring_or_none(ctx)
        if ring is None:
            return False
        return timing.wait_until(
            lambda: ring.find(ctx.nav.snapshot()) is not None,
            config.WIDGET_WAIT, interval=0.5, desc="等待金币控件")

    @staticmethod
    def _ring(ctx):
        ring = WatchDramaTask._ring_or_none(ctx)
        if ring is None:
            raise RuntimeError("河马剧场缺少 welfare_ring 控件")
        return ring

    @staticmethod
    def _ring_or_none(ctx):
        try:
            return ctx.nav.overlay("welfare_ring")
        except Exception:
            center = getattr(ctx, "center", None)
            return getattr(center, "ring", None)

    def _measure(self, ctx, ring, screen):
        result = ring.progress(screen)
        if result is not None:
            return result
        time.sleep(config.PROGRESS_RETRY_WAIT)
        screen = ctx.nav.snapshot()
        if ctx.nav.identify_screen(screen).module is not ModuleId.DRAMA:
            return None
        return ring.progress(screen)

    def _on_missing(self, ctx, reason: str, screen=None) -> bool:
        self._missing += 1
        log.warning("%s（连续丢失 %d/%d）",
                    reason, self._missing, self.max_missing_videos)
        if self._missing >= self.max_missing_videos:
            self._record_anomaly(
                ctx,
                f"金币控件连续 {self.max_missing_videos} 次丢失：{reason}",
                screen=screen,
                missing=self._missing,
            )
            return False
        return True

    def _swipe_next(self, ctx) -> None:
        log.info("上滑下一集")
        ctx.device.swipe_up()
        timing.pause(self.post_swipe_min, self.post_swipe_max)

    def _caps_reached(self) -> bool:
        if self.max_episodes and self._episodes >= self.max_episodes:
            log.info("达到调试上限 max_episodes=%d，结束看剧任务",
                     self.max_episodes)
            return True
        if (self.max_minutes
                and time.monotonic() - self._started >= self.max_minutes * 60):
            log.info("达到调试上限 max_minutes=%.0f，结束看剧任务",
                     self.max_minutes)
            return True
        return False

    def _record_anomaly(self, ctx, reason: str, screen=None, **extra) -> None:
        data = {
            "reason": reason,
            "episode": self._episodes + 1,
            "completed_episodes": self._episodes,
            "dead": self._dead,
            "missing": self._missing,
            "params": {
                "min_watch_seconds": self.min_watch_seconds,
                "max_watch_seconds": self.max_watch_seconds,
                "sample_interval_min": self.sample_interval_min,
                "sample_interval_max": self.sample_interval_max,
                "min_samples": self.min_samples,
                "max_samples": self.max_samples,
                "max_dead_videos": self.max_dead_videos,
                "max_missing_videos": self.max_missing_videos,
                "epsilon": self.epsilon,
            },
            **extra,
        }
        log.error("看剧任务异常结束：%s | %s", reason, data)
        incident = getattr(ctx, "incident", None)
        if incident is None:
            return
        try:
            path = incident.capture(reason, task=self.name, extra=data)
            log.error("已保存看剧异常现场：%s", path)
        except Exception:
            log.exception("保存看剧异常现场失败")
