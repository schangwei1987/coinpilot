# -*- coding: utf-8 -*-
"""看小说领金币：频道/阅读页识别、选书、金币进度解析与任务流程。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.novel import (
                                  NovelModule, NovelView, ReadingProgress,
                                  find_ad_close_node,
                                  find_ad_container, find_ad_label_node,
                                  find_ad_skip_node, find_coin_nodes,
                                  find_end_hint, find_large_ad_overlay,
                                  find_reading_progress,
                                  find_reward_claim_button, find_section_book,
                                  is_intro_page,
                                  is_novel_channel, is_novel_reader,
                                  parse_coin_value)
from coinpilot.apps.kuaishou.overlays import OverlayRegistry
from coinpilot.screen import Screen, parse_nodes
from coinpilot.apps.kuaishou.tasks.watch_novel import WatchNovelTask
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry

PKG = "com.kuaishou.nebula"
HOME = "com.kuaishou.nebula.HomeActivity"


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


def channel_screen():
    return make_screen(
        node("最近阅读", bounds="[40,300][200,340]"),
        node("更多", bounds="[900,300][1000,340]"),
        node("换一换", bounds="[900,360][1000,400]"),
        node("我在末世开超市", bounds="[40,380][400,430]"),
        node("第二本小说", bounds="[40,520][400,570]"),
        node("推荐小说", bounds="[40,700][200,740]"),
        node("都市之最强赘婿", bounds="[40,790][400,840]"),
    )


def reader_screen(text="上一章", coin="本次 +120金币"):
    nodes = [node("第12章 深夜来电", bounds="[120,150][960,220]")]
    if text:
        nodes.append(node(text, clickable=True, bounds="[800,2100][1000,2180]"))
    if coin:
        nodes.append(node(coin, bounds="[40,80][500,140]"))
    return make_screen(*nodes)


class NovelParsingTest(unittest.TestCase):
    def test_detect_channel(self):
        match = NovelModule().detect(channel_screen())
        self.assertIs(match.module, ModuleId.NOVEL)
        self.assertEqual(match.score, 68)
        self.assertIn("text:最近阅读", match.signals)
        self.assertIn("text:推荐小说", match.signals)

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
                 rid="com.kuaishou.nebula.growth_novel_plugin:id/tv_intro_text",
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
        header, book = find_section_book(channel_screen(),
                                         config.NOVEL_RECENT_SECTIONS)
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
        header, book = find_section_book(channel_screen(),
                                         config.NOVEL_RECOMMEND_SECTIONS)
        self.assertEqual(header.text, "推荐小说")
        self.assertEqual(book.text, "都市之最强赘婿")

    def test_parse_coin_value(self):
        self.assertEqual(parse_coin_value(["已得 3/10 金币"]), 3)
        self.assertEqual(parse_coin_value(["本次 +120金币"]), 120)
        self.assertEqual(parse_coin_value(["金币余额 1234"]), 1234)
        # 章节标题里的「金币」没有相邻数字，不能当成进度
        self.assertIsNone(parse_coin_value(["第120章 金币雨"]))
        self.assertIsNone(parse_coin_value([]))

    def test_find_coin_nodes(self):
        nodes = find_coin_nodes(reader_screen(coin="金币 88"))
        self.assertEqual([n.text for n in nodes], ["金币 88"])

    def test_find_reward_claim_button_matches_target_card(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        screen = make_screen(
            node("", rid=prefix + "task_item_root",
                 bounds="[57,456][927,786]"),
            node("", rid=prefix + "task_item_root",
                 bounds="[964,456][1080,786]"),
            node("已看120分钟可领80金币",
                 rid=prefix + "task_item_title",
                 bounds="[105,513][612,579]"),
            node("立即领取", rid=prefix + "task_item_button",
                 bounds="[651,564][879,678]"),
            node("今日签到领88金币",
                 rid=prefix + "task_item_title",
                 bounds="[1012,513][1080,579]"),
        )
        found = find_reward_claim_button(screen, ("120分钟",))
        self.assertIsNotNone(found)
        self.assertEqual(found[0].text, "已看120分钟可领80金币")
        self.assertEqual(found[1].bounds, (651, 564, 879, 678))

    def test_find_reward_claim_button_ignores_target_in_next_card(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        screen = make_screen(
            node("", rid=prefix + "task_item_root",
                 bounds="[57,456][927,786]"),
            node("", rid=prefix + "task_item_root",
                 bounds="[964,456][1834,786]"),
            node("其他福利任务",
                 rid=prefix + "task_item_title",
                 bounds="[105,513][612,579]"),
            node("立即领取", rid=prefix + "task_item_button",
                 bounds="[651,564][879,678]"),
            node("今日签到领88金币",
                 rid=prefix + "task_item_title",
                 bounds="[1012,513][1519,579]"),
            node("立即领取", rid=prefix + "task_item_button",
                 bounds="[1558,564][1786,678]"),
        )
        self.assertIsNone(find_reward_claim_button(screen, ("今日签到",)))

    def test_claim_ready_rewards_uses_reordered_front_cards_without_swiping(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"

        def reward_screen(title, button_text="立即领取"):
            return make_screen(
                node("最近阅读"),
                node("", rid=prefix + "task_item_root",
                     bounds="[57,456][927,786]"),
                node(title, rid=prefix + "task_item_title",
                     bounds="[105,513][612,579]"),
                node(button_text, rid=prefix + "task_item_button",
                     bounds="[651,564][879,678]"),
            )

        class FakeRewardDevice:
            def __init__(self):
                self.screens = [
                    reward_screen("今日签到领88金币"),
                    reward_screen("已看120分钟可领80金币"),
                    reward_screen("边看小说边赚金币"),
                ]
                self.screen_index = 0
                self.taps = []
                self.swipes = []

            def app_current(self):
                return PKG, "NovelHomeActivity"

            def dump(self):
                return self.screens[self.screen_index].xml

            def click_bounds(self, bounds):
                self.taps.append(bounds)
                self.screen_index = min(self.screen_index + 1,
                                        len(self.screens) - 1)

            def swipe(self, x1, y1, x2, y2, duration=None):
                raise AssertionError("领奖流程不得横向滑动")

        device = FakeRewardDevice()
        page = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            claimed = page.claim_ready_rewards()
        self.assertEqual(claimed, {
            "今日签到", "阅读时长", "边看小说边赚金币"
        })
        self.assertEqual(len(device.taps), 3)

    def test_second_pass_checks_front_card_again_after_refresh(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        screens = [
            make_screen(
                node("最近阅读"),
                node("", rid=prefix + "task_item_root",
                     bounds="[57,456][927,786]"),
                node("其他福利任务", rid=prefix + "task_item_title",
                     bounds="[105,513][612,579]"),
                node("去阅读", rid=prefix + "task_item_button",
                     bounds="[651,564][879,678]"),
            ),
            make_screen(
                node("最近阅读"),
                node("", rid=prefix + "task_item_root",
                     bounds="[57,456][927,786]"),
                node("今日签到领88金币",
                     rid=prefix + "task_item_title",
                     bounds="[105,513][612,579]"),
                node("立即领取", rid=prefix + "task_item_button",
                     bounds="[651,564][879,678]"),
            ),
        ]

        class FakeRewardDevice:
            def __init__(self):
                self.screen_index = 0
                self.taps = []

            def app_current(self):
                return PKG, "NovelHomeActivity"

            def dump(self):
                return screens[self.screen_index].xml

            def click_bounds(self, bounds):
                self.taps.append(bounds)

            def swipe(self, *args, **kwargs):
                raise AssertionError("领奖流程不得横向滑动")

        device = FakeRewardDevice()
        page = NovelView(device, None)

        def reveal_reward(_):
            device.screen_index = 1

        with mock.patch(
                "coinpilot.apps.kuaishou.modules.novel.time.sleep",
                side_effect=reveal_reward):
            claimed = page.claim_ready_rewards()
        self.assertEqual(claimed, {"今日签到"})
        self.assertEqual(len(device.taps), 1)

    def test_end_hint(self):
        screen = make_screen(node("今日已完成，明天再来"))
        self.assertEqual(find_end_hint(screen), "今日已完成")

    def test_end_hint_ignores_novel_content(self):
        # 正文里出现「已领完/明天再来」只是小说情节，不是任务完成
        screen = make_screen(
            node("他拿完奖励，已经领完了，明天再来吧",
                 rid="com.kuaishou.nebula.growth_novel_plugin:id/"
                     "pageContentTextView"))
        self.assertIsNone(find_end_hint(screen))

    def test_end_hint_ignores_signin_card(self):
        # 频道页签到卡片领完后会显示「明日再来 / 今日已完成」，不是阅读任务完成
        for text in ("明日再来", "今日已完成", "今日签领88金币，明日再来"):
            screen = make_screen(
                node(text,
                     rid="com.kuaishou.nebula.growth_novel_plugin:id/"
                         "task_item_title"))
            self.assertIsNone(find_end_hint(screen), text)

    def test_end_hint_weak_phrase_needs_context(self):
        # 裸「明日再来」不能判定完成；带阅读/金币上下文才算
        self.assertIsNone(find_end_hint(make_screen(node("明日再来"))))
        screen = make_screen(node("今日阅读金币已领完，明日再来"))
        self.assertEqual(find_end_hint(screen), "明日再来")

    def test_reading_progress_remaining(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        screen = make_screen(
            node("今日签到领88金币", rid=prefix + "task_item_title"),
            node("再看1分钟可领80金币", rid=prefix + "task_item_title"),
            node("1分钟", rid=prefix + "stage_item_text"))
        progress = find_reading_progress(screen)
        self.assertTrue(progress.seen)
        self.assertEqual(progress.remaining_minutes, 1)
        self.assertIsNone(progress.accumulated_minutes)
        self.assertEqual(progress.claimable, ())
        self.assertFalse(progress.done)

    def test_reading_progress_reached_is_claimable(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        screen = make_screen(
            node("", rid=prefix + "task_item_root",
                 bounds="[57,456][927,786]"),
            node("已看120分钟可领1107金币", rid=prefix + "task_item_title",
                 bounds="[105,513][612,579]"),
            node("立即领取", rid=prefix + "task_item_button",
                 bounds="[651,564][879,678]"))
        progress = find_reading_progress(screen)
        self.assertTrue(progress.seen)
        self.assertEqual(progress.accumulated_minutes, 120)
        self.assertIsNone(progress.remaining_minutes)
        self.assertEqual(progress.claimable, ("已看120分钟可领1107金币",))
        self.assertFalse(progress.done)

    def test_reading_progress_done_title_is_not_claimable(self):
        # 实测阶段全部领完后卡片文案：「已看231分钟，明日再来」
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        screen = make_screen(
            node("已看231分钟，明日再来",
                 rid=prefix + "task_item_title"))
        progress = find_reading_progress(screen)
        self.assertTrue(progress.seen)
        self.assertEqual(progress.accumulated_minutes, 231)
        self.assertIsNone(progress.remaining_minutes)
        self.assertEqual(progress.claimable, ())
        self.assertTrue(progress.done)

    def test_reading_progress_ignores_novel_content(self):
        screen = make_screen(
            node("他已看120分钟，再看10分钟就天亮",
                 rid=config.NOVEL_CONTENT_RIDS[0]))
        progress = find_reading_progress(screen)
        self.assertFalse(progress.seen)
        self.assertFalse(progress.done)

    def test_reading_progress_absent(self):
        progress = find_reading_progress(
            make_screen(node("今日签到领88金币",
                             rid="com.kuaishou.nebula.growth_novel_plugin:id/"
                                 "task_item_title")))
        self.assertFalse(progress.seen)
        self.assertFalse(progress.done)

    def test_reader_activity_transition_is_not_channel(self):
        # 从阅读页返回的转场帧：activity 还是 ReaderActivityV2，树里只有
        # book_name（推荐列表）、没有频道文本锚点，不能当成频道页
        rid = config.NOVEL_BOOK_NAME_RID
        screen = make_screen(
            node("婚过无爱", rid=rid, bounds="[321,1138][891,1197]"),
            activity="com.kuaishou.novel.home.read.ReaderActivityV2")
        self.assertFalse(is_novel_channel(screen))
        screen2 = make_screen(
            node("婚过无爱", rid=rid, bounds="[321,1138][891,1197]"),
            activity="com.kuaishou.novel.home.NovelHomeActivity")
        self.assertTrue(is_novel_channel(screen2))

    def test_settle_reading_progress_scrolls_to_top_and_recovers(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        scrolled = ("<hierarchy>"
                    + node("最近阅读", bounds="[57,300][273,370]")
                    + node("推荐小说", bounds="[57,900][261,970]")
                    + "</hierarchy>")
        with_card = ("<hierarchy>"
                     + node("最近阅读", bounds="[57,1023][273,1096]")
                     + node("", rid=prefix + "task_item_root",
                            bounds="[57,567][927,897]")
                     + node("再看3分钟可领426金币",
                            rid=prefix + "task_item_title",
                            bounds="[1012,624][1080,690]")
                     + "</hierarchy>")

        class FakeDevice:
            def __init__(self):
                self.swipes = []
                self.n = 0

            def app_current(self):
                return PKG, "com.kuaishou.novel.home.NovelHomeActivity"

            def dump(self):
                self.n += 1
                return scrolled if self.n == 1 else with_card

            def window_size(self):
                return 1080, 2340

            def swipe(self, x1, y1, x2, y2, duration=None):
                self.swipes.append((x1, y1, x2, y2))

        device = FakeDevice()
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            progress = view.settle_reading_progress(interval=0)
        self.assertTrue(progress.seen)
        self.assertEqual(progress.remaining_minutes, 3)
        self.assertTrue(device.swipes)
        x1, y1, x2, y2 = device.swipes[0]
        self.assertEqual(x1, x2)
        self.assertLess(y1, y2)          # 手指下拉回顶

    def test_settle_reading_progress_rewinds_carousel_and_recovers(self):
        prefix = "com.kuaishou.nebula.growth_novel_plugin:id/"
        moved = ("<hierarchy>"
                 + node("最近阅读", bounds="[57,1023][273,1096]")
                 + node("", rid=prefix + "task_item_root",
                        bounds="[153,567][1023,897]")
                 + node("边看小说边赚金币", rid=prefix + "task_item_title",
                        bounds="[201,663][708,729]")
                 + "</hierarchy>")
        fixed = ("<hierarchy>"
                 + node("最近阅读", bounds="[57,1023][273,1096]")
                 + node("", rid=prefix + "task_item_root",
                        bounds="[57,567][927,897]")
                 + node("再看3分钟可领426金币",
                        rid=prefix + "task_item_title",
                        bounds="[1012,624][1080,690]")
                 + "</hierarchy>")

        class FakeDevice:
            def __init__(self):
                self.swipes = []
                self.n = 0

            def app_current(self):
                return PKG, "com.kuaishou.novel.home.NovelHomeActivity"

            def dump(self):
                self.n += 1
                return moved if self.n == 1 else fixed

            def window_size(self):
                return 1080, 2340

            def swipe(self, x1, y1, x2, y2, duration=None):
                self.swipes.append((x1, y1, x2, y2))

        device = FakeDevice()
        view = NovelView(device, None)
        with mock.patch("coinpilot.apps.kuaishou.modules.novel.time.sleep"):
            progress = view.settle_reading_progress(interval=0)
        self.assertTrue(progress.seen)
        self.assertEqual(progress.remaining_minutes, 3)
        self.assertTrue(device.swipes)
        x1, y1, x2, y2 = device.swipes[0]
        self.assertLess(x1, x2)          # 手指右滑回滚轮播
        self.assertEqual(y1, 732)        # 卡片行中线 (567+897)//2
        self.assertEqual(y2, 732)

    def test_coin_nodes_ignore_novel_content(self):
        screen = make_screen(
            node("他掏出一袋金币", rid=config.NOVEL_CONTENT_RIDS[0]),
            node("260金币", rid=config.NOVEL_READER_COIN_RID))
        self.assertEqual([n.text for n in find_coin_nodes(screen)],
                         ["260金币"])

    def test_non_reader_page(self):
        screen = make_screen(node("最近阅读"), node("领福利"))
        self.assertTrue(is_novel_channel(screen))
        self.assertFalse(is_novel_reader(screen))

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
            node("", rid="com.kuaishou.nebula.growth_novel_plugin:id/"
                         "pageAdPageView", bounds="[0,323][1080,2100]"),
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
        # 正文里出现「广告」「跳过」只是小说情节，不能触发广告处理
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
        self.claimed_rewards = False
        self.claim_calls = 0
        self.channel_index = None
        self.progress_queue = None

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

    def claim_ready_rewards(self):
        self.claimed_rewards = True
        self.claim_calls += 1
        cur = self._cur()
        after = getattr(cur, "after_claim", None)
        if after is not None:
            cur.progress = after
        return {"阅读时长"} if getattr(cur, "progress", None) else set()

    def is_intro_page(self, screen=None):
        return False

    def enter_from_intro(self, screen=None):
        return False

    def reading_progress(self, screen=None):
        if self.progress_queue:
            return self.progress_queue.pop(0)
        progress = getattr(self._cur(), "progress", None)
        return progress if progress is not None else ReadingProgress()

    def settle_reading_progress(self, screen=None, attempts=None,
                                interval=None):
        self.settle_calls = getattr(self, "settle_calls", 0) + 1
        return self.reading_progress(screen)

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

    def coin_state(self, screen=None):
        return getattr(self._cur(), "coin", None), "金币"

    def turn_page(self, screen=None):
        self.turns += 1
        self.index = min(self.index + 1, len(self.states) - 1)
        return "tap"

    def open_book(self, screen=None, prefer_recent=True):
        self.opened += 1
        self.index = min(self.index + 1, len(self.states) - 1)
        return True

    def wait_visible(self, timeout=None):
        return True

    def wait_reader(self, timeout=None):
        return True


def state(coin=None, reader=True, finished=False, ad=False, progress=None,
          after_claim=None):
    return SimpleNamespace(coin=coin, reader=reader, finished=finished, ad=ad,
                           progress=progress, after_claim=after_claim)


def channel_state(progress=None, after_claim=None):
    return state(reader=False, progress=progress, after_claim=after_claim)


class NovelTaskTest(unittest.TestCase):
    def test_can_start_on_novel_page(self):
        task = WatchNovelTask(max_minutes=0)
        ctx = SimpleNamespace(nav=FakeNav(FakeNovelView([state(coin=1)])),
                              center=FakeCenter(in_center=False))
        self.assertTrue(task.can_start(ctx))

    def test_can_start_to_claim_when_page_finished(self):
        task = WatchNovelTask(max_minutes=0)
        ctx = SimpleNamespace(
            nav=FakeNav(FakeNovelView([state(finished=True)])),
            center=FakeCenter(in_center=False))
        self.assertTrue(task.can_start(ctx))

    def test_finish_claims_rewards_when_already_on_channel(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([state(reader=False)])
        ctx = SimpleNamespace(nav=FakeNav(view))
        with mock.patch("coinpilot.tasks.base.BaseTask.finish"):
            task.finish(ctx)
        self.assertTrue(view.claimed_rewards)

    def test_finish_returns_from_reader_before_claiming_rewards(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([state(reader=True), state(reader=False)])
        ctx = SimpleNamespace(nav=FakeNav(view))
        with mock.patch("coinpilot.tasks.base.BaseTask.finish"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            task.finish(ctx)
        self.assertEqual(view.index, 1)
        self.assertTrue(view.claimed_rewards)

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

    def test_run_turns_pages_until_debug_limit(self):
        task = WatchNovelTask(max_minutes=0, max_pages=2,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([
            channel_state(progress=ReadingProgress(
                seen=True, remaining_minutes=100)),
            state(coin=100), state(coin=101), state(coin=102)])
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            task.run(ctx)
        self.assertEqual(view.turns, 2)
        self.assertEqual(view.opened, 1)

    def test_run_opens_book_from_channel(self):
        task = WatchNovelTask(max_minutes=0, max_pages=1,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([
            channel_state(progress=ReadingProgress(
                seen=True, remaining_minutes=100)),
            state(coin=100), state(coin=101)])
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            task.run(ctx)
        self.assertEqual(view.opened, 1)
        self.assertEqual(view.turns, 1)

    def test_switch_book_when_progress_stalls(self):
        task = WatchNovelTask(max_minutes=0, max_books=1,
                              no_progress_pages=1,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([state(coin=100)] * 4)
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch.object(task, "_switch_book",
                                  return_value=True) as switch:
            task.run(ctx)
        switch.assert_called_once()
        self.assertEqual(view.turns, 2)

    def test_run_dismisses_ad_before_turning_page(self):
        task = WatchNovelTask(max_minutes=0, max_pages=1,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([
            channel_state(progress=ReadingProgress(
                seen=True, remaining_minutes=100)),
            state(coin=100, ad=True), state(coin=100),
            state(coin=101)])
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            task.run(ctx)
        self.assertEqual(view.ads_dismissed, 1)
        self.assertEqual(view.turns, 1)

    def test_run_recovers_when_page_content_never_changes(self):
        task = WatchNovelTask(max_minutes=0, max_pages=4,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([state(coin=100)] * 8)
        view.sig = "same-page"      # 模拟广告覆盖导致左滑无效
        device = mock.Mock()
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=device)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            task.run(ctx)
        device.press_back.assert_called_once()

    def test_run_stops_when_page_finished(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([state(coin=100, finished=True)])
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.turns, 0)

    def test_run_reads_only_remaining_minutes_then_finishes(self):
        task = WatchNovelTask(max_minutes=0, fallback_minutes=0,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(coin=100)])
        view.channel_index = 0
        view.progress_queue = [
            ReadingProgress(seen=True, remaining_minutes=1),
            ReadingProgress(seen=True, accumulated_minutes=120),
        ]
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        clock = _FakeClock(step=10.0)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                           clock):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 1)
        self.assertGreaterEqual(view.turns, 1)
        # 1 分钟目标 + 缓冲 0：到达后立刻回频道核对，不需要读满兜底 60 分钟
        self.assertLess(clock.now, 120.0)

    def test_run_claims_reached_stage_then_reads_next_remaining(self):
        task = WatchNovelTask(max_minutes=0, fallback_minutes=0,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(coin=100)])
        view.channel_index = 0
        view.progress_queue = [
            ReadingProgress(seen=True, accumulated_minutes=1,
                            claimable=("已看1分钟可领46金币",)),
            ReadingProgress(seen=True, remaining_minutes=1),
            ReadingProgress(seen=True, accumulated_minutes=120),
        ]
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        clock = _FakeClock(step=10.0)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                           clock):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.claim_calls, 1)
        self.assertEqual(view.opened, 1)

    def test_run_returns_done_when_reading_progress_already_done(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([channel_state(progress=ReadingProgress(
            seen=True, accumulated_minutes=120))])
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.opened, 0)
        self.assertEqual(view.turns, 0)

    def test_run_falls_back_to_fixed_minutes_when_progress_unreadable(self):
        task = WatchNovelTask(max_minutes=0, fallback_minutes=0.5,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(coin=100)])
        view.channel_index = 0
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        clock = _FakeClock(step=10.0)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                           clock):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertIn("读不到阅读进度", result.reason)
        self.assertEqual(view.opened, config.NOVEL_PROGRESS_MISS_CYCLES)

    def test_run_probes_before_fallback_and_recovers(self):
        task = WatchNovelTask(max_minutes=0, fallback_minutes=0.5,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(coin=100)])
        view.channel_index = 0
        view.progress_queue = [
            ReadingProgress(),                       # 首轮读不到 → 只短探测
            ReadingProgress(seen=True, remaining_minutes=1),
            ReadingProgress(seen=True, accumulated_minutes=120),
        ]
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        clock = _FakeClock(step=10.0)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                           clock):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertGreaterEqual(view.opened, 2)

    def test_run_resumes_server_progress_after_fallback(self):
        task = WatchNovelTask(max_minutes=0, fallback_minutes=0.5,
                              goal_buffer_minutes=0,
                              page_interval_min=0, page_interval_max=0)
        view = FakeNovelView([channel_state(), state(coin=100)])
        view.channel_index = 0
        view.progress_queue = [
            ReadingProgress(), ReadingProgress(), ReadingProgress(),
            ReadingProgress(seen=True, remaining_minutes=1),
            ReadingProgress(seen=True, accumulated_minutes=120),
        ]
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        clock = _FakeClock(step=10.0)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.timing.pause", return_value=0), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.watch_novel.time.monotonic",
                           clock):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)

    def test_is_done_uses_channel_reading_progress(self):
        task = WatchNovelTask(max_minutes=0)
        done_view = FakeNovelView([channel_state(progress=ReadingProgress(
            seen=True, accumulated_minutes=120))])
        pending_view = FakeNovelView([channel_state(progress=ReadingProgress(
            seen=True, remaining_minutes=1))])
        for view, expected in ((done_view, True), (pending_view, False)):
            ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                                  device=mock.Mock())
            self.assertIs(task.is_done(ctx), expected)

    def test_can_start_false_when_reading_done_on_channel(self):
        task = WatchNovelTask(max_minutes=0)
        view = FakeNovelView([channel_state(progress=ReadingProgress(
            seen=True, accumulated_minutes=120))])
        ctx = SimpleNamespace(nav=FakeNav(view), center=FakeCenter(),
                              device=mock.Mock())
        self.assertFalse(task.can_start(ctx))


if __name__ == "__main__":
    unittest.main()
