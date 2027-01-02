# -*- coding: utf-8 -*-
"""快手弹窗守卫引擎（应用内公共，不跨应用共享）。

把快手各页面重复的「识别 → 按策略关闭 → 轮询验证 → 连续清理 → 事故现场」
收敛成一份实现。页面侧只提供：

- ``PopupRule`` 规则表：锚点、确认按钮、关闭策略、坐标/模板兜底；
- ``PopupScope`` 作用域：包名、页面校验、排除项、时序参数、视觉模式；
- 可选的 ``close_button`` / ``vision`` / ``incident`` 依赖。

识别语义（``PopupRule.anchor_mode``）：

- ``xml``：原始控件树 XML 子串（弹窗文案直接出现在 xml 里）；
- ``exact``：短文案节点精确匹配（可排除正文 RID）；
- ``contains``：短文案节点子串匹配（限制节点文本长度）。

关闭策略在 ``PopupGuard._build_strategies`` 注册，按规则 ``close`` 顺序尝试，
每次动作后轮询验证弹窗消失，失败换下一个策略。``back`` 默认禁用，只有
``back_safe=True`` 且按完仍在页面内（``scope.still_on_page``）才计成功，
否则永久禁用该规则的 back 策略。

放在应用目录而不是 ``coinpilot/overlays/``：快手各页面共用这一份，
其它应用（如河马）若需要同类守卫，在自己应用内维护自己的实现，
避免改一个应用的弹窗行为影响另一个应用。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping
from xml.etree import ElementTree as ET

from .... import timing
from ....screen import Bounds, Node, Screen, parse_bounds

log = logging.getLogger(__name__)

_SHORT_LABEL_MAX = 40


def _inside_excluded_ancestor(elem, parent_map,
                              excluded_classes: tuple[str, ...]) -> bool:
    """节点是否位于 class 命中 excluded_classes 的祖先容器内。"""
    if not excluded_classes:
        return False
    parent = parent_map.get(elem)
    while parent is not None:
        cls = parent.attrib.get("class") or ""
        if any(bad in cls for bad in excluded_classes):
            return True
        parent = parent_map.get(parent)
    return False


def _xml_anchor_outside_ancestors(screen: Screen, anchors: tuple[str, ...],
                                  excluded_classes: tuple[str, ...]) -> bool:
    """XML 文本锚点命中且节点不在被排除的祖先容器内。

    例：任务中心列表行「浏览内容领金币」位于 ScrollView 内，不是弹窗；
    真正的弹窗标题节点不在任务列表的 ScrollView 里。
    """
    xml = getattr(screen, "xml", "") or ""
    if not xml:
        return False
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        log.debug("弹窗 XML 解析失败（忽略）: %s", e)
        return False
    parent_map = {child: parent for parent in root.iter() for child in parent}
    labels = tuple(anchor for anchor in anchors if anchor)
    if not labels:
        return False
    for elem in root.iter():
        text = ((elem.attrib.get("text") or "")
                + " " + (elem.attrib.get("content-desc") or ""))
        if not any(anchor in text for anchor in labels):
            continue
        if not _inside_excluded_ancestor(elem, parent_map, excluded_classes):
            return True
    return False


@dataclass(frozen=True)
class PopupTimings:
    """一个弹窗作用域的时序参数（不同页面沿用各自原有节奏）。"""

    settle: float = 0.0
    click_wait: float = 0.8
    verify_timeout: float = 2.0
    poll_interval: float = 0.4
    clear_timeout: float = 6.0
    max_rounds: int = 3


@dataclass(frozen=True)
class PopupRule:
    """一个弹窗的声明式规则。

    字段是现有任务中心 / 小说 / 短剧 / 福利中心守卫规则的超集：
    ``anchors`` 对应各自的标题/文案锚点，``confirm_*`` 对应确认按钮，
    ``purpose_*`` 支持短剧的 keep/leave 两套意图。
    """

    key: str
    priority: int = 100
    enabled: bool = True

    # ---- 识别：XML 文案 ----
    anchors: tuple[str, ...] = ()
    anchor_mode: str = "exact"          # exact | contains | xml
    anchor_max_len: int = _SHORT_LABEL_MAX
    exclude_rids: tuple[str, ...] = ()
    # XML 锚点位于这些 class 的祖先容器内时不算命中（如任务中心列表行在
    # ScrollView 里，避免与弹窗同名文案误判）；空元组表示不做祖先排除。
    exclude_ancestor_classes: tuple[str, ...] = ()
    confirm_texts: tuple[str, ...] = ()
    confirm_rids: tuple[str, ...] = ()
    # 确认按钮必须是可点击节点（奖励确认弹窗用，避免点到说明文案）
    confirm_clickable: bool = False
    # 确认文案在不可点击 TextView 里时，点包住它的最小可点击容器
    confirm_enclosing: bool = False
    # 标题命中但确认按钮不在无障碍树时，若还有非 confirm 的兜底策略也允许命中
    allow_without_confirm: bool = False
    # 走作用域注入的分享浮层检测（短剧「分享给朋友」）
    share_panel: bool = False

    # ---- 识别：视觉模板 ----
    template: str | None = None
    threshold: float | None = None

    # ---- 关闭 ----
    close: tuple[str, ...] = ("confirm", "label", "anonymous")
    purpose_confirm_texts: Mapping[str, tuple[str, ...]] = field(
        default_factory=dict)
    purpose_close: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    relative_tap: tuple[float, float] | None = None
    back_safe: bool = False

    # ---- close_x / close_tap 几何参数 ----
    close_classes: tuple[str, ...] = (
        "android.widget.Image", "android.widget.ImageView",
        "android.widget.ImageButton")
    close_min_px: int = 30
    close_max_px: int = 150
    center_x_max_offset_ratio: float = 0.12
    center_x_min_y_ratio: float = 0.50
    close_tap_min_px: int = 30
    close_tap_max_px: int = 160
    close_tap_title_above: int = 360
    close_tap_title_left: int = 120

    def effective_confirm_texts(self, purpose: str = "keep") -> tuple[str, ...]:
        if purpose != "keep":
            texts = self.purpose_confirm_texts.get(purpose)
            if texts:
                return texts
        return self.confirm_texts

    def effective_close(self, purpose: str = "keep") -> tuple[str, ...]:
        if purpose != "keep" and purpose in self.purpose_close:
            return self.purpose_close[purpose]
        return self.close

    def matches_xml(self, screen: Screen, purpose: str = "keep",
                    scope: "PopupScope | None" = None) -> bool:
        """只读判断当前快照是否命中该弹窗规则。"""
        if screen is None:
            return False
        pkg = getattr(screen, "pkg", "")
        if (scope is not None and scope.package
                and pkg and pkg != scope.package):
            return False
        if self.share_panel:
            detector = getattr(scope, "share_panel_detector", None)
            if detector is None:
                return False
            try:
                return bool(detector(screen))
            except Exception as e:
                log.debug("分享浮层判定失败（忽略）: %s", e)
                return False

        confirm_texts = self.effective_confirm_texts(purpose)
        has_confirm = bool(confirm_texts or self.confirm_rids)
        if not self.anchors and not has_confirm:
            return False
        if self.anchors and not self._match_anchors(screen):
            return False
        if has_confirm:
            if find_confirm_node(screen, self, purpose) is not None:
                return True
            if self.anchors and self.allow_without_confirm:
                return any(s != "confirm"
                           for s in self.effective_close(purpose))
            return False
        return True

    def _match_anchors(self, screen: Screen) -> bool:
        if not self.anchors:
            return False
        if self.anchor_mode == "xml":
            if self.exclude_ancestor_classes:
                return _xml_anchor_outside_ancestors(
                    screen, self.anchors, self.exclude_ancestor_classes)
            if hasattr(screen, "contains_text"):
                return screen.contains_text(*self.anchors)
            xml = getattr(screen, "xml", "") or ""
            return any(anchor in xml for anchor in self.anchors if anchor)
        labels = short_labels(screen, self.exclude_rids, self.anchor_max_len)
        if self.anchor_mode == "contains":
            return any(anchor in label
                       for label in labels for anchor in self.anchors)
        return any(anchor in labels for anchor in self.anchors)


@dataclass(frozen=True)
class PopupMatch:
    """一次检测命中的弹窗。"""

    rule: PopupRule
    source: str = "xml"          # xml | visual_close | template | unknown
    confirm_bounds: Bounds | None = None
    close_bounds: Bounds | None = None
    purpose: str = "keep"

    @property
    def key(self) -> str:
        return self.rule.key


@dataclass(frozen=True)
class PopupScope:
    """一个页面作用域：包名、页面校验、排除项、时序与视觉模式。"""

    name: str
    package: str = ""
    display_name: str = ""
    incident_title: str = "弹窗无法关闭"
    incident_task: str = "popup"
    timings: PopupTimings = field(default_factory=PopupTimings)

    # 关闭后 / back 后是否仍在目标页面（默认只校验包名）
    still_on_page: Callable[[Screen], bool] | None = None
    # 任何策略动作后都必须仍在目标页面（福利中心守卫语义）
    require_stay_on_page: bool = False
    # 排除业务浮层（例如签到弹窗，不能当阻断弹窗清掉）
    exclude: Callable[[Screen], bool] | None = None
    # 分享浮层检测（短剧 share_panel 规则）
    share_panel_detector: Callable[[Screen], bool] | None = None

    # 未知弹窗兜底：任务中心允许点视觉圆形 X；福利中心不盲点
    unknown_rule: PopupRule | None = None
    unknown_detector: Callable[[Screen], bool] | None = None

    # 视觉模式：None 关闭；close_circle=任务中心；template=福利中心
    visual_mode: str | None = None
    visual_default: bool = False
    template_dir: Path | str | None = None
    template_threshold: float = 20.0
    dim_min_ratio: float = 0.25

    # 无 CloseButtonOverlay 时的关闭控件定位钩子（返回 bounds 或带 bounds 的节点）
    label_close: Callable[[Screen], object] | None = None
    anonymous_close: Callable[[Screen], object] | None = None

    def __post_init__(self):
        if not self.display_name:
            object.__setattr__(self, "display_name", self.name)


UNKNOWN_POPUP_RULE = PopupRule(key="unknown_popup", close=())


def short_labels(screen: Screen, exclude_rids=(), max_len: int = _SHORT_LABEL_MAX
                 ) -> set[str]:
    """界面短文案集合（排除正文/任务列表长文本，避免误当弹窗锚点）。"""
    labels = set()
    for node in screen.nodes:
        if node.rid in exclude_rids:
            continue
        label = (node.text or node.desc or "").strip()
        if label and len(label) <= max_len:
            labels.add(label)
    return labels


def _find_by_text(screen: Screen, texts,
                  clickable_only: bool = False) -> Node | None:
    if screen is None or not texts:
        return None
    for text in texts:
        for node in screen.nodes:
            if not node.bounds:
                continue
            if clickable_only and not node.clickable:
                continue
            if (text in ((node.text or "").strip(),
                         (node.desc or "").strip())):
                return node
    return None


def _find_by_rid(screen: Screen, rids) -> Node | None:
    if screen is None or not rids:
        return None
    for node in screen.nodes:
        if node.bounds and node.rid in rids:
            return node
    return None


def find_confirm_node(screen: Screen, rule: PopupRule,
                      purpose: str = "keep") -> Node | None:
    """规则命中的确认按钮节点（优先 resource-id，其次文案；有 bounds 才取）。"""
    if screen is None:
        return None
    node = _find_by_rid(screen, rule.confirm_rids)
    if node is not None:
        return node
    return _find_by_text(screen, rule.effective_confirm_texts(purpose),
                         clickable_only=rule.confirm_clickable)


def _sibling_click_bounds(elem) -> Bounds | None:
    """取兄弟节点自身的 bounds；不可点击时优先用子树里最小的可点击节点。"""
    own = parse_bounds(elem.attrib.get("bounds", ""))
    if elem.attrib.get("clickable") == "true" and own:
        return own
    best = None
    for node in elem.iter():
        if node is elem or node.attrib.get("clickable") != "true":
            continue
        bounds = parse_bounds(node.attrib.get("bounds", ""))
        if bounds is None:
            continue
        area = max(0, bounds[2] - bounds[0]) * max(0, bounds[3] - bounds[1])
        if best is None or area < best[0]:
            best = (area, bounds)
    if best is not None:
        return best[1]
    if own:
        return own
    for node in elem.iter():
        bounds = parse_bounds(node.attrib.get("bounds", ""))
        if bounds:
            return bounds
    return None


def find_parent_sibling_close(screen: Screen,
                              anchor_text: str,
                              exclude_ancestor_classes: tuple[str, ...] = ()
                              ) -> Bounds | None:
    """按「锚点文本的父节点的兄弟节点是关闭按钮」定位关闭控件 bounds。

    适用结构：标题节点 ``<parent><text>锚点</text></parent>`` 与关闭按钮
    同属一个父布局（即标题父节点的兄弟节点就是关闭按钮）。按 XML 层级
    精确定位，不依赖坐标或文案猜测：多个兄弟时优先可点击/图片类/无文案
    且位于锚点右上方的节点（关闭按钮通常在标题右上方，弹窗横幅/卡片
    面积更大但不在右上方位）。
    """
    if screen is None or not anchor_text:
        return None
    xml = getattr(screen, "xml", "") or ""
    if not xml:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        log.debug("弹窗 XML 解析失败（忽略）: %s", e)
        return None

    parent_map = {child: parent for parent in root.iter() for child in parent}
    anchor = None
    for elem in root.iter():
        if _inside_excluded_ancestor(elem, parent_map,
                                     exclude_ancestor_classes):
            continue
        text = (elem.attrib.get("text") or "").strip()
        desc = (elem.attrib.get("content-desc") or "").strip()
        if anchor_text in (text, desc) or anchor_text in text:
            anchor = elem
            break
    if anchor is None:
        return None
    parent = parent_map.get(anchor)
    if parent is None:
        return None
    grandparent = parent_map.get(parent)
    if grandparent is None:
        return None

    anchor_bounds = parse_bounds(anchor.attrib.get("bounds", ""))
    anchor_cx = anchor_cy = None
    if anchor_bounds:
        anchor_cx = (anchor_bounds[0] + anchor_bounds[2]) / 2.0
        anchor_cy = (anchor_bounds[1] + anchor_bounds[3]) / 2.0

    best = None
    for sibling in list(grandparent):
        if sibling is parent:
            continue
        bounds = _sibling_click_bounds(sibling)
        if bounds is None:
            continue
        x1, y1, x2, y2 = bounds
        if x2 <= x1 or y2 <= y1:
            continue
        cls = sibling.attrib.get("class", "")
        clickable = sibling.attrib.get("clickable") == "true"
        label = ((sibling.attrib.get("text") or "")
                 + (sibling.attrib.get("content-desc") or "")).strip()
        score = 0
        if clickable:
            score += 4
        if cls in ("android.widget.ImageView", "android.widget.Image",
                   "android.widget.ImageButton"):
            score += 3
        if not label:
            score += 2
        if anchor_cx is not None:
            cx = (x1 + x2) / 2.0
            cy = (y1 + y2) / 2.0
            if cx > anchor_cx:
                score += 1
            if cy < anchor_cy:
                score += 1
        area = max(0, x2 - x1) * max(0, y2 - y1)
        key = (score, -area)
        if best is None or key > best[0]:
            best = (key, bounds)
    return best[1] if best else None


def _enclosing_clickable_bounds(screen: Screen,
                                node: Node) -> Bounds | None:
    """节点本身或包住它的最小可点击容器 bounds（按钮文案在不可点击 TextView 里时用）。"""
    if node is None or not node.bounds:
        return None
    if node.clickable:
        return node.bounds
    x1, y1, x2, y2 = node.bounds
    best = None
    for other in screen.nodes:
        if not other.clickable or not other.bounds:
            continue
        ox1, oy1, ox2, oy2 = other.bounds
        if ox1 <= x1 and oy1 <= y1 and x2 <= ox2 and y2 <= oy2:
            area = max(0, ox2 - ox1) * max(0, oy2 - oy1)
            if best is None or area < best[0]:
                best = (area, other.bounds)
    return best[1] if best is not None else node.bounds


def find_centered_close(screen: Screen, width: int, height: int,
                        rule: PopupRule) -> Bounds | None:
    """屏幕下半部、水平居中的无文案方形图标（红包弹窗底部 X）。"""
    best = None
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        if node.text or node.desc or node.rid:
            continue
        if rule.close_classes and node.cls not in rule.close_classes:
            continue
        x1, y1, x2, y2 = node.bounds
        bw, bh = x2 - x1, y2 - y1
        if not (rule.close_min_px <= bw <= rule.close_max_px):
            continue
        if not (rule.close_min_px <= bh <= rule.close_max_px):
            continue
        if abs(bw - bh) > max(bw, bh) * 0.25:
            continue
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        if abs(cx - width / 2.0) > width * rule.center_x_max_offset_ratio:
            continue
        if cy < height * rule.center_x_min_y_ratio:
            continue
        area = bw * bh
        if best is None or area < best[0]:
            best = (area, node.bounds)
    return best[1] if best else None


def close_tap_point(screen: Screen, rule: PopupRule) -> tuple[int, int]:
    """优先找弹窗标题上方的匿名可点击 X 节点中心；找不到退回比例坐标。"""
    xr, yr = rule.relative_tap or (0.0, 0.0)
    title_y1 = None
    title_x2 = None
    for node in screen.nodes:
        label = (node.text or node.desc or "").strip()
        if (node.bounds
                and any(a in label for a in rule.anchors)):
            title_y1 = node.bounds[1]
            title_x2 = node.bounds[2]
            break

    if title_y1 is not None:
        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            x1, y1, x2, y2 = node.bounds
            bw, bh = x2 - x1, y2 - y1
            if ((node.text or node.desc or node.rid)
                    or not (rule.close_tap_min_px <= bw <= rule.close_tap_max_px
                            and rule.close_tap_min_px <= bh
                            <= rule.close_tap_max_px)):
                continue
            if y2 > title_y1 or y1 < title_y1 - rule.close_tap_title_above:
                continue
            if (title_x2 is not None
                    and x2 < title_x2 - rule.close_tap_title_left):
                continue
            if best is None or (x1 + y1) > (best.bounds[0] + best.bounds[1]):
                best = node
        if best is not None:
            bx1, by1, bx2, by2 = best.bounds
            return ((bx1 + bx2) // 2, (by1 + by2) // 2)

    try:
        w, h = screen.nodes[0].bounds[2], screen.nodes[0].bounds[3]
        if w < 720:
            raise ValueError("root too small")
    except Exception:
        w, h = 1080, 2310
    return (int(round(w * xr)), int(round(h * yr)))


def _bounds_of(value) -> Bounds | None:
    """把 bounds 元组 / 带 bounds 的节点统一成 bounds；没有返回 None。"""
    if value is None:
        return None
    if isinstance(value, tuple) and len(value) == 4:
        return value
    bounds = getattr(value, "bounds", None)
    if isinstance(bounds, tuple) and len(bounds) == 4:
        return bounds
    return None


class PopupGuard:
    """规则驱动的弹窗守卫：检测 + 按策略关闭 + 验证 + 连续清理。"""

    key = "popup_guard"

    def __init__(self, device, scope: PopupScope, rules=(), *,
                 close_button=None, vision=None, incident=None):
        self.device = device
        self.scope = scope
        self.rules = tuple(sorted(rules, key=lambda r: r.priority))
        self.close_button = close_button
        self.incident = incident
        self._vision = vision
        self.last_cleared: list[str] = []
        self.last_cleared_count = 0
        self._back_disabled: set[str] = set()
        self._strategies = self._build_strategies()

    def _build_strategies(self):
        return {
            "confirm": self._strategy_confirm,
            "confirm_rid": self._strategy_confirm_rid,
            "parent_sibling": self._strategy_parent_sibling,
            "positive_rid": self._strategy_confirm_rid,
            "label": self._strategy_label,
            "close_view": self._strategy_close_view,
            "anonymous": self._strategy_anonymous,
            "visual_x": self._strategy_visual_x,
            "center_x": self._strategy_center_x,
            "close_tap": self._strategy_close_tap,
            "relative_tap": self._strategy_relative_tap,
            "back": self._strategy_back,
        }

    # ---------- 检测 ----------
    def detect(self, screen: Screen = None, purpose: str = "keep",
               visual: bool = None) -> PopupMatch | None:
        """只读检查当前快照是否命中弹窗规则。"""
        if (not self.rules and self.scope.unknown_detector is None
                and self.scope.visual_mode != "close_circle"):
            return None
        screen = screen or self._snapshot()
        if screen is None:
            return None
        pkg = getattr(screen, "pkg", "")
        if (self.scope.package and pkg
                and pkg != self.scope.package):
            return None
        if self._excluded(screen):
            return None

        for rule in self.rules:
            if not rule.enabled:
                continue
            if rule.matches_xml(screen, purpose=purpose, scope=self.scope):
                node = find_confirm_node(screen, rule, purpose)
                return PopupMatch(
                    rule, "xml",
                    confirm_bounds=node.bounds if node is not None else None,
                    purpose=purpose)

        if visual is None:
            visual = self.scope.visual_default
        match = self._detect_visual(screen, purpose=purpose, visual=visual)
        if match is not None:
            return match
        # 未知遮挡层判定不依赖视觉模式/截图开关（福利中心守卫语义）
        if self.scope.unknown_detector is not None:
            try:
                if self.scope.unknown_detector(screen):
                    return PopupMatch(
                        self.scope.unknown_rule or UNKNOWN_POPUP_RULE,
                        "unknown", purpose=purpose)
            except Exception as e:
                log.debug("未知弹窗判定失败（忽略）: %s", e)
        return None

    def _detect_visual(self, screen: Screen, purpose: str = "keep",
                       visual: bool = False) -> PopupMatch | None:
        mode = self.scope.visual_mode
        if mode == "close_circle":
            if not visual:
                return None
            image = self._safe_image(screen)
            if image is None:
                return None
            bounds = self._find_visual_close(image)
            if bounds is not None:
                rule = self._match_template_rule(image)
                if rule is None:
                    rule = self.scope.unknown_rule
                if rule is None:
                    return None
                return PopupMatch(rule, "visual_close",
                                  close_bounds=bounds, purpose=purpose)
            if self._looks_dimmed(image):
                rule = self._match_template_rule(image)
                if rule is not None:
                    return PopupMatch(rule, "template", purpose=purpose)
            return None

        if mode == "template":
            if visual:
                image = self._safe_image(screen)
                if image is not None:
                    rule = self._match_template_rule(image)
                    if rule is not None:
                        return PopupMatch(rule, "template", purpose=purpose)
            return None
        return None

    def _safe_image(self, screen: Screen):
        try:
            return screen.ensure_image(self.device)
        except Exception as e:
            log.debug("弹窗视觉识别跳过（截图失败）: %s", e)
            return None

    def _find_visual_close(self, image) -> Bounds | None:
        finder = getattr(self._vision, "find_close_circle", None)
        if finder is None:
            return None
        try:
            return finder(image)
        except Exception as e:
            log.debug("弹窗圆形 X 识别失败（忽略）: %s", e)
            return None

    def _match_template_rule(self, image) -> PopupRule | None:
        matcher = getattr(self._vision, "match_template", None)
        if matcher is None:
            return None
        for rule in self.rules:
            if not rule.enabled:
                continue
            path = self._template_path(rule)
            if path is None or not path.exists():
                continue
            threshold = (rule.threshold if rule.threshold is not None
                         else self.scope.template_threshold)
            try:
                if matcher(image, str(path), threshold):
                    log.debug("弹窗模板命中: %s", rule.key)
                    return rule
            except Exception as e:
                log.debug("弹窗模板匹配失败（%s）: %s", rule.key, e)
        return None

    def _template_path(self, rule: PopupRule) -> Path | None:
        if not rule.template:
            return None
        path = Path(rule.template)
        if path.is_absolute():
            return path
        if self.scope.template_dir is not None:
            return Path(self.scope.template_dir) / path
        return path

    def _looks_dimmed(self, image) -> bool:
        """画面是否有大范围压暗遮罩（无标准 X 的弹窗兜底门槛）。"""
        try:
            thumb = image.convert("L").resize((135, 289))
            pixels = thumb.tobytes()
            dark = sum(1 for value in pixels if value < 60)
            return (bool(pixels)
                    and dark / len(pixels) >= self.scope.dim_min_ratio)
        except Exception:
            return False

    def _excluded(self, screen: Screen) -> bool:
        if self.scope.exclude is None:
            return False
        try:
            return bool(self.scope.exclude(screen))
        except Exception as e:
            log.debug("弹窗排除判定失败（忽略）: %s", e)
            return False

    # ---------- 关闭 ----------
    def dismiss(self, match_or_screen=None, purpose: str = "keep",
                screen: Screen = None) -> bool:
        """按规则策略顺序关闭一个弹窗；点击后必须验证弹窗消失。"""
        match = match_or_screen
        fallback_screen = screen
        if isinstance(match_or_screen, Screen):
            fallback_screen = match_or_screen
        if match is None or isinstance(match_or_screen, Screen):
            match = self.detect(match_or_screen, purpose=purpose)
        if match is None:
            return False
        rule = match.rule
        purpose = match.purpose or purpose
        strategies = rule.effective_close(purpose)
        for strategy in strategies:
            if strategy == "back":
                if not rule.back_safe or rule.key in self._back_disabled:
                    continue
            if strategy == "relative_tap" and not rule.relative_tap:
                continue

            current = self._snapshot() or fallback_screen
            if not self._perform(strategy, match, current):
                continue

            time.sleep(self.scope.timings.click_wait)

            must_stay = self.scope.require_stay_on_page or strategy == "back"
            if must_stay and not self._still_on_page():
                if strategy == "back":
                    self._back_disabled.add(rule.key)
                log.warning("弹窗「%s」策略 %s 后离开目标页面", match.key,
                            strategy)
                if self.scope.require_stay_on_page:
                    return False
                continue

            if self._wait_gone(match):
                if (self.scope.require_stay_on_page
                        and not self._still_on_page()):
                    if strategy == "back":
                        self._back_disabled.add(rule.key)
                    log.warning("弹窗「%s」策略 %s 关闭过程中离开目标页面",
                                match.key, strategy)
                    return False
                log.info("弹窗「%s」已通过策略 %s 关闭", match.key, strategy)
                return True
            log.warning("弹窗「%s」策略 %s 点击后仍存在，尝试下一策略",
                        match.key, strategy)
        return False

    def _perform(self, strategy: str, match: PopupMatch,
                 screen: Screen | None) -> bool:
        """执行单个关闭策略；返回是否真的发出了动作。"""
        handler = self._strategies.get(strategy)
        if handler is None:
            log.debug("未知弹窗关闭策略: %s", strategy)
            return False
        try:
            return bool(handler(match, screen))
        except Exception as e:
            log.debug("弹窗关闭策略 %s 执行失败（忽略）: %s", strategy, e)
            return False

    def _strategy_confirm(self, match: PopupMatch,
                          screen: Screen | None) -> bool:
        if screen is None:
            return False
        node = _find_by_text(
            screen, match.rule.effective_confirm_texts(match.purpose),
            clickable_only=match.rule.confirm_clickable)
        if node is None:
            return False
        label = (node.text or node.desc or "").strip()
        bounds = node.bounds
        if match.rule.confirm_enclosing:
            bounds = _enclosing_clickable_bounds(screen, node) or bounds
        log.info("  点击弹窗确认按钮「%s」@ %s", label, bounds)
        self.device.click_bounds(bounds)
        return True

    def _strategy_confirm_rid(self, match: PopupMatch,
                              screen: Screen | None) -> bool:
        if screen is None:
            return False
        node = _find_by_rid(screen, match.rule.confirm_rids)
        if node is None:
            return False
        label = (node.text or node.desc or "").strip()
        log.info("  点击弹窗确认控件「%s」(%s) @ %s",
                 label, node.rid.split("/")[-1], node.bounds)
        self.device.click_bounds(node.bounds)
        return True

    def _strategy_parent_sibling(self, match: PopupMatch,
                                 screen: Screen | None) -> bool:
        """锚点文本父节点的兄弟节点即关闭按钮（如「浏览内容领金币」弹窗 X）。"""
        if screen is None:
            return False
        for anchor in match.rule.anchors:
            bounds = find_parent_sibling_close(
                screen, anchor,
                exclude_ancestor_classes=match.rule.exclude_ancestor_classes)
            if bounds is None:
                continue
            log.info("  点击锚点「%s」父级兄弟关闭控件 @ %s", anchor, bounds)
            self.device.click_bounds(bounds)
            return True
        return False

    def _strategy_label(self, match: PopupMatch,
                        screen: Screen | None) -> bool:
        if screen is None:
            return False
        if self.close_button is not None:
            cand = self.close_button.find(
                screen=screen, kinds=("close_view", "label"))
            if cand is None:
                return False
            self.close_button.click(cand)
            return True
        if self.scope.label_close is not None:
            bounds = _bounds_of(self.scope.label_close(screen))
            if bounds is None:
                return False
            log.info("  点击关闭控件 @ %s", bounds)
            self.device.click_bounds(bounds)
            return True
        return False

    def _strategy_close_view(self, match: PopupMatch,
                             screen: Screen | None) -> bool:
        if screen is None or self.close_button is None:
            return False
        cand = self.close_button.find(
            screen=screen, kinds=("close_view",))
        if cand is None:
            return False
        self.close_button.click(cand)
        return True

    def _strategy_anonymous(self, match: PopupMatch,
                            screen: Screen | None) -> bool:
        if screen is None:
            return False
        if self.close_button is not None:
            cand = self.close_button.find(
                screen=screen, kinds=("anonymous",))
            if cand is None:
                return False
            self.close_button.click(cand)
            return True
        if self.scope.anonymous_close is not None:
            bounds = _bounds_of(self.scope.anonymous_close(screen))
            if bounds is None:
                return False
            log.info("  点击右上角关闭 X @ %s", bounds)
            self.device.click_bounds(bounds)
            return True
        return False

    def _strategy_visual_x(self, match: PopupMatch,
                           screen: Screen | None) -> bool:
        bounds = match.close_bounds
        if bounds is None:
            if screen is None:
                return False
            image = screen.ensure_image(self.device)
            bounds = self._find_visual_close(image)
        if bounds is None:
            return False
        log.info("  点击视觉关闭圆 X @ %s", bounds)
        self.device.click_bounds(bounds)
        return True

    def _window_size(self, screen: Screen | None = None) -> tuple[int, int]:
        """优先用设备窗口尺寸；测试替身缺失时按快照节点范围兜底。"""
        try:
            return self.device.window_size()
        except Exception:
            pass
        if screen is not None:
            w = max((n.bounds[2] for n in screen.nodes if n.bounds),
                    default=0)
            h = max((n.bounds[3] for n in screen.nodes if n.bounds),
                    default=0)
            if w and h:
                return w, h
        return 1080, 2310

    def _strategy_center_x(self, match: PopupMatch,
                           screen: Screen | None) -> bool:
        if screen is None:
            return False
        w, h = self._window_size(screen)
        bounds = find_centered_close(screen, w, h, match.rule)
        if bounds is None:
            return False
        log.info("  点击底部居中关闭 X @ %s", bounds)
        self.device.click_bounds(bounds)
        return True

    def _strategy_close_tap(self, match: PopupMatch,
                            screen: Screen | None) -> bool:
        if screen is None or not match.rule.relative_tap:
            return False
        pos = close_tap_point(screen, match.rule)
        log.info("  点击弹窗「%s」右上角关闭坐标 (%d, %d)",
                 match.key, pos[0], pos[1])
        self.device.tap(*pos)
        return True

    def _strategy_relative_tap(self, match: PopupMatch,
                               screen: Screen | None) -> bool:
        if not match.rule.relative_tap:
            return False
        w, h = self._window_size(screen)
        xr, yr = match.rule.relative_tap
        x, y = int(round(w * xr)), int(round(h * yr))
        log.info("  点击弹窗相对坐标 (%d, %d)", x, y)
        self.device.tap(x, y)
        return True

    def _strategy_back(self, match: PopupMatch,
                       screen: Screen | None) -> bool:
        log.info("  按返回键关闭弹窗「%s」", match.key)
        self.device.press_back()
        return True

    def _wait_gone(self, match: PopupMatch) -> bool:
        """点击后轮询验证弹窗是否消失。"""
        return timing.wait_until(
            lambda: not self._still_visible(match),
            self.scope.timings.verify_timeout,
            interval=self.scope.timings.poll_interval,
            desc=f"等待弹窗 {match.key} 消失")

    def _still_visible(self, match: PopupMatch,
                       screen: Screen = None) -> bool:
        screen = screen or self._snapshot()
        if screen is None:
            return False
        if (self.scope.package
                and getattr(screen, "pkg", "") != self.scope.package):
            return False
        if self._excluded(screen):
            return False
        if match.rule.matches_xml(screen, purpose=match.purpose,
                                  scope=self.scope):
            return True
        if match.source == "xml":
            return False
        if match.source == "visual_close":
            image = self._safe_image(screen)
            if image is None:
                return False
            return self._find_visual_close(image) is not None
        if match.source == "template":
            path = self._template_path(match.rule)
            if path is None or not path.exists():
                return False
            matcher = getattr(self._vision, "match_template", None)
            if matcher is None:
                return False
            try:
                image = screen.ensure_image(self.device)
                threshold = (match.rule.threshold
                             if match.rule.threshold is not None
                             else self.scope.template_threshold)
                return bool(matcher(image, str(path), threshold))
            except Exception as e:
                log.debug("弹窗消失验证模板匹配失败（忽略）: %s", e)
                return False
        if match.source == "unknown":
            if self.scope.unknown_detector is None:
                return False
            try:
                return bool(self.scope.unknown_detector(screen))
            except Exception:
                return False
        return False

    def _still_on_page(self) -> bool:
        screen = self._snapshot()
        if screen is None:
            return False
        if self.scope.still_on_page is not None:
            try:
                return bool(self.scope.still_on_page(screen))
            except Exception as e:
                log.debug("弹窗关闭后页面校验失败（忽略）: %s", e)
                return False
        if self.scope.package:
            return screen.pkg == self.scope.package
        return True

    # ---------- 清理 ----------
    def clear(self, screen: Screen = None, timeout: float = None,
              max_rounds: int = None, incident=None, purpose: str = "keep",
              settle: float = None, visual: bool = None) -> bool:
        """关闭当前页面上的阻断弹窗，直到没有命中弹窗或失败。

        返回 True 表示当前已无命中弹窗（包括本来就没有）；False 表示存在
        弹窗但所有策略都没关掉、超时或超过连续弹窗上限。
        """
        if (not self.rules and self.scope.unknown_detector is None
                and self.scope.visual_mode != "close_circle"):
            return True
        timings = self.scope.timings
        timeout = timings.clear_timeout if timeout is None else timeout
        max_rounds = timings.max_rounds if max_rounds is None else max_rounds
        settle = timings.settle if settle is None else settle
        self.last_cleared = []
        self.last_cleared_count = 0

        if settle > 0:
            time.sleep(settle)
            screen = None

        deadline = time.time() + timeout
        while True:
            screen = screen or self._snapshot()
            if screen is None:
                log.warning("%s清理无法采集屏幕快照", self.scope.display_name)
                return False
            match = self.detect(screen, purpose=purpose, visual=visual)
            if match is None:
                return True
            if time.time() > deadline:
                log.warning("%s清理超时（%.1fs）", self.scope.display_name,
                            timeout)
                self._capture_unresolved(match, "清理超时", incident=incident)
                return False
            if len(self.last_cleared) >= max_rounds:
                log.warning("连续关闭 %d 个%s后仍有新弹窗「%s」",
                            max_rounds, self.scope.display_name, match.key)
                self._capture_unresolved(match, "连续弹窗超过上限",
                                         incident=incident)
                return False

            log.info("检测到%s「%s」（来源：%s）",
                     self.scope.display_name, match.key, match.source)
            if not match.rule.close:
                log.warning("弹窗「%s」没有可用的关闭策略，不盲点，仅记录现场",
                            match.key)
                self._capture_unresolved(match, "未知弹窗，未匹配规则",
                                         incident=incident)
                return False
            if not self.dismiss(match, purpose=purpose, screen=screen):
                log.warning("%s「%s」无法关闭", self.scope.display_name,
                            match.key)
                self._capture_unresolved(match, "所有关闭策略失败",
                                         incident=incident)
                return False
            self.last_cleared.append(match.key)
            self.last_cleared_count = len(self.last_cleared)
            log.info("已关闭%s「%s」（本轮第 %d 个）",
                     self.scope.display_name, match.key,
                     self.last_cleared_count)
            screen = None

    # ---------- 事故现场 ----------
    def _capture_unresolved(self, match: PopupMatch, reason: str,
                            incident=None) -> None:
        recorder = incident or self.incident
        if recorder is None:
            return
        extra = {
            "popup_key": match.key,
            "popup_source": match.source,
            "purpose": match.purpose,
            "strategies": list(match.rule.effective_close(match.purpose)),
            "back_safe": match.rule.back_safe,
        }
        try:
            path = recorder.capture(
                f"{self.scope.incident_title}: {reason}",
                task=self.scope.incident_task,
                extra=extra)
            log.info("已保存弹窗事故现场: %s", path)
        except Exception as e:
            log.warning("保存弹窗事故现场失败（忽略）: %s", e)

    def _snapshot(self):
        try:
            return Screen.capture(self.device)
        except Exception as e:
            log.debug("弹窗守卫采集快照失败（忽略）: %s", e)
            return None
