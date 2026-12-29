# -*- coding: utf-8 -*-
"""通用弹窗守卫引擎测试：规则匹配 → 策略关闭 → 验证 → 连续清理。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from coinpilot.apps.kuaishou.overlays.popup_guard import (
    UNKNOWN_POPUP_RULE, PopupGuard, PopupRule, PopupScope, PopupTimings,
    close_tap_point, find_centered_close, find_confirm_node, short_labels)
from coinpilot.screen import Screen, parse_nodes

PKG = "com.example.app"
ACTIVITY = "com.example.app.MainActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def hierarchy(*parts):
    return "<hierarchy>" + "".join(parts) + "</hierarchy>"


def make_screen(xml, pkg=PKG, activity=ACTIVITY):
    return Screen(pkg, activity, xml, parse_nodes(xml))


class FakeDevice:
    def __init__(self, xml="<hierarchy></hierarchy>", image=None,
                 pkg=PKG, activity=ACTIVITY, size=(1080, 2310)):
        self.xml = xml
        self.image = image
        self.pkg = pkg
        self.activity = activity
        self.size = size
        self.clicks = []
        self.taps = []
        self.backs = 0
        self.on_click = None
        self.on_tap = None
        self.on_back = None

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


class FakeVision:
    def __init__(self, close_bounds=None, templates=()):
        self.close_bounds = close_bounds
        self.templates = set(templates)
        self.close_calls = 0
        self.template_calls = []

    def find_close_circle(self, image):
        self.close_calls += 1
        return self.close_bounds

    def match_template(self, image, path, threshold):
        self.template_calls.append((path, threshold))
        return any(hit in path for hit in self.templates)


class FakeCloseButton:
    def __init__(self, bounds=None, kind="label", device=None):
        self.bounds = bounds
        self.kind = kind
        self.device = device
        self.clicks = []

    def find(self, screen=None, kinds=None):
        if self.bounds is None:
            return None
        if kinds is not None and self.kind not in kinds:
            return None
        return SimpleNamespace(kind=self.kind, bounds=self.bounds)

    def click(self, cand):
        self.clicks.append(cand)
        if self.device is not None:
            self.device.click_bounds(cand.bounds)


def make_scope(**kwargs):
    defaults = dict(
        name="test",
        package=PKG,
        display_name="测试弹窗",
        incident_title="测试弹窗无法关闭",
        incident_task="test_popup",
        timings=PopupTimings(settle=0.0, click_wait=0.0,
                             verify_timeout=0.05, poll_interval=0.0,
                             clear_timeout=2.0, max_rounds=3),
    )
    defaults.update(kwargs)
    return PopupScope(**defaults)


class GuardTestBase:
    def setUp(self):
        sleep_patch = mock.patch(
            "coinpilot.apps.kuaishou.overlays.popup_guard.time.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)


class RuleMatchTest(unittest.TestCase):
    def test_xml_anchor_mode_matches_raw_xml_substring(self):
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml")
        screen = make_screen(hierarchy(
            node(text="限时邀1位好友立得现金")))
        self.assertTrue(rule.matches_xml(screen))

    def test_exact_anchor_requires_exact_short_label(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         anchor_mode="exact")
        self.assertTrue(rule.matches_xml(make_screen(hierarchy(
            node(text="内容公示")))))
        self.assertFalse(rule.matches_xml(make_screen(hierarchy(
            node(text="内容公示通知")))))

    def test_exact_anchor_ignores_long_text(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         anchor_mode="exact", anchor_max_len=10)
        self.assertFalse(rule.matches_xml(make_screen(hierarchy(
            node(text="内容公示" + "很长的正文" * 5)))))

    def test_exact_anchor_excludes_body_rids(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         anchor_mode="exact", exclude_rids=("rid/body",))
        screen = make_screen(hierarchy(
            node(text="内容公示", rid="rid/body")))
        self.assertFalse(rule.matches_xml(screen))

    def test_contains_anchor_matches_substring_in_short_label(self):
        rule = PopupRule(key="leave", anchors=("要离开吗",),
                         anchor_mode="contains")
        self.assertTrue(rule.matches_xml(make_screen(hierarchy(
            node(text="确定要离开吗")))))
        long_text = "要离开吗" + "x" * 60
        self.assertFalse(rule.matches_xml(make_screen(hierarchy(
            node(text=long_text)))))

    def test_confirm_required_when_declared(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         confirm_texts=("我知道了",))
        self.assertFalse(rule.matches_xml(make_screen(hierarchy(
            node(text="内容公示")))))
        self.assertTrue(rule.matches_xml(make_screen(hierarchy(
            node(text="内容公示"),
            node(text="我知道了", bounds="[120,1551][960,1695]")))))

    def test_confirm_rid_satisfies_confirm(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         confirm_rids=("pkg:id/positive",))
        screen = make_screen(hierarchy(
            node(text="内容公示"),
            node(text="确定", rid="pkg:id/positive",
                 bounds="[120,1551][960,1695]")))
        self.assertTrue(rule.matches_xml(screen))

    def test_title_less_rule_matches_by_confirm_rid(self):
        rule = PopupRule(key="rid_only", confirm_rids=("pkg:id/positive",))
        screen = make_screen(hierarchy(
            node(text="确定", rid="pkg:id/positive",
                 bounds="[120,1551][960,1695]")))
        self.assertTrue(rule.matches_xml(screen))

    def test_confirm_alone_without_title_is_ignored(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         confirm_texts=("我知道了",))
        screen = make_screen(hierarchy(
            node(text="我知道了", bounds="[120,1551][960,1695]")))
        self.assertFalse(rule.matches_xml(screen))

    def test_allow_without_confirm_requires_fallback_strategy(self):
        screen = make_screen(hierarchy(node(text="确定要离开吗")))
        only_confirm = PopupRule(
            key="leave", anchors=("确定要离开吗",), anchor_mode="contains",
            confirm_texts=("继续观看",), allow_without_confirm=True,
            close=("confirm",))
        self.assertFalse(only_confirm.matches_xml(screen))
        with_fallback = PopupRule(
            key="leave", anchors=("确定要离开吗",), anchor_mode="contains",
            confirm_texts=("继续观看",), allow_without_confirm=True,
            close=("confirm", "close_tap"))
        self.assertTrue(with_fallback.matches_xml(screen))

    def test_share_panel_uses_scope_detector(self):
        rule = PopupRule(key="share", share_panel=True, close=("back",))
        scope = make_scope(
            share_panel_detector=lambda s: s.contains_text("分享给朋友"))
        screen = make_screen(hierarchy(node(text="分享给朋友")))
        self.assertTrue(rule.matches_xml(screen, scope=scope))
        self.assertFalse(rule.matches_xml(
            make_screen(hierarchy(node(text="第1集"))), scope=scope))

    def test_purpose_overrides_confirm_texts(self):
        rule = PopupRule(
            key="leave",
            anchors=("确定要离开吗",), anchor_mode="contains",
            confirm_texts=("继续观看",),
            purpose_confirm_texts={"leave": ("狠心离开",)},
            close=("confirm",),
            purpose_close={"leave": ("confirm",)})
        screen = make_screen(hierarchy(
            node(text="确定要离开吗"),
            node(text="继续观看", bounds="[648,1484][840,1550]"),
            node(text="狠心离开", bounds="[240,1484][432,1550]")))
        keep = find_confirm_node(screen, rule, "keep")
        leave = find_confirm_node(screen, rule, "leave")
        self.assertEqual(keep.bounds, (648, 1484, 840, 1550))
        self.assertEqual(leave.bounds, (240, 1484, 432, 1550))


class DetectTest(unittest.TestCase):
    def test_package_mismatch_returns_none(self):
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml")
        device = FakeDevice(hierarchy(node(text="限时邀1位好友")),
                            pkg="com.other.app")
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertIsNone(guard.detect())

    def test_exclude_hook_skips_detection(self):
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml")
        device = FakeDevice(hierarchy(node(text="限时邀1位好友"),
                                      node(text="立即签到")))
        scope = make_scope(exclude=lambda s: s.contains_text("立即签到"))
        guard = PopupGuard(device, scope, (rule,))
        self.assertIsNone(guard.detect())

    def test_rule_priority_and_disabled(self):
        first = PopupRule(key="first", anchors=("弹窗",), anchor_mode="xml",
                          priority=10)
        second = PopupRule(key="second", anchors=("弹窗",), anchor_mode="xml",
                           priority=20)
        disabled = PopupRule(key="disabled", anchors=("弹窗",),
                             anchor_mode="xml", priority=1, enabled=False)
        device = FakeDevice(hierarchy(node(text="弹窗")))
        guard = PopupGuard(device, make_scope(), (second, disabled, first))
        self.assertEqual(guard.detect().key, "first")

    def test_visual_close_circle_uses_unknown_rule(self):
        device = FakeDevice("<hierarchy/>", image=Image.new("RGB", (10, 10)))
        vision = FakeVision(close_bounds=(100, 100, 180, 180))
        scope = make_scope(
            visual_mode="close_circle", visual_default=True,
            unknown_rule=PopupRule(key="unknown_popup",
                                   close=("visual_x",)))
        guard = PopupGuard(device, scope, (), vision=vision)
        match = guard.detect()
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "unknown_popup")
        self.assertEqual(match.source, "visual_close")
        self.assertEqual(match.close_bounds, (100, 100, 180, 180))

    def test_visual_close_circle_prefers_template_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "invite.png").write_bytes(b"")
            device = FakeDevice("<hierarchy/>",
                                image=Image.new("RGB", (10, 10)))
            vision = FakeVision(close_bounds=(100, 100, 180, 180),
                                templates=("invite.png",))
            scope = make_scope(
                visual_mode="close_circle", visual_default=True,
                template_dir=tmp,
                unknown_rule=PopupRule(key="unknown_popup",
                                       close=("visual_x",)))
            rules = (PopupRule(key="invite", template="invite.png",
                               close=("visual_x",)),)
            guard = PopupGuard(device, scope, rules, vision=vision)
            match = guard.detect()
            self.assertEqual(match.key, "invite")
            self.assertEqual(match.source, "visual_close")

    def test_dimmed_template_detection_without_close_circle(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "invite.png").write_bytes(b"")
            image = Image.new("RGB", (270, 578), (10, 10, 10))
            device = FakeDevice("<hierarchy/>", image=image)
            vision = FakeVision(close_bounds=None, templates=("invite.png",))
            scope = make_scope(
                visual_mode="close_circle", visual_default=True,
                template_dir=tmp, dim_min_ratio=0.25)
            rules = (PopupRule(key="invite", template="invite.png",
                               close=("relative_tap",),
                               relative_tap=(0.9, 0.1)),)
            guard = PopupGuard(device, scope, rules, vision=vision)
            match = guard.detect()
            self.assertEqual(match.key, "invite")
            self.assertEqual(match.source, "template")

    def test_template_mode_runs_unknown_detector_without_visual(self):
        device = FakeDevice(hierarchy(node(text="未知活动弹窗")))
        scope = make_scope(
            visual_mode="template", visual_default=True,
            unknown_rule=UNKNOWN_POPUP_RULE,
            unknown_detector=lambda s: s.contains_text("未知活动弹窗"))
        guard = PopupGuard(device, scope, ())
        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "unknown_popup")
        self.assertEqual(match.source, "unknown")

    def test_template_mode_template_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "entry.png").write_bytes(b"")
            device = FakeDevice("<hierarchy/>",
                                image=Image.new("RGB", (10, 10)))
            vision = FakeVision(templates=("entry.png",))
            scope = make_scope(visual_mode="template", visual_default=True,
                               template_dir=tmp)
            rules = (PopupRule(key="entry", template="entry.png",
                               close=("label",)),)
            guard = PopupGuard(device, scope, rules, vision=vision)
            match = guard.detect()
            self.assertEqual(match.key, "entry")
            self.assertEqual(match.source, "template")

    def test_no_rules_and_no_unknown_detector_is_noop(self):
        device = FakeDevice("<hierarchy/>")
        guard = PopupGuard(device, make_scope(), ())
        self.assertIsNone(guard.detect())
        self.assertTrue(guard.clear())
        self.assertEqual(guard.last_cleared_count, 0)


class DismissStrategyTest(GuardTestBase, unittest.TestCase):
    def test_confirm_strategy_clicks_text_button(self):
        popup = hierarchy(
            node(text="内容公示"),
            node(text="我知道了", clickable=True,
                 bounds="[120,1551][960,1695]"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         confirm_texts=("我知道了",), close=("confirm",))
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(120, 1551, 960, 1695)])

    def test_confirm_rid_strategy_clicks_rid_node(self):
        popup = hierarchy(node(text="确定", rid="pkg:id/positive",
                               clickable=True, bounds="[100,1000][980,1100]"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        rule = PopupRule(key="rid_only", confirm_rids=("pkg:id/positive",),
                         close=("positive_rid",))
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(100, 1000, 980, 1100)])

    def test_label_strategy_uses_close_button(self):
        popup = hierarchy(node(text="限时活动弹窗"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        close_button = FakeCloseButton(bounds=(900, 300, 980, 380),
                                       kind="label", device=device)
        rule = PopupRule(key="entry", anchors=("限时活动弹窗",),
                         anchor_mode="xml", close=("label",))
        guard = PopupGuard(device, make_scope(), (rule,),
                           close_button=close_button)
        self.assertTrue(guard.clear())
        self.assertEqual(len(close_button.clicks), 1)
        self.assertEqual(device.clicks, [(900, 300, 980, 380)])

    def test_anonymous_strategy_uses_close_button(self):
        popup = hierarchy(node(text="限时活动弹窗"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        close_button = FakeCloseButton(bounds=(960, 290, 1030, 360),
                                       kind="anonymous", device=device)
        rule = PopupRule(key="entry", anchors=("限时活动弹窗",),
                         anchor_mode="xml", close=("anonymous",))
        guard = PopupGuard(device, make_scope(), (rule,),
                           close_button=close_button)
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(960, 290, 1030, 360)])

    def test_label_strategy_uses_scope_hook(self):
        popup = hierarchy(node(text="限时活动弹窗"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        scope = make_scope(label_close=lambda s: (900, 300, 980, 380))
        rule = PopupRule(key="entry", anchors=("限时活动弹窗",),
                         anchor_mode="xml", close=("label",))
        guard = PopupGuard(device, scope, (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(900, 300, 980, 380)])

    def test_anonymous_strategy_uses_scope_hook(self):
        popup = hierarchy(node(text="限时活动弹窗"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        scope = make_scope(
            anonymous_close=lambda s: SimpleNamespace(
                bounds=(960, 290, 1030, 360)))
        rule = PopupRule(key="entry", anchors=("限时活动弹窗",),
                         anchor_mode="xml", close=("anonymous",))
        guard = PopupGuard(device, scope, (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(960, 290, 1030, 360)])

    def test_visual_x_closes_and_verifies(self):
        vision = FakeVision(close_bounds=(100, 100, 180, 180))
        device = FakeDevice("<hierarchy/>",
                            image=Image.new("RGB", (10, 10)))
        scope = make_scope(
            visual_mode="close_circle", visual_default=True,
            unknown_rule=PopupRule(key="unknown_popup",
                                   close=("visual_x",)))
        guard = PopupGuard(device, scope, (), vision=vision)

        def close(_bounds):
            vision.close_bounds = None

        device.on_click = close
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(100, 100, 180, 180)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_xml_rule_can_close_via_visual_x(self):
        popup = hierarchy(node(text="限时邀1位好友立得现金"))
        device = FakeDevice(popup, image=Image.new("RGB", (10, 10)))
        vision = FakeVision(close_bounds=(950, 350, 1020, 420))
        scope = make_scope(visual_mode="close_circle")
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml", close=("visual_x",))
        guard = PopupGuard(device, scope, (rule,), vision=vision)

        def close(_bounds):
            device.xml = hierarchy()
            vision.close_bounds = None

        device.on_click = close
        self.assertTrue(guard.clear(visual=False))
        self.assertEqual(device.clicks, [(950, 350, 1020, 420)])

    def test_center_x_strategy(self):
        popup = hierarchy(
            node(text="成功邀请1位好友", bounds="[293,596][788,653]"),
            node(text="30天内不再提醒我该消息", clickable=True,
                 bounds="[318,1497][762,1545]"),
            node(cls="android.widget.ImageView", clickable=True,
                 bounds="[495,1689][584,1778]"),
        )
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        rule = PopupRule(key="invite_reward", anchors=("成功邀请1位好友",),
                         anchor_mode="xml", close=("center_x",))
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.clicks, [(495, 1689, 584, 1778)])

    def test_close_tap_uses_anonymous_x_near_title(self):
        popup = hierarchy(
            node(text="确定要离开吗", bounds="[84,833][996,932]"),
            node(text="继续观看", bounds="[648,1484][840,1550]"),
            node(cls="android.view.ViewGroup", clickable=True,
                 bounds="[954,653][1038,737]"),
        )
        device = FakeDevice(popup)
        device.on_tap = lambda _x, _y: setattr(device, "xml", hierarchy())
        rule = PopupRule(
            key="leave", anchors=("确定要离开吗",), anchor_mode="contains",
            confirm_texts=("继续观看",), allow_without_confirm=True,
            close=("close_tap",), relative_tap=(0.92, 0.30))
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.taps, [(996, 695)])

    def test_close_tap_falls_back_to_relative_tap(self):
        popup = hierarchy(
            node(bounds="[0,0][1080,2310]"),
            node(text="确定要离开吗", bounds="[84,833][996,932]"),
        )
        device = FakeDevice(popup)
        device.on_tap = lambda _x, _y: setattr(device, "xml", hierarchy())
        rule = PopupRule(
            key="leave", anchors=("确定要离开吗",), anchor_mode="contains",
            close=("close_tap",), relative_tap=(0.5, 0.3))
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.taps, [(540, 693)])

    def test_relative_tap(self):
        popup = hierarchy(node(text="内容公示"))
        device = FakeDevice(popup, size=(1080, 2340))
        device.on_tap = lambda _x, _y: setattr(device, "xml", hierarchy())
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         close=("relative_tap",), relative_tap=(0.5, 0.694))
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.taps, [(540, 1624)])

    def test_back_disabled_by_default(self):
        device = FakeDevice(hierarchy(node(text="限时邀1位好友")))
        incident = mock.Mock()
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml", close=("back",), back_safe=False)
        guard = PopupGuard(device, make_scope(), (rule,), incident=incident)
        self.assertFalse(guard.clear())
        self.assertEqual(device.backs, 0)
        incident.capture.assert_called_once()
        self.assertEqual(
            incident.capture.call_args.kwargs["extra"]["popup_key"], "invite")

    def test_back_safe_closes_when_stays_on_page(self):
        popup = hierarchy(node(text="任务中心"),
                          node(text="限时邀1位好友"))
        device = FakeDevice(popup)

        def back():
            device.xml = hierarchy(node(text="任务中心"))

        device.on_back = back
        scope = make_scope(
            still_on_page=lambda s: s.contains_text("任务中心"))
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml", close=("back",), back_safe=True)
        guard = PopupGuard(device, scope, (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(device.backs, 1)

    def test_back_safe_disabled_after_leaving_page(self):
        popup = hierarchy(node(text="任务中心"),
                          node(text="限时邀1位好友"))
        device = FakeDevice(popup)
        device.on_back = lambda: setattr(
            device, "xml", hierarchy(node(text="首页")))
        scope = make_scope(
            still_on_page=lambda s: s.contains_text("任务中心"))
        incident = mock.Mock()
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml", close=("back",), back_safe=True)
        guard = PopupGuard(device, scope, (rule,), incident=incident)
        self.assertFalse(guard.clear())
        self.assertEqual(device.backs, 1)
        self.assertIn(rule.key, guard._back_disabled)
        incident.capture.assert_called_once()

    def test_require_stay_on_page_aborts_when_leaving(self):
        popup = hierarchy(node(text="福利中心"),
                          node(text="弹窗一"))
        device = FakeDevice(popup)
        device.on_tap = lambda _x, _y: setattr(device, "xml", hierarchy())
        scope = make_scope(
            require_stay_on_page=True,
            still_on_page=lambda s: s.contains_text("福利中心"))
        incident = mock.Mock()
        rule = PopupRule(key="p1", anchors=("弹窗一",), anchor_mode="xml",
                         close=("relative_tap",), relative_tap=(0.9, 0.2))
        guard = PopupGuard(device, scope, (rule,), incident=incident)
        self.assertFalse(guard.clear())
        self.assertEqual(guard.last_cleared_count, 0)
        incident.capture.assert_called_once()

    def test_purpose_leave_clicks_leave_button(self):
        popup = hierarchy(
            node(text="确定要离开吗"),
            node(text="继续观看", clickable=True,
                 bounds="[648,1484][840,1550]"),
            node(text="狠心离开", clickable=True,
                 bounds="[240,1484][432,1550]"))
        device = FakeDevice(popup)
        device.on_click = lambda _b: setattr(device, "xml", hierarchy())
        rule = PopupRule(
            key="leave", anchors=("确定要离开吗",), anchor_mode="contains",
            confirm_texts=("继续观看",),
            purpose_confirm_texts={"leave": ("狠心离开",)},
            close=("confirm",), purpose_close={"leave": ("confirm",)})
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear(purpose="leave"))
        self.assertEqual(device.clicks, [(240, 1484, 432, 1550)])

    def test_unknown_rule_without_close_is_not_clicked(self):
        device = FakeDevice(hierarchy(node(text="未知活动弹窗")))
        incident = mock.Mock()
        scope = make_scope(
            unknown_rule=UNKNOWN_POPUP_RULE,
            unknown_detector=lambda s: s.contains_text("未知活动弹窗"))
        guard = PopupGuard(device, scope, (), incident=incident)
        self.assertFalse(guard.clear(visual=False))
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.taps, [])
        self.assertEqual(device.backs, 0)
        incident.capture.assert_called_once()
        self.assertEqual(
            incident.capture.call_args.kwargs["extra"]["popup_key"],
            "unknown_popup")


class ClearTest(GuardTestBase, unittest.TestCase):
    def test_no_popup_returns_true(self):
        device = FakeDevice(hierarchy(node(text="正常页面")))
        rule = PopupRule(key="invite", anchors=("限时邀1位好友",),
                         anchor_mode="xml")
        guard = PopupGuard(device, make_scope(), (rule,))
        self.assertTrue(guard.clear())
        self.assertEqual(guard.last_cleared_count, 0)

    def test_multiple_popups_closed_sequentially(self):
        first = hierarchy(node(text="弹窗一"))
        second = hierarchy(node(text="弹窗二"))
        device = FakeDevice(first)
        states = [second, hierarchy()]
        device.on_click = lambda _b: setattr(device, "xml", states.pop(0))
        rules = (
            PopupRule(key="p1", anchors=("弹窗一",), anchor_mode="xml",
                      close=("label",)),
            PopupRule(key="p2", anchors=("弹窗二",), anchor_mode="xml",
                      close=("label",)),
        )
        close_button = FakeCloseButton(bounds=(900, 300, 980, 380),
                                       kind="label", device=device)
        guard = PopupGuard(device, make_scope(), rules,
                           close_button=close_button)
        self.assertTrue(guard.clear())
        self.assertEqual(guard.last_cleared, ["p1", "p2"])
        self.assertEqual(guard.last_cleared_count, 2)
        self.assertEqual(len(device.clicks), 2)

    def test_max_rounds_bounds_endless_new_popups(self):
        first = hierarchy(node(text="弹窗一"))
        second = hierarchy(node(text="弹窗二"))
        device = FakeDevice(first)
        device.on_click = lambda _b: setattr(device, "xml", second)
        rules = (
            PopupRule(key="p1", anchors=("弹窗一",), anchor_mode="xml",
                      close=("label",)),
            PopupRule(key="p2", anchors=("弹窗二",), anchor_mode="xml",
                      close=("label",)),
        )
        close_button = FakeCloseButton(bounds=(900, 300, 980, 380),
                                       kind="label", device=device)
        incident = mock.Mock()
        guard = PopupGuard(device, make_scope(), rules,
                           close_button=close_button, incident=incident)
        self.assertFalse(guard.clear(max_rounds=1))
        self.assertEqual(guard.last_cleared_count, 1)
        incident.capture.assert_called_once()
        self.assertIn("连续弹窗超过上限",
                      incident.capture.call_args.args[0])

    def test_clear_timeout_records_incident(self):
        popup = hierarchy(node(text="内容公示"),
                          node(text="我知道了", clickable=True,
                               bounds="[120,1551][960,1695]"))
        device = FakeDevice(popup)
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         confirm_texts=("我知道了",), close=("confirm",))
        incident = mock.Mock()
        scope = make_scope(timings=PopupTimings(
            settle=0.0, click_wait=0.0, verify_timeout=0.05,
            poll_interval=0.0, clear_timeout=0.0, max_rounds=3))
        guard = PopupGuard(device, scope, (rule,), incident=incident)
        self.assertFalse(guard.clear())
        incident.capture.assert_called_once()
        self.assertIn("清理超时", incident.capture.call_args.args[0])

    def test_incident_extra_fields(self):
        device = FakeDevice(hierarchy(node(text="弹窗一")))
        incident = mock.Mock()
        incident.capture.return_value = "/tmp/incident"
        rule = PopupRule(key="p1", anchors=("弹窗一",), anchor_mode="xml",
                         close=("back",), back_safe=False)
        guard = PopupGuard(device, make_scope(), (rule,), incident=incident)
        self.assertFalse(guard.clear())
        incident.capture.assert_called_once()
        title = incident.capture.call_args.args[0]
        self.assertIn("测试弹窗无法关闭", title)
        kwargs = incident.capture.call_args.kwargs
        self.assertEqual(kwargs["task"], "test_popup")
        extra = kwargs["extra"]
        self.assertEqual(extra["popup_key"], "p1")
        self.assertEqual(extra["popup_source"], "xml")
        self.assertEqual(extra["purpose"], "keep")
        self.assertEqual(extra["strategies"], ["back"])
        self.assertFalse(extra["back_safe"])


class HelperTest(unittest.TestCase):
    def test_short_labels_excludes_rids_and_long_text(self):
        screen = make_screen(hierarchy(
            node(text="内容公示"),
            node(text="内容公示", rid="rid/body"),
            node(text="很长的文本" * 20)))
        labels = short_labels(screen, exclude_rids=("rid/body",), max_len=40)
        self.assertEqual(labels, {"内容公示"})

    def test_find_confirm_node_prefers_rid(self):
        rule = PopupRule(key="notice", anchors=("内容公示",),
                         confirm_texts=("我知道了",),
                         confirm_rids=("pkg:id/positive",))
        screen = make_screen(hierarchy(
            node(text="我知道了", bounds="[1,1][2,2]"),
            node(text="确定", rid="pkg:id/positive",
                 bounds="[120,1551][960,1695]")))
        self.assertEqual(find_confirm_node(screen, rule).bounds,
                         (120, 1551, 960, 1695))

    def test_find_centered_close(self):
        rule = PopupRule(key="invite_reward")
        screen = make_screen(hierarchy(
            node(cls="android.view.ViewGroup", clickable=True,
                 bounds="[412,1190][667,1445]"),
            node(cls="android.widget.ImageView", clickable=True,
                 bounds="[495,1689][584,1778]"),
            node(cls="android.widget.ImageView", clickable=True,
                 bounds="[852,840][1035,1011]")))
        self.assertEqual(find_centered_close(screen, 1080, 2310, rule),
                         (495, 1689, 584, 1778))

    def test_close_tap_point_prefers_anonymous_x_near_title(self):
        rule = PopupRule(key="leave", anchors=("确定要离开吗",),
                         anchor_mode="contains", relative_tap=(0.92, 0.30))
        screen = make_screen(hierarchy(
            node(text="确定要离开吗", bounds="[84,833][996,932]"),
            node(cls="android.view.ViewGroup", clickable=True,
                 bounds="[954,653][1038,737]")))
        self.assertEqual(close_tap_point(screen, rule), (996, 695))


if __name__ == "__main__":
    unittest.main()
