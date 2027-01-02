# -*- coding: utf-8 -*-
"""河马剧场看剧任务：应用档案、模块识别、环形测量与任务循环测试。"""
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema import vision
from coinpilot.apps.hema.modules import AdModule, DramaModule
from coinpilot.apps.hema.modules.ad import looks_like_ad_screen
from coinpilot.apps.hema.modules.welfare import WelfareModule
from coinpilot.apps.hema.modules.drama import DramaView
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.other import OtherModule
from coinpilot.apps.hema.modules.welfare import WelfareView
from coinpilot.apps.hema.overlays.ring import WelfareRingOverlay
from coinpilot.apps.hema.tasks.watch_drama import (WatchDramaTask,
                                                   _page_signature)
from coinpilot.tasks.base import (TaskBlockedError, TaskFailedError,
                                  TaskStatus)
from coinpilot.apps.registry import get_app
from coinpilot.apps.session import AppSession
from coinpilot.cli import build_parser, build_task_params
from coinpilot.device import Device
from coinpilot.modules.base import ModuleMatch
from coinpilot.navigator import Navigator
from coinpilot.screen import Screen, parse_nodes


def make_screen(xml: str, activity: str = "",
                pkg: str = config.APP_PACKAGE, image=None) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml), image)


def node(text: str = "", rid: str = "", bounds: str = "[0,0][10,10]",
         clickable: bool = False) -> str:
    return (f'<node text="{text}" resource-id="{rid}" '
            f'bounds="{bounds}" clickable="{str(clickable).lower()}" />')


def bottom_nav_xml() -> str:
    """3.17+ MainActivity 底部导航：首页 tab 可点击容器 + 赚钱图标。"""
    return (
        node("", "", "[0,2173][216,2340]", clickable=True)
        + node("首页", config.BOTTOM_TAB_RID, "[62,2231][154,2285]")
        + node("", "com.dz.hmjc:id/lv_welfare_bottom", "[460,2173][621,2330]")
    )


class HemaProfileTest(unittest.TestCase):
    def test_registered_and_aliases(self):
        self.assertIs(get_app("hema"), HEMA)
        self.assertIs(get_app("河马"), HEMA)
        self.assertIs(get_app("河马剧场"), HEMA)
        self.assertIs(get_app("hmjc"), HEMA)
        self.assertEqual(HEMA.package, "com.dz.hmjc")
        self.assertIs(HEMA.home_module, ModuleId.WELFARE)

    def test_task_registry(self):
        spec = HEMA.tasks["watch-drama"]
        self.assertEqual(spec.label, "看剧任务")
        self.assertEqual(spec.resume_policy, "always")
        self.assertEqual(spec.max_recoveries, 0)
        self.assertEqual(spec.capture_policy, "on_blocked")
        self.assertIn("max_episodes", spec.param_names())

    def test_session_wires_welfare_view(self):
        session = AppSession(object(), HEMA)
        self.assertIs(session.nav.app, HEMA)
        self.assertEqual(session.nav.home_module, ModuleId.WELFARE)
        self.assertIsInstance(session.center, WelfareView)
        self.assertEqual(session.center.ring.key, "welfare_ring")
        self.assertIsInstance(session.nav.view(ModuleId.DRAMA), DramaView)

    def test_cli_params(self):
        parser = build_parser(HEMA)
        args = parser.parse_args(["--hema-max-episodes", "3",
                                  "--hema-watch-min", "12",
                                  "--hema-missing-grace", "2",
                                  "--hema-ad-wait", "10",
                                  "--hema-max-jumps", "2",
                                  "--hema-max-restarts", "4",
                                  "--hema-full-ring-episodes", "3",
                                  "--hema-max-claim-steps", "1"])
        params = build_task_params(args, HEMA)["watch-drama"]
        self.assertEqual(params["max_episodes"], 3)
        self.assertEqual(params["min_watch_seconds"], 12)
        self.assertEqual(params["missing_grace"], 2)
        self.assertEqual(params["ad_wait"], 10)
        self.assertEqual(params["max_app_jumps"], 2)
        self.assertEqual(params["max_app_restarts"], 4)
        self.assertEqual(params["full_ring_episodes"], 3)
        self.assertEqual(params["max_claim_steps"], 1)
        self.assertEqual(params["max_dead_videos"],
                         config.MAX_DEAD_VIDEOS)


