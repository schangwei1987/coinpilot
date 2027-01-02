# -*- coding: utf-8 -*-
"""河马剧场福利中心统一定位（方案 A）。

福利中心是 H5/WebView：
- 进入页面后 H5 文本约 1.5~2.5s（点击入口起约 4s）才进入无障碍树；
- 滚动 2~3 屏后 H5 节点会整体消失，但截图里内容仍可见；
- 不同账号/活动的任务顺序、金额、按钮文案差异很大。

本模块提供统一入口：

- ``WelfareTaskRow``：一行任务（标题/描述/按钮/bounds/来源）；
- ``TaskQuery``：按标题前缀/包含 + 按钮候选做语义匹配；
- ``rows_from_nodes``：从任意节点集合（无障碍或 OCR）解析可见任务行；
- ``WelfareTaskLocator``：等待渲染、回顶锚点循环、小步扫描、OCR 兜底、
  安全区点击前微调与点击。

OCR 是可选依赖：默认尝试 ``rapidocr_onnxruntime``（未安装时静默关闭）。
"""
from __future__ import annotations

import importlib.util
import logging
import re
import time
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Protocol, Sequence

from .. import spec as config
from ..task_matching import (TaskTitleRule, normalize_match_text,
                             task_title_rule)
from ....screen import Bounds, Node, Screen
from ....tasks.entry import TaskEntry

log = logging.getLogger(__name__)

_AUTO = object()
_DIGITS_RE = re.compile(r"\d+")


def _compact(text: str) -> str:
    """匹配用：NFKC + casefold + 去空白，兼容 OCR 空格与全半角差异。"""
    return normalize_match_text(text)


def _visible_nodes(screen: Screen):
    """当前屏真正可见的节点（adb dump 的离屏 H5 节点 bounds 为 0，需排除）。"""
    for node in getattr(screen, "nodes", ()) or ():
        if node.bounds and node.area > 0:
            yield node


def screen_signature(screen: Screen) -> tuple:
    """可见节点指纹：bounds + 数字归一化文本（对齐快手任务中心做法）。

    滚动后画面真的移动时节点 bounds 会变，指纹不同；到顶/到底/滑不动时
    指纹相同。数字归一化忽略余额滚动、宝箱倒计时等跳动。
    """
    parts = []
    for node in _visible_nodes(screen):
        parts.append((node.bounds,
                      _DIGITS_RE.sub("#", node.text or ""),
                      _DIGITS_RE.sub("#", node.desc or "")))
    return tuple(sorted(parts))


def _label(node: Node) -> str:
    return ((node.text or "") or (node.desc or "")).strip()


def _area(bounds: Bounds) -> int:
    x1, y1, x2, y2 = bounds
    return max(0, x2 - x1) * max(0, y2 - y1)


def _is_system_node(node: Node) -> bool:
    rid = node.rid or ""
    return ("status_bar" in rid
            or "systemui" in rid
            or "notification_icon" in rid)


def _union(bounds_list: Iterable[Bounds]) -> Bounds | None:
    items = [b for b in bounds_list if b]
    if not items:
        return None
    return (min(b[0] for b in items), min(b[1] for b in items),
            max(b[2] for b in items), max(b[3] for b in items))


@dataclass(frozen=True)
class OcrLine:
    """OCR 识别出的一行文字与 bbox。"""

    text: str
    bounds: Bounds


class OcrEngine(Protocol):
    """OCR 引擎协议：输入 PIL 图片，返回文字行列表。"""

    def recognize(self, image) -> list[OcrLine]:  # pragma: no cover - protocol
        ...


@dataclass(frozen=True)
class WelfareTaskRow:
    """福利中心的一行任务，来源可能是无障碍树或 OCR。"""

    title: str
    title_bounds: Bounds | None = None
    description: str = ""
    button_text: str = ""
    button_bounds: Bounds | None = None
    button_clickable: bool = True
    row_bounds: Bounds | None = None
    key: str = ""
    source: str = "a11y"

    @property
    def bounds(self) -> Bounds | None:
        """点击目标 bounds：有按钮用按钮，否则退回标题。"""
        return self.button_bounds or self.title_bounds

    @property
    def text(self) -> str:
        return " ".join(part for part in (
            self.title, self.description, self.button_text) if part)

    def with_key(self, key: str) -> "WelfareTaskRow":
        return replace(self, key=key)

    def to_task_entry(self, task_key: str = "", display_name: str = "",
                      title_click_bounds: Bounds | None = None) -> TaskEntry:
        """转换为通用 ``TaskEntry``（写入 ``ctx.task_entry`` / 证据）。"""
        bounds = self.title_bounds or self.button_bounds
        return TaskEntry(
            task_key=task_key or self.key,
            display_name=display_name or self.title,
            title=self.title,
            title_bounds=bounds,
            title_click_bounds=title_click_bounds or bounds,
            description=self.description,
            button_text=self.button_text,
            button_bounds=self.button_bounds,
            button_clickable=bool(self.button_bounds),
            source=self.source,
            row_bounds=self.row_bounds,
        )


@dataclass(frozen=True)
class WelfareScanReport:
    """一次从上到下的列表扫描结果。"""

    row: WelfareTaskRow | None = None
    pages: int = 0
    reached_bottom: bool = False
    readable_pages: int = 0
    unreadable_pages: int = 0
    saw_task_list: bool = False  # 扫描过程中是否见过「日常任务」列表标记
    stuck: bool = False          # 连续多次滑动画面无变化（滑不动，不等于到底）
    dom_present: bool = False    # 无障碍树（含离屏 bounds=0 节点）里存在目标入口
    done_hint: str = ""          # 扫描中可见的「已完成/冷却」文案（如翻卡冷却卡片）


