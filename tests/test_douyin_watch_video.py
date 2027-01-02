# -*- coding: utf-8 -*-
"""抖音极速版「看视频赚金币」：标题规则、行状态、右上角控件与任务流程。"""
import unittest
from unittest import mock

from PIL import Image

from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.douyin import spec as config
from coinpilot.apps.douyin.modules import home
from coinpilot.apps.douyin.modules.earn import (EarnRow, EarnView, RowLookup,
                                                rows_from_ocr, watch_row_state)
from coinpilot.apps.douyin.modules.home import HomeView, watch_widget_bounds
from coinpilot.apps.douyin.modules.ids import ModuleId
from coinpilot.apps.douyin.task_matching import matched_task_key
from coinpilot.apps.douyin.tasks.watch_video import WatchVideoTask
from coinpilot.modules.base import ModuleMatch
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskResult, TaskStatus)

WINDOW = (1080, 2310)
WIDGET_RING = (876, 364, 1044, 532)
WIDGET_CONTAINER = (840, 328, 1080, 568)


def node(text="", bounds="[0,0][10,10]", clickable=False, rid="",
         desc="", cls="android.widget.TextView", package="") -> str:
    pkg = f' package="{package}"' if package else ""
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}"{pkg} '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.HOME_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def widget_xml(with_progress=True, with_container=True) -> str:
    """202 实测结构：外层可点击容器 + 内层进度环 rid（真名 :id/progress）。"""
    parts = [node("", bounds="[0,0][1080,2310]",
                  cls="android.view.ViewPager")]
    if with_container:
        parts.append(node("", bounds="[840,328][1080,568]", clickable=True,
                          rid="com.ss.android.ugc.aweme.lite:id/kzc",
                          cls="android.view.ViewGroup"))
    if with_progress:
        parts.append(node("", bounds="[876,364][1044,532]",
                          rid="com.ss.android.ugc.aweme.lite:id/progress",
                          cls="android.view.View"))
    return "".join(parts)


def watch_row(title="连续看视频30天赚44元", button="立即领取",
              desc="已打卡2天 今天可赚14545金币") -> EarnRow:
    return EarnRow(
        key="watch-video",
        title=title,
        title_bounds=(82, 692, 618, 742),
        description=desc,
        button_text=button,
        button_bounds=(833, 724, 970, 761) if button else None,
        row_bounds=(82, 692, 970, 792),
    )


class RuleMatchTest(unittest.TestCase):
    def test_watch_title_variants_match(self):
        self.assertEqual(matched_task_key("连续看视频30天赚44元"), "watch-video")
        self.assertEqual(matched_task_key("连续看视频7天赚10元"), "watch-video")

    def test_other_rows_not_watch_video(self):
        for text in ("看广告赚金币", "新人签到领金币", "预约领金币",
                     "明日0点领金币", "逛街赚钱", "天天领金币"):
            self.assertNotEqual(matched_task_key(text), "watch-video",
                                msg=text)