class DramaModuleTest(unittest.TestCase):
    def setUp(self):
        self.module = DramaModule()

    def test_player(self):
        xml = (node("第1集", config.EPISODE_RID)
               + node("", config.WELFARE_RING_RID)
               + node("领1267金币", config.WELFARE_TEXT_RID))
        match = self.module.detect(make_screen(xml, config.PLAYER_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.DRAMA)
        self.assertEqual(match.score, 80)

    def test_player_without_ring_is_not_drama(self):
        # 播放页被广告覆盖时没有金币控件，不能仅凭 Activity 判成看剧页。
        xml = (node("第1集", config.EPISODE_RID)
               + node("领1267金币", config.WELFARE_TEXT_RID))
        self.assertIsNone(
            self.module.detect(make_screen(xml, config.PLAYER_ACTIVITY)))

    def test_home_feed_with_bottom_tabs(self):
        xml = "".join(node(text, config.BOTTOM_TAB_RID)
                      for text in config.BOTTOM_TAB_TEXTS)
        xml += node("剧名", config.DRAMA_NAME_NEW_RID)
        match = self.module.detect(make_screen(xml, config.HOME_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertEqual(match.score, 74)

    def test_home_feed_by_anchor(self):
        xml = node("第1集 简介", config.DRAMA_COLLAPSE_RID)
        match = self.module.detect(make_screen(xml, config.HOME_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertEqual(match.score, 68)

    def test_home_feed_by_coin_widget_only(self):
        # 202 上信息流锚点与底栏文案都可能缺失，只看得到金币控件时也得认出首页。
        xml = (node("", config.WELFARE_CONTAINER_RID, "[860,605][1080,922]")
               + node("", config.WELFARE_RING_RID, "[884,738][1022,876]"))
        match = self.module.detect(make_screen(xml, config.HOME_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.DRAMA)
        self.assertEqual(match.score, 66)

    def test_welfare_center_on_main_activity_is_not_drama(self):
        xml = (node("福利中心", bounds="[0,0][10,10]")
               + node("日常任务", bounds="[0,20][10,30]")
               + "".join(node(text, config.BOTTOM_TAB_RID)
                         for text in config.BOTTOM_TAB_TEXTS))
        self.assertIsNone(
            self.module.detect(make_screen(xml, config.HOME_ACTIVITY)))

    def test_other_activities_are_not_drama(self):
        xml = node("领1267金币", config.WELFARE_TEXT_RID)
        for activity in (config.WELFARE_ACTIVITY, config.WEB_ACTIVITY,
                         config.SPLASH_ACTIVITY_HINT,
                         "com.bytedance.sdk.openadsdk.RewardVideoActivity"):
            self.assertIsNone(
                self.module.detect(make_screen(xml, activity)),
                activity)

    def test_other_package_is_not_drama(self):
        xml = node("第1集", config.EPISODE_RID)
        self.assertIsNone(self.module.detect(
            make_screen(xml, config.PLAYER_ACTIVITY, pkg="com.kwai.theater")))

    def test_empty_screen(self):
        self.assertIsNone(self.module.detect(None))


class _ModuleDevice:
    def __init__(self, activity=config.PLAYER_ACTIVITY, xml="",
                 pkg=config.APP_PACKAGE):
        self.pkg = pkg
        self.activity = activity
        self.xml = xml
        self.clicks = []
        self.backs = 0
        self.on_click = None

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.on_click is not None:
            self.on_click(bounds)

    def press_back(self):
        self.backs += 1


class _ModuleNav:
    def __init__(self, device, module=ModuleId.DRAMA):
        self.device = device
        self.module = module
        self.overlays = type(
            "O", (), {"welfare_ring": WelfareRingOverlay(device)})()

    def snapshot(self):
        return make_screen(self.device.xml, self.device.activity,
                           self.device.pkg)

    def identify_screen(self, screen):
        return ModuleMatch(self.module, 80)


class DramaLeaveStepTest(unittest.TestCase):
    COIN = node("领1267金币", config.WELFARE_TEXT_RID,
                "[861,850][1044,910]", clickable=True)

    def test_clicks_coin_and_enters_welfare(self):
        device = _ModuleDevice(config.PLAYER_ACTIVITY, self.COIN)

        def clicked(_bounds):
            device.activity = config.WELFARE_ACTIVITY
            device.xml = node("福利中心") + node("日常任务")

        device.on_click = clicked
        module = DramaModule()
        nav = _ModuleNav(device, ModuleId.DRAMA)

        self.assertTrue(module.leave_step(nav))
        self.assertEqual(device.clicks, [(861, 850, 1044, 910)])
        self.assertEqual(device.backs, 0)

    def test_missing_coin_returns_false_without_click(self):
        device = _ModuleDevice(config.PLAYER_ACTIVITY, "<hierarchy/>")
        module = DramaModule()
        nav = _ModuleNav(device, ModuleId.DRAMA)

        self.assertFalse(module.leave_step(nav))
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.backs, 0)

    def test_click_without_reaction_cools_down(self):
        device = _ModuleDevice(config.PLAYER_ACTIVITY, self.COIN)
        module = DramaModule()
        nav = _ModuleNav(device, ModuleId.DRAMA)

        with mock.patch.object(config, "WELFARE_ENTER_WAIT", 0.01), \
                mock.patch("coinpilot.timing.time.sleep"):
            self.assertFalse(module.leave_step(nav))
            self.assertFalse(module.leave_step(nav))

        self.assertEqual(len(device.clicks), 1)
        self.assertEqual(device.backs, 0)

    def test_does_not_click_when_not_drama_or_foreign_app(self):
        module = DramaModule()
        device = _ModuleDevice(config.PLAYER_ACTIVITY, self.COIN)
        nav = _ModuleNav(device, ModuleId.OTHER)
        self.assertFalse(module.leave_step(nav))
        self.assertEqual(device.clicks, [])

        foreign = _ModuleDevice(config.PLAYER_ACTIVITY, self.COIN,
                                pkg="com.example.other")
        nav = _ModuleNav(foreign, ModuleId.DRAMA)
        self.assertFalse(module.leave_step(nav))
        self.assertEqual(foreign.clicks, [])

    def test_clicks_welfare_tab_into_main_activity_welfare(self):
        # 3.17+：点底部「赚钱」tab 后 Activity 不变，仍是 MainActivity，
        # 靠页面文案判断已进入福利中心。
        tab = node("", "com.dz.hmjc:id/lv_welfare_bottom",
                   "[460,2173][621,2330]")
        device = _ModuleDevice(config.HOME_ACTIVITY, tab)

        def clicked(_bounds):
            device.xml = (node("福利中心") + node("日常任务")
                          + node("看剧领金币 3422") + tab)

        device.on_click = clicked
        module = DramaModule()
        nav = _ModuleNav(device, ModuleId.DRAMA)

        with mock.patch.object(config, "WELFARE_ENTER_WAIT", 0.5), \
                mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"):
            self.assertTrue(module.leave_step(nav))
        self.assertEqual(device.clicks, [(460, 2173, 621, 2330)])
        self.assertEqual(device.backs, 0)


class _NavDevice:
    def __init__(self, activity, xml):
        self.pkg = config.APP_PACKAGE
        self.activity = activity
        self.xml = xml
        self.clicks = []
        self.backs = 0
        self.launched = 0
        self.restarted = 0
        self.on_click = None
        self.on_back = None

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return 1080, 2310

    def screenshot(self):
        raise AssertionError("导航默认不应截图")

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
        self.clicks.append((x, y))

    def press_back(self):
        self.backs += 1
        if self.on_back is not None:
            self.on_back()


class HemaBidirectionalNavigationTest(unittest.TestCase):
    COIN = (node("领1267金币", config.WELFARE_TEXT_RID,
                 "[861,850][1044,910]", clickable=True)
            + node("", config.WELFARE_RING_RID, "[884,738][1022,876]"))
    WELFARE_XML = node("福利中心") + node("日常任务")

    def test_navigates_from_drama_to_welfare_by_coin(self):
        device = _NavDevice(config.PLAYER_ACTIVITY, self.COIN)

        def clicked(_bounds):
            device.activity = config.WELFARE_ACTIVITY
            device.xml = self.WELFARE_XML

        device.on_click = clicked
        nav = Navigator(device, app=HEMA)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.WELFARE, timeout=2.0,
                                       restarts=0))
        self.assertEqual(device.clicks, [(861, 850, 1044, 910)])
        self.assertEqual(device.backs, 0)

    def test_navigates_from_welfare_to_drama_by_back(self):
        device = _NavDevice(config.WELFARE_ACTIVITY, self.WELFARE_XML)

        def backed():
            device.activity = config.PLAYER_ACTIVITY
            device.xml = self.COIN

        device.on_back = backed
        nav = Navigator(device, app=HEMA)
        with mock.patch("coinpilot.navigator.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.DRAMA, timeout=2.0,
                                       restarts=0))
        self.assertEqual(device.backs, 1)
        self.assertEqual(device.clicks, [])

    def test_open_only_lands_on_welfare_from_drama(self):
        device = _NavDevice(config.PLAYER_ACTIVITY, self.COIN)

        def clicked(_bounds):
            device.activity = config.WELFARE_ACTIVITY
            device.xml = self.WELFARE_XML

        device.on_click = clicked
        nav = Navigator(device, app=HEMA)
        with mock.patch("coinpilot.navigator.time.sleep"):
            self.assertTrue(nav.ensure(timeout=2.0, restarts=0))
        self.assertIs(nav.home_module, ModuleId.WELFARE)

    def test_main_activity_welfare_tab_bidirectional(self):
        # 3.17+：首页与福利中心都是 MainActivity，靠底栏 tab 切换。
        home_xml = (node("剧名", config.DRAMA_NAME_NEW_RID)
                    + bottom_nav_xml())
        welfare_xml = (node("福利中心") + node("日常任务")
                       + node("看剧领金币 3422") + bottom_nav_xml())
        device = _NavDevice(config.HOME_ACTIVITY, home_xml)

        def clicked(bounds):
            if bounds == (460, 2173, 621, 2330):
                device.xml = welfare_xml
            elif bounds == (0, 2173, 216, 2340):
                device.xml = home_xml

        device.on_click = clicked
        nav = Navigator(device, app=HEMA)
        with mock.patch("coinpilot.navigator.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"):
            self.assertTrue(nav.ensure(ModuleId.WELFARE, timeout=2.0,
                                       restarts=0))
            self.assertTrue(nav.ensure(ModuleId.DRAMA, timeout=2.0,
                                       restarts=0))
        self.assertEqual(device.clicks, [(460, 2173, 621, 2330),
                                         (0, 2173, 216, 2340)])
        self.assertEqual(device.backs, 0)


class OtherModuleTest(unittest.TestCase):
    def setUp(self):
        self.module = OtherModule()

    def _leave(self, screen):
        nav = type("N", (), {})()
        nav.snapshot = lambda: screen
        nav.device = FakeDevice()
        with mock.patch("coinpilot.apps.hema.modules.other.time.sleep"):
            result = self.module.leave_step(nav)
        return result, nav.device.backs

    def test_other_package_does_not_press_back(self):
        screen = make_screen("<hierarchy/>", "SomeActivity",
                             pkg="com.example.other")
        self.assertEqual(self._leave(screen), (False, 0))

    def test_splash_and_player_transitions_wait(self):
        for activity in (config.SPLASH_ACTIVITY_HINT, config.PLAYER_ACTIVITY):
            screen = make_screen("<hierarchy/>", activity)
            self.assertEqual(self._leave(screen), (False, 0), activity)

    def test_home_feed_waits(self):
        screen = make_screen("<hierarchy/>", config.HOME_ACTIVITY)
        self.assertEqual(self._leave(screen), (False, 0))

    def test_welfare_center_on_main_activity_clicks_home_tab(self):
        # 3.17+ 福利中心是 MainActivity 的 tab，按返回无效，要点首页 tab。
        xml = node("福利中心") + node("日常任务") + bottom_nav_xml()
        screen = make_screen(xml, config.HOME_ACTIVITY)
        nav = type("N", (), {})()
        nav.snapshot = lambda: screen
        nav.device = FakeDevice()
        with mock.patch("coinpilot.apps.hema.modules.other.time.sleep"):
            self.assertTrue(self.module.leave_step(nav))
        self.assertEqual(nav.device.clicks, [(0, 2173, 216, 2340)])
        self.assertEqual(nav.device.backs, 0)

    def test_welfare_activity_presses_back(self):
        screen = make_screen("<hierarchy/>", config.WELFARE_ACTIVITY)
        self.assertEqual(self._leave(screen), (True, 1))


class RingOverlayTest(unittest.TestCase):
    def setUp(self):
        self.overlay = WelfareRingOverlay(object())

    def test_find_circle_progress(self):
        xml = (node("", config.WELFARE_RING_RID, "[884,738][1022,876]")
               + node("领1267金币", config.WELFARE_TEXT_RID))
        widget = self.overlay.find(make_screen(xml))
        self.assertIsNotNone(widget)
        self.assertEqual(widget.bounds, (884, 738, 1022, 876))
        self.assertEqual(widget.text, "领1267金币")

    def test_find_bkg_fallback(self):
        xml = node("", config.WELFARE_BKG_RID, "[10,10][20,20]")
        widget = self.overlay.find(make_screen(xml))
        self.assertIsNotNone(widget)
        self.assertEqual(widget.bounds, (10, 10, 20, 20))

    def test_missing_widget(self):
        self.assertIsNone(self.overlay.find(make_screen("<hierarchy/>")))
        self.assertFalse(self.overlay.detect(make_screen("<hierarchy/>")))

    def test_rid_suffix_tolerated(self):
        xml = node("", "other.pkg:id/circle_progress", "[1,2][3,4]")
        self.assertIsNotNone(self.overlay.find(make_screen(xml)))

    def test_no_yellow_is_marked_not_visible(self):
        # 被遮罩/弹窗压暗时测不到黄色，不能当成真实 0° 的环。
        xml = node("", config.WELFARE_RING_RID, "[40,40][160,160]")
        image = Image.new("RGB", (200, 200), (30, 30, 30))
        screen = make_screen(xml, config.PLAYER_ACTIVITY, image=image)
        result = self.overlay.progress(screen)
        self.assertIsNotNone(result)
        self.assertFalse(result.visible)


def _ring_image(progress: int, box=(40, 40, 160, 160),
                occluded=(130, 230)) -> Image.Image:
    """合成金币控件：黑底 + 黄色圆弧 + 红色礼包遮挡。"""
    img = Image.new("RGB", (200, 200), (30, 30, 30))
    draw = ImageDraw.Draw(img)
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    radius = (x2 - x1) / 2
    inset = 4
    if progress > 0:
        draw.arc(
            (cx - radius + inset, cy - radius + inset,
             cx + radius - inset, cy + radius - inset),
            start=-90, end=-90 + progress,
            fill=(254, 208, 94), width=7)
    draw.pieslice(
        (cx - radius * 1.08, cy - radius * 1.08,
         cx + radius * 1.08, cy + radius * 1.08),
        start=occluded[0] - 90, end=occluded[1] - 90,
        fill=(255, 40, 60))
    return img


class VisionTest(unittest.TestCase):
    BOX = (40, 40, 160, 160)

    def test_clear_progress(self):
        for expected in (10, 90, 245, 300):
            result = vision.measure_coin_ring(
                _ring_image(expected), self.BOX)
            self.assertIsNotNone(result, expected)
            self.assertLessEqual(abs(result.degrees - expected), 5,
                                 (expected, result))
            self.assertFalse(result.uncertain, (expected, result))

    def test_full_ring(self):
        result = vision.measure_coin_ring(_ring_image(360), self.BOX)
        self.assertEqual(result.degrees, 360)
        self.assertFalse(result.uncertain)

    def test_hidden_end_is_uncertain(self):
        for expected in (133, 180, 229):
            result = vision.measure_coin_ring(
                _ring_image(expected), self.BOX)
            self.assertIsNotNone(result)
            self.assertTrue(result.uncertain, (expected, result))
            self.assertGreaterEqual(result.degrees,
                                    config.RING_OCCLUDED_START - 5)

    def test_no_yellow_returns_none(self):
        self.assertIsNone(vision.measure_coin_ring(
            Image.new("RGB", (200, 200), (30, 30, 30)), self.BOX))

    def test_hits_merge_small_gap(self):
        hits = [False] * 360
        for i in list(range(0, 11)) + list(range(13, 51)):
            hits[i] = True
        result = vision.measure_ring_hits(hits)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result.degrees, 50)
        self.assertFalse(result.uncertain)

    def test_hits_cross_occlusion(self):
        hits = [False] * 360
        for i in range(0, 130):
            hits[i] = True
        for i in range(230, 245):
            hits[i] = True
        result = vision.measure_ring_hits(hits)
        self.assertEqual(result.degrees, 245)
        self.assertFalse(result.uncertain)

    def test_hits_stops_at_occlusion(self):
        hits = [False] * 360
        for i in range(0, 130):
            hits[i] = True
        result = vision.measure_ring_hits(hits)
        self.assertEqual(result.degrees, 130)
        self.assertTrue(result.uncertain)

    def test_hits_ignore_far_noise(self):
        hits = [False] * 360
        for i in range(0, 130):
            hits[i] = True
        for i in range(288, 295):
            hits[i] = True
        result = vision.measure_ring_hits(hits)
        self.assertEqual(result.degrees, 130)
        self.assertTrue(result.uncertain)

    def test_hits_full(self):
        result = vision.measure_ring_hits([True] * 360)
        self.assertEqual(result.degrees, 360)

    def test_hits_empty(self):
        self.assertIsNone(vision.measure_ring_hits([False] * 360))


class AdModuleTest(unittest.TestCase):
    def setUp(self):
        self.module = AdModule()

    def test_pangle_activity(self):
        screen = make_screen(
            "<hierarchy/>",
            "com.bytedance.sdk.openadsdk.RewardVideoActivity")
        match = self.module.detect(screen)
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.AD)
        self.assertGreaterEqual(match.score, 85)

    def test_in_feed_ad_without_ring(self):
        xml = node("跳过 5") + node("查看详情")
        match = self.module.detect(make_screen(xml, config.HOME_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.AD)

    def test_normal_drama_with_ring_is_not_ad(self):
        xml = (node("", config.WELFARE_RING_RID)
               + node("查看详情"))
        self.assertIsNone(
            self.module.detect(make_screen(xml, config.HOME_ACTIVITY)))

    def test_other_package_is_not_ad(self):
        screen = make_screen(node("跳过"), config.HOME_ACTIVITY,
                             pkg="com.ss.android.ugc.aweme.lite")
        self.assertIsNone(self.module.detect(screen))

    def test_welfare_page_with_ad_task_card_is_not_ad(self):
        # 真机现场：福利中心列表里嵌着「下载并浏览…」广告任务行，带
        # tv_sky_text/「广告」文案；不能把福利中心识别成广告页按返回退出。
        xml = (node("福利中心") + node("日常任务")
               + node("广告", "com.dz.hmjc:id/tv_sky_text")
               + node("下载并浏览火龙免费漫剧",
                      "com.dz.hmjc:id/tv_title")
               + node("去完成", "com.dz.hmjc:id/tv_task_action"))
        welfare_screen = make_screen(xml, config.WELFARE_ACTIVITY)
        self.assertIsNone(self.module.detect(welfare_screen))
        self.assertFalse(looks_like_ad_screen(welfare_screen))
        self.assertIs(WelfareModule().detect(welfare_screen).module,
                      ModuleId.WELFARE)

        web_screen = make_screen(xml, config.WEB_ACTIVITY)
        self.assertIsNone(self.module.detect(web_screen))
        self.assertFalse(looks_like_ad_screen(web_screen))

        # 3.17+：同一福利中心内嵌在 MainActivity 的「赚钱」tab 里。
        main_screen = make_screen(xml + bottom_nav_xml(),
                                  config.HOME_ACTIVITY)
        self.assertIsNone(self.module.detect(main_screen))
        self.assertFalse(looks_like_ad_screen(main_screen))
        self.assertIs(WelfareModule().detect(main_screen).module,
                      ModuleId.WELFARE)

    def test_leave_step_presses_back(self):
        nav = type("N", (), {})()
        nav.device = FakeDevice()
        with mock.patch("coinpilot.apps.hema.modules.ad.time.sleep"):
            self.assertTrue(self.module.leave_step(nav))
        self.assertEqual(nav.device.backs, 1)
        self.assertEqual(nav.device.swipes, 0)

    def test_beizi_landing_activity(self):
        screen = make_screen(
            "<hierarchy/>",
            "com.beizi.ad.v2.activity.BeiZiLandingPageActivity")
        match = self.module.detect(screen)
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.AD)

    def test_in_feed_native_ad_on_player_without_ring(self):
        # 2026-12-16 真机现场：播放页被原生广告覆盖，Activity 不变，
        # 出现 cl_ad_container / tv_slide_up 等容器和「广告/点击查看」文案。
        base = (node("", "com.dz.hmjc:id/cl_ad_container")
                + node("广告", "com.dz.hmjc:id/tv_sky_text")
                + node("VIP免广告", "com.dz.hmjc:id/llOpenVip")
                + node("免20分钟广告", "com.dz.hmjc:id/llRewardAd")
                + node("上滑继续观看短剧", "com.dz.hmjc:id/tv_slide_up")
                + node("点击查看", "com.dz.hmjc:id/tv_bottom_btn"))
        reward = (node("", "com.dz.hmjc:id/coinDropTaskComp")
                  + node("只领 105金币",
                         "com.dz.hmjc:id/onlyClaimButton")
                  + node("点击查看领 211金币",
                         "com.dz.hmjc:id/primaryButtonText"))
        for xml in (base, base + reward):
            screen = make_screen(xml, config.PLAYER_ACTIVITY)
            match = self.module.detect(screen)
            self.assertIsNotNone(match)
            self.assertIs(match.module, ModuleId.AD)
            self.assertIsNone(DramaModule().detect(screen))

    def test_in_feed_native_ad_by_text_only(self):
        xml = (node("广告") + node("点击查看")
               + node("上滑继续观看短剧"))
        match = self.module.detect(
            make_screen(xml, config.PLAYER_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.AD)

    def test_in_feed_ad_beats_drama_in_recognizer(self):
        xml = (node("", "com.dz.hmjc:id/cl_ad_container")
               + node("广告", "com.dz.hmjc:id/tv_sky_text")
               + node("上滑继续观看短剧",
                      "com.dz.hmjc:id/tv_slide_up"))
        screen = make_screen(xml, config.PLAYER_ACTIVITY)
        from coinpilot.apps.hema.modules import OtherModule
        from coinpilot.runtime.recognizer import Recognizer
        recognizer = Recognizer(
            object(), [AdModule(), DramaModule(), OtherModule()],
            overlay_detector=lambda s: set(),
            unknown_module=ModuleId.OTHER)
        match = recognizer.identify_screen(screen)
        self.assertIs(match.module, ModuleId.AD)

    def test_native_ad_markers_with_ring_stay_drama(self):
        xml = (node("", config.WELFARE_RING_RID)
               + node("", "com.dz.hmjc:id/cl_ad_container")
               + node("VIP免广告"))
        screen = make_screen(xml, config.PLAYER_ACTIVITY)
        self.assertIsNone(self.module.detect(screen))
        match = DramaModule().detect(screen)
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.DRAMA)


