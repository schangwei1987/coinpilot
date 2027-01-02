# -*- coding: utf-8 -*-
"""抖音极速版骨架与「新人签到领金币」：识别、行聚合、状态分类与任务流程。"""
import unittest

from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.douyin import spec as config
from coinpilot.apps.douyin.modules import earn, home
from coinpilot.apps.douyin.modules.earn import (EarnRow, RowLookup,
                                                rows_from_ocr,
                                                signin_row_state)
from coinpilot.apps.douyin.modules.ids import ModuleId
from coinpilot.apps.douyin.overlays import ad_skip_bounds, detect_overlays
from coinpilot.apps.douyin.task_matching import matched_task_key
from coinpilot.apps.douyin.tasks.signin import SigninTask
from coinpilot.modules.base import ModuleMatch
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskResult, TaskStatus,
                                  TaskUnavailableError)

WINDOW = (1080, 2340)


def node(text="", bounds="[0,0][10,10]", clickable=False, rid="",
         desc="", cls="android.widget.TextView") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.HOME_ACTIVITY) -> Screen:
    return Screen(config.APP_PACKAGE, activity, xml, parse_nodes(xml))


def home_xml(panel: bool = False) -> str:
    """43.1 / 201 首页实测结构：底部导航 + 顶部 tab（面板打开时二者仍在）。"""
    parts = [
        node("首页", bounds="[57,2233][159,2301]", desc="首页，按钮"),
        node("朋友", bounds="[273,2233][375,2301]", desc="朋友，按钮"),
        node("消息", bounds="[705,2233][807,2301]", desc="消息，按钮"),
        node("我", bounds="[946,2233][997,2301]", desc="我，按钮"),
        node("推荐", bounds="[681,171][777,236]",
             desc="推荐，已选中，按钮"),
        # 右下「开宝箱」浮标：可点击、无文案
        node("", bounds="[427,2160][652,2340]", clickable=True, rid="kfi",
             cls="android.widget.FrameLayout"),
        # 全屏播放器
        node("", bounds="[0,0][1080,2193]", clickable=True, rid="g_p",
             desc="播放视频，按钮"),
    ]
    if panel:
        parts.append(node("", bounds="[0,0][1080,2340]", clickable=True,
                          rid="root_view",
                          cls="android.widget.FrameLayout"))
        parts.append(node("", bounds="[173,881][648,933]",
                          desc="距1月29日签到结束还剩28天",
                          cls="android.view.ViewGroup"))
    else:
        # 右上红包控件：外层 kyl + 内层 e5q 都可点击、无文案；面板打开后消失
        parts.append(node("", bounds="[864,384][1080,600]", clickable=True,
                          rid="kyl", cls="android.view.ViewGroup"))
        parts.append(node("", bounds="[900,420][1044,564]", clickable=True,
                          rid="e5q", cls="android.widget.FrameLayout"))
    return "".join(parts)


def home_xml_202(panel: bool = False, packet_left: bool = False) -> str:
    """202（PCT-AL10，Android 10，1080×2310）实测首页：底部导航 tab 文案
    不进无障碍树（4 个无文案可点击节点），顶部 tab 可读。

    packet_left=True 为 2027-01-02 实测的镜像布局：右上红包控件跑到左上
    （[0,384][240,624]，内层 [36,420][204,588]），底部「赚钱」浮标不动。
    """
    parts = [
        node("推荐", bounds="[681,150][777,215]",
             desc="推荐，已选中，按钮"),
        # 底部导航：4 个无文案可点击 tab（首页 / 朋友 / 消息 / 我）
        node("", bounds="[0,2165][216,2310]", clickable=True,
             cls="android.widget.FrameLayout"),
        node("", bounds="[216,2165][432,2310]", clickable=True,
             cls="android.widget.FrameLayout"),
        node("", bounds="[648,2165][864,2310]", clickable=True,
             cls="android.widget.FrameLayout"),
        node("", bounds="[864,2165][1080,2310]", clickable=True,
             cls="android.widget.FrameLayout"),
        # 底部中间「赚钱 / 开宝箱」浮标
        node("", bounds="[427,2130][652,2310]", clickable=True, rid="kfi",
             cls="android.widget.FrameLayout"),
    ]
    if panel:
        parts.append(node("", bounds="[0,0][1080,2310]", clickable=True,
                          rid="root_view",
                          cls="com.bytedance.highperformanceview.layout."
                              "MeasureOnceRelativeLayout2"))
        parts.append(node("", bounds="[173,881][648,933]",
                          desc="距1月23日签到结束还剩22天",
                          cls="android.view.ViewGroup"))
    elif packet_left:
        parts.append(node("", bounds="[0,384][240,624]", clickable=True,
                          rid="kzc", cls="android.view.ViewGroup"))
        parts.append(node("", bounds="[36,420][204,588]", clickable=True,
                          rid="e6h", cls="android.widget.FrameLayout"))
    else:
        parts.append(node("", bounds="[840,384][1080,624]", clickable=True,
                          rid="kyl", cls="android.view.ViewGroup"))
        parts.append(node("", bounds="[876,420][1044,588]", clickable=True,
                          rid="e5q", cls="android.widget.FrameLayout"))
    return "".join(parts)


