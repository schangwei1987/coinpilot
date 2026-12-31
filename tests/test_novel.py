# -*- coding: utf-8 -*-
"""看小说领金币：频道/阅读页识别、卡片进度与领奖、任务流程。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.novel import (
    CARD_KIND_DURATION, CARD_KIND_LISTEN, CARD_KIND_READING, CARD_KIND_SIGNIN,
    NovelCard, NovelModule, NovelReadingState, NovelView, describe_card,
    find_ad_close_node, find_ad_container, find_ad_label_node,
    find_ad_skip_node, find_end_hint, find_large_ad_overlay,
    find_book_cards, find_book_title, find_novel_cards, find_section_book,
    find_section_books, is_book_end_page, is_intro_page,
    is_novel_channel, is_novel_page, is_novel_reader, next_stage_minutes,
    parse_reading_minutes)
from coinpilot.apps.kuaishou.overlays import OverlayRegistry
from coinpilot.screen import Screen, parse_nodes
from coinpilot.apps.kuaishou.tasks.watch_novel import WatchNovelTask
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry

PKG = "com.kuaishou.nebula"
HOME = "com.kuaishou.nebula.HomeActivity"
PREFIX = "com.kuaishou.nebula.growth_novel_plugin:id/"


class _FakeClock:
    """每次读取向前推进固定秒数，用于验证按分钟计的目标逻辑。"""

    def __init__(self, step=10.0):
        self.now = 0.0
        self.step = step

    def __call__(self):
        self.now += self.step
        return self.now


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]", package=None):
    pkg_attr = f' package="{package}"' if package else ""
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"{pkg_attr}/>')


def make_screen(*nodes, activity=HOME, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def _bounds(b):
    return f"[{b[0]},{b[1]}][{b[2]},{b[3]}]"


def card_nodes(x0, title="", sub="", button="", stages=(), width=1080,
               y0=588, card_w=870):
    """按真机布局生成一张卡片在横向位置 ``x0`` 的节点（超出屏幕的节点裁掉）。"""
    def clip(x1, y1, x2, y2):
        x1c, x2c = max(0, x1), min(width, x2)
        if x1c >= x2c:
            return None
        return (x1c, y1, x2c, y2)

    nodes = []
    root = clip(x0, y0, x0 + card_w, y0 + 330)
    if root is None:
        return nodes
    nodes.append(node("", rid=PREFIX + "task_item_root", bounds=_bounds(root)))

    def add(text, rid, x1, y1, x2, y2):
        if not text:
            return
        b = clip(x1, y1, x2, y2)
        if b:
            nodes.append(node(text, rid=rid, bounds=_bounds(b)))

    add(title, PREFIX + "task_item_title", x0 + 48, y0 + 57, x0 + 555, y0 + 123)
    add(sub, PREFIX + "task_item_sub_title", x0 + 48, y0 + 186,
        x0 + 555, y0 + 234)
    for i, stage in enumerate(stages):
        add(stage, PREFIX + "stage_item_text", x0 + 33 + i * 174, y0 + 225,
            x0 + 207 + i * 174, y0 + 273)
    add(button, PREFIX + "task_item_button", x0 + 594, y0 + 108,
        x0 + 822, y0 + 222)
    return nodes


SIGNIN_CARD = dict(title="今日签到领88金币", button="立即领取",
                   stages=("今天", "明天", "3天"))
SIGNIN_DONE_CARD = dict(title="明日签到领460金币", button="明日再来",
                        stages=("已领", "已领", "明天"))
DURATION_CARD = dict(title="再看20分钟可领286金币", button="去阅读",
                     stages=("已领", "60分钟", "120分钟"))
DURATION_DONE_CARD = dict(title="已看60分钟可领286金币", button="立即领取",
                          stages=("已领", "60分钟", "120分钟"))
LISTEN_CARD = dict(title="再听1分钟可领19金币", button="去听书",
                   stages=("1分钟", "5分钟", "15分钟"))
LISTEN_CLAIMABLE_CARD = dict(title="已听5分钟可领134金币", button="立即领取",
                             stages=("1分钟", "5分钟", "15分钟"))
READING_CARD = dict(title="边看小说边赚金币", sub="有74金币可领取",
                    button="立即领取")
READING_DONE_CARD = dict(title="边看小说边赚金币", sub="累计获得924金币",
                         button="去阅读")


def channel_screen(*cards, offset=0, left_padding=57):
    """渲染一个横向卡片列表（offset=0 为最左）。"""
    nodes = [node("最近阅读", bounds="[57,1044][273,1117]"),
             node("推荐小说", bounds="[57,1600][261,1674]")]
    for i, card in enumerate(cards):
        x0 = left_padding + i * 907 - offset
        nodes += card_nodes(x0, **card)
    return make_screen(*nodes)


def reader_screen(text="上一章", coin="本次 +120金币"):
    nodes = [node("第12章 深夜来电", bounds="[120,150][960,220]")]
    if text:
        nodes.append(node(text, clickable=True, bounds="[800,2100][1000,2180]"))
    if coin:
        nodes.append(node(coin, bounds="[40,80][500,140]"))
    return make_screen(*nodes)


class FakeCarouselDevice:
    """模拟频道页卡片横向 RecyclerView：慢速滑动按 1:1 移动内容。"""

    def __init__(self, cards, offset=0, left_padding=57):
        self.cards = [dict(c) for c in cards]
        self.width, self.height = 1080, 2340
        self.left_padding = left_padding
        self.card_width = 870
        self.gap = 37
        self.offset = offset
        self.max_offset = max(
            0, len(cards) * (self.card_width + self.gap) - self.gap
            - (self.width - 2 * left_padding))
        self.swipes = []
        self.taps = []
        self.on_click = None

    def window_size(self):
        return self.width, self.height

    def app_current(self):
        return PKG, "com.kuaishou.novel.home.NovelHomeActivity"

    def swipe(self, x1, y1, x2, y2, duration=None):
        self.swipes.append((x1, y1, x2, y2, duration))
        dx = x1 - x2
        self.offset = max(0, min(self.max_offset, self.offset + dx))

    def click_bounds(self, bounds):
        self.taps.append(bounds)
        if self.on_click is not None:
            self.on_click(bounds)

    def card_at(self, bounds):
        cx = (bounds[0] + bounds[2]) // 2
        for i in range(len(self.cards)):
            x0 = self.left_padding + i * (self.card_width + self.gap) - self.offset
            if x0 <= cx <= x0 + self.card_width:
                return i
        return None

    def dump(self):
        nodes = [node("最近阅读", bounds="[57,1044][273,1117]"),
                 node("推荐小说", bounds="[57,1600][261,1674]")]
        for i, card in enumerate(self.cards):
            x0 = self.left_padding + i * (self.card_width + self.gap) - self.offset
            nodes += card_nodes(x0, **card)
        return "<hierarchy>" + "".join(nodes) + "</hierarchy>"


class NovelParsingTest(unittest.TestCase):
    def test_detect_channel(self):
        match = NovelModule().detect(channel_screen(SIGNIN_CARD))
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 68)
        self.assertIn("text:最近阅读", match.signals)
        self.assertIn("text:推荐小说", match.signals)

    def test_detect_new_channel_without_recent_section(self):
        # 2026-12-31 202 实测：冷启动没读过书时频道页只有福利卡片 + 排行榜，
        # 没有「最近阅读/推荐小说」，书名 RID 是 ug_novel_rank_list_*。
        screen = make_screen(
            node("", rid=PREFIX + "home_root", cls="android.view.ViewGroup",
                 bounds="[0,0][1080,2310]"),
            node("", rid=PREFIX + "task_recycle",
                 cls="androidx.recyclerview.widget.RecyclerView",
                 bounds="[0,567][1080,897]"),
            node("", rid=PREFIX + "task_item_root",
                 cls="android.widget.RelativeLayout",
                 bounds="[57,567][927,897]"),
            node("今日签到领88金币", rid=PREFIX + "task_item_title",
                 bounds="[105,624][612,690]"),
            node("立即领取", rid=PREFIX + "task_item_button",
                 bounds="[651,675][879,789]"),
            node("排行榜", rid=PREFIX + "ug_novel_rank_list_module_title",
                 bounds="[57,1029][219,1102]"),
            node("斗破苍穹", rid=PREFIX + "ug_novel_rank_list_book_name",
                 bounds="[288,1303][630,1368]"),
            node("搜书名/作者", rid=PREFIX + "search_bar_edit",
                 bounds="[249,123][909,243]"),
            node("今日已赚", rid=PREFIX + "task_title",
                 bounds="[57,453][273,519]"),
            node("做任务赚金币", rid=PREFIX + "task_sub_title",
                 bounds="[830,462][1046,510]"),
            node("内容公示", rid=PKG + ":id/title",
                 bounds="[120,702][960,811]"),
            node("我知道了", rid=PKG + ":id/positive", clickable=True,
                 bounds="[120,1536][960,1680]"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertTrue(is_novel_channel(screen))
        self.assertTrue(is_novel_page(screen))
        match = NovelModule().detect(screen)
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 68)
        self.assertIn(f"rid:{PREFIX}home_root", match.signals)
        self.assertIn("activity:com.kuaishou.novel.home.NovelHomeActivity",
                      match.signals)

    def test_detect_channel_by_home_activity(self):
        screen = make_screen(
            node("搜书名/作者", rid=PREFIX + "search_bar_edit"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertTrue(is_novel_channel(screen))
        match = NovelModule().detect(screen)
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 68)

    def test_search_bar_with_rank_list_fallback(self):
        screen = make_screen(
            node("搜书名/作者", rid=PREFIX + "search_bar_edit"),
            node("斗破苍穹", rid=PREFIX + "ug_novel_rank_list_book_name"),
            activity="com.kuaishou.nebula.HomeActivity")
        self.assertTrue(is_novel_channel(screen))

    def test_rank_subpage_is_not_channel(self):
        screen = make_screen(
            node("排行榜", rid=PREFIX + "ug_novel_rank_list_module_title"),
            node("斗破苍穹", rid=PREFIX + "ug_novel_rank_list_book_name"),
            activity="com.kuaishou.novel.rank.NovelRankListActivity")
        self.assertFalse(is_novel_channel(screen))

    def test_reader_inside_novel_home_activity_is_not_channel(self):
        screen = make_screen(
            node("第12章 深夜来电"),
            node("上一章", clickable=True, bounds="[800,2100][1000,2180]"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertFalse(is_novel_channel(screen))
        self.assertTrue(is_novel_reader(screen))

    def test_detect_reader(self):
        match = NovelModule().detect(reader_screen())
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 70)
        self.assertIn("text:上一章", match.signals)

    def test_intro_page_is_not_reader(self):
        # 推荐小说先落到书籍介绍页：有工具栏/金币，但没有正文锚点
        screen = make_screen(
            node("上一章", clickable=True, bounds="[45,2024][153,2073]"),
            node("目录", bounds="[138,2257][222,2298]"),
            node("七零军婚，我靠发癫重启人生！",
                 rid=PREFIX + "tv_intro_text",
                 bounds="[120,1409][960,1925]"),
            node("370金币", rid=config.NOVEL_READER_COIN_RID,
                 bounds="[825,170][948,209]"))
        self.assertTrue(is_intro_page(screen))
        self.assertFalse(is_novel_reader(screen))
        match = NovelModule().detect(screen)
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 66)

    def test_task_center_entry_is_not_novel(self):
        screen = make_screen(node("任务中心"), node("看小说领金币"),
                             node("去领取"))
        self.assertFalse(is_novel_channel(screen))
        self.assertIsNone(NovelModule().detect(screen))

    def test_system_notification_does_not_block_novel_channel(self):
        screen = make_screen(
            node(desc="云空间通知：【任务中心】您有免费云空间待领取",
                 package="com.android.systemui",
                 bounds="[448,21][487,108]"),
            node("最近阅读", bounds="[57,1023][273,1096]"),
            node("推荐小说", bounds="[57,1582][261,1674]"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertTrue(is_novel_channel(screen))
        match = NovelModule().detect(screen)
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 68)

    def test_find_section_book_skips_more_and_picks_first_title(self):
        screen = make_screen(
            node("最近阅读", bounds="[40,300][200,340]"),
            node("更多", bounds="[900,300][1000,340]"),
            node("换一换", bounds="[900,360][1000,400]"),
            node("我在末世开超市", bounds="[40,380][400,430]"),
            node("第二本小说", bounds="[40,520][400,570]"),
            node("推荐小说", bounds="[40,700][200,740]"),
            node("都市之最强赘婿", bounds="[40,790][400,840]"),
        )
        header, book = find_section_book(screen, config.NOVEL_RECENT_SECTIONS)
        self.assertEqual(header.text, "最近阅读")
        self.assertEqual(book.text, "我在末世开超市")

    def test_section_book_prefers_book_name_over_rank_labels(self):
        # 实测另一台设备的频道页在「最近阅读」下方还有「排行榜/热门榜」，
        # 这些可点击标签不能被当成最近阅读的书。
        screen = make_screen(
            node("最近阅读", bounds="[57,912][273,985]"),
            node("更多", clickable=True, bounds="[915,922][1023,975]"),
            node("连载", bounds="[69,1033][147,1081]"),
            node("夏洛可公寓", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[321,1027][891,1086]"),
            node("排行榜", clickable=True, bounds="[57,1471][219,1544]"),
            node("热门榜", clickable=True, bounds="[57,1586][285,1691]"),
        )
        _, book = find_section_book(screen, config.NOVEL_RECENT_SECTIONS)
        self.assertEqual(book.text, "夏洛可公寓")

    def test_recommend_section_book(self):
        screen = make_screen(
            node("最近阅读", bounds="[40,300][200,340]"),
            node("推荐小说", bounds="[40,700][200,740]"),
            node("都市之最强赘婿", bounds="[40,790][400,840]"),
        )
        header, book = find_section_book(screen, config.NOVEL_RECOMMEND_SECTIONS)
        self.assertEqual(header.text, "推荐小说")
        self.assertEqual(book.text, "都市之最强赘婿")

    # ---------- 卡片解析 ----------
    def test_find_cards_groups_by_container_and_kind(self):
        screen = channel_screen(READING_CARD, SIGNIN_DONE_CARD, DURATION_CARD)
        cards = find_novel_cards(screen, width=1080)
        self.assertEqual([c.kind for c in cards],
                         [CARD_KIND_READING, CARD_KIND_SIGNIN])
        self.assertEqual(cards[0].button, "立即领取")
        self.assertTrue(cards[0].button_visible)
        # 第三张卡片在屏幕右侧外，滑过去后才能读到
        screen = channel_screen(READING_CARD, SIGNIN_DONE_CARD, DURATION_CARD,
                                offset=1600)
        cards = [c for c in find_novel_cards(screen, width=1080) if c.title]
        self.assertEqual(cards[0].kind, CARD_KIND_DURATION)
        self.assertEqual(cards[0].title, "再看20分钟可领286金币")
        self.assertEqual(cards[0].stages, ("已领", "60分钟", "120分钟"))
        self.assertTrue(cards[0].title_visible)
        self.assertTrue(cards[0].stages_visible)

    def test_clipped_card_title_not_visible(self):
        # 卡片在最左/最右只露出一部分时，标题节点被裁切，不能当完整帧
        screen = channel_screen(READING_CARD, SIGNIN_DONE_CARD, offset=0)
        cards = find_novel_cards(screen, width=1080)
        self.assertEqual(len(cards), 2)
        self.assertTrue(cards[0].title_visible)
        self.assertFalse(cards[1].title_visible)

    def test_parse_reading_minutes_from_remaining(self):
        screen = channel_screen(DURATION_CARD)
        card = find_novel_cards(screen, width=1080)[0]
        self.assertEqual(next_stage_minutes(card.stages), 60)
        self.assertEqual(parse_reading_minutes(card), 40)   # 60 - 20

    def test_parse_reading_minutes_from_remaining_second_stage(self):
        card = dict(title="再看1分钟可领286金币", button="去阅读",
                    stages=("已领", "60分钟", "120分钟"))
        screen = channel_screen(card)
        found = find_novel_cards(screen, width=1080)[0]
        self.assertEqual(parse_reading_minutes(found), 59)  # 60 - 1

    def test_parse_reading_minutes_from_reached_stage(self):
        screen = channel_screen(DURATION_DONE_CARD)
        found = find_novel_cards(screen, width=1080)[0]
        self.assertEqual(parse_reading_minutes(found), 60)

    def test_parse_reading_minutes_done_title(self):
        card = dict(title="已看120分钟，明日再来",
                    stages=("已领", "已领", "已领"))
        screen = channel_screen(card)
        found = find_novel_cards(screen, width=1080)[0]
        self.assertEqual(parse_reading_minutes(found), 120)
        state = describe_card(found)
        self.assertTrue(state.done)

    def test_parse_reading_minutes_needs_full_stages(self):
        # 标题完整但阶段被裁掉时，「再看N分钟」算不出已读分钟
        card = NovelCard(kind=CARD_KIND_DURATION, title="再看20分钟可领286金币",
                         button="去阅读", stages=("已领",),
                         title_visible=True, stages_visible=False)
        self.assertIsNone(parse_reading_minutes(card))

    def test_listen_card_is_recognized_separately(self):
        # 听小说卡片也带「N分钟」阶段，不能当成阅读时长卡片
        screen = channel_screen(LISTEN_CARD)
        found = find_novel_cards(screen, width=1080)[0]
        self.assertEqual(found.kind, CARD_KIND_LISTEN)
        self.assertIsNone(parse_reading_minutes(found))
        state = describe_card(found)
        self.assertFalse(state.done)
        self.assertFalse(state.claimable)

        claimable = describe_card(
            find_novel_cards(channel_screen(LISTEN_CLAIMABLE_CARD),
                             width=1080)[0])
        self.assertTrue(claimable.claimable)
        self.assertFalse(claimable.done)

    def test_listen_card_button_alone_identifies_kind(self):
        # 标题没写「听」时，按钮「去听书」也能识别
        card = dict(title="再看1分钟可领19金币", button="去听书",
                    stages=("1分钟", "5分钟", "15分钟"))
        found = find_novel_cards(channel_screen(card), width=1080)[0]
        self.assertEqual(found.kind, CARD_KIND_LISTEN)

    def test_describe_cards(self):
        def one(card):
            return describe_card(
                find_novel_cards(channel_screen(card), width=1080)[0])

        unsigned = one(SIGNIN_CARD)
        self.assertFalse(unsigned.done)
        self.assertTrue(unsigned.claimable)
        signed = one(SIGNIN_DONE_CARD)
        self.assertTrue(signed.done)
        self.assertFalse(signed.claimable)
        reading = one(READING_CARD)
        self.assertFalse(reading.done)
        self.assertTrue(reading.claimable)
        reading_done = one(READING_DONE_CARD)
        self.assertTrue(reading_done.done)
        self.assertFalse(reading_done.claimable)
        duration = one(DURATION_DONE_CARD)
        self.assertTrue(duration.claimable)
        self.assertEqual(duration.minutes, 60)
        self.assertFalse(duration.done)

    def test_end_hint(self):
        screen = make_screen(node("今日已完成，明天再来"))
        self.assertEqual(find_end_hint(screen), "今日已完成")

    def test_end_hint_ignores_novel_content(self):
        # 正文里出现「已领完/明天再来」只是小说情节，不是任务完成
        screen = make_screen(
            node("他拿完奖励，已经领完了，明天再来吧",
                 rid=PREFIX + "pageContentTextView"))
        self.assertIsNone(find_end_hint(screen))

    def test_end_hint_ignores_card_texts(self):
        # 频道卡片里的「明日再来 / 今日已完成」不是页面完成提示
        for text in ("明日再来", "今日已完成", "明日签到领88金币，明日再来"):
            screen = make_screen(node(text, rid=PREFIX + "task_item_title"))
            self.assertIsNone(find_end_hint(screen), text)

    def test_end_hint_weak_phrase_needs_context(self):
        self.assertIsNone(find_end_hint(make_screen(node("明日再来"))))
        screen = make_screen(node("今日阅读金币已领完，明日再来"))
        self.assertEqual(find_end_hint(screen), "明日再来")

    def test_reader_activity_transition_is_not_channel(self):
        rid = config.NOVEL_BOOK_NAME_RID
        screen = make_screen(
            node("婚过无爱", rid=rid, bounds="[321,1138][891,1197]"),
            activity="com.kuaishou.novel.home.read.ReaderActivityV2")
        self.assertFalse(is_novel_channel(screen))
        screen2 = make_screen(
            node("婚过无爱", rid=rid, bounds="[321,1138][891,1197]"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertTrue(is_novel_channel(screen2))

    def test_ad_overlay_detected_by_skip_button(self):
        screen = make_screen(
            node("第2章 危险的电话", rid=config.NOVEL_READER_RIDS[0]),
            node("跳过广告 5s", clickable=True,
                 bounds="[840,200][1020,280]"),
            node("广告", bounds="[45,300][120,350]"))
        self.assertTrue(NovelView(None, None).ad_visible(screen))
        self.assertEqual(find_ad_skip_node(screen).text, "跳过广告 5s")
        self.assertEqual(find_ad_label_node(screen).text, "广告")
        self.assertEqual(find_ad_close_node(screen).text, "跳过广告 5s")

    def test_large_centered_ad_overlay_detected(self):
        screen = make_screen(
            node("", cls="android.view.ViewGroup", bounds="[0,0][1080,2340]"),
            node("", cls="android.webkit.WebView", bounds="[30,500][1050,1850]"))
        self.assertIsNotNone(find_large_ad_overlay(screen))

    def test_real_ad_card_layout_uses_anonymous_x(self):
        """实测广告卡片：整卡可点，真正的关闭 X 是右上角 30×30 匿名 ImageView。"""
        class FakeDevice:
            def window_size(self):
                return 1080, 2310

        screen = make_screen(
            node("第4章 被人盯上的房子", rid=config.NOVEL_READER_RIDS[0],
                 bounds="[123,165][708,211]"),
            node("", rid=PREFIX + "pageAdPageView", bounds="[0,323][1080,2100]"),
            node("", rid="com.kuaishou.nebula:id/fl_ad_container",
                 bounds="[135,427][945,1867]"),
            node("广告", bounds="[813,450][867,487]"),
            node("", cls="android.widget.ImageView", clickable=True,
                 bounds="[873,454][903,484]"),
            node("免费观看", cls="android.widget.Button", clickable=True,
                 bounds="[171,1721][909,1829]"))
        self.assertTrue(find_ad_container(screen))
        self.assertEqual(find_ad_label_node(screen).text, "广告")
        view = NovelView(FakeDevice(),
                         SimpleNamespace(overlays=OverlayRegistry(FakeDevice())))
        self.assertTrue(view.ad_visible(screen))
        cand = view._close_candidate(screen)
        self.assertIsNotNone(cand)
        self.assertEqual(cand.bounds, (873, 454, 903, 484))
        self.assertEqual(cand.tap_point, (888, 469))

    def test_ad_fallback_taps_below_ad_card(self):
        """找不到关闭控件时，点广告卡片正下方的空白区域跳过。"""
        class FakeDevice:
            def __init__(self):
                self.taps = []

            def window_size(self):
                return 1080, 2310

            def tap(self, x, y):
                self.taps.append((x, y))

        screen = make_screen(
            node("第4章 被人盯上的房子", rid=config.NOVEL_READER_RIDS[0]),
            node("", rid="com.kuaishou.nebula:id/fl_ad_container",
                 bounds="[135,427][945,1867]"))
        device = FakeDevice()
        view = NovelView(device, None)
        with mock.patch.object(view, "ad_visible", return_value=False), \
                mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertTrue(view.dismiss_ad(screen))
        x, y = device.taps[0]
        self.assertEqual(x, 540)
        self.assertEqual(y, 1867 + config.NOVEL_AD_SKIP_TAP_OFFSET)

    def test_novel_content_is_not_ad(self):
        screen = make_screen(
            node("他跳过广告，继续看报纸", rid=config.NOVEL_CONTENT_RIDS[0],
                 bounds="[0,300][1080,1800]"))
        self.assertIsNone(find_ad_skip_node(screen))
        self.assertFalse(NovelView(None, None).ad_visible(screen))

    def test_turn_page_swipes_left(self):
        class FakeDevice:
            def __init__(self):
                self.swipes = []

            def window_size(self):
                return 1080, 2340

            def swipe(self, x1, y1, x2, y2, duration=None):
                self.swipes.append((x1, y1, x2, y2, duration))

        device = FakeDevice()
        view = NovelView(device, None)
        action = view.turn_page(reader_screen())
        self.assertEqual(action, "swipe")
        x1, y1, x2, y2, duration = device.swipes[0]
        self.assertGreater(x1, x2)          # 从右向左
        self.assertEqual(y1, y2)
        self.assertGreater(duration, 0)


class NovelBookEndTest(unittest.TestCase):
    """小说连载看完结束页识别（202 实测结构）。"""

    def test_end_page_by_rid_and_hints(self):
        screen = make_screen(
            node("被渣后，闪婚千亿总裁", rid=config.NOVEL_BOOK_TITLE_RID,
                 bounds="[123,165][513,211]"),
            node("未完待续..", rid=PREFIX + "tv_serial",
                 bounds="[0,473][1080,561]"),
            node("作者努力更新中，明天再来看吧", rid=PREFIX + "tv_serial_desc",
                 bounds="[0,579][1080,632]"),
            node("去书城", rid=PREFIX + "tv_goto_store", clickable=True,
                 bounds="[558,716][1044,848]"),
        )
        self.assertTrue(is_book_end_page(screen))
        self.assertEqual(find_book_title(screen), "被渣后，闪婚千亿总裁")

    def test_end_page_hint_without_rid(self):
        screen = make_screen(node("未完待续..", bounds="[0,473][1080,561]"))
        self.assertTrue(is_book_end_page(screen))

    def test_normal_reader_and_channel_are_not_end_page(self):
        self.assertFalse(is_book_end_page(reader_screen()))
        self.assertFalse(is_book_end_page(channel_screen(SIGNIN_CARD)))

    def test_end_page_content_is_ignored(self):
        screen = make_screen(
            node("未完待续", rid=PREFIX + "pageContentTextView",
                 bounds="[60,300][1020,1800]"))
        self.assertFalse(is_book_end_page(screen))

    def test_find_section_books_returns_all_recommendations(self):
        screen = make_screen(
            node("推荐小说", bounds="[57,908][261,1000]"),
            node("超级吞噬系统", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[57,1680][522,1745]"),
            node("七零闪婚", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[558,1680][1023,1745]"),
            node("斗破苍穹",
                 rid=PREFIX + "ug_novel_rank_list_book_name",
                 bounds="[288,1856][630,1921]"),
        )
        _, books = find_section_books(screen, config.NOVEL_RECOMMEND_SECTIONS)
        self.assertEqual([b.text for b in books],
                         ["超级吞噬系统", "七零闪婚"])

    def test_find_book_cards_without_section_header(self):
        # 推荐区块标题滚出视口时，直接按 book_name RID 收集可见书卡
        screen = make_screen(
            node("搜书名/作者", rid=PREFIX + "search_bar_edit",
                 bounds="[249,144][909,264]"),
            node("贬妻为妾？重生后侯门主母另谋高嫁",
                 rid=config.NOVEL_BOOK_NAME_RID, bounds="[558,855][1023,920]"),
            node("断亲后，长姐带着娘家人发家致富",
                 rid=config.NOVEL_BOOK_NAME_RID, bounds="[57,855][522,920]"),
            node("更多", rid=PREFIX + "more", bounds="[915,1054][1023,1107]"),
            node("断亲后，长姐带着娘家人发家致富",
                 rid=config.NOVEL_BOOK_NAME_RID, bounds="[57,855][522,920]"),
        )
        cards = find_book_cards(screen)
        self.assertEqual([c.text for c in cards],
                         ["断亲后，长姐带着娘家人发家致富",
                          "贬妻为妾？重生后侯门主母另谋高嫁"])


class NovelCardSweepTest(unittest.TestCase):
    """真机卡片横向滑动：读取进度只滑不点，领奖逐个点「立即领取」。"""

    def test_read_progress_finds_duration_card_at_any_position(self):
        for order in (
                [READING_CARD, SIGNIN_DONE_CARD, DURATION_CARD],
                [DURATION_CARD, READING_DONE_CARD, SIGNIN_DONE_CARD],
                [SIGNIN_DONE_CARD, READING_DONE_CARD, DURATION_CARD],
        ):
            device = FakeCarouselDevice(order)
            view = NovelView(device, None)
            with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
                minutes = view.read_reading_progress()
            self.assertEqual(minutes, 40, order)
            self.assertEqual(device.taps, [])      # 只滑不点

    def test_read_progress_from_rightmost_rolls_back_safely(self):
        device = FakeCarouselDevice(
            [READING_CARD, SIGNIN_DONE_CARD, DURATION_CARD],
            offset=1718)                            # 已在最右端
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            minutes = view.read_reading_progress()
        self.assertEqual(minutes, 40)
        # 回滚最左时每次右滑都不能超过剩余可滚动距离（否则触发页面返回）
        self.assertTrue(device.swipes)
        self.assertGreaterEqual(device.offset, 0)
        # 最终能读到进度卡片，说明确实回滚到了最左再扫到最右
        self.assertGreater(len(device.swipes), 1)

    def test_read_progress_never_swipes_right_at_leftmost(self):
        device = FakeCarouselDevice(
            [READING_CARD, SIGNIN_DONE_CARD, DURATION_CARD])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            view.read_reading_progress()
        right_swipes = [s for s in device.swipes if s[2] > s[0]]
        self.assertEqual(right_swipes, [])          # 已在最左，不再右滑

    def test_read_progress_returns_none_without_duration_card(self):
        device = FakeCarouselDevice([READING_CARD, SIGNIN_DONE_CARD])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertIsNone(view.read_reading_progress())

    def test_read_state_reports_claimable_duration_stage(self):
        # 实测：已达 60 分钟阶段未领取时标题只显示「已看60分钟」（真实累计
        # 分钟要领取后才会显示），读状态必须标出可领取
        device = FakeCarouselDevice([READING_CARD, SIGNIN_DONE_CARD,
                                     DURATION_DONE_CARD])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            state = view.read_reading_state()
        self.assertEqual(state.minutes, 60)
        self.assertTrue(state.duration_claimable)
        self.assertFalse(state.duration_done)
        self.assertEqual(device.taps, [])

    def test_read_progress_ignores_listen_card(self):
        # 听小说卡片与阅读时长卡片同时存在：两者各自保留，进度只取时长卡片
        device = FakeCarouselDevice([LISTEN_CARD, SIGNIN_DONE_CARD,
                                     DURATION_CARD])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            cards = view.scan_cards()
            minutes = view.read_reading_progress()
        self.assertEqual(minutes, 40)
        self.assertEqual({c.kind for c in cards},
                         {CARD_KIND_LISTEN, CARD_KIND_SIGNIN,
                          CARD_KIND_DURATION})

    def test_read_progress_dismisses_first_login_dialog(self):
        class FakeDialogDevice(FakeCarouselDevice):
            def __init__(self, cards):
                super().__init__(cards)
                self.dialog = True

            def click_bounds(self, bounds):
                super().click_bounds(bounds)
                if bounds == (120, 1551, 960, 1695):
                    self.dialog = False

            def dump(self):
                xml = super().dump()
                if self.dialog:
                    xml = xml.replace(
                        "<hierarchy>", "<hierarchy>"
                        + node("内容公示",
                               rid="com.kuaishou.nebula:id/title",
                               bounds="[120,717][960,826]")
                        + node("我知道了",
                               rid="com.kuaishou.nebula:id/positive",
                               clickable=True,
                               bounds="[120,1551][960,1695]"))
                return xml

        device = FakeDialogDevice([LISTEN_CARD, SIGNIN_DONE_CARD,
                                   DURATION_CARD])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            minutes = view.read_reading_progress()
        self.assertFalse(device.dialog)
        self.assertEqual(device.taps, [(120, 1551, 960, 1695)])
        self.assertEqual(minutes, 40)

    def test_read_state_not_claimable_when_still_reading(self):
        device = FakeCarouselDevice([DURATION_CARD, SIGNIN_DONE_CARD,
                                     READING_DONE_CARD])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            state = view.read_reading_state()
        self.assertEqual(state.minutes, 40)
        self.assertFalse(state.duration_claimable)
        self.assertFalse(state.duration_done)

    def test_read_progress_returns_none_when_stages_incomplete(self):
        # 时长卡片「再看N分钟」只有已领阶段、没有下一个阶段分钟数时不能瞎算
        partial = dict(title="再看20分钟可领286金币", button="去阅读",
                       stages=("已领",))
        device = FakeCarouselDevice([partial])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertIsNone(view.read_reading_progress())
        # 阶段被裁掉的帧不能直接参与解析
        card = NovelCard(kind=CARD_KIND_DURATION,
                         title="再看20分钟可领286金币", stages=("已领",),
                         title_visible=True, stages_visible=False)
        self.assertIsNone(parse_reading_minutes(card))

    def test_claim_rewards_clicks_all_claimable_cards(self):
        cards = [dict(READING_CARD), dict(SIGNIN_CARD),
                 dict(DURATION_DONE_CARD)]
        device = FakeCarouselDevice(cards)

        def on_click(bounds):
            idx = device.card_at(bounds)
            if idx is None:
                return
            card = device.cards[idx]
            if card["title"] == "边看小说边赚金币":
                card.update(READING_DONE_CARD)
                # 点击后卡片重排并重置到最左（实测行为）
                device.cards.insert(0, device.cards.pop(idx))
                device.offset = 0
            elif card["title"] == "今日签到领88金币":
                card.update(SIGNIN_DONE_CARD)
                device.cards.insert(0, device.cards.pop(idx))
                device.offset = 0
            elif card["title"] == "已看60分钟可领286金币":
                card.update(title="再看60分钟可领286金币", button="去阅读",
                            stages=("已领", "已领", "120分钟"))
                device.cards.insert(0, device.cards.pop(idx))
                device.offset = 0

        device.on_click = on_click
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            claimed = view.claim_ready_rewards()
        self.assertEqual(set(claimed),
                         {CARD_KIND_READING, CARD_KIND_SIGNIN,
                          CARD_KIND_DURATION})
        self.assertEqual(len(device.taps), 3)
        # 领完后没有卡片再可领取
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertEqual(view.claim_ready_rewards(), [])

    def test_claim_rewards_skips_clipped_button(self):
        # 按钮被屏幕边缘裁切时不能点（可能点到相邻卡片或空白）
        cards = [dict(READING_CARD), dict(SIGNIN_CARD)]
        device = FakeCarouselDevice(cards, offset=0)

        def on_click(bounds):
            idx = device.card_at(bounds)
            if idx is None:
                return
            card = device.cards[idx]
            if card["title"] == "边看小说边赚金币":
                card.update(READING_DONE_CARD)
            elif card["title"] == "今日签到领88金币":
                card.update(SIGNIN_DONE_CARD)
            device.cards.insert(0, device.cards.pop(idx))
            device.offset = 0

        device.on_click = on_click
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            claimed = view.claim_ready_rewards()
        # 两张卡片都可领，滑动过程中都能完整露出并各点一次
        self.assertEqual(set(claimed), {CARD_KIND_READING, CARD_KIND_SIGNIN})
        self.assertEqual(len(device.taps), 2)
        for b in device.taps:
            self.assertGreater(b[0], 0)
            self.assertLess(b[2], 1080)


class FakeChannelDevice:
    """模拟小说频道：顶部最近阅读，往下翻一屏露出推荐小说。"""

    def __init__(self, top_nodes, scrolled_nodes, activity=HOME):
        self.top_xml = "<hierarchy>" + "".join(top_nodes) + "</hierarchy>"
        self.scrolled_xml = "<hierarchy>" + "".join(scrolled_nodes) + "</hierarchy>"
        self.reader_xml = "<hierarchy>" + "".join((
            node("第1章 开端", bounds="[120,150][960,220]"),
            node("上一章", clickable=True, bounds="[800,2100][1000,2180]"),
            node("正文", rid=PREFIX + "pageContentTextView",
                 bounds="[60,300][1020,1800]"),
        )) + "</hierarchy>"
        self.activity = activity
        self.xml = self.top_xml
        self.taps = []
        self.swipes = []
        self.on_click = None

    def app_current(self):
        return PKG, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return 1080, 2310

    def click_bounds(self, bounds):
        self.taps.append(bounds)
        if self.on_click is not None:
            self.on_click(bounds)

    def swipe(self, x1, y1, x2, y2, duration=None):
        self.swipes.append((x1, y1, x2, y2))
        if y1 > y2:      # 上滑 → 往下翻
            self.xml = self.scrolled_xml


class NovelBookSelectTest(unittest.TestCase):
    RECENT_BOOK = node("被渣后，闪婚千亿总裁", rid=config.NOVEL_BOOK_NAME_RID,
                       bounds="[321,1138][891,1197]")
    RECENT_HEADER = node("最近阅读", bounds="[57,1023][273,1096]")

    def _device(self, top, scrolled):
        device = FakeChannelDevice(top, scrolled)
        device.on_click = lambda _: setattr(device, "xml", device.reader_xml)
        return device

    def test_normal_entry_prefers_recent(self):
        top = [self.RECENT_HEADER, self.RECENT_BOOK]
        scrolled = [node("推荐小说", bounds="[57,908][261,1000]"),
                    node("推荐A", rid=config.NOVEL_BOOK_NAME_RID,
                         bounds="[57,1680][522,1745]")]
        device = self._device(top, scrolled)
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertTrue(view.open_book(prefer_recent=True))
        self.assertEqual(device.taps, [self.RECENT_BOOK_BOUNDS])
        self.assertEqual(device.swipes, [])

    RECENT_BOOK_BOUNDS = (321, 1138, 891, 1197)

    def test_finished_switch_scrolls_and_random_picks_recommend(self):
        top = [self.RECENT_HEADER, self.RECENT_BOOK]
        scrolled = [node("推荐小说", bounds="[57,908][261,1000]"),
                    node("推荐A", rid=config.NOVEL_BOOK_NAME_RID,
                         bounds="[57,1680][522,1745]"),
                    node("推荐B", rid=config.NOVEL_BOOK_NAME_RID,
                         bounds="[558,1680][1023,1745]")]
        device = self._device(top, scrolled)
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.novel.random.choice",
                           side_effect=lambda seq: seq[-1]):
            self.assertTrue(view.open_book(
                prefer_recent=False, exclude=("被渣后，闪婚千亿总裁",)))
        self.assertTrue(device.swipes)              # 往下翻找推荐小说
        self.assertEqual(device.taps, [(558, 1680, 1023, 1745)])

    def test_recommend_excludes_finished_titles(self):
        top = [self.RECENT_HEADER, self.RECENT_BOOK]
        scrolled = [node("推荐小说", bounds="[57,908][261,1000]"),
                    node("推荐A", rid=config.NOVEL_BOOK_NAME_RID,
                         bounds="[57,1680][522,1745]"),
                    node("被渣后，闪婚千亿总裁", rid=config.NOVEL_BOOK_NAME_RID,
                         bounds="[558,1680][1023,1745]")]
        device = self._device(top, scrolled)
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.novel.random.choice",
                           side_effect=lambda seq: seq[-1]):
            self.assertTrue(view.open_book(
                prefer_recent=False, exclude=("被渣后，闪婚千亿总裁",)))
        self.assertEqual(device.taps, [(57, 1680, 522, 1745)])

    def test_no_readable_book_sets_reason(self):
        top = [self.RECENT_HEADER, self.RECENT_BOOK]
        scrolled = [node("推荐小说", bounds="[57,908][261,1000]"),
                    node("排行榜", bounds="[57,1582][219,1655]")]
        device = self._device(top, scrolled)
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertFalse(view.open_book(
                prefer_recent=False, exclude=("被渣后，闪婚千亿总裁",)))
        self.assertEqual(view.last_open_error,
                         config.NOVEL_OPEN_NO_BOOK_REASON)
        scroll_downs = [s for s in device.swipes if s[1] > s[3]]
        self.assertEqual(len(scroll_downs),
                         config.NOVEL_RECOMMEND_SCROLL_MAX)
        self.assertEqual(device.taps, [])

    def test_recommend_falls_back_to_book_cards_without_header(self):
        # 201 实测：快速上滑后「推荐小说」标题滚出视口，只剩 book_name 书卡
        top = [
            node("推荐A", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[57,855][522,920]"),
            node("被渣后，闪婚千亿总裁", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[558,855][1023,920]"),
        ]
        device = self._device(top, [])
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.novel.random.choice",
                           side_effect=lambda seq: seq[-1]):
            self.assertTrue(view.open_book(
                prefer_recent=False, exclude=("被渣后，闪婚千亿总裁",)))
        self.assertEqual(device.taps, [(57, 855, 522, 920)])

    def test_recommend_scrolls_to_books_when_header_skipped(self):
        top = [self.RECENT_HEADER, self.RECENT_BOOK]
        scrolled = [
            node("推荐A", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[57,855][522,920]"),
            node("推荐B", rid=config.NOVEL_BOOK_NAME_RID,
                 bounds="[558,855][1023,920]"),
        ]
        device = self._device(top, scrolled)
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.novel.random.choice",
                           side_effect=lambda seq: seq[-1]):
            self.assertTrue(view.open_book(
                prefer_recent=False, exclude=("被渣后，闪婚千亿总裁",)))
        self.assertTrue(device.swipes)
        self.assertEqual(device.taps, [(558, 855, 1023, 920)])


class FakeCenter:
    def __init__(self, in_center=True, entry=(1, 2, 3, 4), ensure=True):
        self.in_center = in_center
        self.entry = entry
        self._ensure = ensure
        self.scrolled = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self):
        return self._ensure

    def find_task_row(self, task_key, scrolls=0):
        if self.entry is None:
            return None
        bounds = self.entry
        return TaskEntry(
            task_key, config.NOVEL_TASK_TITLE, config.NOVEL_TASK_TITLE,
            bounds, bounds, button_text="领福利",
            button_bounds=bounds, button_clickable=True)

    def scroll_to_top(self, times=1):
        self.scrolled += 1


class FakeNav:
    def __init__(self, view):
        self._view = view

    def view(self, module_id):
        return self._view

    def step_out(self, module_id):
        self._view.step_out(module_id)


class FakeNovelView:
    """按状态脚本推进：每次翻页/开书前进一格。"""

    def __init__(self, states, novel_page=True):
        self.states = list(states)
        self.index = 0
        self.novel_page = novel_page
        self.turns = 0
        self.opened = 0
        self.ads_dismissed = 0
        self.claim_calls = 0
        self.claim_queue = None
        self.progress_queue = None
        self.progress_reads = []
        self.channel_index = None
        self.clear_popups_result = True
        self.popup_clears = 0
        self.last_open_error = ""
        self.open_book_result = True
        self.open_book_error = ""
        self.open_calls = []
        self.scroll_downs = 0

    def _cur(self):
        return self.states[min(self.index, len(self.states) - 1)]

    def step_out(self, module_id):
        if self.channel_index is not None:
            self.index = self.channel_index
        else:
            self.index = min(self.index + 1, len(self.states) - 1)

    def snapshot(self):
        return self._cur()

    def is_novel_page(self, screen=None):
        return self.novel_page

    def is_reader(self, screen=None):
        return getattr(self._cur(), "reader", True)

    def is_channel(self, screen=None):
        return not self.is_reader(screen)

    def is_intro_page(self, screen=None):
        return False

    def enter_from_intro(self, screen=None):
        return False

    def read_reading_state(self, max_swipes=None):
        self.progress_reads.append(self.index)
        if self.progress_queue:
            raw = self.progress_queue.pop(0)
        else:
            raw = getattr(self._cur(), "minutes", None)
        if isinstance(raw, NovelReadingState):
            return raw
        return NovelReadingState(minutes=raw)

    def read_reading_progress(self, max_swipes=None):
        return self.read_reading_state(max_swipes=max_swipes).minutes

    def claim_ready_rewards(self, max_rounds=None):
        self.claim_calls += 1
        if self.claim_queue:
            return self.claim_queue.pop(0)
        return []

    def finished(self, screen=None):
        return getattr(self._cur(), "finished", False)

    def ad_visible(self, screen=None):
        return getattr(self._cur(), "ad", False)

    def dismiss_ad(self, screen=None):
        self.ads_dismissed += 1
        self.index = min(self.index + 1, len(self.states) - 1)
        return True

    def page_signature(self, screen=None):
        return getattr(self, "sig", f"sig-{self.index}")

    def end_hint(self, screen=None):
        return "今日已完成" if self.finished(screen) else None

    def turn_page(self, screen=None):
        self.turns += 1
        self.index = min(self.index + 1, len(self.states) - 1)
        return "swipe"

    def open_book(self, screen=None, prefer_recent=True, exclude=()):
        self.opened += 1
        self.open_calls.append((prefer_recent, tuple(exclude)))
        if not self.open_book_result:
            self.last_open_error = self.open_book_error
            return False
        self.index = min(self.index + 1, len(self.states) - 1)
        return True

    def book_finished(self, screen=None):
        return getattr(self._cur(), "book_finished", False)

    def book_title(self, screen=None):
        return getattr(self._cur(), "book_title", "测试小说")

    def scroll_to_top(self):
        pass

    def scroll_down(self):
        self.scroll_downs += 1

    def clear_popups(self, screen=None):
        self.popup_clears += 1
        return self.clear_popups_result

    def popups_cleared(self):
        return 0

    def wait_visible(self, timeout=None):
        return True

    def wait_reader(self, timeout=None):
        return True


def state(reader=True, finished=False, ad=False, minutes=None,
          book_finished=False, book_title="测试小说"):
    return SimpleNamespace(reader=reader, finished=finished, ad=ad,
                           minutes=minutes, book_finished=book_finished,
                           book_title=book_title)


def channel_state(minutes=None):
    return state(reader=False, minutes=minutes)


def _run(task, view, clock_step=10.0, monotonic=False):
    ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                          device=mock.Mock())
    clock = _FakeClock(step=clock_step)
    with mock.patch(
            "coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause",
            return_value=0), \
            mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
            mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                       clock):
        result = task.run(ctx)
    return result, clock


class NovelTaskTest(unittest.TestCase):
    def test_can_start_on_novel_page(self):
        task = WatchNovelTask(max_minutes=0)
        ctx = SimpleNamespace(nav=FakeNav(FakeNovelView([state()])),
                              center=FakeCenter(in_center=False))
        self.assertTrue(task.can_start(ctx))

    def test_can_start_in_task_center(self):
        task = WatchNovelTask(max_minutes=0)
        ctx = SimpleNamespace(
            nav=FakeNav(FakeNovelView([state()], novel_page=False)),
            center=FakeCenter(in_center=True))
        self.assertTrue(task.can_start(ctx))

    def test_skip_when_not_task_center(self):
        task = WatchNovelTask(max_minutes=0)
        ctx = SimpleNamespace(
            nav=FakeNav(FakeNovelView([state()], novel_page=False)),
            center=FakeCenter(in_center=False))
        self.assertFalse(task.can_start(ctx))

    def test_is_done_returns_none(self):
        task = WatchNovelTask()
        ctx = SimpleNamespace(nav=FakeNav(FakeNovelView([channel_state(120)])),
                              center=FakeCenter())
        self.assertIsNone(task.is_done(ctx))

    def test_start_clicks_task_entry(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([state()], novel_page=False)
        device = mock.Mock()
        ctx = SimpleNamespace(nav=FakeNav(view),
                              center=FakeCenter(entry=(10, 20, 30, 40)),
                              device=device)
        self.assertTrue(task.start(ctx))
        device.click_bounds.assert_called_once_with((10, 20, 30, 40))

    def test_start_raises_unavailable_when_entry_missing(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([state()], novel_page=False)
        ctx = SimpleNamespace(nav=FakeNav(view),
                              center=FakeCenter(entry=None),
                              device=mock.Mock())
        with self.assertRaises(TaskUnavailableError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        ctx.device.click_bounds.assert_not_called()

    def test_finish_returns_home_without_extra_claims(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([channel_state()])
        ctx = SimpleNamespace(nav=FakeNav(view))
        with mock.patch("coinpilot.tasks.base.BaseTask.finish") as home:
            task.finish(ctx)
        home.assert_called_once_with(ctx)
        self.assertEqual(view.claim_calls, 0)

    def test_run_blocks_when_popup_cannot_close(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([channel_state()])
        view.clear_popups_result = False
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "小说弹窗无法关闭")
        self.assertEqual(view.opened, 0)
        self.assertEqual(view.turns, 0)

    def test_run_switches_book_after_book_finished(self):
        # 看完结束页 → 返回频道 → 重新走流程，第二次选书从推荐小说随机
        class StayOnPageView(FakeNovelView):
            """翻页不推进 state，只累计翻页数并让页面指纹变化。"""

            def turn_page(self, screen=None):
                self.turns += 1
                return "swipe"

            def page_signature(self, screen=None):
                return f"sig-{self.turns}"

        task = WatchNovelTask(target_minutes=10, goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = StayOnPageView([
            channel_state(5),
            state(reader=True, book_finished=True,
                  book_title="被渣后，闪婚千亿总裁"),
            channel_state(5),
            state(reader=True, book_title="推荐新书"),
            channel_state(10),
        ])
        view.progress_queue = [5, 5, 10]
        result, _ = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 2)
        self.assertEqual(view.open_calls[0][0], True)
        self.assertEqual(view.open_calls[1],
                         (False, ("被渣后，闪婚千亿总裁",)))

    def test_finished_book_stays_excluded_after_recovery_rerun(self):
        # 框架恢复会再次调用同一个 task 的 run()：已看完的书要继续排除，
        # 不能又从「最近阅读」点回那本已完结的书
        task = WatchNovelTask(target_minutes=10, goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        task._finished_books.add("被渣后，闪婚千亿总裁")
        view = FakeNovelView([
            channel_state(5),
            state(reader=True, book_title="推荐新书"),
            channel_state(10),
        ])
        view.progress_queue = [5, 10]
        result, _ = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.open_calls[0],
                         (True, ("被渣后，闪婚千亿总裁",)))

    def test_run_blocks_when_no_readable_book(self):
        task = WatchNovelTask(target_minutes=120)
        view = FakeNovelView([channel_state(40)])
        view.open_book_result = False
        view.open_book_error = config.NOVEL_OPEN_NO_BOOK_REASON
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, config.NOVEL_OPEN_NO_BOOK_REASON)
        self.assertEqual(view.turns, 0)

    def test_run_done_when_progress_reaches_target(self):
        task = WatchNovelTask(target_minutes=120)
        view = FakeNovelView([channel_state()])
        view.progress_queue = [120]
        view.claim_queue = [[CARD_KIND_DURATION], []]
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["minutes"], 120)
        self.assertEqual(view.claim_calls, 2)
        self.assertEqual(view.opened, 0)
        self.assertEqual(view.turns, 0)

    def test_run_claims_until_no_claimable(self):
        task = WatchNovelTask(target_minutes=120)
        view = FakeNovelView([channel_state()])
        view.progress_queue = [120]
        view.claim_queue = [[CARD_KIND_READING], [CARD_KIND_SIGNIN],
                            [CARD_KIND_DURATION], []]
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.claim_calls, 4)
        self.assertEqual(set(result.evidence["claimed"]),
                         {CARD_KIND_READING, CARD_KIND_SIGNIN,
                          CARD_KIND_DURATION})

    def test_run_claims_reached_stage_before_reading_more(self):
        # 真机日志场景：读了 78 分钟后卡片是「已看60分钟可领286金币」，
        # 服务端标题只显示已达阶段 60；必须先领奖再重读进度，不能再读一轮
        task = WatchNovelTask(target_minutes=120)
        view = FakeNovelView([channel_state()])
        view.progress_queue = [
            NovelReadingState(minutes=60, duration_claimable=True),
            NovelReadingState(minutes=120),
        ]
        view.claim_queue = [[CARD_KIND_DURATION], [],
                            [CARD_KIND_DURATION], []]
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 0)          # 不应再读一轮
        self.assertEqual(view.turns, 0)
        self.assertEqual(view.claim_calls, 4)     # 领阶段 + 完成领奖

    def test_run_claims_stage_then_reads_remaining(self):
        task = WatchNovelTask(target_minutes=120, goal_buffer_minutes=3,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True)])
        view.channel_index = 0
        view.progress_queue = [
            NovelReadingState(minutes=60, duration_claimable=True),
            NovelReadingState(minutes=61),
            NovelReadingState(minutes=120),
        ]
        view.claim_queue = [[CARD_KIND_DURATION], [],
                            [CARD_KIND_DURATION], []]
        result, clock = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 1)
        # 领完 60 阶段后真实进度 61：120 - 61 + 3 = 62 分钟
        self.assertGreaterEqual(clock.now, 62 * 60.0)

    def test_run_blocks_when_claimable_stage_never_progresses(self):
        task = WatchNovelTask(target_minutes=120)
        view = FakeNovelView([channel_state()])
        view.progress_queue = [
            NovelReadingState(minutes=60, duration_claimable=True)
        ] * 10
        view.claim_queue = [[CARD_KIND_DURATION]] * 20
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertIn("可领取但领奖后进度无变化", result.reason)

    def test_run_reads_remaining_plus_buffer_then_done(self):
        task = WatchNovelTask(target_minutes=120, goal_buffer_minutes=3,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True)])
        view.channel_index = 0
        view.progress_queue = [119, 120]
        view.claim_queue = [[CARD_KIND_DURATION], []]
        result, clock = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 1)
        self.assertGreaterEqual(view.turns, 10)
        # 目标 = 120 - 119 + 3 = 4 分钟 = 240 秒；读完即回频道核对
        self.assertGreaterEqual(clock.now, 240.0)
        self.assertLess(clock.now, 240.0 + 120.0)

    def test_run_goal_capped_by_max_minutes(self):
        task = WatchNovelTask(target_minutes=120, goal_buffer_minutes=3,
                              max_minutes=30,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True)])
        view.channel_index = 0
        view.progress_queue = [0, 120]
        read_times = []
        clock = _FakeClock(step=10.0)

        def fake_read(max_swipes=None):
            read_times.append(clock.now)
            return NovelReadingState(minutes=view.progress_queue.pop(0))

        view.read_reading_state = fake_read
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause",
                return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch(
                    "coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                    clock):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        # 120 - 0 + 3 = 123 > 30 → 第一轮只读 30 分钟
        self.assertGreaterEqual(read_times[1] - read_times[0], 1800.0)
        self.assertLess(read_times[1] - read_times[0], 1800.0 + 120.0)

    def test_run_resumes_server_progress(self):
        task = WatchNovelTask(target_minutes=120, goal_buffer_minutes=3,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True)])
        view.channel_index = 0
        view.progress_queue = [59, 120]
        view.claim_queue = [[CARD_KIND_DURATION], []]
        result, clock = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 1)
        # 120 - 59 + 3 = 64 分钟 = 3840 秒
        self.assertGreaterEqual(clock.now, 3840.0)
        self.assertLess(clock.now, 3840.0 + 120.0)

    def test_run_falls_back_when_progress_unreadable(self):
        task = WatchNovelTask(target_minutes=120, fallback_minutes=0.5,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True)])
        view.channel_index = 0
        view.progress_queue = [None, None]
        result, clock = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertIn("读不到阅读进度", result.reason)
        self.assertEqual(view.opened, 1)
        self.assertGreaterEqual(clock.now, 30.0)

    def test_run_recovers_when_progress_readable_after_fallback(self):
        task = WatchNovelTask(target_minutes=120, fallback_minutes=0.5,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True)])
        view.channel_index = 0
        view.progress_queue = [None, 120]
        view.claim_queue = [[CARD_KIND_DURATION], []]
        result, _ = _run(task, view, clock_step=10.0)
        self.assertEqual(result.status, TaskStatus.DONE)

    def test_run_turns_pages_until_debug_limit(self):
        task = WatchNovelTask(target_minutes=120, max_pages=2,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(40), state(reader=True)])
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(view.turns, 2)
        self.assertEqual(view.opened, 1)

    def test_run_dismisses_ad_before_turning_page(self):
        task = WatchNovelTask(target_minutes=120, max_pages=1,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(40), state(reader=True, ad=True),
                              state(reader=True)])
        result, _ = _run(task, view)
        self.assertEqual(view.ads_dismissed, 1)
        self.assertEqual(view.turns, 1)

    def test_run_recovers_when_page_content_never_changes(self):
        task = WatchNovelTask(target_minutes=120, max_pages=4,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(40), state(reader=True)])
        view.sig = "same-page"      # 模拟广告覆盖导致左滑无效
        device = mock.Mock()
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=device)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause",
                return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            task.run(ctx)
        device.press_back.assert_called_once()

    def test_run_returns_to_channel_when_page_finished(self):
        task = WatchNovelTask(target_minutes=120, page_interval_min=0,
                              page_interval_max=0)
        view = FakeNovelView([channel_state(), state(reader=True, finished=True)])
        view.channel_index = 0
        view.progress_queue = [40, 120]
        view.claim_queue = [[CARD_KIND_DURATION], []]
        result, _ = _run(task, view)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.turns, 0)


class NovelLeaveStepTest(unittest.TestCase):
    class _Device:
        def __init__(self, screen, after_click=None):
            self.screen = screen
            self.after_click = after_click
            self.clicks = []
            self.backs = 0

        def app_current(self):
            return self.screen.pkg, self.screen.activity

        def dump(self):
            return self.screen.xml

        def click_bounds(self, bounds):
            self.clicks.append(bounds)
            if self.after_click is not None:
                self.screen = self.after_click

        def press_back(self):
            self.backs += 1

    class _Nav:
        def __init__(self, device, screen):
            self.device = device
            self._screen = screen

        def snapshot(self):
            return self._screen

    def test_leave_step_closes_exit_confirm_via_rules(self):
        dialog = make_screen(
            node("确定要退出阅读吗？", bounds="[84,833][996,932]"),
            node("确定", clickable=True, bounds="[240,1484][432,1550]"),
            node("取消", clickable=True, bounds="[648,1484][840,1550]"))
        normal = make_screen(node("第1章", bounds="[60,300][1020,1800]"))
        device = self._Device(dialog, after_click=normal)
        nav = self._Nav(device, dialog)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertTrue(NovelModule().leave_step(nav))
        self.assertEqual(device.clicks, [(240, 1484, 432, 1550)])
        self.assertEqual(device.backs, 0)

    def test_leave_step_presses_back_without_exit_confirm(self):
        normal = make_screen(node("第1章", bounds="[60,300][1020,1800]"))
        device = self._Device(normal)
        nav = self._Nav(device, normal)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertTrue(NovelModule().leave_step(nav))
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.backs, 1)

    def test_exit_confirm_without_button_falls_back_to_back(self):
        dialog = make_screen(
            node("确定要退出阅读吗？", bounds="[84,833][996,932]"))
        device = self._Device(dialog)
        nav = self._Nav(device, dialog)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            self.assertTrue(NovelModule().leave_step(nav))
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.backs, 1)


if __name__ == "__main__":
    unittest.main()