class NavigatorSwipeTest(unittest.TestCase):
    """共享上滑保护：任何一次上滑前/后都确认还在本应用。"""

    def _nav(self, foreground_seq):
        device = mock.Mock()
        device.is_foreground.side_effect = list(foreground_seq)
        device.app_current.return_value = (
            "com.ss.android.ugc.aweme.lite", "BulletContainerActivity")
        app = mock.Mock()
        app.label = "河马剧场"
        app.package = config.APP_PACKAGE

        nav = Navigator.__new__(Navigator)
        nav.device = device
        nav.app = app
        nav.home_module = ModuleId.DRAMA
        nav.ensure = mock.Mock(return_value=True)
        return nav, device

    def test_swipe_inside_app(self):
        nav, device = self._nav([True, True])
        self.assertTrue(nav.swipe_up_in_app(settle=0))
        device.swipe_up.assert_called_once()
        device.launch.assert_not_called()

    def test_not_foreground_before_swipe(self):
        nav, device = self._nav([False])
        self.assertFalse(nav.swipe_up_in_app(settle=0))
        device.swipe_up.assert_not_called()
        device.launch.assert_called_once_with(
            config.APP_PACKAGE, name="河马剧场")

    def test_jumped_after_swipe(self):
        nav, device = self._nav([True, False])
        self.assertFalse(nav.swipe_up_in_app(settle=0))
        device.swipe_up.assert_called_once()
        device.launch.assert_called_once_with(
            config.APP_PACKAGE, name="河马剧场")
        self.assertEqual(
            nav.last_swipe_jump,
            ("com.ss.android.ugc.aweme.lite", "BulletContainerActivity"))

    def test_not_foreground_before_swipe_records_target(self):
        nav, device = self._nav([False])
        self.assertFalse(nav.swipe_up_in_app(settle=0))
        device.swipe_up.assert_not_called()
        self.assertEqual(
            nav.last_swipe_jump,
            ("com.ss.android.ugc.aweme.lite", "BulletContainerActivity"))

    def test_same_package_landing_page_is_not_jump(self):
        # 201 现场：上滑后 is_foreground 瞬时返回 False，但 app_current 显示
        # 仍在河马包内（BeiZiLandingPageActivity），不应拉回/计为跳转。
        nav, device = self._nav([True, False])
        device.app_current.return_value = (
            config.APP_PACKAGE,
            "com.beizi.ad.v2.activity.BeiZiLandingPageActivity")
        self.assertTrue(nav.swipe_up_in_app(settle=0))
        device.swipe_up.assert_called_once()
        device.launch.assert_not_called()
        self.assertIsNone(nav.last_swipe_jump)

    def test_swipe_ratios_are_forwarded(self):
        nav, device = self._nav([True, True])
        nav.swipe_up_in_app(settle=0, start_ratio=0.6, end_ratio=0.22,
                            x_range=(0.35, 0.65),
                            duration_range=(0.18, 0.45))
        device.swipe_up.assert_called_once_with(
            start_ratio=0.6, end_ratio=0.22,
            x_range=(0.35, 0.65), duration_range=(0.18, 0.45))


