# -*- coding: utf-8 -*-
"""进度环叠加控件。

两种形态共用同一套「bounds + measure_arc」：

- 看视频页红包挂件 ``tk_uge_red_packet``（挂件偶发不渲染，用标定 bounds 兜底）；
- 广告视频页 ``icon_container``（bounds 由页面 state 一次解析提供）。

``measure`` 只负责像素测量，判定逻辑仍在 ``FeedSampler``。
"""
from __future__ import annotations

from .. import vision
from ....screen import Screen
from ....overlays.base import BaseOverlay


class ProgressRingOverlay(BaseOverlay):
    key = "progress_ring"

    def __init__(self, device, desc: str = None, rid: str = None,
                 default_bounds=None):
        self.device = device
        self.desc = desc
        self.rid = rid
        self.default_bounds = default_bounds

    def detect(self, screen: Screen) -> bool:
        return self.find_bounds(screen) is not None

    def find_bounds(self, screen: Screen = None):
        """无障碍树里的进度环 bounds；没有返回 None。"""
        screen = screen or Screen.capture(self.device)
        if self.desc:
            node = screen.find_desc(self.desc)
            if node is not None and node.bounds:
                return node.bounds
        if self.rid:
            node = screen.find_rid(self.rid)
            if node is not None and node.bounds:
                return node.bounds
        return None

    def bounds(self):
        """用于采样的 bounds：取不到时用标定值兜底。"""
        return self.find_bounds() or self.default_bounds

    def visible(self) -> bool:
        return self.find_bounds() is not None

    def measure(self, bounds=None):
        """当前圆弧角度；进度环不可见返回 None。"""
        bounds = bounds or self.bounds()
        if bounds is None:
            return None
        return vision.measure_arc(self.device.screenshot(), bounds)
