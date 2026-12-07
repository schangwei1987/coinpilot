# -*- coding: utf-8 -*-
"""小说频道 / 小说阅读页（看小说领金币任务的基础模块）。

入口与页面
    任务中心「看小说领金币」→「领福利」进入小说频道。频道页按区块展示
    「最近阅读」「推荐小说」等，点一本小说进入阅读页。频道页和阅读页的
    具体控件文案随版本变化，全部收敛在 ``config.NOVEL_*`` 里，模块只做
    「按配置锚点识别 + 统一交互」：

    - 频道页：``最近阅读`` / ``推荐小说`` / ``小说书城`` / ``猜你喜欢``；
    - 阅读页：``上一章`` / ``下一章`` / ``目录`` / ``加入书架`` / ``本章完``，
      或标题里的「第N章」；
    - 金币进度：包含「金币」的文案，优先解析 ``X/Y`` 分数，其次解析
      紧挨「金币」的数字（例如 ``已得 3/10 金币``、``本次 +120金币``）。

统一交互
    ``NovelView`` 提供：
      - ``open_book()``：优先最近阅读，其次推荐小说，点一本书并等待阅读页；
      - ``turn_page()``：正文区域左滑翻下一页（「下一章」常驻，点它会跳章）；
      - ``enter_from_intro()``：推荐小说落在书籍介绍页时，左滑进入正文；
      - ``coin_state()``：读取金币进度 ``(value, 原始文案)``；
      - ``finished()``：页面出现「今日已完成 / 明天再来」等完成提示。

    任务只负责「每 5~10 秒翻一页 + 监测金币变化」，页面识别与退出由
    模块和 Navigator 负责。读不到金币进度时不强行判定结束，只在日志里
    提示，继续按时间上限阅读；连续多页金币不变时由任务换一本小说。
"""
from __future__ import annotations

import logging
import re
import time

from .. import config, timing
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch

log = logging.getLogger(__name__)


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


