# -*- coding: utf-8 -*-
"""任务中心「日常任务」行入口控件。

每行是「标题 TextView + 右侧按钮」，两者在垂直方向重叠。按重叠度配对，
返回按钮 bounds；不滚动（滚动策略由调用方决定）。
"""
from __future__ import annotations

from ..screen import Screen


class DailyTaskEntryOverlay:
    key = "daily_task_entry"

    def __init__(self, device):
        self.device = device

    def find(self, title: str, button_text: str,
             screen: Screen = None):
        """返回标题同一行右侧按钮的 bounds；找不到返回 None。"""
        screen = screen or Screen.capture(self.device)

        title_node = screen.find_text(title)
        if title_node is None:
            title_node = screen.find_text(title, exact=False)
        if title_node is None or not title_node.bounds:
            return None

        ty1, ty2 = title_node.bounds[1], title_node.bounds[3]
        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if node.text.strip() != button_text:
                continue
            y1, y2 = node.bounds[1], node.bounds[3]
            overlap = min(ty2, y2) - max(ty1, y1)
            if overlap > 0 and (best is None or overlap > best[0]):
                best = (overlap, node.bounds)
        return best[1] if best else None
