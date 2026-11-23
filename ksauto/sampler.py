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


class FeedSampler:
    def __init__(self, interval: float, epsilon: float, max_watch: float,
                 reset_drop: int = RESET_DROP, reset_full: int = RESET_FULL):
        self.interval = interval
        self.epsilon = epsilon
        self.max_watch = max_watch
        self.reset_drop = reset_drop
        self.reset_full = reset_full

    def sample(self, p0: int, probe: Callable[[], Probe],
               on_tick: Callable[[int, int, int], None] = None,
               clock: Callable[[], float] = time.monotonic) -> SampleResult:
        """从基线 p0 开始采样，直到停滞/超时/页面要求停止。

        ``on_tick(p1, delta, p0)`` 在每次成功读到进度后调用，用于保留原日志。
        """
        productive = False
        samples = 0
        watch_start = clock()

        while True:
            time.sleep(self.interval)
            if clock() - watch_start >= self.max_watch:
                return SampleResult(productive, "timeout", p0, samples)

            pr = probe()
            if pr.stop:
                return SampleResult(productive, pr.stop, p0, samples)
            if not pr.ring_visible:
                return SampleResult(productive, "no_ring", p0, samples)

            p1 = 0 if pr.angle is None else pr.angle
            samples += 1
            delta = p1 - p0
            if on_tick:
                on_tick(p1, delta, p0)

            if delta < self.reset_drop:
                # 视频切换导致进度环重置；重置前接近满格说明刚领到奖励
                if p0 >= self.reset_full:
                    productive = True
                p0 = p1
                continue

            if delta >= self.epsilon:
                productive = True
                p0 = p1
                continue

            return SampleResult(productive, "stalled", p1, samples)