class DeviceSwipeTest(unittest.TestCase):
    """手势随机化：起点/终点/时长都在安全区间内。"""

    def test_swipe_up_ranges_are_respected(self):
        device = Device.__new__(Device)
        device.window_size = lambda: (1000, 2000)
        calls = []
        device.swipe = lambda x1, y1, x2, y2, duration=0.25: calls.append(
            (x1, y1, x2, y2, duration))

        for _ in range(20):
            device.swipe_up(start_ratio=(0.56, 0.68),
                            end_ratio=(0.12, 0.24),
                            x_range=(0.35, 0.65),
                            duration_range=(0.18, 0.45))

        self.assertEqual(len(calls), 20)
        for x1, y1, x2, y2, duration in calls:
            self.assertTrue(350 <= x1 <= 650, (x1, y1))
            self.assertTrue(1120 <= y1 <= 1360, (x1, y1))
            self.assertTrue(240 <= y2 <= 480, (x2, y2))
            self.assertLess(y2, y1)
            self.assertLessEqual(abs(x2 - x1), 20)
            self.assertTrue(0.18 <= duration <= 0.45, duration)


class WebViewAccessibilityTest(unittest.TestCase):
    """Android 10 WebView 需要启动参数才暴露 H5 DOM。"""

    def _device(self, existing: str = ""):
        device = Device.__new__(Device)
        device._adb_shell = mock.Mock(
            side_effect=lambda cmd, timeout=None: (
                existing if cmd[0] == "sh" and "cat " in cmd[2] else ""))
        device.force_stop = mock.Mock()
        return device

    def test_writes_flag_and_restarts_package(self):
        device = self._device()
        changed = device.ensure_webview_accessibility(
            packages=("com.dz.hmjc",))

        self.assertTrue(changed)
        device.force_stop.assert_called_once_with("com.dz.hmjc")
        write_cmd = device._adb_shell.call_args_list[1][0][0][2]
        self.assertIn("/data/local/tmp/webview-command-line", write_cmd)
        import base64
        encoded = write_cmd.split()[1]
        self.assertEqual(base64.b64decode(encoded).decode("utf-8").strip(),
                         "--force-renderer-accessibility")

    def test_existing_flag_is_idempotent(self):
        device = self._device(
            existing="--force-renderer-accessibility\n")
        changed = device.ensure_webview_accessibility(
            packages=("com.dz.hmjc",))

        self.assertFalse(changed)
        device.force_stop.assert_not_called()
        self.assertEqual(device._adb_shell.call_count, 1)

    def test_keeps_other_existing_flags(self):
        device = self._device(existing="--foo\n--bar\n")
        self.assertTrue(device.ensure_webview_accessibility())
        write_cmd = device._adb_shell.call_args_list[1][0][0][2]
        import base64
        content = base64.b64decode(write_cmd.split()[1]).decode("utf-8")
        self.assertEqual(content, "--foo\n--bar\n"
                                   "--force-renderer-accessibility\n")


