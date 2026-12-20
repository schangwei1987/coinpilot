# -*- coding: utf-8 -*-
"""河马剧场金币控件（红色礼包 + 黄色环形进度）。"""
from __future__ import annotations

from dataclasses import dataclass

from .. import vision
from .. import spec as config
from ..rids import find_rid
from ....screen import Bounds, Screen
from ....overlays.base import BaseOverlay


@dataclass(frozen=True)
class RingWidget:
    bounds: Bounds
    text: str = ""
    rid: str = ""


class WelfareRingOverlay(BaseOverlay):
    key = "welfare_ring"

    def __init__(self, device):
        self.device = device

    def find(self, screen: Screen = None) -> RingWidget | None:
        screen = screen or Screen.capture(self.device)
        node = find_rid(screen, config.WELFARE_RING_RID)
        if node is None or node.bounds is None:
            node = find_rid(screen, config.WELFARE_BKG_RID)
        if node is None or node.bounds is None:
            return None
        text_node = find_rid(screen, config.WELFARE_TEXT_RID)
        return RingWidget(
            bounds=node.bounds,
            text=text_node.text.strip() if text_node is not None else "",
            rid=node.rid,
        )

    def detect(self, screen: Screen) -> bool:
        return self.find(screen) is not None

    def progress(self, screen: Screen) -> vision.RingProgress | None:
        """在已采集的快照上测量环角度；控件缺失或截图失败返回 None。"""
        widget = self.find(screen)
        if widget is None:
            return None
        try:
            image = screen.ensure_image(self.device)
            result = vision.measure_coin_ring(image, widget.bounds)
        except Exception:
            return None
        # 控件存在但一圈都没有黄色：视为 0°（空环/刚开始），但标记
        # visible=False，供任务区分“真的 0°”与“被遮罩/弹窗挡住测不到黄色”。
        return result or vision.RingProgress(0, False, visible=False)


def detect_overlays(screen: Screen) -> set[str]:
    """供 Recognizer / --inspect 使用的控件识别。"""
    if screen is None:
        return set()
    if (find_rid(screen, config.WELFARE_RING_RID) is not None
            or find_rid(screen, config.WELFARE_BKG_RID) is not None):
        return {"welfare_ring"}
    return set()
