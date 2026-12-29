# -*- coding: utf-8 -*-
"""快手「朋友」消息搜索、聊天记录与私信分享页面。

天天抽大奖任务的全部入口都在这里：

    底部「朋友」→ msg_search_btn → MessageSearchActivity（聊天记录搜索）
    → KwaiRnActivity（聊天记录命中列表）→ IMChatActivity（聊天卡片）
    → IMSharePanelActivity（私信分享好友面板）

本模块只负责识别、解析与页面动作；阶段编排在 tasks/lucky_draw.py。
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId
from .tabs import bottom_tab_node, screen_height

log = logging.getLogger(__name__)

_RECORD_SUFFIX_RE = re.compile(config.LUCKY_DRAW_CHAT_RECORD_SUFFIX_RE)
_TODAY_TIME_RE = re.compile(config.LUCKY_DRAW_TODAY_TIME_RE)
_OTHER_TIME_RE = re.compile(
    r"^(?:昨天|前天|星期[一二三四五六日天]|\d{1,2}-\d{1,2}"
    r"|\d{4}-\d{2}-\d{2})(?:\s+\d{1,2}:\d{2})?$")


def normalize_name(text: str) -> str:
    """用户名归一化：全半角、大小写与空白差异不影响匹配。"""
    value = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(value.split())


def _node_text(node) -> str:
    return (node.text or node.desc or "").strip()


def _contains(parent, child, pad: int = 2) -> bool:
    if not parent.bounds or not child.bounds:
        return False
    px1, py1, px2, py2 = parent.bounds
    cx1, cy1, cx2, cy2 = child.bounds
    return (cx1 >= px1 - pad and cy1 >= py1 - pad
            and cx2 <= px2 + pad and cy2 <= py2 + pad)


def _children(screen: Screen, container) -> list:
    if not container.bounds:
        return []
    return [n for n in screen.nodes
            if n is not container and n.bounds and _contains(container, n)]


def _is_today_time(text: str) -> bool:
    return bool(_TODAY_TIME_RE.fullmatch((text or "").strip()))


def _is_time_text(text: str) -> bool:
    value = (text or "").strip()
    return _is_today_time(value) or bool(_OTHER_TIME_RE.fullmatch(value))


# ---------------------------------------------------------------- 页面识别
def is_friends_page(screen: Screen) -> bool:
    if screen.pkg != config.APP_PACKAGE:
        return False
    return screen.find_rid(config.LUCKY_DRAW_FRIENDS_SEARCH_RID) is not None


def is_message_search(screen: Screen) -> bool:
    return (screen.pkg == config.APP_PACKAGE
            and config.LUCKY_DRAW_MESSAGE_SEARCH_ACTIVITY in screen.activity)


def is_chat_search(screen: Screen) -> bool:
    return (screen.pkg == config.APP_PACKAGE
            and config.LUCKY_DRAW_CHAT_SEARCH_ACTIVITY in screen.activity
            and screen.contains_text(config.LUCKY_DRAW_CHAT_RECORD_HEADER))


def is_im_chat(screen: Screen) -> bool:
    return (screen.pkg == config.APP_PACKAGE
            and config.LUCKY_DRAW_IM_CHAT_ACTIVITY in screen.activity)


def is_im_share(screen: Screen) -> bool:
    return (screen.pkg == config.APP_PACKAGE
            and config.LUCKY_DRAW_IM_SHARE_ACTIVITY in screen.activity)


def is_share_sheet(screen: Screen) -> bool:
    if screen.pkg != config.APP_PACKAGE:
        return False
    return (screen.contains_text(config.LUCKY_DRAW_SHARE_SHEET_TITLE)
            or screen.find_rid(config.LUCKY_DRAW_SHARE_CLOSE_RID) is not None)


def find_friends_search_button(screen: Screen):
    return screen.find_rid(config.LUCKY_DRAW_FRIENDS_SEARCH_RID)


def find_private_message_button(screen: Screen):
    """分享面板里的「私信朋友」按钮：返回可点击容器（优先 share_to_layout）。"""
    label = screen.find_text(config.LUCKY_DRAW_SHARE_SHEET_FRIEND)
    if label is None or not label.bounds:
        return None
    # 找到包含该文案的可点击容器（share_to_layout）
    containers = []
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        if _contains(node, label):
            containers.append(node)
    if containers:
        return min(containers, key=lambda n: (n.bounds[2] - n.bounds[0])
                   * (n.bounds[3] - n.bounds[1]))
    return label


# ---------------------------------------------------------------- 结果解析
@dataclass(frozen=True)
class ChatRecordRow:
    name: str
    count: int
    bounds: tuple[int, int, int, int]


@dataclass(frozen=True)
class ChatHitRow:
    sender: str
    time_text: str
    message: str
    bounds: tuple[int, int, int, int]
    is_today: bool


@dataclass(frozen=True)
class ShareRow:
    name: str
    button_text: str
    button_bounds: tuple[int, int, int, int]
    name_bounds: tuple[int, int, int, int]


def _smallest_clickable_container(screen: Screen, child):
    """包含 ``child`` 的最小可点击容器；排除全屏根节点。"""
    if not child.bounds:
        return None
    candidates = []
    for node in screen.nodes:
        if node is child or not node.clickable or not node.bounds:
            continue
        if not _contains(node, child):
            continue
        x1, y1, x2, y2 = node.bounds
        area = max(0, x2 - x1) * max(0, y2 - y1)
        if area <= 0:
            continue
        candidates.append((area, node))
    if not candidates:
        return None
    return min(candidates, key=lambda item: item[0])[1]


def parse_chat_record_rows(screen: Screen) -> list[ChatRecordRow]:
    """MessageSearchActivity「聊天记录」分区：用户名 + N条相关聊天记录。"""
    rows: list[ChatRecordRow] = []
    seen = set()
    for count_node in screen.nodes:
        m = _RECORD_SUFFIX_RE.search(count_node.text or "")
        if not m or not count_node.bounds:
            continue
        container = _smallest_clickable_container(screen, count_node)
        if container is None or container.bounds in seen:
            continue
        children = _children(screen, container)
        name = ""
        for child in children:
            text = (child.text or "").strip()
            if not text or child is count_node:
                continue
            if _RECORD_SUFFIX_RE.search(text):
                continue
            if text == config.LUCKY_DRAW_CHAT_RECORD_HEADER:
                continue
            name = text
            break
        if not name:
            continue
        seen.add(container.bounds)
        rows.append(ChatRecordRow(name, int(m.group(1)), container.bounds))
    rows.sort(key=lambda r: r.bounds[1])
    return rows


def parse_chat_hit_rows(screen: Screen) -> list[ChatHitRow]:
    """KwaiRnActivity 聊天记录命中列表。"""
    rows: list[ChatHitRow] = []
    seen = set()
    for time_node in screen.nodes:
        if not _is_time_text(time_node.text) or not time_node.bounds:
            continue
        container = _smallest_clickable_container(screen, time_node)
        if container is None or container.bounds in seen:
            continue
        children = [c for c in _children(screen, container)
                    if (c.text or "").strip()]
        others = [c for c in children if c is not time_node]
        others.sort(key=lambda n: (n.bounds[1], n.bounds[0]))
        sender = (others[0].text or "").strip() if others else ""
        message = " ".join((c.text or "").strip()
                           for c in others[1:] if (c.text or "").strip())
        if not sender:
            continue
        seen.add(container.bounds)
        time_text = (time_node.text or "").strip()
        rows.append(ChatHitRow(
            sender=sender,
            time_text=time_text,
            message=message,
            bounds=container.bounds,
            is_today=_is_today_time(time_text),
        ))
    rows.sort(key=lambda r: r.bounds[1])
    return rows


def parse_share_rows(screen: Screen) -> list[ShareRow]:
    """IMSharePanelActivity 分享好友列表行。"""
    names = [n for n in screen.nodes
             if n.rid == config.LUCKY_DRAW_SHARE_ITEM_NAME_RID
             and n.bounds and (n.text or "").strip()]
    buttons = [n for n in screen.nodes
               if n.rid == config.LUCKY_DRAW_SHARE_ITEM_BUTTON_RID
               and n.bounds and (n.text or "").strip()]
    height = screen_height(screen)
    rows: list[ShareRow] = []
    for name_node in names:
        nx1, ny1, nx2, ny2 = name_node.bounds
        ncy = (ny1 + ny2) / 2.0
        best = None
        best_dy = None
        for btn in buttons:
            bx1, by1, bx2, by2 = btn.bounds
            bcy = (by1 + by2) / 2.0
            if bx1 <= nx1:
                continue
            dy = abs(bcy - ncy)
            if dy > height * 0.10:
                continue
            if best is None or dy < best_dy:
                best = btn
                best_dy = dy
        if best is None:
            continue
        rows.append(ShareRow(
            name=(name_node.text or "").strip(),
            button_text=(best.text or "").strip(),
            button_bounds=best.bounds,
            name_bounds=name_node.bounds,
        ))
    rows.sort(key=lambda r: r.name_bounds[1])
    return rows


def find_share_row(rows: list[ShareRow], name: str):
    """按用户名取命中行；重复层时取最上面（搜索浮层）的一行。"""
    target = normalize_name(name)
    matches = [r for r in rows if normalize_name(r.name) == target]
    if not matches:
        return None
    return min(matches, key=lambda r: r.name_bounds[1])


def find_chat_card(screen: Screen, keyword: str, time_text: str = ""):
    """在聊天页定位抽奖卡片（message_wrapper）。

    优先找 ``time_text``（今天的时间，如 15:42）之后的第一张卡片；
    找不到时退回到可见区域最上方的卡片。
    """
    cards = []
    for node in screen.nodes:
        if node.rid != config.LUCKY_DRAW_CHAT_CARD_RID:
            continue
        if not node.clickable or not node.bounds:
            continue
        children = _children(screen, node)
        title = " ".join((c.text or "") for c in children
                         if (c.text or "").strip())
        if keyword and keyword not in title:
            continue
        cards.append(node)
    if not cards:
        return None
    cards.sort(key=lambda n: n.bounds[1])

    if time_text:
        wanted = "".join((time_text or "").split())
        time_nodes = [n for n in screen.nodes
                      if n.rid == config.LUCKY_DRAW_CHAT_TIME_RID
                      and n.bounds
                      and "".join((n.text or "").split()) == wanted]
        for tnode in sorted(time_nodes, key=lambda n: n.bounds[1]):
            below = [c for c in cards if c.bounds[1] >= tnode.bounds[3] - 4]
            if below:
                return below[0]

    height = screen_height(screen)
    top = height * 0.04
    bottom = height * 0.93
    visible = [c for c in cards
               if c.bounds[1] >= top and c.bounds[3] <= bottom]
    if visible:
        return visible[0]
    return cards[0]


# ---------------------------------------------------------------- 模块
class FriendsModule(BaseModule):
    id = ModuleId.FRIENDS
    priority = 59

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_friends_page(screen):
            return None
        return ModuleMatch(
            self.id, 58,
            [f"rid:{config.LUCKY_DRAW_FRIENDS_SEARCH_RID}"])

    def leave_step(self, nav) -> bool:
        screen = nav.snapshot()
        tab = bottom_tab_node(screen, config.LUCKY_DRAW_START_TAB)
        if tab is not None:
            log.info("从「朋友」页切换到「%s」", config.LUCKY_DRAW_START_TAB)
            nav.device.click_bounds(tab.bounds)
            time.sleep(1.5)
            return True
        nav.device.press_back()
        time.sleep(1.0)
        return True


class MessageSearchModule(BaseModule):
    id = ModuleId.MESSAGE_SEARCH
    priority = 64

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_message_search(screen):
            return None
        return ModuleMatch(
            self.id, 64,
            [f"activity:{config.LUCKY_DRAW_MESSAGE_SEARCH_ACTIVITY}"])

    def leave_step(self, nav) -> bool:
        nav.device.press_back()
        time.sleep(1.0)
        return True


class ChatSearchModule(BaseModule):
    id = ModuleId.CHAT_SEARCH
    priority = 64

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_chat_search(screen):
            return None
        return ModuleMatch(
            self.id, 64,
            [f"activity:{config.LUCKY_DRAW_CHAT_SEARCH_ACTIVITY}",
             f"text:{config.LUCKY_DRAW_CHAT_RECORD_HEADER}"])

    def leave_step(self, nav) -> bool:
        nav.device.press_back()
        time.sleep(1.0)
        return True


class ImChatModule(BaseModule):
    id = ModuleId.IM_CHAT
    priority = 64

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_im_chat(screen):
            return None
        return ModuleMatch(
            self.id, 64,
            [f"activity:{config.LUCKY_DRAW_IM_CHAT_ACTIVITY}"])

    def leave_step(self, nav) -> bool:
        nav.device.press_back()
        time.sleep(1.0)
        return True


class ImShareModule(BaseModule):
    id = ModuleId.IM_SHARE
    priority = 64

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_im_share(screen):
            return None
        return ModuleMatch(
            self.id, 64,
            [f"activity:{config.LUCKY_DRAW_IM_SHARE_ACTIVITY}"])

    def leave_step(self, nav) -> bool:
        nav.device.press_back()
        time.sleep(1.0)
        return True


# ---------------------------------------------------------------- 页面门面
class FriendsView:
    """朋友页 / 消息搜索 / 聊天 / 私信分享的操作门面。"""

    def __init__(self, device, nav, timeout: float = None,
                 poll_interval: float = None):
        self.device = device
        self.nav = nav
        self.timeout = (config.LUCKY_DRAW_ENTER_TIMEOUT
                        if timeout is None else timeout)
        self.poll_interval = (config.LUCKY_DRAW_POLL_INTERVAL
                              if poll_interval is None else poll_interval)

    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    def _is(self, predicate, timeout: float = None) -> bool:
        timeout = self.timeout if timeout is None else timeout
        return timing.wait_until(
            lambda: predicate(self.snapshot()), timeout,
            interval=self.poll_interval)

    def is_friends_page(self, screen=None) -> bool:
        return is_friends_page(screen or self.snapshot())

    def is_message_search(self, screen=None) -> bool:
        return is_message_search(screen or self.snapshot())

    def is_chat_search(self, screen=None) -> bool:
        return is_chat_search(screen or self.snapshot())

    def is_im_chat(self, screen=None) -> bool:
        return is_im_chat(screen or self.snapshot())

    def is_im_share(self, screen=None) -> bool:
        return is_im_share(screen or self.snapshot())

    def is_lucky_draw(self, screen=None) -> bool:
        from .lucky_draw import is_lucky_draw_page
        return is_lucky_draw_page(screen or self.snapshot())

    # ---------- 朋友页与搜索 ----------
    def ensure_friends_tab(self) -> bool:
        """从任意页面回到「朋友」标签。"""
        if self.is_friends_page():
            return True
        for _ in range(config.LUCKY_DRAW_BACK_MAX_ATTEMPTS):
            screen = self.snapshot()
            if is_friends_page(screen):
                return True
            if screen.pkg != config.APP_PACKAGE:
                try:
                    self.nav.ensure()
                except Exception:
                    pass
                continue
            tab = bottom_tab_node(screen, config.LUCKY_DRAW_FRIENDS_TAB)
            if tab is not None:
                log.info("点击底部「%s」标签 @ %s",
                         config.LUCKY_DRAW_FRIENDS_TAB, tab.bounds)
                self.device.click_bounds(tab.bounds)
                if self._is(is_friends_page, timeout=5.0):
                    return True
                continue
            self.device.press_back()
            time.sleep(0.8)
        return self.is_friends_page()

    def open_message_search(self) -> bool:
        if is_message_search(self.snapshot()):
            return True
        if not self.ensure_friends_tab():
            log.warning("未能进入「朋友」标签")
            return False
        screen = self.snapshot()
        btn = find_friends_search_button(screen)
        if btn is None:
            log.warning("未找到消息搜索按钮")
            return False
        log.info("点击消息搜索按钮 @ %s", btn.bounds)
        self.device.click_bounds(btn.bounds)
        return self._is(is_message_search)

    def search_chat_records(self, keyword: str) -> Screen:
        if not self.open_message_search():
            return self.snapshot()
        # 搜索页 EditText 默认聚焦；返回重搜时先点一下输入框确保聚焦
        screen = self.snapshot()
        edit = next((n for n in screen.nodes
                     if n.cls == "android.widget.EditText" and n.bounds), None)
        if edit is not None:
            self.device.click_bounds(edit.bounds)
            time.sleep(0.3)
        self.device.set_text(keyword)
        timing.wait_until(
            lambda: bool(parse_chat_record_rows(self.snapshot()))
            or self.snapshot().contains_text("全站搜"),
            self.timeout, interval=self.poll_interval)
        return self.snapshot()

    def chat_record_rows(self, screen=None) -> list[ChatRecordRow]:
        return parse_chat_record_rows(screen or self.snapshot())

    def find_chat_record(self, name: str, screen=None):
        target = normalize_name(name)
        for row in self.chat_record_rows(screen):
            if normalize_name(row.name) == target:
                return row
        return None

    def open_chat_record(self, row: ChatRecordRow) -> Screen:
        log.info("打开聊天记录搜索结果「%s」（%d条）",
                 row.name, row.count)
        self.device.click_bounds(row.bounds)
        self._is(is_chat_search)
        return self.snapshot()

    def chat_hit_rows(self, screen=None) -> list[ChatHitRow]:
        return parse_chat_hit_rows(screen or self.snapshot())

    def open_chat_hit(self, row: ChatHitRow) -> Screen:
        log.info("打开聊天命中记录 %s %s", row.sender, row.time_text)
        self.device.click_bounds(row.bounds)
        self._is(is_im_chat)
        return self.snapshot()

    def click_chat_card(self, keyword: str, time_text: str = "") -> bool:
        screen = self.snapshot()
        card = find_chat_card(screen, keyword, time_text=time_text)
        if card is None:
            log.warning("聊天页未找到包含「%s」的卡片", keyword)
            return False
        log.info("点击聊天卡片 @ %s", card.bounds)
        self.device.click_bounds(card.bounds)
        return self._is(self.is_lucky_draw)

    def back_to_message_search(self) -> bool:
        """从聊天/聊天搜索/活动页逐级返回 MessageSearchActivity。"""
        for _ in range(config.LUCKY_DRAW_BACK_MAX_ATTEMPTS):
            screen = self.snapshot()
            if is_message_search(screen):
                return True
            self.device.press_back()
            time.sleep(0.9)
        return is_message_search(self.snapshot())

    # ---------- 活动页入口 ----------
    def open_lucky_draw_page(self, keyword: str) -> bool:
        """通过任意聊天卡片打开自己的天天抽大奖活动页。"""
        if self.is_lucky_draw():
            return True
        if is_im_chat(self.snapshot()):
            return self.click_chat_card(keyword)
        if not self.ensure_friends_tab():
            return False
        if not self.open_message_search():
            return False
        screen = self.search_chat_records(keyword)
        records = self.chat_record_rows(screen)
        if not records:
            log.warning("消息搜索「%s」没有聊天记录结果", keyword)
            return False
        for row in records:
            self.open_chat_record(row)
            hits = self.chat_hit_rows()
            if not hits:
                log.warning("聊天「%s」没有命中记录", row.name)
                if not self.back_to_message_search():
                    break
                continue
            hit = hits[0]
            self.open_chat_hit(hit)
            if self.click_chat_card(keyword, time_text=hit.time_text):
                return True
            if not self.back_to_message_search():
                break
        return False

    def refresh_lucky_draw(self, keyword: str) -> bool:
        """活动页有缓存：退回聊天后重新点卡片刷新页面状态。"""
        if not self.is_lucky_draw():
            return self.open_lucky_draw_page(keyword)
        for _ in range(config.LUCKY_DRAW_BACK_MAX_ATTEMPTS):
            self.device.press_back()
            time.sleep(0.8)
            screen = self.snapshot()
            if is_im_chat(screen):
                return self.click_chat_card(keyword)
            if not is_lucky_draw_page_safe(screen):
                break
        return self.open_lucky_draw_page(keyword)

    # ---------- 分享面板 ----------
    def open_share_sheet(self) -> bool:
        from .lucky_draw import find_share_button
        screen = self.snapshot()
        button = find_share_button(screen)
        if button is None:
            log.warning("活动页未找到「邀好友得抽奖机会」按钮")
            return False
        log.info("点击「邀好友得抽奖机会」@ %s", button.bounds)
        self.device.click_bounds(button.bounds)
        return self._is(is_share_sheet)

    def tap_private_message(self) -> bool:
        screen = self.snapshot()
        button = find_private_message_button(screen)
        if button is None:
            log.warning("分享面板未找到「%s」",
                        config.LUCKY_DRAW_SHARE_SHEET_FRIEND)
            return False
        log.info("点击「%s」@ %s",
                 config.LUCKY_DRAW_SHARE_SHEET_FRIEND, button.bounds)
        self.device.click_bounds(button.bounds)
        return self._is(is_im_share)

    def _ensure_share_search(self) -> bool:
        screen = self.snapshot()
        if screen.find_rid(config.LUCKY_DRAW_SHARE_SEARCH_EDIT_RID) is not None:
            return True
        area = screen.find_rid(config.LUCKY_DRAW_SHARE_SEARCH_AREA_RID)
        if area is None:
            log.warning("私信分享面板未找到搜索框")
            return False
        self.device.click_bounds(area.bounds)
        return self._is(
            lambda s: s.find_rid(config.LUCKY_DRAW_SHARE_SEARCH_EDIT_RID)
            is not None)

    def share_rows(self, screen=None) -> list[ShareRow]:
        return parse_share_rows(screen or self.snapshot())

    def share_to_friend(self, name: str) -> str:
        """搜索并分享给指定好友；返回 shared/already/not_found/unconfirmed/unsupported。"""
        if not self._ensure_share_search():
            return "unconfirmed"
        self.device.set_text(name)
        target = normalize_name(name)

        def matched():
            rows = parse_share_rows(self.snapshot())
            return find_share_row(rows, target) is not None

        if not timing.wait_until(matched, self.timeout,
                                 interval=self.poll_interval):
            return "not_found"
        row = find_share_row(parse_share_rows(self.snapshot()), target)
        if row is None:
            return "not_found"
        if row.button_text == config.LUCKY_DRAW_SHARED_TEXT:
            return "already"
        if row.button_text != config.LUCKY_DRAW_SHARE_ACTION_TEXT:
            log.warning("好友「%s」分享按钮文案未定义: %r",
                        name, row.button_text)
            return "unsupported"
        log.info("分享给好友「%s」@ %s", name, row.button_bounds)
        self.device.click_bounds(row.button_bounds)

        def shared():
            current = find_share_row(parse_share_rows(self.snapshot()),
                                     target)
            return (current is not None
                    and current.button_text == config.LUCKY_DRAW_SHARED_TEXT)

        if timing.wait_until(shared, self.timeout,
                             interval=self.poll_interval):
            return "shared"
        return "unconfirmed"

    def clear_share_search(self) -> None:
        screen = self.snapshot()
        clear = screen.find_rid(config.LUCKY_DRAW_SHARE_SEARCH_CLEAR_RID)
        if clear is not None and clear.clickable:
            self.device.click_bounds(clear.bounds)
            time.sleep(0.5)
            return
        cancel = screen.find_rid(config.LUCKY_DRAW_SHARE_SEARCH_CANCEL_RID)
        if cancel is not None and cancel.clickable:
            self.device.click_bounds(cancel.bounds)
            time.sleep(0.5)

    def close_share_panel(self) -> bool:
        for _ in range(config.LUCKY_DRAW_BACK_MAX_ATTEMPTS):
            screen = self.snapshot()
            if is_lucky_draw_page_safe(screen):
                return True
            if is_im_share(screen):
                cancel = screen.find_rid(
                    config.LUCKY_DRAW_SHARE_SEARCH_CANCEL_RID)
                if cancel is not None and cancel.clickable:
                    self.device.click_bounds(cancel.bounds)
                    time.sleep(0.6)
                else:
                    self.device.press_back()
                    time.sleep(0.8)
                continue
            if is_share_sheet(screen):
                close = screen.find_rid(config.LUCKY_DRAW_SHARE_CLOSE_RID)
                if close is not None and close.clickable:
                    self.device.click_bounds(close.bounds)
                else:
                    self.device.press_back()
                time.sleep(0.8)
                continue
            self.device.press_back()
            time.sleep(0.8)
        return self.is_lucky_draw()


def is_lucky_draw_page_safe(screen: Screen) -> bool:
    from .lucky_draw import is_lucky_draw_page
    return is_lucky_draw_page(screen)
