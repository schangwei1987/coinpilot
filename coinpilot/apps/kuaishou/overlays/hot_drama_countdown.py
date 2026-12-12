# -*- coding: utf-8 -*-
"""看热门短剧任务的左上角 mm:ss 倒计时控件。

与「看短剧领金币」的 ``ShortDramaRingOverlay`` 位置相同，但文案不是
``看短剧``，而是 ``04:56`` 这样的倒计时。控件结构（1080×2340 实测）：

- 文案节点 ``text="04:56"``，bounds ``[94,578][175,619]``，无 resource-id；
- 外层灰色胶囊 ``[51,558][219,639]``，外圈有黄色进度弧；
- 上方是红包图片 ``[27,399][243,615]``。

识别只看**屏幕左上角**的 ``mm:ss`` 文本，避开系统时钟（x 在右侧）和
视频时长（在底部）。倒计时归零后会自动重置为 ``05:00``。
"""
from __future__ import annotations

import re

from .. import spec as config
from ....screen import Screen
from ....overlays.base import BaseOverlay


class HotDramaCountdownOverlay(BaseOverlay):
    key = "hot_drama_countdown"

    def __init__(self, device):
        self.device = device
        self._pattern = re.compile(config.HOT_DRAMA_COUNTDOWN_RE)

    # ---------- 定位 ----------
    def find(self, screen: Screen = None):
        """左上角 ``mm:ss`` 倒计时节点；没有返回 None。"""
        screen = screen or Screen.capture(self.device)
        w, h = self.device.window_size()
        for node in screen.nodes:
            if not node.bounds:
                continue
            # 状态栏时钟也是 mm:ss；部分机型上它落在左上角，先排除系统 UI。
            if node.rid.startswith(config.SYSTEM_UI_RID_PREFIX):
                continue
            if not self._pattern.fullmatch(node.text.strip()):
                continue
            x1, y1, x2, y2 = node.bounds
            # 整个节点都要在左侧：系统时钟 `9:40` 的 x1≈354，若只看
            # x1 < 0.35w 会被误当成倒计时。
            if x2 < w * config.HOT_DRAMA_WIDGET_X_RATIO \
                    and y2 < h * config.HOT_DRAMA_WIDGET_Y_RATIO:
                return node
        return None

    def detect(self, screen: Screen) -> bool:
        return self.find(screen) is not None

    def visible(self, screen: Screen = None) -> bool:
        return self.find(screen) is not None

    # ---------- 读取 ----------
    def seconds(self, screen: Screen = None):
        """剩余秒数；控件不可见返回 None。"""
        node = self.find(screen)
        if node is None:
            return None
        return self.parse(node.text)

    def parse(self, text: str):
        """把 ``04:56`` 解析成 296；格式不对返回 None。"""
        m = self._pattern.fullmatch((text or "").strip())
        if not m:
            return None
        return int(m.group(1)) * 60 + int(m.group(2))