def panel_scrolled_xml() -> str:
    """面板滚到下方（非第一屏）：仍有覆盖层 root_view，但没有首屏倒计时描述。"""
    return "".join([
        node("推荐", bounds="[681,150][777,215]",
             desc="推荐，已选中，按钮"),
        node("", bounds="[0,0][1080,2310]", clickable=True,
             rid="root_view",
             cls="com.bytedance.highperformanceview.layout."
                 "MeasureOnceRelativeLayout2"),
        node("", bounds="[173,1600][900,1700]",
             desc="今日签到立即领10金币，做任务最高领130802金币",
             cls="android.view.ViewGroup"),
    ])


def signin_lines(with_button: bool = True, with_desc: bool = True,
                 button_text: str = "去签到"):
    """43.1 面板 OCR 实测布局（标题 / 同行按钮 / 下方描述）。"""
    lines = [
        OcrLine("赚钱任务", (137, 176, 329, 223)),
        OcrLine("金币收益>", (104, 341, 282, 379)),
        OcrLine("限时任务", (49, 702, 237, 749)),
        OcrLine("新人签到领金币", (175, 822, 489, 862)),
    ]
    if with_button:
        lines.append(OcrLine(button_text, (867, 851, 989, 894)))
    if with_desc:
        lines.append(OcrLine("距1月29日签到结束还剩28天",
                             (176, 890, 645, 923)))
    lines.extend([
        OcrLine("看广告赚金币", (175, 1756, 445, 1796)),
        OcrLine("去观看", (865, 1813, 988, 1855)),
        OcrLine("看20秒指定视频任务，单日最高可赚",
                (175, 1829, 769, 1862)),
    ])
    return lines


class RuleMatchTest(unittest.TestCase):
    def test_signin_title_matches(self):
        self.assertEqual(matched_task_key("新人签到领金币"), "signin")
        # 标题后缀变化（金额/天数）仍算同一任务
        self.assertEqual(matched_task_key("新人签到领金币 3500"), "signin")
        self.assertEqual(matched_task_key("看广告赚金币"), "watch-ad")
        self.assertEqual(matched_task_key(""), "")

    def test_unknown_field_rejected(self):
        from coinpilot.apps.douyin import task_matching

        with self.assertRaises(ValueError):
            task_matching._compile_rule("x", {"patterns": ("^a$",),
                                              "nope": 1})

    def test_rule_requires_title_or_pattern(self):
        from coinpilot.apps.douyin import task_matching

        with self.assertRaises(ValueError):
            task_matching._compile_rule("x", {})


def signin_rows(lines):
    """只取签到行（同屏的「看广告赚金币」行已由 watch-ad 规则识别）。"""
    return [row for row in rows_from_ocr(lines, WINDOW) if row.key == "signin"]


