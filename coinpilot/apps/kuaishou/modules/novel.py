# -*- coding: utf-8 -*-
"""小说频道 / 小说阅读页（看小说领金币任务的基础模块）。

入口与页面
    任务中心「看小说领金币」→「领福利」进入小说频道。频道页顶部横向排列
    三张福利卡片（签到 / 时长 / 阅读），顺序不固定、点击后会重排，支持左右
    滑动。模块提供两个独立操作：

    - ``NovelView.read_reading_progress()``：**只滑动不点击**，遍历三张卡片，
      从「时长」卡片解析服务端已读分钟（``已读XX分钟``）；
    - ``NovelView.claim_ready_rewards()``：横向滑动读取每张卡片状态（签到是否
      已签到、时长是否完成、阅读是否领取），逐个点击「立即领取」直到领完。

    卡片状态：
      - 签到：标题「今日签到领X金币」+ 立即领取（未签）→「明日签到领X金币」+
        明日再来（已签）；
      - 听小说：标题「再听N分钟可领X金币 / 已听N分钟可领X金币」，按钮「去听书」，
        阶段「1分钟 / 5分钟 / 15分钟」。也带「分钟」阶段，必须与阅读时长卡片
        分开识别，否则会覆盖掉真实看书进度；
      - 时长：标题「再看N分钟可领X金币」+ 去阅读（未达阶段）→「已看N分钟可领
        X金币」+ 立即领取（已达阶段）；阶段标签「已领 / 60分钟 / 120分钟」；
      - 阅读：标题「边看小说边赚金币」，有金币可领取时按钮「立即领取」，领取后
        变成「去阅读」，副标题变为「累计获得X金币」。

    首次进入频道可能盖一层「内容公示」公告弹窗（确认按钮「我知道了」），
    背景节点仍在无障碍树里但点击/滑动会被拦截，弹窗识别与关闭交给
    ``overlays/novel_popups.py`` 的规则守卫，``NovelView.clear_popups()``
    在卡片扫描和选书前自动清理。

    卡片在横向 RecyclerView 里自由滚动（不吸附），最左端再右滑会触发页面返回，
    因此扫描时先按剩余可见宽度小步回滚到最左，再慢速左滑到最右，确保每张卡片
    都完整经过屏幕。

统一交互
    ``NovelView`` 提供：
      - ``open_book()``：优先最近阅读，其次推荐小说，点一本书并等待阅读页；
      - ``turn_page()``：正文区域左滑翻下一页（「下一章」常驻，点它会跳章）；
      - ``enter_from_intro()``：推荐小说落在书籍介绍页时，左滑进入正文；
      - ``finished()``：页面出现「今日已完成 / 明天再来」等完成提示。

    阅读中途可能出现盖住正文中间区域的大面积广告，左滑会被广告吞掉。
    ``NovelView.ad_visible()`` 通过「跳过/关闭」文案、广告标记和大面积
    WebView/VideoView 识别；``dismiss_ad()`` 按「跳过/关闭 → 关闭候选链 →
    返回 → 右上角」处理。即使广告层没有可读文字，任务也会用正文指纹
    （``page_signature()``）判断左滑是否真的翻页，连续不变时尝试恢复。
"""
from __future__ import annotations

import hashlib
import logging
import random
import re
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from ..overlays.novel_popups import (
    NOVEL_LEAVE_POPUP_RULES, NovelPopupGuard)
from .ids import ModuleId

log = logging.getLogger(__name__)

CARD_KIND_SIGNIN = "signin"
CARD_KIND_LISTEN = "listen"
CARD_KIND_DURATION = "duration"
CARD_KIND_READING = "reading"
CARD_KIND_UNKNOWN = "unknown"


def _screen_size(screen: Screen):
    """从控件树估算屏幕尺寸（根节点 bounds 即整屏），残缺时用实机分辨率兜底。"""
    w = h = 0
    for node in screen.nodes:
        b = node.bounds
        if not b:
            continue
        w = max(w, b[2])
        h = max(h, b[3])
    return (w if w >= 720 else 1080), (h if h >= 1280 else 2340)


def _label(node) -> str:
    return (node.text + " " + node.desc).strip()


def _contains_any(screen: Screen, hints) -> list[str]:
    """界面短文案里命中的锚点（排除正文/简介与长文本）。

    直接搜 ``screen.xml`` 会把小说正文里出现的「目录」「最近阅读」等词
    误当成界面锚点，因此只在短文案节点上匹配。
    """
    found = []
    for node in screen.nodes:
        if node.rid in config.NOVEL_CONTENT_RIDS:
            continue
        label = _label(node)
        if not label or len(label) > 40:
            continue
        for hint in hints:
            if hint in label and hint not in found:
                found.append(hint)
    return found


def _is_novel_home_activity(screen: Screen) -> bool:
    activity = screen.activity or ""
    return any(hint in activity
               for hint in config.NOVEL_HOME_ACTIVITY_HINTS)


def is_novel_channel(screen: Screen) -> bool:
    """是否是小说频道页（小说插件首页）。

    先排除阅读页/介绍页/任务中心，再按频道页自身结构识别：插件首页
    根容器 / 顶部福利卡片条、NovelHomeActivity、旧版区块文案与 RID；
    新版页面冷启动没有「最近阅读/推荐小说」区块时也能命中。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    if is_novel_reader(screen) or is_intro_page(screen):
        return False
    # 阅读页转场/残影里也会出现 book_name（推荐列表），activity 还是阅读页
    # 时不能只凭 rid 判成频道，否则会把转场帧当成「频道但没有进度卡片」。
    if any(hint in (screen.activity or "")
           for hint in config.NOVEL_READER_ACTIVITY_HINTS):
        return False
    # 任务中心里也有「看小说领金币」入口行，不能把入口当成频道
    if (screen.contains_text(config.TASK_CENTER_HINT,
                             config.TASK_CENTER_TITLE)
            and not any(rid in screen.xml
                        for rid in config.NOVEL_HOME_RIDS)):
        return False
    if any(rid in screen.xml for rid in config.NOVEL_HOME_RIDS):
        return True
    if _is_novel_home_activity(screen):
        return True
    if _contains_any(screen, config.NOVEL_CHANNEL_HINTS):
        return True
    if any(rid in screen.xml for rid in config.NOVEL_CHANNEL_RIDS):
        return True
    # RID 再改版时的语义兜底：小说搜索框 + 频道特征（不放行泛词）
    if config.NOVEL_SEARCH_HINT in screen.xml and (
            _contains_any(screen, config.NOVEL_HOME_TEXT_HINTS)
            or any(rid in screen.xml for rid in config.NOVEL_RANK_RIDS)):
        return True
    return False


def is_intro_page(screen: Screen) -> bool:
    """是否是书籍介绍页（推荐小说点进去的封面/简介，左滑后进入正文）。

    介绍页也有「上一章/目录」工具栏和金币控件，但没有正文锚点，
    必须与真正的阅读页区分，否则任务会对着介绍页空翻页。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    return any(rid in screen.xml for rid in config.NOVEL_INTRO_RIDS)