class FakeScreen:
    def __init__(self, pkg=config.APP_PACKAGE,
                 activity=config.HOME_ACTIVITY):
        self.pkg = pkg
        self.activity = activity


class FakeRing:
    def __init__(self, finds, progresses):
        self.finds = iter(finds)
        self.progresses = iter(progresses)

    def find(self, screen=None):
        return object() if next(self.finds) else None

    def progress(self, screen):
        value = next(self.progresses)
        if value is None:
            return None
        if isinstance(value, vision.RingProgress):
            return value
        return vision.RingProgress(value)


class FakeDevice:
    def __init__(self):
        self.swipes = 0
        self.backs = 0
        self.clicks = []
        self.swipe_kwargs = []
        self.launches = 0
        self.nav = None
        self.back_module = None

    def swipe_up(self, **kwargs):
        self.swipes += 1
        self.swipe_kwargs.append(kwargs)

    def launch(self, package, name=None):
        self.launches += 1
        if self.nav is not None:
            self.nav.pkg = package
        return True

    def click_bounds(self, bounds):
        self.clicks.append(bounds)

    def press_back(self):
        self.backs += 1
        if self.nav is not None and self.back_module is not None:
            self.nav.module = self.back_module


class FakeIncident:
    def __init__(self):
        self.calls = []

    def capture(self, reason, task="", item_id="", extra=None, **kwargs):
        self.calls.append({"reason": reason, "extra": extra, "task": task})
        return "fake/incident"


class FakeNav:
    def __init__(self, ring, module=ModuleId.DRAMA, ensure_ok=True,
                 pkg=config.APP_PACKAGE, swipe_ok=True,
                 swipe_module=None, restart_ok=True):
        self.ring = ring
        self.module = module
        self.ensure_ok = ensure_ok
        self.pkg = pkg
        self.swipe_ok = swipe_ok
        self.swipe_module = swipe_module
        self.restart_ok = restart_ok
        self.ensure_calls = 0
        self.ensure_targets = []
        self.restart_calls = 0
        self.device = None
        self.overlays = type("O", (), {"welfare_ring": ring})()

    def snapshot(self):
        return FakeScreen(self.pkg)

    def identify(self):
        return ModuleMatch(self.module,
                           80 if self.module is ModuleId.DRAMA else 0)

    def identify_screen(self, screen):
        module = (self.module if screen.pkg == config.APP_PACKAGE
                  else ModuleId.OTHER)
        return ModuleMatch(module, 80 if module is ModuleId.DRAMA else 0)

    def overlay(self, key):
        if key != "welfare_ring":
            raise KeyError(key)
        return self.ring

    def wait_module(self, *ids, timeout=0):
        return self.identify() if self.module in ids else None

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensure_calls += 1
        self.ensure_targets.append(target)
        if self.ensure_ok:
            self.module = target if target is not None else self.module
            self.pkg = config.APP_PACKAGE
        return self.ensure_ok

    def swipe_up_in_app(self, **kwargs):
        if self.swipe_ok and self.swipe_module is not None:
            self.module = self.swipe_module
        if self.device is not None and self.swipe_ok:
            self.device.swipe_up(**kwargs)
        return self.swipe_ok

    def restart(self, target=None, timeout=None):
        self.restart_calls += 1
        if self.restart_ok:
            self.module = target if target is not None else self.module
            self.pkg = config.APP_PACKAGE
        return self.restart_ok


class FakeCtx:
    def __init__(self, nav, incident=None):
        self.nav = nav
        self.device = FakeDevice()
        nav.device = self.device
        self.device.nav = nav
        self.incident = incident
        self.center = None

    def progress(self, label=""):
        return None


def make_task(**kwargs) -> WatchDramaTask:
    defaults = dict(min_watch_seconds=0, max_watch_seconds=0,
                    sample_interval_min=0, sample_interval_max=0,
                    min_samples=2, max_samples=2,
                    max_dead_videos=5, max_missing_videos=5,
                    epsilon=3.0, max_episodes=0, max_minutes=0,
                    post_swipe_min=0, post_swipe_max=0,
                    outside_wait=0, settle_seconds=0,
                    missing_grace=0, ad_wait=10, max_app_jumps=5,
                    max_app_restarts=5, full_ring_episodes=2,
                    max_claim_steps=30, grace_interval=0, ad_settle=0,
                    ad_back_interval=0, max_ad_backs=config.MAX_AD_BACKS,
                    full_enter_timeout=0)
    defaults.update(kwargs)
    return WatchDramaTask(**defaults)


