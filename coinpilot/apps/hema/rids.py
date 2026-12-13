"""河马剧场 resource-id 查询辅助（兼容不同包名前缀）。"""
from __future__ import annotations

from ...screen import Node, Screen


def find_rid(screen: Screen | None, rid: str) -> Node | None:
    """按完整 rid 查节点；包名前缀不一致时按 ``:id/短名`` 兜底。"""
    if screen is None or not rid:
        return None
    for node in screen.nodes:
        if node.rid == rid:
            return node
    short = rid.rsplit("/", 1)[-1]
    if short and short != rid:
        for node in screen.nodes:
            if node.rid == short or node.rid.endswith(":id/" + short):
                return node
    return None


def has_rid(screen: Screen | None, rid: str) -> bool:
    return find_rid(screen, rid) is not None