def is_novel_reader(screen: Screen) -> bool:
    """是否是小说**正文**阅读页（不是书籍介绍页）。

    正文页有 ``pageTitleTv`` / ``pageContentTextView`` / ``pagePagesTv``；
    没有这些 rid 的旧版本要求「工具栏按钮 + 章节标题」同时出现，
    避免把只有工具栏的介绍页误判成正文。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    if any(rid in screen.xml for rid in config.NOVEL_READER_RIDS):
        return True
    if is_intro_page(screen):
        return False
    has_toolbar = bool(_contains_any(screen, config.NOVEL_READER_HINTS))
    title = find_chapter_title(screen)
    if has_toolbar and title:
        return True
    if any(hint in screen.activity for hint in config.NOVEL_ACTIVITY_HINTS):
        return title is not None
    return False


def is_novel_page(screen: Screen) -> bool:
    return (is_novel_channel(screen) or is_novel_reader(screen)
            or is_intro_page(screen))


# ---------- 频道页顶部三张福利卡片 ----------

def _fully_visible(bounds, width: int) -> bool:
    """节点是否完整落在屏幕内（左右边缘都未贴边裁切）。"""
    if not bounds:
        return False
    x1, _, x2, _ = bounds
    return x1 > 0 and x2 < width


def _inside(node, root_bounds) -> bool:
    """节点中心是否落在卡片容器内（无障碍树是扁平的，只能按几何归属）。"""
    if not node.bounds or not root_bounds:
        return False
    x1, y1, x2, y2 = node.bounds
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    rx1, ry1, rx2, ry2 = root_bounds
    return rx1 <= cx <= rx2 and ry1 <= cy <= ry2


def _card_kind(title: str, subtitle: str, stages, button: str = "") -> str:
    if any(hint in title for hint in config.NOVEL_CARD_SIGNIN_HINTS):
        return CARD_KIND_SIGNIN
    # 听小说卡片也带「N分钟」阶段，必须先于时长卡片识别，避免把听书卡片
    # 当成阅读时长卡片（key 相同还会互相合并，覆盖掉真实看书进度）
    if (any(hint in title for hint in config.NOVEL_CARD_LISTEN_HINTS)
            or any(hint in button
                   for hint in config.NOVEL_CARD_LISTEN_BUTTON_HINTS)):
        return CARD_KIND_LISTEN
    if (re.search(config.NOVEL_READING_DONE_RE, title)
            or re.search(config.NOVEL_READING_REMAIN_RE, title)
            or any("分钟" in s for s in stages)):
        return CARD_KIND_DURATION
    if (any(hint in title for hint in config.NOVEL_CARD_READING_HINTS)
            or any(hint in subtitle
                   for hint in config.NOVEL_CARD_READING_SUB_HINTS)):
        return CARD_KIND_READING
    return CARD_KIND_UNKNOWN


@dataclass(frozen=True)
class NovelCard:
    """频道页一张福利卡片在某一帧里的状态。"""

    kind: str = CARD_KIND_UNKNOWN
    title: str = ""
    subtitle: str = ""
    button: str = ""
    stages: tuple[str, ...] = ()
    root_bounds: tuple | None = None
    title_bounds: tuple | None = None
    button_bounds: tuple | None = None
    title_visible: bool = False
    stages_visible: bool = False
    button_visible: bool = False

    @property
    def key(self) -> str:
        return self.kind if self.kind != CARD_KIND_UNKNOWN else self.title

    @property
    def claimable(self) -> bool:
        return (self.button == config.NOVEL_CARD_CLAIM_TEXT
                and self.button_visible)


@dataclass(frozen=True)
class NovelReadingState:
    """频道页读到的服务端阅读进度。

    - ``minutes``：解析出的已读分钟（``已看N分钟`` 取 N；``再看N分钟`` =
      下一个未领取阶段 - N）；读不到为 ``None``；
    - ``duration_claimable``：时长卡片有已达阶段可领取（标题「已看N分钟可领
      X金币」+ 立即领取）。此时服务端只显示已达阶段分钟数，真实累计分钟要
      先领取才会在下一阶段显示出来；
    - ``duration_done``：时长卡片已是完成态（已读达标或显示明日再来）。
    """

    minutes: int | None = None
    duration_claimable: bool = False
    duration_done: bool = False


@dataclass(frozen=True)
class NovelCardState:
    """卡片语义状态：签到是否已签、时长是否完成、阅读是否已领。"""

    kind: str
    done: bool | None = None
    claimable: bool = False
    minutes: int | None = None
    title: str = ""
    button: str = ""


def find_novel_cards(screen: Screen, width: int = 1080) -> list[NovelCard]:
    """按卡片容器分组解析顶部三张福利卡片（按屏幕位置从左到右排序）。"""
    roots = [n for n in screen.nodes
             if n.rid == config.NOVEL_CARD_ROOT_RID and n.bounds]
    cards = []
    for root in roots:
        title = subtitle = button = ""
        title_node = button_node = None
        stage_items = []
        stage_nodes = []
        for node in screen.nodes:
            if node is root or not node.bounds:
                continue
            if not _inside(node, root.bounds):
                continue
            if node.rid == config.NOVEL_CARD_TITLE_RID:
                title = node.text.strip()
                title_node = node
            elif node.rid == config.NOVEL_CARD_SUB_TITLE_RID:
                subtitle = node.text.strip()
            elif node.rid == config.NOVEL_CARD_BUTTON_RID:
                button = node.text.strip()
                button_node = node
            elif node.rid == config.NOVEL_CARD_STAGE_RID:
                stage_nodes.append(node)
                stage_items.append((node.bounds[0], node.text.strip()))
        stage_items.sort(key=lambda item: item[0])
        stages = tuple(text for _, text in stage_items if text)
        cards.append(NovelCard(
            kind=_card_kind(title, subtitle, stages, button),
            title=title,
            subtitle=subtitle,
            button=button,
            stages=stages,
            root_bounds=root.bounds,
            title_bounds=title_node.bounds if title_node else None,
            button_bounds=button_node.bounds if button_node else None,
            title_visible=bool(title_node and title
                               and _fully_visible(title_node.bounds, width)),
            stages_visible=all(_fully_visible(n.bounds, width)
                               for n in stage_nodes),
            button_visible=bool(button_node and button
                                and _fully_visible(button_node.bounds, width)),
        ))
    cards.sort(key=lambda c: c.root_bounds[0])
    return cards


def next_stage_minutes(stages) -> int | None:
    """时长卡片下一个未领取阶段的分钟数（跳过「已领」）。"""
    for label in stages:
        if config.NOVEL_CARD_STAGE_CLAIMED_TEXT in label:
            continue
        m = re.search(config.NOVEL_CARD_STAGE_MINUTE_RE, label)
        if m:
            return int(m.group(1))
    return None


def parse_reading_minutes(card: NovelCard) -> int | None:
    """从时长卡片解析服务端已读分钟数；解析不到返回 None。

    - 标题「已看N分钟可领X金币 / 已看N分钟，明日再来」→ N；
    - 标题「再看N分钟可领X金币」→ 下一个未领取阶段分钟 - N；
    - 没有分钟数但已显示「明日再来/已领完」→ 视为达到每日目标。
    """
    if card.kind != CARD_KIND_DURATION:
        return None
    title = card.title
    m = re.search(config.NOVEL_READING_DONE_RE, title)
    if m:
        return int(m.group(1))
    m = re.search(config.NOVEL_READING_REMAIN_RE, title)
    if m:
        if not card.stages_visible:
            return None
        target = next_stage_minutes(card.stages)
        if target is None:
            return None
        return max(0, target - int(m.group(1)))
    if (any(hint in title for hint in config.NOVEL_CARD_DONE_HINTS)
            and all(config.NOVEL_CARD_STAGE_CLAIMED_TEXT in s
                    for s in card.stages)):
        return config.NOVEL_READING_TARGET_MINUTES
    return None


def describe_card(card: NovelCard) -> NovelCardState:
    """把卡片帧翻译成「签到是否已签 / 时长是否完成 / 阅读是否已领」。"""
    claimable = card.claimable
    if card.kind == CARD_KIND_SIGNIN:
        done = ("明日签到" in card.title
                or card.button in config.NOVEL_CARD_SIGNED_TEXTS)
        return NovelCardState(card.kind, done=done, claimable=claimable,
                              title=card.title, button=card.button)
    if card.kind == CARD_KIND_LISTEN:
        done = (card.button in config.NOVEL_CARD_SIGNED_TEXTS
                or any(hint in card.title
                       for hint in config.NOVEL_CARD_DONE_HINTS))
        return NovelCardState(card.kind, done=done, claimable=claimable,
                              title=card.title, button=card.button)
    if card.kind == CARD_KIND_DURATION:
        minutes = parse_reading_minutes(card)
        done = ((minutes is not None
                 and minutes >= config.NOVEL_READING_TARGET_MINUTES)
                or card.button in config.NOVEL_CARD_SIGNED_TEXTS
                or any(hint in card.title
                       for hint in config.NOVEL_CARD_DONE_HINTS))
        return NovelCardState(card.kind, done=done, claimable=claimable,
                              minutes=minutes, title=card.title,
                              button=card.button)
    if card.kind == CARD_KIND_READING:
        done = (card.button == config.NOVEL_CARD_GO_READ_TEXT
                or "累计获得" in card.subtitle)
        return NovelCardState(card.kind, done=done, claimable=claimable,
                              title=card.title, button=card.button)
    return NovelCardState(card.kind, done=None, claimable=claimable,
                          title=card.title, button=card.button)


def _merge_card(acc: dict, card: NovelCard) -> None:
    """把一帧里的卡片合并进扫描结果：标题取完整可见的帧，按钮取完整可见的帧。"""
    if not card.title:
        return
    key = card.key
    cur = acc.get(key)
    if cur is None:
        acc[key] = card
        return
    title_frame = cur
    if (int(card.title_visible), int(card.stages_visible)) > (
            int(cur.title_visible), int(cur.stages_visible)):
        title_frame = card
    button_frame = cur
    if card.button_visible and not cur.button_visible:
        button_frame = card
    acc[key] = NovelCard(
        kind=title_frame.kind,
        title=title_frame.title,
        subtitle=title_frame.subtitle or card.subtitle,
        button=button_frame.button or title_frame.button,
        stages=title_frame.stages,
        root_bounds=card.root_bounds,
        title_bounds=title_frame.title_bounds,
        button_bounds=(button_frame.button_bounds
                       if button_frame.button_visible else None),
        title_visible=title_frame.title_visible,
        stages_visible=title_frame.stages_visible,
        button_visible=button_frame.button_visible,
    )


def find_section_header(screen: Screen, titles):
    """按区块标题找锚点节点（精确匹配优先，其次包含匹配）。"""
    for title in titles:
        node = screen.find_text(title)
        if node is not None and node.bounds:
            return node
    for title in titles:
        for node in screen.nodes:
            if not node.bounds:
                continue
            if title in _label(node):
                return node
    return None


def _is_book_label(label: str) -> bool:
    """区块下方的一行文字是否像书名/「继续阅读」，而不是「更多/换一换」。"""
    if not label or len(label) < 2:
        return False
    if label in config.NOVEL_SECTION_SKIP_TEXTS:
        return False
    if any(skip in label for skip in config.NOVEL_SECTION_SKIP_TEXTS):
        return False
    # 纯数字/时间/百分比不是书名
    if re.fullmatch(r"[\d\s:./%+\-]+", label):
        return False
    return bool(re.search(r"[一-鿿A-Za-z]", label))


def find_section_books(screen: Screen, titles):
    """在指定区块标题下方找所有可点的小说，返回 ``(header, [node, ...])``。

    Android 无障碍树是扁平的，无法可靠区分「书名文字」和「可点击卡片」：
    有 ``book_name`` RID 的书名节点最可靠（排行榜书名用的是另一个 RID，
    不会混进最近阅读/推荐小说）；没有时退回「可点击节点 + 其它短文案」。
    """
    header = find_section_header(screen, titles)
    if header is None or not header.bounds:
        return None, []

    _, _, _, header_y2 = header.bounds
    _, height = _screen_size(screen)
    max_y = header_y2 + int(height * config.NOVEL_BOOK_SECTION_MAX_GAP_RATIO)

    candidates = []
    for node in screen.nodes:
        if node is header or not node.bounds:
            continue
        x1, y1, x2, y2 = node.bounds
        if y1 < header_y2 or y1 > max_y:
            continue
        label = (node.text or node.desc).strip()
        if not _is_book_label(label):
            continue
        candidates.append(node)

    if not candidates:
        return header, []

    book_name_nodes = [n for n in candidates
                       if n.rid == config.NOVEL_BOOK_NAME_RID]
    if book_name_nodes:
        candidates = book_name_nodes

    def priority(node):
        # 书名节点最可靠；其次是点击态节点；最后才是其它短文案。
        # 不能只按「可点击」排序：排行榜会列出「热门榜」等可点击标签，
        # 可能比真正的书名更靠前。
        if node.rid == config.NOVEL_BOOK_NAME_RID:
            return 0
        return 1 if node.clickable else 2

    candidates.sort(key=lambda n: (priority(n), n.bounds[1], n.bounds[0]))
    result = []
    seen = set()
    for node in candidates:
        label = (node.text or node.desc).strip()
        if label in seen:
            continue
        seen.add(label)
        result.append(node)
    return header, result


def find_book_cards(screen: Screen) -> list:
    """屏幕上所有 ``book_name`` 书名卡片（按从上到下、从左到右排序）。

    推荐小说区块标题可能已经滚出视口（RecyclerView 只暴露可见子节点），
    此时无法按标题定位区块，退化为直接按书名卡片识别。
    """
    nodes = [n for n in screen.nodes
             if n.bounds and n.rid == config.NOVEL_BOOK_NAME_RID
             and _is_book_label((n.text or n.desc).strip())]
    nodes.sort(key=lambda n: (n.bounds[1], n.bounds[0]))
    result = []
    seen = set()
    for node in nodes:
        label = (node.text or node.desc).strip()
        if label in seen:
            continue
        seen.add(label)
        result.append(node)
    return result


def find_section_book(screen: Screen, titles):
    """在指定区块标题下方找第一本可点的小说，返回 ``(header, node)``。"""
    header, books = find_section_books(screen, titles)
    return header, books[0] if books else None


def is_book_end_page(screen: Screen) -> bool:
    """是否是小说连载看完的结束页（「未完待续..」）。

    实测 202 结束页仍有 ``pageTitleTv``，会被 ``is_novel_reader`` 当成
    正常阅读页，但左滑不翻页、服务端也不计阅读时长；必须单独识别。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    if any(rid in screen.xml for rid in config.NOVEL_BOOK_END_RIDS):
        return True
    for node in screen.nodes:
        if node.rid in config.NOVEL_CONTENT_RIDS:
            continue
        text = (node.text or node.desc).strip()
        if text and len(text) <= 40 and any(
                hint in text for hint in config.NOVEL_BOOK_END_HINTS):
            return True
    return False


