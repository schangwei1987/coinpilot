# -*- coding: utf-8 -*-
"""关闭按钮叠加控件：把全项目「找 X」收敛成一条候选链。

按可信度从高到低：

1. ``content-desc == close_view``（「再看1个」/「别走」挽留框）；100
2. ``video_close_icon``（连续刷广告页左上角关闭）；90
3. ``live_audience_plugin:id/live_close``（直播广告关闭）；80
4. content-desc / text 含 close、关闭 的可点击控件；70
5. 「广告 | ✕」胶囊（惊喜活动页）；60
6. 屏幕右上角的匿名 Image（宝箱弹窗 X 等）；30

模块通过 ``kinds`` 只启用自己关心的几档；同一档内取最靠右的候选。
"""
from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Bounds, Node, Screen

log = logging.getLogger(__name__)

ALL_KINDS = ("close_view", "feed_rid", "live_rid", "label", "surprise", "anonymous")


@dataclass(frozen=True)
class CloseCandidate:
    kind: str
    score: int
    bounds: Bounds
    tap_right_ratio: float = 0.0   # >0 时从右边缘往左取点（「广告 | ✕」胶囊）

    @property
    def tap_point(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        y = (y1 + y2) // 2
        if self.tap_right_ratio:
            x = int(x2 - (x2 - x1) * self.tap_right_ratio)
        else:
            x = (x1 + x2) // 2
        return x, y


class CloseButtonOverlay:
    key = "close_button"

    def __init__(self, device):
        self.device = device

    # ---------- 只读定位 ----------
    def find(self, screen: Screen = None, kinds=None) -> CloseCandidate | None:
        """返回最可信的关闭候选；没有返回 None。"""
        screen = screen or Screen.capture(self.device)
        kinds = set(ALL_KINDS if kinds is None else kinds)
        w, h = self.device.window_size()

        best = None
        for node in screen.nodes:
            cand = self._from_node(node, kinds)
            if cand is not None:
                best = self._better(best, cand)

        if "surprise" in kinds:
            best = self._better(best, self._surprise(screen, w, h))
        if "anonymous" in kinds:
            best = self._better(best, self._anonymous(screen, w, h))
        return best

    @staticmethod
    def _better(current, cand):
        if cand is None:
            return current
        if current is None:
            return cand
        return max((current, cand), key=lambda c: (c.score, c.bounds[0]))

    @staticmethod
    def _from_node(node: Node, kinds: set[str]) -> CloseCandidate | None:
        if not node.bounds:
            return None
        if "close_view" in kinds and node.desc == config.AD_CLOSE_DESC:
            return CloseCandidate("close_view", 100, node.bounds)
        if "feed_rid" in kinds and node.rid == config.AD_VIDEO_FEED_CLOSE_RID:
            return CloseCandidate("feed_rid", 90, node.bounds)
        if "live_rid" in kinds and node.rid in config.AD_LIVE_CLOSE_RIDS:
            return CloseCandidate("live_rid", 80, node.bounds)
        if "label" in kinds and node.clickable:
            label = node.label.lower()
            if any(hint in label for hint in config.CLOSE_LABEL_HINTS):
                return CloseCandidate("label", 70, node.bounds)
        return None

    @staticmethod
    def _surprise(screen: Screen, w: int, h: int) -> CloseCandidate | None:
        """「广告 | ✕」胶囊：包含「广告」文字的最小可点击容器。"""
        label = screen.find_text(config.AD_SURPRISE_CLOSE_TEXT)
        if label is None or not label.bounds:
            return None
        lx = (label.bounds[0] + label.bounds[2]) // 2
        ly = (label.bounds[1] + label.bounds[3]) // 2

        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            x1, y1, x2, y2 = node.bounds
            if not (x1 <= lx <= x2 and y1 <= ly <= y2):
                continue
            if y1 > h * config.AD_SURPRISE_CLOSE_TOP_RATIO:
                continue
            area = (x2 - x1) * (y2 - y1)
            if best is None or area < best[0]:
                best = (area, node.bounds)
        if best is None:
            return None
        # X 在胶囊最右侧；避开左侧「广告」文字，避免打开广告说明
        return CloseCandidate("surprise", 60, best[1], tap_right_ratio=0.12)

    @staticmethod
    def _anonymous(screen: Screen, w: int, h: int) -> CloseCandidate | None:
        """右上角匿名图标兜底（宝箱弹窗 X、未具名的直播关闭等）。"""
        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if node.text or node.desc or node.rid:
                continue
            if node.cls not in config.CLOSE_CLASSES:
                continue
            x1, y1, x2, y2 = node.bounds
            if x1 < w * config.CLOSE_TOP_RIGHT_RATIO:
                continue
            if y1 > h * config.CLOSE_TOP_RATIO:
                continue
            bw, bh = x2 - x1, y2 - y1
            if not (config.CLOSE_MIN_PX <= bw <= config.CLOSE_MAX_PX):
                continue
            if not (config.CLOSE_MIN_PX <= bh <= config.CLOSE_MAX_PX):
                continue
            cand = CloseCandidate("anonymous", 30, node.bounds)
            if best is None or cand.bounds[0] > best.bounds[0]:
                best = cand
        return best

    # ---------- 动作 ----------
    def click(self, cand: CloseCandidate) -> None:
        if cand.tap_right_ratio:
            x, y = cand.tap_point
            self.device.tap(x + random.randint(-6, 6), y + random.randint(-6, 6))
        else:
            self.device.click_bounds(cand.bounds)
        log.info("  点击关闭控件(%s) @ %s", cand.kind, cand.bounds)

    def dismiss(self, timeout: float = None, kinds=None) -> bool:
        """轮询并点击一次关闭候选；点不到返回 False。"""
        timeout = config.AD_POPUP_TIMEOUT if timeout is None else timeout

        def step():
            cand = self.find(kinds=kinds)
            if cand is None:
                return None
            self.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True

        return bool(timing.poll(step, timeout, interval=0.5,
                                desc="关闭按钮"))
