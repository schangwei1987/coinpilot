# -*- coding: utf-8 -*-
"""任务中心「日常任务」行入口控件。

每行是「标题 TextView + 右侧按钮」，两者在垂直方向重叠。按重叠度配对，
返回按钮 bounds；不滚动（滚动策略由调用方决定）。
"""
from __future__ import annotations

import re

from .. import spec as config
from ....screen import Screen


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

    def progress(self, title: str, screen: Screen = None):
        """标题同一行描述里的 ``(X, Y)`` 进度；没有返回 None。

        例如「看热门短剧得海量金币」行下方是
        ``看20分钟必得600金币 0 /5`` → ``(0, 5)``。描述节点在标题
        正下方（实测 y 相邻），所以按「标题下方 80px 内、水平有重叠」
        匹配，避免拿到相邻行的 0/50、X/Y。
        """
        screen = screen or Screen.capture(self.device)
        title_node = screen.find_text(title)
        if title_node is None:
            title_node = screen.find_text(title, exact=False)
        if title_node is None or not title_node.bounds:
            return None

        tx1, ty1, tx2, ty2 = title_node.bounds
        pattern = re.compile(config.HOT_DRAMA_PROGRESS_RE)
        best = None
        for node in screen.nodes:
            if not node.bounds:
                continue
            m = pattern.search(node.text)
            if not m:
                continue
            x1, y1, x2, y2 = node.bounds
            if not (x1 < tx2 and x2 > tx1):
                continue
            if not (ty1 - 8 <= y1 <= ty2 + 80):
                continue
            if best is None or y1 < best[0]:
                best = (y1, int(m.group(1)), int(m.group(2)))
        return (best[1], best[2]) if best else None
