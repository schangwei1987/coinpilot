# -*- coding: utf-8 -*-
"""抖音极速版「看广告赚金币」：标题规则、行状态、广告页门面与任务流程。"""
import unittest

from PIL import Image

from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.douyin import spec as config
from coinpilot.apps.douyin.modules import ad as ad_module
from coinpilot.apps.douyin.modules.ad import AdModule, AdView, is_ad_page
from coinpilot.apps.douyin.modules.earn import (EarnRow, RowLookup,
                                                ad_row_state, rows_from_ocr)
from coinpilot.apps.douyin.modules.ids import ModuleId
from coinpilot.apps.douyin.task_matching import matched_task_key
from coinpilot.apps.douyin.tasks.watch_ad import WatchAdTask
from coinpilot.modules.base import ModuleMatch
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskResult, TaskStatus,
                                  TaskUnavailableError)

WINDOW = (1080, 2340)
AD_ACTIVITY = "com.ss.android.excitingvideo.ExcitingVideoActivity"
LIVE_ACTIVITY = "com.ss.android.ugc.aweme.live.LivePlayActivity"


def node(text="", bounds="[0,0][10,10]", clickable=False, rid="",
         desc="", cls="android.widget.TextView") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.HOME_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def panel_xml(extra_descs=()) -> str:
    parts = [
        node("推荐", bounds="[681,150][777,215]", desc="推荐，已选中，按钮"),
        node("", bounds="[0,0][1080,2340]", clickable=True, rid="root_view",
             cls="android.widget.FrameLayout"),
        node("", bounds="[173,881][648,933]",
             desc="距1月23日签到结束还剩22天",
             cls="android.view.ViewGroup"),
    ]
    for desc in extra_descs:
        parts.append(node("", bounds="[174,1320][541,1361]", desc=desc,
                          cls="android.view.ViewGroup"))
    return "".join(parts)


def popup_window_xml() -> str:
    """201 实测：「恭喜累计获得奖励」弹窗窗口（只有弹窗节点）。"""
    return "".join([
        node("", bounds="[0,0][1080,2202]", cls="android.widget.FrameLayout"),
        node("", bounds="[799,836][872,908]", cls="android.widget.ImageView"),
        node("", bounds="[177,597][903,908]", cls="android.widget.ImageView"),
        node("", bounds="[670,1166][742,1219]", desc="金币",
             cls="android.view.ViewGroup"),
        node("", bounds="[138,2067][942,2202]", cls="android.view.ViewGroup"),
    ])


def ad_lines(title="看广告赚金币", button="去观看",
             desc="看20秒指定视频任务，单日最高可赚",
             with_button=True, with_desc=True, with_badge=True):
    """面板看广告行 OCR 布局（2027-01-01 201/202 实测：两行描述）。"""
    lines = [
        OcrLine("赚钱任务", (135, 155, 328, 203)),
        OcrLine("限时任务", (49, 682, 236, 729)),
        OcrLine(title, (174, 1512, 446, 1555)),
    ]
    if with_badge:
        lines.append(OcrLine("最高20000", (512, 1515, 742, 1558)))
    if with_button:
        lines.append(OcrLine(button, (867, 1572, 988, 1614)))
    if with_desc:
        lines.append(OcrLine(desc, (175, 1587, 768, 1620)))
        lines.append(OcrLine("20000金币", (174, 1639, 350, 1673)))
    lines.extend([
        OcrLine("逛街赚钱", (173, 1802, 358, 1846)),
        OcrLine("去逛街", (867, 1860, 990, 1902)),
        OcrLine("浏览低价商品90秒即得791金币，每", (174, 1870, 758, 1905)),
    ])
    return lines


def done_ad_lines(button="14:28", with_button=True):
    """完成（冷却中）面板行 OCR 布局（201/202 实测）。"""
    lines = [
        OcrLine("赚钱任务", (135, 155, 328, 203)),
        OcrLine("看广告赚金币", (177, 1494, 445, 1534)),
        OcrLine("最高20000", (513, 1494, 741, 1537)),
        OcrLine("20分钟看一次广告，最高20000金币",
                (174, 1563, 761, 1600)),
    ]
    if with_button:
        lines.append(OcrLine(button, (874, 1526, 984, 1564)))
    return lines


def ad_row(title="看广告赚金币", button="去观看",
           desc="看20秒指定视频任务，单日最高可赚",
           button_bounds=(867, 1572, 988, 1614)):
    return EarnRow(
        key="watch-ad", title=title,
        title_bounds=(174, 1512, 446, 1555), description=desc,
        button_text=button,
        button_bounds=button_bounds if button else None)


def row_lookup(state, **kwargs):
    row = kwargs.pop("row", None)
    if row is None:
        row = ad_row(
            title=kwargs.pop("title", "看广告赚金币"),
            button=kwargs.pop("button", "去观看"),
            desc=kwargs.pop("desc", "看20秒指定视频任务，单日最高可赚"))
    return RowLookup(state, row=row, pages=1, **kwargs)


class RuleMatchTest(unittest.TestCase):
    def test_watch_ad_title_variants_match(self):
        self.assertEqual(matched_task_key("看广告赚金币"), "watch-ad")
        self.assertEqual(matched_task_key("看广告赚金币 最高20000"),
                         "watch-ad")
        self.assertEqual(matched_task_key("看广告赚金币￥最高20000"),
                         "watch-ad")

    def test_watch_ad_title_tolerates_ocr_confusable_last_char(self):
        # 201 实测：真机 OCR 把「币」读成「市」（看广告赚金市），
        # 严格「金币」规则会漏配入口导致 unavailable
        self.assertEqual(matched_task_key("看广告赚金市"), "watch-ad")
        self.assertEqual(matched_task_key("看广告赚金市 最高20000"),
                         "watch-ad")

    def test_other_rows_not_watch_ad(self):
        self.assertEqual(matched_task_key("新人签到领金币"), "signin")
        self.assertEqual(matched_task_key("预约领金币"), "reserve")
        self.assertEqual(matched_task_key("连续刷指定视频赚金币"), "")
        self.assertEqual(matched_task_key("逛街赚钱"), "")
        self.assertEqual(matched_task_key(""), "")


