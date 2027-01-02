# -*- coding: utf-8 -*-
"""打开xx8秒必得金币（open-app-8s）：标题规则、行状态与多轮流程测试。"""
import argparse
import contextlib
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import cli as ks_cli
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.apps.kuaishou.tasks.open_app_8s import (
    STATE_DONE, STATE_PENDING, STATE_UNKNOWN, STATE_UNSUPPORTED, TASK_KEY,
    OpenApp8sTask)
from coinpilot.tasks.base import (TaskFailedError, TaskStatus,
                                  TaskUnavailableError)
from coinpilot.tasks.entry import TaskEntry

KS_PKG = "com.kuaishou.nebula"
EXT_PKG = "com.jingdong.app.mall"


class FakeClock:
    """可推进的假时钟：sleep 推进 monotonic/time，避免真实等待。"""

    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += max(0.0, float(seconds))


@contextlib.contextmanager
def fake_clock():
    clock = FakeClock()
    with mock.patch("time.monotonic", side_effect=clock.monotonic), \
            mock.patch("time.time", side_effect=clock.time), \
            mock.patch("time.sleep", side_effect=clock.sleep):
        yield clock


def entry(title="打开京东8秒必得金币", button="去打开", description="",
          bounds=(165, 1000, 700, 1060),
          button_bounds=(880, 1000, 1040, 1060)):
    return TaskEntry(
        task_key=TASK_KEY,
        display_name="打开xx8秒必得金币",
        title=title,
        title_bounds=bounds,
        title_click_bounds=(bounds[0], bounds[1], bounds[0] + 300, bounds[3]),
        description=description,
        button_text=button,
        button_bounds=button_bounds,
        button_clickable=True)


class FakeDevice:
    def __init__(self):
        self.app = (KS_PKG, "HomeActivity")
        self.clicks = []
        self.on_click = None

    def app_current(self):
        return self.app

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.on_click is not None:
            self.on_click(bounds)


class FakeCenter:
    def __init__(self, rows=None, in_center=True):
        self.rows = list(rows or [])
        self.in_center = in_center
        self.ensured = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        return True

    def find_task_rows(self, task_key, screen=None):
        rule = task_title_rule(task_key)
        return [row for row in self.rows
                if rule.matches(row.title, row.button_text, row.description)]

    def scroll_to_top(self, times=None):
        return True

    def scroll_up_once(self):
        return None


class FakeNav:
    def __init__(self, device, center, on_return=None):
        self.device = device
        self.center = center
        self.on_return = on_return
        self.ensure_calls = []
        self.ensure_result = True

    def ensure(self, target=None, timeout=None):
        self.ensure_calls.append((target, timeout))
        if self.ensure_result:
            self.device.app = (KS_PKG, "HomeActivity")
            if self.on_return is not None:
                self.on_return()
        return self.ensure_result

    def snapshot(self):
        return SimpleNamespace(nodes=())


def make_ctx(device, center, nav):
    return SimpleNamespace(
        device=device, center=center, nav=nav, app=None,
        task_entry=None, progress=lambda label="": None,
        incident=None)


def click_to_external(device, rows, clicked=None):
    """点击任意给定任务行时切到外部 APP。"""
    def on_click(bounds):
        for row in rows:
            if bounds in (row.button_bounds, row.title_click_bounds,
                          row.title_bounds):
                if clicked is not None:
                    clicked.append(row.title)
                device.app = (EXT_PKG, "ExternalActivity")
                return
    device.on_click = on_click


class TitleRuleTest(unittest.TestCase):
    def test_matches_any_app_name(self):
        rule = task_title_rule(TASK_KEY)
        for title in ("打开京东8秒必得金币", "打开美团8秒必得金币",
                      "打开千问8秒必得金币", "打开快影8秒必得金币",
                      "打开 xx 8秒必得金币"):
            self.assertTrue(rule.matches(title), title)

    def test_does_not_match_other_tasks(self):
        rule = task_title_rule(TASK_KEY)
        for title in ("打开快影必得金币", "打开喜番看剧1分钟",
                      "看直播90秒", "打开京东8秒必得金币额外奖励",
                      "看短剧领金币"):
            self.assertFalse(rule.matches(title), title)


