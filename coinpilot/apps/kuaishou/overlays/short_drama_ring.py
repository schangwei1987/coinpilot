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

from .. import spec as config
from .. import vision
from ....screen import Bounds, Screen
from ....overlays.base import BaseOverlay

# 控件必须位于左上角，避免误把页面别处的「看短剧」文案（如任务入口）当成控件
_TOP_LEFT_X_RATIO = 0.35
_TOP_LEFT_Y_RATIO = 0.45

# 胶囊外框与文字的几何比例（实测 1080×2340）：
#   文字 [90,578][180,619]（th=41）→ 胶囊 [51,558][219,639]
#   高度约为文字的 2 倍，左右各留约 1 个文字高度，上下各留半个文字高度。
# 无障碍树里同时还有红包袋图片容器（高度约为文字的 5 倍），必须排除，
# 否则会量到图片的椭圆区域，进度恒为 0。
_CAPSULE_MIN_HEIGHT_RATIO = 1.3
_CAPSULE_MAX_HEIGHT_RATIO = 2.6
_CAPSULE_MAX_SIDE_PAD_RATIO = 2.2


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

        tx1, ty1, tx2, ty2 = node.bounds
        text_w = max(1, tx2 - tx1)
        text_h = max(1, ty2 - ty1)
        cx = (tx1 + tx2) // 2
        cy = (ty1 + ty2) // 2

        best = None
        for other in screen.nodes:
            b = other.bounds
            if not b or b == node.bounds or other.area <= 0:
                continue
            if not (b[0] <= cx <= b[2] and b[1] <= cy <= b[3]):
                continue

            bw, bh = b[2] - b[0], b[3] - b[1]
            if bw <= text_w * 1.2:
                continue
            # 胶囊高度约为文字的 2 倍；红包袋/整屏容器（高得多）要排除，
            # 否则会把图片的椭圆区域当胶囊，进度恒为 0。
            if not (_CAPSULE_MIN_HEIGHT_RATIO * text_h
                    <= bh <= _CAPSULE_MAX_HEIGHT_RATIO * text_h):
                continue
            if (bw - text_w) / 2 > _CAPSULE_MAX_SIDE_PAD_RATIO * text_h:
                continue
            if best is None or other.area < best[0]:
                best = (other.area, b)
        if best is not None:
            return best[1]

        # 无障碍容器缺失时的几何兜底：胶囊比文字左右各宽约 th、上下各高 th/2。
        # 注意上边也要往上扩，否则起点落在进度弧下方，会读到 0。
        return (tx1 - text_h, ty1 - text_h // 2,
                tx2 + text_h, ty2 + text_h // 2)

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