class RowParseTest(unittest.TestCase):
    def test_row_with_button_and_description(self):
        rows = signin_rows(signin_lines())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.key, "signin")
        self.assertEqual(row.title, "新人签到领金币")
        self.assertEqual(row.button_text, "去签到")
        self.assertEqual(row.description, "距1月29日签到结束还剩28天")
        self.assertEqual(row.source, "ocr")
        self.assertEqual(signin_row_state(row), "pending")

    def test_button_without_description_is_still_pending(self):
        rows = signin_rows(signin_lines(with_desc=False))
        self.assertEqual(len(rows), 1)
        self.assertEqual(signin_row_state(rows[0]), "pending")

    def test_button_after_signin_becomes_view_means_done(self):
        # 201 真机实测：签到后同排按钮从「去签到」变成「去查看」，不是消失
        rows = signin_rows(signin_lines(button_text="去查看"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去查看")
        self.assertEqual(signin_row_state(rows[0]), "done")

    def test_missing_button_is_unknown_not_done(self):
        # 读不到按钮可能是 OCR 漏读，不能当已完成（否则会漏签）
        rows = signin_rows(signin_lines(with_button=False))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")
        self.assertEqual(signin_row_state(rows[0]), "unknown")

    def test_incomplete_row_is_unknown(self):
        rows = signin_rows(
            signin_lines(with_button=False, with_desc=False))
        self.assertEqual(len(rows), 1)
        self.assertEqual(signin_row_state(rows[0]), "unknown")

    def test_button_of_other_row_is_not_paired(self):
        lines = signin_lines(with_button=False, with_desc=False)
        # 下方「看广告赚金币」行的「去观看」属于看广告行，不能配给签到行
        rows = signin_rows(lines)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")
        ad_rows = [row for row in rows_from_ocr(lines, WINDOW)
                   if row.key == "watch-ad"]
        self.assertEqual(len(ad_rows), 1)
        self.assertEqual(ad_rows[0].button_text, "去观看")

    def test_done_and_unsupported_button_texts(self):
        done = signin_rows(signin_lines(button_text="已完成"))[0]
        self.assertEqual(signin_row_state(done), "done")
        other = signin_rows(signin_lines(button_text="立即领取"))[0]
        self.assertEqual(signin_row_state(other), "unsupported")

    def test_left_column_button_is_not_paired(self):
        lines = signin_lines(with_button=False)
        lines.append(OcrLine("去签到", (60, 852, 180, 894)))
        rows = signin_rows(lines)
        self.assertEqual(rows[0].button_text, "")


class HomeScreenTest(unittest.TestCase):
    def test_home_screen(self):
        self.assertTrue(home.is_home_screen(make_screen(home_xml())))

    def test_panel_is_not_home(self):
        screen = make_screen(home_xml(panel=True))
        self.assertTrue(home.panel_visible(screen))
        self.assertFalse(home.is_home_screen(screen))

    def test_home_screen_202_without_bottom_labels(self):
        # 202 实测：底部导航 tab 文案不进无障碍树，靠底部导航几何 / 浮标兜底
        screen = make_screen(home_xml_202())
        self.assertEqual(home.labels_of(screen) & {"首页", "首页，按钮"}, set())
        self.assertTrue(home.is_home_screen(screen))

    def test_home_screen_202_mirrored_packet(self):
        # 2027-01-02 实测：202 红包控件镜像到左上，首页判定仍成立
        screen = make_screen(home_xml_202(packet_left=True))
        self.assertIsNone(home.red_packet_bounds(screen))
        self.assertTrue(home.is_home_screen(screen))
        self.assertEqual(home.float_bounds(screen), (427, 2130, 652, 2310))

    def test_panel_202_is_not_home(self):
        screen = make_screen(home_xml_202(panel=True))
        self.assertTrue(home.panel_visible(screen))
        self.assertFalse(home.is_home_screen(screen))

    def test_panel_visible_by_countdown_desc(self):
        xml = node("首页", bounds="[57,2233][159,2301]", desc="首页，按钮")
        xml += node("", bounds="[173,881][648,933]",
                     desc="距12月31日签到结束还剩28天")
        self.assertTrue(home.panel_visible(make_screen(xml)))

    def test_panel_at_top(self):
        # 第一屏：限时任务首行倒计时描述可见；滚下去后只剩覆盖层
        self.assertTrue(home.panel_at_top(make_screen(home_xml(panel=True))))
        self.assertTrue(home.panel_at_top(
            make_screen(home_xml_202(panel=True))))
        scrolled = make_screen(panel_scrolled_xml())
        self.assertTrue(home.panel_visible(scrolled))
        self.assertFalse(home.panel_at_top(scrolled))

    def test_start_page_is_earn_panel(self):
        # 任务面板第一屏是所有任务的起点和终点
        self.assertIs(DOUYIN.home_module, ModuleId.EARN)

    def test_other_package_is_not_home(self):
        screen = Screen("com.other", config.HOME_ACTIVITY,
                        home_xml(), parse_nodes(home_xml()))
        self.assertFalse(home.is_home_screen(screen))

    def test_float_bounds(self):
        bounds = home.float_bounds(make_screen(home_xml()))
        self.assertEqual(bounds, (427, 2160, 652, 2340))

    def test_red_packet_bounds(self):
        # 取右上区域里面积最小的无文案可点击节点（内层图标 e5q）
        self.assertEqual(home.red_packet_bounds(make_screen(home_xml())),
                         (900, 420, 1044, 564))
        self.assertEqual(home.red_packet_bounds(make_screen(home_xml_202())),
                         (876, 420, 1044, 588))

    def test_red_packet_absent_on_panel(self):
        self.assertIsNone(home.red_packet_bounds(
            make_screen(home_xml(panel=True))))
        self.assertIsNone(home.red_packet_bounds(
            make_screen(home_xml_202(panel=True))))

    def test_tab_bounds_uses_clickable_container(self):
        xml = home_xml() + node("", bounds="[0,2195][216,2340]",
                                clickable=True,
                                cls="android.widget.FrameLayout")
        self.assertEqual(home.tab_bounds(make_screen(xml), "首页"),
                         (0, 2195, 216, 2340))

    def test_tab_bounds_fallback_without_labels(self):
        # 202 底部 tab 没有文案：「首页」按最左侧无文案可点击 tab 兜底
        self.assertEqual(home.tab_bounds(make_screen(home_xml_202()), "首页"),
                         (0, 2165, 216, 2310))


class PanelOcrKeywordsTest(unittest.TestCase):
    """赚钱任务页 OCR 识别关键字（赚钱任务 / 金币收益 / 现金收益）。"""

    def test_panel_ocr_keywords_hit(self):
        lines = [OcrLine("赚钱任务", (136, 156, 329, 204)),
                 OcrLine("金币收益》", (104, 321, 282, 358)),
                 OcrLine("现金收益》", (539, 321, 717, 358))]
        self.assertEqual(earn.panel_ocr_keywords(lines),
                         ["赚钱任务", "金币收益", "现金收益"])
        self.assertTrue(earn.panel_ocr_hit(lines))

    def test_panel_ocr_keywords_scrolled_header(self):
        # 滚下去后标题变成「金币收益 3627 / 现金收益 1.85 / 返回顶部」，
        # 仍算面板页，但不是第一屏
        lines = [OcrLine("金币收益3627", (151, 180, 402, 219)),
                 OcrLine("现金收益1.85", (464, 182, 704, 217)),
                 OcrLine("返回顶部", (878, 182, 1029, 223))]
        self.assertEqual(earn.panel_ocr_keywords(lines),
                         ["金币收益", "现金收益"])
        self.assertTrue(earn.panel_ocr_hit(lines))
        self.assertFalse(earn.panel_at_top_ocr(lines))

    def test_panel_at_top_ocr_requires_title(self):
        lines = [OcrLine("赚钱任务", (137, 176, 329, 223))]
        self.assertTrue(earn.panel_at_top_ocr(lines))
        self.assertFalse(earn.panel_at_top_ocr([OcrLine("推荐", (0, 0, 10, 10))]))
        self.assertFalse(earn.panel_at_top_ocr(None))


class FakeOcrEngine:
    def __init__(self, lines):
        self.lines = list(lines)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return list(self.lines)


class EarnViewOcrFallbackTest(unittest.TestCase):
    """EarnView.is_visible / at_top 的 OCR 兜底（202 实测没有倒计时描述）。"""

    def _view(self, screen, lines):
        from PIL import Image

        from coinpilot.apps.douyin.modules.earn import EarnView

        screen.image = Image.new("RGB", (1080, 2310))
        view = EarnView(None, _ScreenNav(screen), None)
        view._engine = FakeOcrEngine(lines)
        view._engine_loaded = True
        return view

    def test_visible_by_ocr_keywords_when_a11y_missing(self):
        # 没有 root_view 覆盖层、也没有倒计时描述：靠 OCR 关键字认页面
        screen = make_screen(home_xml_202())
        view = self._view(screen, [OcrLine("金币收益》", (104, 321, 282, 358))])
        self.assertTrue(view.is_visible(screen))

    def test_not_visible_without_keywords(self):
        screen = make_screen(home_xml_202())
        view = self._view(screen, [OcrLine("推荐", (0, 0, 10, 10))])
        self.assertFalse(view.is_visible(screen))

    def test_at_top_by_ocr_title(self):
        # 202 实测面板第一屏没有「距N月N日签到结束还剩N天」描述
        xml = "".join([
            node("推荐", bounds="[681,150][777,215]",
                 desc="推荐，已选中，按钮"),
            node("", bounds="[0,0][1080,2310]", clickable=True,
                 rid="root_view", cls="android.widget.FrameLayout"),
            node("", bounds="[173,2105][770,2209]",
                 desc="今日签到立即领10金币，做任务最高领133055金币",
                 cls="android.view.ViewGroup"),
        ])
        screen = make_screen(xml)
        self.assertFalse(home.panel_at_top(screen))
        view = self._view(screen, [OcrLine("赚钱任务", (136, 156, 329, 204))])
        self.assertTrue(view.at_top(screen))
        scrolled = self._view(screen, [OcrLine("返回顶部", (878, 182, 1029, 223))])
        self.assertFalse(scrolled.at_top(screen))


class ModuleDetectTest(unittest.TestCase):
    def setUp(self):
        self.modules = {module.id: module for module in DOUYIN.build_modules()}

    def test_home_detected(self):
        match = self.modules[ModuleId.HOME].detect(make_screen(home_xml()))
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.HOME)

    def test_earn_panel_detected(self):
        match = self.modules[ModuleId.EARN].detect(
            make_screen(home_xml(panel=True)))
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.EARN)

    def test_home_not_detected_on_panel(self):
        self.assertIsNone(
            self.modules[ModuleId.HOME].detect(make_screen(home_xml(panel=True))))

    def test_home_detected_202(self):
        match = self.modules[ModuleId.HOME].detect(
            make_screen(home_xml_202()))
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.HOME)

    def test_earn_panel_detected_202(self):
        match = self.modules[ModuleId.EARN].detect(
            make_screen(home_xml_202(panel=True)))
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.EARN)

    def test_other_always_fallback(self):
        match = self.modules[ModuleId.OTHER].detect(make_screen(""))
        self.assertEqual(match.module, ModuleId.OTHER)