class RowParseTest(unittest.TestCase):
    def _rows(self, lines):
        return [row for row in rows_from_ocr(lines, WINDOW)
                if row.key == "watch-ad"]

    def test_pending_row_pairs_button_with_two_line_desc(self):
        # 201/202 实测：两行描述行，按钮中心比标题中心低约 59px
        rows = self._rows(ad_lines())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.title, "看广告赚金币")
        self.assertEqual(row.button_text, "去观看")
        self.assertEqual(row.description, "看20秒指定视频任务，单日最高可赚")
        self.assertEqual(row.button_bounds, (867, 1572, 988, 1614))
        self.assertEqual(ad_row_state(row), "pending")

    def test_done_row_by_countdown_button(self):
        rows = self._rows(done_ad_lines())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.button_text, "14:28")
        self.assertEqual(row.description, "20分钟看一次广告，最高20000金币")
        self.assertEqual(ad_row_state(row), "done")

    def test_done_row_by_description_when_button_unreadable(self):
        rows = self._rows(done_ad_lines(with_button=False))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")
        self.assertEqual(ad_row_state(rows[0]), "done")

    def test_countdown_on_other_screen_height(self):
        # 202（1080×2310）：标题中心 1512.5，按钮中心 1571（差 58.5）
        lines = [
            OcrLine("看广告赚金币", (175, 1490, 447, 1535)),
            OcrLine("去观看", (867, 1550, 988, 1592)),
            OcrLine("看20秒指定视频任务，单日最高可赚",
                    (173, 1563, 770, 1600)),
        ]
        rows = [row for row in rows_from_ocr(lines, (1080, 2310))
                if row.key == "watch-ad"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去观看")
        self.assertEqual(ad_row_state(rows[0]), "pending")

    def test_missing_button_and_pending_desc_is_unknown(self):
        rows = self._rows(ad_lines(with_button=False))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")
        self.assertEqual(ad_row_state(rows[0]), "unknown")

    def test_unsupported_button(self):
        rows = self._rows(ad_lines(button="立即签到"))
        self.assertEqual(ad_row_state(rows[0]), "unsupported")

    def test_done_text_button(self):
        rows = self._rows(done_ad_lines(button="已完成"))
        self.assertEqual(ad_row_state(rows[0]), "done")

    def test_other_rows_not_paired_with_ad_button(self):
        # 签到行的按钮（同屏上方）不能配给看广告行
        lines = ad_lines(with_button=False)
        lines.append(OcrLine("去签到", (867, 851, 989, 894)))
        lines.append(OcrLine("新人签到领金币", (175, 822, 489, 862)))
        rows = self._rows(lines)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")

    def test_left_icon_text_not_taken_as_description(self):
        # 201 实测：行左侧有「AD」图标文字（y 在标题下方、x 在最左），
        # 不排除会被当成描述
        lines = ad_lines()
        lines.append(OcrLine("AD", (68, 1576, 116, 1611)))
        rows = self._rows(lines)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].description, "看20秒指定视频任务，单日最高可赚")
        self.assertEqual(ad_row_state(rows[0]), "pending")


class AdPageTest(unittest.TestCase):
    def test_ad_page_detected(self):
        screen = make_screen("", AD_ACTIVITY)
        self.assertTrue(is_ad_page(screen))
        match = AdModule().detect(screen)
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.AD)

    def test_live_ad_page_detected(self):
        # 202 实测：直播形式广告在 LivePlayActivity
        screen = make_screen("", "com.ss.android.ugc.aweme.live."
                                   "LivePlayActivity")
        self.assertTrue(is_ad_page(screen))
        match = AdModule().detect(screen)
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.AD)

    def test_panel_is_not_ad_page(self):
        screen = make_screen(panel_xml())
        self.assertFalse(is_ad_page(screen))
        self.assertIsNone(AdModule().detect(screen))

    def test_other_package_not_ad_page(self):
        screen = make_screen("", AD_ACTIVITY, pkg="com.other")
        self.assertFalse(is_ad_page(screen))

    def test_leave_step_taps_retention_exit_instead_of_back(self):
        # 202 实测：挽留弹窗压着广告页时返回键无效，先点「坚持退出」
        device = AdDevice()
        device.tap = lambda x, y: (device.taps.append((x, y)),
                                   setattr(device, "activity",
                                           config.HOME_ACTIVITY))
        nav = _ScreenNav(device=device)
        nav.device = device
        nav.overlays = None
        original_init = AdView.__init__

        def patched_init(self, device_, nav_, overlays=None):
            original_init(self, device_, nav_, overlays)
            self._engine = FakeEngine(RETENTION_LINES)
            self._engine_loaded = True

        AdView.__init__ = patched_init
        try:
            self.assertTrue(AdModule().leave_step(nav))
        finally:
            AdView.__init__ = original_init
        self.assertEqual(device.taps, [(540, 1424)])
        self.assertEqual(device.backs, 0)

    def test_leave_step_falls_back_to_back_without_retention(self):
        device = AdDevice()
        device.tap = lambda x, y: device.taps.append((x, y))
        nav = _ScreenNav(device=device)
        nav.device = device
        nav.overlays = None
        original_init = AdView.__init__

        def patched_init(self, device_, nav_, overlays=None):
            original_init(self, device_, nav_, overlays)
            self._engine = FakeEngine([OcrLine("立即下载",
                                              (465, 1712, 616, 1766))])
            self._engine_loaded = True

        AdView.__init__ = patched_init
        try:
            self.assertTrue(AdModule().leave_step(nav))
        finally:
            AdView.__init__ = original_init
        self.assertEqual(device.taps, [])
        self.assertEqual(device.backs, 1)


class _ScreenNav:
    def __init__(self, screen=None, device=None):
        self.screen = screen
        self.device = device

    def snapshot(self):
        if self.device is not None:
            return Screen(self.device.pkg, self.device.activity,
                          self.device.xml, parse_nodes(self.device.xml))
        return self.screen


class FakeEngine:
    def __init__(self, lines):
        self.lines = lines if isinstance(lines, list) else list(lines)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        if self.lines and isinstance(self.lines[0], list):
            return list(self.lines.pop(0))
        return list(self.lines)


