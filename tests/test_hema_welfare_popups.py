# -*- coding: utf-8 -*-
"""河马剧场福利中心入口弹窗守卫测试：检测 → 关闭 → 验证 → 导航集成。"""
import unittest
from unittest import mock

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.overlays import (
    DEFAULT_WELFARE_POPUP_RULES, OverlayRegistry, PopupRule,
    WelfarePopupGuard)
from coinpilot.navigator import Navigator
from coinpilot.screen import Screen, parse_nodes


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def hierarchy(*parts):
    return "<hierarchy>" + "".join(parts) + "</hierarchy>"


WELFARE_CLEAN = hierarchy(
    node(text="福利中心"),
    node(text="日常任务"),
    node(text="今日签到 3888"),
    node(text="去签到", clickable=True, bounds="[807,672][1017,774]"),
)

COIN = (node(text="领1267金币", rid=config.WELFARE_TEXT_RID,
             clickable=True, bounds="[861,850][1044,910]")
        + node(rid=config.WELFARE_RING_RID, bounds="[884,738][1022,876]"))


class FakeDevice:
    def __init__(self, xml="<hierarchy/>", activity=config.WELFARE_ACTIVITY,
                 pkg=config.APP_PACKAGE, size=(1080, 2310)):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.size = size
        self.clicks = []
        self.taps = []
        self.backs = 0
        self.swipes = 0
        self.launched = 0
        self.restarted = 0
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
        raise AssertionError("不应截图")

    def is_foreground(self, package=None):
        return self.pkg == (package or self.pkg)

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

    def swipe(self, *args, **kwargs):
        self.swipes += 1


def screen(xml, activity=config.WELFARE_ACTIVITY, pkg=config.APP_PACKAGE):
    return Screen(pkg, activity, xml, parse_nodes(xml))


class GuardTestBase:
    def setUp(self):
        sleep_patch = mock.patch(
            "coinpilot.apps.hema.overlays.welfare_popups.time.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)


class DefaultNoOpTest(GuardTestBase, unittest.TestCase):
    def test_default_rules_only_known_popups_and_unknown_is_noop(self):
        self.assertEqual([rule.key for rule in DEFAULT_WELFARE_POPUP_RULES],
                         ["flip_card_result", "stay_promo"])
        xml = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="限时活动弹窗"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(xml)
        guard = WelfarePopupGuard(device)
        self.assertIsNone(guard.detect())
        self.assertTrue(guard.clear(settle=0.0))
        self.assertEqual(guard.last_cleared_count, 0)
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.taps, [])
        self.assertEqual(device.backs, 0)

    def test_flip_card_result_popup_closed_via_abandon_button(self):
        popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="太幸运了，恭喜你直接翻出",
                 rid="com.dz.hmjc:id/tvTitle"),
            node(text="放弃翻卡", rid="com.dz.hmjc:id/btnStyle2Left",
                 cls="android.widget.Button", clickable=True,
                 bounds="[155,1377][429,1504]"),
            node(text="继续看视频翻十位",
                 rid="com.dz.hmjc:id/btnStyle2Right",
                 cls="android.widget.Button", clickable=True,
                 bounds="[453,1377][925,1504]"),
        )
        device = FakeDevice(popup)
        device.on_click = lambda b: setattr(device, "xml", WELFARE_CLEAN)
        guard = WelfarePopupGuard(device)

        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "flip_card_result")
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        # 只点左侧「放弃翻卡」，绝不点右侧继续看视频
        self.assertEqual(device.clicks, [(155, 1377, 429, 1504)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_stay_promo_popup_over_signin_modal_closed_via_close_rid(self):
        """2027-01-02 0.202 实测：「翻倍任务开启」盖在签到浮层上。

        背景有「立即签到 +N积分」仍要识别成翻倍弹窗（不能整屏当签到浮层
        跳过），只点右上角 iv_stay_close，绝不点「去看内容」。
        """
        from coinpilot.apps.hema.overlays.welfare_popups import (
            is_signin_modal)
        signin_only = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="连续签到得积分"),
            node(text="立即签到 +2888积分", clickable=True,
                 bounds="[156,1581][924,1713]"),
            node(cls="android.widget.Image", clickable=True,
                 bounds="[894,507][966,579]"),
        )
        stay_popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="连续签到得积分"),
            node(text="立即签到 +2888积分", clickable=True,
                 bounds="[156,1581][924,1713]"),
            node(cls="android.widget.Image", clickable=True,
                 bounds="[894,507][966,579]"),
            node(text="看内容领取金币",
                 rid="com.dz.hmjc:id/tv_stay_subtitle",
                 bounds="[411,1014][670,1065]"),
            node(text="3300", rid="com.dz.hmjc:id/tv_stay_gold_num",
                 bounds="[368,1330][632,1476]"),
            node(text="去看内容", rid="com.dz.hmjc:id/tv_stay_sure",
                 clickable=True, bounds="[154,1522][926,1660]"),
            node(rid="com.dz.hmjc:id/iv_stay_close",
                 cls="android.widget.ImageView", clickable=True,
                 bounds="[861,566][965,670]"),
        )
        self.assertTrue(is_signin_modal(screen(signin_only)))
        self.assertFalse(is_signin_modal(screen(stay_popup)))

        device = FakeDevice(stay_popup)
        device.on_click = lambda b: setattr(device, "xml", signin_only)
        guard = WelfarePopupGuard(device)

        match = guard.detect(visual=False)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "stay_promo")
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(861, 566, 965, 670)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_registry_exposes_generic_home_hooks(self):
        device = FakeDevice(WELFARE_CLEAN)
        registry = OverlayRegistry(device)
        self.assertIs(registry.home_popups, registry.welfare_popups)
        self.assertTrue(registry.clear_home_popups(settle=0.0))
        self.assertEqual(registry.home_popups.last_cleared_count, 0)