def is_novel_channel(screen: Screen) -> bool:
    """是否是小说频道页（最近阅读/推荐小说等区块）。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    # 任务中心里也有「看小说领金币」入口行，不能把入口当成频道
    if (config.TASK_CENTER_HINT in screen.xml
            or config.TASK_CENTER_TITLE in screen.xml):
        return False
    if _contains_any(screen, config.NOVEL_CHANNEL_HINTS):
        return True
    return any(rid in screen.xml for rid in config.NOVEL_CHANNEL_RIDS)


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


def find_section_book(screen: Screen, titles):
    """在指定区块标题下方找一本可点的小说，返回 ``(header, node)``。

    Android 无障碍树是扁平的，无法可靠区分「书名文字」和「可点击卡片」：
    优先取可点击节点；如果书名文字本身不可点击，点击文字中心通常也能
    命中父卡片，因此同样作为候选。
    """
    header = find_section_header(screen, titles)
    if header is None or not header.bounds:
        return None, None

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
        return header, None

    def priority(node):
        # 书名节点最可靠；其次是点击态节点；最后才是其它短文案。
        # 不能只按「可点击」排序：排行榜会列出「热门榜」等可点击标签，
        # 可能比真正的书名更靠前。
        if node.rid == config.NOVEL_BOOK_NAME_RID:
            return 0
        return 1 if node.clickable else 2

    candidates.sort(key=lambda n: (priority(n), n.bounds[1], n.bounds[0]))
    return header, candidates[0]


def _is_content_node(node) -> bool:
    return node.rid in config.NOVEL_CONTENT_RIDS


def find_coin_nodes(screen: Screen):
    """所有包含「金币」的文案节点（用于读取金币进度）。

    实测阅读页的进度控件是 ``coin_text``（「260金币」），放在最前面优先解析；
    频道页的「今日已赚」「可领…金币」也一并保留，便于 --inspect 排查。
    正文/简介节点排除，避免小说内容里的「金币」二字被当成进度。
    """
    result = []
    for node in screen.nodes:
        if node.rid == config.NOVEL_READER_COIN_RID:
            result.append(node)
    for node in screen.nodes:
        if node.rid == config.NOVEL_READER_COIN_RID or _is_content_node(node):
            continue
        if any(hint in _label(node) for hint in config.NOVEL_COIN_HINTS):
            result.append(node)
    return result


def parse_coin_value(texts):
    """从金币文案里解析进度值；解析不到返回 None。

    优先 `X/Y` 的 X（今日任务进度通常写成 3/10），否则取紧挨「金币」
    的数字（如 ``+120金币``、``金币余额 1234``）。章节标题里的「金币」
    没有相邻数字，不会误判。
    """
    fractions = []
    numbers = []
    for text in texts:
        for m in re.finditer(config.NOVEL_COIN_FRACTION_RE, text):
            fractions.append(int(m.group(1)))
        for m in re.finditer(config.NOVEL_COIN_NUMBER_RE, text):
            value = m.group(1) or m.group(2)
            if value:
                numbers.append(int(value))
    if fractions:
        return max(fractions)
    if numbers:
        return max(numbers)
    return None


def find_end_hint(screen: Screen) -> str | None:
    """页面出现「今日已完成 / 明天再来」等**界面提示**时返回命中的文案。

    只看短文案节点，并排除小说正文/简介：正文里出现「已领完」「明天再来」
    只是小说情节，不能当成任务完成。
    """
    for node in screen.nodes:
        if _is_content_node(node):
            continue
        text = (node.text or node.desc).strip()
        if not text or len(text) > 40:
            continue
        for hint in config.NOVEL_END_HINTS:
            if hint in text:
                return hint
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
        if (config.TASK_CENTER_HINT in screen.xml
                or config.TASK_CENTER_TITLE in screen.xml) \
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
            match = ModuleMatch(
                self.id, 68,
                [f"text:{hint}"
                 for hint in _contains_any(screen, config.NOVEL_CHANNEL_HINTS)])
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
        """退出阅读页/频道页：先处理退出确认弹窗，再按返回键。"""
        screen = nav.snapshot()

        if any(hint in screen.xml for hint in config.NOVEL_EXIT_CONFIRM_HINTS):
            for text in config.NOVEL_EXIT_CONFIRM_BUTTONS:
                node = screen.find_text(text)
                if node is not None and node.bounds:
                    log.info("小说退出确认弹窗：点击「%s」", text)
                    nav.device.click_bounds(node.bounds)
                    time.sleep(1.2)
                    return True

        log.info("从小说页返回")
        nav.device.press_back()
        time.sleep(1.5)
        return True


class NovelView:
    """小说页操作门面：频道识别、选书、翻页、金币进度。"""

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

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

    # ---------- 频道页：选书 ----------
    def recent_book(self, screen: Screen = None):
        """「最近阅读」区块里的第一本书 ``(header, node)``。"""
        return find_section_book(screen or self.snapshot(),
                                 config.NOVEL_RECENT_SECTIONS)

    def recommend_book(self, screen: Screen = None):
        """「推荐小说 / 猜你喜欢」区块里的第一本书 ``(header, node)``。"""
        return find_section_book(screen or self.snapshot(),
                                 config.NOVEL_RECOMMEND_SECTIONS)

    def open_book(self, screen: Screen = None,
                  prefer_recent: bool = True) -> bool:
        """默认只点「最近阅读」里的一本；没有最近阅读时才回退推荐小说。

        实测两台设备都有「最近阅读」，推荐小说在部分版本还会先落到书籍
        介绍页，因此主流程保持简单：最近阅读优先。
        """
        screen = screen or self.snapshot()
        # 推荐小说点进去有时先落在书籍介绍页：左滑进入正文即可
        if is_intro_page(screen):
            return self.enter_from_intro(screen)
        groups = [
            ("最近阅读", config.NOVEL_RECENT_SECTIONS),
            ("推荐小说", config.NOVEL_RECOMMEND_SECTIONS),
        ]
        if not prefer_recent:
            groups.reverse()
        for label, titles in groups:
            _, book = find_section_book(screen, titles)
            if book is None:
                continue
            if self._open_book_node(book, label):
                return True
            # 点击后页面可能已变化，重新抓一帧再试下一个区块
            screen = self.snapshot()

        for text in config.NOVEL_CONTINUE_TEXTS:
            node = screen.find_text(text)
            if node is not None and node.bounds:
                if self._open_book_node(node, f"「{text}」"):
                    return True

        log.warning("小说频道未找到「最近阅读」或「推荐小说」里可点的小说")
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

    # ---------- 阅读页：金币进度 ----------
    def coin_state(self, screen: Screen = None):
        """返回 ``(进度值, 原始文案)``；页面没有「金币」文案时返回 ``(None, "")``。

        阅读页有 ``coin_text`` 时只以它为准，避免页面上的其它金币提示
        （如「阅读10分钟可得100金币」）把进度值带偏。
        """
        screen = screen or self.snapshot()
        nodes = find_coin_nodes(screen)
        primary = [n for n in nodes
                   if n.rid == config.NOVEL_READER_COIN_RID]
        texts = [_label(n) for n in (primary or nodes) if _label(n)]
        if not texts:
            return None, ""
        return parse_coin_value(texts), " | ".join(texts)

    def coin_progress(self, screen: Screen = None):
        return self.coin_state(screen)[0]

    def finished(self, screen: Screen = None) -> bool:
        screen = screen or self.snapshot()
        return find_end_hint(screen) is not None

    def end_hint(self, screen: Screen = None):
        return find_end_hint(screen or self.snapshot())

    def chapter_title(self, screen: Screen = None):
        return find_chapter_title(screen or self.snapshot())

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