@dataclass(frozen=True)
class TaskQuery:
    """任务入口匹配条件。

    两种用法：
    - 声明式规则（推荐）：``TaskQuery.from_rule(task_title_rule(key))``，
      身份只由标题规则决定，按钮文案仅作为 ``require_button`` 时的动作/状态
      约束；归一化走 NFKC + casefold + 去空白。
    - 旧口径：标题前缀/包含 + 按钮精确文案（保留兼容）。
    """

    key: str
    title_prefixes: tuple[str, ...] = ()
    title_contains: tuple[str, ...] = ()
    button_texts: tuple[str, ...] = ()
    rule: TaskTitleRule | None = None
    require_button: bool = True

    def __post_init__(self):
        def _tuple(value):
            if isinstance(value, str):
                return (value,)
            return tuple(value or ())
        object.__setattr__(self, "title_prefixes",
                           _tuple(self.title_prefixes))
        object.__setattr__(self, "title_contains",
                           _tuple(self.title_contains))
        object.__setattr__(self, "button_texts", _tuple(self.button_texts))

    @classmethod
    def from_rule(cls, rule: TaskTitleRule, key: str = "",
                  require_button: bool = True) -> "TaskQuery":
        return cls(key=key or rule.key, rule=rule,
                   require_button=require_button)

    def matches_title(self, title: str) -> bool:
        if self.rule is not None:
            return self.rule.matches_title(title)
        text = _compact(title)
        if not text:
            return False
        prefix_hit = bool(self.title_prefixes) and any(
            text.startswith(_compact(p)) for p in self.title_prefixes)
        contains_hit = bool(self.title_contains) and any(
            _compact(c) in text for c in self.title_contains)
        if self.title_prefixes or self.title_contains:
            return prefix_hit or contains_hit
        return bool(self.key) and _compact(self.key) in text

    def matches(self, row: WelfareTaskRow) -> bool:
        if self.rule is not None:
            if not self.rule.matches_title(
                    row.title,
                    has_button=bool((row.button_text or "").strip())):
                return False
            if self.require_button and not self.rule.matches_button(
                    row.button_text):
                return False
            return self.rule.matches_description(row.description)
        if not self.matches_title(row.title):
            return False
        if self.button_texts:
            button = _compact(row.button_text)
            if not any(button == _compact(b) for b in self.button_texts):
                return False
        return True


def _description_for(title: Node, nodes: Sequence[Node],
                     button: Node) -> Node | None:
    """标题正下方、水平有重叠的行描述节点。"""
    tx1, ty1, tx2, ty2 = title.bounds
    best = None
    for node in nodes:
        if node is title or node is button or not node.bounds:
            continue
        if not _label(node):
            continue
        x1, y1, x2, y2 = node.bounds
        if not (x1 < tx2 and x2 > tx1):
            continue
        if not (ty2 - 4 <= y1 <= ty2 + 95):
            continue
        if y1 <= ty1:
            continue
        if best is None or y1 < best.bounds[1]:
            best = node
    return best


def _action_node_for_title(title: Node, text_nodes: Sequence[Node],
                           w: int) -> Node | None:
    """标题行右侧的动作节点（不限制文案/是否可点）。

    按标题找入口时，右侧按钮文案可能随活动版本变化（如「领金币」→
    「去完成」），不能再用按钮文案白名单决定这一行是否存在。这里只要求
    节点位于右半屏、与标题垂直重叠达到 25%；同一行有多个候选时优先
    可点击节点，其次白名单文案，再其次最贴近标题中心的节点。
    """
    tx1, ty1, tx2, ty2 = title.bounds
    bad_buttons = (config.CLOSE_LABEL_HINTS
                   if hasattr(config, "CLOSE_LABEL_HINTS") else ())
    candidates = []
    for node in text_nodes:
        if node is title or not node.bounds:
            continue
        nx1, ny1, nx2, ny2 = node.bounds
        if nx1 < w * 0.55:
            continue
        overlap = min(ty2, ny2) - max(ty1, ny1)
        if overlap <= 0:
            continue
        if overlap < max(1, int(min(ty2 - ty1, ny2 - ny1) * 0.25)):
            continue
        label = _label(node)
        if not label or label.startswith(config.WELFARE_BOX_TEXT_PREFIX):
            continue
        if bad_buttons and label in bad_buttons:
            continue
        if node.clickable:
            pref = 0
        elif label in config.WELFARE_TEXT_BUTTON_TEXTS:
            pref = 1
        else:
            pref = 2
        cy_title = (ty1 + ty2) / 2.0
        cy_node = (ny1 + ny2) / 2.0
        candidates.append((pref, -overlap, abs(cy_node - cy_title),
                           nx1, node))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:4])
    return candidates[0][4]


def _rows_from_title_query(text_nodes: Sequence[Node], query: TaskQuery,
                           w: int, h: int, source: str
                           ) -> list[WelfareTaskRow]:
    """按声明式标题规则锚定任务行，再在同排右侧配动作节点。

    任务身份只由标题规则决定：标题命中后，在同一行右侧任取动作节点
    （不限制文案、不要求 clickable）；找不到右侧动作节点时视为行尚未
    渲染完整，不产出任务行（例如惊喜签到过渡态继续按未确认处理）。
    """
    rows: list[WelfareTaskRow] = []
    seen = set()
    for title in text_nodes:
        label = _label(title)
        if not label or not re.search(r"[一-鿿A-Za-z]", label):
            continue
        key = (title.bounds, label)
        if key in seen:
            continue
        button = _action_node_for_title(title, text_nodes, w)
        if button is None:
            continue
        has_button = bool(_label(button))
        if query.rule is not None:
            if not query.rule.matches_title(label, has_button=has_button):
                continue
        elif not query.matches_title(label):
            continue
        desc = _description_for(title, text_nodes, button)
        button_text = _label(button)
        row = WelfareTaskRow(
            title=label,
            title_bounds=title.bounds,
            description=((desc.text or desc.desc or "").strip()
                         if desc is not None else ""),
            button_text=button_text,
            button_bounds=button.bounds,
            button_clickable=(source == "ocr" or button.clickable),
            row_bounds=_union([
                title.bounds, button.bounds,
                desc.bounds if desc is not None else None,
            ]),
            source=source,
        )
        if not query.matches(row):
            continue
        seen.add(key)
        rows.append(row)
    rows.sort(key=lambda r: (
        (r.title_bounds or r.button_bounds or (0, 0, 0, 0))[1],
        (r.title_bounds or r.button_bounds or (0, 0, 0, 0))[0]))
    return rows


