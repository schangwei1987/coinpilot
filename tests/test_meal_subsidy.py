# -*- coding: utf-8 -*-
"""到饭点领饭补：页面识别、可点时段解析、广告领取与状态机测试。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules import build_modules
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.meal import (
    MealModule, find_reward_popup_close, find_slot_actions, is_meal_page,
    is_reward_popup, slot_key)
from coinpilot.apps.kuaishou.tasks.meal_subsidy import MealSubsidyTask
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


def meal_screen_mixed():
    """实测页面：早饭已领，午饭/晚饭待补签，夜宵未到点倒计时。"""
    return make_screen(
        node("21:00领夜宵补贴", bounds="[0,255][1080,384]"),
        node("+48金币", bounds="[99,501][255,567]"),
        node("早饭·已领", bounds="[99,600][258,654]"),
        node("05:00-09:00", bounds="[96,648][258,693]"),
        node("+32金币", bounds="[339,522][495,588]"),
        node("午饭待补签", cls=config.MEAL_BUTTON_CLASS, clickable=True,
             bounds="[327,588][507,663]"),
        node("+32金币", bounds="[585,522][741,588]"),
        node("晚饭待补签", cls=config.MEAL_BUTTON_CLASS, clickable=True,
             bounds="[573,588][753,663]"),
        node("+48金币", bounds="[825,525][981,591]"),
        node("夜宵", bounds="[867,579][939,633]"),
        node("21:00-24:00", bounds="[819,627][984,675]"),
        node("00:43:12后领夜宵补贴", clickable=True,
             bounds="[183,1623][897,1806]"),
        node("", cls="android.view.View", clickable=True,
             bounds="[0,1929][540,2193]"),
        node("领金币", bounds="[306,1995][381,2025]"),
        node("看广告", bounds="[207,2142][312,2184]"),
        node("", cls="android.view.View", clickable=True,
             bounds="[540,1929][1080,2193]"),
        node("领金币", bounds="[846,1995][921,2025]"),
        node("看视频", bounds="[747,2142][852,2184]"),
    )


def reward_popup_screen():
    """实测 2026-12-28：点「领取饭补48金币」后不打开广告，直接盖的领奖浮层。"""
    return make_screen(
        node("领早饭补贴啦!", bounds="[0,255][1080,384]"),
        node("领取饭补48金币", clickable=True, bounds="[168,1650][912,1839]"),
        node("恭喜获得早饭补贴", bounds="[285,657][795,723]"),
        node("记得11:00-14:00来领午饭补贴哦", bounds="[273,738][807,798]"),
        node("48金币", bounds="[477,1155][603,1284]"),
        node("", cls="android.view.View", clickable=True,
             bounds="[192,1350][888,1515]"),
        node("看广告最多再得", bounds="[243,1401][609,1464]"),
        node("", clickable=True, bounds="[480,1563][600,1683]"),
        node("", clickable=True, bounds="[33,168][129,264]"),
        node("", clickable=True, bounds="[852,840][1035,1011]"),
    )


class MealDetectionTest(unittest.TestCase):
    def test_is_meal_page(self):
        self.assertTrue(is_meal_page(meal_screen_mixed()))
        self.assertFalse(is_meal_page(make_screen(
            node("日常任务", bounds="[40,977][300,1040]"),
            node("到饭点领饭补", bounds="[165,1005][429,1064]"),
            node("去补签", clickable=True, bounds="[896,1043][995,1087]"),
            activity=HOME_ACT)))
        self.assertFalse(is_meal_page(make_screen(
            node("今日打卡任务", bounds="[40,400][300,460]"),
            node("去签到", cls=config.MEAL_BUTTON_CLASS, clickable=True,
                 bounds="[850,400][1000,460]"))))
        self.assertFalse(is_meal_page(make_screen(
            node("21:00领夜宵补贴"), pkg="com.example.other")))

    def test_module_detection_and_priority(self):
        screen = meal_screen_mixed()
        match = MealModule().detect(screen)
        self.assertIs(match.module, ModuleId.MEAL)
        self.assertEqual(match.score, 66)
        self.assertIn("text:待补签", match.signals)
        self.assertIn("meal_pending", match.signals)

        rec = Recognizer(device=None, modules=build_modules(),
                         overlay_detector=lambda s: set(),
                         unknown_module=ModuleId.OTHER)
        self.assertIs(rec.identify_screen(screen).module, ModuleId.MEAL)


class MealSlotParsingTest(unittest.TestCase):
    def test_find_pending_buttons_skips_future_and_claimed(self):
        actions = find_slot_actions(meal_screen_mixed())
        self.assertEqual([n.text for n in actions],
                         ["午饭待补签", "晚饭待补签"])
        self.assertEqual([slot_key(n.text) for n in actions],
                         ["午饭", "晚饭"])

    def test_lunch_before_dinner_by_position(self):
        screen = make_screen(
            node("晚饭待补签", cls=config.MEAL_BUTTON_CLASS,
                 clickable=True, bounds="[573,588][753,663]"),
            node("午饭待补签", cls=config.MEAL_BUTTON_CLASS,
                 clickable=True, bounds="[327,588][507,663]"),
        )
        self.assertEqual(
            [n.text for n in find_slot_actions(screen)],
            ["午饭待补签", "晚饭待补签"])

    def test_ready_main_button_is_actionable_but_countdown_is_not(self):
        screen = make_screen(
            node("21:00领夜宵补贴", bounds="[0,255][1080,384]"),
            node("00:43:12后领夜宵补贴", clickable=True,
                 bounds="[183,1623][897,1806]"),
            node("领夜宵补贴", clickable=True,
                 bounds="[183,1623][897,1806]"),
        )
        actions = find_slot_actions(screen)
        self.assertEqual([n.text for n in actions], ["领夜宵补贴"])

    def test_real_ready_main_button_without_slot_name(self):
        """实测到点主按钮文案「领取饭补48金币」不含时段名，也必须可点。"""
        screen = make_screen(
            node("领夜宵补贴啦!", bounds="[0,255][1080,384]"),
            node("早饭·已领", bounds="[99,600][258,654]"),
            node("午饭已补签", bounds="[366,579][474,633]"),
            node("晚饭已补签", bounds="[606,579][714,633]"),
            node("夜宵", bounds="[867,579][939,633]"),
            node("21:00-24:00", bounds="[822,627][984,675]"),
            node("领取饭补48金币", clickable=True,
                 bounds="[177,1623][903,1806]"),
            node("看广告", bounds="[207,2142][312,2184]"),
        )
        actions = find_slot_actions(screen)
        self.assertEqual([n.text for n in actions], ["领取饭补48金币"])

    def test_countdown_only_is_not_actionable(self):
        screen = make_screen(
            node("21:00领夜宵补贴", bounds="[0,255][1080,384]"),
            node("00:43:12后领夜宵补贴", clickable=True,
                 bounds="[183,1623][897,1806]"),
            node("夜宵", bounds="[867,579][939,633]"),
        )
        self.assertEqual(find_slot_actions(screen), [])

    def test_claimed_buttons_are_not_actionable(self):
        screen = make_screen(
            node("早饭已补签", cls=config.MEAL_BUTTON_CLASS,
                 clickable=True, bounds="[96,588][276,663]"),
            node("午饭已领", cls=config.MEAL_BUTTON_CLASS,
                 clickable=True, bounds="[339,588][519,663]"),
            node("晚饭已完成", cls=config.MEAL_BUTTON_CLASS,
                 clickable=True, bounds="[579,588][759,663]"),
        )
        self.assertEqual(find_slot_actions(screen), [])


class FakeNode:
    def __init__(self, text, bounds, desc=""):
        self.text = text
        self.desc = desc
        self.bounds = bounds
        self.cls = config.MEAL_BUTTON_CLASS
        self.clickable = True


class FakeScreen:
    pkg = PKG
    activity = WEB_ACT
    xml = "<hierarchy></hierarchy>"

    def __init__(self, nodes=()):
        self.nodes = tuple(nodes)

    def contains_text(self, *hints):
        return any(h in self.xml for h in hints if h)


class FakePage:
    """饭补页状态机：记录待处理时段，点击后由 FakeDevice 触发广告。"""

    def __init__(self, pending=("早饭", "午饭", "晚饭", "夜宵")):
        self.pending = list(pending)
        self.visible = False
        self.snapshot_calls = 0
        self.key_by_bounds = {}
        self.bounds_by_key = {}
        y = 588
        for i, key in enumerate(("早饭", "午饭", "晚饭", "夜宵")):
            bounds = (100 + i * 260, y, 300 + i * 260, y + 75)
            self.bounds_by_key[key] = bounds
            self.key_by_bounds[bounds] = key

    def is_visible(self, screen=None):
        return self.visible

    def wait_visible(self, timeout=None):
        return self.visible

    def make_screen(self):
        nodes = []
        for key in ("早饭", "午饭", "晚饭", "夜宵"):
            bounds = self.bounds_by_key[key]
            if key in self.pending:
                nodes.append(FakeNode(f"{key}待补签", bounds))
            else:
                nodes.append(FakeNode(f"{key}已领", bounds, desc="已领"))
        return FakeScreen(nodes)

    def snapshot(self):
        self.snapshot_calls += 1
        return self.make_screen()

    def slot_actions(self, screen=None):
        return [FakeNode(f"{k}待补签", self.bounds_by_key[k])
                for k in self.pending]

    def is_pending(self, screen, key):
        return key in self.pending

    def mark_done(self, key):
        if key in self.pending:
            self.pending.remove(key)


class FakeAd:
    def __init__(self):
        self.visible = False
        self.watch_count = 0

    def is_visible(self):
        return self.visible

    def is_surprise_form(self):
        return False

    def wait_countdown(self, timeout=None, interval=None):
        return "20s后可领取32金币"

    def wait_claimed(self, timeout=None, interval=None):
        self.watch_count += 1
        return True


class FakeDevice:
    def __init__(self, page=None, ad=None, entry_bounds=None):
        self.page = page
        self.ad = ad
        self.entry_bounds = entry_bounds
        self.clicks = []
        self.backs = 0
        self.current_key = None

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if bounds == self.entry_bounds and self.page is not None:
            self.page.visible = True
            return bounds
        if self.ad is not None and self.page is not None:
            key = self.page.key_by_bounds.get(bounds)
            if key is not None and key in self.page.pending:
                self.current_key = key
                self.ad.visible = True
        return bounds

    def press_back(self):
        self.backs += 1
        if self.ad is not None and self.ad.visible:
            self.ad.visible = False
            if self.page is not None and self.current_key is not None:
                self.page.mark_done(self.current_key)


class FakeCenter:
    def __init__(self, in_center=True, entry=("去补签", (0, 0, 100, 100))):
        self.in_center = in_center
        self.entry = entry
        self.ensure_calls = 0
        self.scroll_top_calls = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self, timeout=None, restarts=None):
        self.in_center = True
        self.ensure_calls += 1
        return True

    def find_task_row(self, task_key, scrolls=0):
        if self.entry is None:
            return None
        button_text, bounds = self.entry
        return TaskEntry(
            task_key, config.MEAL_TASK_TITLE, config.MEAL_TASK_TITLE,
            bounds, bounds, button_text=button_text,
            button_bounds=bounds, button_clickable=True)

    def scroll_to_top(self, times=1):
        self.scroll_top_calls += 1


class _Named:
    def __init__(self, module):
        self.module = module


class FakeCloseButton:
    def find(self, kinds=()):
        return None


class FakeOverlays:
    def __init__(self):
        self.close_button = FakeCloseButton()


class FakeNav:
    def __init__(self, page, ad, center, device):
        self.page = page
        self.ad = ad
        self.center = center
        self.device = device
        self.overlays = FakeOverlays()
        self.wait_target_calls = []

    def view(self, module_id):
        if module_id is ModuleId.MEAL:
            return self.page
        if module_id is ModuleId.AD_VIDEO:
            return self.ad
        return None

    def identify(self):
        if self.ad.visible:
            return _Named(ModuleId.AD_VIDEO)
        if self.page.visible:
            return _Named(ModuleId.MEAL)
        return _Named(ModuleId.TASK_CENTER)

    def wait_target(self, target=None, timeout=15.0):
        self.wait_target_calls.append(target)
        if target is ModuleId.MEAL:
            return self.page.visible
        return False

    def leave(self, target=None, timeout=None):
        return False

    def ensure(self, target=None, **kwargs):
        return True

    def restart(self, target=None, **kwargs):
        return True


class FakeCtx:
    def __init__(self, page, ad, center, device, nav):
        self.nav = nav
        self.center = center
        self.device = device


class MealTaskTest(unittest.TestCase):
    def make_env(self, pending=("早饭", "午饭", "晚饭", "夜宵")):
        page = FakePage(pending)
        page.visible = True
        ad = FakeAd()
        center = FakeCenter(in_center=True)
        device = FakeDevice(page=page, ad=ad)
        nav = FakeNav(page, ad, center, device)
        return page, ad, center, device, nav

    def task(self, **kwargs):
        params = dict(max_rounds=0, max_failures=3, entry_scrolls=0,
                      click_wait=0.2, slot_update_timeout=0.2,
                      round_delay_min=0, round_delay_max=0)
        params.update(kwargs)
        return MealSubsidyTask(**params)

    def test_run_clicks_each_pending_slot_until_done(self):
        page, ad, center, device, nav = self.make_env()
        ctx = FakeCtx(page, ad, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.timing.pause"):
            result = self.task().run(ctx)

        self.assertEqual(page.pending, [])
        self.assertEqual(len(device.clicks), 4)
        self.assertEqual(ad.watch_count, 4)
        self.assertEqual(device.backs, 4)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["rounds"], 4)
        self.assertEqual(set(result.evidence["slots"].values()), {"done"})

    def test_run_stops_when_no_actionable_slots(self):
        page, ad, center, device, nav = self.make_env(pending=())
        ctx = FakeCtx(page, ad, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.timing.pause"):
            result = self.task().run(ctx)
        self.assertEqual(device.clicks, [])
        self.assertEqual(ad.watch_count, 0)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.reason, "四个饭补时段均已领取")
        self.assertEqual(result.evidence["rounds"], 0)
        self.assertEqual(set(result.evidence["slots"].values()), {"done"})

    def test_run_respects_max_rounds(self):
        page, ad, center, device, nav = self.make_env()
        ctx = FakeCtx(page, ad, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.timing.pause"):
            self.task(max_rounds=2).run(ctx)
        self.assertEqual(len(device.clicks), 2)
        self.assertEqual(page.pending, ["晚饭", "夜宵"])

    def test_run_stops_after_failures_when_slot_never_updates(self):
        page, ad, center, device, nav = self.make_env(pending=("早饭",))
        # 点击后既不打开广告也不更新状态
        device.click_bounds = lambda bounds: device.clicks.append(bounds)
        ctx = FakeCtx(page, ad, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.timing.pause"):
            self.task(click_wait=0.05, max_failures=2).run(ctx)
        self.assertEqual(len(device.clicks), 2)

    def test_can_start_and_is_done(self):
        page, ad, center, device, nav = self.make_env(pending=("午饭",))
        ctx = FakeCtx(page, ad, center, device, nav)
        task = self.task()
        self.assertTrue(task.can_start(ctx))
        self.assertFalse(task.is_done(ctx))

        page.pending = []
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
        page = FakePage(pending=("午饭",))
        page.visible = False
        ad = FakeAd()
        entry_bounds = (852, 1018, 1039, 1111)
        center = FakeCenter(in_center=True, entry=("去补签", entry_bounds))
        device = FakeDevice(page=page, ad=ad, entry_bounds=entry_bounds)
        nav = FakeNav(page, ad, center, device)
        ctx = FakeCtx(page, ad, center, device, nav)
        self.assertTrue(self.task().start(ctx))
        self.assertTrue(page.visible)
        self.assertEqual(device.clicks, [entry_bounds])

    def test_start_skips_when_entry_missing(self):
        page = FakePage()
        page.visible = False
        ad = FakeAd()
        center = FakeCenter(in_center=True, entry=None)
        device = FakeDevice(page=page, ad=ad)
        nav = FakeNav(page, ad, center, device)
        ctx = FakeCtx(page, ad, center, device, nav)
        with self.assertRaises(TaskUnavailableError) as raised:
            self.task().start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(device.clicks, [])
        self.assertGreaterEqual(center.scroll_top_calls, 1)

    def test_start_returns_false_when_task_center_unreachable(self):
        page = FakePage()
        page.visible = False
        ad = FakeAd()
        center = FakeCenter(in_center=True, entry=("去补签", (0, 0, 10, 10)))
        center.ensure = lambda *a, **k: False
        device = FakeDevice(page=page, ad=ad)
        nav = FakeNav(page, ad, center, device)
        ctx = FakeCtx(page, ad, center, device, nav)
        self.assertFalse(self.task().start(ctx))
        self.assertEqual(device.clicks, [])

    def test_reward_popup_is_detected_and_centered_close_found(self):
        screen = reward_popup_screen()
        self.assertTrue(is_reward_popup(screen))
        node = find_reward_popup_close(screen)
        self.assertIsNotNone(node)
        # 底部居中的无文案 X，而不是「看广告最多再得…金币」或页面其它按钮
        self.assertEqual(node.bounds, (480, 1563, 600, 1683))
        self.assertFalse(is_reward_popup(meal_screen_mixed()))

    def test_click_showing_reward_popup_counts_as_done(self):
        page = FakePage(pending=("早饭",))
        page.visible = True
        ad = FakeAd()
        center = FakeCenter(in_center=True)
        device = FakeDevice(page=page, ad=None)
        popup = {"on": False}
        page.snapshot = lambda: (
            reward_popup_screen() if popup["on"] else page.make_screen())

        def click(bounds):
            device.clicks.append(bounds)
            if bounds == page.bounds_by_key["早饭"]:
                popup["on"] = True
            elif bounds == (480, 1563, 600, 1683):
                popup["on"] = False
                page.mark_done("早饭")
            return bounds

        device.click_bounds = click
        nav = FakeNav(page, ad, center, device)
        ctx = FakeCtx(page, ad, center, device, nav)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.timing.pause"):
            result = self.task(click_wait=2.0).run(ctx)

        self.assertEqual(result.status.value, "done")
        self.assertEqual(device.clicks, [
            page.bounds_by_key["早饭"], (480, 1563, 600, 1683)])

    def test_live_form_ad_is_watched_and_closed(self):
        """点击时段后打开直播形式广告（无倒计时）也要能识别并消费。"""
        page = FakePage(pending=("早饭",))
        page.visible = True
        live_screen = Screen(
            PKG,
            "com.yxcorp.gifshow.detail.PhotoDetailActivity",
            '<hierarchy><node resource-id="com.kuaishou.nebula.'
            'live_audience_plugin:id/live_close" /></hierarchy>',
            ())
        state = {"live": False}

        def snapshot():
            page.snapshot_calls += 1
            return live_screen if state["live"] else page.make_screen()

        page.snapshot = snapshot
        ad = FakeAd()  # 普通奖励视频页始终不可见
        center = FakeCenter(in_center=True)
        device = FakeDevice(page=page, ad=None)

        def click(bounds):
            device.clicks.append(bounds)
            state["live"] = True  # 点击时段后进入直播间形态广告
            return bounds

        device.click_bounds = click
        nav = FakeNav(page, ad, center, device)
        ctx = FakeCtx(page, ad, center, device, nav)

        def leave_to(nav_, target, timeout=None):
            state["live"] = False
            page.mark_done("早饭")
            return True

        session = mock.Mock()
        session.watch_one.return_value = SimpleNamespace(
            kind="live_closed", text="closed")
        session.leave_to.side_effect = leave_to

        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.AdSession",
                return_value=session), mock.patch(
                "coinpilot.apps.kuaishou.tasks.meal_subsidy.timing.pause"):
            result = self.task(click_wait=2.0, slot_update_timeout=0.2).run(
                ctx)

        self.assertTrue(session.watch_one.call_args.kwargs["known_live"])
        self.assertEqual(page.pending, [])
        self.assertEqual(result.status.value, "done")


if __name__ == "__main__":
    unittest.main()
