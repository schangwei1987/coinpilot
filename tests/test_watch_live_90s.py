# -*- coding: utf-8 -*-
"""看直播90秒（watch-live-90s）：标题规则、倒计时判定与多轮流程测试。"""
import argparse
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import cli as ks_cli
from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.apps.kuaishou.tasks.watch_live_90s import (
    TASK_KEY, WatchLive90sTask)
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


def live_screen(text="倒计时01:30", with_pendant=True):
    nodes = [
        node("", rid="com.kuaishou.nebula.live_audience_plugin:id/live_close",
             clickable=True, bounds="[978,141][1050,213]"),
    ]
    if with_pendant:
        nodes.append(node(text, rid=PENDANT_RID, bounds="[840,1041][1080,1122]"))
    return make_screen(*nodes)


def home_screen(button="看精彩直播领金币"):
    return make_screen(
        node("看直播90秒", bounds="[165,1118][561,1177]"),
        node(button, bounds="[896,1156][995,1200]"),
        activity=HOME_ACTIVITY,
    )


def entry(button="看精彩直播领金币", description="看精彩直播领金币",
          title="看直播90秒"):
    return TaskEntry(
        task_key=TASK_KEY,
        display_name="看直播90秒",
        title=title,
        title_bounds=(165, 1118, 561, 1177),
        title_click_bounds=(165, 1118, 340, 1177),
        description=description,
        button_text=button,
        button_bounds=(852, 1131, 1039, 1224),
        button_clickable=True)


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
        if bounds in ((165, 1118, 340, 1177), (165, 1118, 561, 1177),
                      (852, 1131, 1039, 1224)):
            self.enter_live()

    def enter_live(self):
        self.activity = LIVE_ACTIVITY
        self.screen = live_screen("倒计时01:30")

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
    def __init__(self, rows=None):
        self.rows = list(rows) if rows is not None else [entry()]
        self.ensured = 0
        self.ensure_ok = True

    def is_task_center(self):
        return True

    def ensure(self):
        self.ensured += 1
        return self.ensure_ok

    def find_task_row(self, key, scrolls=0):
        self.key = key
        if not self.rows:
            return None
        if len(self.rows) > 1:
            return self.rows.pop(0)
        return self.rows[0]


class FakeCtx:
    def __init__(self, device, center):
        self.device = device
        self.center = center
        self.nav = FakeNav(device)
        self.task_entry = None