class FakeEarnDevice:
    """打开面板用假设备：只有点中 opens_on 的 bounds（或 tap）才切到面板。"""

    def __init__(self, opens_on=None):
        self.taps = []
        self.opens_on = opens_on
        self.opened = False

    def click_bounds(self, bounds):
        self.taps.append(bounds)
        if self.opens_on is not None and tuple(bounds) == tuple(self.opens_on):
            self.opened = True

    def tap(self, x, y):
        self.taps.append((x, y))
        if self.opens_on == "any":
            self.opened = True


class FakeEarnNav:
    def __init__(self, device, home_screen, panel_screen):
        self.device = device
        self.home_screen = home_screen
        self.panel_screen = panel_screen

    def snapshot(self):
        return self.panel_screen if self.device.opened else self.home_screen


class OpenEarnPanelTest(unittest.TestCase):
    """打开赚钱任务面板：优先底部「赚钱」浮标，失败再点右上红包控件。"""

    def _view(self, home_screen, panel_screen, opens_on):
        device = FakeEarnDevice(opens_on)
        nav = FakeEarnNav(device, home_screen, panel_screen)
        return home.HomeView(device, nav, None), device

    def test_panel_already_visible(self):
        panel = make_screen(home_xml_202(panel=True))
        view, device = self._view(panel, panel, None)
        self.assertTrue(view.open_earn_panel(timeout=0.2))
        self.assertEqual(device.taps, [])

    def test_prefers_float(self):
        view, device = self._view(
            make_screen(home_xml_202()),
            make_screen(home_xml_202(panel=True)),
            opens_on=(427, 2130, 652, 2310))
        self.assertTrue(view.open_earn_panel(timeout=0.2))
        self.assertEqual(device.taps, [(427, 2130, 652, 2310)])

    def test_prefers_float_with_mirrored_packet(self):
        # 2027-01-02 实测：202 红包控件镜像到左上，底部「赚钱」浮标仍稳定
        view, device = self._view(
            make_screen(home_xml_202(packet_left=True)),
            make_screen(home_xml_202(panel=True)),
            opens_on=(427, 2130, 652, 2310))
        self.assertTrue(view.open_earn_panel(timeout=0.2))
        self.assertEqual(device.taps, [(427, 2130, 652, 2310)])

    def test_falls_back_to_packet_when_float_click_fails(self):
        view, device = self._view(
            make_screen(home_xml_202()),
            make_screen(home_xml_202(panel=True)),
            opens_on=(876, 420, 1044, 588))
        self.assertTrue(view.open_earn_panel(timeout=0.2))
        self.assertEqual(device.taps,
                         [(427, 2130, 652, 2310), (876, 420, 1044, 588)])

    def test_geometry_fallback_when_no_entry_nodes(self):
        xml = (node("", bounds="[0,0][1080,2310]", cls="android.widget.FrameLayout")
               + node("推荐", bounds="[681,150][777,215]",
                      desc="推荐，已选中，按钮")
               + node("", bounds="[0,2165][216,2310]", clickable=True,
                      cls="android.widget.FrameLayout")
               + node("", bounds="[216,2165][432,2310]", clickable=True,
                      cls="android.widget.FrameLayout")
               + node("", bounds="[648,2165][864,2310]", clickable=True,
                      cls="android.widget.FrameLayout"))
        view, device = self._view(
            make_screen(xml),
            make_screen(home_xml_202(panel=True)),
            opens_on="any")
        self.assertTrue(view.open_earn_panel(timeout=0.2))
        self.assertEqual(device.taps, [(540, 2222)])

    def test_home_module_leave_step_opens_panel(self):
        # 首页不是起点页：离开首页 = 点入口打开赚钱任务面板
        device = FakeEarnDevice(opens_on=(427, 2130, 652, 2310))
        nav = FakeEarnNav(device, make_screen(home_xml_202()),
                          make_screen(home_xml_202(panel=True)))
        module = home.HomeModule()
        self.assertTrue(module.leave_step(nav))
        self.assertEqual(device.taps, [(427, 2130, 652, 2310)])
        self.assertTrue(device.opened)

    def test_earn_view_is_start_page(self):
        from coinpilot.apps.douyin.modules.earn import EarnView

        panel = make_screen(home_xml_202(panel=True))
        feed = make_screen(home_xml_202())
        self.assertTrue(EarnView(None, _ScreenNav(panel), None).is_start_page())
        self.assertFalse(EarnView(None, _ScreenNav(feed), None).is_start_page())


