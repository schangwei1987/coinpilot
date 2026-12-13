# -*- coding: utf-8 -*-
"""河马剧场看剧任务：应用档案、模块识别、环形测量与任务循环测试。"""
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema import vision
from coinpilot.apps.hema.modules import DramaModule
from coinpilot.apps.hema.modules.drama import DramaView
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.other import OtherModule
from coinpilot.apps.hema.overlays.ring import WelfareRingOverlay
from coinpilot.apps.hema.tasks.watch_drama import WatchDramaTask
from coinpilot.apps.registry import get_app
from coinpilot.apps.session import AppSession
from coinpilot.cli import build_parser, build_task_params
from coinpilot.modules.base import ModuleMatch
from coinpilot.screen import Screen, parse_nodes


def make_screen(xml: str, activity: str = "",
                pkg: str = config.APP_PACKAGE, image=None) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml), image)


def node(text: str = "", rid: str = "", bounds: str = "[0,0][10,10]",
         clickable: bool = False) -> str:
    return (f'<node text="{text}" resource-id="{rid}" '
            f'bounds="{bounds}" clickable="{str(clickable).lower()}" />')


class HemaProfileTest(unittest.TestCase):
    def test_registered_and_aliases(self):
        self.assertIs(get_app("hema"), HEMA)
        self.assertIs(get_app("河马"), HEMA)
        self.assertIs(get_app("河马剧场"), HEMA)
        self.assertIs(get_app("hmjc"), HEMA)
        self.assertEqual(HEMA.package, "com.dz.hmjc")
        self.assertIs(HEMA.home_module, ModuleId.DRAMA)

    def test_task_registry(self):
        spec = HEMA.tasks["watch-drama"]
        self.assertEqual(spec.label, "看剧任务")
        self.assertEqual(spec.resume_policy, "always")
        self.assertIn("max_episodes", spec.param_names())

    def test_session_wires_drama_view(self):
        session = AppSession(object(), HEMA)
        self.assertIs(session.nav.app, HEMA)
        self.assertEqual(session.nav.home_module, ModuleId.DRAMA)
        self.assertIsInstance(session.center, DramaView)
        self.assertEqual(session.center.ring.key, "welfare_ring")

    def test_cli_params(self):
        parser = build_parser(HEMA)
        args = parser.parse_args(["--hema-max-episodes", "3",
                                  "--hema-watch-min", "12"])
        params = build_task_params(args, HEMA)["watch-drama"]
        self.assertEqual(params["max_episodes"], 3)
        self.assertEqual(params["min_watch_seconds"], 12)
        self.assertEqual(params["max_dead_videos"],
                         config.MAX_DEAD_VIDEOS)


class DramaModuleTest(unittest.TestCase):
    def setUp(self):
        self.module = DramaModule()

    def test_player(self):
        xml = (node("第1集", config.EPISODE_RID)
               + node("领1267金币", config.WELFARE_TEXT_RID))
        match = self.module.detect(make_screen(xml, config.PLAYER_ACTIVITY))
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.DRAMA)
        self.assertEqual(match.score, 80)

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

    def test_welfare_center_on_main_activity_presses_back(self):
        xml = node("福利中心") + node("日常任务")
        screen = make_screen(xml, config.HOME_ACTIVITY)
        self.assertEqual(self._leave(screen), (True, 1))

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

    def swipe_up(self):
        self.swipes += 1

    def press_back(self):
        self.backs += 1


class FakeIncident:
    def __init__(self):
        self.calls = []

    def capture(self, reason, task="", item_id="", extra=None, **kwargs):
        self.calls.append({"reason": reason, "extra": extra, "task": task})
        return "fake/incident"


class FakeNav:
    def __init__(self, ring, module=ModuleId.DRAMA, ensure_ok=True):
        self.ring = ring
        self.module = module
        self.ensure_ok = ensure_ok
        self.ensure_calls = 0
        self.overlays = type("O", (), {"welfare_ring": ring})()

    def snapshot(self):
        return object()

    def identify(self):
        return ModuleMatch(self.module, 80 if self.module is ModuleId.DRAMA else 0)

    def identify_screen(self, screen):
        return self.identify()

    def overlay(self, key):
        if key != "welfare_ring":
            raise KeyError(key)
        return self.ring

    def wait_module(self, *ids, timeout=0):
        return self.identify() if self.module in ids else None

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensure_calls += 1
        return self.ensure_ok


class FakeCtx:
    def __init__(self, nav, incident=None):
        self.nav = nav
        self.device = FakeDevice()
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
                    outside_wait=0, settle_seconds=0)
    defaults.update(kwargs)
    return WatchDramaTask(**defaults)


class WatchDramaTaskTest(unittest.TestCase):
    def test_stalled_exits_after_five(self):
        ring = FakeRing([True] * 10, [10, 10] * 5)
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task()
        task.run(ctx)

        self.assertEqual(len(incident.calls), 1)
        self.assertIn("角度不变", incident.calls[0]["reason"])
        self.assertEqual(incident.calls[0]["extra"]["dead"], 5)
        self.assertEqual(ctx.device.swipes, 4)

    def test_missing_exits_after_five(self):
        ring = FakeRing([False] * 5, [])
        incident = FakeIncident()
        ctx = FakeCtx(FakeNav(ring), incident)
        task = make_task()
        task.run(ctx)

        self.assertEqual(len(incident.calls), 1)
        self.assertIn("丢失", incident.calls[0]["reason"])
        self.assertEqual(incident.calls[0]["extra"]["missing"], 5)
        self.assertEqual(ctx.device.swipes, 4)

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
        task.run(ctx)

        self.assertFalse(incident.calls)
        self.assertEqual(task._episodes, 2)
        self.assertEqual(ctx.device.swipes, 1)

    def test_start_requires_drama(self):
        ring = FakeRing([True], [10])
        ctx = FakeCtx(FakeNav(ring, module=ModuleId.OTHER,
                              ensure_ok=False))
        task = make_task()
        self.assertFalse(task.start(ctx))

    def test_finish_skips_when_already_drama(self):
        ring = FakeRing([], [])
        nav = FakeNav(ring)
        ctx = FakeCtx(nav)
        make_task().finish(ctx)
        self.assertEqual(nav.ensure_calls, 0)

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


if __name__ == "__main__":
    unittest.main()