def find_book_title(screen: Screen) -> str | None:
    """阅读页/结束页顶部书名（``pageTitleTv``），没有返回 None。"""
    node = screen.find_rid(config.NOVEL_BOOK_TITLE_RID)
    if node is not None:
        text = (node.text or node.desc).strip()
        if text:
            return text
    return None


def _is_content_node(node) -> bool:
    return node.rid in config.NOVEL_CONTENT_RIDS


def _is_reader_chrome(node) -> bool:
    """阅读页自身的标题/正文/进度节点，不能作为广告判断依据。"""
    return _is_content_node(node) or node.rid in config.NOVEL_READER_RIDS


def find_coin_nodes(screen: Screen):
    """阅读页上的金币控件节点（仅用于识别页面的 ``novel_coin`` 信号）。"""
    result = []
    for node in screen.nodes:
        if node.rid == config.NOVEL_READER_COIN_RID:
            result.append(node)
            continue
        if _is_content_node(node):
            continue
        if any(hint in _label(node) for hint in config.NOVEL_COIN_HINTS):
            result.append(node)
    return result


def find_end_hint(screen: Screen) -> str | None:
    """页面出现**阅读任务完成**的界面提示时返回命中的文案。

    不能只看「明日再来」这种泛文案：频道页的签到/时长卡片也会显示它，
    但阅读任务并未完成。因此：
      - 排除正文/简介和卡片 RID（``NOVEL_END_EXCLUDE_RIDS``）；
      - 「明日再来 / 已领完 / 已达上限」这类弱提示必须同时带
        「小说/阅读/金币/任务」上下文；
      - 「今日已完成 / 任务已完成 / 金币已达上限」视为强提示。
    """
    for node in screen.nodes:
        if _is_content_node(node):
            continue
        if node.rid in config.NOVEL_END_EXCLUDE_RIDS:
            continue
        text = (node.text or node.desc).strip()
        if not text or len(text) > 40:
            continue
        for hint in config.NOVEL_END_HINTS:
            if hint not in text:
                continue
            if hint in config.NOVEL_END_STRONG_HINTS:
                return hint
            if any(ctx in text for ctx in config.NOVEL_END_CONTEXT_HINTS):
                return hint
    return None