def rows_from_nodes(nodes: Iterable[Node],
                    window_size: tuple[int, int] | None = None,
                    source: str = "a11y",
                    query: TaskQuery | None = None) -> list[WelfareTaskRow]:
    """从节点流解析可见任务行（标题 + 同行按钮 + 描述）。

    兼容 Hema H5 的扁平节点结构，也用于 OCR 行转换后的伪节点：
    - 传入 ``query`` 时按标题规则锚定任务行（推荐，见
      :func:`_rows_from_title_query`），右侧动作节点不限制文案；
    - 未传 ``query`` 时保留旧的按钮锚定解析：按钮是屏幕右侧（x1 >= 屏宽
      55%）的可点击文本节点或白名单文案；标题是与按钮 y 轴重叠、位于按钮
      左侧的最左文本节点；描述是标题正下方、水平重叠的文本节点。
    """
    nodes = tuple(nodes or ())
    visible = [
        n for n in nodes
        if n.bounds and _area(n.bounds) > 0 and not _is_system_node(n)
    ]
    if window_size is None:
        w = max((n.bounds[2] for n in visible), default=0)
        h = max((n.bounds[3] for n in visible), default=0)
    else:
        w, h = window_size
    if w <= 0 or h <= 0:
        return []

    full_area = w * h * 0.3
    text_nodes = [
        n for n in visible
        if _label(n) and _area(n.bounds) < full_area
    ]
    if query is not None:
        return _rows_from_title_query(text_nodes, query, w, h, source)

    def _is_button(node: Node) -> bool:
        # Hema 无障碍树里任务按钮所在 TextView 为 clickable=true；
        # 顶部/右下角标签、红包数字、宝箱浮窗等不是按钮。
        # OCR 伪节点没有 clickable 属性，允许参与配对。
        # 0.202 实测翻卡行的「领金币」节点 clickable=false（WebView 仍能
        # 响应点击），白名单文案允许按不可点击节点配对。
        # 按任务查找（传 query）已改为标题锚定，不再依赖这里的按钮判定。
        if node.cls == "ocr" or node.clickable:
            return True
        return _label(node) in config.WELFARE_TEXT_BUTTON_TEXTS

    right_nodes = sorted(
        (n for n in text_nodes
         if _is_button(n) and n.bounds[0] >= w * 0.55),
        key=lambda n: (n.bounds[1], n.bounds[0]))

    rows: list[WelfareTaskRow] = []
    for button in right_nodes:
        bx1, by1, bx2, by2 = button.bounds
        candidates = []
        for node in text_nodes:
            if node is button or node.bounds[2] > bx1 + 4:
                continue
            ox1, oy1, ox2, oy2 = node.bounds
            if ox2 > bx1 + 4:
                continue
            overlap = min(by2, oy2) - max(by1, oy1)
            if overlap <= 0:
                continue
            # 与按钮垂直重叠需达到行高的 25%，避免相邻行/装饰标签误配。
            if overlap < max(1, int(min(by2 - by1, oy2 - oy1) * 0.25)):
                continue
            # 标题与按钮垂直对齐度最高；描述通常在标题下方、重叠更小。
            candidates.append((-overlap, oy1, ox1, -len(_label(node)), node))
        if not candidates:
            continue
        bad_buttons = (config.CLOSE_LABEL_HINTS
                       if hasattr(config, "CLOSE_LABEL_HINTS") else ())
        button_text = _label(button)
        # 明显不是任务按钮的右侧浮窗/标签跳过（宝箱浮窗文案等）。
        if button_text.startswith(config.WELFARE_BOX_TEXT_PREFIX):
            continue
        if bad_buttons and button_text in bad_buttons:
            continue

        candidates.sort(key=lambda item: item[:4])
        title = candidates[0][4]
        # 标题不能是纯数字/纯符号。
        if not re.search(r"[一-鿿A-Za-z]", title.text or ""):
            continue
        desc = _description_for(title, text_nodes, button)
        row_bounds = _union([
            title.bounds, button.bounds,
            desc.bounds if desc is not None else None,
        ])
        rows.append(WelfareTaskRow(
            title=(title.text or title.desc or "").strip(),
            title_bounds=title.bounds,
            description=((desc.text or desc.desc or "").strip()
                         if desc is not None else ""),
            button_text=button_text,
            button_bounds=button.bounds,
            button_clickable=(source == "ocr" or button.clickable),
            row_bounds=row_bounds,
            source=source,
        ))
    rows.sort(key=lambda r: (
        (r.title_bounds or r.button_bounds or (0, 0, 0, 0))[1],
        (r.title_bounds or r.button_bounds or (0, 0, 0, 0))[0]))
    return rows


def rows_from_ocr_lines(lines: Iterable[OcrLine],
                        window_size: tuple[int, int] | None = None,
                        query: TaskQuery | None = None
                        ) -> list[WelfareTaskRow]:
    nodes = [
        Node(text=line.text, cls="ocr", bounds=line.bounds)
        for line in lines or ()
        if (line.text or "").strip() and line.bounds
    ]
    return rows_from_nodes(nodes, window_size=window_size, source="ocr",
                           query=query)


class RapidOcrEngine:
    """可选 OCR 后端：rapidocr_onnxruntime（懒加载）。"""

    def __init__(self):
        self._engine = None

    def _load(self):
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR
            self._engine = RapidOCR()
        return self._engine

    def recognize(self, image) -> list[OcrLine]:
        import numpy as np
        engine = self._load()
        result = engine(np.asarray(image.convert("RGB")))
        items = result[0] if isinstance(result, tuple) else result
        lines: list[OcrLine] = []
        for item in items or ():
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            box, text = item[0], item[1]
            if not text or not box:
                continue
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            bounds = (int(min(xs)), int(min(ys)),
                      int(max(xs)), int(max(ys)))
            lines.append(OcrLine(str(text).strip(), bounds))
        return lines


def default_ocr_engine():
    """按可用依赖返回默认 OCR 引擎；未安装返回 None。"""
    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        return None
    try:
        return RapidOcrEngine()
    except Exception as e:  # pragma: no cover - 环境相关
        log.warning("初始化 OCR 引擎失败，将仅使用无障碍节点: %s", e)
        return None