class _ScreenNav:
    def __init__(self, screen):
        self.screen = screen

    def snapshot(self):
        return self.screen


class ScrollToTopTest(unittest.TestCase):
    """scroll_to_top：到第一屏（倒计时描述可见）或画面不再变化即停。"""

    def _view(self, screens, swipes=None):
        from coinpilot.apps.douyin.modules.earn import EarnView

        class _Device:
            def __init__(self):
                self.swipes = []

            def window_size(self):
                return (1080, 2310)

            def swipe(self, *args, **kwargs):
                self.swipes.append(args)
                if swipes is not None:
                    swipes()

        class _Nav:
            def __init__(self, device):
                self.device = device
                self.idx = 0

            def snapshot(self):
                idx = min(self.idx, len(screens) - 1)
                self.idx += 1
                return screens[idx]

        device = _Device()
        nav = _Nav(device)
        view = EarnView(device, nav, None)
        view._engine_loaded = True   # 不跑真实 OCR（_Device 没有截图）
        view._engine = None
        return view, device, nav

    def test_already_at_top_no_swipe(self):
        top = make_screen(home_xml_202(panel=True))
        view, device, nav = self._view([top])
        self.assertTrue(view.scroll_to_top())
        self.assertEqual(device.swipes, [])

    def test_swipes_until_top_anchor_visible(self):
        scrolled = make_screen(panel_scrolled_xml())
        top = make_screen(home_xml_202(panel=True))
        seq = [scrolled, scrolled, top]
        view, device, nav = self._view(seq)
        self.assertTrue(view.scroll_to_top())
        self.assertEqual(len(device.swipes), 1)

    def test_stops_when_screen_stops_changing(self):
        # 滑不动（画面不变）：不再空耗，按已到顶处理
        scrolled = make_screen(panel_scrolled_xml())
        view, device, nav = self._view([scrolled, scrolled, scrolled])
        self.assertTrue(view.scroll_to_top())
        self.assertEqual(len(device.swipes), 1)


