# -*- coding: utf-8 -*-
"""河马剧场福利中心统一定位（方案 A）测试。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules import welfare
from coinpilot.apps.hema.modules.welfare_locator import (
    OcrLine, TaskQuery, WelfareTaskLocator, WelfareTaskRow,
    dom_task_present, rows_from_nodes, rows_from_ocr_lines,
)
from coinpilot.apps.hema.tasks.daily_signin import DailySignInTask
from coinpilot.screen import Screen, parse_nodes


def node(text: str = "", bounds: str = "[0,0][10,10]",
         clickable: bool = False, rid: str = "",
         cls: str = "android.widget.TextView") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.WELFARE_ACTIVITY,
                pkg: str = config.APP_PACKAGE, image=None) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml), image)


def row_xml(title: str, title_bounds: str, desc: str, desc_bounds: str,
            button: str, button_bounds: str) -> str:
    return (node(title, bounds=title_bounds)
            + node(desc, bounds=desc_bounds)
            + node(button, bounds=button_bounds, clickable=True))


class RowParserTest(unittest.TestCase):
    XML = (
        node("福利中心", bounds="[0,0][1080,267]")
        + node("日常任务", bounds="[27,522][1053,636]")
        + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                  "观看小视频，得丰厚金币奖励（0/9）",
                  "[63,738][636,780]", "去观看", "[807,672][1017,774]")
        + row_xml("看剧领金币 90", "[63,861][789,930]",
                  "再攒8金币，可领90金币", "[63,933][450,987]",
                  "去领取", "[807,873][1017,975]")
        + node("下载并浏览天天快讯极速版", bounds="[172,1295][495,1357]")
        + node("最高26730", bounds="[558,1295][790,1357]")
        + node("下载并浏览10秒可获得奖励", bounds="[258,1368][670,1415]")
        + node("去完成", bounds="[809,1307][1016,1404]", clickable=True)
        + row_xml("开红包领金币 最高5万", "[63,1503][789,1569]",
                  "免费开红包，已开0个还剩20个", "[63,1578][537,1620]",
                  "去领取", "[807,1512][1017,1614]")
        + row_xml("预约领金币 990", "[63,2118][789,2184]",
                  "今日预约，明日上线领金币", "[63,2190][480,2235]",
                  "去预约", "[807,2127][1017,2229]")
        + node("点击领10金币", bounds="[824,2194][1051,2257]")
    )

    def rows(self):
        screen = make_screen(self.XML)
        return rows_from_nodes(screen.nodes, (1080, 2310))

    def test_pairs_title_description_and_button(self):
        rows = self.rows()
        by_title = {r.title: r for r in rows}
        self.assertIn("看剧领金币 90", by_title)
        row = by_title["看剧领金币 90"]
        self.assertEqual(row.description, "再攒8金币，可领90金币")
        self.assertEqual(row.button_text, "去领取")
        self.assertEqual(row.title_bounds, (63, 861, 789, 930))
        self.assertEqual(row.button_bounds, (807, 873, 1017, 975))
        self.assertEqual(row.bounds, row.button_bounds)
        self.assertEqual(row.source, "a11y")

    def test_title_wins_over_description_on_same_left_edge(self):
        rows = self.rows()
        titles = [r.title for r in rows]
        self.assertIn("看小视频领金币 最高8910", titles)
        self.assertNotIn("观看小视频，得丰厚金币奖励（0/9）", titles)
        self.assertIn("开红包领金币 最高5万", titles)

    def test_extra_reward_node_still_matches_button_to_title(self):
        rows = self.rows()
        download = [r for r in rows
                    if r.title.startswith("下载并浏览天天快讯极速版")]
        self.assertEqual(len(download), 1)
        self.assertEqual(download[0].button_text, "去完成")
        self.assertEqual(download[0].button_bounds, (809, 1307, 1016, 1404))

    def test_floating_box_is_not_a_row(self):
        self.assertFalse(any(r.button_text == "点击领10金币"
                             for r in self.rows()))

    def test_non_clickable_header_and_badges_are_not_rows(self):
        xml = (
            node("福利中心", bounds="[0,0][1080,2310]")
            + node("31950金币", bounds="[84,273][270,321]")
            + node("14.78元", bounds="[360,273][498,321]")
            + node("去提现", bounds="[912,279][1017,324]", clickable=False)
            + node("去UC逛逛赚现金 10", bounds="[165,2163][789,2232]")
            + node("赚更多", bounds="[924,2145][1029,2193]", clickable=False)
            + node("去赚钱", bounds="[807,2175][1017,2274]", clickable=True)
            + node("点击领10金币", bounds="[824,2194][1051,2257]")
        )
        rows = rows_from_nodes(make_screen(xml).nodes, (1080, 2310))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].title, "去UC逛逛赚现金 10")
        self.assertEqual(rows[0].button_text, "去赚钱")

    def test_duplicate_download_rows_are_preserved(self):
        xml = (
            node("下载并浏览火龙免费漫剧", bounds="[172,1295][523,1357]")
            + node("去完成", bounds="[809,1307][1016,1404]", clickable=True)
            + node("下载并浏览火龙免费漫剧", bounds="[172,1711][523,1773]")
            + node("去完成", bounds="[809,1723][1016,1820]", clickable=True)
        )
        rows = rows_from_nodes(make_screen(xml).nodes, (1080, 2310))
        self.assertEqual(len(rows), 2)
        self.assertLess(rows[0].button_bounds[1], rows[1].button_bounds[1])

    def test_semantic_query_matches_dynamic_reward_and_button_variants(self):
        rows = self.rows()
        drama = [r for r in rows if r.title.startswith("看剧领金币")][0]
        query = TaskQuery("drama", title_contains="看剧领金币",
                          button_texts="去领取")
        self.assertTrue(query.matches(drama))

        appointment = [r for r in rows if r.title.startswith("预约领金币")][0]
        self.assertTrue(TaskQuery(
            "appointment", title_prefixes="预约领金币",
            button_texts=("去预约", "去领取")).matches(appointment))
        self.assertFalse(TaskQuery(
            "appointment", title_prefixes="预约领金币",
            button_texts="去领取").matches(appointment))

    def test_prefix_query_ignores_day_count(self):
        rows = rows_from_ocr_lines([
            OcrLine("连续签到14天得5.4元", (63, 1434, 589, 1493)),
            OcrLine("12.5-12.18 已签到11/14天", (63, 1500, 611, 1552)),
            OcrLine("查看日历", (880, 1472, 1012, 1516)),
        ], (1080, 2310))
        query = TaskQuery("continuous-signin",
                          title_prefixes="连续签到",
                          button_texts=("查看日历", "立即签到"))
        self.assertEqual(len(rows), 1)
        self.assertTrue(query.matches(rows[0]))
        self.assertEqual(rows[0].source, "ocr")


class FakeDevice:
    def __init__(self, window=(1080, 2310)):
        self.window = window
        self.swipes = []
        self.clicks = []
        self.click_bounds_impl = None

    def window_size(self):
        return self.window

    def swipe(self, *args, **kwargs):
        self.swipes.append((args, kwargs))

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.click_bounds_impl is not None:
            self.click_bounds_impl(bounds)


class FakeOcr:
    def __init__(self, lines):
        self.lines = list(lines)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return list(self.lines)


class OcrFallbackTest(unittest.TestCase):
    LINES = [
        OcrLine("看剧领金币 10073", (63, 861, 789, 930)),
        OcrLine("当前可领7962金币", (63, 933, 600, 987)),
        OcrLine("去领取", (807, 873, 1017, 975)),
    ]

    def test_uses_ocr_when_a11y_rows_missing(self):
        screen = make_screen(
            node("福利中心", bounds="[0,0][1080,267]")
            + node("点击领643金币", bounds="[824,2194][1051,2257]"),
            image=Image.new("RGB", (1080, 2310), (255, 255, 255)))
        ocr = FakeOcr(self.LINES)
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=lambda: screen,
                                     ocr_engine=ocr)
        query = TaskQuery("claim", title_contains="看剧领金币",
                          button_texts="去领取")

        row = locator.find(query, screen=screen, allow_ocr=True)

        self.assertIsNotNone(row)
        self.assertEqual(row.title, "看剧领金币 10073")
        self.assertEqual(row.button_bounds, (807, 873, 1017, 975))
        self.assertEqual(row.source, "ocr")
        self.assertEqual(row.key, "claim")
        self.assertEqual(ocr.calls, 1)

    def test_does_not_call_ocr_when_a11y_rows_exist(self):
        screen = make_screen(RowParserTest.XML)
        ocr = FakeOcr(self.LINES)
        locator = WelfareTaskLocator(FakeDevice(), snapshot=lambda: screen,
                                     ocr_engine=ocr)
        rows = locator.visible_rows(screen)
        self.assertTrue(rows)
        self.assertEqual(ocr.calls, 0)

    def test_ocr_failure_returns_no_rows(self):
        screen = make_screen("<hierarchy/>",
                             image=Image.new("RGB", (10, 10)))

        class BrokenOcr:
            def recognize(self, image):
                raise RuntimeError("boom")

        locator = WelfareTaskLocator(FakeDevice(), snapshot=lambda: screen,
                                     ocr_engine=BrokenOcr())
        self.assertEqual(locator.visible_rows(screen), [])

    def test_visible_texts_uses_ocr_when_nodes_missing(self):
        screen = make_screen(
            "<hierarchy/>", image=Image.new("RGB", (10, 10)))
        ocr = FakeOcr([OcrLine("日常任务", (27, 522, 200, 560))])
        locator = WelfareTaskLocator(FakeDevice(), snapshot=lambda: screen,
                                     ocr_engine=ocr)
        self.assertIn("日常任务", locator.visible_texts(screen))


class PartialH5TreeOcrTest(unittest.TestCase):
    """0.202 残缺 H5 树：有「日常任务」标题但任务行全空，也要合并 OCR。"""

    PARTIAL_XML = (
        node("福利中心", bounds="[0,0][1080,267]")
        + node("积分余额", bounds="[63,303][540,354]")
        + node("日常任务", bounds="[27,522][1053,636]")
        + node("", bounds="[63,663][1017,783]",
               cls="android.view.View")
    )

    def _locator(self, ocr):
        screen = make_screen(
            self.PARTIAL_XML,
            image=Image.new("RGB", (1080, 2310), (255, 255, 255)))
        return screen, WelfareTaskLocator(
            FakeDevice(), snapshot=lambda: screen, ocr_engine=ocr)

    def test_visible_nodes_merges_ocr_when_only_header_present(self):
        ocr = FakeOcr([OcrLine("翻个位", (63, 1719, 219, 1908)),
                       OcrLine("开", (100, 1760, 160, 1820))])
        screen, locator = self._locator(ocr)

        self.assertTrue(locator.needs_ocr(screen))
        nodes = locator.visible_nodes(screen)

        ocr_nodes = [n for n in nodes if n.cls == "ocr"]
        self.assertTrue(any("翻个位" in n.text for n in ocr_nodes))
        self.assertEqual(ocr.calls, 1)

    def test_visible_texts_uses_ocr_when_only_header_present(self):
        ocr = FakeOcr([
            OcrLine("日常任务", (27, 522, 200, 560)),
            OcrLine("看小视频领积分 最高3207", (63, 663, 789, 729)),
        ])
        screen, locator = self._locator(ocr)

        texts = locator.visible_texts(screen)

        self.assertIn("看小视频领积分 最高3207", texts)
        self.assertEqual(ocr.calls, 1)

    def test_full_a11y_rows_do_not_trigger_ocr(self):
        screen = make_screen(RowParserTest.XML)
        ocr = FakeOcr([OcrLine("不该调用", (0, 0, 10, 10))])
        locator = WelfareTaskLocator(FakeDevice(), snapshot=lambda: screen,
                                     ocr_engine=ocr)

        self.assertFalse(locator.needs_ocr(screen))
        locator.visible_nodes(screen)
        locator.visible_texts(screen)

        self.assertEqual(ocr.calls, 0)

    def test_missing_h5_nodes_still_need_ocr(self):
        screen = make_screen(node("福利中心", bounds="[0,0][1080,267]"))
        locator = WelfareTaskLocator(FakeDevice(), snapshot=lambda: screen,
                                     ocr_engine=FakeOcr([]))

        self.assertTrue(locator.needs_ocr(screen))


class SnapshotSequence:
    def __init__(self, screens):
        self.screens = list(screens)
        self.index = 0

    def __call__(self):
        current = self.screens[min(self.index, len(self.screens) - 1)]
        self.index += 1
        return current


class WaitReadyTest(unittest.TestCase):
    def test_polls_until_h5_ready(self):
        native = make_screen(node("福利中心", bounds="[0,0][1080,267]"))
        ready = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("看剧领金币 90", bounds="[63,861][789,930]")
            + node("去领取", bounds="[807,873][1017,975]", clickable=True))
        seq = SnapshotSequence([native, native, ready])
        locator = WelfareTaskLocator(
            FakeDevice(), snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            screen = locator.wait_ready(timeout=1.0, poll=0.01)
        self.assertTrue(welfare.h5_ready(screen))
        self.assertGreaterEqual(seq.index, 3)

    def test_timeout_falls_back_to_ocr(self):
        native = make_screen(
            "<hierarchy/>", image=Image.new("RGB", (10, 10)))
        ocr = FakeOcr(OcrFallbackTest.LINES)
        locator = WelfareTaskLocator(
            FakeDevice(), snapshot=lambda: native, ocr_engine=ocr)
        screen = locator.wait_ready(timeout=0, poll=0)
        self.assertIs(screen, native)
        self.assertEqual(ocr.calls, 1)


class ScrollToTopTest(unittest.TestCase):
    @staticmethod
    def _far(y):
        return make_screen(node("去百度天天领现金", bounds=f"[63,{y}][789,{y + 60}]")
                           + node("去赚钱", bounds=f"[807,{y + 10}][1017,{y + 90}]",
                                  clickable=True))

    def test_loops_until_top_anchor(self):
        top = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("看剧领金币 90", bounds="[63,861][789,930]")
            + node("去领取", bounds="[807,873][1017,975]", clickable=True))
        screens = [self._far(900), self._far(700), self._far(500), top]
        seq = SnapshotSequence(screens)
        device = FakeDevice()

        def swipe(*args, **kwargs):
            device.swipes.append((args, kwargs))

        device.swipe = swipe
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            ok = locator.scroll_to_top(max_swipes=5, settle=0)
        self.assertTrue(ok)
        self.assertEqual(len(device.swipes), 3)

    def test_respects_max_swipes(self):
        seq = SnapshotSequence([
            self._far(900), self._far(700), self._far(500), self._far(300)])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            ok = locator.scroll_to_top(max_swipes=2, settle=0)
        self.assertFalse(ok)
        self.assertEqual(len(device.swipes), 2)

    def test_screen_unchanged_means_physical_top(self):
        # 对齐快手 TaskCenter.scroll_to_top：画面不再变化即认为已到物理顶部，
        # 不再空拖到上限。
        seq = SnapshotSequence([self._far(900)])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            ok = locator.scroll_to_top(max_swipes=5, settle=0)
        self.assertTrue(ok)
        self.assertEqual(len(device.swipes), 1)


class LocateTest(unittest.TestCase):
    def _screen(self, *titles_buttons):
        parts = [node("日常任务", bounds="[27,522][1053,636]")]
        y = 663
        for title, button in titles_buttons:
            parts.append(node(title, bounds=f"[63,{y}][789,{y + 66}]"))
            parts.append(node(button, bounds=f"[807,{y + 12}][1017,{y + 114}]",
                              clickable=True))
            y += 200
        return make_screen("".join(parts))

    def test_scans_down_and_returns_matching_row(self):
        screens = [
            self._screen(("看小视频领金币 最高8910", "去观看")),
            self._screen(("开红包领金币 最高5万", "去领取")),
            self._screen(("看剧领金币 90", "去领取")),
        ]
        seq = SnapshotSequence(screens)
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        query = welfare.DRAMA_CLAIM_QUERY
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            row = locator.locate(query, max_scrolls=3, settle=0)
        self.assertIsNotNone(row)
        self.assertEqual(row.key, "watch-drama-reward")
        self.assertEqual(row.title, "看剧领金币 90")
        self.assertEqual(len(device.swipes), 2)

    def test_returns_none_when_not_found(self):
        screen = self._screen(("看小视频领金币 最高8910", "去观看"))
        seq = SnapshotSequence([screen])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            row = locator.locate(welfare.DRAMA_CLAIM_QUERY, screen=screen,
                                 max_scrolls=2, settle=0)
        self.assertIsNone(row)
        self.assertEqual(len(device.swipes), 2)

    def test_stops_scan_at_bottom_anchor(self):
        bottom = make_screen(
            node("去百度天天领现金", bounds="[63,900][789,960]")
            + node("去赚钱", bounds="[807,910][1017,990]", clickable=True)
            + node("如有疑问参考《活动规则》", bounds="[300,2100][780,2160]"))
        seq = SnapshotSequence([bottom])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            row = locator.locate(welfare.DRAMA_CLAIM_QUERY, screen=bottom,
                                 max_scrolls=5, settle=0)
        self.assertIsNone(row)
        self.assertEqual(len(device.swipes), 1)

    def test_hidden_bottom_anchor_does_not_stop_scan(self):
        # adb dump 会带出离屏的「活动规则」节点（bounds 0,0），不能据此判到底。
        top = self._screen(("看小视频领金币 最高8910", "去观看"))
        screen = make_screen(
            top.xml + node("如有疑问参考《活动规则》", bounds="[0,0][0,0]"))
        locator = WelfareTaskLocator(FakeDevice(), snapshot=lambda: screen,
                                     use_ocr=False)
        self.assertFalse(locator.is_at_bottom(screen))


class SafeClickTest(unittest.TestCase):
    def test_safe_click_bounds_inside_center_band(self):
        device = FakeDevice()
        locator = WelfareTaskLocator(device, use_ocr=False)
        row = WelfareTaskRow(
            title="看剧领金币 90", title_bounds=(63, 861, 789, 930),
            button_text="去领取", button_bounds=(807, 873, 1017, 975))
        self.assertEqual(locator.safe_click_bounds(row),
                         (807, 873, 1017, 975))

    def test_rejects_low_target_or_floating_box_overlap(self):
        device = FakeDevice()
        locator = WelfareTaskLocator(device, use_ocr=False)
        low = WelfareTaskRow(
            title="走路赚金币 40", button_text="去走路",
            button_bounds=(807, 2050, 1017, 2150))
        self.assertIsNone(locator.safe_click_bounds(low))

        screen = make_screen(
            node("点击领10金币", bounds="[824,2194][1051,2257]"))
        low_band = WelfareTaskRow(
            title="走路赚金币 40", button_text="去走路",
            button_bounds=(807, 1900, 1017, 2000))
        self.assertIsNone(locator.safe_click_bounds(low_band, screen=screen))

    def test_click_calls_device_and_verify(self):
        device = FakeDevice()
        locator = WelfareTaskLocator(device, use_ocr=False)
        row = WelfareTaskRow(
            title="看剧领金币 90", button_text="去领取",
            button_bounds=(807, 873, 1017, 975))
        verified = []
        self.assertTrue(locator.click(
            row, verify=lambda: verified.append(True) or True))
        self.assertEqual(device.clicks, [(807, 873, 1017, 975)])
        self.assertEqual(verified, [True])

    def test_unsafe_without_query_is_not_clicked(self):
        device = FakeDevice()
        locator = WelfareTaskLocator(device, use_ocr=False)
        row = WelfareTaskRow(
            title="走路赚金币 40", button_text="去走路",
            button_bounds=(807, 2050, 1017, 2150))
        self.assertFalse(locator.click(row))
        self.assertEqual(device.clicks, [])

    def test_adjust_to_safe_small_scrolls_then_clicks(self):
        low = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("看剧领金币 90", bounds="[63,1900][789,1969]")
            + node("去领取", bounds="[807,1912][1017,2014]", clickable=True))
        centered = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("看剧领金币 90", bounds="[63,1100][789,1169]")
            + node("去领取", bounds="[807,1112][1017,1214]", clickable=True))
        screens = [low, centered]
        seq = SnapshotSequence(screens)
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        query = welfare.DRAMA_CLAIM_QUERY
        row = locator.find(query, screen=low)
        self.assertIsNotNone(row)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            ok = locator.click(row, query=query, screen=low)
        self.assertTrue(ok)
        self.assertTrue(device.swipes)
        self.assertEqual(device.clicks, [(807, 1112, 1017, 1214)])


class SigninLocatorTest(unittest.TestCase):
    def test_signin_state_falls_back_to_ocr_rows(self):
        native = make_screen(
            "<hierarchy/>", image=Image.new("RGB", (10, 10)))
        ocr = FakeOcr([
            OcrLine("日常任务", (27, 522, 220, 560)),
            OcrLine("今日签到 3888", (63, 663, 789, 729)),
            OcrLine("去签到", (807, 672, 1017, 774)),
        ])
        locator = WelfareTaskLocator(
            FakeDevice(), snapshot=lambda: native, ocr_engine=ocr)
        state, target = welfare.signin_state_with_locator(locator, native)
        self.assertEqual(state, "pending")
        self.assertEqual(target.bounds, (807, 672, 1017, 774))
        self.assertEqual(target.button_bounds, (807, 672, 1017, 774))

    def test_signin_state_does_not_treat_header_alone_as_done(self):
        native = make_screen(
            "<hierarchy/>", image=Image.new("RGB", (10, 10)))
        ocr = FakeOcr([
            OcrLine("日常任务", (27, 522, 220, 560)),
            OcrLine("看小视频领金币 最高8910", (63, 663, 789, 729)),
            OcrLine("去观看", (807, 672, 1017, 774)),
        ])
        locator = WelfareTaskLocator(
            FakeDevice(), snapshot=lambda: native, ocr_engine=ocr)
        state, target = welfare.signin_state_with_locator(locator, native)
        self.assertEqual(state, "unknown")
        self.assertIsNone(target)

    def test_daily_signin_waits_for_h5_before_locating(self):
        native = make_screen(node("福利中心", bounds="[0,0][1080,267]"))
        ready = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("今日签到 3888", bounds="[63,663][789,729]")
            + node("去签到", bounds="[807,672][1017,774]", clickable=True))
        seq = SnapshotSequence([native, native, ready, ready])
        device = FakeDevice()
        nav = mock.Mock()
        nav.snapshot = seq

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return nav.snapshot()

        task = DailySignInTask(max_scrolls=0)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            lookup = task._locate_entry(
                SimpleNamespace(device=device), View())
        self.assertEqual(lookup.state, "pending")
        self.assertIsNotNone(lookup.target)
        self.assertEqual(lookup.target.button_bounds, (807, 672, 1017, 774))
        self.assertEqual(lookup.evidence.get("button"), "去签到")


class DoneHintScanTest(unittest.TestCase):
    def test_scan_reports_done_hint_for_cooldown_card(self):
        """翻卡入口翻完后变成「距下次翻卡」冷却卡片：扫描要能识别为已完成。"""
        top = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"))
        second = make_screen(
            node("距下次翻卡", bounds="[63,1860][324,1929]")
            + node("翻卡看视频，最高可领9999积分",
                   bounds="[63,1944][558,1992]")
            + node("如有疑问参考《活动规则》", bounds="[300,2178][780,2202]"))
        seq = SnapshotSequence([top, second])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            report = locator.scan_query(
                welfare.FLIP_CARD_QUERY, max_swipes=5, settle=0,
                done_hints=config.FLIP_CARD_COOLDOWN_HINTS)
        self.assertIsNone(report.row)
        self.assertEqual(report.done_hint, "距下次翻卡")
        self.assertEqual(report.pages, 2)

    def test_locate_task_entry_returns_done_state(self):
        top = make_screen(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"))
        second = make_screen(
            node("距下次翻卡", bounds="[63,1860][324,1929]")
            + node("翻卡看视频，最高可领9999积分",
                   bounds="[63,1944][558,1992]"))
        seq = SnapshotSequence([top, second])
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            lookup = welfare.locate_task_entry(
                View(), "flip-card", max_scrolls=5, settle=0, allow_ocr=False,
                done_hints=config.FLIP_CARD_COOLDOWN_HINTS)
        self.assertEqual(lookup.state, "done")
        self.assertFalse(lookup.found)
        self.assertEqual(lookup.evidence().get("done_hint"), "距下次翻卡")


class StrictScanTest(unittest.TestCase):
    def _img(self, color):
        return Image.new("RGB", (100, 200), color)

    def _page(self, body_xml="", color=(255, 255, 255)):
        return make_screen(body_xml, image=self._img(color))

    def test_scan_stuck_without_bottom_anchor_is_not_reached_bottom(self):
        # 截图/画面不再变化只能说明「滑不动」，不能当成到底；没有可见的
        # 「活动规则」锚点时一律按 stuck 处理，交给上层判未确认。
        top = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"),
            (250, 250, 250))
        mid = self._page("", (200, 200, 200))
        bottom = self._page("", (120, 120, 120))
        seq = SnapshotSequence([top, mid, bottom])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)

        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            report = locator.scan_query(
                welfare.SIGNIN_ROW_QUERY, max_swipes=10, settle=0)

        self.assertIsNone(report.row)
        self.assertFalse(report.reached_bottom)
        self.assertTrue(report.stuck)
        self.assertGreaterEqual(report.pages, 4)
        self.assertGreater(report.unreadable_pages, 0)
        self.assertGreaterEqual(len(device.swipes), 3)

    def test_scan_reaches_bottom_only_with_visible_anchor(self):
        top = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"))
        bottom = self._page(
            node("如有疑问参考《活动规则》", bounds="[300,2100][780,2160]"))
        seq = SnapshotSequence([top, bottom])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            report = locator.scan_query(
                welfare.SIGNIN_ROW_QUERY, max_swipes=10, settle=0)
        self.assertIsNone(report.row)
        self.assertTrue(report.reached_bottom)
        self.assertFalse(report.stuck)
        self.assertEqual(report.pages, 2)

    def test_scan_finds_row_on_later_screen(self):
        top = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"),
            (250, 250, 250))
        second = self._page(
            node("今日签到 3888", bounds="[63,663][789,729]")
            + node("去签到", bounds="[807,672][1017,774]", clickable=True),
            (220, 220, 220))
        seq = SnapshotSequence([top, second])
        device = FakeDevice()
        locator = WelfareTaskLocator(device, snapshot=seq, use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            report = locator.scan_query(
                welfare.SIGNIN_ROW_QUERY, max_swipes=5, settle=0)
        self.assertIsNotNone(report.row)
        self.assertEqual(report.row.key, "daily-signin-row")
        self.assertEqual(report.row.title, "今日签到 3888")
        self.assertFalse(report.reached_bottom)

    def test_stuck_swipe_retries_with_alternate_origin(self):
        """2027-01-02 实测：起手点落在原生广告行上滑不动 → 换起手位置重试。"""
        top = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领积分 最高858", "[63,663][789,729]",
                      "观看小视频，得丰厚积分奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"))
        found = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + node("今日签到 3888", bounds="[63,663][789,729]")
            + node("去签到", bounds="[807,672][1017,774]", clickable=True))
        height = 2340
        state = {"screen": top, "origins": []}

        class AdBlockedDevice(FakeDevice):
            def swipe(self, *args, **kwargs):
                super().swipe(*args, **kwargs)
                y1 = args[1]
                state["origins"].append(y1)
                primary = int(height * config.WELFARE_SCAN_FROM_RATIO)
                if abs(y1 - primary) > 20 and state["screen"] is top:
                    state["screen"] = found

        device = AdBlockedDevice(window=(1080, height))
        locator = WelfareTaskLocator(device,
                                     snapshot=lambda: state["screen"],
                                     use_ocr=False)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            report = locator.scan_query(
                welfare.SIGNIN_ROW_QUERY, max_swipes=6, settle=0)
        self.assertIsNotNone(report.row)
        self.assertEqual(report.row.key, "daily-signin-row")
        self.assertFalse(report.stuck)
        alt = int(height * config.WELFARE_SCAN_ALT_FROM_RATIOS[0])
        self.assertIn(alt, state["origins"])

    def test_daily_signin_scrolls_to_bottom_when_entry_absent(self):
        top = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"),
            (250, 250, 250))
        mid = self._page("", (200, 200, 200))
        bottom = self._page("", (120, 120, 120))
        seq = SnapshotSequence([top, mid, bottom])
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        task = DailySignInTask(max_scrolls=8, scroll_interval=0)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            lookup = task._locate_entry(
                SimpleNamespace(device=device), View())
        # 中间屏不可读且未见到真正的底部锚点 → 不能确认已签到。
        self.assertEqual(lookup.state, "unconfirmed")
        self.assertEqual(lookup.evidence.get("state"), "unconfirmed")
        self.assertFalse(lookup.evidence.get("reached_bottom"))
        self.assertTrue(lookup.evidence.get("stuck"))
        self.assertGreater(lookup.evidence.get("unreadable_pages"), 0)
        self.assertIsNone(lookup.target)
        self.assertGreaterEqual(len(device.swipes), 3)

    def test_daily_signin_finds_pending_entry_below_first_screen(self):
        top = self._page(
            node("日常任务", bounds="[27,522][1053,636]")
            + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                      "观看小视频，得丰厚金币奖励（0/9）",
                      "[63,738][636,780]", "去观看", "[807,672][1017,774]"),
            (250, 250, 250))
        second = self._page(
            node("今日签到 3888", bounds="[63,663][789,729]")
            + node("去签到", bounds="[807,672][1017,774]", clickable=True),
            (220, 220, 220))
        seq = SnapshotSequence([top, second])
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        task = DailySignInTask(max_scrolls=5, scroll_interval=0)
        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            lookup = task._locate_entry(
                SimpleNamespace(device=device), View())
        self.assertEqual(lookup.state, "pending")
        self.assertEqual(lookup.target.button_bounds, (807, 672, 1017, 774))


def _task_page(*rows, header=False, extra_xml=""):
    """按行生成一屏福利中心任务列表；rows 为 (标题, 按钮) 列表。"""
    parts = []
    if header:
        parts.append(node("日常任务", bounds="[27,522][1053,636]"))
    y = 663 if header else 400
    for title, button in rows:
        parts.append(node(title, bounds=f"[63,{y}][789,{y + 66}]"))
        parts.append(node(button, bounds=f"[807,{y + 12}][1017,{y + 114}]",
                          clickable=True))
        y += 200
    parts.append(extra_xml)
    return make_screen("".join(parts))


class UnifiedTaskLookupTest(unittest.TestCase):
    """TNL 2026-12-26 回归：平分金币在长列表第 5 屏，扫描误判到底导致漏检。"""

    OFFSCREEN_SPLIT_COIN = (
        node("平分金币 66亿", bounds="[0,0][0,0]")
        + node("再打卡6天可获平分资格", bounds="[0,0][0,0]")
        + node("去打卡", bounds="[0,0][0,0]", clickable=True)
    )

    def _split_query(self):
        return welfare.task_query("split-coin", require_button=False)

    def test_dom_task_present_reads_offscreen_nodes(self):
        screen = _task_page(
            ("看小视频领金币 最高1650", "去观看"), header=True,
            extra_xml=self.OFFSCREEN_SPLIT_COIN)
        self.assertTrue(dom_task_present(screen, self._split_query()))
        self.assertFalse(dom_task_present(
            screen, welfare.task_query("daily-signin", require_button=False)))

    def test_entry_found_on_later_page(self):
        pages = [
            _task_page(("看小视频领金币 最高1650", "去观看"),
                       ("看剧领金币 2283", "去领取"), header=True),
            _task_page(("开红包领金币 最高5万", "去领取"),
                       ("吃饭领金币 486", "去领取")),
            _task_page(("每天打卡白拿现金", "去领取"),
                       ("天天抽奖赚金币 最高1650", "去抽奖")),
            _task_page(("翻卡领金币 最高9999", "领金币"),
                       ("使用赚钱助手1次 237", "去使用")),
            _task_page(("平分金币 66亿", "去打卡"),
                       ("走路赚金币 1237", "去走路")),
        ]
        seq = SnapshotSequence(pages)
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        lookup = welfare.locate_task_entry(
            View(), "split-coin", max_scrolls=10, settle=0)
        self.assertTrue(lookup.found)
        self.assertEqual(lookup.entry.title, "平分金币 66亿")
        self.assertEqual(lookup.entry.button_text, "去打卡")
        self.assertEqual(lookup.evidence()["pages"], 5)
        self.assertFalse(lookup.evidence()["reached_bottom"])

    def test_stuck_with_offscreen_dom_entry_is_unconfirmed_not_not_found(self):
        # 复现 TNL：只扫了 2 屏就滑不动/误判到底，但整页 DOM 里一直有
        # 「平分金币 66亿 / 去打卡」（bounds 0）。不能返回 not_found。
        top = _task_page(
            ("看小视频领金币 最高1650", "去观看"),
            ("看剧领金币 2283", "去领取"), header=True,
            extra_xml=self.OFFSCREEN_SPLIT_COIN)
        page2 = _task_page(
            ("开红包领金币 最高5万", "去领取"),
            ("吃饭领金币 486", "去领取"),
            extra_xml=self.OFFSCREEN_SPLIT_COIN)
        seq = SnapshotSequence([top, page2])
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            lookup = welfare.locate_task_entry(
                View(), "split-coin", max_scrolls=10, settle=0)
        self.assertEqual(lookup.state, "unconfirmed")
        self.assertIsNone(lookup.entry)
        evidence = lookup.evidence()
        self.assertTrue(evidence["stuck"])
        self.assertFalse(evidence["reached_bottom"])
        self.assertTrue(evidence["dom_present"])

    def test_bottom_anchor_with_offscreen_dom_entry_is_unconfirmed(self):
        screen = _task_page(
            ("看小视频领金币 最高1650", "去观看"), header=True,
            extra_xml=self.OFFSCREEN_SPLIT_COIN
            + node("如有疑问参考《活动规则》", bounds="[300,2100][780,2160]"))
        seq = SnapshotSequence([screen])
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        lookup = welfare.locate_task_entry(
            View(), "split-coin", max_scrolls=10, settle=0)
        self.assertEqual(lookup.state, "unconfirmed")
        self.assertTrue(lookup.evidence()["reached_bottom"])
        self.assertTrue(lookup.evidence()["dom_present"])

    def test_scan_returns_to_top_before_scanning_down(self):
        # 起始停在列表中段（没有「日常任务」顶部锚点）：先下拉回顶，再逐屏上滑。
        mid = _task_page(("看剧领金币 2283", "去领取"),
                         ("开红包领金币 最高5万", "去领取"))
        top = _task_page(("看小视频领金币 最高1650", "去观看"), header=True)
        second = _task_page(("平分金币 66亿", "去打卡"))
        seq = SnapshotSequence([mid, top, second])
        device = FakeDevice()

        class View:
            def __init__(self):
                self.device = device

            def snapshot(self):
                return seq()

        with mock.patch("coinpilot.apps.hema.modules."
                        "welfare_locator.time.sleep"):
            lookup = welfare.locate_task_entry(
                View(), "split-coin", max_scrolls=5, settle=0)
        self.assertTrue(lookup.found)
        self.assertGreaterEqual(len(device.swipes), 2)
        first = device.swipes[0][0]
        second_swipe = device.swipes[1][0]
        self.assertLess(first[1], first[3])       # 手指下拉 = 回顶
        self.assertGreater(second_swipe[1], second_swipe[3])  # 手指上滑 = 下滑扫描


class TitleRuleTest(unittest.TestCase):
    def test_rules_come_from_spec(self):
        from coinpilot.apps.hema import task_matching
        rule = task_matching.task_title_rule("daily-signin")
        self.assertIs(rule, task_matching.task_title_rule("daily-signin"))
        self.assertIs(welfare.SIGNIN_ROW_QUERY.rule, rule)
        self.assertIs(welfare.DRAMA_CLAIM_QUERY.rule,
                      task_matching.task_title_rule("watch-drama-reward"))
        with self.assertRaises(ValueError):
            task_matching.task_title_rule("no-such-task")

    def test_normalization_nfkc_case_and_spaces(self):
        full_width = WelfareTaskRow(title="今日签到　３８８８",
                                    button_text="去签到")
        self.assertTrue(welfare.SIGNIN_QUERY.matches(full_width))
        spaced = WelfareTaskRow(title="今 日 签 到 3888",
                                button_text=" 去 签 到 ")
        self.assertTrue(welfare.SIGNIN_QUERY.matches(spaced))
        drama = WelfareTaskRow(title="看剧领金币 90", button_text="去领取")
        self.assertTrue(welfare.DRAMA_CLAIM_QUERY.matches(drama))

    def test_button_decoupled_from_row_identity(self):
        done = WelfareTaskRow(title="今日签到 3888", button_text="明日再来")
        self.assertTrue(welfare.SIGNIN_ROW_QUERY.matches(done))
        self.assertFalse(welfare.SIGNIN_QUERY.matches(done))
        self.assertEqual(welfare.signin_row_state(done), "done")
        pending = WelfareTaskRow(title="今日签到 3888", button_text="去签到")
        self.assertEqual(welfare.signin_row_state(pending), "pending")

    def test_unknown_rule_field_rejected(self):
        from coinpilot.apps.hema import task_matching
        with self.assertRaises(ValueError):
            task_matching._compile_rule("x", {"titles": ("a",), "bogus": 1})
        with self.assertRaises(ValueError):
            task_matching._compile_rule("x", {"patterns": ("([",)})

    def test_duplicate_ocr_rows_refused(self):
        native = make_screen(
            "<hierarchy/>", image=Image.new("RGB", (10, 10)))
        ocr = FakeOcr([
            OcrLine("今日签到 3888", (63, 663, 789, 729)),
            OcrLine("去签到", (807, 672, 1017, 774)),
            OcrLine("今日签到 3888", (63, 1100, 789, 1166)),
            OcrLine("去签到", (807, 1110, 1017, 1212)),
        ])
        locator = WelfareTaskLocator(
            FakeDevice(), snapshot=lambda: native, ocr_engine=ocr)
        with self.assertLogs("coinpilot.apps.hema.modules.welfare_locator",
                             level="WARNING"):
            row = locator.find(welfare.SIGNIN_ROW_QUERY, screen=native)
        self.assertIsNone(row)
        with self.assertLogs("coinpilot.apps.hema.modules.welfare",
                             level="WARNING"):
            state, target = welfare.signin_state_with_locator(locator, native)
        self.assertEqual(state, "unknown")
        self.assertIsNone(target)

    def test_find_task_entry_returns_task_entry(self):
        entry = welfare.find_task_entry(
            make_screen(RowParserTest.XML), "watch-drama-reward")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.task_key, "watch-drama-reward")
        self.assertEqual(entry.display_name, "看剧领金币")
        self.assertEqual(entry.title, "看剧领金币 90")
        self.assertEqual(entry.source, "a11y")
        self.assertIsNotNone(entry.row_bounds)
        self.assertEqual(entry.button_bounds, (807, 873, 1017, 975))
        self.assertTrue(entry.button_clickable)


class _LocateView:
    def __init__(self, device, snapshot):
        self.device = device
        self._snapshot = snapshot

    def snapshot(self):
        return self._snapshot()


class LocateTaskEntryTest(unittest.TestCase):
    NO_TARGET_XML = (
        node("日常任务", bounds="[27,522][1053,636]")
        + row_xml("看小视频领金币 最高8910", "[63,663][789,729]",
                  "观看小视频，得丰厚金币奖励（0/9）",
                  "[63,738][636,780]", "去观看", "[807,672][1017,774]")
    )

    def test_found(self):
        screen = make_screen(RowParserTest.XML)
        view = _LocateView(FakeDevice(), lambda: screen)
        lookup = welfare.locate_task_entry(view, "watch-drama-reward")
        self.assertTrue(lookup.found)
        self.assertEqual(lookup.state, "found")
        self.assertEqual(lookup.entry.button_text, "去领取")
        self.assertEqual(lookup.evidence()["title"], "看剧领金币 90")

    def test_not_found_when_scanned_to_bottom_and_readable(self):
        xml = self.NO_TARGET_XML + node(
            "如有疑问参考《活动规则》", bounds="[300,2100][780,2160]")
        screen = make_screen(xml)
        view = _LocateView(FakeDevice(), lambda: screen)
        lookup = welfare.locate_task_entry(view, "watch-drama-reward")
        self.assertEqual(lookup.state, "not_found")
        self.assertIsNone(lookup.entry)
        self.assertTrue(lookup.evidence()["reached_bottom"])

    def test_unconfirmed_when_not_scanned_to_bottom(self):
        screen = make_screen(self.NO_TARGET_XML)
        view = _LocateView(FakeDevice(), lambda: screen)
        lookup = welfare.locate_task_entry(
            view, "watch-drama-reward", max_scrolls=0)
        self.assertEqual(lookup.state, "unconfirmed")
        self.assertFalse(lookup.evidence()["reached_bottom"])

    def test_left_when_not_in_welfare(self):
        screen = make_screen(self.NO_TARGET_XML,
                             activity=config.PLAYER_ACTIVITY)
        view = _LocateView(FakeDevice(), lambda: screen)
        lookup = welfare.locate_task_entry(view, "watch-drama-reward")
        self.assertEqual(lookup.state, "left")

    def test_require_task_entry_semantics(self):
        from coinpilot.apps.hema.tasks.base import require_task_entry
        from coinpilot.tasks.base import TaskUnavailableError

        found = _LocateView(FakeDevice(),
                            lambda: make_screen(RowParserTest.XML))
        entry = require_task_entry(found, "watch-drama-reward", "看剧领金币")
        self.assertEqual(entry.title, "看剧领金币 90")

        missing_xml = self.NO_TARGET_XML + node(
            "如有疑问参考《活动规则》", bounds="[300,2100][780,2160]")
        missing = _LocateView(FakeDevice(), lambda: make_screen(missing_xml))
        with self.assertRaises(TaskUnavailableError) as raised:
            require_task_entry(missing, "watch-drama-reward", "看剧领金币")
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(raised.exception.code, "unavailable.entry_missing")
        self.assertEqual(raised.exception.evidence.get("task_key"),
                         "watch-drama-reward")

        unconfirmed = _LocateView(
            FakeDevice(), lambda: make_screen(self.NO_TARGET_XML))
        self.assertIsNone(require_task_entry(
            unconfirmed, "watch-drama-reward", max_scrolls=0))

        left = _LocateView(
            FakeDevice(),
            lambda: make_screen(self.NO_TARGET_XML,
                                activity=config.PLAYER_ACTIVITY))
        self.assertIsNone(require_task_entry(left, "watch-drama-reward"))


if __name__ == "__main__":
    unittest.main()
