# -*- coding: utf-8 -*-
"""短剧页左上角「看短剧」红包控件（胶囊进度弧）。

控件结构（无障碍树，1080×2340 实测）：

- 文案节点 ``text="看短剧"``，位于屏幕左上角；
- 文案所在的最小容器就是灰色胶囊（如 ``[51,558][219,639]``）；
- 胶囊外圈有一条黄色进度弧，从左上角开始顺时针填充，随当前剧集播放增长，
  切集后归零。

``measure`` 只负责几何测量，判定仍由 ``FeedSampler`` 完成；检测不到控件
时返回 None，任务据此把当前页当作广告/非短剧页处理。
"""
from __future__ import annotations

from .. import config, vision
from ..screen import Bounds, Screen
from .base import BaseOverlay

# 控件必须位于左上角，避免误把页面别处的「看短剧」文案（如任务入口）当成控件
_TOP_LEFT_X_RATIO = 0.35
_TOP_LEFT_Y_RATIO = 0.45


class ShortDramaRingOverlay(BaseOverlay):
    key = "short_drama_ring"

    def __init__(self, device, text: str = None):
        self.device = device
        self.text = config.SHORT_DRAMA_WIDGET_TEXT if text is None else text

    # ---------- 定位 ----------
    def _widget_node(self, screen: Screen):
        w, h = self.device.window_size()
        for node in screen.nodes:
            if node.text.strip() != self.text or not node.bounds:
                continue
            x1, y1, x2, y2 = node.bounds
            if x1 < w * _TOP_LEFT_X_RATIO and y2 < h * _TOP_LEFT_Y_RATIO:
                return node
        return None

    def find_bounds(self, screen: Screen = None):
        """胶囊外框 bounds；没有「看短剧」控件返回 None。"""
        screen = screen or Screen.capture(self.device)
        node = self._widget_node(screen)
        if node is None:
            return None

        cx = (node.bounds[0] + node.bounds[2]) // 2
        cy = (node.bounds[1] + node.bounds[3]) // 2
        best = None
        for other in screen.nodes:
            b = other.bounds
            if not b or b == node.bounds or other.area <= 0:
                continue
            if not (b[0] <= cx <= b[2] and b[1] <= cy <= b[3]):
                continue
            # 胶囊：略宽于文字，但远小于整屏；排除全屏容器
            if b[2] - b[0] <= (node.bounds[2] - node.bounds[0]) * 1.2:
                continue
            if best is None or other.area < best[0]:
                best = (other.area, b)
        if best is not None:
            return best[1]

        # 无障碍容器缺失时的几何兜底：文字四周按胶囊比例扩展
        x1, y1, x2, y2 = node.bounds
        th = max(1, y2 - y1)
        return (x1 - th, y1, x2 + th, y2 + th // 2)

    def detect(self, screen: Screen) -> bool:
        return self._widget_node(screen) is not None

    def visible(self, screen: Screen = None) -> bool:
        return self._widget_node(screen or Screen.capture(self.device)) is not None

    # ---------- 进度 ----------
    def bounds(self, screen: Screen = None):
        return self.find_bounds(screen)

    def measure(self, bounds: Bounds = None, screen: Screen = None):
        """当前剧集进度弧角度（0~360°）；控件不可见返回 None。

        传入 ``screen`` 时复用同一份快照的截图，避免一次判定里重复截图。
        """
        if bounds is None:
            bounds = self.find_bounds(screen)
        if bounds is None:
            return None
        image = screen.ensure_image(self.device) if screen is not None \
            else self.device.screenshot()
        return vision.measure_capsule_arc(image, bounds)
