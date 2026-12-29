# -*- coding: utf-8 -*-
"""走路赚金币：页面识别、领取按钮解析与状态机测试。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.walk import (
    WalkModule, find_claim_actions, is_walk_page)
from coinpilot.apps.kuaishou.tasks.walk_coin import WalkCoinTask
from coinpilot.runtime.recognizer import Recognizer
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry

PKG = "com.kuaishou.nebula"
WEB_ACT = "com.yxcorp.gifshow.webview.KwaiYodaWebViewActivity"
HOME_ACT = "com.yxcorp.gifshow.HomeActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes, activity=WEB_ACT, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def walk_screen(button_text="领取264金币"):
    return make_screen(
        node("规则", clickable=True, bounds="[963,132][1050,219]"),
        node("今日步数", bounds="[162,612][918,669]"),
        node("3345", bounds="[162,666][918,852]"),
        node("已领取", bounds="[417,858][504,897]"),
        node("0金币", bounds="[555,858][663,897]"),
        node("1步", bounds="[177,780][336,813]"),
        node("1千步", bounds="[306,468][492,639]"),
        node("3千步", bounds="[588,468][774,639]"),
        node("1万步", bounds="[744,780][903,813]"),
        node("", cls="android.view.View", clickable=True,
             bounds="[234,1164][846,1443]"),
        node(button_text, cls=config.WALK_BUTTON_CLASS, clickable=True,
             bounds="[234,1164][846,1398]"),
        node("连续打卡7天领大奖已打卡0天", bounds="[39,1461][1041,1587]"),
    )


class WalkDetectionTest(unittest.TestCase):
    def test_is_walk_page(self):
        self.assertTrue(is_walk_page(walk_screen()))
        self.assertFalse(is_walk_page(make_screen(
            node("今日打卡任务", bounds="[40,400][300,460]"),
            node("去签到", cls=config.WALK_BUTTON_CLASS, clickable=True,
                 bounds="[850,400][1000,460]"))))
        self.assertFalse(is_walk_page(make_screen(
            node("今日步数", bounds="[162,612][918,669]"),
            pkg="com.example.other")))
        self.assertFalse(is_walk_page(make_screen(
            node("走路赚金币", bounds="[165,471][385,530]"),
            node("去走路", clickable=True, bounds="[852,484][1039,577]"),
            activity=HOME_ACT)))

    def test_module_detection_and_priority(self):
        screen = walk_screen()
        match = WalkModule().detect(screen)
        self.assertIs(match.module, ModuleId.WALK)
        self.assertEqual(match.score, 67)
        self.assertIn("text:今日步数", match.signals)
        self.assertIn("walk_claimable", match.signals)

        rec = Recognizer(device=None, modules=build_modules(),
                         overlay_detector=lambda s: set(),
                         unknown_module=ModuleId.OTHER)
        self.assertIs(rec.identify_screen(screen).module, ModuleId.WALK)


class WalkClaimParsingTest(unittest.TestCase):
    def test_claimable_button(self):
        actions = find_claim_actions(walk_screen("领取264金币"))
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].text, "领取264金币")

    def test_not_claimable_after_claim(self):
        screen = make_screen(
            node("今日步数"),
            node("再走6655步领188金币", cls=config.WALK_BUTTON_CLASS,
                 clickable=True, bounds="[234,1164][846,1398]"),
            node("已领取264金币", bounds="[255,530][498,589]"),
        )
        self.assertEqual(find_claim_actions(screen), [])

    def test_done_text_node_is_ignored(self):
        screen = make_screen(
            node("今日步数"),
            node("已领取", clickable=True, bounds="[100,100][200,160]"),
            node("领取264金币", cls=config.WALK_BUTTON_CLASS,
                 clickable=False, bounds="[234,1164][846,1398]"),
        )
        self.assertEqual(find_claim_actions(screen), [])

    def test_multiple_claim_buttons_sorted(self):
        screen = make_screen(
            node("今日步数"),
            node("领取108金币", cls=config.WALK_BUTTON_CLASS,
                 clickable=True, bounds="[234,1400][846,1500]"),
            node("立即领取68金币", cls=config.WALK_BUTTON_CLASS,
                 clickable=True, bounds="[234,1100][846,1200]"),
        )
        self.assertEqual(
            [n.text for n in find_claim_actions(screen)],
            ["立即领取68金币", "领取108金币"])


class FakeNode:
    def __init__(self, text):
        self.text = text
        self.desc = ""
        self.cls = config.WALK_BUTTON_CLASS
        self.clickable = True
        self.bounds = (234, 1164, 846, 1398)


class FakeScreen:
    def __init__(self, text="", nodes=()):
        self._text = text
        self.nodes = tuple(nodes)

    def joined_text(self, sep=""):
        return self._text

    def find_text(self, text, exact=True):
        return None


class FakePage:
    def __init__(self, buttons=("领取264金币",)):
        self.buttons = list(buttons)
        self.visible = True
        self.claim_node = FakeNode("")
        self.screen = FakeScreen()

    def is_visible(self, screen=None):
        return self.visible

    def wait_visible(self, timeout=None):
        return self.visible

    def snapshot(self):
        return FakeScreen(nodes=[FakeNode(b) for b in self.buttons])

    def claim_actions(self, screen=None):
        if not self.buttons:
            return []
        self.claim_node.text = self.buttons[0]
        return [self.claim_node]

    def click(self, bounds):
        if self.buttons:
            claimed = self.buttons.pop(0)
            self.screen = FakeScreen(f"已领取{claimed}金币")


class FakeDevice:
    def __init__(self, page=None, entry_bounds=None):
        self.page = page
        self.entry_bounds = entry_bounds
        self.clicks = []

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.page is not None and bounds == self.entry_bounds:
            self.page.visible = True
        elif self.page is not None:
            self.page.click(bounds)
        return bounds


class FakeCenter:
    def __init__(self, in_center=True, entry=("去走路", (0, 0, 100, 100))):
        self.in_center = in_center
        self.entry = entry
        self.scroll_top_calls = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self, timeout=None, restarts=None):
        self.in_center = True
        return True

    def find_task_row(self, task_key, scrolls=0):
        if self.entry is None:
            return None
        button_text, bounds = self.entry
        return TaskEntry(
            task_key, config.WALK_TASK_TITLE, config.WALK_TASK_TITLE,
            bounds, bounds, button_text=button_text,
            button_bounds=bounds, button_clickable=True)

    def scroll_to_top(self, times=1):
        self.scroll_top_calls += 1


class FakeNav:
    def __init__(self, page):
        self.page = page

    def view(self, module_id):
        if module_id is ModuleId.WALK:
            return self.page
        return None

    def ensure(self, target=None, **kwargs):
        return True


class FakeCtx:
    def __init__(self, page, center, device, nav):
        self.nav = nav
        self.center = center
        self.device = device


class WalkTaskTest(unittest.TestCase):
    def make_env(self, buttons=("领取264金币",)):
        page = FakePage(buttons)
        center = FakeCenter(in_center=True)
        device = FakeDevice(page=page)
        nav = FakeNav(page)
        return page, center, device, nav

    def task(self, **kwargs):
        params = dict(max_rounds=0, max_failures=3, entry_scrolls=0,
                      action_timeout=0.05,
                      round_delay_min=0, round_delay_max=0)
        params.update(kwargs)
        return WalkCoinTask(**params)

    def test_run_claims_until_no_claimable_button(self):
        page, center, device, nav = self.make_env(
            buttons=("领取264金币", "领取188金币"))
        ctx = FakeCtx(page, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.walk_coin.timing.pause"):
            self.task().run(ctx)
        self.assertEqual(len(device.clicks), 2)
        self.assertEqual(page.buttons, [])

    def test_run_stops_when_already_claimed(self):
        page, center, device, nav = self.make_env(buttons=())
        ctx = FakeCtx(page, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.walk_coin.timing.pause"):
            self.task().run(ctx)
        self.assertEqual(device.clicks, [])

    def test_run_respects_max_rounds(self):
        page, center, device, nav = self.make_env(
            buttons=("领取68金币", "领取88金币", "领取108金币"))
        ctx = FakeCtx(page, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.walk_coin.timing.pause"):
            self.task(max_rounds=2).run(ctx)
        self.assertEqual(len(device.clicks), 2)
        self.assertEqual(page.buttons, ["领取108金币"])

    def test_run_stops_after_failures_when_claim_not_confirmed(self):
        page, center, device, nav = self.make_env(buttons=("领取264金币",))
        page.click = lambda bounds: None
        ctx = FakeCtx(page, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.walk_coin.timing.pause"):
            self.task(action_timeout=0.02, max_failures=2).run(ctx)
        self.assertEqual(len(device.clicks), 2)

    def test_can_start_and_is_done(self):
        page, center, device, nav = self.make_env(buttons=("领取264金币",))
        ctx = FakeCtx(page, center, device, nav)
        task = self.task()
        self.assertTrue(task.can_start(ctx))
        self.assertFalse(task.is_done(ctx))

        page.buttons = []
        can = task.can_start(ctx)
        self.assertEqual(can.status.value, "done")
        self.assertEqual(can.code, "done.completed")
        self.assertTrue(task.is_done(ctx))

        page.visible = False
        center.in_center = True
        self.assertTrue(task.can_start(ctx))
        self.assertIsNone(task.is_done(ctx))

        center.in_center = False
        self.assertFalse(task.can_start(ctx))

    def test_start_clicks_entry_and_enters_page(self):
        page = FakePage()
        page.visible = False
        entry_bounds = (852, 484, 1039, 577)
        center = FakeCenter(in_center=True, entry=("去走路", entry_bounds))
        device = FakeDevice(page=page, entry_bounds=entry_bounds)
        nav = FakeNav(page)
        ctx = FakeCtx(page, center, device, nav)
        self.assertTrue(self.task().start(ctx))
        self.assertTrue(page.visible)
        self.assertEqual(device.clicks, [entry_bounds])

    def test_start_skips_when_entry_missing(self):
        page = FakePage()
        page.visible = False
        center = FakeCenter(in_center=True, entry=None)
        device = FakeDevice(page=page)
        nav = FakeNav(page)
        ctx = FakeCtx(page, center, device, nav)
        with self.assertRaises(TaskUnavailableError) as raised:
            self.task().start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(device.clicks, [])
        self.assertGreaterEqual(center.scroll_top_calls, 1)


if __name__ == "__main__":
    unittest.main()