class WatchDramaTaskTest(unittest.TestCase):
    TEEN_POPUP_XML = (
        node("青少年模式", bounds="[300,1500][780,1560]")
        + node("开启青少年模式", clickable=True,
               bounds="[372,1993][708,2051]")
        + node("我知道了", clickable=True, bounds="[161,2109][919,2236]")
        + node("", config.WELFARE_RING_RID, "[884,738][1022,876]")
    )
    DRAMA_CLEAN_XML = (
        node("", config.WELFARE_RING_RID, "[884,738][1022,876]")
        + node("新西游历险记第二季", config.DRAMA_NAME_NEW_RID)
    )

    def test_teen_mode_popup_is_dismissed_and_continue(self):
        popup = make_screen(self.TEEN_POPUP_XML, config.HOME_ACTIVITY)
        clean = make_screen(self.DRAMA_CLEAN_XML, config.HOME_ACTIVITY)
        ring = FakeRing([True, True], [10, 20])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(side_effect=[popup, clean, clean, clean])
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        task = make_task(max_episodes=1)
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        ctx.device.click_bounds.assert_called_once_with(
            (161, 2109, 919, 2236))
        self.assertEqual(task._episodes, 1)
        self.assertEqual(ctx.device.swipes, 0)

    def test_teen_mode_popup_unclosable_blocks(self):
        popup = make_screen(self.TEEN_POPUP_XML, config.HOME_ACTIVITY)
        ring = FakeRing([], [])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(side_effect=[popup, popup])
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"):
            with self.assertRaises(TaskBlockedError) as raised:
                make_task().run(ctx)

        self.assertIn("青少年模式", raised.exception.reason)
        self.assertEqual(raised.exception.evidence["state"], "blocked")
        ctx.device.click_bounds.assert_called_once()

    def test_ring_invisible_is_not_counted_as_dead(self):
        # 整个窗口测不到黄色 → 按遮挡/缺失恢复，而不是累计“角度不变”。
        ring = FakeRing(
            [True],
            [vision.RingProgress(0, False, visible=False),
             vision.RingProgress(0, False, visible=False)])
        ctx = FakeCtx(FakeNav(ring))
        task = make_task()
        values, uncertain, reason = task._sample_window(
            ctx, ring, FakeScreen())
        self.assertIsNone(values)
        self.assertIn("测不到黄色", reason)
        self.assertEqual(task._dead, 0)

    def test_stalled_exits_after_five(self):
        ring = FakeRing([True] * 10, [10, 10] * 5)
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task()
        with self.assertRaises(TaskBlockedError) as raised:
            task.run(ctx)

        self.assertIn("角度不变", raised.exception.reason)
        self.assertEqual(raised.exception.evidence["dead"], 5)
        # 标准证据字段与快手 evidence 结构对齐
        self.assertEqual(raised.exception.evidence["title"], "看剧领金币")
        self.assertEqual(raised.exception.evidence["button"], "去领取")
        self.assertEqual(raised.exception.evidence["state"], "blocked")
        self.assertIn("description", raised.exception.evidence)
        self.assertEqual(incident.calls, [])
        self.assertEqual(ctx.device.swipes, 4)

    def test_missing_triggers_restart(self):
        ring = FakeRing([False, True, True], [10, 20])
        nav = FakeNav(ring)
        ctx = FakeCtx(nav)
        task = make_task(max_missing_videos=1, max_episodes=1)
        task.run(ctx)

        self.assertEqual(task._episodes, 1)
        self.assertEqual(nav.restart_calls, 1)
        self.assertEqual(ctx.device.swipes, 0)
        # 重启后成功看完一集，连续重启计数清零
        self.assertEqual(task._restarts, 0)

    def test_missing_restart_budget_ends(self):
        ring = FakeRing([False, False], [])
        incident = FakeIncident()
        nav = FakeNav(ring, restart_ok=False)
        ctx = FakeCtx(nav, incident)
        with self.assertRaises(TaskBlockedError) as raised:
            make_task(max_missing_videos=1, max_app_restarts=1).run(ctx)

        self.assertEqual(nav.restart_calls, 1)
        self.assertIn("重启", raised.exception.reason)
        self.assertEqual(incident.calls, [])

    def test_foreign_app_recovers_then_continues(self):
        ring = FakeRing([True] * 4, [10, 20, 10, 20])
        nav = FakeNav(ring, pkg="com.ss.android.ugc.aweme.lite")
        ctx = FakeCtx(nav)
        task = make_task(max_episodes=2)
        task.run(ctx)

        self.assertEqual(task._episodes, 2)
        # 成功看完一集后连续跳转计数清零（起始被切走 1 次不算累计）。
        self.assertEqual(task._jumps, 0)
        self.assertEqual(ctx.device.swipes, 1)
        self.assertEqual(ctx.device.launches, 1)

    def test_consecutive_jumps_without_episode_end_task(self):
        ring = FakeRing([], [])
        incident = FakeIncident()
        nav = FakeNav(ring, pkg="com.ss.android.ugc.aweme.lite")
        ctx = FakeCtx(nav, incident)
        # 每次 launch 后前台仍不是河马，模拟连续被切走
        ctx.device.launch = lambda package, name=None: True
        task = make_task(max_app_jumps=2)
        with self.assertRaises(TaskBlockedError) as raised:
            task.run(ctx)

        self.assertEqual(task._jumps, 2)
        self.assertIn("连续 2 次", raised.exception.reason)
        self.assertEqual(incident.calls, [])

    def test_note_jump_same_package_not_counted(self):
        nav = FakeNav(FakeRing([], []))
        ctx = FakeCtx(nav)
        task = make_task()
        self.assertTrue(task._note_jump(
            ctx, FakeScreen(
                config.APP_PACKAGE,
                "com.beizi.ad.v2.activity.BeiZiLandingPageActivity")))
        self.assertEqual(task._jumps, 0)

    def test_swipe_jump_uses_reported_external_target(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, swipe_ok=False)
        nav.last_swipe_jump = (
            "com.huawei.hwid",
            "com.huawei.openalliance.ad.ppskit.activity.PPSActivity")
        ctx = FakeCtx(nav)
        task = make_task(max_app_jumps=5)
        self.assertTrue(task._swipe_next(ctx))
        self.assertEqual(task._jumps, 1)

    def test_swipe_left_without_external_target_not_counted(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, swipe_ok=False)
        ctx = FakeCtx(nav)
        task = make_task(max_app_jumps=5)
        self.assertTrue(task._swipe_next(ctx))
        self.assertEqual(task._jumps, 0)

    def test_left_page_recovers_without_swiping(self):
        ring = FakeRing([True, True], [10, 20])
        nav = FakeNav(ring, module=ModuleId.OTHER, ensure_ok=True)
        ctx = FakeCtx(nav)
        task = make_task(max_episodes=1)
        task.run(ctx)

        self.assertEqual(task._episodes, 1)
        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(nav.ensure_calls, 1)

    def test_left_page_restarts_when_ensure_fails(self):
        ring = FakeRing([True, True], [10, 20])
        nav = FakeNav(ring, module=ModuleId.OTHER, ensure_ok=False)
        ctx = FakeCtx(nav)
        task = make_task(max_episodes=1)
        task.run(ctx)

        self.assertEqual(task._episodes, 1)
        self.assertEqual(nav.ensure_calls, 1)
        self.assertEqual(nav.restart_calls, 1)

    def test_ad_page_back_to_continue(self):
        # 河马插屏广告：返回键关闭后应回到 DRAMA 继续采样
        ring = FakeRing([True, True, True], [10, 20])
        nav = FakeNav(ring, module=ModuleId.AD)
        ctx = FakeCtx(nav)
        ctx.device.back_module = ModuleId.DRAMA
        task = make_task(max_episodes=1)
        task.run(ctx)

        self.assertEqual(task._episodes, 1)
        self.assertEqual(ctx.device.backs, 1)
        self.assertEqual(ctx.device.swipes, 0)

    def test_missing_ring_on_ad_page_never_swipes(self):
        ring = FakeRing([True], [])
        nav = FakeNav(ring, module=ModuleId.AD)
        ctx = FakeCtx(nav)
        ctx.device.back_module = ModuleId.DRAMA
        task = make_task(missing_grace=0)
        self.assertTrue(
            task._recover_missing_ring(ctx, ring, nav.snapshot()))
        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.device.backs, 1)

    def test_missing_ring_with_ad_signals_never_swipes(self):
        ad_xml = (node("", "com.dz.hmjc:id/cl_ad_container")
                  + node("广告", "com.dz.hmjc:id/tv_sky_text")
                  + node("上滑继续观看短剧",
                         "com.dz.hmjc:id/tv_slide_up"))
        ad_screen = make_screen(ad_xml, config.PLAYER_ACTIVITY)
        clean_screen = make_screen(
            node("", config.WELFARE_RING_RID), config.PLAYER_ACTIVITY)
        screens = iter([ad_screen, ad_screen, clean_screen])
        ring = FakeRing([True], [])
        nav = FakeNav(ring, module=ModuleId.DRAMA)
        nav.snapshot = lambda: next(screens, clean_screen)
        ctx = FakeCtx(nav)
        ctx.device.back_module = ModuleId.DRAMA
        task = make_task(missing_grace=0)
        self.assertTrue(
            task._recover_missing_ring(ctx, ring, ad_screen))
        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.device.backs, 1)

    def test_missing_ring_on_clean_page_still_swipes(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, module=ModuleId.DRAMA)
        ctx = FakeCtx(nav)
        task = make_task(missing_grace=0)
        self.assertTrue(
            task._recover_missing_ring(ctx, ring, nav.snapshot()))
        self.assertEqual(ctx.device.swipes, 1)

    def test_ad_failure_restarts_app(self):
        ring = FakeRing([True, True], [10, 20])
        nav = FakeNav(ring, module=ModuleId.AD)
        ctx = FakeCtx(nav)
        task = make_task(max_episodes=1, max_ad_backs=1)
        task.run(ctx)

        self.assertEqual(task._episodes, 1)
        self.assertEqual(ctx.device.backs, 1)
        self.assertEqual(nav.restart_calls, 1)

    def test_ad_keeps_backing_until_max_ad_backs(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, module=ModuleId.AD)
        ctx = FakeCtx(nav)
        task = make_task()
        with self.assertLogs(
                "coinpilot.apps.hema.tasks.watch_drama",
                level="WARNING") as logs:
            self.assertTrue(task._handle_ad(ctx, FakeScreen()))
        self.assertEqual(ctx.device.backs, config.MAX_AD_BACKS)
        self.assertEqual(nav.restart_calls, 1)
        warning = "\n".join(logs.output)
        self.assertIn(f"已按返回 {config.MAX_AD_BACKS} 次", warning)
        # 日志显示真实耗时，而不是配置的 ad_wait（45s）
        self.assertNotIn("45s", warning)

    def test_ad_back_exiting_app_relaunches_without_jump_count(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, module=ModuleId.AD)
        ctx = FakeCtx(nav)

        def press_back():
            ctx.device.backs += 1
            nav.pkg = "com.ss.android.ugc.aweme.lite"

        ctx.device.press_back = press_back
        task = make_task()
        self.assertTrue(task._handle_ad(ctx, FakeScreen()))
        self.assertEqual(task._jumps, 0)
        self.assertGreaterEqual(ctx.device.launches, 1)

    def test_ad_restart_budget_ends(self):
        ring = FakeRing([], [])
        incident = FakeIncident()
        nav = FakeNav(ring, module=ModuleId.AD, restart_ok=False)
        ctx = FakeCtx(nav, incident)
        with self.assertRaises(TaskBlockedError) as raised:
            make_task(max_ad_backs=1, max_app_restarts=1).run(ctx)

        self.assertEqual(nav.restart_calls, 1)
        self.assertIn("重启", raised.exception.reason)
        self.assertEqual(incident.calls, [])

    def test_too_many_jumps_ends_with_incident(self):
        ring = FakeRing([], [])
        incident = FakeIncident()
        nav = FakeNav(ring, pkg="com.ss.android.ugc.aweme.lite",
                      ensure_ok=False)
        ctx = FakeCtx(nav, incident)
        with self.assertRaises(TaskBlockedError) as raised:
            make_task(max_app_jumps=1).run(ctx)

        self.assertEqual(ctx.device.swipes, 0)
        self.assertIn("切换到其它应用", raised.exception.reason)
        self.assertEqual(incident.calls, [])

    def test_full_ring_claims_and_continues(self):
        ring = FakeRing([True, True, True, True], [360, 360, 10, 20])
        nav = FakeNav(ring)
        ctx = FakeCtx(nav)
        task = make_task(full_ring_episodes=1, max_episodes=2)
        with mock.patch.object(task, "_claim_rewards",
                               return_value=1) as claim:
            task.run(ctx)

        self.assertEqual(task._episodes, 2)
        self.assertEqual(claim.call_count, 1)
        self.assertEqual(ctx.device.swipes, 0)

    def test_full_ring_claim_failure_ends_normally(self):
        ring = FakeRing([True, True], [360, 360])
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task(full_ring_episodes=1)
        with mock.patch.object(task, "_claim_rewards",
                               return_value=0) as claim:
            result = task.run(ctx)

        self.assertEqual(claim.call_count, 1)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "看剧任务已完成")
        self.assertEqual(result.evidence.get("claim_steps"), 0)
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertFalse(incident.calls)
        self.assertEqual(task._episodes, 0)

    def test_claim_rewards_loops_until_no_button(self):
        task = make_task(max_claim_steps=5)
        ctx = FakeCtx(FakeNav(FakeRing([], [])))
        ctx.device.click_bounds = mock.Mock()
        claim_node = type("N", (), {"bounds": (807, 1335, 1017, 1434)})()
        with mock.patch.object(task, "_enter_welfare", return_value=True), \
                mock.patch.object(task, "_scroll_welfare"), \
                mock.patch.object(task, "_leave_welfare"), \
                mock.patch.object(task, "_widget_amount",
                                  side_effect=[13040, 12050, 12050]), \
                mock.patch.object(task, "_find_drama_claim",
                                  side_effect=[claim_node, claim_node, None]), \
                mock.patch("coinpilot.apps.hema.tasks.watch_drama.time.sleep"):
            claimed = task._claim_rewards(ctx)

        self.assertEqual(claimed, 2)
        self.assertEqual(ctx.device.click_bounds.call_count, 2)

    def test_claim_rewards_stops_when_amount_unchanged(self):
        task = make_task(max_claim_steps=10)
        ctx = FakeCtx(FakeNav(FakeRing([], [])))
        ctx.device.click_bounds = mock.Mock()
        claim_node = type("N", (), {"bounds": (807, 1335, 1017, 1434)})()
        with mock.patch.object(task, "_enter_welfare", return_value=True), \
                mock.patch.object(task, "_scroll_welfare"), \
                mock.patch.object(task, "_leave_welfare"), \
                mock.patch.object(task, "_widget_amount",
                                  side_effect=[13040, 13040, 13040]), \
                mock.patch.object(task, "_find_drama_claim",
                                  return_value=claim_node), \
                mock.patch("coinpilot.apps.hema.tasks.watch_drama.time.sleep"):
            claimed = task._claim_rewards(ctx)

        self.assertEqual(claimed, 2)

    def test_welfare_h5_ready_markers(self):
        from coinpilot.apps.hema.modules import welfare
        self.assertFalse(welfare.h5_ready(make_screen(
            node("福利中心", bounds="[0,0][100,50]"))))
        self.assertTrue(welfare.h5_ready(make_screen(
            node("日常任务", bounds="[0,0][100,50]"))))
        self.assertTrue(welfare.h5_ready(make_screen(
            node("看剧领金币 13700", bounds="[0,0][100,50]"))))

    def test_find_drama_claim_button(self):
        xml = (node("看剧领金币 13700", bounds="[63,1323][789,1389]")
               + node("去领取", bounds="[807,1335][1017,1434]",
                      clickable=True)
               + node("开红包领金币 最高5万", bounds="[63,1974][789,2040]")
               + node("去领取", bounds="[807,1974][1017,2073]",
                      clickable=True))
        claim = WatchDramaTask._find_drama_claim(make_screen(xml))
        self.assertIsNotNone(claim)
        self.assertEqual(claim.bounds, (807, 1335, 1017, 1434))

    def test_growth_resets_dead(self):
        ring = FakeRing([True] * 8, [10, 10, 10, 20, 20, 20, 30, 40])
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task(max_dead_videos=2, max_episodes=4)
        task.run(ctx)

        self.assertFalse(incident.calls)
        self.assertEqual(task._episodes, 4)

    def test_reset_is_productive(self):
        ring = FakeRing([True] * 4, [100, 0, 0, 20])
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task(max_dead_videos=1, max_episodes=2)
        task.run(ctx)

        self.assertFalse(incident.calls)
        self.assertEqual(task._episodes, 2)

    def test_rotation_is_productive(self):
        # 环是填充/重置动画：首尾角度没有大小关系，只要窗口内角度变化过就算有产出。
        ring = FakeRing([True] * 2, [300, 20])
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task(max_dead_videos=1, max_episodes=1)
        task.run(ctx)

        self.assertFalse(incident.calls)
        self.assertEqual(task._episodes, 1)

    def test_max_episodes(self):
        ring = FakeRing([True] * 4, [10, 20, 20, 30])
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task(max_episodes=2)
        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        self.assertIn("max_episodes=2", result.reason)
        self.assertEqual(result.evidence.get("episodes"), 2)
        self.assertEqual(result.evidence.get("state"), "limit")
        self.assertFalse(incident.calls)
        self.assertEqual(task._episodes, 2)
        self.assertEqual(ctx.device.swipes, 1)
        self.assertEqual(ctx.device.swipe_kwargs[0], {
            "start_ratio": config.SWIPE_START_RANGE,
            "end_ratio": config.SWIPE_END_RANGE,
            "x_range": config.SWIPE_X_RANGE,
            "duration_range": config.SWIPE_DURATION_RANGE,
        })

    def test_start_requires_drama(self):
        ring = FakeRing([True], [10])
        ctx = FakeCtx(FakeNav(ring, module=ModuleId.OTHER,
                              ensure_ok=False))
        task = make_task()
        self.assertFalse(task.start(ctx))

    def test_missing_welfare_ring_start_is_failed(self):
        ctx = FakeCtx(FakeNav(None))
        with self.assertRaises(TaskFailedError) as raised:
            make_task().start(ctx)
        self.assertEqual(raised.exception.code, "failed.env")
        self.assertIn("welfare_ring", raised.exception.reason)
        self.assertEqual(raised.exception.evidence.get("state"), "no_widget")
        self.assertEqual(raised.exception.evidence.get("task_key"),
                         "watch-drama")

    def test_final_result_without_completion_signal_is_limit(self):
        ring = FakeRing([], [])
        ctx = FakeCtx(FakeNav(ring))
        task = make_task()
        result = task._final_result()
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.incomplete")
        self.assertEqual(result.evidence.get("state"), "limit")

    def test_finish_returns_to_welfare(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, module=ModuleId.DRAMA)
        ctx = FakeCtx(nav)
        ctx.app = HEMA
        make_task().finish(ctx)
        self.assertEqual(nav.ensure_calls, 1)
        self.assertEqual(nav.ensure_targets, [ModuleId.WELFARE])

    def test_can_start_from_welfare_home(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, module=ModuleId.WELFARE)
        ctx = FakeCtx(nav)
        self.assertTrue(make_task().can_start(ctx))

    def test_can_start_rejects_foreign_app(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring, module=ModuleId.WELFARE,
                      pkg="com.example.other")
        ctx = FakeCtx(nav)
        self.assertFalse(make_task().can_start(ctx))

    def test_start_from_welfare_navigates_to_drama(self):
        ring = FakeRing([True], [10])
        nav = FakeNav(ring, module=ModuleId.WELFARE)
        ctx = FakeCtx(nav)
        task = make_task()
        self.assertTrue(task.start(ctx))
        self.assertEqual(nav.ensure_calls, 1)
        self.assertEqual(nav.ensure_targets, [ModuleId.DRAMA])
        self.assertIs(nav.module, ModuleId.DRAMA)

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            WatchDramaTask(min_watch_seconds=10, max_watch_seconds=5)
        with self.assertRaises(ValueError):
            WatchDramaTask(sample_interval_min=5, sample_interval_max=1)
        with self.assertRaises(ValueError):
            WatchDramaTask(min_samples=1)
        with self.assertRaises(ValueError):
            WatchDramaTask(max_dead_videos=0)
        with self.assertRaises(ValueError):
            WatchDramaTask(epsilon=-1)


