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
    提示，继续按阅读目标阅读；连续多页金币不变时由任务换一本小说。

    频道页顶部福利卡片暴露服务端阅读进度：未达阶段显示
    「再看N分钟可领X金币」，已达阶段显示「已看N分钟可领X金币」。
    ``find_reading_progress()`` / ``NovelView.reading_progress()`` 解析成
    ``ReadingProgress``，任务据此只补剩余分钟并领取阶段奖励，重跑时天然
    幂等；福利卡片在频道顶部横向轮播里，频道被下滑、轮播被横滑或刚从阅读页
    返回的转场帧都会读不到进度，``NovelView.settle_reading_progress()`` 会先
    回顶/回滚轮播再重试，仍读不到才交给任务回退到本地兜底时长。

    阅读中途可能出现盖住正文中间区域的大面积广告，左滑会被广告吞掉。
    ``NovelView.ad_visible()`` 通过「跳过/关闭」文案、广告标记和大面积
    WebView/VideoView 识别；``dismiss_ad()`` 按「跳过/关闭 → 关闭候选链 →
    返回 → 右上角」处理。即使广告层没有可读文字，任务也会用正文指纹
    （``page_signature()``）判断左滑是否真的翻页，连续不变时尝试恢复。
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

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
    if screen.contains_text(config.TASK_CENTER_HINT,
                            config.TASK_CENTER_TITLE):
        return False
    if _contains_any(screen, config.NOVEL_CHANNEL_HINTS):
        return True
    # 阅读页转场/残影里也会出现 book_name（推荐列表），activity 还是阅读页
    # 时不能只凭 rid 判成频道，否则会把转场帧当成「频道但没有进度卡片」。
    if any(hint in (screen.activity or "")
           for hint in config.NOVEL_READER_ACTIVITY_HINTS):
        return False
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


def _is_reader_chrome(node) -> bool:
    """阅读页自身的标题/正文/进度节点，不能作为广告判断依据。"""
    return _is_content_node(node) or node.rid in config.NOVEL_READER_RIDS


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


@dataclass(frozen=True)
class ReadingProgress:
    """小说频道福利卡片里的服务端阅读进度。

    - ``accumulated_minutes``：页面显示「已看N分钟」时的 N（已到达阶段）；
    - ``remaining_minutes``：页面显示「再看N分钟」时的 N（距下一阶段）；
    - ``claimable``：标题为「已看N分钟…」且未带「明日再来/已领完」等完成文案
      的阶段卡片（可领取）；带完成文案时只计入 ``accumulated_minutes``，
      ``done`` 随之为 True；
    - ``seen``：页面上是否读到任何阅读进度信息。
    """

    accumulated_minutes: int | None = None
    remaining_minutes: int | None = None
    claimable: tuple[str, ...] = ()
    seen: bool = False

    @property
    def done(self) -> bool:
        """已读到进度且没有待领取阶段、也没有下一阶段 → 今日阅读里程碑完成。"""
        return (self.seen and not self.claimable
                and self.remaining_minutes is None)


def find_reading_progress(screen: Screen) -> ReadingProgress:
    """从频道页福利卡片解析阅读进度（只读，不点击）。"""
    done_re = re.compile(config.NOVEL_READING_DONE_RE)
    remain_re = re.compile(config.NOVEL_READING_REMAIN_RE)
    accumulated = None
    remaining = None
    claimable: list[str] = []
    seen = False
    for node in screen.nodes:
        if _is_content_node(node):
            continue
        text = (node.text or node.desc).strip()
        if not text or len(text) > 40:
            continue
        m = done_re.search(text)
        if m:
            seen = True
            value = int(m.group(1))
            accumulated = (value if accumulated is None
                           else max(accumulated, value))
            # 「已看N分钟，明日再来」表示阶段已全部领完，不是可领取项
            if not any(hint in text
                       for hint in config.NOVEL_READING_DONE_TITLE_HINTS):
                if text not in claimable:
                    claimable.append(text)
            continue
        m = remain_re.search(text)
        if m:
            seen = True
            value = int(m.group(1))
            remaining = (value if remaining is None
                         else min(remaining, value))
    return ReadingProgress(
        accumulated_minutes=accumulated,
        remaining_minutes=remaining,
        claimable=tuple(claimable),
        seen=seen,
    )