def is_h5_ready(screen: Screen) -> bool:
    """福利中心 H5 日常任务文本是否已进入无障碍树。"""
    for node in getattr(screen, "nodes", ()) or ():
        text = node.text or ""
        if any(marker in text for marker in (
                config.DAILY_TASKS_HEADER,
                config.WELFARE_DRAMA_ROW_TEXT,
                config.SIGNIN_ROW_TEXT)):
            return True
    return False


def has_visible_h5_marker(screen: Screen) -> bool:
    """当前屏是否有可见的 H5 任务文本（用于判断这一屏是否可读）。

    与 :func:`is_h5_ready` 的区别：adb dump 会带出离屏 DOM（bounds 0），
    只看文本存在会让每一屏都被算作「可读」。这里要求节点真正可见。
    """
    for node in _visible_nodes(screen):
        text = node.text or ""
        if any(marker in text for marker in (
                config.DAILY_TASKS_HEADER,
                config.WELFARE_DRAMA_ROW_TEXT,
                config.SIGNIN_ROW_TEXT)):
            return True
    return False


def visible_task_hint(screen: Screen, hints: Sequence[str]) -> str:
    """当前屏可见文本里是否出现指定「已完成/冷却」文案，返回命中的 hint。"""
    if screen is None or not hints:
        return ""
    for node in _visible_nodes(screen):
        label = ((node.text or "") + " " + (node.desc or "")).strip()
        if not label:
            continue
        for hint in hints:
            if hint and hint in label:
                return hint
    return ""


def dom_task_present(screen: Screen, query: TaskQuery) -> bool:
    """完整无障碍树（含离屏 bounds=0 节点）里是否存在匹配的入口标题。

    河马福利中心是长 H5 列表，adb dump 会返回整页 DOM，离屏任务行虽然
    bounds 为 ``[0,0][0,0]``，标题文案仍在。定位器只解析可见行，因此
    可能出现「扫到一半就判到底、但入口其实还在下面」；这里用离屏 DOM
    做存在性校验：只要 DOM 里有匹配标题，就不能判「入口不存在」。
    """
    labels = []
    for node in getattr(screen, "nodes", ()) or ():
        label = ((node.text or "") + " " + (node.desc or "")).strip()
        if label:
            labels.append(label)
    if not labels:
        return False
    if query.rule is not None:
        has_button = any(query.rule.matches_button(label)
                         for label in labels)
        return any(query.rule.matches_title(label, has_button=has_button)
                   for label in labels)
    return any(query.matches_title(label) for label in labels)


def _has_daily_header(screen: Screen) -> bool:
    for node in getattr(screen, "nodes", ()) or ():
        if (config.DAILY_TASKS_HEADER in (node.text or "")
                and node.bounds and node.area > 0):
            return True
    return False