class RowStateTest(unittest.TestCase):
    def test_pending_rows(self):
        self.assertEqual(OpenApp8sTask._row_state(entry(button="去打开")),
                         STATE_PENDING)
        self.assertEqual(OpenApp8sTask._row_state(entry(button="去完成")),
                         STATE_PENDING)

    def test_done_rows(self):
        self.assertEqual(OpenApp8sTask._row_state(entry(button="已完成")),
                         STATE_DONE)
        self.assertEqual(OpenApp8sTask._row_state(entry(button="明日再来")),
                         STATE_DONE)
        self.assertEqual(
            OpenApp8sTask._row_state(entry(button="去看看", description="已领取")),
            STATE_DONE)

    def test_unknown_row_without_button(self):
        self.assertEqual(OpenApp8sTask._row_state(entry(button="")),
                         STATE_UNKNOWN)
        self.assertEqual(
            OpenApp8sTask._row_state(entry(button="去打开", button_bounds=None)),
            STATE_UNKNOWN)

    def test_unsupported_row(self):
        self.assertEqual(OpenApp8sTask._row_state(entry(button="去抽奖")),
                         STATE_UNSUPPORTED)


class StartTest(unittest.TestCase):
    def test_can_start_only_in_task_center(self):
        task = OpenApp8sTask()
        device = FakeDevice()
        center = FakeCenter([entry()])
        self.assertTrue(task.can_start(
            make_ctx(device, center, FakeNav(device, center))))
        center = FakeCenter([entry()], in_center=False)
        self.assertFalse(task.can_start(
            make_ctx(device, center, FakeNav(device, center))))

    def test_start_clicks_button_and_waits_jump(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        click_to_external(device, [row])
        task = OpenApp8sTask()
        ctx = make_ctx(device, center, FakeNav(device, center))
        with fake_clock():
            self.assertTrue(task.start(ctx))
        self.assertEqual(device.clicks, [row.button_bounds])
        self.assertEqual(device.app[0], EXT_PKG)
        self.assertEqual(ctx.task_entry, row)

    def test_start_missing_entry_raises_unavailable(self):
        device = FakeDevice()
        center = FakeCenter([])
        task = OpenApp8sTask(entry_scrolls=2)
        ctx = make_ctx(device, center, FakeNav(device, center))
        with fake_clock(), self.assertRaises(TaskUnavailableError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(raised.exception.code, "unavailable.entry_missing")
        self.assertEqual(device.clicks, [])

    def test_start_all_done_returns_done(self):
        device = FakeDevice()
        center = FakeCenter([entry(button="已完成")])
        task = OpenApp8sTask()
        ctx = make_ctx(device, center, FakeNav(device, center))
        with fake_clock():
            result = task.start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(device.clicks, [])

    def test_start_unsupported_button_fails_without_click(self):
        device = FakeDevice()
        row = entry(button="去抽奖")
        center = FakeCenter([row])
        task = OpenApp8sTask()
        ctx = make_ctx(device, center, FakeNav(device, center))
        with fake_clock(), self.assertRaises(TaskFailedError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.code, "failed.unsupported")
        self.assertEqual(device.clicks, [])

    def test_start_returns_false_when_row_unknown(self):
        device = FakeDevice()
        center = FakeCenter([entry(button="")])
        task = OpenApp8sTask(state_retries=1, poll_interval=0.1)
        ctx = make_ctx(device, center, FakeNav(device, center))
        with fake_clock():
            self.assertFalse(task.start(ctx))
        self.assertEqual(device.clicks, [])

    def test_start_returns_false_when_click_does_not_jump(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        task = OpenApp8sTask(launch_timeout=0.01)
        ctx = make_ctx(device, center, FakeNav(device, center))
        with fake_clock():
            self.assertFalse(task.start(ctx))
        # 先点按钮，未跳转再点标题
        self.assertEqual(device.clicks,
                         [row.button_bounds, row.title_click_bounds])


class RunTest(unittest.TestCase):
    def test_run_completes_multiple_rounds_and_scrolls_for_refreshed_row(self):
        device = FakeDevice()
        jd = entry("打开京东8秒必得金币")
        mt = entry("打开美团8秒必得金币",
                   bounds=(165, 1100, 700, 1160),
                   button_bounds=(880, 1100, 1040, 1160))
        center = FakeCenter([jd, mt])
        clicked = []
        click_to_external(device, [jd, mt], clicked)

        def on_return():
            if len(clicked) == 1:
                # 京东完成：行刷新为已完成，美团仍在待执行
                center.rows = [
                    entry("打开京东8秒必得金币", button="已完成"), mt]
            elif len(clicked) == 2:
                center.rows = [
                    entry("打开京东8秒必得金币", button="已完成"),
                    entry("打开美团8秒必得金币", button="已完成",
                          bounds=(165, 1100, 700, 1160),
                          button_bounds=(880, 1100, 1040, 1160))]

        nav = FakeNav(device, center, on_return=on_return)
        ctx = make_ctx(device, center, nav)
        task = OpenApp8sTask(entry_scrolls=5, round_settle=0.0)
        with fake_clock() as clock:
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["rounds"], 2)
        self.assertEqual(result.evidence["opened"],
                         ["打开京东8秒必得金币", "打开美团8秒必得金币"])
        self.assertEqual(result.evidence["package"], EXT_PKG)
        self.assertEqual(clicked,
                         ["打开京东8秒必得金币", "打开美团8秒必得金币"])
        self.assertEqual(len(nav.ensure_calls), 2)
        self.assertEqual(device.app[0], KS_PKG)
        # 每轮在外部 APP 停留 9~10 秒
        stays = [s for s in clock.sleeps if 9.0 <= s <= 10.0]
        self.assertEqual(len(stays), 2)

    def test_run_stops_when_no_pending_row_after_return(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        clicked = []
        click_to_external(device, [row], clicked)

        def on_return():
            center.rows = []

        nav = FakeNav(device, center, on_return=on_return)
        ctx = make_ctx(device, center, nav)
        task = OpenApp8sTask(entry_scrolls=2, round_settle=0.0)
        with fake_clock():
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["rounds"], 1)
        self.assertEqual(result.evidence["opened"], ["打开京东8秒必得金币"])

    def test_run_reaches_max_rounds_with_pending_row_returns_limited(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        click_to_external(device, [row])
        nav = FakeNav(device, center)
        ctx = make_ctx(device, center, nav)
        task = OpenApp8sTask(max_rounds=1, entry_scrolls=2, round_settle=0.0)
        with fake_clock():
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        self.assertEqual(result.evidence["rounds"], 1)
        self.assertEqual(result.evidence["title"], row.title)

    def test_run_reaches_max_rounds_with_no_pending_row_returns_done(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        click_to_external(device, [row])

        def on_return():
            center.rows = []

        nav = FakeNav(device, center, on_return=on_return)
        ctx = make_ctx(device, center, nav)
        task = OpenApp8sTask(max_rounds=1, entry_scrolls=2, round_settle=0.0)
        with fake_clock():
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["rounds"], 1)

    def test_run_blocks_when_pull_back_fails(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        click_to_external(device, [row])
        nav = FakeNav(device, center)
        nav.ensure_result = False
        ctx = make_ctx(device, center, nav)
        task = OpenApp8sTask(entry_scrolls=2, round_settle=0.0)
        with fake_clock():
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "拉回快手失败")
        self.assertEqual(result.evidence["rounds"], 1)

    def test_run_blocks_when_next_click_does_not_jump(self):
        device = FakeDevice()
        row = entry()
        center = FakeCenter([row])
        click_to_external(device, [row])
        nav = FakeNav(device, center)
        ctx = make_ctx(device, center, nav)
        task = OpenApp8sTask(entry_scrolls=2, launch_timeout=0.01,
                             round_settle=0.0)
        with fake_clock():
            self.assertTrue(task.start(ctx))
            # 拉回后点击不再跳转外部 APP
            device.on_click = None
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "点击后未跳转到外部应用")
        self.assertEqual(result.evidence["rounds"], 1)


class CliMappingTest(unittest.TestCase):
    def test_cli_params_registered_and_defaults_match(self):
        parser = argparse.ArgumentParser()
        ks_cli.add_arguments(parser)
        args = parser.parse_args([
            "--open-app-max-rounds", "3",
            "--open-app-stay-min", "8.5",
            "--open-app-stay-max", "9.5",
        ])
        self.assertEqual(args.open_app_max_rounds, 3)
        self.assertEqual(args.open_app_stay_min, 8.5)
        self.assertEqual(args.open_app_stay_max, 9.5)
        mapping = ks_cli.TASK_PARAM_CLI[TASK_KEY]
        self.assertEqual(mapping["max_rounds"], "open_app_max_rounds")
        self.assertEqual(mapping["stay_seconds_min"], "open_app_stay_min")
        self.assertEqual(mapping["stay_seconds_max"], "open_app_stay_max")

        defaults = parser.parse_args([])
        task = OpenApp8sTask()
        for name, dest in mapping.items():
            self.assertEqual(getattr(defaults, dest), getattr(task, name),
                             f"{name} 默认值与命令行参数不一致")


if __name__ == "__main__":
    unittest.main()
