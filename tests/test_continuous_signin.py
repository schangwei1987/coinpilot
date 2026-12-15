# -*- coding: utf-8 -*-
"""连续签到X天得X元：任务行解析、状态判断与点击标题完成签到测试。"""
import unittest
from types import SimpleNamespace

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.overlays.daily_task_entry import (
    DailyTaskEntryOverlay, title_click_bounds)
from coinpilot.apps.kuaishou.tasks.continuous_signin import ContinuousSigninTask
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
HOME_ACT = "com.yxcorp.gifshow.HomeActivity"


def node(text="", desc="", cls="android.widget.TextView", clickable=False,
         bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(PKG, HOME_ACT, xml, parse_nodes(xml))


def signin_row_xml(signed=False, title="连续签到14天得0.1元"):
    if signed:
        desc = "12.4-12.17 | 已签到12/14天"
        button = "查看日历"
    else:
        desc = "12.4-12.17 | 点击领取今天奖励"
        button = "立即签到"
    return (
        node(title, desc=f"{title}&lt;font color='#000000'&gt;得0.1元&lt;/font&gt;",
             bounds="[165,1218][589,1277]")
        + node(desc, bounds="[165,1284][608,1336]")
        + node("", desc=button, cls="android.view.ViewGroup", clickable=True,
               bounds="[852,1231][1039,1324]")
        + node(button, bounds="[880,1256][1012,1300]")
    )


def signin_screen(signed=False, title="连续签到14天得0.1元"):
    return make_screen(
        node("任务中心", bounds="[104,169][288,231]"),
        node("看广告得金币", bounds="[165,800][429,859]"),
        signin_row_xml(signed=signed, title=title),
        node("刷广告视频赚金币", bounds="[165,1500][517,1559]"),
    )


class FakeCenter:
    def __init__(self, in_center=True):
        self.in_center = in_center
        self.scrolls = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self):
        return True

    def scroll_to_top(self, times=1):
        self.scrolls += times

    def scroll_up_once(self):
        self.scrolls += 1


class FakeNav:
    def __init__(self, screens):
        self.screens = list(screens)
        self.index = 0
        self.snapshots = 0

    def snapshot(self):
        self.snapshots += 1
        return self.screens[min(self.index, len(self.screens) - 1)]

    def advance(self):
        self.index = min(self.index + 1, len(self.screens) - 1)


class FakeDevice:
    def __init__(self, nav=None):
        self.nav = nav
        self.clicks = []

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.nav is not None:
            self.nav.advance()


class ContinuousSigninParsingTest(unittest.TestCase):
    def test_find_pending_row_by_title_prefix(self):
        rows = DailyTaskEntryOverlay(None).find_rows_by_title_prefix(
            config.CONTINUOUS_SIGNIN_TITLE_PREFIX,
            screen=signin_screen())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.title, "连续签到14天得0.1元")
        self.assertEqual(row.title_bounds, (165, 1218, 589, 1277))
        self.assertEqual(row.description,
                         "12.4-12.17 | 点击领取今天奖励")
        self.assertEqual(row.button_text, "立即签到")
        self.assertEqual(row.button_bounds, (852, 1231, 1039, 1324))
        self.assertTrue(ContinuousSigninTask._is_pending(row))

    def test_find_signed_row_is_not_pending(self):
        rows = DailyTaskEntryOverlay(None).find_rows_by_title_prefix(
            config.CONTINUOUS_SIGNIN_TITLE_PREFIX,
            screen=signin_screen(signed=True))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.description, "12.4-12.17 | 已签到12/14天")
        self.assertEqual(row.button_text, "查看日历")
        self.assertFalse(ContinuousSigninTask._is_pending(row))

    def test_matches_any_title_with_prefix(self):
        screen = make_screen(
            signin_row_xml(title="连续签到14天得5.4元"),
            node("连续打卡白拿新款手机", bounds="[165,1700][605,1759]"),
        )
        rows = DailyTaskEntryOverlay(None).find_rows_by_title_prefix(
            "连续签到", screen=screen)
        self.assertEqual([r.title for r in rows], ["连续签到14天得5.4元"])


class ContinuousSigninTaskTest(unittest.TestCase):
    def make_ctx(self, screens, in_center=True):
        nav = FakeNav(screens)
        device = FakeDevice(nav)
        center = FakeCenter(in_center)
        return SimpleNamespace(device=device, center=center, nav=nav)

    def test_can_start_when_pending_visible(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen()])
        self.assertTrue(task.can_start(ctx))

    def test_can_start_skips_when_signed_visible(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen(signed=True)])
        self.assertFalse(task.can_start(ctx))

    def test_can_start_waits_for_scroll_when_row_offscreen(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([make_screen(node("任务中心"))])
        self.assertTrue(task.can_start(ctx))

    def test_can_start_requires_task_center(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen()], in_center=False)
        self.assertFalse(task.can_start(ctx))

    def test_run_clicks_title_left_and_verifies_signed(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen(), signin_screen(signed=True)])

        self.assertTrue(task.start(ctx))
        task.run(ctx)

        self.assertEqual(ctx.device.clicks, [
            title_click_bounds((165, 1218, 589, 1277)),
        ])
        self.assertEqual(ctx.device.clicks[0], (165, 1218, 334, 1277))

    def test_already_signed_start_does_not_click(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen(signed=True)])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_is_done_reads_signed_state(self):
        task = ContinuousSigninTask()
        self.assertTrue(task.is_done(
            self.make_ctx([signin_screen(signed=True)])))
        self.assertFalse(task.is_done(
            self.make_ctx([signin_screen()])))
        self.assertIsNone(task.is_done(
            self.make_ctx([make_screen(node("任务中心"))])))


if __name__ == "__main__":
    unittest.main()