class OverlayTest(unittest.TestCase):
    # 真实 dump 一定含全屏容器（action_bar_root [0,0][1080,2340]），
    # 屏幕高度按节点 bounds 最大 y2 推算，所以夹具必须带上它。
    FULLSCREEN = node("", bounds="[0,0][1080,2340]", rid="action_bar_root",
                      cls="android.widget.LinearLayout")

    def test_ad_skip_inside_top_area(self):
        xml = self.FULLSCREEN + node("5s | 跳过", bounds="[900,120][1040,190]",
                                     clickable=True)
        self.assertEqual(ad_skip_bounds(make_screen(xml)), (900, 120, 1040, 190))
        self.assertEqual(detect_overlays(make_screen(xml)), {"ad_skip"})

    def test_skip_outside_top_area_ignored(self):
        xml = self.FULLSCREEN + node("跳过", bounds="[900,1800][1040,1900]",
                                     clickable=True)
        self.assertIsNone(ad_skip_bounds(make_screen(xml)))
        self.assertEqual(detect_overlays(make_screen(xml)), set())

    def test_registry_exposes_overlay_by_key(self):
        registry = DOUYIN.build_overlays(None)
        self.assertEqual(registry["ad_skip"].key, "ad_skip")
        with self.assertRaises(KeyError):
            registry["nope"]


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


