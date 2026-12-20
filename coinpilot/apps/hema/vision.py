# -*- coding: utf-8 -*-
"""河马剧场视觉识别：金币控件外圈的黄色环形进度（无 OCR）。

进度环是自绘 ``circle_progress``，无障碍树里没有数值，只能在截图上采样。
实测：黄色 RGB 约 (254, 208, 94)，圆弧从 12 点方向顺时针填充；红色礼包
图标会遮挡约 130°~230° 的环段，因此合并连续黄色段时要允许这一段缺口。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

from PIL import Image

from . import spec as config


@dataclass(frozen=True)
class RingProgress:
    degrees: int                # 当前可见黄色弧的角度（0~360）
    uncertain: bool = False     # 末端落在礼包图标遮挡区
    visible: bool = True        # 是否在环带采样到黄色（False=无黄色/被遮挡）


def _is_ring_yellow(pixel) -> bool:
    """金币进度环的黄色（实测约 RGB 254,208,94）。"""
    r, g, b = pixel[:3]
    return (r >= config.RING_YELLOW_R_MIN
            and config.RING_YELLOW_G_MIN <= g <= config.RING_YELLOW_G_MAX
            and b <= config.RING_YELLOW_B_MAX
            and r - b >= config.RING_YELLOW_RB_MIN)


def sample_ring_hits(img: Image.Image, bounds) -> list[bool]:
    """采样 360 个角度：0° = 12 点方向，顺时针。

    每个角度在 ``RING_RADIUS_RATIOS`` 的多个半径上采样，任一命中黄色即算命中。
    """
    img = img.convert("RGB")
    width, height = img.size
    px = img.load()

    x1, y1, x2, y2 = bounds
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    radius = min(x2 - x1, y2 - y1) / 2.0
    if radius <= 0:
        return []

    hits: list[bool] = []
    for deg in range(360):
        a = math.radians(deg - 90)   # 0° 在 12 点方向
        hit = False
        for ratio in config.RING_RADIUS_RATIOS:
            x = int(round(cx + math.cos(a) * radius * ratio))
            y = int(round(cy + math.sin(a) * radius * ratio))
            if 0 <= x < width and 0 <= y < height and _is_ring_yellow(px[x, y]):
                hit = True
                break
        hits.append(hit)
    return hits


def _runs(hits: Sequence[bool]) -> list[list[int]]:
    """把布尔序列切成连续 True 的闭区间 [start, end]。"""
    runs: list[list[int]] = []
    start = None
    for i, hit in enumerate(hits):
        if hit and start is None:
            start = i
        elif not hit and start is not None:
            runs.append([start, i - 1])
            start = None
    if start is not None:
        runs.append([start, len(hits) - 1])
    return runs


def measure_ring_hits(hits: Sequence[bool]) -> Optional[RingProgress]:
    """从 360 个角度的黄色命中序列计算可见黄色弧的角度。

    - 圆弧是一段会快速填充/重置的动画，不假设它是长期线性进度；
    - 允许跨过礼包图标遮挡区（约 130°~230°）把两段可见弧合并；
    - 末端落在遮挡区时可见角度只能到遮挡区边界，返回 ``uncertain=True``；
    - ``degrees`` 用作 liveness 采样值：动画在动时多次采样会得到不同值，
      暂停/广告时会固定不变。
    """
    if len(hits) != 360 or not any(hits):
        return None

    runs = _runs(hits)
    if not runs:
        return None

    # 圆弧一定从 12 点附近开始；优先选包含 0° 或起点在 0° 附近的段，
    # 避免把礼包内部的金色像素误当成进度。
    near_start = [run for run in runs if run[0] <= 5]
    chosen_index = runs.index(max(near_start or runs,
                                  key=lambda run: run[1] - run[0]))
    start, end = runs[chosen_index]

    # 只向后合并：小缺口视为抗锯齿；大的缺口只有在礼包遮挡区内、
    # 且圆弧在遮挡区之后重新出现时才合并。
    for nxt in runs[chosen_index + 1:]:
        gap_start = end + 1
        gap_end = nxt[0] - 1
        gap = gap_end - gap_start + 1
        if gap <= config.RING_SMALL_GAP_DEG:
            end = nxt[1]
            continue
        if (gap_start >= config.RING_OCCLUDED_START
                - config.RING_UNCERTAIN_MARGIN
                and gap_end <= config.RING_OCCLUDED_END
                + config.RING_UNCERTAIN_MARGIN
                and nxt[0] >= config.RING_OCCLUDED_END
                - config.RING_UNCERTAIN_MARGIN):
            end = nxt[1]
            continue
        break

    if start < 0:
        # 跨 0° 的段：负起点只是起点圆头的抗锯齿，不计入角度。
        span = min(360, end + 1)
    else:
        span = min(360, end - start + 1)

    boundary = (
        abs(end - config.RING_OCCLUDED_START) <= config.RING_UNCERTAIN_MARGIN
        or abs(end - config.RING_OCCLUDED_END) <= config.RING_UNCERTAIN_MARGIN
    )
    return RingProgress(span, bool(span < 360 and boundary))


def measure_coin_ring(img: Image.Image, bounds) -> Optional[RingProgress]:
    """测量金币控件 bounds 内的黄色环形动画；找不到黄色返回 None。"""
    hits = sample_ring_hits(img, bounds)
    if not hits:
        return None
    return measure_ring_hits(hits)
