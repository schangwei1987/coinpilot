# -*- coding: utf-8 -*-
"""小说页弹窗守卫：规则识别、关闭策略、验证与连续清理。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.overlays.novel_popups import (
    DEFAULT_NOVEL_POPUP_RULES, NovelPopupGuard, NovelPopupRule)
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
HOME_ACTIVITY = "com.kuaishou.novel.home.NovelHomeActivity"
PREFIX = "com.kuaishou.nebula.growth_novel_plugin:id/"
POSITIVE_RID = config.NOVEL_POPUP_POSITIVE_RID


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


CHANNEL_NODES = (
    node("最近阅读", bounds="[57,1044][273,1117]"),
    node("推荐小说", bounds="[57,1600][261,1674]"),
)
DIALOG_TITLE = node("内容公示", rid=PKG + ":id/title",
                    bounds="[120,717][960,826]")
DIALOG_CONFIRM = node("我知道了", rid=POSITIVE_RID, clickable=True,
                      bounds="[120,1551][960,1695]")


def make_xml(*nodes):
    return "<hierarchy>" + "".join(nodes) + "</hierarchy>"


def make_screen(*nodes, activity=HOME_ACTIVITY, pkg=PKG):
    xml = make_xml(*nodes)
    return Screen(pkg, activity, xml, parse_nodes(xml))


class FakePopupDevice:
    def __init__(self, xml, activity=HOME_ACTIVITY, pkg=PKG):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.actions = []
        self.on_click = None
        self.on_tap = None
        self.on_back = None

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return 1080, 2340

    def click_bounds(self, bounds):
        self.actions.append(("bounds", bounds))
        if self.on_click is not None:
            self.on_click(bounds)

    def tap(self, x, y):
        self.actions.append(("tap", (x, y)))
        if self.on_tap is not None:
            self.on_tap(x, y)

    def press_back(self):
        self.actions.append(("back", None))
        if self.on_back is not None:
            self.on_back()


class NovelPopupDetectTest(unittest.TestCase):
    def test_detect_content_notice(self):
        screen = make_screen(DIALOG_TITLE, DIALOG_CONFIRM, *CHANNEL_NODES)
        match = NovelPopupGuard(None).detect(screen)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "content_notice")
        self.assertEqual(match.confirm_bounds, (120, 1551, 960, 1695))

    def test_no_popup_on_normal_channel(self):
        screen = make_screen(*CHANNEL_NODES)
        self.assertIsNone(NovelPopupGuard(None).detect(screen))

    def test_content_text_in_novel_body_is_ignored(self):
        # 正文里出现「内容公示」「我知道了」不是弹窗
        screen = make_screen(
            node("内容公示", rid=PREFIX + "pageContentTextView",
                 bounds="[60,300][1020,1800]"),
            node("我知道了", bounds="[60,1850][1020,1900]"),
            *CHANNEL_NODES,
        )
        self.assertIsNone(NovelPopupGuard(None).detect(screen))

    def test_confirm_text_alone_without_title_is_ignored(self):
        # 只有「我知道了」文案、没有弹窗标题/确认 RID，不触发默认规则
        screen = make_screen(
            node("我知道了", bounds="[120,1551][960,1695]"),
            *CHANNEL_NODES,
        )
        self.assertIsNone(NovelPopupGuard(None).detect(screen))

    def test_title_less_rule_matches_by_confirm_rid(self):
        rule = NovelPopupRule(
            key="rid_only",
            confirm_rids=(POSITIVE_RID,),
            close=("positive_rid",),
        )
        screen = make_screen(
            node("确定", rid=POSITIVE_RID, clickable=True,
                 bounds="[120,1551][960,1695]"),
        )
        guard = NovelPopupGuard(None, rules=(rule,))
        match = guard.detect(screen)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "rid_only")

    def test_disabled_rule_is_skipped(self):
        rule = NovelPopupRule(
            key="disabled",
            title_anchors=("内容公示",),
            confirm_texts=("我知道了",),
            enabled=False,
        )
        screen = make_screen(DIALOG_TITLE, DIALOG_CONFIRM)
        self.assertIsNone(NovelPopupGuard(None, rules=(rule,)).detect(screen))

    def test_rule_priority_order(self):
        first = NovelPopupRule(key="first", title_anchors=("内容公示",),
                               confirm_texts=("我知道了",), priority=10)
        second = NovelPopupRule(key="second", title_anchors=("内容公示",),
                                confirm_texts=("我知道了",), priority=20)
        screen = make_screen(DIALOG_TITLE, DIALOG_CONFIRM)
        guard = NovelPopupGuard(None, rules=(second, first))
        self.assertEqual(guard.detect(screen).key, "first")


class NovelPopupDismissTest(unittest.TestCase):
    def _patch_sleep(self):
        return mock.patch(
            "coinpilot.apps.kuaishou.overlays.novel_popups.time.sleep")

    def test_confirm_closes_dialog(self):
        device = FakePopupDevice(make_xml(DIALOG_TITLE, DIALOG_CONFIRM,
                                          *CHANNEL_NODES))
        device.on_click = lambda _: setattr(
            device, "xml", make_xml(*CHANNEL_NODES))
        guard = NovelPopupGuard(device)
        with self._patch_sleep():
            self.assertTrue(guard.clear())
        self.assertEqual(device.actions,
                         [("bounds", (120, 1551, 960, 1695))])
        self.assertEqual(guard.last_cleared, ["content_notice"])

    def test_confirm_failure_falls_back_to_relative_tap(self):
        device = FakePopupDevice(make_xml(DIALOG_TITLE, DIALOG_CONFIRM,
                                          *CHANNEL_NODES))
        # 第一次点击没生效；坐标兜底才关掉
        device.on_tap = lambda x, y: setattr(
            device, "xml", make_xml(*CHANNEL_NODES))
        rule = NovelPopupRule(
            key="content_notice",
            title_anchors=("内容公示",),
            confirm_texts=("我知道了",),
            close=("confirm", "relative_tap"),
            relative_tap=(0.5, 0.694),
        )
        guard = NovelPopupGuard(device, rules=(rule,))
        with self._patch_sleep(), mock.patch(
                "coinpilot.apps.kuaishou.overlays.novel_popups"
                ".timing.wait_until", side_effect=[False, True]):
            self.assertTrue(guard.clear())
        self.assertEqual(device.actions[0],
                         ("bounds", (120, 1551, 960, 1695)))
        self.assertEqual(device.actions[1], ("tap", (540, 1624)))

    def test_positive_rid_strategy(self):
        rule = NovelPopupRule(
            key="rid_only",
            confirm_rids=(POSITIVE_RID,),
            close=("positive_rid",),
        )
        device = FakePopupDevice(make_xml(
            node("确定", rid=POSITIVE_RID, clickable=True,
                 bounds="[100,1000][980,1100]")))
        device.on_click = lambda _: setattr(device, "xml", make_xml())
        guard = NovelPopupGuard(device, rules=(rule,))
        with self._patch_sleep():
            self.assertTrue(guard.clear())
        self.assertEqual(device.actions,
                         [("bounds", (100, 1000, 980, 1100))])

    def test_title_only_rule_uses_relative_tap(self):
        rule = NovelPopupRule(
            key="self_drawn",
            title_anchors=("内容公示",),
            close=("relative_tap",),
            relative_tap=(0.5, 0.694),
        )
        device = FakePopupDevice(make_xml(DIALOG_TITLE, *CHANNEL_NODES))
        device.on_tap = lambda x, y: setattr(
            device, "xml", make_xml(*CHANNEL_NODES))
        guard = NovelPopupGuard(device, rules=(rule,))
        with self._patch_sleep():
            self.assertTrue(guard.clear())
        self.assertEqual(device.actions, [("tap", (540, 1624))])

    def test_all_strategies_fail_records_incident(self):
        device = FakePopupDevice(make_xml(DIALOG_TITLE, DIALOG_CONFIRM,
                                          *CHANNEL_NODES))
        incident = mock.Mock()
        incident.capture.return_value = "/tmp/incident"
        guard = NovelPopupGuard(device, incident=incident)
        with self._patch_sleep(), mock.patch(
                "coinpilot.apps.kuaishou.overlays.novel_popups"
                ".timing.wait_until", return_value=False):
            self.assertFalse(guard.clear())
        incident.capture.assert_called_once()
        self.assertIn("小说弹窗无法关闭", incident.capture.call_args.args[0])
        self.assertEqual(incident.capture.call_args.kwargs["extra"]["popup_key"],
                         "content_notice")

    def test_back_strategy_disabled_by_default(self):
        rule = NovelPopupRule(
            key="back_popup",
            title_anchors=("内容公示",),
            close=("back",),
        )
        device = FakePopupDevice(make_xml(DIALOG_TITLE, *CHANNEL_NODES))
        guard = NovelPopupGuard(device, rules=(rule,))
        with self._patch_sleep():
            self.assertFalse(guard.dismiss())
        self.assertEqual(device.actions, [])

    def test_back_safe_closes_and_stays_on_novel_page(self):
        rule = NovelPopupRule(
            key="back_popup",
            title_anchors=("内容公示",),
            close=("back",),
            back_safe=True,
        )
        device = FakePopupDevice(make_xml(DIALOG_TITLE, *CHANNEL_NODES))
        device.on_back = lambda: setattr(
            device, "xml", make_xml(*CHANNEL_NODES))
        guard = NovelPopupGuard(device, rules=(rule,))
        with self._patch_sleep():
            self.assertTrue(guard.clear())
        self.assertEqual(device.actions, [("back", None)])

    def test_back_safe_disabled_after_leaving_novel_page(self):
        rule = NovelPopupRule(
            key="back_popup",
            title_anchors=("内容公示",),
            close=("back",),
            back_safe=True,
        )
        device = FakePopupDevice(make_xml(DIALOG_TITLE, *CHANNEL_NODES))
        device.on_back = lambda: setattr(device, "pkg", "com.android.launcher")
        guard = NovelPopupGuard(device, rules=(rule,))
        with self._patch_sleep():
            self.assertFalse(guard.dismiss())
        self.assertIn("back_popup", guard._back_disabled)
        self.assertEqual(device.actions, [("back", None)])

    def test_clear_handles_stacked_popups(self):
        second_title = node("活动提示", rid=PKG + ":id/title",
                            bounds="[120,717][960,826]")
        second_confirm = node("知道了", rid=POSITIVE_RID, clickable=True,
                              bounds="[120,1551][960,1695]")
        stage0 = make_xml(DIALOG_TITLE, DIALOG_CONFIRM,
                          second_title, second_confirm, *CHANNEL_NODES)
        stage1 = make_xml(second_title, second_confirm, *CHANNEL_NODES)
        stage2 = make_xml(*CHANNEL_NODES)
        device = FakePopupDevice(stage0)
        stages = [stage1, stage2]

        def on_click(_):
            device.xml = stages.pop(0)
        device.on_click = on_click

        rules = (
            NovelPopupRule(key="notice_a", title_anchors=("内容公示",),
                           confirm_texts=("我知道了",), close=("confirm",)),
            NovelPopupRule(key="notice_b", title_anchors=("活动提示",),
                           confirm_texts=("知道了",), close=("confirm",)),
        )
        guard = NovelPopupGuard(device, rules=rules)
        with self._patch_sleep():
            self.assertTrue(guard.clear())
        self.assertEqual(guard.last_cleared, ["notice_a", "notice_b"])
        self.assertEqual(guard.last_cleared_count, 2)
        self.assertEqual(len(device.actions), 2)

    def test_clear_no_popup_returns_true_without_action(self):
        device = FakePopupDevice(make_xml(*CHANNEL_NODES))
        guard = NovelPopupGuard(device)
        self.assertTrue(guard.clear())
        self.assertEqual(device.actions, [])
        self.assertEqual(guard.last_cleared_count, 0)

    def test_clear_stops_at_max_rounds(self):
        device = FakePopupDevice(make_xml(DIALOG_TITLE, DIALOG_CONFIRM,
                                          *CHANNEL_NODES))
        incident = mock.Mock()
        incident.capture.return_value = "/tmp/incident"
        guard = NovelPopupGuard(device, incident=incident)
        with self._patch_sleep(), mock.patch(
                "coinpilot.apps.kuaishou.overlays.novel_popups"
                ".timing.wait_until", return_value=True):
            self.assertFalse(guard.clear(max_rounds=2))
        self.assertEqual(guard.last_cleared_count, 2)
        self.assertIn("连续弹窗超过上限",
                      incident.capture.call_args.args[0])

    def test_default_rules_cover_content_notice(self):
        self.assertIn("content_notice",
                      {rule.key for rule in DEFAULT_NOVEL_POPUP_RULES})


if __name__ == "__main__":
    unittest.main()
