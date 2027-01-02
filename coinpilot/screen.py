# -*- coding: utf-8 -*-
"""统一界面快照：一次采集，多处复用。

重构前控件树解析有两套：``pages._iter_nodes`` 与 ``device._attr/_node_tags``。
本模块把它们收敛成一份：先 ``parse_nodes()`` 得到不可变节点列表，
识别器、页面对象和控件都查询同一份快照，避免同一决策内多次 dump 导致状态漂移。

快照默认不截图；只有视觉识别（进度环、起点按钮、奖励弹窗）需要时才调用
``ensure_image()`` 懒加载。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

from PIL import Image

_NODE_RE = re.compile(r"<node\b[^>]*>")
_NODE_TAG_RE = re.compile(r"<node\b[^>]*>|</node>")
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def _strip_foreign_nodes(xml: str, pkg: str) -> str:
    """从原始 dump 中移除不属于当前应用的 <node> 子树。

    uiautomator dump 会混入状态栏/导航栏等系统窗口节点；只删开始标签会
    留下孤立的 ``</node>`` 让 XML 无法解析（弹窗守卫的 XML 层级定位依赖
    ``ET.fromstring``），因此按子树整体剔除并保持结构完整。
    """
    out: list[str] = []
    pos = 0
    skip_start = None
    skip_depth = 0
    for match in _NODE_TAG_RE.finditer(xml):
        tag = match.group(0)
        if skip_start is not None:
            if tag == "</node>":
                skip_depth -= 1
                if skip_depth == 0:
                    out.append(xml[pos:skip_start])
                    pos = match.end()
                    skip_start = None
            elif not tag.rstrip().endswith("/>"):
                skip_depth += 1
            continue
        if tag == "</node>":
            continue
        node_pkg = re.search(r'\bpackage="([^"]*)"', tag)
        if node_pkg and node_pkg.group(1) and node_pkg.group(1) != pkg:
            if tag.rstrip().endswith("/>"):
                out.append(xml[pos:match.start()])
                pos = match.end()
            else:
                skip_start = match.start()
                skip_depth = 1
    if skip_start is not None:
        out.append(xml[pos:skip_start])
        pos = len(xml)
    out.append(xml[pos:])
    return "".join(out)

Bounds = tuple[int, int, int, int]


def parse_bounds(text: str) -> Optional[Bounds]:
    """解析 ``[x1,y1][x2,y2]``；格式不对返回 None。"""
    m = _BOUNDS_RE.search(text or "")
    if not m:
        return None
    return tuple(map(int, m.groups()))


@dataclass(frozen=True)
class Node:
    """无障碍树里的一个节点（只保留业务需要的字段）。"""

    text: str = ""
    desc: str = ""
    rid: str = ""
    cls: str = ""
    clickable: bool = False
    bounds: Optional[Bounds] = None
    package: str = ""

    @property
    def label(self) -> str:
        """content-desc 与 text 拼接后的可读标签。"""
        return (self.desc + " " + self.text).strip()

    @property
    def area(self) -> int:
        if not self.bounds:
            return 0
        x1, y1, x2, y2 = self.bounds
        return max(0, x2 - x1) * max(0, y2 - y1)


def parse_nodes(xml: str) -> tuple[Node, ...]:
    """把 uiautomator dump 解析成不可变节点元组（一次遍历）。"""
    nodes = []
    for m in _NODE_RE.finditer(xml or ""):
        attrs = dict(_ATTR_RE.findall(m.group(0)))
        nodes.append(Node(
            text=attrs.get("text", ""),
            desc=attrs.get("content-desc", ""),
            rid=attrs.get("resource-id", ""),
            cls=attrs.get("class", ""),
            clickable=attrs.get("clickable") == "true",
            bounds=parse_bounds(attrs.get("bounds", "")),
            package=attrs.get("package", ""),
        ))
    return tuple(nodes)


@dataclass
class Screen:
    """某一时刻的界面快照：包名、Activity、控件树，截图按需加载。"""

    pkg: str
    activity: str
    xml: str
    nodes: tuple[Node, ...]
    image: Optional[Image.Image] = None
    captured_at: float = 0.0

    def __post_init__(self):
        # uiautomator dump 会带上系统状态栏/导航栏节点（package 可能是
        # com.android.systemui 等）。它们的通知文案可能碰巧包含「任务中心」
        # 等业务锚点导致页面误识别，因此节点列表和原始 XML 都只保留当前
        # 应用自己的节点。测试节点/旧 dump 没有 package 属性时按应用节点处理。
        self.nodes = tuple(
            node for node in self.nodes
            if not node.package or node.package == self.pkg
        )
        if self.xml:
            self.xml = _strip_foreign_nodes(self.xml, self.pkg)

    # ---------- 采集 ----------
    @classmethod
    def capture(cls, device, image: bool = False) -> "Screen":
        """从设备采集一次快照。

        device 只需提供 ``app_current()`` / ``dump()`` / ``screenshot()``，
        测试时可以用假对象替代。
        """
        pkg, activity = device.app_current()
        xml = device.dump()
        img = device.screenshot() if image else None
        return cls(pkg, activity, xml, parse_nodes(xml), img, time.time())

    def ensure_image(self, device) -> Image.Image:
        """需要视觉识别时才截图；已有截图直接复用。"""
        if self.image is None:
            self.image = device.screenshot()
        return self.image

    # ---------- 查询 ----------
    def find_text(self, text: str, exact: bool = True) -> Optional[Node]:
        for n in self.nodes:
            if (n.text == text) if exact else (text in n.text):
                return n
        return None

    def find_rid(self, rid: str) -> Optional[Node]:
        for n in self.nodes:
            if n.rid == rid:
                return n
        return None

    def find_desc(self, desc: str, exact: bool = True) -> Optional[Node]:
        for n in self.nodes:
            if (n.desc == desc) if exact else (desc in n.desc):
                return n
        return None

    def find_desc_prefix(self, prefix: str, clickable: bool = True,
                         min_x: int = 0) -> Optional[Node]:
        """content-desc 以 prefix 开头的节点。

        clickable=True（默认）要求节点可点击；False 表示不限制（与原
        ``Device.find_bounds_prefix`` 语义一致）。
        """
        for n in self.nodes:
            if not n.desc.startswith(prefix):
                continue
            if clickable and not n.clickable:
                continue
            if n.bounds and n.bounds[0] >= min_x:
                return n
        return None

    def find_clickable_descs(self, min_x: int = 0) -> dict[str, Bounds]:
        """所有可点击且有 content-desc 的节点：{desc: bounds}（保留首次出现）。"""
        result: dict[str, Bounds] = {}
        for n in self.nodes:
            if not n.clickable or not n.desc or not n.bounds:
                continue
            if n.bounds[0] >= min_x:
                result.setdefault(n.desc, n.bounds)
        return result

    def joined_text(self, sep: str = "") -> str:
        """按出现顺序拼接所有非空 text（用于跨 TextView 的倒计时文案）。"""
        return sep.join(n.text for n in self.nodes if n.text)

    def contains_text(self, *hints: str) -> bool:
        """当前应用 dump 里是否出现任一文案（页面锚点判断用）。"""
        return any(h in self.xml for h in hints if h)

    def contains_node(self, *hints: str) -> bool:
        """同 ``contains_text``，语义化别名。"""
        return self.contains_text(*hints)