class FakeView:
    def __init__(self, lookup, popup="明日签到 +3500金币"):
        self.lookup = lookup
        self.popup = popup
        self.clicked = []
        self.closed = 0
        self.ensured = 0
        self.scrolled_top = 0
        self.ensure_ok = True
        self.visible = True

    def is_visible(self, screen=None):
        return self.visible

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        return self.ensure_ok

    def scroll_to_top(self, times=None):
        self.scrolled_top += 1
        return True

    def locate_row(self, task_key, state_fn, max_swipes=None, interval=None):
        return self.lookup

    def click_row(self, row):
        self.clicked.append(row)

    def wait_signin_popup(self, timeout=None):
        return self.popup

    def close_popup(self, timeout=None):
        self.closed += 1
        return True

    def find_row(self, task_key, screen=None):
        return self.lookup.row


class FakeNav:
    def __init__(self, view, screen):
        self._view = view
        self.screen = screen
        self.ensured = 0

    def view(self, module_id):
        return self._view

    def snapshot(self):
        return self.screen

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensured += 1
        return True

    def identify_screen(self, screen):
        return ModuleMatch(ModuleId.EARN)


class FakeCtx:
    def __init__(self, view, screen=None):
        self.device = FakeDevice()
        self.nav = FakeNav(view, screen or make_screen(home_xml(panel=True)))
        self.app = DOUYIN
        self.center = None

    def progress(self, label=""):
        pass


def row_lookup(state, **kwargs):
    row = EarnRow(key="signin", title="新人签到领金币",
                  title_bounds=(175, 822, 489, 862),
                  description="距1月29日签到结束还剩28天",
                  button_text=kwargs.pop("button", "去签到"),
                  button_bounds=(867, 851, 989, 894))
    return RowLookup(state, row=row, pages=1, **kwargs)


