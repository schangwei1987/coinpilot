# -*- coding: utf-8 -*-
"""进度环采样判定：看视频与刷广告视频共用的消费判定。

两个任务的采样循环原本几乎一样（每 interval 秒测一次圆弧角度，Δ 小于
epsilon 判定无产出，Δ 小于 -90° 视为进度重置，单个视频有最长观看时间）。
这里抽成 ``FeedSampler``，页面差异用 ``probe()`` 回调表达：

    probe() -> Probe(angle, ring_visible, stop)

- ``angle``        当前圆弧角度；读不到用 None（按 0 处理）
- ``ring_visible`` 当前页面是否还有进度环
- ``stop``         非空表示要直接结束本次采样，如 "finished" / "left_page"

日志仍由任务通过 ``on_tick`` 打印，保持原有日志文案与顺序。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

# 进度重置判定：Δ < -90° 视为换视频/归零；重置前接近满格算有产出
RESET_DROP = -90
RESET_FULL = 300


@dataclass
class Probe:
    angle: Optional[int] = None
    ring_visible: bool = True
    stop: Optional[str] = None


@dataclass
class SampleResult:
    productive: bool
    reason: str            # stalled / timeout / no_ring / finished / left_page
    last_angle: Optional[int] = None
    samples: int = 0
    resets: int = 0        # 采样期间进度环归零的次数


class FeedSampler:
    def __init__(self, interval: float, epsilon: float, max_watch: float,
                 reset_drop: int = RESET_DROP, reset_full: int = RESET_FULL,
                 reset_watch_on_reset: bool = False,
                 stall_confirm: int = 1):
        """
        reset_watch_on_reset: 进度归零代表进入下一段视频/剧集，
            重新计算 ``max_watch`` 安全阀；否则整段采样共用同一个计时。
        stall_confirm: 连续多少次无进展才返回 stalled（默认 1 次）。
        """
        self.interval = interval
        self.epsilon = epsilon
        self.max_watch = max_watch
        self.reset_drop = reset_drop
        self.reset_full = reset_full
        self.reset_watch_on_reset = reset_watch_on_reset
        self.stall_confirm = max(1, stall_confirm)

    def sample(self, p0: int, probe: Callable[[], Probe],
               on_tick: Callable[[int, int, int], None] = None,
               clock: Callable[[], float] = time.monotonic) -> SampleResult:
        """从基线 p0 开始采样，直到停滞/超时/页面要求停止。

        ``on_tick(p1, delta, p0)`` 在每次成功读到进度后调用，用于保留原日志。
        """
        productive = False
        samples = 0
        resets = 0
        stalls = 0
        watch_start = clock()

        while True:
            time.sleep(self.interval)
            if clock() - watch_start >= self.max_watch:
                return SampleResult(productive, "timeout", p0, samples, resets)

            pr = probe()
            if pr.stop:
                return SampleResult(productive, pr.stop, p0, samples, resets)
            if not pr.ring_visible:
                return SampleResult(productive, "no_ring", p0, samples, resets)

            p1 = 0 if pr.angle is None else pr.angle
            samples += 1
            delta = p1 - p0
            if on_tick:
                on_tick(p1, delta, p0)

            if delta < self.reset_drop:
                # 视频切换导致进度环重置；重置前接近满格说明刚领到奖励。
                # 归零不表示当前视频结束：新一段的进度会继续增长。
                if p0 >= self.reset_full:
                    productive = True
                p0 = p1
                resets += 1
                stalls = 0
                if self.reset_watch_on_reset:
                    # 新一段视频/剧集重新计时，避免上一个片段的
                    # max_watch 安全阀到点后把仍在播放的新片段切走。
                    watch_start = clock()
                continue

            if delta >= self.epsilon:
                productive = True
                p0 = p1
                stalls = 0
                continue

            stalls += 1
            p0 = p1
            if stalls >= self.stall_confirm:
                return SampleResult(productive, "stalled", p1, samples, resets)