class DetectAndDismissTest(GuardTestBase, unittest.TestCase):
    def test_rule_hit_closes_labeled_button_and_verifies(self):
        popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="限时福利弹窗"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(popup)
        device.on_click = lambda b: setattr(device, "xml", WELFARE_CLEAN)
        rule = PopupRule(key="entry", xml_anchors=("限时福利弹窗",),
                         close=("label",))
        guard = WelfarePopupGuard(device, rules=(rule,))

        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(900, 300, 980, 380)])
        self.assertEqual(guard.last_cleared_count, 1)

    def test_anonymous_top_right_close_button(self):
        popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="限时福利弹窗"),
            node(cls="android.widget.Image", clickable=True,
                 bounds="[960,290][1030,360]"),
        )
        device = FakeDevice(popup)
        device.on_click = lambda b: setattr(device, "xml", WELFARE_CLEAN)
        rule = PopupRule(key="entry", xml_anchors=("限时福利弹窗",),
                         close=("anonymous",))
        guard = WelfarePopupGuard(device, rules=(rule,))

        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.clicks, [(960, 290, 1030, 360)])

    def test_relative_tap_after_label_ineffective(self):
        popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="限时福利弹窗"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(popup)
        # label 点击无效（文案不消失），relative_tap 才关闭
        device.on_tap = lambda x, y: setattr(device, "xml", WELFARE_CLEAN)
        rule = PopupRule(
            key="entry",
            xml_anchors=("限时福利弹窗",),
            close=("label", "relative_tap"),
            relative_tap=(991 / 1080.0, 387 / 2310.0),
        )
        guard = WelfarePopupGuard(device, rules=(rule,))
        with mock.patch.object(config, "WELFARE_POPUP_VERIFY_TIMEOUT", 0.05), \
                mock.patch("coinpilot.timing.time.sleep"):
            self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(len(device.clicks), 1)
        self.assertEqual(device.taps, [(991, 387)])

    def test_signin_modal_is_excluded(self):
        modal = hierarchy(
            node(text="连续签到得金币"),
            node(text="立即签到 +3888金币", clickable=True,
                 bounds="[156,1581][924,1713]"),
            node(cls="android.widget.Image", clickable=True,
                 bounds="[894,507][966,579]"),
        )
        rule = PopupRule(
            key="signin_like",
            xml_anchors=(config.SIGNIN_MODAL_HINT, config.SIGNIN_CONFIRM_TEXT),
            close=("label", "anonymous", "relative_tap"),
            relative_tap=(0.9, 0.1),
        )
        device = FakeDevice(modal)
        guard = WelfarePopupGuard(device, rules=(rule,))
        self.assertIsNone(guard.detect())
        self.assertTrue(guard.clear(settle=0.0))
        self.assertEqual(guard.last_cleared_count, 0)
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.taps, [])
        self.assertEqual(device.backs, 0)

    def test_unknown_overlay_is_not_clicked_and_captured(self):
        unknown = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="未知活动弹窗"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        device = FakeDevice(unknown)
        incident = mock.Mock()
        guard = WelfarePopupGuard(
            device,
            unknown_detector=lambda s: s.contains_text("未知活动弹窗"),
        )
        self.assertFalse(guard.clear(settle=0.0, visual=False,
                                     incident=incident))
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.taps, [])
        self.assertEqual(device.backs, 0)
        incident.capture.assert_called_once()
        _, kwargs = incident.capture.call_args
        self.assertEqual(kwargs["extra"]["popup_key"], "unknown_popup")

    def test_multiple_popups_closed_sequentially(self):
        first = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="弹窗一"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        second = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="弹窗二"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        rules = (
            PopupRule(key="p1", xml_anchors=("弹窗一",), close=("label",)),
            PopupRule(key="p2", xml_anchors=("弹窗二",), close=("label",)),
        )
        device = FakeDevice(first)
        states = [second, WELFARE_CLEAN]
        device.on_click = lambda b: setattr(device, "xml", states.pop(0))
        guard = WelfarePopupGuard(device, rules=rules)

        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(len(device.clicks), 2)
        self.assertEqual(guard.last_cleared_count, 2)

    def test_max_rounds_bounds_endless_new_popups(self):
        first = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="弹窗一"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        second = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="弹窗二"),
            node(desc="关闭", clickable=True, bounds="[900,300][980,380]"),
        )
        rules = (
            PopupRule(key="p1", xml_anchors=("弹窗一",), close=("label",)),
            PopupRule(key="p2", xml_anchors=("弹窗二",), close=("label",)),
        )
        device = FakeDevice(first)
        device.on_click = lambda b: setattr(device, "xml", second)
        incident = mock.Mock()
        guard = WelfarePopupGuard(device, rules=rules, incident=incident)

        self.assertFalse(guard.clear(settle=0.0, visual=False, max_rounds=1))
        self.assertEqual(guard.last_cleared_count, 1)
        incident.capture.assert_called_once()

    def test_back_disabled_by_default(self):
        popup = hierarchy(node(text="福利中心"), node(text="日常任务"),
                          node(text="弹窗一"))
        rule = PopupRule(key="p1", xml_anchors=("弹窗一",),
                         close=("back",), back_safe=False)
        device = FakeDevice(popup)
        incident = mock.Mock()
        guard = WelfarePopupGuard(device, rules=(rule,), incident=incident)

        self.assertFalse(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.backs, 0)
        incident.capture.assert_called_once()

    def test_back_safe_only_when_stays_in_welfare(self):
        popup = hierarchy(node(text="福利中心"), node(text="日常任务"),
                          node(text="弹窗一"))
        rule = PopupRule(key="p1", xml_anchors=("弹窗一",),
                         close=("back",), back_safe=True)

        safe = FakeDevice(popup)
        safe.on_back = lambda: setattr(safe, "xml", WELFARE_CLEAN)
        guard = WelfarePopupGuard(safe, rules=(rule,))
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(safe.backs, 1)

        unsafe = FakeDevice(popup)
        unsafe.on_back = lambda: (
            setattr(unsafe, "activity", config.HOME_ACTIVITY),
            setattr(unsafe, "xml", hierarchy(
                node(text="剧名", rid=config.DRAMA_NAME_NEW_RID))))
        incident = mock.Mock()
        guard2 = WelfarePopupGuard(unsafe, rules=(rule,), incident=incident)
        self.assertFalse(guard2.clear(settle=0.0, visual=False))
        self.assertEqual(unsafe.backs, 1)
        self.assertIn(rule.key, guard2._back_disabled)
        incident.capture.assert_called_once()

    def test_back_safe_on_main_activity_welfare_tab(self):
        # 3.17+：福利中心在 MainActivity 的「赚钱」tab，按返回后仍在福利中心
        # 文案页面（Activity 一直是 MainActivity），应视为未离开。
        popup = hierarchy(node(text="福利中心"), node(text="日常任务"),
                          node(text="弹窗一"))
        rule = PopupRule(key="p1", xml_anchors=("弹窗一",),
                         close=("back",), back_safe=True)
        device = FakeDevice(popup, activity=config.HOME_ACTIVITY)
        device.on_back = lambda: setattr(device, "xml", WELFARE_CLEAN)
        guard = WelfarePopupGuard(device, rules=(rule,))
        self.assertTrue(guard.clear(settle=0.0, visual=False))
        self.assertEqual(device.backs, 1)

    def test_leaving_welfare_after_close_is_detected(self):
        popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="弹窗一"),
        )
        rule = PopupRule(
            key="p1",
            xml_anchors=("弹窗一",),
            close=("relative_tap",),
            relative_tap=(0.9, 0.2),
        )
        device = FakeDevice(popup)
        incident = mock.Mock()

        def tapped(_x, _y):
            device.activity = config.HOME_ACTIVITY
            device.xml = "<hierarchy/>"

        device.on_tap = tapped
        guard = WelfarePopupGuard(device, rules=(rule,))
        self.assertFalse(guard.clear(settle=0.0, visual=False,
                                     incident=incident))
        self.assertEqual(guard.last_cleared_count, 0)
        incident.capture.assert_called_once()