def find_ad_skip_node(screen: Screen):
    """阅读页广告的「跳过/跳过广告/关闭广告」控件。"""
    for node in screen.nodes:
        if _is_reader_chrome(node) or not node.bounds:
            continue
        label = (node.text or node.desc).strip()
        if not label or len(label) > 20:
            continue
        if any(hint in label for hint in config.NOVEL_AD_SKIP_HINTS):
            return node
    return None


def find_ad_label_node(screen: Screen):
    """广告标记（「广告 / 了解详情 / 立即下载 / 摇一摇」等短文案）。"""
    for node in screen.nodes:
        if _is_reader_chrome(node) or not node.bounds:
            continue
        label = (node.text or node.desc).strip()
        if not label or len(label) > 20:
            continue
        if any(hint in label for hint in config.NOVEL_AD_SKIP_HINTS):
            continue
        if any(hint in label for hint in config.NOVEL_AD_LABEL_HINTS):
            return node
    return None


def find_ad_close_node(screen: Screen):
    """广告上的「跳过 / 关闭 / X」控件；优先精确匹配 X/×。"""
    for hint in config.NOVEL_AD_CLOSE_TEXTS:
        for node in screen.nodes:
            if _is_reader_chrome(node) or not node.bounds:
                continue
            label = (node.text or node.desc).strip()
            if not label or len(label) > 20:
                continue
            if hint in ("X", "×"):
                if label == hint:
                    return node
            elif hint in label:
                return node
    return None


def find_ad_container(screen: Screen) -> bool:
    """是否是小说阅读页里的原生广告卡片（实测 RID）。"""
    return any(rid in screen.xml for rid in config.NOVEL_AD_RIDS)


def find_ad_container_node(screen: Screen):
    """广告卡片节点（取面积最小的容器，通常是 fl_ad_container）。"""
    nodes = [n for n in screen.nodes
             if n.rid in config.NOVEL_AD_RIDS and n.bounds]
    if not nodes:
        return None
    return min(nodes, key=lambda n: n.area)


def find_large_ad_overlay(screen: Screen):
    """覆盖屏幕中间大面积区域的 WebView/VideoView/SurfaceView 广告层。"""
    width, height = _screen_size(screen)
    screen_area = max(1, width * height)
    center_x = config.NOVEL_AD_CENTER_RATIO
    center_y = config.NOVEL_AD_CENTER_RATIO
    for node in screen.nodes:
        if _is_content_node(node) or not node.bounds:
            continue
        cls = (node.cls or "").lower()
        if not any(kind in cls for kind in config.NOVEL_AD_OVERLAY_CLASSES):
            continue
        x1, y1, x2, y2 = node.bounds
        if ((x2 - x1) * (y2 - y1)) / screen_area < config.NOVEL_AD_MIN_AREA_RATIO:
            continue
        # 必须覆盖屏幕中间区域，排除页面上边缘的横幅/封面
        if not (x1 <= width * center_x
                and x2 >= width * (1 - center_x)
                and y1 <= height * center_y
                and y2 >= height * (1 - center_y)):
            continue
        return node
    return None


def find_chapter_title(screen: Screen) -> str | None:
    """阅读页标题/章节名（日志与换书判断用）；没有返回 None。"""
    for node in screen.nodes:
        text = node.text.strip()
        if text and re.search(config.NOVEL_CHAPTER_RE, text) and len(text) <= 40:
            return text
    return None