class PageSignatureTest(unittest.TestCase):
    """剧集签名只看剧名+集数，不含播放进度 seekBar。"""

    def test_feed_signature_uses_name_and_episode(self):
        xml = (node("新西游历险记第二季", config.DRAMA_NAME_NEW_RID)
               + node("第1集 花果山下，孙悟空腾空出世…",
                      config.DRAMA_COLLAPSE_RID)
               + node("26.0", config.SEEK_BAR_RID))
        self.assertEqual(
            _page_signature(make_screen(xml, config.HOME_ACTIVITY)),
            ("新西游历险记第二季", "第1集"))

    def test_player_signature_uses_chapter_index(self):
        xml = (node("调皮世子妃", config.DRAMA_NAME_RID)
               + node("第3集", config.EPISODE_RID)
               + node("10.0", config.SEEK_BAR_RID))
        self.assertEqual(
            _page_signature(make_screen(xml, config.PLAYER_ACTIVITY)),
            ("调皮世子妃", "第3集"))

    def test_seekbar_progress_does_not_change_signature(self):
        def feed(seek):
            return make_screen(
                node("剧名", config.DRAMA_NAME_NEW_RID)
                + node("第1集 简介", config.DRAMA_COLLAPSE_RID)
                + node(seek, config.SEEK_BAR_RID),
                config.HOME_ACTIVITY)

        self.assertEqual(_page_signature(feed("4.0")),
                         _page_signature(feed("26.0")))

    def test_empty_screen_has_no_signature(self):
        self.assertIsNone(_page_signature(make_screen("")))


