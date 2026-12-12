# -*- coding: utf-8 -*-
"""Navigator 测试：识别 → 模块退出策略 → 到达目标。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules, build_views
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.overlays import OverlayRegistry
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


if __name__ == "__main__":
    unittest.main()