class NovelModule(BaseModule):
    id = ModuleId.NOVEL
    priority = 64

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        # 任务中心里的「看小说领金币」入口不是小说页
        if screen.contains_text(config.TASK_CENTER_HINT,
                                config.TASK_CENTER_TITLE) \
                and not is_novel_reader(screen):
            return None

        if is_novel_reader(screen):
            signals = [f"text:{hint}"
                       for hint in _contains_any(screen, config.NOVEL_READER_HINTS)]
            signals += [f"rid:{rid}" for rid in config.NOVEL_READER_RIDS
                        if rid in screen.xml]
            if not signals:
                title = find_chapter_title(screen)
                if title:
                    signals = [f"text:{title}"]
            return ModuleMatch(self.id, 70, signals or ["novel_reader"])

        if is_novel_channel(screen):
            signals = [f"text:{hint}"
                       for hint in _contains_any(screen,
                                                 config.NOVEL_CHANNEL_HINTS)]
            signals += [f"rid:{rid}"
                        for rid in config.NOVEL_HOME_RIDS
                        + config.NOVEL_CHANNEL_RIDS
                        if rid in screen.xml]
            if _is_novel_home_activity(screen):
                signals.append(f"activity:{screen.activity}")
            if not signals:
                signals = [f"rid:{rid}" for rid in config.NOVEL_RANK_RIDS
                           if rid in screen.xml]
                if config.NOVEL_SEARCH_HINT in screen.xml:
                    signals.insert(0, f"text:{config.NOVEL_SEARCH_HINT}")
            match = ModuleMatch(self.id, 68, signals or ["novel_channel"])
            if find_coin_nodes(screen):
                match.add_signal("novel_coin")
            return match

        if is_intro_page(screen):
            return ModuleMatch(
                self.id, 66,
                [f"rid:{rid}" for rid in config.NOVEL_INTRO_RIDS
                 if rid in screen.xml] or ["novel_intro"])
        return None

    def leave_step(self, nav) -> bool:
        """退出阅读页/频道页：先按规则关闭退出确认弹窗，再按返回键。"""
        screen = nav.snapshot()
        overlays = getattr(nav, "overlays", None)
        close_button = (getattr(overlays, "close_button", None)
                        if overlays is not None else None)
        guard = NovelPopupGuard(nav.device, close_button=close_button,
                                rules=NOVEL_LEAVE_POPUP_RULES)
        cleared = guard.clear(screen=screen, settle=0.0)
        if not cleared:
            log.warning("小说退出确认弹窗未能关闭，交由导航重试")
            return True
        if guard.last_cleared_count:
            log.info("小说退出确认弹窗已按规则关闭")
            time.sleep(1.2)
            return True

        log.info("从小说页返回")
        nav.device.press_back()
        time.sleep(1.5)
        return True