class RowStateTest(unittest.TestCase):
    def test_pending_claim(self):
        self.assertEqual(watch_row_state(watch_row(button="立即领取")),
                         "pending_claim")

    def test_pending_watch(self):
        self.assertEqual(watch_row_state(watch_row(button="去看视频")),
                         "pending_watch")

    def test_done_button(self):
        for button in ("已领取", "明天再来", "明日再来"):
            self.assertEqual(watch_row_state(watch_row(button=button)),
                             "done", msg=button)

    def test_unsupported_button(self):
        self.assertEqual(watch_row_state(watch_row(button="去提现")),
                         "unsupported")

    def test_unknown_without_button(self):
        self.assertEqual(watch_row_state(watch_row(button="")), "unknown")

    def test_rows_from_ocr_pairs_button_and_desc(self):
        lines = [
            OcrLine("连续看视频30天赚44元", (82, 692, 618, 742)),
            OcrLine("立即领取", (833, 724, 970, 761)),
            OcrLine("已打卡2天 今天可赚14545金币", (85, 759, 589, 792)),
        ]
        rows = rows_from_ocr(lines, WINDOW)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.key, "watch-video")
        self.assertEqual(row.button_text, "立即领取")
        self.assertIn("已打卡2天", row.description)
        self.assertEqual(watch_row_state(row), "pending_claim")

    def test_watch_row_with_qu_video_button_is_paired(self):
        lines = [
            OcrLine("连续看视频30天赚44元", (83, 692, 617, 741)),
            OcrLine("去看视频", (833, 725, 972, 762)),
            OcrLine("已打卡2天今天可赚14545金币", (85, 759, 589, 792)),
        ]
        rows = rows_from_ocr(lines, WINDOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去看视频")
        self.assertEqual(watch_row_state(rows[0]), "pending_watch")


class WidgetBoundsTest(unittest.TestCase):
    def test_progress_rid_preferred(self):
        screen = make_screen(widget_xml())
        self.assertEqual(watch_widget_bounds(screen), WIDGET_RING)

    def test_clickable_container_fallback(self):
        screen = make_screen(widget_xml(with_progress=False))
        self.assertEqual(watch_widget_bounds(screen), WIDGET_CONTAINER)

    def test_widget_absent(self):
        screen = make_screen(widget_xml(with_progress=False,
                                        with_container=False))
        self.assertIsNone(watch_widget_bounds(screen))

    def test_other_package_ignored(self):
        screen = make_screen(widget_xml(), pkg="com.other.app")
        self.assertIsNone(watch_widget_bounds(screen))

    def test_home_screen_with_widget_detected(self):
        xml = (widget_xml()
               + node("推荐", bounds="[651,108][789,240]", desc="推荐，已选中，按钮")
               + node("首页", bounds="[0,2160][200,2310]", desc="首页，按钮"))
        screen = make_screen(xml)
        self.assertTrue(home.is_home_screen(screen))


class FakeEngine:
    def __init__(self, lines):
        self.lines = lines if isinstance(lines, list) else list(lines)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        if self.lines and isinstance(self.lines[0], list):
            return list(self.lines.pop(0))
        return list(self.lines)


class FakeWidgetDevice:
    """首页/面板假设备：截图 + 控件树 + 点击记录。"""

    def __init__(self, xml="", activity=config.HOME_ACTIVITY,
                 pkg=config.APP_PACKAGE, size=WINDOW):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.size = size
        self.taps = []
        self.backs = 0
        self.swipes = 0

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def screenshot(self):
        return Image.new("RGB", self.size)

    def window_size(self):
        return self.size

    def tap(self, x, y):
        self.taps.append((x, y))

    def click_bounds(self, bounds):
        x1, y1, x2, y2 = bounds
        self.taps.append(((x1 + x2) // 2, (y1 + y2) // 2))

    def press_back(self):
        self.backs += 1

    def swipe_up(self):
        self.swipes += 1


class _ScreenNav:
    def __init__(self, device):
        self.device = device

    def snapshot(self):
        return Screen(self.device.pkg, self.device.activity,
                      self.device.xml, parse_nodes(self.device.xml))


class WatchWidgetReadTest(unittest.TestCase):
    def _view(self, device, lines):
        view = HomeView(device, _ScreenNav(device))
        view._engine = FakeEngine(lines)
        view._engine_loaded = True
        return view

    def test_reads_number_inside_ring(self):
        device = FakeWidgetDevice(xml=widget_xml())
        view = self._view(device, [
            OcrLine("文明", (5, 5, 60, 40)),
            OcrLine("625", (30, 5, 105, 45)),
        ])
        has_widget, value = view.watch_probe()
        self.assertTrue(has_widget)
        self.assertEqual(value, 625)

    def test_picks_largest_number_line(self):
        device = FakeWidgetDevice(xml=widget_xml())
        view = self._view(device, [
            OcrLine("5", (30, 5, 40, 20)),
            OcrLine("1079", (20, 5, 110, 45)),
        ])
        self.assertEqual(view.watch_probe()[1], 1079)

    def test_non_digit_text_ignored(self):
        device = FakeWidgetDevice(xml=widget_xml())
        view = self._view(device, [OcrLine("文明", (5, 5, 60, 40))])
        self.assertEqual(view.watch_probe(), (True, None))

    def test_line_outside_crop_ignored(self):
        device = FakeWidgetDevice(xml=widget_xml())
        view = self._view(device, [OcrLine("625", (120, 120, 200, 160))])
        self.assertIsNone(view.watch_probe()[1])

    def test_widget_missing_returns_false(self):
        device = FakeWidgetDevice(xml=widget_xml(with_progress=False,
                                                 with_container=False))
        view = self._view(device, [OcrLine("625", (30, 5, 105, 45))])
        self.assertEqual(view.watch_probe(), (False, None))

    def test_without_ocr_engine_returns_none(self):
        device = FakeWidgetDevice(xml=widget_xml())
        view = HomeView(device, _ScreenNav(device))
        view._engine = None
        view._engine_loaded = True
        self.assertIsNone(view.ocr_engine())
        self.assertEqual(view.watch_probe(), (True, None))


class OpenPanelByWidgetTest(unittest.TestCase):
    def test_taps_widget_center(self):
        device = FakeWidgetDevice(xml=widget_xml())
        view = HomeView(device, _ScreenNav(device))
        opened = []

        def tap(x, y):
            device.taps.append((x, y))
            opened.append((x, y))

        device.tap = tap
        view.open_earn_panel = lambda timeout=None: False
        # 点击后面板出现：模拟 panel_visible 变 True
        original = home.panel_visible
        self.addCleanup(setattr, home, "panel_visible", original)
        home.panel_visible = lambda screen: bool(opened)
        try:
            self.assertTrue(view.open_panel_by_widget(timeout=0))
        finally:
            home.panel_visible = original
        self.assertEqual(device.taps, [(960, 448)])

    def test_already_on_panel_no_tap(self):
        xml = (node("", bounds="[0,0][1080,2310]", clickable=True,
                    rid="com.ss.android.ugc.aweme.lite:id/root_view"))
        device = FakeWidgetDevice(xml=xml)
        view = HomeView(device, _ScreenNav(device))
        self.assertTrue(view.open_panel_by_widget(timeout=0))
        self.assertEqual(device.taps, [])


class EarnPopupTest(unittest.TestCase):
    POPUP = [
        OcrLine("恭喜获得看视频奖励", (288, 820, 790, 870)),
        OcrLine("592", (414, 972, 667, 1094)),
        OcrLine("看广告再赚", (360, 1311, 567, 1353)),
        OcrLine("1238", (619, 1313, 725, 1352)),
        OcrLine("开心收下", (458, 1468, 620, 1509)),
    ]

    def _view(self, device, lines):
        view = EarnView(device, _ScreenNav(device))
        view._engine = FakeEngine(lines)
        view._engine_loaded = True
        return view

    def test_wait_popup_reads_title(self):
        device = FakeWidgetDevice()
        view = self._view(device, self.POPUP)
        self.assertEqual(view.wait_watch_popup(timeout=0), "恭喜获得看视频奖励")

    def test_wait_popup_timeout(self):
        device = FakeWidgetDevice()
        view = self._view(device, [OcrLine("赚钱任务", (136, 156, 329, 204))])
        self.assertEqual(view.wait_watch_popup(timeout=0), "")

    def test_tap_accept_only_exact_button(self):
        device = FakeWidgetDevice()
        view = self._view(device, self.POPUP)
        with mock.patch("coinpilot.apps.douyin.modules.earn.time.sleep"):
            self.assertTrue(view.tap_popup_accept())
        self.assertEqual(device.taps, [(539, 1488)])

    def test_tap_accept_missing_button(self):
        device = FakeWidgetDevice()
        view = self._view(device, self.POPUP[:4])
        self.assertFalse(view.tap_popup_accept())
        self.assertEqual(device.taps, [])

    def test_popup_gone(self):
        device = FakeWidgetDevice()
        view = self._view(device, [OcrLine("赚钱任务", (136, 156, 329, 204))])
        self.assertTrue(view.wait_watch_popup_gone(timeout=0))


# ---------- 任务流程假对象 ----------
class FakeDevice:
    def __init__(self):
        self.taps = []
        self.backs = 0
        self.swipes = 0

    def tap(self, x, y):
        self.taps.append((x, y))

    def click_bounds(self, bounds):
        x1, y1, x2, y2 = bounds
        self.taps.append(((x1 + x2) // 2, (y1 + y2) // 2))

    def press_back(self):
        self.backs += 1

    def swipe_up(self):
        self.swipes += 1


class FakeHomeView:
    """看视频页面门面：watch_probe 按顺序返回 (是否有控件, 金币累计值)。"""

    def __init__(self, probes=None, visible=True, ensure_ok=True,
                 widget_ok=True, panel_ok=True, engine=True,
                 home_tab_ok=True):
        self.probes = list(probes or [(True, 100)])
        self.visible = visible
        self.ensure_ok = ensure_ok
        self.widget_ok = widget_ok
        self.panel_ok = panel_ok
        self.engine = object() if engine else None
        self.home_tab_ok = home_tab_ok
        self.device = FakeDevice()
        self.ensured = 0
        self.home_tab_calls = 0
        self.panel_opens = 0
        self.probe_calls = 0

    def ocr_engine(self):
        return self.engine

    def is_visible(self, screen=None):
        return self.visible

    def has_watch_widget(self, screen=None):
        return self.widget_ok

    def capture(self):
        return None

    def watch_probe(self, screen=None):
        self.probe_calls += 1
        if len(self.probes) > 1:
            return self.probes.pop(0)
        return self.probes[0]

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        return self.ensure_ok

    def wait_watch_widget(self, timeout=None):
        return self.widget_ok

    def ensure_home_tab(self):
        self.home_tab_calls += 1
        return self.home_tab_ok

    def open_panel_by_widget(self, timeout=None):
        self.panel_opens += 1
        return self.panel_ok


class FakeEarnView:
    def __init__(self, lookups, popup="恭喜获得看视频奖励", accept=True,
                 gone=True, visible=True):
        self.lookups = list(lookups)
        self.popup = popup
        self.accept = accept
        self.gone = gone
        self.visible = visible
        self.clicked = []
        self.popup_waits = 0

    def is_visible(self, screen=None):
        return self.visible

    def ensure(self, timeout=None, restarts=None):
        return True

    def scroll_to_top(self, times=None):
        return True

    def locate_row(self, task_key, state_fn, max_swipes=None, interval=None):
        if len(self.lookups) > 1:
            return self.lookups.pop(0)
        return self.lookups[0]

    def click_row(self, row):
        self.clicked.append(row)

    def wait_watch_popup(self, timeout=None):
        self.popup_waits += 1
        return self.popup

    def wait_watch_popup_gone(self, timeout=None):
        return self.gone

    def tap_popup_accept(self, screen=None):
        return self.accept

    def close_popup(self, timeout=None):
        return True


class FakeNav:
    def __init__(self, home_view, earn_view=None):
        self.views = {ModuleId.HOME: home_view, ModuleId.EARN: earn_view}

    def view(self, module_id):
        return self.views.get(module_id)

    def snapshot(self):
        return make_screen(widget_xml())

    def ensure(self, target=None, timeout=None, restarts=None):
        return True

    def identify_screen(self, screen):
        return ModuleMatch(ModuleId.HOME)


class FakeCtx:
    def __init__(self, home_view, earn_view=None):
        self.device = home_view.device
        self.nav = FakeNav(home_view, earn_view)
        self.app = DOUYIN
        self.center = None
        self.progress_labels = []

    def progress(self, label=""):
        self.progress_labels.append(label)


def lookup(state, row=None, pages=1):
    return RowLookup(state, row=row, pages=pages)


class WatchVideoTaskTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch(
            "coinpilot.apps.douyin.tasks.watch_video.time.sleep",
            lambda *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _task(self, **kwargs):
        defaults = dict(grace=0, sample_interval=0.001, stall_samples=2,
                        max_watch_per_video=5.0, max_dead_videos=8,
                        claim_every_videos=0, claim_max_empty=3,
                        swipe_delay_min=0, swipe_delay_max=0,
                        enter_timeout=0)
        defaults.update(kwargs)
        return WatchVideoTask(**defaults)

    def test_run_limits_by_max_videos(self):
        # 基线 100，之后每次 +40（有产出），连续 2 个视频后按上限结束
        probes = [(True, 100), (True, 140), (True, 180), (True, 220),
                  (True, 260), (True, 300), (True, 340), (True, 340)]
        view = FakeHomeView(probes)
        ctx = FakeCtx(view)
        result = self._task(max_videos=2).run(ctx)
        self.assertIsInstance(result, TaskResult)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        self.assertEqual(result.evidence["videos"], 2)
        self.assertGreaterEqual(view.device.swipes, 1)
        self.assertTrue(any("第 1 个视频" in label
                            for label in ctx.progress_labels))

    def test_dead_videos_end_with_limit_incomplete(self):
        # 读数一直不变 → 连续无产出达到上限
        view = FakeHomeView([(True, 100)])
        ctx = FakeCtx(view)
        result = self._task(max_dead_videos=2).run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.incomplete")
        self.assertEqual(result.evidence["dead_streak"], 2)
        self.assertEqual(result.evidence["videos"], 2)
        self.assertEqual(view.device.swipes, 1)

    def test_widget_missing_counts_as_dead(self):
        view = FakeHomeView([(False, None)])
        ctx = FakeCtx(view)
        result = self._task(max_dead_videos=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.incomplete")
        self.assertEqual(result.evidence["videos"], 1)
        self.assertEqual(view.device.swipes, 0)

    def test_claim_flow_success(self):
        probes = [(True, 100), (True, 140), (True, 180), (True, 220),
                  (True, 260), (True, 300)]
        view = FakeHomeView(probes)
        earn = FakeEarnView([
            lookup("pending_claim", watch_row()),
            lookup("pending_watch", watch_row(button="去看视频")),
        ])
        ctx = FakeCtx(view, earn)
        result = self._task(max_videos=1, claim_every_videos=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        self.assertEqual(result.evidence["claims"], 1)
        self.assertEqual(result.evidence["claim"]["outcome"], "claimed")
        self.assertEqual(result.evidence["claim"]["verify_state"],
                         "pending_watch")
        self.assertEqual(len(earn.clicked), 1)
        self.assertEqual(earn.clicked[0].button_bounds, (833, 724, 970, 761))
        # 打开面板一次（主查询）+ 复核重开一次
        self.assertGreaterEqual(view.panel_opens, 2)
        self.assertGreaterEqual(view.home_tab_calls, 2)

    def test_claim_pending_watch_does_not_click(self):
        view = FakeHomeView([(True, 100), (True, 140), (True, 180),
                             (True, 220), (True, 260), (True, 300)])
        earn = FakeEarnView([lookup("pending_watch",
                                    watch_row(button="去看视频"))])
        ctx = FakeCtx(view, earn)
        result = self._task(max_videos=1, claim_every_videos=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.evidence["claims"], 0)
        self.assertEqual(earn.clicked, [])
        self.assertEqual(earn.popup_waits, 0)

    def test_claim_unconfirmed_fails_without_retry(self):
        view = FakeHomeView([(True, 100), (True, 140), (True, 180),
                             (True, 220), (True, 260), (True, 300)])
        earn = FakeEarnView([
            lookup("pending_claim", watch_row()),
            lookup("pending_claim", watch_row()),
        ], popup="")
        ctx = FakeCtx(view, earn)
        result = self._task(max_videos=1, claim_every_videos=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")
        self.assertEqual(len(earn.clicked), 1)

    def test_claim_popup_confirms_even_if_row_not_refreshed(self):
        view = FakeHomeView([(True, 100), (True, 140), (True, 180),
                             (True, 220), (True, 260), (True, 300)])
        earn = FakeEarnView([
            lookup("pending_claim", watch_row()),
            lookup("pending_claim", watch_row()),
        ])
        ctx = FakeCtx(view, earn)
        result = self._task(max_videos=1, claim_every_videos=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.evidence["claims"], 1)
        self.assertEqual(result.evidence["claim"]["outcome"], "claimed")

    def test_claim_disabled_after_empty_checks(self):
        view = FakeHomeView([(True, 100), (True, 140), (True, 180),
                             (True, 220), (True, 260), (True, 300),
                             (True, 340), (True, 380)])
        earn = FakeEarnView([lookup("not_found")])
        ctx = FakeCtx(view, earn)
        result = self._task(max_videos=2, claim_every_videos=1,
                            claim_max_empty=1).run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.evidence["claims"], 0)
        self.assertEqual(view.panel_opens, 1)

    def test_missing_ocr_is_env_failure(self):
        view = FakeHomeView([(True, 100)], engine=False)
        ctx = FakeCtx(view)
        with self.assertRaises(TaskFailedError) as cm:
            self._task().run(ctx)
        self.assertEqual(cm.exception.code, "failed.env")

    def test_no_home_view_is_blocked(self):
        ctx = FakeCtx(FakeHomeView())
        ctx.nav.views[ModuleId.HOME] = None
        result = self._task().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_view")

    def test_start_failure_is_blocked(self):
        view = FakeHomeView([(True, 100)], visible=False, ensure_ok=False)
        ctx = FakeCtx(view)
        task = self._task()
        self.assertFalse(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "open_failed")

    def test_start_fails_when_widget_missing(self):
        view = FakeHomeView([(True, 100)], visible=False, widget_ok=False)
        ctx = FakeCtx(view)
        task = self._task()
        self.assertFalse(task.start(ctx))
        self.assertEqual(view.ensured, 1)

    def test_start_success(self):
        view = FakeHomeView([(True, 100)], visible=False)
        ctx = FakeCtx(view)
        self.assertTrue(self._task().start(ctx))
        self.assertEqual(view.ensured, 1)

    def test_swipe_back_to_feed_failure_is_blocked(self):
        view = FakeHomeView([(True, 100), (True, 140), (True, 180),
                             (True, 220), (True, 260), (True, 300)],
                            home_tab_ok=False)
        view.visible = True
        ctx = FakeCtx(view)
        task = self._task(max_videos=0)

        # 首次采样有产出，然后上滑后 is_visible 变为 False 且回不去
        def watch_probe(screen=None):
            view.probe_calls += 1
            if view.probe_calls == 1:
                return True, 100
            if view.probe_calls == 2:
                return True, 140
            view.visible = False
            return False, None

        view.watch_probe = watch_probe
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "feed_lost")

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            WatchVideoTask(sample_interval=0)
        with self.assertRaises(ValueError):
            WatchVideoTask(stall_samples=0)
        with self.assertRaises(ValueError):
            WatchVideoTask(max_watch_per_video=0)
        with self.assertRaises(ValueError):
            WatchVideoTask(max_dead_videos=0)
        with self.assertRaises(ValueError):
            WatchVideoTask(epsilon=-1)


class WatchVideoDeclarationTest(unittest.TestCase):
    def test_profile_wires_task(self):
        spec = DOUYIN.task_spec("watch-video")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "看视频赚金币")
        self.assertEqual(spec.resume_policy, "always")
        self.assertEqual(spec.max_recoveries, 1)
        self.assertIn("watch-video", DOUYIN.task_declarations)
        self.assertEqual(spec.param_names(),
                         DOUYIN.task_declarations["watch-video"].param_names)

    def test_cli_params_mapped(self):
        from coinpilot.apps.douyin.cli import TASK_PARAM_CLI

        self.assertEqual(set(TASK_PARAM_CLI), set(DOUYIN.tasks))
        self.assertEqual(set(TASK_PARAM_CLI["watch-video"]),
                         set(DOUYIN.tasks["watch-video"].param_names()) - {
                             "scroll_interval"})

    def test_aliases_resolve(self):
        from coinpilot.tasks.registry import resolve_task_key

        self.assertEqual(resolve_task_key("看视频赚金币", DOUYIN.tasks),
                         "watch-video")
        self.assertEqual(resolve_task_key("看视频", DOUYIN.tasks),
                         "watch-video")
        self.assertEqual(resolve_task_key("watch-video", DOUYIN.tasks),
                         "watch-video")

    def test_widget_rid_tail_is_progress(self):
        self.assertEqual(config.WATCH_WIDGET_RID_TAIL, "progress")
        self.assertEqual(config.WATCH_TASK_KEY, "watch-video")


if __name__ == "__main__":
    unittest.main()
