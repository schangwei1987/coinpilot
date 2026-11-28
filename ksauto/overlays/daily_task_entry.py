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
            # 按钮文字本身不一定可点击（如「看短剧领金币」的「去领取」是
            # WebView 文本，可点击的是整行容器）；按文字 bounds 点击即可。
            # 有的入口把文案放在 content-desc（如「连续打卡白拿新款手机」
            # 的「去领取」），text 为空，所以两者都匹配。
            if not node.bounds:
                continue
            if (node.text.strip() != button_text
                    and node.desc.strip() != button_text):
                continue
            y1, y2 = node.bounds[1], node.bounds[3]
            overlap = min(ty2, y2) - max(ty1, y1)
            if overlap > 0 and (best is None or overlap > best[0]):
                best = (overlap, node.bounds)
        return best[1] if best else None