class AdDevice:
    """广告页假设备：只用于 AdView 的定位/点击测试。"""

    def __init__(self, xml="", activity=AD_ACTIVITY,
                 pkg=config.APP_PACKAGE, size=WINDOW):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.size = size
        self.taps = []
        self.backs = 0

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def screenshot(self):
        return Image.new("RGB", self.size)

    def window_size(self):
        return self.size

    def tap(self, x, y):
        self.taps.append((x, y))

    def click_bounds(self, bounds):
        x1, y1, x2, y2 = bounds
        self.taps.append(((x1 + x2) // 2, (y1 + y2) // 2))

    def press_back(self):
        self.backs += 1


PILL_201 = OcrLine("领取成功 ×", (800, 165, 1000, 204))
PILL_202 = OcrLine("已领取 ×", (840, 144, 999, 185))
RETENTION_LINES = [
    OcrLine("再看一个视频额外获得", (278, 895, 802, 944)),
    OcrLine("100", (401, 1004, 641, 1119)),
    OcrLine("金币", (650, 1075, 728, 1119)),
    OcrLine("领取奖励", (445, 1257, 634, 1304)),
    OcrLine("坚持退出", (458, 1404, 622, 1445)),
]


class AdViewTest(unittest.TestCase):
    def _view(self, device, lines=()):
        view = AdView(device, _ScreenNav(device=device))
        if lines:
            view._engine = FakeEngine(lines)
            view._engine_loaded = True
        return view

    def test_end_pill_detected_top_right(self):
        device = AdDevice()
        view = self._view(device, [PILL_201])
        pill = view.end_pill()
        self.assertIsNotNone(pill)
        self.assertEqual(pill.text, "领取成功 ×")

    def test_end_pill_202_variant(self):
        device = AdDevice(size=(1080, 2310))
        view = self._view(device, [PILL_202])
        pill = view.end_pill()
        self.assertIsNotNone(pill)
        self.assertEqual(pill.text, "已领取 ×")

    def test_pill_like_text_elsewhere_ignored(self):
        device = AdDevice()
        view = self._view(device, [
            OcrLine("已领取优惠", (120, 1500, 420, 1540)),
            OcrLine("领取成功", (100, 180, 300, 220)),
        ])
        self.assertIsNone(view.end_pill())

    def test_pill_close_point_at_right_end(self):
        device = AdDevice()
        view = self._view(device, [PILL_201])
        pill = view.end_pill()
        point = view.pill_close_point(pill, [pill])
        # × 在胶囊右端内侧：x 接近行尾（1000 - 0.35*39 ≈ 986）
        self.assertGreater(point[0], 960)
        self.assertLessEqual(point[0], 1000)
        self.assertEqual(point[1], 184)
        view.tap_pill_close(pill, [pill])
        self.assertEqual(device.taps, [point])

    def test_pill_close_point_with_separate_x_line(self):
        device = AdDevice()
        pill = OcrLine("领取成功", (800, 165, 950, 204))
        x_line = OcrLine("×", (960, 168, 996, 200))
        view = self._view(device, [pill, x_line])
        self.assertEqual(view.pill_close_point(pill, [pill, x_line]),
                         (978, 184))

    def test_pill_close_point_when_x_missing_from_ocr(self):
        # 201 实测：OCR 只读到「领取成功」(801,166,948,203)，× 被漏掉，
        # × 在文字右侧约 0.85 个行高处（实际 × 中心 (980,183)）
        device = AdDevice()
        pill = OcrLine("领取成功", (801, 166, 948, 203))
        view = self._view(device, [pill])
        self.assertEqual(view.pill_close_point(pill, [pill]), (979, 184))

    def test_retention_exit_exact_match(self):
        device = AdDevice()
        view = self._view(device, RETENTION_LINES)
        line = view.retention_exit_line(RETENTION_LINES)
        self.assertIsNotNone(line)
        self.assertEqual(line.text, "坚持退出")
        self.assertTrue(view.has_retention_hint(RETENTION_LINES))
        self.assertEqual(view.retention_text(RETENTION_LINES),
                         "再看一个视频额外获得")

    def test_retention_exit_does_not_match_long_text(self):
        device = AdDevice()
        lines = [OcrLine("请坚持退出观看", (458, 1404, 622, 1445))]
        view = self._view(device, lines)
        self.assertIsNone(view.retention_exit_line(lines))

    def test_wait_ad_end_ended(self):
        device = AdDevice()
        view = self._view(device, [
            [OcrLine("12秒后可领奖励", (780, 165, 1000, 204))],
            [PILL_201],
        ])
        end = view.wait_ad_end(timeout=5)
        self.assertEqual(end["state"], "ended")
        self.assertEqual(end["text"], "领取成功 ×")
        self.assertIs(end["line"].text, "领取成功 ×")

    def test_wait_ad_end_live_ad_clicks_close_after_countdown(self):
        # 202 实测：直播形式广告（LivePlayActivity）倒计时中不点关闭；
        # 倒计时消失后点无障碍「关闭」→ 切回 ExcitingVideoActivity「已领取 ×」
        xml = node("", bounds="[960,143][1068,251]", clickable=True,
                   desc="关闭", cls="android.widget.Button")
        device = AdDevice(xml=xml, activity=LIVE_ACTIVITY)
        view = self._view(device, [
            [OcrLine("12s X", (889, 146, 999, 184))],
            [OcrLine("美的清洁", (150, 163, 303, 201))],
            [PILL_202],
        ])
        end = view.wait_ad_end(timeout=5)
        self.assertEqual(end["state"], "ended")
        self.assertEqual(end["text"], "已领取 ×")
        self.assertEqual(device.taps, [(1014, 197)])

    def test_wait_ad_end_retention(self):
        device = AdDevice()
        view = self._view(device, [RETENTION_LINES])
        end = view.wait_ad_end(timeout=0)
        self.assertEqual(end["state"], "retention")
        self.assertEqual(end["line"].text, "坚持退出")
        self.assertEqual(end["text"], "再看一个视频额外获得")

    def test_wait_ad_end_timeout(self):
        device = AdDevice()
        view = self._view(device, [
            [OcrLine("06秒后可领奖励", (800, 165, 1000, 204))]])
        end = view.wait_ad_end(timeout=0)
        self.assertEqual(end["state"], "timeout")

    def test_wait_ad_end_panel_activity(self):
        device = AdDevice(activity=config.HOME_ACTIVITY)
        view = self._view(device, [])
        end = view.wait_ad_end(timeout=0)
        self.assertEqual(end["state"], "panel")

    def test_wait_ad_end_left_package(self):
        device = AdDevice(pkg="com.other.app")
        view = self._view(device, [])
        end = view.wait_ad_end(timeout=0)
        self.assertEqual(end["state"], "left")

    def test_wait_ad_end_no_ocr(self):
        device = AdDevice()
        view = AdView(device, _ScreenNav(device=device))
        view._engine = None
        view._engine_loaded = True
        end = view.wait_ad_end(timeout=0)
        self.assertEqual(end["state"], "no_ocr")

    def test_wait_retention_or_panel_retention(self):
        device = AdDevice()
        view = self._view(device, [RETENTION_LINES])
        after = view.wait_retention_or_panel(timeout=0)
        self.assertEqual(after["state"], "retention")
        self.assertEqual(after["line"].text, "坚持退出")

    def test_wait_retention_or_panel_panel(self):
        device = AdDevice(activity=config.HOME_ACTIVITY)
        view = self._view(device, [])
        after = view.wait_retention_or_panel(timeout=0)
        self.assertEqual(after["state"], "panel")

    def test_wait_retention_or_panel_timeout(self):
        device = AdDevice()
        view = self._view(device, [
            [OcrLine("立即下载", (465, 1712, 616, 1766))]])
        after = view.wait_retention_or_panel(timeout=0)
        self.assertEqual(after["state"], "timeout")

    def test_tap_retention_exit_clicks_center(self):
        device = AdDevice()
        view = self._view(device, [RETENTION_LINES])
        line = view.retention_exit_line(RETENTION_LINES)
        view.tap_retention_exit(line)
        self.assertEqual(device.taps, [(540, 1424)])

    def test_retention_amount_from_ocr(self):
        device = AdDevice()
        view = self._view(device, RETENTION_LINES)
        self.assertEqual(view.retention_amount(lines=RETENTION_LINES),
                         (100, "ocr"))

    def test_retention_amount_202_ocr(self):
        device = AdDevice(size=(1080, 2310))
        lines = [
            OcrLine("再看一个视频额外获得", (278, 880, 801, 928)),
            OcrLine("1018", (367, 993, 683, 1105)),
            OcrLine("金币", (692, 1061, 769, 1105)),
            OcrLine("领取奖励", (446, 1243, 633, 1287)),
            OcrLine("坚持退出", (458, 1390, 623, 1431)),
        ]
        view = self._view(device, lines)
        self.assertEqual(view.retention_amount(lines=lines), (1018, "ocr"))

    def test_retention_amount_prefers_a11y(self):
        # 202 实测：无障碍树里「再看一个视频额外获得」下方有 '+' 与 '1018'
        xml = "".join([
            node("", bounds="[120,864][960,948]",
                 desc="再看一个视频额外获得", cls="android.view.ViewGroup"),
            node("", bounds="[314,1038][359,1116]", desc="+",
                 cls="android.view.ViewGroup"),
            node("", bounds="[359,981][683,1116]", desc="1018",
                 cls="android.view.ViewGroup"),
            node("", bounds="[456,1386][624,1435]", desc="坚持退出",
                 cls="android.view.ViewGroup"),
        ])
        device = AdDevice(xml=xml)
        view = self._view(device, RETENTION_LINES)
        self.assertEqual(view.retention_amount(), (1018, "a11y"))

    def test_retention_amount_missing(self):
        device = AdDevice()
        lines = [OcrLine("再看一个视频额外获得", (278, 895, 802, 944)),
                 OcrLine("坚持退出", (458, 1404, 622, 1445))]
        view = self._view(device, lines)
        self.assertEqual(view.retention_amount(lines=lines), (None, ""))

    def test_retention_reward_line_exact(self):
        device = AdDevice()
        view = self._view(device, RETENTION_LINES)
        self.assertEqual(view.retention_reward_line(RETENTION_LINES).text,
                         "领取奖励")
        lines = [OcrLine("点击领取奖励", (445, 1257, 634, 1304))]
        self.assertIsNone(view.retention_reward_line(lines))

    def test_retention_continue_line(self):
        device = AdDevice()
        lines = [OcrLine("继续观看", (447, 1228, 632, 1277)),
                 OcrLine("坚持退出", (461, 1366, 619, 1407))]
        view = self._view(device, lines)
        self.assertEqual(view.retention_continue_line(lines).text, "继续观看")
        self.assertEqual(
            view.retention_continue_line(
                [OcrLine("继续互动", (450, 1228, 630, 1277))]).text,
            "继续互动")

    def test_wait_ad_end_taps_mid_ad_continue(self):
        device = AdDevice()
        view = self._view(device, [
            [OcrLine("继续观看", (447, 1228, 632, 1277))],
            [PILL_201],
        ])
        end = view.wait_ad_end(timeout=5)
        self.assertEqual(end["state"], "ended")
        self.assertEqual(device.taps, [(539, 1252)])

    def test_wait_retention_dialog_reads_amount_and_buttons(self):
        device = AdDevice()
        view = self._view(device, [RETENTION_LINES])
        dialog = view.wait_retention_dialog(timeout=0)
        self.assertEqual(dialog["state"], "dialog")
        self.assertEqual(dialog["amount"], 100)
        self.assertEqual(dialog["amount_source"], "ocr")
        self.assertEqual(dialog["exit_line"].text, "坚持退出")
        self.assertEqual(dialog["reward_line"].text, "领取奖励")
        self.assertEqual(dialog["text"], "再看一个视频额外获得")

    def test_wait_retention_dialog_timeout_without_dialog(self):
        device = AdDevice()
        view = self._view(device, [OcrLine("立即下载",
                                          (465, 1712, 616, 1766))])
        dialog = view.wait_retention_dialog(timeout=0)
        self.assertEqual(dialog["state"], "timeout")
        self.assertIsNone(dialog["exit_line"])

    def test_wait_retention_dialog_returns_unreadable_amount(self):
        device = AdDevice()
        lines = [OcrLine("再看一个视频额外获得", (278, 895, 802, 944)),
                 OcrLine("领取奖励", (445, 1257, 634, 1304)),
                 OcrLine("坚持退出", (458, 1404, 622, 1445))]
        view = self._view(device, lines)
        dialog = view.wait_retention_dialog(timeout=5)
        self.assertEqual(dialog["state"], "dialog")
        self.assertIsNone(dialog["amount"])
        self.assertEqual(dialog["exit_line"].text, "坚持退出")

    def test_wait_next_ad_waits_for_dialog_and_pill_gone(self):
        device = AdDevice()
        view = self._view(device, [
            [PILL_201, *RETENTION_LINES],
            [OcrLine("20秒后可领奖励", (780, 165, 1000, 204))],
        ])
        self.assertTrue(view.wait_next_ad(timeout=5))

    def test_wait_retention_gone(self):
        device = AdDevice()
        view = self._view(device, [
            RETENTION_LINES,
            [OcrLine("内容加载中", (400, 1000, 680, 1050))],
        ])
        self.assertTrue(view.wait_retention_gone(timeout=5))

    # ---------- 奖励弹窗 ----------
    def test_reward_popup_detected(self):
        device = AdDevice(xml=popup_window_xml(),
                          activity=config.HOME_ACTIVITY)
        lines = [
            OcrLine("恭喜累计获得奖励", (317, 953, 760, 1002)),
            OcrLine("100", (422, 1105, 660, 1225)),
            OcrLine("金币", (668, 1171, 743, 1211)),
            OcrLine("评价并收下金币", (397, 1365, 682, 1404)),
        ]
        view = self._view(device, lines)
        popup = view.reward_popup()
        self.assertIsNotNone(popup)
        self.assertEqual(popup["text"], "恭喜累计获得奖励")
        self.assertEqual(popup["title_line"].text, "恭喜累计获得奖励")

    def test_reward_popup_absent(self):
        device = AdDevice(activity=config.HOME_ACTIVITY)
        view = self._view(device, [
            OcrLine("赚钱任务", (136, 155, 328, 203))])
        self.assertIsNone(view.reward_popup())

    def test_popup_close_point_prefers_small_square_imageview(self):
        # 201 实测：弹窗窗口里 X 是 [799,836][872,908] 的小方 ImageView
        xml = popup_window_xml()
        screen = make_screen(xml, config.HOME_ACTIVITY)
        device = AdDevice(xml=xml, activity=config.HOME_ACTIVITY)
        view = self._view(device)
        popup = {"title_line": OcrLine("恭喜累计获得奖励",
                                       (317, 953, 760, 1002))}
        self.assertEqual(view.popup_close_point(screen, popup), (835, 872))

    def test_popup_close_point_ignores_background_imageview(self):
        # 201 实测：无障碍 dump 有时抓到背后的首页窗口（右上角有
        # [919,911][1057,1049] 等小方 ImageView），不在推算点附近的不采用
        xml = node("", bounds="[919,911][1057,1049]",
                   cls="android.widget.ImageView")
        screen = make_screen(xml, config.HOME_ACTIVITY)
        view = self._view(AdDevice(xml=xml, activity=config.HOME_ACTIVITY))
        popup = {"title_line": OcrLine("恭喜累计获得奖励",
                                       (317, 953, 760, 1002))}
        self.assertEqual(view.popup_close_point(screen, popup),
                         (760 + int(1080 * 0.07),
                          int(953 - 2340 * 0.035)))

    def test_popup_close_point_fallback_from_title_line(self):
        screen = make_screen("", config.HOME_ACTIVITY)
        device = AdDevice(activity=config.HOME_ACTIVITY)
        view = self._view(device)
        popup = {"title_line": OcrLine("恭喜累计获得奖励",
                                       (317, 953, 760, 1002))}
        point = view.popup_close_point(screen, popup)
        self.assertEqual(point, (760 + int(1080 * 0.07),
                                 int(953 - 2340 * 0.035)))

    def test_dismiss_reward_popup_taps_x(self):
        xml = popup_window_xml()
        device = AdDevice(xml=xml, activity=config.HOME_ACTIVITY)
        view = self._view(device, [
            OcrLine("恭喜累计获得奖励", (317, 953, 760, 1002)),
            OcrLine("评价并收下金币", (397, 1365, 682, 1404)),
        ])
        self.assertTrue(view.dismiss_reward_popup(timeout=0))
        self.assertEqual(device.taps, [(835, 872)])

    def test_dismiss_reward_popup_absent_returns_false(self):
        device = AdDevice(activity=config.HOME_ACTIVITY)
        view = self._view(device, [OcrLine("赚钱任务", (136, 155, 328, 203))])
        self.assertFalse(view.dismiss_reward_popup(timeout=0))
        self.assertEqual(device.taps, [])

    def test_leave_to_panel_taps_retention_exit(self):
        device = AdDevice()
        view = self._view(device, [RETENTION_LINES])
        # 点「坚持退出」后广告页关闭，回到 SplashActivity
        device.tap = lambda x, y: (device.taps.append((x, y)),
                                   setattr(device, "activity",
                                           config.HOME_ACTIVITY))
        self.assertTrue(view.leave_to_panel(timeout=0))
        self.assertEqual(device.taps, [(540, 1424)])

    def test_leave_to_panel_presses_back_without_retention(self):
        device = AdDevice()
        view = self._view(device, [OcrLine("立即下载",
                                          (465, 1712, 616, 1766))])
        device.press_back = lambda: (setattr(device, "backs",
                                             device.backs + 1),
                                     setattr(device, "activity",
                                             config.HOME_ACTIVITY))
        self.assertTrue(view.leave_to_panel(timeout=0))
        self.assertEqual(device.backs, 1)

    def test_leave_to_panel_already_home(self):
        device = AdDevice(activity=config.HOME_ACTIVITY)
        view = self._view(device, [])
        self.assertTrue(view.leave_to_panel(timeout=0))
        self.assertEqual(device.taps, [])
        self.assertEqual(device.backs, 0)


# ---------- 任务流程假对象 ----------
class FakeEarnView:
    def __init__(self, lookups, visible=True, ensure_ok=True):
        self.lookups = list(lookups)
        self.visible = visible
        self.ensure_ok = ensure_ok
        self.clicked = []
        self.ensured = 0
        self.scrolled_top = 0

    def is_visible(self, screen=None):
        return self.visible

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        return self.ensure_ok

    def scroll_to_top(self, times=None):
        self.scrolled_top += 1
        return True

    def locate_row(self, task_key, state_fn, max_swipes=None, interval=None):
        if len(self.lookups) > 1:
            return self.lookups.pop(0)
        return self.lookups[0]

    def click_row(self, row):
        self.clicked.append(row)

    def find_row(self, task_key, screen=None):
        if not self.lookups:
            return None
        return self.lookups[0].row


class FakeAdView:
    def __init__(self, visible=True, end=None, after=None, panel=True,
                 popup=False, panel_after_exit=True, dialog=None,
                 next_ad=True):
        self.visible = visible
        self.end = end or {"state": "ended", "text": "领取成功 ×",
                           "line": PILL_201, "lines": [PILL_201]}
        self.after = after or {"state": "retention",
                               "text": "再看一个视频额外获得",
                               "line": RETENTION_LINES[4]}
        self.panel = panel
        self.popup = popup
        self.panel_after_exit = panel_after_exit
        if dialog is None:
            dialog = {"state": "dialog", "amount": 100,
                      "amount_source": "ocr",
                      "text": "再看一个视频额外获得",
                      "exit_line": RETENTION_LINES[4],
                      "reward_line": RETENTION_LINES[3],
                      "lines": RETENTION_LINES}
        self.dialog = dialog
        self.next_ad = next_ad
        self.calls = []
        self.tapped_pills = []
        self.tapped_exits = []
        self.tapped_rewards = []
        self.leave_calls = 0

    def wait_visible(self, timeout=None):
        self.calls.append("wait_visible")
        return self.visible

    def wait_ad_end(self, timeout=None, progress=None):
        self.calls.append("wait_ad_end")
        return self.end

    def tap_pill_close(self, pill, lines=None):
        self.calls.append("tap_pill_close")
        self.tapped_pills.append(pill)
        return (986, 184)

    def wait_retention_or_panel(self, timeout=None):
        self.calls.append("wait_retention_or_panel")
        return self.after

    def wait_retention_dialog(self, timeout=None):
        self.calls.append("wait_retention_dialog")
        dialog = self.dialog
        if isinstance(dialog, list):
            dialog = dialog.pop(0) if len(dialog) > 1 else dialog[0]
        return dialog

    def tap_retention_exit(self, line):
        self.calls.append("tap_retention_exit")
        self.tapped_exits.append(line)
        return line.center

    def tap_retention_reward(self, line):
        self.calls.append("tap_retention_reward")
        self.tapped_rewards.append(line)
        return line.center

    def wait_next_ad(self, timeout=None):
        self.calls.append("wait_next_ad")
        return self.next_ad

    def wait_panel(self, timeout=None):
        self.calls.append("wait_panel")
        return self.panel_after_exit

    def dismiss_reward_popup(self, timeout=None):
        self.calls.append("dismiss_reward_popup")
        return self.popup

    def leave_to_panel(self, timeout=None):
        self.leave_calls += 1
        return True


class FakeDevice:
    def __init__(self):
        self.taps = []
        self.backs = 0

    def tap(self, x, y):
        self.taps.append((x, y))

    def click_bounds(self, bounds):
        x1, y1, x2, y2 = bounds
        self.taps.append(((x1 + x2) // 2, (y1 + y2) // 2))

    def press_back(self):
        self.backs += 1


class FakeNav:
    def __init__(self, earn_view, ad_view=None, screen=None):
        self.views = {ModuleId.EARN: earn_view, ModuleId.AD: ad_view}
        self.screen = screen or make_screen(panel_xml())
        self.ensured = 0

    def view(self, module_id):
        return self.views.get(module_id)

    def snapshot(self):
        return self.screen

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensured += 1
        return True

    def identify_screen(self, screen):
        return ModuleMatch(ModuleId.EARN)


class FakeCtx:
    def __init__(self, earn_view, ad_view=None, screen=None):
        self.device = FakeDevice()
        self.nav = FakeNav(earn_view, ad_view, screen)
        self.app = DOUYIN
        self.center = None
        self.progress_labels = []

    def progress(self, label=""):
        self.progress_labels.append(label)


DONE_LOOKUP = dict(title="看广告赚金币", button="14:28",
                   desc="20分钟看一次广告，最高20000金币")
PENDING_LOOKUP = dict()


class WatchAdTaskTest(unittest.TestCase):
    def _ctx(self, lookups, ad=None, **ad_kwargs):
        earn_view = FakeEarnView(lookups)
        if ad is None:
            ad = FakeAdView(**ad_kwargs)
        ctx = FakeCtx(earn_view, ad)
        return ctx, earn_view, ad

    def test_pending_success(self):
        ctx, earn_view, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            popup=True)
        result = WatchAdTask().run(ctx)
        self.assertIsInstance(result, TaskResult)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["state"], "watched")
        self.assertEqual(result.evidence["pills"], ["领取成功 ×"])
        self.assertEqual(result.evidence["rounds"], 1)
        self.assertEqual(result.evidence["retentions"], [{
            "round": 1, "amount": 100, "source": "ocr",
            "text": "再看一个视频额外获得"}])
        self.assertEqual(result.evidence["reward_popup"],
                         config.AD_REWARD_POPUP_TITLE)
        self.assertEqual(result.evidence["verify_state"], "done")
        self.assertEqual(result.evidence["verify_button"], "14:28")
        # 点击目标是面板行的右侧「去观看」按钮
        self.assertEqual(len(earn_view.clicked), 1)
        self.assertEqual(earn_view.clicked[0].button_bounds,
                         (867, 1572, 988, 1614))
        self.assertEqual(ad.tapped_pills, [PILL_201])
        self.assertEqual(len(ad.tapped_exits), 1)
        self.assertEqual(ad.calls, [
            "wait_visible", "wait_ad_end", "tap_pill_close",
            "wait_retention_or_panel", "wait_retention_dialog",
            "tap_retention_exit", "wait_panel", "dismiss_reward_popup"])

    def test_success_without_reward_popup(self):
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertNotIn("reward_popup", result.evidence)

    def test_direct_retention_after_ad_end(self):
        # 广告结束直接弹挽留弹窗：不点胶囊，直接点「坚持退出」
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            end={"state": "retention", "text": "再看一个视频额外获得",
                 "line": RETENTION_LINES[4]})
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ad.tapped_pills, [])
        self.assertEqual(len(ad.tapped_exits), 1)
        self.assertNotIn("wait_retention_or_panel", ad.calls)

    def test_ad_auto_closed_to_panel(self):
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            end={"state": "panel", "text": "", "line": None})
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ad.tapped_pills, [])
        self.assertEqual(ad.tapped_exits, [])

    def test_high_amount_watches_another_ad_then_exits(self):
        dialog_high = {"state": "dialog", "amount": 1018,
                       "amount_source": "a11y",
                       "text": "再看一个视频额外获得",
                       "exit_line": RETENTION_LINES[4],
                       "reward_line": RETENTION_LINES[3],
                       "lines": RETENTION_LINES}
        dialog_low = {"state": "dialog", "amount": 100,
                      "amount_source": "ocr",
                      "text": "再看一个视频额外获得",
                      "exit_line": RETENTION_LINES[4],
                      "reward_line": RETENTION_LINES[3],
                      "lines": RETENTION_LINES}
        ctx, earn_view, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            dialog=[dialog_high, dialog_low])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["rounds"], 2)
        self.assertEqual([r["amount"] for r in result.evidence["retentions"]],
                         [1018, 100])
        self.assertEqual(len(ad.tapped_rewards), 1)
        self.assertEqual(ad.tapped_rewards[0].text, "领取奖励")
        self.assertEqual(len(ad.tapped_exits), 1)
        self.assertIn("wait_next_ad", ad.calls)
        # 面板只点过一次「去观看」
        self.assertEqual(len(earn_view.clicked), 1)

    def test_high_amount_at_max_rounds_exits(self):
        dialog_high = {"state": "dialog", "amount": 1018,
                       "amount_source": "a11y",
                       "text": "再看一个视频额外获得",
                       "exit_line": RETENTION_LINES[4],
                       "reward_line": RETENTION_LINES[3],
                       "lines": RETENTION_LINES}
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            dialog=dialog_high)
        result = WatchAdTask(max_rounds=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["rounds"], 1)
        self.assertEqual(ad.tapped_rewards, [])
        self.assertEqual(len(ad.tapped_exits), 1)

    def test_amount_equal_threshold_exits(self):
        dialog = {"state": "dialog", "amount": 500, "amount_source": "ocr",
                  "text": "再看一个视频额外获得",
                  "exit_line": RETENTION_LINES[4],
                  "reward_line": RETENTION_LINES[3],
                  "lines": RETENTION_LINES}
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            dialog=dialog)
        result = WatchAdTask(retention_threshold=500).run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ad.tapped_rewards, [])
        self.assertEqual(len(ad.tapped_exits), 1)

    def test_amount_unreadable_exits(self):
        dialog = {"state": "dialog", "amount": None, "amount_source": "",
                  "text": "再看一个视频额外获得",
                  "exit_line": RETENTION_LINES[4],
                  "reward_line": RETENTION_LINES[3],
                  "lines": RETENTION_LINES}
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            dialog=dialog)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ad.tapped_rewards, [])
        self.assertEqual(len(ad.tapped_exits), 1)

    def test_high_amount_without_reward_button_exits(self):
        dialog = {"state": "dialog", "amount": 1018, "amount_source": "ocr",
                  "text": "再看一个视频额外获得",
                  "exit_line": RETENTION_LINES[4], "reward_line": None,
                  "lines": RETENTION_LINES}
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            dialog=dialog)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ad.tapped_rewards, [])
        self.assertEqual(len(ad.tapped_exits), 1)

    def test_retention_missing_buttons_is_blocked(self):
        dialog = {"state": "timeout", "amount": None, "amount_source": "",
                  "text": "", "exit_line": None, "reward_line": None,
                  "lines": []}
        ctx, _, ad = self._ctx(
            [row_lookup("pending")], dialog=dialog)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "retention_missing")
        self.assertEqual(ad.tapped_exits, [])

    def test_exit_missing_with_reward_only_is_blocked(self):
        dialog = {"state": "dialog", "amount": 100, "amount_source": "ocr",
                  "text": "再看一个视频额外获得",
                  "exit_line": None,
                  "reward_line": RETENTION_LINES[3],
                  "lines": RETENTION_LINES}
        ctx, _, ad = self._ctx(
            [row_lookup("pending")], dialog=dialog)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "exit_missing")
        self.assertEqual(ad.tapped_rewards, [])

    def test_next_ad_timeout_is_blocked(self):
        dialog = {"state": "dialog", "amount": 1018, "amount_source": "ocr",
                  "text": "再看一个视频额外获得",
                  "exit_line": RETENTION_LINES[4],
                  "reward_line": RETENTION_LINES[3],
                  "lines": RETENTION_LINES}
        ctx, _, ad = self._ctx(
            [row_lookup("pending")], dialog=dialog, next_ad=False)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "next_ad_timeout")
        self.assertEqual(result.evidence["amount"], 1018)
        self.assertEqual(len(ad.tapped_rewards), 1)

    def test_retention_dialog_no_ocr_is_env_failure(self):
        dialog = {"state": "no_ocr", "amount": None, "amount_source": "",
                  "text": "", "exit_line": None, "reward_line": None,
                  "lines": []}
        ctx, _, _ = self._ctx(
            [row_lookup("pending")], dialog=dialog)
        with self.assertRaises(TaskFailedError) as cm:
            WatchAdTask().run(ctx)
        self.assertEqual(cm.exception.code, "failed.env")

    def test_already_done_by_countdown(self):
        ctx, earn_view, ad = self._ctx([row_lookup("done", **DONE_LOOKUP)])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.evidence["button"], "14:28")
        self.assertEqual(earn_view.clicked, [])
        self.assertEqual(ad.calls, [])

    def test_already_done_by_description(self):
        ctx, earn_view, _ = self._ctx([row_lookup(
            "done", row=ad_row(button="",
                               desc="20分钟看一次广告，最高20000金币"))])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(earn_view.clicked, [])

    def test_entry_missing_raises_unavailable(self):
        ctx, _, _ = self._ctx([RowLookup("not_found", pages=5,
                                         reached_bottom=True)])
        with self.assertRaises(TaskUnavailableError) as cm:
            WatchAdTask().run(ctx)
        self.assertEqual(cm.exception.code, "unavailable.entry_missing")
        self.assertIn("pages", cm.exception.evidence)

    def test_missing_ocr_is_env_failure(self):
        ctx, _, _ = self._ctx([RowLookup("no_ocr", pages=1)])
        with self.assertRaises(TaskFailedError) as cm:
            WatchAdTask().run(ctx)
        self.assertEqual(cm.exception.code, "failed.env")

    def test_unknown_row_is_blocked(self):
        ctx, earn_view, _ = self._ctx([
            row_lookup("unknown", row=ad_row(button="", desc=""))])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(earn_view.clicked, [])

    def test_unsupported_button_fails_without_click(self):
        ctx, earn_view, _ = self._ctx([
            row_lookup("unsupported", row=ad_row(button="立即签到"))])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertEqual(earn_view.clicked, [])

    def test_left_panel_is_blocked(self):
        ctx, _, _ = self._ctx([RowLookup("left", pages=1)])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)

    def test_no_view_is_blocked(self):
        ctx = FakeCtx(None, None)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_view")

    def test_no_ad_view_is_blocked(self):
        ctx, earn_view, _ = self._ctx([row_lookup("pending")])
        ctx.nav.views[ModuleId.AD] = None
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_ad_view")
        self.assertEqual(earn_view.clicked, [])

    def test_start_returns_false_when_panel_not_opened(self):
        earn_view = FakeEarnView([row_lookup("pending")],
                                 visible=False, ensure_ok=False)
        ctx = FakeCtx(earn_view, FakeAdView())
        task = WatchAdTask()
        self.assertFalse(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "open_failed")

    def test_ad_page_not_opened_is_blocked(self):
        ctx, earn_view, _ = self._ctx([row_lookup("pending")], visible=False)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "page_not_opened")
        self.assertEqual(len(earn_view.clicked), 1)

    def test_ad_timeout_is_blocked(self):
        ctx, _, _ = self._ctx(
            [row_lookup("pending")],
            end={"state": "timeout", "text": "", "line": None})
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "ad_timeout")

    def test_ad_end_no_ocr_is_env_failure(self):
        ctx, _, _ = self._ctx(
            [row_lookup("pending")],
            end={"state": "no_ocr", "text": "", "line": None})
        with self.assertRaises(TaskFailedError) as cm:
            WatchAdTask().run(ctx)
        self.assertEqual(cm.exception.code, "failed.env")

    def test_ad_left_package_is_blocked(self):
        ctx, _, _ = self._ctx(
            [row_lookup("pending")],
            end={"state": "left", "text": "com.other", "line": None})
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "left")

    def test_close_timeout_is_blocked(self):
        ctx, _, ad = self._ctx(
            [row_lookup("pending")],
            after={"state": "timeout", "text": "", "line": None})
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "close_timeout")
        self.assertEqual(result.evidence["pills"], ["领取成功 ×"])
        self.assertEqual(ad.tapped_exits, [])

    def test_close_returns_to_panel_directly(self):
        ctx, _, ad = self._ctx(
            [row_lookup("pending"), row_lookup("done", **DONE_LOOKUP)],
            after={"state": "panel", "text": "", "line": None})
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ad.tapped_exits, [])
        self.assertNotIn("tap_retention_exit", ad.calls)

    def test_exit_timeout_is_blocked(self):
        ctx, _, _ = self._ctx(
            [row_lookup("pending")], panel_after_exit=False)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "exit_timeout")
        self.assertEqual(result.evidence["retentions"][0]["text"],
                         "再看一个视频额外获得")

    def test_panel_not_returned_is_blocked(self):
        earn_view = FakeEarnView([row_lookup("pending")], ensure_ok=False)
        ad = FakeAdView()
        ctx = FakeCtx(earn_view, ad)
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "panel_not_returned")

    def test_row_still_pending_after_watch_is_unconfirmed_failure(self):
        ctx, earn_view, _ = self._ctx(
            [row_lookup("pending"), row_lookup("pending")])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")
        self.assertEqual(result.evidence["state"], "unconfirmed")
        self.assertEqual(result.evidence["verify_state"], "pending")
        # 只点过一次「去观看」，绝不重投
        self.assertEqual(len(earn_view.clicked), 1)

    def test_row_unknown_after_watch_is_unconfirmed_failure(self):
        ctx, _, _ = self._ctx([
            row_lookup("pending"),
            row_lookup("unknown", row=ad_row(button="", desc=""))])
        result = WatchAdTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")

    def test_is_done_reads_current_panel(self):
        task = WatchAdTask()
        self.assertTrue(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("done", **DONE_LOOKUP)]))))
        self.assertFalse(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("pending")]))))
        self.assertIsNone(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("unknown", row=ad_row(button="", desc=""))]))))

    def test_can_start_requires_foreground_app(self):
        task = WatchAdTask()
        self.assertTrue(task.can_start(FakeCtx(FakeEarnView([]))))
        ctx = FakeCtx(FakeEarnView([]))
        ctx.nav.screen = Screen("com.other", config.HOME_ACTIVITY, "", ())
        self.assertFalse(task.can_start(ctx))

    def test_finish_returns_to_panel_first_screen(self):
        ctx, earn_view, ad = self._ctx([row_lookup("pending")])
        ctx.nav.screen = make_screen("", AD_ACTIVITY)
        WatchAdTask().finish(ctx)
        self.assertEqual(ctx.nav.ensured, 1)
        self.assertGreaterEqual(earn_view.scrolled_top, 1)
        self.assertEqual(ad.leave_calls, 1)
        self.assertIn("dismiss_reward_popup", ad.calls)

    def test_finish_on_panel_does_not_touch_ad_page(self):
        ctx, earn_view, ad = self._ctx([row_lookup("pending")])
        WatchAdTask().finish(ctx)
        self.assertEqual(ad.leave_calls, 0)
        self.assertIn("dismiss_reward_popup", ad.calls)
        self.assertEqual(ctx.nav.ensured, 1)

    def test_start_returns_to_panel_first_screen(self):
        ctx, earn_view, _ = self._ctx([row_lookup("pending")])
        self.assertTrue(WatchAdTask().start(ctx))
        self.assertEqual(earn_view.ensured, 1)

    def test_invalid_params_rejected(self):
        with self.assertRaises(ValueError):
            WatchAdTask(enter_timeout=-1)
        with self.assertRaises(ValueError):
            WatchAdTask(ad_timeout=-1)
        with self.assertRaises(ValueError):
            WatchAdTask(close_timeout=-1)
        with self.assertRaises(ValueError):
            WatchAdTask(popup_timeout=-1)
        with self.assertRaises(ValueError):
            WatchAdTask(retention_threshold=-1)
        with self.assertRaises(ValueError):
            WatchAdTask(max_rounds=0)
        with self.assertRaises(ValueError):
            WatchAdTask(scan_swipes=-1)
        with self.assertRaises(ValueError):
            WatchAdTask(scroll_interval=-1)


