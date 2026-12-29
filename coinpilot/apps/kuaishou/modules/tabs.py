# -*- coding: utf-8 -*-
"""快手底部导航栏公共定位。"""
from __future__ import annotations

from ....screen import Screen


def screen_height(screen: Screen) -> int:
    """从控件树估算屏幕高度；残缺时用 1080×2340 实机分辨率兜底。"""
    height = max((n.bounds[3] for n in screen.nodes if n.bounds), default=0)
    return height if height >= 1280 else 2340


def screen_width(screen: Screen) -> int:
    width = max((n.bounds[2] for n in screen.nodes if n.bounds), default=0)
    return width if width >= 720 else 1080


def bottom_tab_node(screen: Screen, label: str):
    """底部导航栏标签节点；排除侧边栏里同名但不可见的节点。

    首页的侧边栏（``sideBarScroller``）里也有「去赚钱」，它的 bounds 在
    屏幕上方，先于底部标签出现在控件树里；直接取第一个匹配会点到隐藏
    的侧边栏节点，导致反复点不到任务中心。
    """
    h = screen_height(screen)
    candidates = []
    for node in screen.nodes:
        if not (label in node.label and node.clickable and node.bounds):
            continue
        x1, y1, x2, y2 = node.bounds
        if (y1 + y2) / 2.0 >= h * 0.85:
            candidates.append(node)
    if not candidates:
        return None
    return max(candidates, key=lambda n: n.bounds[3])
