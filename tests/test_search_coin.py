# -*- coding: utf-8 -*-
"""搜索赚金币：页面识别、倒计时解析、入口点击与任务状态机。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.search import (
    SearchModule, SearchView, find_pendant, find_search_button,
    is_search_home, is_search_result, is_search_screen, parse_countdown)
from coinpilot.apps.kuaishou.tasks.search_coin import SearchCoinTask
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry
from coinpilot.runtime.recognizer import Recognizer
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
SEARCH_ACT = "com.yxcorp.plugin.search.SearchActivity"
HOME_ACT = "com.yxcorp.gifshow.HomeActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes, activity=SEARCH_ACT, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def home_screen():
    return make_screen(
        node("粮豆风尔专卖店", bounds="[162,184][456,224]"),
        node("搜索", rid=config.SEARCH_BUTTON_RID, clickable=True,
             bounds="[933,173][1023,234]"),
        node("历史搜索", bounds="[57,303][769,352]"),
        node("搜索发现", bounds="[57,743][225,792]"),
    )


def result_screen(countdown="倒计时 00:15"):
    nodes = [
        node("粮豆风尔专卖店", rid=config.SEARCH_QUERY_RID, clickable=True,
             bounds="[162,159][852,249]"),
        node("综合", bounds="[40,304][130,369]"),
    ]
    if countdown is not None:
        nodes.append(node(countdown, rid=config.SEARCH_PENDANT_RID,
                          bounds="[840,1041][1080,1122]"))
    return make_screen(*nodes)


class SearchParsingTest(unittest.TestCase):
    def test_parse_countdown(self):
        self.assertEqual(parse_countdown("倒计时 00:15"), 15)
        self.assertEqual(parse_countdown("00:09"), 9)
        self.assertEqual(parse_countdown("倒计时 01:02"), 62)
        self.assertIsNone(parse_countdown("广告"))

    def test_find_pendant(self):
        self.assertIsNotNone(find_pendant(result_screen()))
        self.assertIsNone(find_pendant(result_screen(countdown=None)))

    def test_find_search_button_ignores_keyboard(self):
        screen = make_screen(
            node("搜索", rid=config.SEARCH_BUTTON_RID, clickable=True,
                 bounds="[933,173][1023,234]"),
            node("历史搜索", bounds="[57,303][769,352]"),
            node("搜索", clickable=True, bounds="[860,1980][1060,2140]"),
        )
        btn = find_search_button(screen)
        self.assertIsNotNone(btn)
        self.assertEqual(btn.bounds, (933, 173, 1023, 234))


class SearchDetectionTest(unittest.TestCase):
    def test_home_and_result(self):
        home = home_screen()
        self.assertTrue(is_search_screen(home))
        self.assertTrue(is_search_home(home))
        self.assertFalse(is_search_result(home))

        result = result_screen()
        self.assertTrue(is_search_screen(result))
        self.assertTrue(is_search_result(result))
        self.assertFalse(is_search_home(result))

    def test_module_scores(self):
        home = SearchModule().detect(home_screen())
        self.assertIs(home.module, ModuleId.SEARCH)
        self.assertEqual(home.score, 62)
        self.assertIn("text:历史搜索", home.signals)

        result = SearchModule().detect(result_screen())
        self.assertIs(result.module, ModuleId.SEARCH)
        self.assertEqual(result.score, 66)

    def test_activity_only_fallback(self):
        screen = make_screen(node("加载中", bounds="[400,1100][680,1160]"))
        match = SearchModule().detect(screen)
        self.assertIs(match.module, ModuleId.SEARCH)
        self.assertEqual(match.score, 60)

    def test_task_center_entry_is_not_search(self):
        screen = make_screen(
            node("日常任务", bounds="[40,977][300,1040]"),
            node("搜索赚金币", bounds="[165,1768][385,1827]"),
            node("", desc="去搜索", cls="android.view.ViewGroup",
                 clickable=True, bounds="[852,1781][1039,1874]"),
            activity=HOME_ACT,
        )
        self.assertFalse(is_search_screen(screen))
        self.assertIsNone(SearchModule().detect(screen))

    def test_other_package_is_not_search(self):
        screen = make_screen(node("历史搜索", bounds="[57,303][769,352]"),
                             pkg="com.example.other")
        self.assertIsNone(SearchModule().detect(screen))

    def test_recognizer_picks_search(self):
        rec = Recognizer(device=None, modules=build_modules(),
                         overlay_detector=lambda screen: set(),
                         unknown_module=ModuleId.OTHER)
        self.assertIs(rec.identify_screen(result_screen()).module,
                      ModuleId.SEARCH)
        self.assertIs(rec.identify_screen(home_screen()).module,
                      ModuleId.SEARCH)


class SearchViewTest(unittest.TestCase):
    def test_countdown_and_query(self):
        view = SearchView(device=None, nav=None)
        self.assertEqual(view.countdown_seconds(result_screen()), 15)
        self.assertEqual(view.query_text(result_screen()), "粮豆风尔专卖店")
        self.assertIsNone(view.countdown_seconds(home_screen()))
        # 个别版本倒计时结束后把挂件文案改成「已完成」
        self.assertEqual(
            view.countdown_seconds(result_screen("已完成")), 0)


class FakeDevice:
    def __init__(self):
        self.clicks = []
        self.backs = 0

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        return bounds

    def press_back(self):
        self.backs += 1

    def swipe_up(self):
        pass


class FakePage:
    """搜索页状态机：入口页 → 结果页 → 离开。"""

    def __init__(self, browse_ok=True, progress=(0, 2)):
        self.visible = False
        self.home = False
        self.result = False
        self.browse_ok = browse_ok
        self.search_taps = 0
        self.browses = 0

    def is_visible(self, screen=None):
        return self.visible

    def is_home(self, screen=None):
        return self.home

    def is_result(self, screen=None):
        return self.result

    def wait_visible(self, timeout=None):
        self.visible = True
        self.home = True
        return True

    def query_text(self, screen=None):
        return "测试搜索词"

    def tap_search(self, screen=None):
        self.search_taps += 1
        self.home = False
        self.result = True
        return True

    def wait_result(self, timeout=None):
        return self.result

    def browse_until_done(self, swipe_interval=None):
        self.browses += 1
        self.result = False
        return self.browse_ok

    def leave_to_task_center(self, timeout=None):
        self.visible = False
        self.home = False
        self.result = False
        return True


class FakeCenter:
    def __init__(self, progress=(0, 2), progress_seq=None,
                 entry=(0, 0, 10, 10), done_entry=None):
        self.progress = progress
        self.progress_seq = list(progress_seq or [])
        self.entry = entry
        self.done_entry = done_entry
        self.in_center = False
        self.progress_calls = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self, timeout=None, restarts=None):
        self.in_center = True
        return True

    def find_task_row(self, task_key, scrolls=0):
        if self.entry is not None:
            bounds = self.entry
            button_text = "去搜索"
        elif self.done_entry is not None:
            bounds = self.done_entry
            button_text = config.SEARCH_DONE_TEXT
        else:
            return None
        return TaskEntry(
            task_key, config.SEARCH_TASK_TITLE, config.SEARCH_TASK_TITLE,
            bounds, bounds, button_text=button_text,
            button_bounds=bounds, button_clickable=True)

    def find_task_progress(self, title, scrolls=0):
        self.progress_calls += 1
        if self.progress_seq:
            self.progress = self.progress_seq.pop(0)
        return self.progress

    def daily_task_progress(self, title):
        return self.progress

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

    def restart(self, target=None, **kwargs):
        self.center.in_center = True
        self.page.visible = False
        self.page.home = False
        self.page.result = False
        return True

    def leave(self, target=None, timeout=None):
        ok = self.page.leave_to_task_center()
        self.center.in_center = True
        return ok

    def at(self, target):
        return self.center.in_center


class FakeCtx:
    def __init__(self, page, center, device=None):
        self.nav = FakeNav(page, center)
        self.center = center
        self.device = device or FakeDevice()


class SearchTaskTest(unittest.TestCase):
    def task(self, **kwargs):
        params = dict(max_rounds=0, max_failures=3, entry_scrolls=0,
                      round_delay_min=0, round_delay_max=0)
        params.update(kwargs)
        return SearchCoinTask(**params)

    def run_task(self, task, ctx):
        with mock.patch("coinpilot.apps.kuaishou.tasks.search_coin.timing.pause"):
            task.run(ctx)

    def test_two_searches_until_progress_full(self):
        page = FakePage(browse_ok=True)
        center = FakeCenter(progress=(0, 2), progress_seq=[
            (0, 2), (1, 2), (1, 2), (2, 2),
        ])
        ctx = FakeCtx(page, center)
        self.run_task(self.task(), ctx)

        self.assertEqual(page.search_taps, 2)
        self.assertEqual(page.browses, 2)
        self.assertEqual(len(ctx.device.clicks), 2)

    def test_stops_after_max_failures(self):
        page = FakePage(browse_ok=False)
        center = FakeCenter(progress=(0, 2))
        ctx = FakeCtx(page, center)
        self.run_task(self.task(max_failures=2), ctx)

        self.assertEqual(page.browses, 2)
        self.assertEqual(page.search_taps, 2)

    def test_can_start(self):
        page = FakePage()
        center = FakeCenter(progress=(0, 2), entry=(0, 0, 10, 10))
        page.visible = True
        self.assertTrue(self.task().can_start(FakeCtx(page, center)))

        page.visible = False
        center.in_center = True
        self.assertTrue(self.task().can_start(FakeCtx(page, center)))

        center.progress = (2, 2)
        result = self.task().can_start(FakeCtx(page, center))
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")

    def test_is_done(self):
        page = FakePage()
        center = FakeCenter(progress=(2, 2))
        page.visible = False
        center.in_center = True
        self.assertTrue(self.task().is_done(FakeCtx(page, center)))

        center.progress = (1, 2)
        self.assertFalse(self.task().is_done(FakeCtx(page, center)))

        center.progress = None
        self.assertIsNone(self.task().is_done(FakeCtx(page, center)))

    def test_start_raises_unavailable_when_entry_missing(self):
        page = FakePage()
        center = FakeCenter(progress=(0, 2), entry=None, done_entry=None)
        ctx = FakeCtx(page, center)
        with self.assertRaises(TaskUnavailableError) as raised:
            self.task().start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(ctx.device.clicks, [])

    def test_start_recognizes_completed_button(self):
        page = FakePage()
        center = FakeCenter(progress=(2, 2), entry=None,
                            done_entry=(0, 0, 10, 10))
        ctx = FakeCtx(page, center)
        result = self.task().start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日搜索任务已完成")
        self.assertEqual(ctx.device.clicks, [])


if __name__ == "__main__":
    unittest.main()