class TitleAndEntryTest(unittest.TestCase):
    def test_title_rule_exact(self):
        rule = task_title_rule(TASK_KEY)
        self.assertTrue(rule.matches("看直播90秒", "看精彩直播领金币"))
        self.assertFalse(rule.matches("观看直播赚海量金币", "去观看"))
        self.assertFalse(rule.matches("看直播", "看精彩直播领金币"))

    def test_entry_seconds(self):
        task = WatchLive90sTask()
        self.assertEqual(task._entry_seconds(entry()), 90)
        self.assertEqual(
            task._entry_seconds(entry(title="看直播120秒")), 120)
        self.assertEqual(
            task._entry_seconds(entry(title="看精彩直播领金币")),
            task.default_seconds)


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.mono_val = [0.0]
        self.sleep_patch = mock.patch("time.sleep", side_effect=self._sleep)
        self.sleep_patch.start()

    def _mono(self):
        self.mono_val[0] += 1.0
        return self.mono_val[0]

    def _sleep(self, seconds):
        self.mono_val[0] += seconds

    def tearDown(self):
        self.sleep_patch.stop()

    def test_countdown_threshold_finishes_round(self):
        device = FakeDevice()
        device.enter_live()
        device.screen = live_screen("倒计时00:04")
        ctx = FakeCtx(device, FakeCenter())
        task = WatchLive90sTask(end_extra_wait=3.0)
        with mock.patch("time.monotonic", side_effect=self._mono):
            outcome, text = task._wait_finish(ctx, 90)
        self.assertEqual(outcome, "done")
        self.assertEqual(text, "倒计时00:04")

    def test_missing_pendant_after_countdown_finishes_round(self):
        device = FakeDevice()
        device.enter_live()
        texts = iter(["倒计时01:20", "", ""])
        ctx = FakeCtx(device, FakeCenter())

        def snap():
            device.screen = live_screen(next(texts, ""), with_pendant=True)
            return device.screen

        ctx.nav.snapshot = snap
        task = WatchLive90sTask(sample_interval=5.0, missing_confirm_wait=2.0)
        with mock.patch("time.monotonic", side_effect=self._mono):
            outcome, _ = task._wait_finish(ctx, 90)
        self.assertEqual(outcome, "done")

    def test_timeout_returns_timeout(self):
        device = FakeDevice()
        device.enter_live()
        ctx = FakeCtx(device, FakeCenter())

        def snap():
            device.screen = live_screen(with_pendant=False)
            return device.screen

        ctx.nav.snapshot = snap
        task = WatchLive90sTask(sample_interval=1.0, timeout_buffer=0.0)
        with mock.patch("time.monotonic", side_effect=self._mono):
            outcome, _ = task._wait_finish(ctx, 5)
        self.assertEqual(outcome, "timeout")

    def test_start_and_run_single_round_done_row(self):
        device = FakeDevice()
        center = FakeCenter(rows=[entry()])
        ctx = FakeCtx(device, center)
        task = WatchLive90sTask(max_rounds=3)
        self.assertTrue(task.start(ctx))
        self.assertEqual(device.activity, LIVE_ACTIVITY)
        device.screen = live_screen("倒计时00:03")
        # 第一轮完成后，第二轮回到任务中心发现任务行已完成
        center.rows = [entry(button="已完成")]

        with mock.patch("time.monotonic", side_effect=self._mono):
            res = task.run(ctx)
        self.assertEqual(res.status, TaskStatus.DONE)
        self.assertEqual(res.code, "done.already_done")
        self.assertEqual(res.evidence["rounds"], 1)
        self.assertEqual(res.evidence["completed"], 1)
        self.assertEqual(device.activity, HOME_ACTIVITY)

    def test_start_missing_entry_raises_unavailable(self):
        center = FakeCenter(rows=[])
        ctx = FakeCtx(FakeDevice(), center)
        with self.assertRaises(TaskUnavailableError):
            WatchLive90sTask().start(ctx)

    def test_round_navigation_failure_returns_blocked_not_done(self):
        # 退出直播间后回不了任务中心属于瞬态，不能误报「入口消失，视为完成」
        device = FakeDevice()
        center = FakeCenter(rows=[entry()])
        ctx = FakeCtx(device, center)
        task = WatchLive90sTask(max_rounds=3)
        self.assertTrue(task.start(ctx))
        device.screen = live_screen("倒计时00:03")
        center.ensure_ok = False
        with mock.patch("time.monotonic", side_effect=self._mono):
            res = task.run(ctx)
        self.assertEqual(res.status, TaskStatus.BLOCKED)
        self.assertEqual(res.reason, "未能回到任务中心")
        self.assertEqual(res.evidence["rounds"], 1)
        self.assertEqual(res.evidence["completed"], 1)

    def test_max_rounds_with_pending_row_returns_limit_rounds(self):
        device = FakeDevice()
        center = FakeCenter(rows=[entry()])
        ctx = FakeCtx(device, center)
        task = WatchLive90sTask(max_rounds=1)
        self.assertTrue(task.start(ctx))
        device.screen = live_screen("倒计时00:03")
        with mock.patch("time.monotonic", side_effect=self._mono):
            res = task.run(ctx)
        self.assertEqual(res.status, TaskStatus.LIMIT)
        self.assertEqual(res.code, "limit.rounds")
        self.assertEqual(res.evidence["rounds"], 1)
        self.assertEqual(res.evidence["completed"], 1)

    def test_already_done_row_returns_done(self):
        ctx = FakeCtx(FakeDevice(), FakeCenter(rows=[entry(button="已完成")]))
        result = WatchLive90sTask().start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")


class CliMappingTest(unittest.TestCase):
    def test_cli_params_registered(self):
        p = argparse.ArgumentParser()
        ks_cli.add_arguments(p)
        args = p.parse_args([
            "--live90-max-rounds", "2",
            "--live90-sample-interval", "4",
            "--live90-end-threshold", "6",
        ])
        self.assertEqual(args.live90_max_rounds, 2)
        self.assertEqual(args.live90_sample_interval, 4.0)
        self.assertEqual(args.live90_end_threshold, 6)
        mapping = ks_cli.TASK_PARAM_CLI[TASK_KEY]
        self.assertEqual(mapping["max_rounds"], "live90_max_rounds")
        self.assertEqual(mapping["sample_interval"], "live90_sample_interval")
        self.assertEqual(mapping["end_threshold"], "live90_end_threshold")


if __name__ == "__main__":
    unittest.main()