class NavigatorReNavigationTest(GuardTestBase, unittest.TestCase):
    def test_close_leaving_welfare_re_navigates_from_drama(self):
        popup = hierarchy(
            node(text="福利中心"),
            node(text="日常任务"),
            node(text="弹窗一"),
        )
        device = FakeDevice(popup, activity=config.WELFARE_ACTIVITY)
        rule = PopupRule(key="p1", xml_anchors=("弹窗一",),
                         close=("back",), back_safe=True)
        registry = OverlayRegistry(device)
        guard = WelfarePopupGuard(device, rules=(rule,))
        registry.welfare_popups = guard
        registry.home_popups = guard

        def backed():
            # 返回键把福利中心一起退出了：弹窗消失但页面回到看剧页
            device.activity = config.PLAYER_ACTIVITY
            device.xml = COIN

        def clicked(_bounds):
            device.activity = config.WELFARE_ACTIVITY
            device.xml = WELFARE_CLEAN

        device.on_back = backed
        device.on_click = clicked
        nav = Navigator(device, app=HEMA, overlays=registry)
        with mock.patch("coinpilot.navigator.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"), \
                mock.patch.object(config, "SIGNIN_MAX_SCROLLS", 1):
            self.assertTrue(nav.ensure(ModuleId.WELFARE, timeout=2.0,
                                       restarts=0))
        self.assertEqual(device.backs, 1)
        self.assertEqual(len(device.clicks), 1)
        self.assertEqual(device.restarted, 0)


if __name__ == "__main__":
    unittest.main()
