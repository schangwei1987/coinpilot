# -*- coding: utf-8 -*-
"""看热门短剧得海量金币：倒计时解析、页面识别、进度读取与状态机。

注意：金币周期不是固定 5 分钟（实测出现过 09:56），所以状态机按
**累计观看时长**（默认 20 分钟 / 次）推进，并在左上角出现「已完成」
时立即核对任务行进度。
"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.short_drama import (find_hot_completed,
                                        find_hot_countdown,
                                        find_last_episode,
                                        parse_hot_countdown)
from coinpilot.apps.kuaishou.overlays import (DailyTaskEntryOverlay,
                                               HotDramaCountdownOverlay)
from coinpilot.apps.kuaishou.overlays.detection import detect_overlays
from coinpilot.runtime.recognizer import Recognizer
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.entry import TaskEntry
from coinpilot.tasks.base import TaskUnavailableError
from coinpilot.apps.kuaishou.tasks.watch_hot_drama import WatchHotDramaTask


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def screen(*nodes, activity="com.kuaishou.nebula.app.activity.PhotoDetailActivity"):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen("com.kuaishou.nebula", activity, xml, parse_nodes(xml))


class FakeDevice:
    def __init__(self, xml, size=(1080, 2340)):
        self.xml = xml
        self.size = size

    def app_current(self):
        return "com.kuaishou.nebula", "com.kuaishou.nebula.app.activity.PhotoDetailActivity"

    def dump(self):
        return self.xml

    def window_size(self):
        return self.size


class FakeTime:
    """每个 monotonic() 调用前进 step 秒；sleep 不阻塞。"""

    def __init__(self, step=5.0):
        self.t = 0.0
        self.step = step

    def monotonic(self):
        self.t += self.step
        return self.t

    def sleep(self, seconds):
        pass


class HotCountdownTest(unittest.TestCase):
    def test_parse_top_left_countdown(self):
        sc = screen(node("04:56", bounds="[94,578][175,619]"))
        self.assertEqual(parse_hot_countdown("04:56"), 296)
        self.assertEqual(parse_hot_countdown("5:00"), 300)
        self.assertEqual(parse_hot_countdown("09:56"), 596)
        self.assertIsNone(parse_hot_countdown("9:40:00"))
        self.assertIsNone(parse_hot_countdown("广告"))

        overlay = HotDramaCountdownOverlay(FakeDevice(sc.xml))
        self.assertEqual(overlay.seconds(sc), 296)

    def test_ignore_clock_and_bottom(self):
        # 系统时钟在右上角，底部视频时长不在左上角
        sc = screen(node("9:40", bounds="[354,47][441,108]"),
                    node("00:15", bounds="[900,2100][1000,2160]"))
        self.assertIsNone(find_hot_countdown(sc))
        self.assertIsNone(HotDramaCountdownOverlay(FakeDevice(sc.xml)).seconds(sc))

    def test_ignore_system_clock_on_left(self):
        # 部分机型状态栏时钟落在左上角（实测 1080x2310 上 bounds≈[142,34][229,95]），
        # 不能当成热门短剧倒计时。
        sc = screen(node("9:32", rid="com.android.systemui:id/clock",
                         bounds="[142,34][229,95]"))
        self.assertIsNone(find_hot_countdown(sc))
        self.assertIsNone(HotDramaCountdownOverlay(FakeDevice(sc.xml)).seconds(sc))

    def test_last_episode(self):
        sc = screen(node("已是最后一集", bounds="[600,2100][800,2160]"))
        self.assertIsNotNone(find_last_episode(sc))
        self.assertIsNone(find_last_episode(screen(node("第1集"))))

    def test_completed_widget(self):
        sc = screen(node("已完成", bounds="[90,578][180,619]"))
        self.assertIsNotNone(find_hot_completed(sc))
        self.assertIsNone(find_hot_completed(
            screen(node("已完成", bounds="[500,1600][590,1640]"))))


class HotRecognizerTest(unittest.TestCase):
    def setUp(self):
        self.rec = Recognizer(
            device=None, modules=build_modules(),
            overlay_detector=detect_overlays,
            unknown_module=ModuleId.OTHER)

    def test_countdown_page_is_short_drama(self):
        sc = screen(node("04:56", bounds="[94,578][175,619]"),
                    node("第32集", bounds="[110,2041][224,2152]"),
                    node("全29集", bounds="[263,2041][377,2152]"))
        match = self.rec.identify_screen(sc)
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)
        self.assertEqual(match.score, 72)
        self.assertIn("hot_drama_countdown", match.signals)

    def test_system_clock_does_not_shadow_task_center(self):
        # 状态栏时钟在左上角时，任务中心不能被误判成短剧页（否则
        # is_task_center() 为假，所有依赖起点页的任务会被跳过）。
        sc = screen(node("9:32", rid="com.android.systemui:id/clock",
                         bounds="[142,34][229,95]"),
                    node(text="日常任务", bounds="[40,300][300,360]"))
        match = self.rec.identify_screen(sc)
        self.assertIs(match.module, ModuleId.TASK_CENTER)

    def test_completed_page_is_short_drama(self):
        sc = screen(node("已完成", bounds="[90,578][180,619]"),
                    node("第1集", bounds="[110,2041][224,2152]"),
                    node("全61集", bounds="[263,2041][377,2152]"))
        match = self.rec.identify_screen(sc)
        self.assertIs(match.module, ModuleId.SHORT_DRAMA)
        self.assertIn("hot_drama_completed", match.signals)


class DailyTaskProgressTest(unittest.TestCase):
    def test_progress_below_title(self):
        xml = ("<hierarchy>"
               + node(text="看热门短剧得海量金币", bounds="[165,1538][605,1597]")
               + node(text="看20分钟必得600金币 0 /5",
                      bounds="[165,1604][598,1656]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertEqual(overlay.progress("看热门短剧得海量金币"), (0, 5))

    def test_does_not_take_neighbour_row(self):
        xml = ("<hierarchy>"
               + node(text="看热门短剧得海量金币", bounds="[165,900][605,960]")
               + node(text="看20分钟必得600金币 2 /5",
                      bounds="[165,968][598,1020]")
               + node(text="刷广告视频赚金币", bounds="[165,1100][605,1160]")
               + node(text="单日最高赚80000金币, 0/50",
                      bounds="[165,1168][598,1220]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertEqual(overlay.progress("看热门短剧得海量金币"), (2, 5))

    def test_missing_title(self):
        overlay = DailyTaskEntryOverlay(FakeDevice("<hierarchy></hierarchy>"))
        self.assertIsNone(overlay.progress("看热门短剧得海量金币"))

    def test_completed_row_with_tomorrow_hint(self):
        # 复现 202 现场（2026-12-26 07:46:33）：标题仍在，按钮文案仍是
        # 「去观看」但已变灰不可进，描述变为「明日再来必得金币」，无 X/Y。
        xml = ("<hierarchy>"
               + node(text="看热门短剧得海量金币",
                      desc="看热门短剧得海量金币",
                      bounds="[165,1484][605,1543]")
               + node(desc="明日再来必得金币",
                      cls="android.view.ViewGroup",
                      bounds="[165,1543][821,1602]")
               + node(text="明日再来必得金币",
                      bounds="[165,1550][453,1602]")
               + node(desc="去观看", clickable=True,
                      bounds="[852,1497][1039,1590]")
               + node(text="去观看", bounds="[896,1522][995,1566]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertIsNone(overlay.progress("看热门短剧得海量金币"))
        self.assertTrue(overlay.is_done_hint("看热门短剧得海量金币"))

    def test_done_hint_false_when_progress_present(self):
        # 进行中行描述里有 X/Y：即使附近出现别的「明日再来」文案也不能误判
        xml = ("<hierarchy>"
               + node(text="看热门短剧得海量金币", bounds="[165,900][605,959]")
               + node(text="看20分钟必得600金币 4 /5",
                      bounds="[165,968][598,1020]")
               + node(text="明日再来",
                      bounds="[165,1200][300,1250]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertFalse(overlay.is_done_hint("看热门短剧得海量金币"))

    def test_done_hint_none_when_title_absent(self):
        overlay = DailyTaskEntryOverlay(FakeDevice("<hierarchy></hierarchy>"))
        self.assertIsNone(overlay.is_done_hint("看热门短剧得海量金币"))


class FakePage:
    """可脚本化的热门短剧页：按倒计时序列逐次返回。"""

    def __init__(self, countdowns, last_episode=False, ad=False,
                 share_panel=False, completed_after=None):
        self.countdowns = list(countdowns)
        self.last_episode_flag = last_episode
        self.ad = ad
        self.share_panel = share_panel
        self.completed_after = completed_after
        self.completed = False
        self.swipes = 0
        self._index = 0

    def snapshot(self):
        return self

    def is_hot_page(self, screen=None):
        return True

    def wait_hot_page(self, timeout=None):
        return True

    def hot_completed(self, screen=None):
        return self.completed

    def hot_countdown(self, screen=None):
        if self.completed_after is not None and self._index >= self.completed_after:
            self.completed = True
            return None
        if self._index < len(self.countdowns):
            value = self.countdowns[self._index]
            self._index += 1
            return value
        return self.countdowns[-1] if self.countdowns else None

    def last_episode(self, screen=None):
        return self.last_episode_flag

    def has_share_panel(self, screen=None):
        return self.share_panel

    def dismiss_share_panel(self):
        self.share_panel = False
        return True

    def is_ad(self, screen=None):
        return self.ad

    def on_swipe(self):
        self.swipes += 1


class FakeCenter:
    def __init__(self, progress=(0, 5), in_center=False, entry=(0, 0, 10, 10),
                 progress_seq=None, progress_offscreen=False,
                 done_hint=False, done_hint_seq=None):
        self._progress = progress
        self.progress_seq = list(progress_seq or [])
        self.in_center = in_center
        self.entry = entry
        self.progress_offscreen = progress_offscreen
        self._done_hint = done_hint
        self.done_hint_seq = list(done_hint_seq or [])
        self.done_hint_scrolls = []
        self.progress_calls = 0
        self.progress_search_calls = 0
        self.progress_search_scrolls = []
        self.find_calls = 0

    def is_task_center(self):
        return self.in_center

    def daily_task_progress(self, title, screen=None):
        self.progress_calls += 1
        if self.progress_offscreen:
            return None
        if self.progress_seq:
            return self.progress_seq.pop(0)
        return self._progress

    def find_task_progress(self, title, scrolls=0):
        self.progress_search_calls += 1
        self.progress_search_scrolls.append(scrolls)
        if self.progress_seq:
            return self.progress_seq.pop(0)
        return self._progress

    def daily_task_done(self, title, screen=None, hints=None):
        if self.done_hint_seq:
            return self.done_hint_seq.pop(0)
        return self._done_hint

    def find_task_done(self, title, scrolls=0, hints=None):
        self.done_hint_scrolls.append(scrolls)
        if self.done_hint_seq:
            return self.done_hint_seq.pop(0)
        return self._done_hint

    def _row(self, task_key):
        if self.entry is None:
            return None
        bounds = self.entry
        return TaskEntry(
            task_key, config.HOT_DRAMA_TASK_TITLE,
            config.HOT_DRAMA_TASK_TITLE, bounds, bounds,
            button_text="去观看",
            button_bounds=bounds, button_clickable=True)

    def find_task_rows(self, task_key, screen=None):
        self.find_calls += 1
        row = self._row(task_key)
        return [row] if row is not None else []

    def find_task_row(self, task_key, scrolls=0):
        self.find_calls += 1
        return self._row(task_key)

    def ensure(self, timeout=None, restarts=None):
        self.in_center = True
        return True

    def scroll_to_top(self, times=1):
        pass


class FakeNav:
    def __init__(self, page, center):
        self.page = page
        self.center = center

    def view(self, module_id):
        return self.page

    def ensure(self, target=None, **kwargs):
        self.center.in_center = True
        return True

    def step_out(self, module_id):
        return True

    def snapshot(self):
        return Screen("", "", "", ())


class FakeDeviceCtl:
    def __init__(self, page):
        self.page = page
        self.swipes = 0

    def swipe_up(self):
        self.swipes += 1
        self.page.on_swipe()


class FakeCtx:
    def __init__(self, page, center, device):
        self.nav = FakeNav(page, center)
        self.center = center
        self.device = device


def seq_for(points, start=299, step=50, floor=1):
    """构造递减的倒计时采样序列。"""
    values = []
    value = start
    for _ in range(points):
        while value > floor:
            values.append(value)
            value -= step
        values += [floor, start]
        value = start
    return values


class HotDramaRunTest(unittest.TestCase):
    @staticmethod
    def task(**kwargs):
        params = dict(max_minutes=0, sample_interval=5.0,
                      stall_seconds=999.0, max_dead=5,
                      minutes_per_point=0.1)
        params.update(kwargs)
        return WatchHotDramaTask(**params)

    @staticmethod
    def ctx(page, center):
        device = FakeDeviceCtl(page)
        return FakeCtx(page, center, device)

    def run_task(self, task, ctx):
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_hot_drama.time",
                        FakeTime()):
            task.run(ctx)

    def test_watched_time_marks_one_point_and_debug_stops(self):
        page = FakePage(seq_for(1))
        center = FakeCenter(progress=(1, 5), progress_seq=[(1, 5)])
        ctx = self.ctx(page, center)
        task = self.task(max_points=1)

        self.run_task(task, ctx)

        self.assertGreaterEqual(center.progress_search_calls, 1)
        self.assertEqual(ctx.device.swipes, 0)

    def test_completed_widget_marks_point(self):
        page = FakePage(seq_for(1), completed_after=2)
        center = FakeCenter(progress=(1, 5), progress_seq=[(1, 5)])
        ctx = self.ctx(page, center)
        task = self.task(max_points=1)

        self.run_task(task, ctx)

        self.assertTrue(page.completed)
        self.assertGreaterEqual(center.progress_search_calls, 1)

    def test_verify_searches_for_offscreen_progress(self):
        page = FakePage([])
        center = FakeCenter(progress=(2, 5), in_center=True,
                            progress_offscreen=True)
        ctx = self.ctx(page, center)
        task = self.task(entry_scrolls=3)

        progress = task._verify(ctx)

        self.assertEqual(progress, (2, 5))
        self.assertEqual(center.progress_calls, 0)
        self.assertEqual(center.progress_search_calls, 1)
        self.assertEqual(center.progress_search_scrolls, [3])

    def test_five_points_completes(self):
        page = FakePage(seq_for(5))
        center = FakeCenter(progress=(0, 5),
                            progress_seq=[(1, 5), (2, 5), (3, 5),
                                          (4, 5), (5, 5)])
        ctx = self.ctx(page, center)
        task = self.task(minutes_per_point=0.05)

        self.run_task(task, ctx)

        self.assertEqual(center.progress_search_calls, 5)

    def test_stall_swipes_and_stops_after_max_dead(self):
        page = FakePage([100, 100, 100, 100, 100])
        center = FakeCenter(progress=(0, 5))
        ctx = self.ctx(page, center)
        task = self.task(stall_seconds=0.0, max_dead=1)

        self.run_task(task, ctx)

        self.assertGreaterEqual(ctx.device.swipes, 1)

    def test_last_episode_triggers_swipe(self):
        page = FakePage([100, 100, 100, 100, 100], last_episode=True)
        center = FakeCenter(progress=(0, 5))
        ctx = self.ctx(page, center)
        task = self.task(stall_seconds=999.0, max_dead=1)

        with mock.patch.object(config, "HOT_DRAMA_STALL_CONFIRM", 0.0):
            self.run_task(task, ctx)

        self.assertGreaterEqual(ctx.device.swipes, 1)

    def test_is_reset(self):
        self.assertTrue(WatchHotDramaTask._is_reset(1, 299))
        self.assertTrue(WatchHotDramaTask._is_reset(59, 596))
        self.assertFalse(WatchHotDramaTask._is_reset(120, 90))
        self.assertFalse(WatchHotDramaTask._is_reset(120, 150))
        self.assertFalse(WatchHotDramaTask._is_reset(None, 299))


class CanStartTest(unittest.TestCase):
    @staticmethod
    def ctx(page, center):
        return FakeCtx(page, center, FakeDeviceCtl(page))

    def test_skips_when_progress_full(self):
        page = FakePage([])
        page.is_hot_page = lambda screen=None: False
        ctx = self.ctx(page, FakeCenter(progress=(5, 5), in_center=True))
        result = self.task().can_start(ctx)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")

    def test_accepts_visible_entry(self):
        page = FakePage([])
        page.is_hot_page = lambda screen=None: False
        ctx = self.ctx(page, FakeCenter(progress=(0, 5), in_center=True))
        self.assertTrue(self.task().can_start(ctx))

    def test_skips_when_not_task_center(self):
        page = FakePage([])
        page.is_hot_page = lambda screen=None: False
        ctx = self.ctx(page, FakeCenter(progress=(0, 5), in_center=False))
        self.assertFalse(self.task().can_start(ctx))

    def test_accepts_already_on_page(self):
        page = FakePage([300])
        ctx = self.ctx(page, FakeCenter(progress=(0, 5), in_center=False))
        self.assertTrue(self.task().can_start(ctx))

    def test_accepts_completed_page(self):
        page = FakePage([300])
        page.completed = True
        ctx = self.ctx(page, FakeCenter(progress=(0, 5), in_center=False))
        self.assertTrue(self.task().can_start(ctx))

    @staticmethod
    def task():
        return WatchHotDramaTask(sample_interval=0.0)


class HotDramaEntryTest(unittest.TestCase):
    """入口查找：滚动预算要覆盖长列表，入口缺失时先按进度区分是否已完成。"""

    @staticmethod
    def page():
        page = FakePage([])
        page.is_hot_page = lambda screen=None: False
        return page

    @staticmethod
    def ctx(center):
        page = HotDramaEntryTest.page()
        return FakeCtx(page, center, FakeDeviceCtl(page))

    def test_default_entry_scrolls_matches_config(self):
        task = WatchHotDramaTask()
        self.assertEqual(task.entry_scrolls, config.HOT_DRAMA_ENTRY_SCROLLS)
        self.assertGreaterEqual(task.entry_scrolls, 30)

    def test_missing_entry_with_full_progress_reports_done(self):
        center = FakeCenter(progress=(5, 5), entry=None)
        task = WatchHotDramaTask(entry_scrolls=7)
        result = task.start(self.ctx(center))
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(result.evidence.get("progress"), [5, 5])
        self.assertEqual(center.progress_search_scrolls, [7])

    def test_missing_entry_with_partial_progress_keeps_missing_reason(self):
        center = FakeCenter(progress=(4, 5), entry=None)
        task = WatchHotDramaTask(entry_scrolls=7)
        with self.assertRaises(TaskUnavailableError) as raised:
            task.start(self.ctx(center))
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(center.progress_search_scrolls, [7])

    def test_missing_entry_with_done_hint_reports_done(self):
        # 入口行找不到、进度也读不到，但滚动查找到「明日再来」完成提示 → 今日已完成
        center = FakeCenter(progress=None, entry=None, done_hint=True)
        task = WatchHotDramaTask(entry_scrolls=7)
        result = task.start(self.ctx(center))
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(center.done_hint_scrolls, [7])


class HotDramaDoneDetectionTest(unittest.TestCase):
    """完成态识别（不使用截图）：X/Y 消失 + 完成提示 / 点击标题进不去。"""

    @staticmethod
    def _start_ctx(center, clicks_to_enter=None):
        """clicks_to_enter=None 表示点多少次都进不去；整数表示第 N 次点击进入。"""
        page = FakePage([])
        page.is_hot_page = lambda screen=None: False
        clicked = {"n": 0}

        class _Device(FakeDeviceCtl):
            def __init__(self):
                super().__init__(page)
                self.in_center = True

            def click_bounds(self, bounds):
                clicked["n"] += 1
                if (clicks_to_enter is not None
                        and clicked["n"] >= clicks_to_enter):
                    page.is_hot_page = lambda screen=None: True

            def app_current(self):
                return "com.kuaishou.nebula", "com.yxcorp.gifshow.HomeActivity"

        ctx = FakeCtx(page, center, _Device())
        ctx.nav.overlays = None  # _dismiss_blockers 捕获异常忽略
        return ctx, clicked

    def test_verify_done_hint_returns_full_progress(self):
        page = FakePage([])
        center = FakeCenter(progress=None, in_center=True, done_hint=True)
        task = WatchHotDramaTask(entry_scrolls=5)
        task._initial_progress = (4, 5)
        progress = task._verify(self.ctx_only(page, center))
        self.assertEqual(progress, (5, 5))
        self.assertEqual(center.done_hint_scrolls, [5])

    @staticmethod
    def ctx_only(page, center):
        return FakeCtx(page, center, FakeDeviceCtl(page))

    def test_verify_missing_without_hint_still_none(self):
        page = FakePage([])
        center = FakeCenter(progress=None, in_center=True, done_hint=False)
        task = WatchHotDramaTask(entry_scrolls=5)
        self.assertIsNone(task._verify(self.ctx_only(page, center)))

    def test_start_timeout_with_done_hint_raises_done_once(self):
        # X/Y 消失 + 「明日再来」提示：点 1 次进不去即判完成，不再重试和恢复
        center = FakeCenter(progress=None, in_center=True, done_hint=True)
        ctx, clicked = self._start_ctx(center)
        task = WatchHotDramaTask(entry_attempts=3, entry_scrolls=5)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_hot_drama.time",
                        FakeTime(step=30.0)):
            result = task.start(ctx)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(clicked["n"], 1)

    def test_start_timeout_without_hint_only_done_after_max_attempts(self):
        # X/Y 消失但无完成提示：重试到 entry_attempts 次仍进不去才判完成
        center = FakeCenter(progress=None, in_center=True, done_hint=False)
        ctx, clicked = self._start_ctx(center)
        task = WatchHotDramaTask(entry_attempts=3, entry_scrolls=5)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_hot_drama.time",
                        FakeTime(step=30.0)):
            result = task.start(ctx)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(clicked["n"], 3)

    def test_start_timeout_still_has_progress_keeps_blocked(self):
        # 点击超时但 X/Y 仍是 (2, 5)：说明任务没完成，保持原 blocked 语义
        center = FakeCenter(progress=(2, 5), in_center=True, done_hint=False)
        ctx, clicked = self._start_ctx(center)
        task = WatchHotDramaTask(entry_attempts=2, entry_scrolls=5)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_hot_drama.time",
                        FakeTime(step=30.0)):
            self.assertFalse(task.start(ctx))
        self.assertEqual(clicked["n"], 2)

    def test_start_progress_gone_then_enters_normally(self):
        # 第一次没读到 X/Y，但点击后能进入短剧页 → 正常执行不判完成
        center = FakeCenter(progress=None, in_center=True, done_hint=True)
        ctx, clicked = self._start_ctx(center, clicks_to_enter=1)
        task = WatchHotDramaTask(entry_attempts=3, entry_scrolls=5)
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_hot_drama.time",
                        FakeTime(step=1.0)):
            self.assertTrue(task.start(ctx))

    def test_can_start_skips_done_hint_row(self):
        page = FakePage([])
        page.is_hot_page = lambda screen=None: False
        center = FakeCenter(progress=None, in_center=True, done_hint=True)
        result = WatchHotDramaTask().can_start(
            self.ctx_only(page, center))
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")

    def test_is_done_true_for_done_hint(self):
        page = FakePage([])
        center = FakeCenter(progress=None, in_center=True, done_hint=True)
        self.assertTrue(WatchHotDramaTask().is_done(
            self.ctx_only(page, center)))

    def test_run_returns_unavailable_instead_of_blocked_loop(self):
        # 完整生命周期：start() 因进不去 + X/Y 消失抛 TaskUnavailableError，
        # 由 TaskExecutor 直接映射为 UNAVAILABLE（recoveries=0），不再恢复重试。
        from coinpilot.runtime.recovery import TaskExecutor
        center = FakeCenter(progress=None, in_center=True, done_hint=True)
        ctx, clicked = self._start_ctx(center)
        task = WatchHotDramaTask(entry_attempts=3, entry_scrolls=5,
                                 sample_interval=0.0)

        class _Settings:
            io_timeout = 10.0
            progress_timeout = 60.0
            max_recoveries = 3
            restart_first = True

        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_hot_drama.time",
                        FakeTime(step=30.0)), \
                mock.patch("coinpilot.runtime.recovery.TaskExecutor._attach"), \
                mock.patch("coinpilot.runtime.recovery.TaskExecutor._detach"), \
                mock.patch("coinpilot.runtime.recovery.TaskExecutor._capture"), \
                mock.patch("coinpilot.runtime.recovery.TaskExecutor._finish"):
            result = TaskExecutor(ctx, _Settings(), None).execute(task)
        self.assertEqual(result.outcome.value, "done")
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(clicked["n"], 1)


if __name__ == "__main__":
    unittest.main()
