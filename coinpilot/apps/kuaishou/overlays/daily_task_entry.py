# -*- coding: utf-8 -*-
"""任务中心「日常任务」行入口控件。

每行是「标题 TextView + 右侧按钮」，两者在垂直方向重叠。按重叠度配对，
返回按钮 bounds；不滚动（滚动策略由调用方决定）。

点击目标优先取标题：整行容器可点击，标题位于左侧，不会和右侧宝箱挂件
重叠；``title_click_bounds`` 还会把标题点击范围收窄到左侧一段，进一步
避开右侧遮挡。
"""
from __future__ import annotations

import re

from .. import spec as config
from ....tasks.entry import TaskEntry
from ....screen import Screen


DailyTaskRow = TaskEntry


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
        node = screen.find_text(title) or screen.find_desc(title)
        if node is None and partial:
            node = (screen.find_text(title, exact=False)
                    or screen.find_desc(title, exact=False))
        if node is None or not node.bounds:
            return None
        return node

    def title_bounds(self, title: str, screen: Screen = None,
                     partial: bool = True):
        """返回任务行标题节点的 bounds；找不到返回 None。"""
        screen = screen or Screen.capture(self.device)
        node = self._title_node(title, screen, partial=partial)
        return node.bounds if node is not None else None

    @staticmethod
    def _description_node(screen: Screen, title_node):
        """标题正下方、水平有重叠的行描述节点。"""
        tx1, ty1, tx2, ty2 = title_node.bounds
        best = None
        for node in screen.nodes:
            if node is title_node or not node.bounds:
                continue
            text = (node.text or node.desc or "").strip()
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
        """同一行右侧按钮的 (文案, bounds, clickable)。

        无障碍树常把按钮文字放在不可点击的 TextView 中，而 clickable 在
        包含该文字的 ViewGroup 上；因此先找文字节点，再按包含关系找可点击容器。
        标题右侧常跟着奖励角标（如「最高60」），必须限定到屏幕右侧按钮列，
        否则角标与标题的垂直重叠更大，会被误当成按钮文案。
        """
        tx1, ty1, tx2, ty2 = title_node.bounds
        screen_width = max(
            (node.bounds[2] for node in screen.nodes if node.bounds),
            default=0)
        min_x = max(tx2, int(screen_width * config.TASK_ACTION_MIN_X_RATIO))
        # 行内按钮与标题垂直方向基本对齐。行滚到屏幕底部被底部导航栏盖住时，
        # 底栏 tab 的垂直范围会跨出标题行且与标题重叠更大（如「我」），
        # 必须按行带过滤，不能只按重叠度配对。按钮容器常比标题矮或略高，
        # 底部允许放宽到标题高度，顶部只留小余量，避免把跨出标题上界的
        # 底栏大容器算进来。
        band_top = ty1 - config.TASK_ACTION_ROW_PAD
        band_bottom = ty2 + max(config.TASK_ACTION_ROW_PAD, ty2 - ty1)
        right_nodes = []
        for node in screen.nodes:
            if node is title_node or not node.bounds:
                continue
            x1, y1, _, y2 = node.bounds
            if x1 < min_x:
                continue
            if y1 < band_top or y2 > band_bottom:
                continue
            overlap = min(ty2, y2) - max(ty1, y1)
            if overlap <= 0:
                continue
            label = (node.desc or "").strip() or (node.text or "").strip()
            if not label:
                continue
            right_nodes.append((overlap, node, label))
        if not right_nodes:
            return "", None, None

        _, label_node, label = max(
            right_nodes, key=lambda item: (item[0], -item[1].area))
        lx1, ly1, lx2, ly2 = label_node.bounds
        clickables = []
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            x1, y1, x2, y2 = node.bounds
            if x1 < tx2 or x1 > lx1 or y1 > ly1 or x2 < lx2 or y2 < ly2:
                continue
            if y1 < band_top or y2 > band_bottom:
                continue
            overlap = min(ty2, y2) - max(ty1, y1)
            if overlap > 0:
                clickables.append(node)
        if clickables:
            button_node = min(clickables, key=lambda node: node.area)
            button_label = ((button_node.desc or "").strip()
                            or (button_node.text or "").strip())
            return button_label or label, button_node.bounds, True
        return label, label_node.bounds, bool(label_node.clickable)

    def find_row(self, title: str, screen: Screen = None,
                 partial: bool = False):
        """按标题解析整行（标题/描述/按钮），找不到返回 None。

        ``partial=False`` 默认精确匹配标题，适合「标题是唯一确认点」的
        场景（如活动页内的子任务行）。
        """
        screen = screen or Screen.capture(self.device)
        node = self._title_node(title, screen, partial=partial)
        if node is None or not node.bounds:
            return None
        return self._make_row(screen, node)

    def find_rows_by_rule(self, rule, task_key: str, display_name: str,
                          screen: Screen = None):
        """Return rows matching a task's title rule, without requiring a CTA."""
        screen = screen or Screen.capture(self.device)
        rows = {}
        for node in screen.nodes:
            title = (node.text or node.desc or "").strip()
            if not title or not node.bounds:
                continue
            row = self._make_row(screen, node, task_key, display_name)
            if rule.matches(row.title, row.button_text, row.description):
                rows.setdefault((row.title, row.title_bounds), row)
        return sorted(rows.values(),
                      key=lambda row: (row.title_bounds[1],
                                       row.title_bounds[0]))

    def _make_row(self, screen: Screen, title_node, task_key: str = "",
                  display_name: str = "") -> DailyTaskRow:
        desc_node = self._description_node(screen, title_node)
        button_text, button_bounds, button_clickable = self._button_info(
            screen, title_node)
        return TaskEntry(
            task_key=task_key,
            display_name=display_name,
            title=(title_node.text or title_node.desc or "").strip(),
            title_bounds=title_node.bounds,
            title_click_bounds=title_click_bounds(title_node.bounds),
            description=((desc_node.text or desc_node.desc or "").strip()
                         if desc_node is not None else ""),
            button_text=button_text,
            button_bounds=button_bounds,
            button_clickable=button_clickable,
        )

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

    def is_done_hint(self, title: str, screen: Screen = None,
                     hints=None) -> bool | None:
        """按行描述判断任务是否显示「今日已完成/明日再来」。

        - 找到标题行：行描述不含 ``X/Y`` 且命中 ``hints`` 时返回 True，
          有 ``X/Y`` 或未命中完成提示时返回 False；
        - 标题行不在当前屏：返回 None（调用方决定是否滚动查找）。
        """
        hints = config.HOT_DRAMA_ROW_DONE_HINTS if hints is None else hints
        screen = screen or Screen.capture(self.device)
        title_node = self._title_node(title, screen, partial=True)
        if title_node is None:
            return None
        desc_node = self._description_node(screen, title_node)
        desc = ""
        if desc_node is not None:
            desc = (desc_node.text or desc_node.desc or "").strip()
        if re.search(config.HOT_DRAMA_PROGRESS_RE, desc):
            return False
        return any(hint in desc for hint in hints)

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