class NovelView:
    """小说页操作门面：频道识别、卡片进度/领奖、选书、翻页。"""

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav
        self.last_open_error = ""
        overlays = getattr(nav, "overlays", None) if nav is not None else None
        guard = getattr(overlays, "novel_popups", None)
        self._popups = guard if guard is not None else NovelPopupGuard(device)

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    def _window_size(self):
        try:
            return self.device.window_size()
        except Exception:
            return 1080, 2340

    # ---------- 识别 ----------
    def is_channel(self, screen: Screen = None) -> bool:
        return is_novel_channel(screen or self.snapshot())

    def is_reader(self, screen: Screen = None) -> bool:
        return is_novel_reader(screen or self.snapshot())

    def is_intro_page(self, screen: Screen = None) -> bool:
        return is_intro_page(screen or self.snapshot())

    def is_novel_page(self, screen: Screen = None) -> bool:
        screen = screen or self.snapshot()
        return (is_novel_channel(screen) or is_novel_reader(screen)
                or is_intro_page(screen))

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = config.NOVEL_ENTER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_novel_page, timeout, interval=0.5,
                                 desc="等待小说页")

    def wait_reader(self, timeout: float = None) -> bool:
        timeout = config.NOVEL_READER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_reader, timeout, interval=0.5,
                                 desc="等待小说阅读页")

    # ---------- 弹窗守卫 ----------
    def clear_popups(self, screen: Screen = None) -> bool:
        """关闭当前页面上的阻断弹窗；返回 False 表示有弹窗但关不掉。"""
        return self._popups.clear(screen=screen)

    def popups_cleared(self) -> int:
        """最近一次 ``clear_popups`` 关闭的弹窗个数（调用方据此刷新快照）。"""
        return self._popups.last_cleared_count

    # ---------- 频道页：三张福利卡片 ----------
    def cards(self, screen: Screen = None) -> list[NovelCard]:
        screen = screen or self.snapshot()
        width, _ = self._window_size()
        return find_novel_cards(screen, width=width)

    def scroll_to_top(self) -> None:
        """手指下拉把频道滚回顶部（福利卡片在顶部，滚出屏幕会读不到）。"""
        w, h = self._window_size()
        y1_ratio, y2_ratio = config.NOVEL_CHANNEL_PULL_TOP
        self.device.swipe(w // 2, int(h * y1_ratio),
                          w // 2, int(h * y2_ratio), duration=0.3)
        time.sleep(0.8)

    def scroll_down(self) -> None:
        """手指上滑把频道往下翻（推荐小说在最近阅读/排行榜下方）。"""
        w, h = self._window_size()
        y1_ratio, y2_ratio = config.NOVEL_CHANNEL_SCROLL_UP
        self.device.swipe(w // 2, int(h * y1_ratio),
                          w // 2, int(h * y2_ratio),
                          duration=config.NOVEL_CHANNEL_SCROLL_DURATION)
        time.sleep(config.NOVEL_CHANNEL_SCROLL_SETTLE)

    def _ensure_cards_visible(self) -> bool:
        """确保顶部福利卡片在屏幕上：被下滑滚出视口时先回顶再抓一帧。"""
        for attempt in range(3):
            screen = self.snapshot()
            if not self.clear_popups(screen):
                log.warning("小说弹窗无法关闭，暂停频道操作")
                return False
            if self.popups_cleared():
                screen = self.snapshot()
            if not is_novel_channel(screen):
                return False
            if self.cards(screen):
                return True
            log.info("频道顶部福利卡片不在屏幕上，下拉回顶（%d/3）", attempt + 1)
            self.scroll_to_top()
        return bool(self.cards())

    def _swipe_cards(self, direction: str, distance: int = None) -> None:
        """在卡片行横向滑动：慢速拖动无惯性，避免滑过头。"""
        w, h = self._window_size()
        y = int(h * config.NOVEL_CARD_SWIPE_Y_RATIO)
        if distance is None:
            distance = int(w * config.NOVEL_CARD_SWIPE_DISTANCE_RATIO)
        if direction == "left":
            x1 = int(w * 0.70)
            x2 = max(0, x1 - distance)
        else:
            x1 = int(w * 0.30)
            x2 = min(w - 1, x1 + distance)
        self.device.swipe(x1, y, x2, y,
                          duration=config.NOVEL_CARD_SWIPE_DURATION)
        time.sleep(config.NOVEL_CARD_SWIPE_SETTLE)

    @staticmethod
    def _cards_signature(cards) -> tuple:
        return tuple((c.root_bounds, c.title, c.button) for c in cards)

    def _move_to_leftmost(self) -> bool:
        """安全地回滚到卡片列表最左端。

        最左端再大幅右滑会触发小说页面的「右滑返回」，所以：
          - 左侧卡片被裁切时，按被裁掉的宽度右滑（不越过剩余可滚动距离）；
          - 最左卡片完整可见但 x1 比左侧留白更小，说明左侧还有完全在屏幕外的
            卡片，用 100px 小步试探；卡片不再移动即到最左。
        """
        width, _ = self._window_size()
        last_sig = None
        for _ in range(config.NOVEL_CARD_ROLLBACK_MAX_SWIPES):
            screen = self.snapshot()
            if not is_novel_channel(screen):
                return False
            cards = self.cards(screen)
            roots = [c.root_bounds for c in cards if c.root_bounds]
            if not roots:
                return True
            sig = self._cards_signature(cards)
            full = max((b[2] - b[0] for b in roots
                        if b[0] > 0 and b[2] < width),
                       default=int(width * config.NOVEL_CARD_WIDTH_RATIO))
            clipped = [b for b in roots
                       if b[0] <= 0 and b[2] > 0
                       and (b[2] - b[0]) < full * 0.95]
            if clipped:
                left = min(clipped, key=lambda b: b[2])
                hidden = max(0, full - left[2])
                distance = min(
                    int(width * config.NOVEL_CARD_RIGHT_MAX_DISTANCE_RATIO),
                    max(config.NOVEL_CARD_MIN_SWIPE_PX, hidden + 20))
                log.info("  卡片回滚到最左：右滑 %dpx（左侧卡片被裁 %dpx）",
                         distance, hidden)
                self._swipe_cards("right", distance)
                last_sig = None
                continue
            if roots[0][0] < config.NOVEL_CARD_LEFT_PADDING_MIN_PX:
                if last_sig == sig:
                    return True
                last_sig = sig
                log.info("  卡片回滚到最左：小步右滑 %dpx",
                         config.NOVEL_CARD_RIGHT_PROBE_PX)
                self._swipe_cards("right", config.NOVEL_CARD_RIGHT_PROBE_PX)
                continue
            return True
        return True

    def scan_cards(self, max_swipes: int = None) -> list[NovelCard]:
        """只滑动不点击，从最左扫到最右，返回每张卡片的最佳完整帧。"""
        screen = self.snapshot()
        if not is_novel_channel(screen):
            log.warning("当前不在小说频道，无法读取卡片")
            return []
        if not self._ensure_cards_visible():
            log.warning("小说频道未找到顶部福利卡片")
            return []
        if not self._move_to_leftmost():
            return []
        acc = {}

        def collect(screen):
            for card in self.cards(screen):
                _merge_card(acc, card)

        screen = self.snapshot()
        collect(screen)
        last_sig = self._cards_signature(self.cards(screen))
        for _ in range(max_swipes if max_swipes is not None
                       else config.NOVEL_CARD_MAX_SWIPES):
            self._swipe_cards("left")
            screen = self.snapshot()
            if not is_novel_channel(screen):
                log.warning("卡片滑动后离开了小说频道")
                break
            collect(screen)
            sig = self._cards_signature(self.cards(screen))
            if sig == last_sig:
                break
            last_sig = sig
        return list(acc.values())

    def read_reading_state(self, max_swipes: int = None) -> NovelReadingState:
        """读取服务端阅读进度状态：只横向滑动，不点击任何卡片。

        返回已读分钟与时长卡片状态；时长卡片有已达阶段可领取时，
        ``duration_claimable`` 为 True，需要先领取才能看到真实累计分钟。
        """
        cards = self.scan_cards(max_swipes=max_swipes)
        for card in cards:
            state = describe_card(card)
            log.info("  卡片：%s 标题=%r 按钮=%r 阶段=%s 已领=%s 可领=%s",
                     card.kind, card.title, card.button,
                     "/".join(card.stages) or "-", state.done, state.claimable)
        duration = next((c for c in cards if c.kind == CARD_KIND_DURATION),
                        None)
        if duration is None:
            log.warning("未找到阅读时长卡片（已读卡片：%s）",
                        "、".join(c.title for c in cards) or "无")
            return NovelReadingState()
        minutes = parse_reading_minutes(duration)
        state = describe_card(duration)
        if minutes is None:
            log.warning("阅读时长卡片解析失败：标题=%r 阶段=%s 标题完整=%s "
                        "阶段完整=%s", duration.title, duration.stages,
                        duration.title_visible, duration.stages_visible)
        else:
            log.info("服务端阅读进度：%s（阶段 %s）→ 已读 %d 分钟",
                     duration.title, "/".join(duration.stages) or "-",
                     minutes)
        return NovelReadingState(
            minutes=minutes,
            duration_claimable=state.claimable,
            duration_done=bool(state.done),
        )

    def read_reading_progress(self, max_swipes: int = None) -> int | None:
        """读取服务端已读分钟数：仅输出「已读XX分钟」。

        只横向滑动、不点击任何卡片；读不到（没有时长卡片或阶段不完整）返回
        ``None``，由任务按兜底分钟数处理。
        """
        return self.read_reading_state(max_swipes=max_swipes).minutes

    def _claim_one_pass(self):
        """从最左扫到最右，点击第一个完整可见的「立即领取」。

        返回 ``(命中的 (kind, bounds) 或 None, 本趟读到的卡片状态)``。
        """
        if not self._move_to_leftmost():
            return None, {}
        acc = {}
        last_sig = None
        for _ in range(config.NOVEL_CARD_MAX_SWIPES):
            screen = self.snapshot()
            if not is_novel_channel(screen):
                break
            cards = self.cards(screen)
            for card in cards:
                _merge_card(acc, card)
            target = next((c for c in cards if c.claimable), None)
            if target is not None:
                kind = (target.kind if target.kind != CARD_KIND_UNKNOWN
                        else target.title)
                return (kind, target.button_bounds), acc
            sig = self._cards_signature(cards)
            if sig == last_sig:
                break
            last_sig = sig
            self._swipe_cards("left")
        return None, acc

    def claim_ready_rewards(self, max_rounds: int = None) -> list[str]:
        """横向滑动读取每张卡片状态，逐个点击「立即领取」直到领完。

        每次点击后卡片会重排/重置到最左，所以每轮都重新扫描。返回已领取
        的卡片类型列表；调用方可以多次调用直到返回空列表。
        """
        claimed = []
        states = {}
        if not self._ensure_cards_visible():
            log.warning("小说频道未找到顶部福利卡片，跳过领奖")
            return claimed
        rounds = (config.NOVEL_CARD_CLAIM_MAX_ROUNDS
                  if max_rounds is None else max_rounds)
        for round_no in range(1, rounds + 1):
            hit, acc = self._claim_one_pass()
            states = acc or states
            if hit is None:
                break
            kind, bounds = hit
            log.info("领取小说福利「%s」@ %s（第 %d 次）", kind, bounds,
                     round_no)
            self.device.click_bounds(bounds)
            claimed.append(kind)
            time.sleep(config.NOVEL_CARD_CLAIM_WAIT)
        for kind, card in states.items():
            state = describe_card(card)
            log.info("  卡片状态：%s 已领=%s 可领=%s 已读=%s（%s / %s）",
                     kind, state.done, state.claimable, state.minutes,
                     card.title, card.button)
        return claimed

    # ---------- 频道页：选书 ----------
    def recent_book(self, screen: Screen = None):
        """「最近阅读」区块里的第一本书 ``(header, node)``。"""
        return find_section_book(screen or self.snapshot(),
                                 config.NOVEL_RECENT_SECTIONS)

    def recommend_book(self, screen: Screen = None):
        """「推荐小说 / 猜你喜欢」区块里的第一本书 ``(header, node)``。"""
        return find_section_book(screen or self.snapshot(),
                                 config.NOVEL_RECOMMEND_SECTIONS)

    @staticmethod
    def _book_label(node) -> str:
        return (node.text or node.desc).strip()

    def _recommend_candidates(self, screen: Screen, exclude) -> list:
        header, books = find_section_books(
            screen, config.NOVEL_RECOMMEND_SECTIONS)
        if header is None:
            # 区块标题可能已滚出视口（实测 201：快速上滑后只剩推荐书网格），
            # 退化为按 book_name 卡片识别，避免把整屏推荐书误判为「没有书」
            books = find_book_cards(screen)
        return [b for b in books if self._book_label(b) not in exclude]

    def open_book(self, screen: Screen = None,
                  prefer_recent: bool = True,
                  exclude=()) -> bool:
        """选一本小说并打开。

        - 平常进入：``prefer_recent=True`` 优先点「最近阅读」；
        - 看完换书：``prefer_recent=False`` 直接往下翻找「推荐小说」，
          从可见候选里随机选一本；
        - ``exclude``：本次任务已看完/不再选的书名，选书时跳过；
        - 找不到任何可读候选时设置 ``last_open_error`` 为
          「找不到可以阅读的小说」并返回 False。
        """
        self.last_open_error = ""
        screen = screen or self.snapshot()
        if not self.clear_popups(screen):
            log.warning("小说弹窗无法关闭，无法选书")
            self.last_open_error = "小说弹窗无法关闭"
            return False
        if self.popups_cleared():
            screen = self.snapshot()
        # 推荐小说点进去有时先落在书籍介绍页：左滑进入正文即可
        if is_intro_page(screen):
            return self.enter_from_intro(screen)
        exclude = {str(name).strip() for name in (exclude or ())
                   if str(name).strip()}

        if prefer_recent:
            _, recent = find_section_books(
                screen, config.NOVEL_RECENT_SECTIONS)
            recent = [b for b in recent if self._book_label(b) not in exclude]
            if recent:
                if self._open_book_node(recent[0], "最近阅读"):
                    return True
                screen = self.snapshot()
            else:
                log.info("最近阅读没有可用的书，改从推荐小说选")

        candidates = self._recommend_candidates(screen, exclude)
        if not candidates:
            # 频道可能停在列表中段/底部：先回顶，从最近阅读往下逐屏找
            self.scroll_to_top()
            screen = self.snapshot()
            if is_novel_channel(screen):
                candidates = self._recommend_candidates(screen, exclude)
        if not candidates:
            for attempt in range(config.NOVEL_RECOMMEND_SCROLL_MAX):
                self.scroll_down()
                screen = self.snapshot()
                if not is_novel_channel(screen):
                    break
                candidates = self._recommend_candidates(screen, exclude)
                if candidates:
                    break
                log.info("往下翻找推荐小说（%d/%d）",
                         attempt + 1, config.NOVEL_RECOMMEND_SCROLL_MAX)

        if candidates:
            book = random.choice(candidates)
            label = self._book_label(book)
            log.info("从「推荐小说」随机选一本：「%s」@ %s",
                     label, book.bounds)
            if self._open_book_node(book, "推荐小说"):
                return True
            # 第一本点不开时，从剩余候选里再随机换一本
            screen = self.snapshot()
            rest = [b for b in self._recommend_candidates(screen, exclude)
                    if self._book_label(b) != label]
            if rest:
                book = random.choice(rest)
                log.info("换一本推荐小说重试：「%s」@ %s",
                         self._book_label(book), book.bounds)
                if self._open_book_node(book, "推荐小说"):
                    return True
            self.last_open_error = "打开小说失败"
            return False

        log.warning("小说频道找不到可以阅读的小说（已排除：%s）",
                    "、".join(sorted(exclude)) or "无")
        self.last_open_error = config.NOVEL_OPEN_NO_BOOK_REASON
        return False

    def _open_book_node(self, node, source: str) -> bool:
        label = (node.text or node.desc).strip() or "小说"
        log.info("点击%s里的「%s」@ %s", source, label, node.bounds)
        self.device.click_bounds(node.bounds)
        # 点推荐小说时，上一本书的阅读页可能先停留一瞬再切到介绍页；
        # 固定等一小段，避免把过渡中的旧页面误判成已成功打开新书。
        time.sleep(config.NOVEL_OPEN_SETTLE)
        if self.is_intro_page():
            return self.enter_from_intro()
        if self.wait_reader(2.0):
            return True
        # 书名文字可能只是子节点；尝试点击包含它的最小可点击容器
        for parent in self._clickable_parents(node):
            log.info("再次点击书名所在卡片 @ %s", parent.bounds)
            self.device.click_bounds(parent.bounds)
            time.sleep(config.NOVEL_OPEN_SETTLE)
            if self.is_intro_page():
                return self.enter_from_intro()
            if self.wait_reader(2.0):
                return True
        return False

    def enter_from_intro(self, screen: Screen = None) -> bool:
        """书籍介绍页左滑进入正文。"""
        if screen is None:
            screen = self.snapshot()
        for attempt in range(1, config.NOVEL_INTRO_ATTEMPTS + 1):
            log.info("  书籍介绍页，左滑进入正文（%d/%d）",
                     attempt, config.NOVEL_INTRO_ATTEMPTS)
            self._swipe_next_page()
            if self.wait_reader(4.0):
                return True
        return False

    def _clickable_parents(self, node):
        """几何上包含 ``node`` 中心的最小可点击节点（无障碍树没有父子关系）。"""
        if not node.bounds:
            return []
        x1, y1, x2, y2 = node.bounds
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        try:
            screen = self.snapshot()
        except Exception:
            return []
        parents = []
        for other in screen.nodes:
            b = other.bounds
            if not other.clickable or not b or other is node:
                continue
            if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
                parents.append(other)
        parents.sort(key=lambda n: n.area)
        return parents[:2]

    # ---------- 看完结束页 ----------
    def book_finished(self, screen: Screen = None) -> bool:
        """当前是否停在小说连载看完的结束页（「未完待续..」）。"""
        return is_book_end_page(screen or self.snapshot())

    def book_title(self, screen: Screen = None):
        return find_book_title(screen or self.snapshot())

    # ---------- 完成提示 ----------
    def finished(self, screen: Screen = None) -> bool:
        screen = screen or self.snapshot()
        return find_end_hint(screen) is not None

    def end_hint(self, screen: Screen = None):
        return find_end_hint(screen or self.snapshot())

    # ---------- 阅读页广告覆盖层 ----------
    def ad_visible(self, screen: Screen = None) -> bool:
        """阅读中途的广告浮层是否盖住正文（滑动会失效）。"""
        screen = screen or self.snapshot()
        if find_ad_skip_node(screen) is not None:
            return True
        if find_ad_container(screen):
            return True
        if find_large_ad_overlay(screen) is not None:
            return True
        if find_ad_label_node(screen) is not None:
            return self._close_candidate(screen) is not None
        return False

    def _close_candidate(self, screen: Screen):
        """只找匿名右上角 X。阅读页广告的「广告」文字在视频卡片内部，
        不能走 surprise 候选（会点到整张广告卡片中间，反而打开广告）。
        """
        if self.nav is None:
            return None
        try:
            return self.nav.overlays.close_button.find(
                screen, kinds=("anonymous",))
        except Exception:
            return None

    def dismiss_ad(self, screen: Screen = None) -> bool:
        """关闭阅读页广告：跳过/关闭按钮 → 关闭候选链 → 返回 → 右上角。"""
        screen = screen or self.snapshot()
        for attempt in range(config.NOVEL_AD_DISMISS_ATTEMPTS):
            node = find_ad_skip_node(screen) or find_ad_close_node(screen)
            if node is not None:
                label = (node.text or node.desc).strip()
                target = node
                if not node.clickable:
                    parents = self._clickable_parents(node)
                    if parents:
                        target = parents[0]
                log.info("  关闭小说广告「%s」@ %s", label, target.bounds)
                self.device.click_bounds(target.bounds)
            else:
                cand = self._close_candidate(screen)
                ad_node = find_ad_container_node(screen)
                if cand is not None and self.nav is not None:
                    log.info("  关闭小说广告控件(%s) @ %s",
                             cand.kind, cand.bounds)
                    self.nav.overlays.close_button.click(cand)
                elif ad_node is not None and ad_node.bounds:
                    if attempt == 0:
                        # 用户实测：点广告卡片正下方的空白区域可以翻页跳过
                        w, h = self._screen_size()
                        x = w // 2
                        y = min(ad_node.bounds[3] + config.NOVEL_AD_SKIP_TAP_OFFSET,
                                int(h * config.NOVEL_AD_SKIP_MAX_Y_RATIO))
                        log.info("  广告无关闭控件，点击下方空白区域 @ (%d, %d)",
                                 x, y)
                        self.device.tap(x, y)
                    elif attempt == 1:
                        log.info("  广告仍在，按返回")
                        self.device.press_back()
                    else:
                        w, h = self._screen_size()
                        x = int(w * config.NOVEL_AD_FALLBACK_CLOSE_X_RATIO)
                        y = int(h * config.NOVEL_AD_FALLBACK_CLOSE_Y_RATIO)
                        log.info("  尝试点击广告右上角 @ (%d, %d)", x, y)
                        self.device.tap(x, y)
                elif find_large_ad_overlay(screen) is not None:
                    if attempt == 0:
                        log.info("  广告无关闭控件，按返回")
                        self.device.press_back()
                    else:
                        w, h = self._screen_size()
                        x = int(w * config.NOVEL_AD_FALLBACK_CLOSE_X_RATIO)
                        y = int(h * config.NOVEL_AD_FALLBACK_CLOSE_Y_RATIO)
                        log.info("  尝试点击广告右上角 @ (%d, %d)", x, y)
                        self.device.tap(x, y)
                else:
                    log.info("  未找到广告关闭方式，按返回")
                    self.device.press_back()

            time.sleep(config.NOVEL_AD_DISMISS_WAIT)
            if not self.ad_visible():
                return True
            screen = self.snapshot()
        return False

    def chapter_title(self, screen: Screen = None):
        return find_chapter_title(screen or self.snapshot())

    def page_signature(self, screen: Screen = None):
        """当前正文页的指纹：用于判断「左滑后页面是否真的翻页」。

        优先用正文 ``pageContentTextView`` 的 content-desc 做 md5；没有
        正文节点时退回「章节标题 + 进度文案」。都没有返回 None。
        """
        screen = screen or self.snapshot()
        for node in screen.nodes:
            if node.rid in config.NOVEL_CONTENT_RIDS:
                text = (node.desc or node.text).strip()
                if text:
                    return hashlib.md5(text.encode("utf-8")).hexdigest()
        title = find_chapter_title(screen)
        progress = screen.find_rid(config.NOVEL_READER_PROGRESS_RID)
        if title or (progress is not None and progress.text.strip()):
            return "%s|%s" % (title or "",
                              progress.text.strip() if progress else "")
        return None

    # ---------- 阅读页：翻页 ----------
    def turn_page(self, screen: Screen = None) -> str:
        """翻一页：在正文区域左滑；有明确「下一页」按钮时才点按钮。

        实测阅读页的「下一章」按钮常驻，点它会直接跳章，因此不在翻页
        候选里。返回实际使用的动作（``swipe`` / ``下一页``），便于排障。
        """
        screen = screen or self.snapshot()
        for text in config.NOVEL_TURN_BUTTON_TEXTS:
            node = screen.find_text(text)
            if node is not None and node.bounds:
                log.debug("点击翻页按钮「%s」@ %s", text, node.bounds)
                self.device.click_bounds(node.bounds)
                return text

        self._swipe_next_page()
        return "swipe"

    def _swipe_next_page(self) -> None:
        """正文区域从右向左滑，翻下一页（也是从介绍页进入正文的手势）。"""
        w, h = self._screen_size()
        y = int(h * config.NOVEL_TURN_SWIPE_Y_RATIO)
        self.device.swipe(int(w * config.NOVEL_TURN_SWIPE_X1_RATIO), y,
                          int(w * config.NOVEL_TURN_SWIPE_X2_RATIO), y,
                          duration=config.NOVEL_TURN_SWIPE_DURATION)

    def _screen_size(self):
        try:
            return self.device.window_size()
        except Exception:
            return 1080, 2340