def find_reward_cards(screen: Screen) -> list:
    """频道页顶部福利卡片节点（用于判断卡片区是否在屏幕上/取轮播行位置）。

    只凭卡片容器判断，不要求读到进度文案：容器在但进度卡不在，说明是
    横向轮播被滑走了；容器本身不在，说明频道被下滑滚出了顶部。
    """
    return [node for node in screen.nodes
            if node.rid in config.NOVEL_REWARD_CARD_RIDS and node.bounds]


def find_reward_claim_button(screen: Screen, title_hints):
    """只在最前面的小说福利卡片中找指定「立即领取」按钮。"""
    cards = [
        node for node in screen.nodes
        if node.rid == config.NOVEL_REWARD_CLAIM_CARD_RID and node.bounds
    ]
    if not cards:
        return None
    card = min(cards, key=lambda node: node.bounds[0])
    cx1, cy1, cx2, cy2 = card.bounds

    def inside_front_card(node):
        x1, y1, x2, y2 = node.bounds
        return cx1 <= x1 and y1 >= cy1 and x2 <= cx2 and y2 <= cy2

    titles = [
        node for node in screen.nodes
        if node.rid == config.NOVEL_REWARD_CLAIM_TITLE_RID
        and node.bounds
        and inside_front_card(node)
        and any(hint in node.text.replace(" ", "")
                for hint in title_hints)
    ]
    buttons = [
        node for node in screen.nodes
        if node.rid == config.NOVEL_REWARD_CLAIM_BUTTON_RID
        and node.text.strip() == config.NOVEL_REWARD_CLAIM_BUTTON_TEXT
        and node.bounds
        and inside_front_card(node)
    ]
    for title in titles:
        _, ty1, tx2, ty2 = title.bounds
        for button in buttons:
            bx1, by1, _, by2 = button.bounds
            # 标题在对应按钮左侧且纵向对齐，排除相邻卡片露出的标题。
            if tx2 <= bx1 and max(ty1, by1) <= min(ty2, by2):
                return title, button
    return None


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
    """页面出现**阅读任务完成**的界面提示时返回命中的文案。

    不能只看「明日再来」这种泛文案：频道页的签到/任务卡片会显示它，
    但阅读任务并未完成。因此：
      - 排除正文/简介和签到卡片 RID（``NOVEL_END_EXCLUDE_RIDS``）；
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

        if screen.contains_text(*config.NOVEL_EXIT_CONFIRM_HINTS):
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

    def claim_ready_rewards(self) -> set[str]:
        """领取前置福利卡片中已完成的指定项目。"""
        if not self.is_channel():
            log.warning("当前不在小说频道，跳过福利领取")
            return set()

        claimed = set()
        for pass_index in range(2):
            for _ in config.NOVEL_REWARD_CLAIM_TARGETS:
                screen = self.snapshot()
                if not is_novel_channel(screen):
                    log.warning("领取期间已离开小说频道，停止继续点击")
                    break

                clicked = False
                for name, hints in config.NOVEL_REWARD_CLAIM_TARGETS:
                    if name in claimed:
                        continue
                    match = find_reward_claim_button(screen, hints)
                    if match is None:
                        continue
                    title, button = match
                    log.info("第 %d 轮领取小说福利「%s」(%s) @ %s",
                             pass_index + 1, name, title.text, button.bounds)
                    self.device.click_bounds(button.bounds)
                    claimed.add(name)
                    clicked = True
                    time.sleep(1.0)
                    break
                if not clicked:
                    log.info("第 %d 轮首卡没有新的目标“立即领取”项",
                             pass_index + 1)
                    break
            if pass_index == 0:
                log.info("第一轮完成，等待刷新后从首卡再检查一轮")
                time.sleep(1.0)

        log.info("小说福利领取完成：%s",
                 "、".join(sorted(claimed)) if claimed else "没有可领取项")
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

    def reading_progress(self, screen: Screen = None) -> ReadingProgress:
        """频道页服务端阅读进度（已看/再看 N 分钟）。"""
        return find_reading_progress(screen or self.snapshot())

    def scroll_to_top(self, screen: Screen = None) -> None:
        """手指下拉把频道滚回顶部（福利卡片在顶部，滚出屏幕会读不到进度）。"""
        w, h = self._screen_size()
        y1_ratio, y2_ratio = config.NOVEL_CHANNEL_PULL_TOP
        self.device.swipe(w // 2, int(h * y1_ratio),
                          w // 2, int(h * y2_ratio), duration=0.3)
        time.sleep(0.8)

    def rewind_reward_cards(self, screen: Screen = None) -> bool:
        """把频道顶部福利卡片轮播往右滚回（进度卡可能被横滑出屏幕）。

        只有看到卡片节点时才动手，避免在频道其它位置乱横滑；
        找不到卡片行时返回 False。
        """
        screen = screen or self.snapshot()
        cards = find_reward_cards(screen)
        if cards:
            _, y1, _, y2 = max(cards, key=lambda n: n.area).bounds
            y = (y1 + y2) // 2
        else:
            _, h = self._screen_size()
            y = int(h * config.NOVEL_CARD_REWIND_Y_RATIO)
        w, _ = self._screen_size()
        x1_ratio, x2_ratio = config.NOVEL_CARD_REWIND_X
        self.device.swipe(int(w * x1_ratio), y,
                          int(w * x2_ratio), y, duration=0.3)
        time.sleep(0.6)
        return bool(cards)

    def settle_reading_progress(self, screen: Screen = None,
                                attempts: int = None,
                                interval: float = None) -> ReadingProgress:
        """读频道页服务端进度；读不到时先恢复视图再多试几次。

        福利卡片在频道顶部横向轮播里，实测三种情况都会让 ``seen=False``：
        频道被下滑、轮播被横滑、刚从阅读页返回的转场帧。先尝试读一次；
        读不到时每轮按当前状态恢复（卡片区不在 → 回顶；卡片区在但进度卡
        不在 → 回滚轮播；其它 → 等待转场），等一会儿再读，直到读到或
        尝试次数用完。
        """
        attempts = (config.NOVEL_PROGRESS_RETRY_ATTEMPTS
                    if attempts is None else attempts)
        interval = (config.NOVEL_PROGRESS_RETRY_INTERVAL
                    if interval is None else interval)
        screen = screen or self.snapshot()
        progress = find_reading_progress(screen)
        if progress.seen:
            return progress
        for attempt in range(1, attempts + 1):
            if is_novel_channel(screen):
                if find_reward_cards(screen):
                    log.info("  进度卡片不在可见位置，回滚福利轮播（%d/%d）",
                             attempt, attempts)
                    self.rewind_reward_cards(screen)
                else:
                    log.info("  福利卡片区不在屏幕上，回顶频道（%d/%d）",
                             attempt, attempts)
                    self.scroll_to_top(screen)
            time.sleep(interval)
            screen = self.snapshot()
            progress = find_reading_progress(screen)
            if progress.seen:
                return progress
        cards = [(node.text or node.desc or "").strip()
                 for node in find_reward_cards(screen)]
        log.warning("  多次尝试仍未读到阅读进度（频道=%s，卡片=%s）",
                    is_novel_channel(screen),
                    "、".join(t for t in cards if t) or "无")
        return progress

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