class WatchAdDeclarationTest(unittest.TestCase):
    def test_profile_wires_task(self):
        spec = DOUYIN.task_spec("watch-ad")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "看广告赚金币")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.max_recoveries, 0)
        self.assertIn("watch-ad", DOUYIN.task_declarations)
        self.assertEqual(spec.param_names(),
                         DOUYIN.task_declarations["watch-ad"].param_names)

    def test_cli_params_mapped(self):
        from coinpilot.apps.douyin.cli import TASK_PARAM_CLI

        self.assertEqual(set(TASK_PARAM_CLI), set(DOUYIN.tasks))
        self.assertEqual(set(TASK_PARAM_CLI["watch-ad"]),
                         set(DOUYIN.tasks["watch-ad"].param_names()) - {
                             "scroll_interval"})

    def test_aliases_resolve(self):
        from coinpilot.tasks.registry import resolve_task_key

        self.assertEqual(resolve_task_key("看广告赚金币", DOUYIN.tasks),
                         "watch-ad")
        self.assertEqual(resolve_task_key("看广告", DOUYIN.tasks),
                         "watch-ad")
        self.assertEqual(resolve_task_key("watch-ad", DOUYIN.tasks),
                         "watch-ad")

    def test_ad_activity_is_landing_hint(self):
        self.assertIn(config.AD_PAGE_ACTIVITY_HINT,
                      config.LANDING_ACTIVITY_HINTS)
        self.assertIn("ExcitingVideoActivity",
                      config.LANDING_ACTIVITY_HINTS)

    def test_module_constant_matches_ad_module(self):
        self.assertEqual(ModuleId.AD.value, "ad")
        self.assertIs(ad_module.AdModule.id, ModuleId.AD)


if __name__ == "__main__":
    unittest.main()