class SigninTaskTest(unittest.TestCase):
    def test_pending_signs_once(self):
        view = FakeView(row_lookup("pending"))
        ctx = FakeCtx(view)
        result = SigninTask().run(ctx)
        self.assertIsInstance(result, TaskResult)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(len(view.clicked), 1)
        # 点击目标是右侧「去签到」按钮，不是标题
        self.assertEqual(view.clicked[0].button_bounds, (867, 851, 989, 894))
        self.assertEqual(result.evidence["state"], "signed")
        self.assertEqual(result.evidence["button"], "去签到")
        self.assertIn("明日签到", result.evidence["popup"])
        # 领奖后必须关浮层
        self.assertGreaterEqual(view.closed, 1)

    def test_already_done_does_not_click(self):
        view = FakeView(row_lookup("done", button="去查看"))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(view.clicked, [])

    def test_entry_missing_raises_unavailable(self):
        view = FakeView(RowLookup("not_found", pages=5, reached_bottom=True))
        with self.assertRaises(TaskUnavailableError) as ctx:
            SigninTask().run(FakeCtx(view))
        self.assertEqual(ctx.exception.code, "unavailable.entry_missing")
        self.assertIn("pages", ctx.exception.evidence)

    def test_missing_ocr_is_env_failure(self):
        view = FakeView(RowLookup("no_ocr", pages=1))
        with self.assertRaises(TaskFailedError) as ctx:
            SigninTask().run(FakeCtx(view))
        self.assertEqual(ctx.exception.code, "failed.env")

    def test_unsupported_button_fails_without_click(self):
        view = FakeView(row_lookup("unsupported", button="领金币"))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertEqual(view.clicked, [])

    def test_incomplete_row_is_blocked(self):
        view = FakeView(row_lookup("unknown", button=""))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(view.clicked, [])

    def test_unconfirmed_side_effect_is_final_failure(self):
        view = FakeView(row_lookup("pending"), popup="")
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")
        # 绝不能重投
        self.assertEqual(len(view.clicked), 1)

    def test_left_panel_is_blocked(self):
        view = FakeView(RowLookup("left", pages=1))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.BLOCKED)

    def test_no_view_is_blocked(self):
        ctx = FakeCtx(None)
        result = SigninTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_view")

    def test_start_returns_false_when_panel_not_opened(self):
        view = FakeView(RowLookup("pending"))
        view.visible = False
        view.ensure_ok = False
        ctx = FakeCtx(view)
        self.assertFalse(SigninTask().start(ctx))
        result = SigninTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "open_failed")

    def test_is_done_reads_current_panel(self):
        task = SigninTask()
        self.assertFalse(task.is_done(FakeCtx(
            FakeView(row_lookup("pending")))))
        self.assertTrue(task.is_done(FakeCtx(
            FakeView(row_lookup("done", button="去查看")))))
        self.assertIsNone(task.is_done(FakeCtx(
            FakeView(row_lookup("unsupported", button="领金币")))))

    def test_can_start_requires_foreground_app(self):
        task = SigninTask()
        self.assertTrue(task.can_start(FakeCtx(FakeView(None))))
        ctx = FakeCtx(FakeView(None))
        ctx.nav.screen = Screen("com.other", config.HOME_ACTIVITY, "", ())
        self.assertFalse(task.can_start(ctx))

    def test_finish_returns_to_panel_first_screen(self):
        view = FakeView(row_lookup("done", button="去查看"))
        ctx = FakeCtx(view)
        SigninTask().finish(ctx)
        self.assertEqual(ctx.nav.ensured, 1)
        self.assertGreaterEqual(view.closed, 1)
        # 结束回到面板第一屏（回顶）
        self.assertEqual(view.scrolled_top, 1)

    def test_start_returns_to_panel_first_screen(self):
        # 面板可见也走 ensure：确保停在第一屏（回顶）
        view = FakeView(row_lookup("pending"))
        ctx = FakeCtx(view)
        self.assertTrue(SigninTask().start(ctx))
        self.assertEqual(view.ensured, 1)

    def test_invalid_params_rejected(self):
        with self.assertRaises(ValueError):
            SigninTask(enter_timeout=-1)
        with self.assertRaises(ValueError):
            SigninTask(scan_swipes=-1)


class SigninDeclarationTest(unittest.TestCase):
    def test_profile_wires_task(self):
        spec = DOUYIN.task_spec("signin")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "新人签到领金币")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.max_recoveries, 0)
        self.assertIn("signin", DOUYIN.task_declarations)
        self.assertEqual(spec.param_names(),
                         DOUYIN.task_declarations["signin"].param_names)

    def test_cli_params_mapped(self):
        from coinpilot.apps.douyin.cli import TASK_PARAM_CLI

        self.assertEqual(set(TASK_PARAM_CLI), set(DOUYIN.tasks))
        self.assertEqual(set(TASK_PARAM_CLI["signin"]),
                         set(DOUYIN.tasks["signin"].param_names()) - {
                             "scroll_interval"})


if __name__ == "__main__":
    unittest.main()
