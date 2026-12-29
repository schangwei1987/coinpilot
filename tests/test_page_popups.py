# -*- coding: utf-8 -*-
"""其它页面散落阻断弹窗规则表测试：广告/直播/饭补/走路/抽奖/宝箱选择框。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou.overlays.close_button import CloseButtonOverlay
from coinpilot.apps.kuaishou.overlays.page_popups import (
    AD_POPUP_RULES, AdPopupGuard, LivePopupGuard,
    MEAL_REWARD_POPUP_RULES, MealPopupGuard, WalkPopupGuard,
    LuckyDrawPopupGuard, close_ad_retention)
from coinpilot.apps.kuaishou.overlays.task_center_popups import (
    TaskCenterPopupGuard)
from coinpilot.apps.kuaishou.tasks.watch_hot_drama import WatchHotDramaTask
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
ACTIVITY = "com.yxcorp.gifshow.HomeActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes, pkg=PKG, activity=ACTIVITY):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def normal_screen():
    return make_screen(node("第1集", bounds="[60,2040][200,2100]"))


class FakeDevice:
    def __init__(self, screen, after_click=None, size=(1080, 2340)):
        self.screen = screen
        self.after_click = after_click
        self.size = size
        self.clicks = []
        self.taps = []
        self.backs = 0

    def app_current(self):
        return self.screen.pkg, self.screen.activity

    def dump(self):
        return self.screen.xml

    def window_size(self):
        return self.size

    def screenshot(self):
        raise AssertionError("不应截图")

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if callable(self.after_click):
            self.after_click(bounds)
        elif self.after_click is not None:
            self.screen = self.after_click

    def tap(self, x, y):
        self.taps.append((x, y))

    def press_back(self):
        self.backs += 1


class GuardTestBase(unittest.TestCase):
    def setUp(self):
        sleep_patch = mock.patch(
            "coinpilot.apps.kuaishou.overlays.popup_guard.time.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)


class AdPopupTest(GuardTestBase):
    def test_close_view_rule_closes_retention_popup(self):
        popup = make_screen(node(
            "", desc="close_view", clickable=True,
            bounds="[828,801][924,897]"))
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        close_button = CloseButtonOverlay(device)
        guard = AdPopupGuard(device, close_button=close_button)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(guard.last_cleared, ["ad_retention"])
        self.assertEqual(device.clicks, [(828, 801, 924, 897)])

    def test_helper_closes_retention_popup(self):
        popup = make_screen(node(
            "", desc="close_view", clickable=True,
            bounds="[828,801][924,897]"))
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        close_button = CloseButtonOverlay(device)
        self.assertTrue(close_ad_retention(device, close_button,
                                           screen=popup))
        self.assertEqual(device.clicks, [(828, 801, 924, 897)])

    def test_helper_returns_false_without_popup(self):
        device = FakeDevice(normal_screen())
        close_button = CloseButtonOverlay(device)
        self.assertFalse(close_ad_retention(
            device, close_button, screen=normal_screen()))
        self.assertEqual(device.clicks, [])


class LivePopupTest(GuardTestBase):
    def test_exit_retention_rule_clicks_exit_button(self):
        popup = make_screen(node(
            "退出直播间", clickable=True, bounds="[300,1400][780,1500]"))
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        guard = LivePopupGuard(device)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(guard.last_cleared, ["live_exit_retention"])
        self.assertEqual(device.clicks, [(300, 1400, 780, 1500)])

    def test_no_popup_returns_true_without_action(self):
        device = FakeDevice(normal_screen())
        guard = LivePopupGuard(device)
        self.assertTrue(guard.clear(settle=0.0))
        self.assertEqual(guard.last_cleared_count, 0)
        self.assertEqual(device.clicks, [])


class MealPopupTest(GuardTestBase):
    @staticmethod
    def reward_popup():
        return make_screen(
            node("恭喜获得早饭补贴", bounds="[285,657][795,723]"),
            node("看广告最多再得", bounds="[243,1401][609,1464]"),
            node("", clickable=True, bounds="[480,1563][600,1683]"),
            node("", clickable=True, bounds="[33,168][129,264]"),
            node("", clickable=True, bounds="[852,840][1035,1011]"),
        )

    def test_reward_popup_rule_clicks_centered_x(self):
        popup = self.reward_popup()
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        guard = MealPopupGuard(device, rules=MEAL_REWARD_POPUP_RULES)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(guard.last_cleared, ["meal_reward"])
        self.assertEqual(device.clicks, [(480, 1563, 600, 1683)])

    def test_confirm_rule_requires_clickable_button(self):
        clickable = make_screen(node(
            "开心收下", clickable=True, bounds="[264,1557][816,1749]"))
        device = FakeDevice(clickable, after_click=normal_screen())
        guard = MealPopupGuard(device)
        self.assertTrue(guard.clear(screen=clickable, settle=0.0))
        self.assertEqual(guard.last_cleared, ["meal_confirm"])
        self.assertEqual(device.clicks, [(264, 1557, 816, 1749)])

        unclickable = make_screen(node(
            "开心收下", clickable=False, bounds="[264,1557][816,1749]"))
        self.assertIsNone(MealPopupGuard(None).detect(unclickable))


class WalkPopupTest(GuardTestBase):
    def test_confirm_rule_clicks_ok_button(self):
        popup = make_screen(node(
            "知道了", clickable=True, bounds="[300,1400][780,1500]"))
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        guard = WalkPopupGuard(device)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(guard.last_cleared, ["walk_confirm"])
        self.assertEqual(device.clicks, [(300, 1400, 780, 1500)])


class LuckyDrawPopupTest(GuardTestBase):
    def test_claim_text_clicks_enclosing_clickable_container(self):
        popup = make_screen(
            node("恭喜你", bounds="[0,591][1080,684]"),
            node("", clickable=True, bounds="[200,1500][880,1800]"),
            node("开心收下", clickable=False,
                 bounds="[264,1557][816,1749]"),
        )
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        guard = LuckyDrawPopupGuard(device)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(guard.last_cleared, ["draw_result"])
        self.assertEqual(device.clicks, [(200, 1500, 880, 1800)])

    def test_anonymous_right_top_close_fallback(self):
        popup = make_screen(
            node("", bounds="[0,0][1080,2340]"),
            node("恭喜你", bounds="[0,591][1080,684]"),
            node("", clickable=True, bounds="[900,500][980,580]"),
        )
        normal = normal_screen()
        device = FakeDevice(popup, after_click=normal)
        guard = LuckyDrawPopupGuard(device)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(device.clicks, [(900, 500, 980, 580)])


class TaskCenterChestChoiceTest(GuardTestBase):
    def test_chest_choice_rule_closes_via_label(self):
        popup = make_screen(
            node("请选择宝箱奖励", bounds="[117,711][963,807]"),
            node("关闭弹窗", clickable=True,
                 bounds="[954,648][1029,723]"),
        )
        normal = make_screen(node("日常任务", bounds="[40,977][300,1040]"))
        device = FakeDevice(popup, after_click=normal)
        guard = TaskCenterPopupGuard(device)
        self.assertTrue(guard.clear(screen=popup, settle=0.0, visual=False))
        self.assertEqual(guard.last_cleared, ["chest_choice"])
        self.assertEqual(device.clicks, [(954, 648, 1029, 723)])

    def test_hot_drama_dismiss_blockers_prefers_task_center_guard(self):
        class _Guard:
            def __init__(self):
                self.last_cleared = []
                self.last_cleared_count = 0
                self.calls = []

            def clear(self, **kwargs):
                self.calls.append(kwargs)
                self.last_cleared = ["chest_choice"]
                self.last_cleared_count = 1
                return True

        class _CloseButton:
            def dismiss(self, **kwargs):
                raise AssertionError("规则命中后不应回退到关闭文案兜底")

        guard = _Guard()
        overlays = SimpleNamespace(task_center_popups=guard,
                                   close_button=_CloseButton())
        ctx = SimpleNamespace(nav=SimpleNamespace(overlays=overlays))
        WatchHotDramaTask()._dismiss_blockers(ctx)
        self.assertEqual(len(guard.calls), 1)
        self.assertEqual(guard.last_cleared, ["chest_choice"])


if __name__ == "__main__":
    unittest.main()