class WelfareTaskLocator:
    """福利中心统一定位器。

    依赖注入：``device``（窗口尺寸/滑动/截图/点击）与可选的 ``view``
    （``snapshot()``）；既可给任务使用，也方便单测用假对象替换。
    """

    def __init__(self, device=None, view=None, *, snapshot: Callable | None = None,
                 ocr_engine=_AUTO, use_ocr: bool = True):
        self.device = device if device is not None else getattr(view, "device", None)
        self.view = view
        self._snapshot_fn = snapshot
        if ocr_engine is _AUTO:
            self.ocr_engine = default_ocr_engine() if use_ocr else None
        else:
            self.ocr_engine = ocr_engine
        self._ocr_cache_key = None
        self._ocr_cache: list[OcrLine] = []
        self.last_screen: Screen | None = None

    # ---------- 基础 ----------
    def snapshot(self) -> Screen:
        if self._snapshot_fn is not None:
            screen = self._snapshot_fn()
        elif self.view is not None and hasattr(self.view, "snapshot"):
            screen = self.view.snapshot()
        elif self.device is not None and hasattr(self.device, "snapshot"):
            screen = self.device.snapshot()
        elif self.device is not None:
            screen = Screen.capture(self.device)
        else:
            raise RuntimeError("WelfareTaskLocator 缺少设备/快照来源")
        self.last_screen = screen
        return screen

    def window_size(self) -> tuple[int, int]:
        for obj in (self.device, getattr(self.view, "device", None),
                    getattr(self.view, "nav", None)):
            fn = getattr(obj, "window_size", None)
            if callable(fn):
                try:
                    size = fn()
                    if size and len(size) == 2 and size[0] > 0 and size[1] > 0:
                        return int(size[0]), int(size[1])
                except Exception:
                    pass
        if self.last_screen is not None:
            bounds = [n.bounds for n in
                      (getattr(self.last_screen, "nodes", ()) or ())
                      if n.bounds]
            if bounds:
                w = max(b[2] for b in bounds)
                h = max(b[3] for b in bounds)
                if w > 0 and h > 0:
                    return w, h
        return 1080, 2310

    def is_top(self, screen: Screen | None = None) -> bool:
        screen = screen or self.snapshot()
        if _has_daily_header(screen):
            return True
        # 无障碍节点缺失时，借助 OCR 文本判断顶部锚点。
        if self.ocr_engine is not None and not is_h5_ready(screen):
            texts = self.visible_texts(screen)
            if any(_compact(config.DAILY_TASKS_HEADER) in _compact(t)
                   for t in texts):
                return True
        return False

    # ---------- OCR / 截图兜底 ----------
    def _screen_image(self, screen: Screen):
        image = getattr(screen, "image", None)
        if image is not None:
            return image
        dev = self.device or getattr(self.view, "device", None)
        shot = getattr(dev, "screenshot", None)
        if callable(shot):
            try:
                image = shot()
            except Exception as e:
                log.debug("截图失败（忽略）: %s", e)
                return None
            try:
                screen.image = image
            except Exception:
                pass
            return image
        return None

    def _ocr_lines(self, screen: Screen) -> list[OcrLine]:
        if self.ocr_engine is None:
            return []
        key = id(screen)
        if self._ocr_cache_key == key:
            return self._ocr_cache
        image = self._screen_image(screen)
        lines: list[OcrLine] = []
        if image is not None:
            try:
                lines = list(self.ocr_engine.recognize(image) or [])
            except Exception as e:
                log.warning("OCR 识别失败（忽略）: %s", e)
        self._ocr_cache_key = key
        self._ocr_cache = lines
        return lines

    @staticmethod
    def _image_changed(prev, curr,
                       threshold: float = None) -> bool | None:
        """比较两张截图主体区域是否有变化；无法比较返回 None。"""
        if prev is None or curr is None:
            return None
        from PIL import ImageChops, ImageStat
        threshold = (config.WELFARE_BOTTOM_DIFF_THRESHOLD
                     if threshold is None else threshold)
        a = prev.convert("RGB")
        b = curr.convert("RGB")
        if a.size != b.size:
            b = b.resize(a.size)
        w, h = a.size
        box = (0, int(h * 0.08), w, int(h * 0.92))
        diff = ImageChops.difference(a.crop(box), b.crop(box))
        stat = ImageStat.Stat(diff)
        ratio = (sum(stat.mean) / 3.0 / 255.0) if stat.mean else 0.0
        return ratio >= threshold

    def needs_ocr(self, screen: Screen) -> bool:
        """当前屏是否需要 OCR 兜底。

        - 无障碍树里 H5 文本缺失（``is_h5_ready`` 为 False）；
        - 或 H5 树残缺：只有标题/原生壳、解析不出任何任务行。

        第二种是 0.202（Android 10 + 华为 WebView 99）的典型现场：新的
        uiautomator2 连接接入已加载的福利中心时，树里常只剩「日常任务」
        标题或顶部余额节点，任务行全是空 View，``is_h5_ready`` 仍为 True，
        但没有任何可读行，此时也必须合并 OCR 文本。
        """
        if not is_h5_ready(screen):
            return True
        nodes = getattr(screen, "nodes", ()) or ()
        return not rows_from_nodes(nodes, self.window_size())

    def visible_nodes(self, screen: Screen | None = None,
                      allow_ocr: bool = True) -> list[Node]:
        """当前屏可见节点；H5 节点缺失/残缺时追加 OCR 文字节点（``cls='ocr'``）。

        现场（0.202）长 H5 列表滚动后无障碍树只剩原生壳，任务行与卡片都
        只能从 OCR 文本里拿 bounds；``clickable`` 无从得知，调用方需结合
        文案判断（例如翻卡首次状态看卡片上的「开」）。新连接接入已加载
        页面时树可能只剩标题（见 :meth:`needs_ocr`），同样走 OCR 合并。
        """
        screen = screen or self.snapshot()
        nodes = list(_visible_nodes(screen))
        if (allow_ocr and self.ocr_engine is not None
                and self.needs_ocr(screen)):
            lines = self._ocr_lines(screen)
            if lines:
                nodes.extend(
                    Node(text=line.text, cls="ocr", bounds=line.bounds)
                    for line in lines
                    if (line.text or "").strip() and line.bounds)
        return nodes

    def visible_rows(self, screen: Screen | None = None,
                     allow_ocr: bool = True,
                     query: TaskQuery | None = None) -> list[WelfareTaskRow]:
        screen = screen or self.snapshot()
        nodes = getattr(screen, "nodes", ()) or ()
        window = self.window_size()
        rows = rows_from_nodes(nodes, window, query=query)
        if rows:
            return rows
        if query is not None and rows_from_nodes(nodes, window):
            # 无障碍树里有其他任务行但当前屏没有目标标题：页面可读，无需 OCR。
            return []
        if not allow_ocr or self.ocr_engine is None:
            return []
        lines = self._ocr_lines(screen)
        return (rows_from_ocr_lines(lines, window, query=query)
                if lines else [])

    def visible_texts(self, screen: Screen | None = None) -> tuple[str, ...]:
        screen = screen or self.snapshot()
        nodes = getattr(screen, "nodes", ()) or ()
        node_texts = tuple((n.text or "").strip() for n in nodes
                           if (n.text or "").strip())
        if not self.needs_ocr(screen):
            return node_texts
        if self.ocr_engine is not None:
            lines = self._ocr_lines(screen)
            if lines:
                return tuple(line.text for line in lines)
        return node_texts

    # ---------- 等待渲染 ----------
    def wait_ready(self, timeout: float | None = None,
                   poll: float | None = None,
                   screen: Screen | None = None) -> Screen:
        """轮询等待 H5 文本进入无障碍树；超时后尝试 OCR 兜底。"""
        timeout = (config.WELFARE_CONTENT_WAIT
                   if timeout is None else timeout)
        poll = config.WELFARE_CONTENT_POLL if poll is None else poll
        screen = screen or self.snapshot()
        if is_h5_ready(screen):
            self.last_screen = screen
            return screen
        deadline = time.monotonic() + max(0.0, timeout)
        while not is_h5_ready(screen):
            if time.monotonic() >= deadline:
                break
            if poll > 0:
                time.sleep(poll)
            else:
                time.sleep(0)
            screen = self.snapshot()
        self.last_screen = screen
        if not is_h5_ready(screen) and self.ocr_engine is not None:
            if self.visible_rows(screen, allow_ocr=True):
                return screen
        return screen

    # ---------- 滚动 ----------
    def _drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        """无惯性拖拽滚动（优先 Device.scroll_drag，假设备回退 swipe）。

        对齐快手任务中心：``input swipe`` 松手会按惯性继续滚动，容易跳过
        目标行；无惯性拖拽的距离只由手势位移决定，每步保留大量重叠。
        """
        dev = self.device or getattr(self.view, "device", None)
        drag = getattr(dev, "scroll_drag", None)
        if callable(drag):
            drag(x1, y1, x2, y2,
                 duration=config.WELFARE_SCAN_DURATION,
                 hold=config.WELFARE_SCAN_HOLD)
            return
        if dev is not None and callable(getattr(dev, "swipe", None)):
            dev.swipe(x1, y1, x2, y2,
                      duration=config.WELFARE_SCAN_DURATION
                      + config.WELFARE_SCAN_HOLD)

    def _swipe_content_down(self) -> None:
        """手指下拉 = 内容回顶。"""
        dev = self.device or getattr(self.view, "device", None)
        w, h = self.window_size()
        if dev is not None and (callable(getattr(dev, "scroll_drag", None))
                                or callable(getattr(dev, "swipe", None))):
            self._drag(w // 2, int(h * config.WELFARE_TOP_FROM_RATIO),
                       w // 2, int(h * config.WELFARE_TOP_TO_RATIO))
        elif self.view is not None and hasattr(self.view, "scroll_to_top"):
            self.view.scroll_to_top(times=1)

    def _swipe_content_up(self, from_ratio: float | None = None) -> None:
        """手指上滑 = 内容向下翻一小步，保留重叠。

        ``from_ratio`` 可换起手位置：列表里插的原生广告行（``nativeView``，
        clickable=true）会吃掉从它身上起手的拖拽，换一个起手点才能滚动。
        终点同步下移，保持一步距离不变。
        """
        dev = self.device or getattr(self.view, "device", None)
        w, h = self.window_size()
        origin = (config.WELFARE_SCAN_FROM_RATIO
                  if from_ratio is None else from_ratio)
        target = config.WELFARE_SCAN_TO_RATIO - (
            config.WELFARE_SCAN_FROM_RATIO - origin)
        target = min(max(target, 0.05), origin - 0.05)
        if dev is not None and (callable(getattr(dev, "scroll_drag", None))
                                or callable(getattr(dev, "swipe", None))):
            self._drag(w // 2, int(h * origin), w // 2, int(h * target))
        elif self.view is not None and hasattr(self.view, "scroll_down"):
            self.view.scroll_down()

    def scroll_to_top(self, max_swipes: int | None = None,
                      settle: float | None = None,
                      screen: Screen | None = None) -> bool:
        """手指下拉回顶：一直拖到真正到顶（顶部锚点可见或画面不再变化）。

        对齐快手 ``TaskCenter.scroll_to_top``。到达物理顶部（画面不再变化）
        也返回 True，保证后续扫描确实从顶部开始。
        """
        max_swipes = (config.WELFARE_TOP_MAX_SWIPES
                      if max_swipes is None else max_swipes)
        settle = (config.WELFARE_SCROLL_SETTLE
                  if settle is None else settle)
        screen = screen or self.snapshot()
        if self.is_top(screen):
            self.last_screen = screen
            return True
        prev_sig = screen_signature(screen)
        for _ in range(max(0, max_swipes)):
            self._swipe_content_down()
            if settle > 0:
                time.sleep(settle)
            screen = self.snapshot()
            if self.is_top(screen):
                self.last_screen = screen
                return True
            sig = screen_signature(screen)
            if sig and prev_sig and sig == prev_sig:
                # 画面不再变化：已到物理顶部（或页面滑不动）。
                self.last_screen = screen
                return True
            prev_sig = sig
        self.last_screen = screen
        log.warning("回顶达到上限 %d 次仍未确认到顶", max_swipes)
        return self.is_top(screen)

    def scroll_step_down(self, settle: float | None = None,
                         screen: Screen | None = None) -> Screen:
        settle = (config.WELFARE_SCAN_SETTLE
                  if settle is None else settle)
        self._swipe_content_up()
        if settle > 0:
            time.sleep(settle)
        return self.snapshot()

    def is_at_bottom(self, screen: Screen | None = None) -> bool:
        screen = screen or self.last_screen or self.snapshot()
        # adb dump 会带上整个 H5 DOM（离屏节点 bounds 为 0），必须只看可见节点，
        # 否则页面顶部也能读到「活动规则」而误判到底。
        for node in _visible_nodes(screen):
            text = node.text or ""
            if "活动规则" in text or "如有疑问" in text:
                return True
        # 当前屏还有可见的 H5 任务内容（行或锚点文案）→ 显然没到底。
        if has_visible_h5_marker(screen):
            return False
        if rows_from_nodes(screen.nodes, self.window_size()):
            return False
        # 无可见 H5 文本（可能节点缺失）：用 OCR 文本兜底。
        return any("活动规则" in (t or "") for t in self.visible_texts(screen))

    # ---------- 定位 ----------
    def find_all(self, query: TaskQuery,
                 screen: Screen | None = None,
                 allow_ocr: bool = True) -> list[WelfareTaskRow]:
        screen = screen or self.snapshot()
        return [row.with_key(query.key)
                for row in self.visible_rows(screen, allow_ocr=allow_ocr,
                                             query=query)
                if query.matches(row)]

    def find(self, query: TaskQuery,
             screen: Screen | None = None,
             allow_ocr: bool = True) -> WelfareTaskRow | None:
        rows = self.find_all(query, screen=screen, allow_ocr=allow_ocr)
        if len(rows) > 1:
            log.warning("「%s」命中 %d 行，拒绝选择入口: %s",
                        query.key, len(rows),
                        [row.title for row in rows])
            return None
        return rows[0] if rows else None

    def locate(self, query: TaskQuery,
               screen: Screen | None = None,
               max_scrolls: int = 0,
               ensure_top: bool = False,
               settle: float | None = None,
               allow_ocr: bool = True) -> WelfareTaskRow | None:
        """定位任务行：先看当前屏，再回顶后无惯性小步向下扫描。"""
        screen = screen or self.snapshot()
        if ensure_top:
            self.scroll_to_top(screen=screen,
                               settle=config.WELFARE_SCROLL_SETTLE)
            screen = self.last_screen or self.snapshot()
        row = self.find(query, screen=screen, allow_ocr=allow_ocr)
        if row is not None or max_scrolls <= 0:
            return row
        prev_sig = screen_signature(screen)
        stuck = 0
        for _ in range(max_scrolls):
            screen = self.scroll_step_down(settle=settle, screen=screen)
            row = self.find(query, screen=screen, allow_ocr=allow_ocr)
            if row is not None:
                return row
            if self.is_at_bottom(screen):
                break
            sig = screen_signature(screen)
            if sig and prev_sig and sig == prev_sig:
                stuck += 1
                if stuck >= config.WELFARE_SCAN_STUCK_LIMIT:
                    break
            else:
                stuck = 0
            prev_sig = sig
        return None

    def scan_query(self, query: TaskQuery,
                   max_swipes: int | None = None,
                   settle: float | None = None,
                   allow_ocr: bool = True,
                   ensure_top: bool = True,
                   done_hints: Sequence[str] = ()) -> WelfareScanReport:
        """严格扫描：先回顶到真正顶部，再逐屏无惯性下滑到底，查找匹配任务。

        对齐快手任务中心 ``search_task_center``：
        - 先 ``scroll_to_top`` 回到真正顶部（顶部锚点可见或画面不再变化）；
        - 逐屏无惯性下滑，每步保留大量重叠，避免跳过入口行；
        - 「到底」只认可见的「活动规则 / 如有疑问」锚点；画面连续
          ``WELFARE_SCAN_STUCK_LIMIT`` 次无变化按「滑不动」处理
          （``stuck=True``、``reached_bottom=False``），不再把截图不变当到底；
        - 用完整无障碍树（含离屏 bounds=0 节点）校验目标是否存在：
          只要 DOM 里还有匹配标题，报告 ``dom_present=True``，调用方不能
          据此判定「入口不存在」。
        """
        max_swipes = (config.WELFARE_SCAN_MAX_SWIPES
                      if max_swipes is None else max_swipes)
        settle = (config.WELFARE_SCAN_SETTLE
                  if settle is None else settle)
        screen = self.last_screen or self.snapshot()
        if ensure_top:
            self.scroll_to_top(screen=screen,
                               settle=config.WELFARE_SCROLL_SETTLE)
            screen = self.last_screen or self.snapshot()
        pages = 0
        readable = 0
        unreadable = 0
        unchanged = 0
        stuck = False
        saw_task_list = False
        done_hint = ""
        alt_ratios = list(config.WELFARE_SCAN_ALT_FROM_RATIOS)
        alt_index = 0
        prev_sig = screen_signature(screen)
        prev_image = self._screen_image(screen) if not prev_sig else None
        for index in range(max(0, max_swipes) + 1):
            pages += 1
            rows = self.visible_rows(screen, allow_ocr=allow_ocr,
                                     query=query)
            # 可读性看整屏是否有任意任务行，不能用「命中目标标题的行」判断，
            # 否则目标不在当前屏时会把可读页误算成不可读页。
            readable_rows = rows or self.visible_rows(
                screen, allow_ocr=allow_ocr)
            if readable_rows or has_visible_h5_marker(screen):
                readable += 1
            else:
                unreadable += 1
            if self._has_task_list_marker(screen, rows):
                saw_task_list = True
            if not done_hint and done_hints:
                done_hint = visible_task_hint(screen, done_hints)
                if done_hint:
                    # 入口已变成冷却/已完成态（如翻卡「距下次翻卡」卡片），
                    # 不必继续下滑，交给调用方按已完成处理。
                    log.info("扫描到「%s」完成态文案（%s），按已完成处理",
                             query.key, done_hint)
                    return WelfareScanReport(
                        row=None, pages=pages, reached_bottom=False,
                        readable_pages=readable, unreadable_pages=unreadable,
                        saw_task_list=saw_task_list, done_hint=done_hint)
            for row in rows:
                if query.matches(row):
                    return WelfareScanReport(
                        row=row.with_key(query.key), pages=pages,
                        reached_bottom=False, readable_pages=readable,
                        unreadable_pages=unreadable,
                        saw_task_list=saw_task_list, dom_present=True)
            if self.is_at_bottom(screen):
                dom = dom_task_present(screen, query)
                if dom:
                    log.warning(
                        "扫描到列表底部仍未看到「%s」入口，但无障碍树中存在"
                        "该标题（可能被遮挡/未渲染），按未确认处理",
                        query.key)
                return WelfareScanReport(
                    row=None, pages=pages, reached_bottom=True,
                    readable_pages=readable, unreadable_pages=unreadable,
                    saw_task_list=saw_task_list, dom_present=dom)
            if index >= max_swipes:
                break
            self._swipe_content_up()
            if settle > 0:
                time.sleep(settle)
            screen = self.snapshot()
            sig = screen_signature(screen)
            if sig and prev_sig:
                unchanged = unchanged + 1 if sig == prev_sig else 0
            else:
                # 节点指纹不可用（H5 节点缺失/空白页）时退回截图对比。
                image = self._screen_image(screen)
                changed = self._image_changed(prev_image, image)
                unchanged = unchanged + 1 if changed is False else 0
                prev_image = image
            prev_sig = sig
            if unchanged >= config.WELFARE_SCAN_STUCK_LIMIT:
                # 起手点可能落在原生广告行（nativeView）等可点容器上，手势被
                # 广告吃掉、WebView 不滚。换起手位置再试，仍无变化才判滑不动
                # （2027-01-02 实测：否则翻卡入口在下一屏也会被判 stuck）。
                while alt_index < len(alt_ratios):
                    ratio = alt_ratios[alt_index]
                    alt_index += 1
                    base = screen
                    self._swipe_content_up(from_ratio=ratio)
                    if settle > 0:
                        time.sleep(settle)
                    screen = self.snapshot()
                    retry_sig = screen_signature(screen)
                    if retry_sig and sig:
                        moved = retry_sig != sig
                    else:
                        moved = self._image_changed(
                            self._screen_image(base),
                            self._screen_image(screen)) is True
                    if moved:
                        log.info(
                            "福利中心列表连续 %d 次无变化，换成起手位置 %.2f 屏高"
                            "后滑动成功（%s）", unchanged, ratio, query.key)
                        unchanged = 0
                        prev_sig = retry_sig
                        prev_image = None
                        break
                    sig = retry_sig
                if unchanged == 0:
                    continue
                stuck = True
                log.warning(
                    "福利中心列表滑不动（连续 %d 次画面无变化，已换起手位置），"
                    "停止扫描「%s」（已扫 %d 屏）",
                    unchanged, query.key, pages)
                break
        dom = dom_task_present(screen, query)
        if dom and not stuck:
            log.warning("福利中心扫描结束但无障碍树中仍有「%s」入口，"
                        "按未确认处理", query.key)
        return WelfareScanReport(
            row=None, pages=pages, reached_bottom=False,
            readable_pages=readable, unreadable_pages=unreadable,
            saw_task_list=saw_task_list, stuck=stuck, dom_present=dom)

    @staticmethod
    def _has_task_list_marker(screen: Screen,
                              rows: Sequence[WelfareTaskRow]) -> bool:
        markers = (config.DAILY_TASKS_HEADER, config.WELFARE_DRAMA_ROW_TEXT,
                   config.SIGNIN_ROW_TEXT)
        if _has_daily_header(screen) or is_h5_ready(screen):
            return True
        for row in rows:
            if any(marker in (row.title or "") for marker in markers):
                return True
        return False

    # ---------- 点击 ----------
    def _blocked_regions(self, screen: Screen | None) -> list[Bounds]:
        regions: list[Bounds] = []
        if screen is None:
            return regions
        for node in getattr(screen, "nodes", ()) or ():
            if not node.bounds:
                continue
            text = (node.text or "").strip()
            rid = node.rid or ""
            if (text.startswith(config.WELFARE_BOX_TEXT_PREFIX)
                    or "boxTaskTv" in rid or "boxTask_ll" in rid):
                regions.append(node.bounds)
        return regions

    def _overlaps(self, a: Bounds, b: Bounds) -> bool:
        return (min(a[2], b[2]) > max(a[0], b[0])
                and min(a[3], b[3]) > max(a[1], b[1]))

    def safe_click_bounds(self, row: WelfareTaskRow | None,
                          screen: Screen | None = None) -> Bounds | None:
        """返回安全点击 bounds；不在安全区或被宝箱遮挡时返回 None。"""
        if row is None:
            return None
        bounds = row.bounds
        if bounds is None:
            return None
        _, h = self.window_size()
        cy = (bounds[1] + bounds[3]) / 2.0
        if not (h * config.WELFARE_SAFE_Y_MIN_RATIO
                <= cy <= h * config.WELFARE_SAFE_Y_MAX_RATIO):
            return None
        for region in self._blocked_regions(screen):
            if self._overlaps(bounds, region):
                return None
        return bounds

    def adjust_to_safe(self, query: TaskQuery, row: WelfareTaskRow | None,
                       screen: Screen | None = None,
                       max_steps: int | None = None):
        """目标行不在安全区时小步滚动微调，返回 (row, screen)。"""
        max_steps = (config.WELFARE_SAFE_ADJUST_STEPS
                     if max_steps is None else max_steps)
        screen = screen or self.snapshot()
        for _ in range(max_steps):
            if self.safe_click_bounds(row, screen=screen) is not None:
                return row, screen
            if row is None or row.bounds is None:
                return None, screen
            w, h = self.window_size()
            cy = (row.bounds[1] + row.bounds[3]) / 2.0
            blocked = any(self._overlaps(row.bounds, region)
                          for region in self._blocked_regions(screen))
            dev = self.device or getattr(self.view, "device", None)
            if not callable(getattr(dev, "swipe", None)):
                return None, screen
            if blocked or cy > h * config.WELFARE_SAFE_Y_MAX_RATIO:
                dev.swipe(w // 2, int(h * 0.62), w // 2, int(h * 0.52),
                          duration=0.35)
            else:
                dev.swipe(w // 2, int(h * 0.42), w // 2, int(h * 0.52),
                          duration=0.35)
            if config.WELFARE_SCROLL_SETTLE > 0:
                time.sleep(config.WELFARE_SCROLL_SETTLE)
            screen = self.snapshot()
            row = self.find(query, screen=screen) or row
        if self.safe_click_bounds(row, screen=screen) is None:
            return None, screen
        return row, screen

    def scroll_to_middle(self, query: TaskQuery,
                         row: WelfareTaskRow | None,
                         screen: Screen | None = None,
                         *,
                         y_min_ratio: float = 0.30,
                         y_max_ratio: float = 0.65,
                         max_steps: int = 6,
                         settle: float | None = None):
        """把目标行（按钮）滚到屏幕中部安全区，返回 ``(row, screen)``。

        用于按钮在屏幕底部时容易误点右下宝箱浮窗、或在顶部被标题栏遮挡的
        任务行（如「翻卡领积分」）。滚动使用无惯性拖拽，每步约 0.10 屏并
        重新抓快照确认，避免冲过头。
        """
        settle = (config.WELFARE_SCROLL_SETTLE
                  if settle is None else settle)
        screen = screen or self.snapshot()
        if row is None or row.bounds is None:
            return None, screen
        w, h = self.window_size()

        def _ok(candidate, scr):
            if candidate is None or candidate.bounds is None:
                return False
            cy = (candidate.bounds[1] + candidate.bounds[3]) / 2.0
            if not (h * y_min_ratio <= cy <= h * y_max_ratio):
                return False
            return not any(self._overlaps(candidate.bounds, region)
                           for region in self._blocked_regions(scr))

        for _ in range(max(0, max_steps) + 1):
            if _ok(row, screen):
                return row, screen
            if row.bounds is None:
                return None, screen
            cy = (row.bounds[1] + row.bounds[3]) / 2.0
            blocked = any(self._overlaps(row.bounds, region)
                          for region in self._blocked_regions(screen))
            if blocked or cy > h * y_max_ratio:
                # 内容上移：手指从 62% 拖到 52%
                self._drag(w // 2, int(h * 0.62), w // 2, int(h * 0.52))
            else:
                # 内容下移：手指从 42% 拖到 52%
                self._drag(w // 2, int(h * 0.42), w // 2, int(h * 0.52))
            if settle > 0:
                time.sleep(settle)
            screen = self.snapshot()
            found = self.find(query, screen=screen, allow_ocr=True)
            if found is not None:
                row = found
        if not _ok(row, screen):
            return None, screen
        return row, screen

    def click(self, row: WelfareTaskRow | None, device=None,
              query: TaskQuery | None = None,
              screen: Screen | None = None,
              verify: Callable[[], bool] | None = None) -> bool:
        dev = device or self.device
        if dev is None or row is None:
            return False
        scr = screen if screen is not None else self.last_screen
        target = self.safe_click_bounds(row, screen=scr)
        if target is None and query is not None:
            row, scr = self.adjust_to_safe(query, row, screen=scr)
            target = self.safe_click_bounds(row, screen=scr)
        if target is None:
            log.warning("目标不在安全点击区或被遮挡: %s",
                        row.title if row is not None else "?")
            return False
        dev.click_bounds(target)
        if verify is not None:
            try:
                return bool(verify())
            except Exception:
                return False
        return True