class SwipeEpisodeCheckTest(unittest.TestCase):
    @staticmethod
    def _feed(episode: int, seek: str):
        xml = (node("新西游历险记第二季", config.DRAMA_NAME_NEW_RID)
               + node(f"第{episode}集 简介", config.DRAMA_COLLAPSE_RID)
               + node(seek, config.SEEK_BAR_RID))
        return make_screen(xml, config.HOME_ACTIVITY)

    def test_unchanged_episode_warns_even_if_seekbar_changes(self):
        before = self._feed(1, "4.0")
        after = self._feed(1, "26.0")
        nav = FakeNav(FakeRing([], []))
        nav.snapshot = mock.Mock(side_effect=[before, after])
        ctx = FakeCtx(nav)
        with self.assertLogs(
                "coinpilot.apps.hema.tasks.watch_drama",
                level="WARNING") as logs:
            self.assertTrue(make_task()._swipe_next(ctx))

        output = "\n".join(logs.output)
        self.assertIn("上滑后剧集未变化", output)
        self.assertIn("新西游历险记第二季 第1集", output)

    def test_changed_episode_logs_transition(self):
        before = self._feed(1, "4.0")
        after = self._feed(2, "1.0")
        nav = FakeNav(FakeRing([], []))
        nav.snapshot = mock.Mock(side_effect=[before, after])
        ctx = FakeCtx(nav)
        with self.assertLogs(
                "coinpilot.apps.hema.tasks.watch_drama",
                level="INFO") as logs:
            self.assertTrue(make_task()._swipe_next(ctx))

        output = "\n".join(logs.output)
        self.assertIn("上滑后已切集", output)
        self.assertIn("新西游历险记第二季 第1集 → 新西游历险记第二季 第2集",
                      output)
        self.assertNotIn("未变化", output)


class EpisodeLogTest(unittest.TestCase):
    def test_sample_window_logs_drama_and_episode(self):
        xml = (node("新西游历险记第二季", config.DRAMA_NAME_NEW_RID)
               + node("第3集 简介", config.DRAMA_COLLAPSE_RID)
               + node("", config.WELFARE_RING_RID))
        screen = make_screen(xml, config.HOME_ACTIVITY)
        ring = FakeRing([True, True], [10, 20])
        ctx = FakeCtx(FakeNav(ring))
        with self.assertLogs(
                "coinpilot.apps.hema.tasks.watch_drama",
                level="INFO") as logs:
            values, _, _ = make_task()._sample_window(ctx, ring, screen)

        self.assertIsNotNone(values)
        self.assertIn("新西游历险记第二季 第3集", "\n".join(logs.output))


class EnterFullSeriesTest(unittest.TestCase):
    """信息流点「点击查看全集」进入播放页后，上滑才推进同一部剧集数。"""

    RING = node("", config.WELFARE_RING_RID, "[884,738][1022,876]")
    FULL_BOUNDS = (58, 2017, 647, 2071)

    def _feed(self, name="裴先生禁止心动", episode=1):
        xml = (node(name, config.DRAMA_NAME_NEW_RID)
               + node(f"第{episode}集 简介", config.DRAMA_COLLAPSE_RID)
               + node("点击查看全集·全103集·免费观看",
                      config.DRAMA_FULL_CHAPTER_RID,
                      "[58,2017][647,2071]", clickable=True)
               + node("3.0", config.SEEK_BAR_RID)
               + self.RING)
        return make_screen(xml, config.HOME_ACTIVITY)

    def _player(self, name="裴先生禁止心动", episode=1):
        xml = (node(name, config.DRAMA_NAME_RID)
               + node(f"第{episode}集", config.EPISODE_RID,
                      "[104,150][224,212]")
               + node(f"全集 · 选集({episode}/103) · 免费观看",
                      "com.dz.hmjc:id/tv_video_info")
               + node("10.0", config.SEEK_BAR_RID)
               + self.RING)
        return make_screen(xml, config.PLAYER_ACTIVITY)

    def test_click_full_chapter_enters_player_then_samples(self):
        feed = self._feed()
        player = self._player()
        ring = FakeRing([True, True, True], [10, 20])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(side_effect=[feed, player, player, player])
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        task = make_task(max_episodes=1, full_enter_timeout=1.0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"), \
                self.assertLogs(
                    "coinpilot.apps.hema.tasks.watch_drama",
                    level="INFO") as logs:
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        ctx.device.click_bounds.assert_called_once_with(self.FULL_BOUNDS)
        output = "\n".join(logs.output)
        self.assertIn("进入看全集", output)
        self.assertIn("已进入看全集播放页：裴先生禁止心动 第1集", output)
        self.assertIn("裴先生禁止心动 第1集", output)

    def test_enter_full_series_then_swipe_next_episode(self):
        feed = self._feed()
        ep1 = self._player(episode=1)
        ep2 = self._player(episode=2)
        ring = FakeRing([True] * 5, [10, 20, 10, 20])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(side_effect=[
            feed, ep1, ep1, ep1, ep1, ep2, ep2, ep2])
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        task = make_task(max_episodes=2, full_enter_timeout=1.0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"), \
                self.assertLogs(
                    "coinpilot.apps.hema.tasks.watch_drama",
                    level="INFO") as logs:
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        self.assertEqual(task._episodes, 2)
        ctx.device.click_bounds.assert_called_once_with(self.FULL_BOUNDS)
        self.assertEqual(ctx.device.swipes, 1)
        output = "\n".join(logs.output)
        self.assertIn("上滑后已切集：裴先生禁止心动 第1集 → 裴先生禁止心动 第2集",
                      output)

    def test_click_without_navigation_is_not_repeated(self):
        feed = self._feed()
        ring = FakeRing([True, True, True], [10, 20])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(return_value=feed)
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        task = make_task(max_episodes=1, full_enter_timeout=0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"), \
                self.assertLogs(
                    "coinpilot.apps.hema.tasks.watch_drama",
                    level="WARNING") as logs:
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        ctx.device.click_bounds.assert_called_once_with(self.FULL_BOUNDS)
        self.assertIn("未进入播放页", "\n".join(logs.output))

    def test_player_page_skips_full_chapter_click(self):
        player = self._player()
        ring = FakeRing([True, True], [10, 20])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(return_value=player)
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        task = make_task(max_episodes=1)
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        ctx.device.click_bounds.assert_not_called()

    def test_feed_without_full_chapter_entry_skips_click(self):
        xml = (node("剧名", config.DRAMA_NAME_NEW_RID)
               + node("第1集 简介", config.DRAMA_COLLAPSE_RID)
               + self.RING)
        feed = make_screen(xml, config.HOME_ACTIVITY)
        ring = FakeRing([True, True], [10, 20])
        nav = FakeNav(ring)
        nav.snapshot = mock.Mock(return_value=feed)
        ctx = FakeCtx(nav)
        ctx.device.click_bounds = mock.Mock()
        task = make_task(max_episodes=1)
        with mock.patch(
                "coinpilot.apps.hema.tasks.watch_drama.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        ctx.device.click_bounds.assert_not_called()


if __name__ == "__main__":
    unittest.main()
