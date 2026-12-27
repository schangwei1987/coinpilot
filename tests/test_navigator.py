# -*- coding: utf-8 -*-
"""Navigator 测试：识别 → 模块退出策略 → 到达目标。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules, build_views
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.overlays import OverlayRegistry
from coinpilot.modules.base import BaseModule, ModuleMatch
from coinpilot.navigator import Navigator

PKG = "com.kuaishou.nebula"
HOME = "com.kuaishou.nebula.HomeActivity"
AWARD = "com.kuaishou.nebula.commercial.AwardVideoPlayActivity"

COUNTDOWN_RID = "com.kuaishou.nebula.commercial_neo:id/video_countdown"
TASK_CENTER_XML = "<hierarchy><node text=\"日常任务\" bounds=\"[0,0][100,100]\"/></hierarchy>"
AD_XML = ("<hierarchy>"
          "<node text=\"24s后可领取327金币\" resource-id=\"%s\" "
          "bounds=\"[0,0][300,100]\"/>"
          "<node content-desc=\"close_view\" clickable=\"true\" "
          "bounds=\"[900,100][980,180]\"/>"
          "</hierarchy>" % COUNTDOWN_RID)
FEED_XML = ("<hierarchy>"
            "<node content-desc=\"未点赞\" clickable=\"true\" "
            "bounds=\"[900,1800][980,1880]\"/>"
            "<node content-desc=\"去赚钱\" clickable=\"true\" "
            "bounds=\"[700,2200][900,2280]\"/>"
            "</hierarchy>")
POPUP_XML = ("<hierarchy>"
             "<node text=\"限时邀1位好友立得现金\" "
             "bounds=\"[123,928][957,1029]\"/>"
             "<node content-desc=\"关闭\" clickable=\"true\" "
             "bounds=\"[900,300][980,380]\"/>"
             "</hierarchy>")


class FakeDevice:
    def __init__(self, xml, activity=HOME, pkg=PKG):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.backs = 0
        self.clicks = []
        self.launched = 0
        self.restarted = 0

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return 1080, 2310

    def screenshot(self):
        raise AssertionError("导航默认不应截图")

    def is_foreground(self, package=None):
        return self.pkg == (package or PKG)

    def launch(self, package=None, name=None):
        self.launched += 1
        return True

    def restart_app(self, package=None, name=None):
        self.restarted += 1
        self.xml = TASK_CENTER_XML
        return True

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        self.xml = TASK_CENTER_XML

    def tap(self, x, y):
        self.clicks.append((x, y))
        self.xml = TASK_CENTER_XML

    def press_back(self):
        self.backs += 1


class _ActivityModule(BaseModule):
    def __init__(self, module_id, activity_hint, leave_result=False,
                 on_leave=None):
        self.id = module_id
        self.activity_hint = activity_hint
        self.leave_result = leave_result
        self.on_leave = on_leave
        self.leaves = 0

    def detect(self, screen):
        if self.activity_hint in (screen.activity or ""):
            return ModuleMatch(self.id, 80)
        return None

    def leave_step(self, nav):
        self.leaves += 1
        if self.on_leave is not None:
            self.on_leave(nav)
        return self.leave_result


class _FakeApp:
    key = "fake"
    label = "假应用"
    package = "com.fake"
    home_module = "home"
    unknown_module = "other"
    transitional_modules = ()
    home_activity_hint = "FakeHome"
    visual_skip_activity_hints = ()

    def __init__(self, home_mod, target_mod):
        self.home_mod = home_mod
        self.target_mod = target_mod

    def build_modules(self):
        return [self.home_mod, self.target_mod]

    def build_overlays(self, device):
        class Overlays:
            def dismiss_blocking(self, screen=None):
                return False

        return Overlays()

    def build_views(self, device, nav, overlays):
        return {"home": object()}

    def detect_overlays(self, screen):
        return set()


class NavigatorTest(unittest.TestCase):
    def make(self, xml, activity=HOME):
        device = FakeDevice(xml, activity=activity)
        return device, Navigator(device)

    def test_ad_page_leaves_via_close_view(self):
        device, nav = self.make(AD_XML, activity=AWARD)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.leave(ModuleId.TASK_CENTER, timeout=2.0))

        self.assertEqual(device.clicks, [(900, 100, 980, 180)])
        self.assertEqual(device.backs, 0)

    def test_video_feed_leaves_by_start_tab(self):
        device, nav = self.make(FEED_XML)
        with mock.patch("coinpilot.apps.kuaishou.modules.video_feed.time.sleep"), \
                mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.leave(ModuleId.TASK_CENTER, timeout=2.0))

        self.assertEqual(device.clicks, [(700, 2200, 900, 2280)])
        self.assertEqual(device.backs, 0)

    def test_leave_to_feed_stops_at_task_center_without_back(self):
        device, nav = self.make(TASK_CENTER_XML)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertFalse(nav.leave(ModuleId.VIDEO_FEED, timeout=2.0))
        self.assertEqual(device.backs, 0)

    def test_home_transition_waits_instead_of_backing(self):
        # HomeActivity 里没有任何视频流锚点 → OTHER；不能按返回退出应用
        device, nav = self.make("<hierarchy></hierarchy>")
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertFalse(nav.leave(ModuleId.TASK_CENTER, timeout=1.0))
        self.assertEqual(device.backs, 0)

    def test_locked_device_fails_navigation_fast(self):
        device, nav = self.make(TASK_CENTER_XML)
        device.wake_and_unlock = lambda: False
        with mock.patch("coinpilot.navigator.time.sleep") as sleep:
            self.assertFalse(nav.ensure(ModuleId.TASK_CENTER, timeout=5.0,
                                        restarts=0))
        sleep.assert_not_called()

    def test_restart_returns_to_target(self):
        device, nav = self.make(AD_XML, activity=AWARD)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.restart(ModuleId.TASK_CENTER, timeout=2.0))
        self.assertEqual(device.restarted, 1)

    def test_start_page_visual_fallback_counts_as_target(self):
        device = FakeDevice("<hierarchy></hierarchy>", activity="WebViewActivity")
        nav = Navigator(device)

        class FakeCenter:
            def is_start_page(self):
                return True

        nav.center = FakeCenter()
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.leave(ModuleId.TASK_CENTER, timeout=1.0))
        self.assertEqual(device.backs, 0)

    def test_views_are_wired_to_navigator(self):
        device, nav = self.make(AD_XML, activity=AWARD)
        self.assertTrue(nav.view(ModuleId.AD_VIDEO).is_visible())
        self.assertIsNotNone(nav.center)
        self.assertIsNotNone(nav.view(ModuleId.VIDEO_FEED))
        self.assertIsNotNone(nav.view(ModuleId.AD_VIDEO_FEED))

    def test_ad_activity_does_not_use_start_page_visual(self):
        device = FakeDevice(AD_XML, activity=AWARD)
        nav = Navigator(device)

        class FakeCenter:
            def is_start_page(self):
                return True

        nav.center = FakeCenter()
        screen = nav.snapshot()
        match = nav.identify_screen(screen)
        self.assertFalse(nav.at(ModuleId.TASK_CENTER, screen, match))

    def test_navigator_uses_app_package(self):
        class FakeApp:
            key = "fake"
            package = "com.fake"
            label = "假应用"
            home_module = ModuleId.TASK_CENTER
            unknown_module = ModuleId.OTHER
            transitional_modules = (ModuleId.OTHER, ModuleId.ACTIVITY_PAGE)
            home_activity_hint = "FakeHome"
            visual_skip_activity_hints = ()

            def build_modules(self):
                return build_modules()

            def build_overlays(self, device):
                return OverlayRegistry(device)

            def build_views(self, device, nav, overlays):
                return build_views(device, nav, overlays)

            def detect_overlays(self, screen):
                return set()

        device = FakeDevice(TASK_CENTER_XML, pkg="com.fake",
                            activity="com.fake.FakeHome")
        nav = Navigator(device, app=FakeApp())
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.TASK_CENTER, timeout=1.0))
        self.assertEqual(nav.recognizer.overlay_detector(None), set())
        self.assertEqual(device.launched, 0)
        self.assertEqual(device.restarted, 0)

    def test_home_leave_step_false_blocks_leaving_home(self):
        home_mod = _ActivityModule("home", "FakeHome", leave_result=False)
        target_mod = _ActivityModule("target", "FakeTarget")
        app = _FakeApp(home_mod, target_mod)
        device = FakeDevice("<hierarchy/>", activity="com.fake.FakeHome",
                            pkg="com.fake")
        nav = Navigator(device, app=app)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertFalse(nav.leave("target", timeout=2.0))
        self.assertEqual(home_mod.leaves, 1)
        self.assertEqual(target_mod.leaves, 0)
        self.assertEqual(device.backs, 0)

    def test_home_leave_step_true_allows_reaching_target(self):
        def leave_home(nav):
            nav.device.activity = "com.fake.FakeTarget"

        home_mod = _ActivityModule("home", "FakeHome", leave_result=True,
                                   on_leave=leave_home)
        target_mod = _ActivityModule("target", "FakeTarget")
        app = _FakeApp(home_mod, target_mod)
        device = FakeDevice("<hierarchy/>", activity="com.fake.FakeHome",
                            pkg="com.fake")
        nav = Navigator(device, app=app)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.ensure("target", timeout=2.0, restarts=0))
        self.assertEqual(home_mod.leaves, 1)
        self.assertEqual(device.backs, 0)

    def test_home_popup_hooks_prefer_generic_names(self):
        class Guard:
            last_cleared_count = 2

            def detect(self, screen, visual=True):
                return None

        class Overlays(OverlayRegistry):
            def __init__(self, device):
                super().__init__(device)
                self.home_popups = Guard()
                self.calls = 0

            def clear_home_popups(self, screen=None, incident=None):
                self.calls += 1
                return True

            def clear_task_center_popups(self, **kwargs):
                raise AssertionError("应优先使用通用钩子")

        device = FakeDevice(TASK_CENTER_XML)
        overlays = Overlays(device)
        nav = Navigator(device, overlays=overlays)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.TASK_CENTER, timeout=1.0,
                                       restarts=0))
        self.assertEqual(overlays.calls, 1)

    def test_unknown_page_uses_back(self):
        device = FakeDevice(
            "<hierarchy><node text=\"我的收益\" bounds=\"[0,0][100,100]\"/></hierarchy>",
            activity="WebViewActivity")
        # 让设备在按一次返回后回到任务中心
        device.press_back = lambda: (setattr(device, "back_count", 1),
                                     setattr(device, "xml", TASK_CENTER_XML))
        _, nav = device, Navigator(device)
        with mock.patch("coinpilot.apps.kuaishou.modules.activity_page.time.sleep"), \
                mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.leave(ModuleId.TASK_CENTER, timeout=2.0))

    def test_entry_popup_covering_task_center_is_cleared_during_navigation(self):
        # 弹窗盖住起点页锚点 → 识别成 unknown，导航仍应先清弹窗再继续
        device = FakeDevice(POPUP_XML)
        nav = Navigator(device)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.TASK_CENTER, timeout=2.0,
                                       restarts=0))
        self.assertEqual(device.clicks, [(900, 300, 980, 380)])
        self.assertEqual(device.restarted, 0)

    def test_popup_clearing_time_does_not_consume_navigation_timeout(self):
        # 清弹窗耗时 20s，远超 timeout=10s；不计入导航预算才能到达目标页
        class Clock:
            def __init__(self):
                self.now = 1000.0

            def time(self):
                return self.now

            def sleep(self, seconds):
                self.now += max(0.0, seconds or 0.0)

        clock = Clock()

        class Guard:
            last_cleared_count = 0

            def detect(self, screen, visual=True):
                return (object()
                        if "限时邀1位好友" in (screen.xml or "") else None)

        class Overlays(OverlayRegistry):
            def __init__(self, device):
                super().__init__(device)
                self.home_popups = Guard()
                self.calls = 0

            def clear_home_popups(self, screen=None, incident=None):
                self.calls += 1
                if "限时邀1位好友" in self.device.xml:
                    clock.now += 20.0
                    self.device.xml = TASK_CENTER_XML
                    self.home_popups.last_cleared_count = 1
                else:
                    self.home_popups.last_cleared_count = 0
                return True

        device = FakeDevice(POPUP_XML)
        overlays = Overlays(device)
        nav = Navigator(device, overlays=overlays)
        with mock.patch("coinpilot.navigator.time.time",
                        side_effect=clock.time), \
                mock.patch("coinpilot.navigator.time.sleep",
                           side_effect=clock.sleep):
            self.assertTrue(nav.ensure(ModuleId.TASK_CENTER, timeout=10.0,
                                       restarts=0))
        self.assertEqual(device.restarted, 0)
        self.assertGreaterEqual(overlays.calls, 1)

    def test_navigation_timeout_logs_current_page_and_module(self):
        device = FakeDevice("<hierarchy></hierarchy>", activity="WebViewActivity")
        nav = Navigator(device)
        with mock.patch("coinpilot.navigator.time.sleep"), \
                self.assertLogs("coinpilot.navigator", level="INFO") as logs:
            self.assertFalse(nav.leave(ModuleId.TASK_CENTER, timeout=0.3))
        text = "\n".join(logs.output)
        self.assertIn("导航超时，暂未到达 task_center", text)
        self.assertIn("WebViewActivity", text)
        self.assertIn("识别=", text)


if __name__ == "__main__":
    unittest.main()
