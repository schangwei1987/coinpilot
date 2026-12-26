# -*- coding: utf-8 -*-
"""观看直播赚海量金币（watch-live）：挂件解析、精确匹配与异常重进流程测试。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import cli as ks_cli
from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.apps.kuaishou.tasks.watch_live import (
    STATE_COUNTDOWN, STATE_DONE, STATE_UNKNOWN, WatchLiveTask,
    find_pendant_text, is_live_room, parse_pendant_state)
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry

KS_PKG = "com.kuaishou.nebula"
LIVE_ACTIVITY = "com.kuaishou.live.core.basic.activity.LiveSlideActivity"
HOME_ACTIVITY = "com.yxcorp.gifshow.HomeActivity"
PENDANT_RID = config.LIVE_PENDANT_STATUS_RID


def node(text="", desc="", rid="", clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="android.widget.TextView" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes, activity=LIVE_ACTIVITY):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(KS_PKG, activity, xml, parse_nodes(xml))


def live_screen(text="倒计时14:51", with_pendant=True):
    nodes = [
        node("", rid="com.kuaishou.nebula.live_audience_plugin:id/live_close",
             clickable=True, bounds="[978,141][1050,213]"),
    ]
    if with_pendant:
        nodes.append(node(text, rid=PENDANT_RID, bounds="[840,1041][1080,1122]"))
    return make_screen(*nodes)


def home_screen():
    return make_screen(
        node("观看直播赚海量金币", bounds="[165,1118][561,1177]"),
        node("去观看", bounds="[896,1156][995,1200]"),
        activity=HOME_ACTIVITY,
    )


def entry(button="去观看", description="精彩直播，看得越多赚得越多",
          title="观看直播赚海量金币"):
    return TaskEntry(
        task_key="watch-live",
        display_name="观看直播赚海量金币",
        title=title,
        title_bounds=(165, 1118, 561, 1177),
        title_click_bounds=(165, 1118, 340, 1177),
        description=description,
        button_text=button,
        button_bounds=(852, 1131, 1039, 1224),
        button_clickable=True)


class ParseTest(unittest.TestCase):
    def test_pendant_state(self):
        self.assertEqual(parse_pendant_state("倒计时14:51"), (STATE_COUNTDOWN, 891))
        self.assertEqual(parse_pendant_state("倒计时 03:05"), (STATE_COUNTDOWN, 185))
        self.assertEqual(parse_pendant_state("00:09"), (STATE_COUNTDOWN, 9))
        self.assertEqual(parse_pendant_state("倒计时00：00"), (STATE_COUNTDOWN, 0))
        self.assertEqual(parse_pendant_state("已完成"), (STATE_DONE, None))
        self.assertEqual(parse_pendant_state("已完成！"), (STATE_DONE, None))
        self.assertEqual(parse_pendant_state(""), (STATE_UNKNOWN, None))
        self.assertEqual(parse_pendant_state("抽大奖"), (STATE_UNKNOWN, None))

    def test_find_pendant_by_rid(self):
        # 不解析直播间红包倒计时「03:25」等非任务控件
        screen = make_screen(
            node("03:25", rid="com.kuaishou.nebula.live_audience_plugin:id/live_red_packet_status_text"),
            node("倒计时14:50", rid=PENDANT_RID),
        )
        self.assertEqual(find_pendant_text(screen), "倒计时14:50")

    def test_is_live_room(self):
        self.assertTrue(is_live_room(live_screen()))
        self.assertFalse(is_live_room(home_screen(), HOME_ACTIVITY))
        self.assertTrue(is_live_room(home_screen(), LIVE_ACTIVITY))


class TitleRuleTest(unittest.TestCase):
    def test_exact_title_only(self):
        rule = task_title_rule("watch-live")
        self.assertTrue(rule.matches("观看直播赚海量金币", "去观看"))
        self.assertFalse(rule.matches("观看直播赚金币", "去观看"))
        self.assertFalse(rule.matches("看直播赚海量金币", "去观看"))
        self.assertFalse(rule.matches("看直播", "去观看"))


class FakeTime:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def monotonic(self):
        self.t += 1.0
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


class FakeDevice:
    def __init__(self):
        self.screen = home_screen()
        self.activity = HOME_ACTIVITY
        self.clicks = []
        self.backs = 0

    def app_current(self):
        return KS_PKG, self.activity

    def window_size(self):
        return 1080, 2310

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        # 点击标题或「去观看」按钮模拟进入直播间
        if bounds in ((165, 1118, 340, 1177), (165, 1118, 561, 1177),
                      (852, 1131, 1039, 1224)):
            self.enter_live()

    def enter_live(self):
        self.activity = LIVE_ACTIVITY
        self.screen = live_screen("倒计时14:59")

    def press_back(self):
        self.backs += 1
        self.activity = HOME_ACTIVITY
        self.screen = home_screen()

    def swipe(self, *args, **kwargs):
        self.press_back()


class FakeNav:
    def __init__(self, device):
        self.device = device

    def snapshot(self):
        return self.device.screen

    def ensure(self, *args, **kwargs):
        return True


class FakeCenter:
    def __init__(self, row=None):
        self.row = row if row is not None else entry()
        self.ensured = 0

    def is_task_center(self):
        return True

    def ensure(self):
        self.ensured += 1
        return True

    def find_task_row(self, key, scrolls=0):
        return self.row


class FakeCtx:
    def __init__(self, device, center):
        self.device = device
        self.center = center
        self.nav = FakeNav(device)
        self.task_entry = None


class WatchLiveFlowTest(unittest.TestCase):
    def setUp(self):
        self.mono_val = [0.0]
        # 用 fake monotonic + fake sleep 加速测试
        self.sleep_patch = mock.patch("time.sleep", side_effect=self._sleep)
        self.sleep_patch.start()

    def _mono(self):
        self.mono_val[0] += 1.0
        return self.mono_val[0]

    def _sleep(self, seconds):
        self.mono_val[0] += seconds

    def tearDown(self):
        self.sleep_patch.stop()

    def run_task(self, task):
        device = FakeDevice()
        center = FakeCenter()
        ctx = FakeCtx(device, center)
        with mock.patch("time.monotonic", side_effect=self._mono):
            result = task.run(ctx)
        return result, device, center

    def test_done_when_pendant_completed(self):
        device = FakeDevice()
        ctx = FakeCtx(device, FakeCenter())
        self.assertTrue(WatchLiveTask(sample_interval=30).start(ctx))
        self.assertEqual(device.activity, LIVE_ACTIVITY)
        # 第 1 次倒计时 14:59，第 2 次已完成
        texts = iter(["倒计时14:59", "倒计时14:29", "已完成"])
        device.screen = live_screen("倒计时14:59")
        orig_snap = ctx.nav.snapshot

        def snap():
            s = orig_snap()
            if s.activity == LIVE_ACTIVITY:
                return live_screen(next(texts, "已完成"))
            return s

        ctx.nav.snapshot = snap
        with mock.patch("time.monotonic", side_effect=self._mono):
            res = WatchLiveTask(sample_interval=30).run(ctx)
        self.assertEqual(res.status, TaskStatus.DONE)
        self.assertEqual(res.evidence["reentries"], 0)
        self.assertEqual(device.activity, HOME_ACTIVITY)

    def test_stall_3_times_exits_and_reenters(self):
        task = WatchLiveTask(sample_interval=30, stall_polls=3)
        # 每个直播间都报同一个不变时间，触发 stall 重进；
        # 第 2 次重进后的循环让挂件变成已完成。
        state = {"reenters": 0}
        device = FakeDevice()
        center = FakeCenter()
        ctx = FakeCtx(device, center)
        self.assertTrue(task.start(ctx))

        orig_click = device.click_bounds

        def click(bounds):
            was_live = device.activity == LIVE_ACTIVITY
            orig_click(bounds)
            if device.activity == LIVE_ACTIVITY and not was_live:
                state["reenters"] += 1

        device.click_bounds = click

        real_snap = ctx.nav.snapshot

        def snap():
            if ctx.nav.device.activity != LIVE_ACTIVITY:
                return home_screen()
            # 初始进入和第一次重进都停滞，第二次重进已完成
            if state["reenters"] >= 2:
                return live_screen("已完成")
            return live_screen("倒计时14:51")

        ctx.nav.snapshot = snap
        task_sample = task.sample_interval
        with mock.patch("time.sleep", side_effect=self._sleep), \
                mock.patch("time.monotonic", side_effect=self._mono):
            res = task.run(ctx)
        self.assertEqual(task_sample, 30.0)
        self.assertEqual(res.status, TaskStatus.DONE)
        self.assertEqual(res.evidence["reentries"], 2)
        self.assertEqual(device.activity, HOME_ACTIVITY)

    def test_missing_widget_reenters(self):
        task = WatchLiveTask(sample_interval=30, stall_polls=3,
                             max_reentries=1, recovery_attempts=1)
        device = FakeDevice()
        center = FakeCenter()
        ctx = FakeCtx(device, center)
        self.assertTrue(task.start(ctx))

        def snap():
            if device.activity != LIVE_ACTIVITY:
                return home_screen()
            return live_screen(with_pendant=False)

        ctx.nav.snapshot = snap
        with mock.patch("time.sleep", side_effect=self._sleep), \
                mock.patch("time.monotonic", side_effect=self._mono):
            res = task.run(ctx)
        # 第一次时间控件消失 → 重进 1 次；第二次仍消失且已达 max_reentries → blocked
        self.assertEqual(res.status, TaskStatus.BLOCKED)
        self.assertEqual(res.evidence["reentries"], 1)

    def test_missing_entry_raises_unavailable(self):
        task = WatchLiveTask()
        center = FakeCenter()
        center.row = None
        ctx = FakeCtx(FakeDevice(), center)
        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)

    def test_already_done_row_returns_done(self):
        task = WatchLiveTask()
        ctx = FakeCtx(FakeDevice(), FakeCenter(entry(button="已完成")))
        result = task.start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")


class CliMappingTest(unittest.TestCase):
    def test_cli_params_registered(self):
        import argparse
        p = argparse.ArgumentParser()
        ks_cli.add_arguments(p)
        args = p.parse_args(["--live-sample-interval", "5", "--live-stall-polls", "2"])
        self.assertEqual(args.live_sample_interval, 5.0)
        self.assertEqual(args.live_stall_polls, 2)
        mapping = ks_cli.TASK_PARAM_CLI["watch-live"]
        self.assertEqual(mapping["sample_interval"], "live_sample_interval")
        self.assertEqual(mapping["stall_polls"], "live_stall_polls")


if __name__ == "__main__":
    unittest.main()
