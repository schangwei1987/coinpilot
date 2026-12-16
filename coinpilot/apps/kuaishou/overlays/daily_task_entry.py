# -*- coding: utf-8 -*-
"""任务中心「日常任务」行入口控件。

每行是「标题 TextView + 右侧按钮」，两者在垂直方向重叠。按重叠度配对，
返回按钮 bounds；不滚动（滚动策略由调用方决定）。

点击目标优先取标题：整行容器可点击，标题位于左侧，不会和右侧宝箱挂件
重叠；``target_bounds`` 还会把标题点击范围收窄到左侧一段，进一步避开
右侧遮挡。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import spec as config
from ....screen import Screen


@dataclass(frozen=True)
class DailyTaskRow:
    """任务中心一行任务：标题、行描述与右侧按钮。"""

    title: str
    title_bounds: tuple
    description: str = ""
    button_text: str = ""
    button_bounds: tuple | None = None

    @property
    def text(self) -> str:
        return " ".join(part for part in (
            self.title, self.description, self.button_text) if part)


def title_click_bounds(bounds):
    """把标题 bounds 收窄为左侧一段，作为点击范围（尽量靠左侧）。"""
    if not bounds:
        return None
    x1, y1, x2, y2 = bounds
    width = x2 - x1
    if width <= 0 or y2 <= y1:
        return bounds
    span = max(config.TASK_TITLE_CLICK_MIN_WIDTH,
               int(width * config.TASK_TITLE_CLICK_WIDTH_RATIO))
    span = min(width, span)
    return (x1, y1, x1 + span, y2)


class DailyTaskEntryOverlay:
    key = "daily_task_entry"

    def __init__(self, device):
        self.device = device

    @staticmethod
    def _title_node(title: str, screen: Screen, partial: bool = True):
        """任务行标题节点。

        ``partial=True``（默认）先精确匹配，找不到再退回子串匹配（兼容
        标题带动态后缀的任务）；``partial=False`` 只接受精确标题，用于
        「任务标题是唯一确认点」的任务，避免误命中其它任务行。
        """
        node = screen.find_text(title)
        if node is None and partial:
            node = screen.find_text(title, exact=False)
        if node is None or not node.bounds:
            return None
        return node

    def title_bounds(self, title: str, screen: Screen = None,
                     partial: bool = True):
        """返回任务行标题节点的 bounds；找不到返回 None。"""
        screen = screen or Screen.capture(self.device)
        node = self._title_node(title, screen, partial=partial)
        return node.bounds if node is not None else None

    def target_bounds(self, title: str, button_text: str,
                      screen: Screen = None, partial: bool = True):
        """返回任务行的点击 bounds：优先标题左侧区域，找不到标题才退回按钮。

        仍要求同一行存在文案为 ``button_text`` 的按钮，避免把已完成/不可用
        的任务行误判为可进入入口。``partial=False`` 时标题必须精确匹配。
        """
        screen = screen or Screen.capture(self.device)
        button_bounds = self.find(title, button_text, screen=screen,
                                  partial=partial)
        if button_bounds is None:
            return None
        title_bounds = self.title_bounds(title, screen=screen, partial=partial)
        if title_bounds is None:
            return button_bounds
        return title_click_bounds(title_bounds)

    @staticmethod
    def _prefix_title_nodes(prefix: str, screen: Screen):
        prefix = (prefix or "").strip()
        if not prefix:
            return []
        result = []
        for node in screen.nodes:
            text = (node.text or "").strip()
            if text.startswith(prefix) and node.bounds:
                result.append(node)
        result.sort(key=lambda n: (n.bounds[1], n.bounds[0]))
        return result

    @staticmethod
    def _description_node(screen: Screen, title_node):
        """标题正下方、水平有重叠的行描述节点。"""
        tx1, ty1, tx2, ty2 = title_node.bounds
        best = None
        for node in screen.nodes:
            if node is title_node or not node.bounds:
                continue
            text = (node.text or "").strip()
            if not text:
                continue
            x1, y1, _, _ = node.bounds
            if not (x1 < tx2 and node.bounds[2] > tx1):
                continue
            if not (ty2 - 4 <= y1 <= ty2 + 90):
                continue
            if y1 <= ty1:
                continue
            if best is None or y1 < best.bounds[1]:
                best = node
        return best

    @staticmethod
    def _button_info(screen: Screen, title_node):
        """同一行右侧按钮的 (文案, bounds)；找不到返回 ("", None)。"""
        tx1, ty1, tx2, ty2 = title_node.bounds
        right_nodes = []
        for node in screen.nodes:
            if node is title_node or not node.bounds:
                continue
            x1, y1, _, y2 = node.bounds
            if x1 < tx2:
                continue
            overlap = min(ty2, y2) - max(ty1, y1)
            if overlap <= 0:
                continue
            label = (node.desc or "").strip() or (node.text or "").strip()
            if not label:
                continue
            right_nodes.append(node)
        if not right_nodes:
            return "", None
        clickables = [node for node in right_nodes if node.clickable]
        button_node = max(clickables or right_nodes, key=lambda n: n.area)
        label = ((button_node.desc or "").strip()
                 or (button_node.text or "").strip())
        if not label:
            bx1, by1, bx2, by2 = button_node.bounds
            for node in right_nodes:
                x1, y1, x2, y2 = node.bounds
                if bx1 <= x1 and by1 <= y1 and x2 <= bx2 and y2 <= by2:
                    label = ((node.text or "").strip()
                             or (node.desc or "").strip())
                    if label:
                        break
        return label, button_node.bounds

    def find_rows_by_title_prefix(self, prefix: str, screen: Screen = None):
        """返回标题以 ``prefix`` 开头的任务行（按从上到下排序）。

        标题文案会随天数/金额变化（如「连续签到14天得0.1元」、
        「连续签到14天得5.4元」），所以按前缀匹配；行描述和右侧按钮
        通过同一行的位置关系配对。
        """
        screen = screen or Screen.capture(self.device)
        rows = []
        for title_node in self._prefix_title_nodes(prefix, screen):
            desc_node = self._description_node(screen, title_node)
            button_text, button_bounds = self._button_info(screen, title_node)
            rows.append(DailyTaskRow(
                title=(title_node.text or "").strip(),
                title_bounds=title_node.bounds,
                description=((desc_node.text or "").strip()
                             if desc_node is not None else ""),
                button_text=button_text,
                button_bounds=button_bounds,
            ))
        return rows

    def find(self, title: str, button_text: str,
             screen: Screen = None, partial: bool = True):
        """返回标题同一行右侧按钮的 bounds；找不到返回 None。"""
        screen = screen or Screen.capture(self.device)

        title_node = self._title_node(title, screen, partial=partial)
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
