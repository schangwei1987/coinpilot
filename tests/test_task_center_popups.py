# -*- coding: utf-8 -*-
"""任务中心入口弹窗测试：检测（XML/视觉/模板）→ 关闭策略 → 验证升级。"""
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou import vision
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.overlays import (
    DEFAULT_POPUP_RULES, OverlayRegistry, PopupRule,
    TaskCenterPopupGuard)
from coinpilot.apps.kuaishou.overlays.task_center_popups import match_xml_rules
from coinpilot.apps.kuaishou.overlays.detection import detect_overlays
from coinpilot.navigator import Navigator
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
HOME = "com.kuaishou.nebula.HomeActivity"
ASSET_DIR = (Path(__file__).resolve().parent.parent
             / "coinpilot/apps/kuaishou/assets/popups")


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def hierarchy(*parts):
    return "<hierarchy>" + "".join(parts) + "</hierarchy>"


def popup_image(with_close=True, size=(1080, 2310)):
    img = Image.new("RGB", size, (20, 20, 20))
    if with_close:
        draw = ImageDraw.Draw(img)
        cx, cy, r = int(size[0] * 0.915), int(size[1] * 0.16), int(size[0] * 0.032)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     fill=(170, 165, 165))
        draw.line([cx - r // 2, cy - r // 2, cx + r // 2, cy + r // 2],
                  fill=(30, 30, 30), width=max(2, r // 5))
        draw.line([cx - r // 2, cy + r // 2, cx + r // 2, cy - r // 2],
                  fill=(30, 30, 30), width=max(2, r // 5))
    return img


def dimmed_popup_image(with_close=True, size=(1080, 2340)):
    """复现 2026-12-27 201「限时邀好友」弹窗：背景压暗，圆底约 (127,122,118)。"""
    img = Image.new("RGB", size, (39, 39, 39))
    if with_close:
        draw = ImageDraw.Draw(img)
        cx, cy, r = 983, 626, 36
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     fill=(127, 122, 118))
        draw.line([cx - 12, cy - 12, cx + 12, cy + 12],
                  fill=(51, 47, 46), width=7)
        draw.line([cx - 12, cy + 12, cx + 12, cy - 12],
                  fill=(51, 47, 46), width=7)
    return img


class FakeDevice:
    def __init__(self, xml="<hierarchy></hierarchy>", image=None,
                 activity=HOME, pkg=PKG, size=(1080, 2310)):
        self.xml = xml
        self.image = image
        self.activity = activity
        self.pkg = pkg
        self.size = size
        self.clicks = []
        self.taps = []
        self.backs = 0
        self.on_click = None
        self.on_tap = None
        self.on_back = None
        self.launched = 0
        self.restarted = 0

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return self.size

    def screenshot(self):
        if self.image is None:
            raise AssertionError("不应截图")
        return self.image

    def is_foreground(self, package=None):
        return self.pkg == (package or PKG)

    def launch(self, package=None, name=None):
        self.launched += 1
        return True

    def restart_app(self, package=None, name=None):
        self.restarted += 1
        return True

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.on_click is not None:
            self.on_click(bounds)

    def tap(self, x, y):
        self.taps.append((x, y))
        if self.on_tap is not None:
            self.on_tap(x, y)

    def press_back(self):
        self.backs += 1
        if self.on_back is not None:
            self.on_back()


def screen(xml):
    return Screen(PKG, HOME, xml, parse_nodes(xml))


class GuardTestBase:
    def setUp(self):
        sleep_patch = mock.patch(
            "coinpilot.apps.kuaishou.overlays.task_center_popups.time.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)


class CleanTest(GuardTestBase, unittest.TestCase):
    def test_no_popup_returns_true(self):
        device = FakeDevice("<hierarchy></hierarchy>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(guard.last_cleared_count, 0)


class DetectTest(GuardTestBase, unittest.TestCase):
    def test_xml_anchors_detect_three_known_popups(self):
        cases = (
            ("invite_friend", "限时邀1位好友立得现金"),
            ("checkin_pending", "今日打卡待完成"),
            ("continuous_signin", "断签将无法得到最终大奖"),
        )
        for key, anchor in cases:
            with self.subTest(key=key):
                device = FakeDevice(hierarchy(node(text=anchor)))
                guard = TaskCenterPopupGuard(device)
                match = guard.detect(visual=False)
                self.assertIsNotNone(match)
                self.assertEqual(match.key, key)
                self.assertEqual(match.source, "xml")

    def test_invite_reward_popup_detected_by_xml(self):
        # 2026-12-29 43.122 实测：成功邀请1位好友红包弹窗
        device = FakeDevice(hierarchy(node(text="成功邀请1位好友")))
        guard = TaskCenterPopupGuard(device)
        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "invite_reward")
        self.assertEqual(match.source, "xml")

    def test_browse_content_popup_detected_by_xml(self):
        device = FakeDevice(hierarchy(node(text="浏览内容领金币")))
        guard = TaskCenterPopupGuard(device)
        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "browse_content")
        self.assertEqual(match.source, "xml")

    def test_browse_content_task_row_in_scrollview_is_not_popup(self):
        # 2026-12-31 实测：任务中心列表行「浏览内容领金币」在 ScrollView 内，
        # 兄弟节点是「去浏览」按钮，不是弹窗，不能触发弹窗守卫阻塞导航。
        row_xml = (
            '<hierarchy>'
            '<node class="android.widget.FrameLayout" bounds="[0,0][1260,2800]">'
            '<node class="android.widget.ScrollView" bounds="[0,273][1260,2800]">'
            '<node class="android.view.ViewGroup" bounds="[0,2282][1260,2528]">'
            '<node class="android.view.ViewGroup" clickable="true" '
            'bounds="[48,2282][1212,2473]">'
            '<node class="android.view.ViewGroup" bounds="[64,2300][160,2380]"/>'
            '<node text="浏览内容领金币" content-desc="浏览内容领金币" '
            'class="android.widget.TextView" bounds="[193,2336][550,2404]"/>'
            '<node text="最高2400000" class="android.widget.TextView" '
            'bounds="[560,2300][800,2360]"/>'
            '<node text="单日最高赚240万金币，0/1500" '
            'class="android.widget.TextView" bounds="[193,2410][800,2460]"/>'
            '<node class="android.view.ViewGroup" clickable="true" '
            'content-desc="去浏览" bounds="[993,2350][1212,2459]"/>'
            '</node>'
            '</node>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(row_xml)
        guard = TaskCenterPopupGuard(device)
        self.assertIsNone(guard.detect(visual=False))
        self.assertIsNone(match_xml_rules(screen(row_xml)))
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [])

    def test_browse_content_popup_outside_scrollview_closes_real_x(self):
        # 列表行同名文案与真实弹窗共存时，只点弹窗的 X，不点任务行的「去浏览」
        xml = (
            '<hierarchy>'
            '<node class="android.widget.FrameLayout" bounds="[0,0][1260,2800]">'
            '<node class="android.widget.ScrollView" bounds="[0,273][1260,2800]">'
            '<node class="android.view.ViewGroup" bounds="[0,2282][1260,2528]">'
            '<node class="android.view.ViewGroup" clickable="true" '
            'bounds="[48,2282][1212,2473]">'
            '<node text="浏览内容领金币" class="android.widget.TextView" '
            'bounds="[193,2336][550,2404]"/>'
            '<node class="android.view.ViewGroup" clickable="true" '
            'content-desc="去浏览" bounds="[993,2350][1212,2459]"/>'
            '</node>'
            '</node>'
            '</node>'
            '<node class="android.widget.FrameLayout" bounds="[100,500][980,1400]">'
            '<node class="android.widget.LinearLayout" bounds="[200,600][880,900]">'
            '<node text="浏览内容领金币" class="android.widget.TextView" '
            'bounds="[300,620][780,680]"/>'
            '</node>'
            '<node class="android.widget.ImageView" clickable="true" '
            'bounds="[900,540][980,620]"/>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(900, 540, 980, 620)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_open_kuaiying_popup_detected_by_xml(self):
        device = FakeDevice(hierarchy(node(text="打开快影必得金币")))
        guard = TaskCenterPopupGuard(device)
        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "open_kuaiying")
        self.assertEqual(match.source, "xml")

    def test_open_kuaiying_task_row_in_scrollview_is_not_popup(self):
        # 2027-01-02 实测：任务中心原生列表行「打开快影必得金币」在 ScrollView 内
        row_xml = (
            '<hierarchy>'
            '<node class="android.widget.FrameLayout" bounds="[0,0][1080,2408]">'
            '<node class="android.widget.ScrollView" bounds="[0,228][1080,2408]">'
            '<node class="android.view.ViewGroup" bounds="[0,2205][1080,2408]">'
            '<node class="android.view.ViewGroup" clickable="true" '
            'bounds="[41,2205][1039,2369]">'
            '<node text="打开快影必得金币" class="android.widget.TextView" '
            'bounds="[165,2251][517,2310]"/>'
            '</node>'
            '</node>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(row_xml)
        guard = TaskCenterPopupGuard(device)
        self.assertIsNone(guard.detect(visual=False))
        self.assertIsNone(match_xml_rules(screen(row_xml)))
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [])

    def test_open_kuaiying_task_row_in_webview_is_not_popup(self):
        # 任务中心 H5 WebView 里的「打开快影必得金币」任务行（兄弟节点「去打开」）
        row_xml = (
            '<hierarchy>'
            '<node class="android.webkit.WebView" bounds="[0,0][1080,2262]">'
            '<node class="android.view.View" bounds="[0,1908][1080,2085]">'
            '<node class="android.view.View" bounds="[39,1908][1041,2034]">'
            '<node text="打开快影必得金币" class="android.widget.TextView" '
            'bounds="[165,1908][522,1974]"/>'
            '<node text="去打开" class="android.widget.TextView" clickable="true" '
            'bounds="[849,1923][1041,2019]"/>'
            '</node>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(row_xml)
        guard = TaskCenterPopupGuard(device)
        self.assertIsNone(guard.detect(visual=False))
        self.assertIsNone(match_xml_rules(screen(row_xml)))

    def test_background_task_row_does_not_false_match(self):
        # 背景任务行里有「连续签到14天得5.4元」，但它不是弹窗独有文案
        device = FakeDevice(hierarchy(
            node(text="连续签到14天得5.4元"),
            node(text="立即签到", clickable=True)))
        guard = TaskCenterPopupGuard(device)
        self.assertIsNone(guard.detect(visual=False))

    def test_detect_overlays_marks_task_center_popup(self):
        screen_ = screen(hierarchy(node(text="今日打卡待完成")))
        self.assertIn("task_center_popup", detect_overlays(screen_))

    def test_visual_close_circle_detected(self):
        img = popup_image(with_close=True)
        bounds = vision.find_close_circle(img)
        self.assertIsNotNone(bounds)
        x1, y1, x2, y2 = bounds
        self.assertAlmostEqual((x1 + x2) / 2, 1080 * 0.915, delta=8)
        self.assertAlmostEqual((y1 + y2) / 2, 2310 * 0.16, delta=8)
        self.assertIsNone(vision.find_close_circle(popup_image(False)))

    def test_dimmed_popup_close_circle_detected_by_local_contrast(self):
        # 弹窗压暗后圆底亮度约 120（低于旧的 140 门槛），靠局部对比识别
        bounds = vision.find_close_circle(dimmed_popup_image())
        self.assertIsNotNone(bounds)
        x1, y1, x2, y2 = bounds
        self.assertAlmostEqual((x1 + x2) / 2, 983, delta=8)
        self.assertAlmostEqual((y1 + y2) / 2, 626, delta=8)
        self.assertIsNone(
            vision.find_close_circle(dimmed_popup_image(with_close=False)))

    def test_gray_text_on_white_card_is_not_close_circle(self):
        # 白底上的灰色文字/图形比周围暗，不能当成圆底 X（旧算法曾误检）
        img = Image.new("RGB", (1080, 2340), (250, 250, 250))
        ImageDraw.Draw(img).rectangle([986, 332, 1022, 364],
                                      outline=(178, 178, 178), width=6)
        self.assertIsNone(vision.find_close_circle(img))

    def test_visual_only_popup_is_detected(self):
        # 无障碍树读不到任何弹窗文案，仅凭截图里的圆形 X 识别
        device = FakeDevice("<hierarchy></hierarchy>",
                            image=popup_image(with_close=True))
        rules = (PopupRule(key="only_x", close=("visual_x",)),)
        guard = TaskCenterPopupGuard(device, rules=rules)
        match = guard.detect(visual=True)
        self.assertIsNotNone(match)
        self.assertEqual(match.source, "visual_close")
        self.assertIsNotNone(match.close_bounds)

    def test_template_identifies_known_popup(self):
        # 270 宽缩略图坐标系：把标题裁片贴到深色背景上
        bg = Image.new("RGB", (270, 578), (10, 10, 10))
        tpl = Image.open(ASSET_DIR / "invite_friend.png").convert("RGB")
        bg.paste(tpl, (45, 175))
        self.assertTrue(vision.match_template(
            bg, str(ASSET_DIR / "invite_friend.png"), 20.0))
        self.assertFalse(vision.match_template(
            bg, str(ASSET_DIR / "checkin_pending.png"), 20.0))

    def test_template_only_popup_detected_without_close_circle(self):
        bg = Image.new("RGB", (270, 578), (10, 10, 10))
        tpl = Image.open(ASSET_DIR / "checkin_pending.png").convert("RGB")
        bg.paste(tpl, (73, 137))
        device = FakeDevice("<hierarchy></hierarchy>", image=bg)
        rules = (
            PopupRule(
                key="checkin_pending",
                template="checkin_pending.png",
                close=("relative_tap",),
                relative_tap=(0.9, 0.12),
            ),
        )
        guard = TaskCenterPopupGuard(device, rules=rules)
        match = guard.detect(visual=True)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "checkin_pending")
        self.assertEqual(match.source, "template")


class DismissTest(GuardTestBase, unittest.TestCase):
    def test_label_close_button(self):
        popup_xml = hierarchy(
            node(text="限时邀1位好友立得现金"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(900, 300, 980, 380)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_anonymous_top_right_close_button(self):
        popup_xml = hierarchy(
            node(text="今日打卡待完成"),
            node(cls="android.widget.Image", clickable=True,
                 bounds="[960,290][1030,360]"),
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(960, 290, 1030, 360)])

    def test_browse_content_closes_via_parent_sibling_x(self):
        # 标题「浏览内容领金币」父节点的兄弟节点是右上角 X 关闭按钮
        popup_xml = (
            '<hierarchy>'
            '<node class="android.widget.FrameLayout" bounds="[100,500][980,1400]">'
            '<node class="android.widget.LinearLayout" bounds="[200,600][880,900]">'
            '<node text="浏览内容领金币" class="android.widget.TextView" '
            'bounds="[300,620][780,680]"/>'
            '</node>'
            '<node class="android.widget.ImageView" clickable="true" '
            'bounds="[900,540][980,620]"/>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(900, 540, 980, 620)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_browse_content_clicks_clickable_child_of_sibling(self):
        # 兄弟节点本身不可点击时，点击其子树里的可点击图片
        popup_xml = (
            '<hierarchy>'
            '<node class="android.widget.FrameLayout" bounds="[100,500][980,1400]">'
            '<node class="android.widget.LinearLayout" bounds="[200,600][880,900]">'
            '<node text="浏览内容领金币" class="android.widget.TextView" '
            'bounds="[300,620][780,680]"/>'
            '</node>'
            '<node class="android.widget.FrameLayout" bounds="[880,520][1000,640]">'
            '<node class="android.widget.ImageView" clickable="true" '
            'bounds="[900,540][980,620]"/>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(900, 540, 980, 620)])

    def test_open_kuaiying_closes_via_top_right_x_sibling(self):
        # 2027-01-02 真机弹窗结构：标题卡片（最大）是标题父节点，兄弟节点
        # 依次是右上角 X 容器（最小）和横幅容器（中等）；应点 X 而不是横幅。
        popup_xml = (
            '<hierarchy>'
            '<node class="android.widget.FrameLayout" bounds="[0,0][1080,2408]">'
            '<node class="android.view.ViewGroup" clickable="true" '
            'bounds="[0,480][1080,1928]">'
            '<node class="android.view.ViewGroup" bounds="[962,480][1066,584]">'
            '<node class="android.widget.ImageView" bounds="[962,480][1066,584]"/>'
            '</node>'
            '<node class="android.view.ViewGroup" bounds="[148,584][930,845]">'
            '<node class="android.widget.ImageView" bounds="[148,584][930,845]"/>'
            '</node>'
            '<node class="android.view.ViewGroup" bounds="[143,845][937,1928]">'
            '<node text="打开快影必得金币" class="android.widget.TextView" '
            'bounds="[308,928][772,1015]"/>'
            '<node text="去打开" class="android.widget.TextView" '
            'bounds="[460,1689][619,1760]"/>'
            '</node>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(962, 480, 1066, 584)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_open_kuaiying_popup_with_systemui_node_still_closes(self):
        # 真实 dump 混有系统状态栏节点时，Screen 过滤后 XML 仍需可解析，
        # 否则 parent_sibling 层级定位会静默失败。
        popup_xml = (
            '<hierarchy rotation="0">'
            '<node class="android.widget.FrameLayout" package="com.android.systemui" '
            'bounds="[0,0][1080,114]">'
            '<node class="android.widget.ImageView" package="com.android.systemui" '
            'bounds="[448,21][487,108]"/>'
            '</node>'
            '<node class="android.widget.FrameLayout" package="com.kuaishou.nebula" '
            'bounds="[0,0][1080,2408]">'
            '<node class="android.view.ViewGroup" clickable="true" '
            'package="com.kuaishou.nebula" bounds="[0,480][1080,1928]">'
            '<node class="android.view.ViewGroup" package="com.kuaishou.nebula" '
            'bounds="[962,480][1066,584]"/>'
            '<node class="android.view.ViewGroup" package="com.kuaishou.nebula" '
            'bounds="[148,584][930,845]"/>'
            '<node class="android.view.ViewGroup" package="com.kuaishou.nebula" '
            'bounds="[143,845][937,1928]">'
            '<node text="打开快影必得金币" class="android.widget.TextView" '
            'package="com.kuaishou.nebula" bounds="[308,928][772,1015]"/>'
            '</node>'
            '</node>'
            '</node>'
            '</hierarchy>'
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(962, 480, 1066, 584)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_centered_bottom_x_closes_invite_reward_popup(self):
        popup_xml = hierarchy(
            node(text="成功邀请1位好友", bounds="[293,596][788,653]"),
            node(text="恭喜获得", bounds="[429,842][651,895]"),
            node(text="现金奖励", bounds="[360,917][720,1055]"),
            node(cls="android.view.ViewGroup", clickable=True,
                 bounds="[412,1190][667,1445]"),
            node(text="30天内不再提醒我该消息", clickable=True,
                 bounds="[318,1497][762,1545]"),
            node(cls="android.widget.ImageView", clickable=True,
                 bounds="[495,1689][584,1778]"),
        )
        device = FakeDevice(popup_xml)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device)
        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "invite_reward")
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(495, 1689, 584, 1778)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_center_x_ignores_open_button_and_top_right_icons(self):
        screen_ = screen(hierarchy(
            node(cls="android.view.ViewGroup", clickable=True,
                 bounds="[412,1190][667,1445]"),
            node(cls="android.widget.ImageView", clickable=True,
                 bounds="[852,840][1035,1011]"),
        ))
        self.assertIsNone(TaskCenterPopupGuard._find_centered_close(
            screen_, 1080, 2310))

    def test_visual_x_click_closes_popup(self):
        device = FakeDevice(
            "<hierarchy></hierarchy>", image=popup_image(with_close=True))
        rules = (PopupRule(key="only_x", close=("visual_x",)),)

        def close(_bounds):
            device.image = popup_image(with_close=False)

        device.on_click = close
        guard = TaskCenterPopupGuard(device, rules=rules)
        self.assertTrue(guard.clear(settle=0.0))
        self.assertEqual(len(device.clicks), 1)
        x1, y1, x2, y2 = device.clicks[0]
        self.assertAlmostEqual((x1 + x2) / 2, 1080 * 0.915, delta=8)
        self.assertEqual(guard.last_cleared_count, 1)

    def test_dimmed_invite_popup_closes_via_visual_x(self):
        # 2026-12-27 201 实测：invite_friend 弹窗 XML 锚点可识别，但关闭
        # 按钮不在无障碍树里；修复后的视觉识别能找到被压暗的圆形 X。
        device = FakeDevice(
            hierarchy(node(text="限时邀1位好友立得现金")),
            image=dimmed_popup_image(), size=(1080, 2340))
        rule = PopupRule(
            key="invite_friend",
            xml_anchors=config.TASK_CENTER_POPUP_INVITE_HINTS,
            close=("visual_x",),
        )

        def close(_bounds):
            device.image = dimmed_popup_image(with_close=False)
            device.xml = "<hierarchy></hierarchy>"

        device.on_click = close
        guard = TaskCenterPopupGuard(device, rules=(rule,))
        self.assertTrue(guard.clear(settle=0.0))
        self.assertEqual(len(device.clicks), 1)
        x1, y1, x2, y2 = device.clicks[0]
        self.assertAlmostEqual((x1 + x2) / 2, 983, delta=8)
        self.assertAlmostEqual((y1 + y2) / 2, 626, delta=8)
        self.assertEqual(guard.last_cleared_count, 1)

    def test_relative_tap_after_label_ineffective(self):
        rule = PopupRule(
            key="invite_friend",
            xml_anchors=config.TASK_CENTER_POPUP_INVITE_HINTS,
            close=("label", "relative_tap"),
            relative_tap=(991 / 1080.0, 387 / 2310.0),
        )
        device = FakeDevice(hierarchy(
            node(text="限时邀1位好友立得现金"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        ))
        # label 点击无效（文案不消失），relative_tap 才关闭
        device.on_tap = lambda x, y: setattr(device, "xml", "<hierarchy/>")
        guard = TaskCenterPopupGuard(device, rules=(rule,))
        with mock.patch.object(config, "TASK_CENTER_POPUP_VERIFY_TIMEOUT", 0.05), \
                mock.patch("coinpilot.timing.time.sleep"):
            self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(len(device.clicks), 1)
        self.assertEqual(device.taps, [(991, 387)])

    def test_template_popup_closes_via_relative_tap(self):
        bg = Image.new("RGB", (270, 578), (10, 10, 10))
        tpl = Image.open(ASSET_DIR / "invite_friend.png").convert("RGB")
        bg.paste(tpl, (45, 175))
        device = FakeDevice("<hierarchy></hierarchy>", image=bg)
        rules = (
            PopupRule(
                key="invite_friend",
                template="invite_friend.png",
                close=("relative_tap",),
                relative_tap=(991 / 1080.0, 387 / 2310.0),
            ),
        )

        def tapped(_x, _y):
            device.image = Image.new("RGB", (270, 578), (10, 10, 10))

        device.on_tap = tapped
        guard = TaskCenterPopupGuard(device, rules=rules)
        self.assertTrue(guard.clear(settle=0.0))
        self.assertEqual(device.taps, [(991, 387)])

    def test_back_disabled_by_default(self):
        rule = PopupRule(
            key="invite_friend",
            xml_anchors=config.TASK_CENTER_POPUP_INVITE_HINTS,
            close=("back",),
            back_safe=False,
        )
        device = FakeDevice(hierarchy(node(text="限时邀1位好友")))
        incident = mock.Mock()
        guard = TaskCenterPopupGuard(device, rules=(rule,), incident=incident)
        self.assertFalse(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.backs, 0)
        incident.capture.assert_called_once()
        _, kwargs = incident.capture.call_args
        self.assertEqual(kwargs["extra"]["popup_key"], "invite_friend")

    def test_back_safe_only_when_stays_in_task_center(self):
        def make_dev(stays):
            xml = hierarchy(
                node(text=config.TASK_CENTER_HINT),
                node(text="限时邀1位好友立得现金"),
            )
            dev = FakeDevice(xml)

            def back():
                if stays:
                    dev.xml = hierarchy(node(text=config.TASK_CENTER_HINT))
                else:
                    dev.xml = hierarchy(node(text="首页"))

            dev.on_back = back
            return dev

        rule = PopupRule(
            key="invite_friend",
            xml_anchors=config.TASK_CENTER_POPUP_INVITE_HINTS,
            close=("back",),
            back_safe=True,
        )
        safe_dev = make_dev(True)
        guard = TaskCenterPopupGuard(safe_dev, rules=(rule,))
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(safe_dev.backs, 1)

        unsafe_dev = make_dev(False)
        incident = mock.Mock()
        guard2 = TaskCenterPopupGuard(unsafe_dev, rules=(rule,),
                                      incident=incident)
        self.assertFalse(guard2.clear(settle=0.0, visual=False))
        self.assertEqual(unsafe_dev.backs, 1)
        self.assertIn(rule.key, guard2._back_disabled)
        incident.capture.assert_called_once()

    def test_multiple_popups_closed_sequentially(self):
        first = hierarchy(
            node(text="限时邀1位好友立得现金"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        second = hierarchy(
            node(text="今日打卡待完成"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(first)
        states = [second, "<hierarchy/>"]

        def clicked(_bounds):
            device.xml = states.pop(0)

        device.on_click = clicked
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(len(device.clicks), 2)
        self.assertEqual(guard.last_cleared_count, 2)

    def test_max_rounds_bounds_endless_new_popups(self):
        first = hierarchy(
            node(text="限时邀1位好友立得现金"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        second = hierarchy(
            node(text="今日打卡待完成"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(first)
        device.on_click = lambda b: setattr(device, "xml", second)
        incident = mock.Mock()
        guard = TaskCenterPopupGuard(device, incident=incident)
        self.assertFalse(guard.clear(settle=0.0, visual=False, max_rounds=1))
        self.assertEqual(guard.last_cleared_count, 1)
        incident.capture.assert_called_once()


class NavigatorIntegrationTest(GuardTestBase, unittest.TestCase):
    TASK_CENTER = hierarchy(
        node(text=config.TASK_CENTER_HINT),
        node(text="连续签到14天得5.4元"),
    )

    def test_ensure_clears_popup_before_arriving(self):
        popup = hierarchy(
            node(text=config.TASK_CENTER_HINT),
            node(text="限时邀1位好友立得现金"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        clean = hierarchy(node(text=config.TASK_CENTER_HINT),
                          node(text="日常任务"))
        device = FakeDevice(popup)
        device.on_click = lambda b: setattr(device, "xml", clean)
        nav = Navigator(device)
        with mock.patch("coinpilot.navigator.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.overlays."
                           "task_center_popups.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.TASK_CENTER, timeout=2.0,
                                       restarts=0))
        self.assertEqual(device.clicks, [(900, 300, 980, 380)])
        self.assertEqual(device.backs, 0)

    def test_unresolved_popup_blocks_arrival(self):
        popup = hierarchy(
            node(text=config.TASK_CENTER_HINT),
            node(text="限时邀1位好友立得现金"),
        )
        device = FakeDevice(popup)
        nav = Navigator(device)
        with mock.patch("coinpilot.navigator.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.overlays."
                           "task_center_popups.time.sleep"):
            self.assertFalse(nav.leave(ModuleId.TASK_CENTER, timeout=2.0))
        self.assertEqual(device.backs, 0)

    def test_at_rejects_task_center_with_xml_popup(self):
        device = FakeDevice(hierarchy(
            node(text=config.TASK_CENTER_HINT),
            node(text="今日打卡待完成"),
        ))
        nav = Navigator(device)
        self.assertFalse(nav.at(ModuleId.TASK_CENTER))

    def test_overlay_registry_unified_entry(self):
        popup = hierarchy(
            node(text=config.TASK_CENTER_HINT),
            node(text="今日打卡待完成"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(popup)
        device.on_click = lambda b: setattr(device, "xml", "<hierarchy/>")
        registry = OverlayRegistry(device)
        with mock.patch("coinpilot.apps.kuaishou.overlays."
                        "task_center_popups.time.sleep"):
            self.assertTrue(registry.dismiss_blocking(
                screen(popup), task_center=True, visual=False))
        self.assertEqual(registry.task_center_popups.last_cleared_count, 1)


if __name__ == "__main__":
    unittest.main()
