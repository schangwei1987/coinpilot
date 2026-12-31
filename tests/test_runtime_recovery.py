# -*- coding: utf-8 -*-
"""Watchdog + 恢复阶梯 + 事故现场测试（不需要设备）。"""
import unittest
from pathlib import Path
from types import SimpleNamespace

from coinpilot.runtime.recovery import (RecoverySettings, TaskExecutor,
                                        TaskOutcome)
from coinpilot.runtime.watchdog import RecoveryRequested
from coinpilot.tasks.base import (TaskBlockedError, TaskFailedError,
                                  TaskResult, TaskStatus,
                                  TaskUnavailableError)
from coinpilot.tasks.spec import TaskSpec


class FakeDevice:
    serial = "dev"


class FakeNav:
    def __init__(self):
        self.ensures = 0
        self.fail = False

    def ensure(self, target):
        self.ensures += 1
        return not self.fail


class FakeSession:
    def __init__(self):
        self.restarts = 0
        self.deactivations = 0
        self.ensures = 0

    def restart(self):
        self.restarts += 1
        return True

    def deactivate(self):
        self.deactivations += 1

    def ensure_home(self):
        self.ensures += 1
        return True


class FakeCtx:
    def __init__(self):
        self.device = FakeDevice()
        self.nav = FakeNav()
        self.session = FakeSession()
        self.app = SimpleNamespace(key="kuaishou",
                                   home_module="task_center")
        self.watchdog = None


class FakeIncident:
    def __init__(self):
        self.calls = []
        self.kwargs = []
        self.app = "kuaishou"

    def capture(self, reason, task="", item_id="", suffix="before",
                extra=None, **kwargs):
        self.calls.append((reason, task, item_id, suffix, extra))
        self.kwargs.append(dict(kwargs))
        return Path(f"incident-{len(self.calls)}")


class FakeTask:
    name = "假任务"

    def __init__(self, failures=0, start_failures=0):
        self.failures = failures
        self.start_failures = start_failures
        self.starts = 0
        self.runs = 0
        self.finishes = 0
        self.recover_calls = 0

    def start(self, ctx):
        self.starts += 1
        if self.start_failures > 0:
            self.start_failures -= 1
            return False
        return True

    def run(self, ctx):
        self.runs += 1
        if self.failures > 0:
            self.failures -= 1
            raise RuntimeError("boom")

    def finish(self, ctx):
        self.finishes += 1


class StartErrorTask(FakeTask):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def start(self, ctx):
        self.starts += 1
        raise self.error


class RecoveryTest(unittest.TestCase):
    def settings(self, **overrides):
        data = dict(io_timeout=10, progress_timeout=20, max_recoveries=3,
                    screenshot_on_error=True, capture_on_start_end=False)
        data.update(overrides)
        return RecoverySettings(**data)

    def test_exception_recovers_then_succeeds(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = FakeTask(failures=1)
        result = TaskExecutor(ctx, self.settings(),
                              incident).execute(task, item_id="item-1")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(task.runs, 2)
        self.assertEqual(task.finishes, 2)
        self.assertEqual(result.recoveries, 1)
        # 默认 restart_first：第 1 次恢复先重启应用
        self.assertEqual(ctx.session.restarts, 1)
        self.assertEqual(ctx.nav.ensures, 0)
        self.assertEqual(len(result.incidents), 2)
        self.assertEqual(result.incident, result.incidents[-1])
        self.assertGreaterEqual(len(incident.calls), 1)
        self.assertEqual(incident.calls[0][0], "RuntimeError: boom")
        self.assertEqual(incident.calls[0][3], "before")

    def test_recovery_ladder_ensure_restart_reenter(self):
        ctx = FakeCtx()
        task = FakeTask(failures=3)
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(task.runs, 4)
        self.assertEqual(ctx.nav.ensures, 1)
        self.assertEqual(ctx.session.restarts, 1)
        self.assertEqual(ctx.session.deactivations, 1)
        self.assertEqual(ctx.session.ensures, 1)

    def test_max_recoveries_fails(self):
        ctx = FakeCtx()
        task = FakeTask(failures=5)
        result = TaskExecutor(ctx, self.settings(max_recoveries=2),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.recoveries, 2)
        self.assertEqual(task.runs, 3)

    def test_start_failure_is_unavailable_when_declared(self):
        ctx = FakeCtx()
        task = FakeTask(start_failures=1)
        spec = TaskSpec("fake", "假任务", lambda: FakeTask(),
                        start_failure_policy="unavailable")
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(
            task, item_id="i", spec=spec)
        self.assertIs(result.outcome, TaskOutcome.UNAVAILABLE)
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(task.starts, 1)
        self.assertEqual(task.runs, 0)
        self.assertEqual(task.finishes, 0)
        self.assertFalse(result.entered)
        self.assertEqual(ctx.nav.ensures, 0)

    def test_done_result_keeps_reason_evidence_and_entered(self):
        ctx = FakeCtx()
        task = ResultTask([TaskResult.done("没有可操作的时段", rounds=3)])
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(result.reason, "没有可操作的时段")
        self.assertEqual(result.error, "")
        self.assertEqual(result.evidence, {"rounds": 3})
        self.assertTrue(result.entered)

    def test_start_failure_exhausts_to_blocked_without_entering(self):
        ctx = FakeCtx()
        task = FakeTask(start_failures=5)
        result = TaskExecutor(ctx, self.settings(max_recoveries=1),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.code, "failed.recovery_exhausted")
        self.assertFalse(result.entered)
        self.assertEqual(result.recoveries, 1)
        self.assertEqual(result.reason, "start returned False")
        self.assertEqual(result.error, "")
        # 开始失败耗尽恢复后必须回起点页，避免后续任务 can_start 误判
        self.assertEqual(ctx.nav.ensures, 1)

    def test_start_failure_exhausted_returns_home_even_if_ensure_fails(self):
        ctx = FakeCtx()
        ctx.nav.fail = True
        task = FakeTask(start_failures=5)
        result = TaskExecutor(ctx, self.settings(max_recoveries=0),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.code, "failed.recovery_exhausted")
        self.assertEqual(ctx.nav.ensures, 1)

    def test_start_failure_recovers_by_default(self):
        ctx = FakeCtx()
        task = FakeTask(start_failures=1)
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(result.recoveries, 1)
        self.assertEqual(task.runs, 1)
        self.assertEqual(ctx.session.restarts, 1)

    def test_task_recover_hook_short_circuits(self):
        class RecoveringTask(FakeTask):
            def recover(self, ctx, reason):
                self.recover_calls += 1
                return True

        ctx = FakeCtx()
        task = RecoveringTask(failures=1)
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(task.recover_calls, 1)
        self.assertEqual(ctx.nav.ensures, 0)

    def test_keyboard_interrupt_skips_finish_and_raises(self):
        class InterruptTask(FakeTask):
            def run(self, ctx):
                self.runs += 1
                raise KeyboardInterrupt()

        ctx = FakeCtx()
        task = InterruptTask()
        with self.assertRaises(KeyboardInterrupt):
            TaskExecutor(ctx, self.settings(),
                         FakeIncident()).execute(task)
        # 取消/中断时跳过收尾导航，尽快让上层写 result.json
        self.assertEqual(task.finishes, 0)
        self.assertEqual(ctx.nav.ensures, 0)

    def test_capture_on_start_end(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = FakeTask()
        result = TaskExecutor(
            ctx, self.settings(capture_on_start_end=True),
            incident).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual([call[3] for call in incident.calls],
                         ["start", "end"])

    def test_watchdog_timeout_is_recoverable(self):
        class TimeoutTask(FakeTask):
            def run(self, ctx):
                self.runs += 1
                if self.failures > 0:
                    self.failures -= 1
                    raise RecoveryRequested("io_timeout", 999, "io")

        ctx = FakeCtx()
        incident = FakeIncident()
        task = TimeoutTask(failures=1)
        result = TaskExecutor(ctx, self.settings(),
                              incident).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(result.recoveries, 1)
        self.assertEqual(incident.calls[0][0], "io_timeout")


class ResultTask(FakeTask):
    name = "结果任务"

    def __init__(self, values):
        super().__init__()
        self.values = list(values)

    def run(self, ctx):
        self.runs += 1
        value = self.values.pop(0) if len(self.values) > 1 else self.values[0]
        if isinstance(value, BaseException):
            raise value
        return value


class TaskResultContractTest(unittest.TestCase):
    def settings(self, **overrides):
        data = dict(io_timeout=10, progress_timeout=20, max_recoveries=3,
                    screenshot_on_error=True, capture_on_start_end=False)
        data.update(overrides)
        return RecoverySettings(**data)

    def spec(self, **kwargs):
        return TaskSpec("fake", "假任务", lambda: FakeTask(), **kwargs)

    def test_blocked_result_recovers_with_evidence_capture(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = ResultTask([TaskResult.blocked("弹窗挡路", popup="x"),
                           TaskResult.done("ok")])
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(result.recoveries, 1)
        self.assertEqual(task.runs, 2)
        self.assertEqual(incident.calls[0][0], "弹窗挡路")
        self.assertEqual(incident.calls[0][3], "before")
        self.assertEqual(incident.kwargs[0]["status"], "blocked")
        self.assertEqual(incident.kwargs[0]["evidence"], {"popup": "x"})
        self.assertEqual(len(result.incidents), 2)

    def test_blocked_error_is_recoverable(self):
        ctx = FakeCtx()
        task = ResultTask([TaskBlockedError("stranded", {"idle": 3}),
                           TaskResult.done()])
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(result.recoveries, 1)

    def test_blocked_exhausts_spec_max_recoveries(self):
        ctx = FakeCtx()
        task = ResultTask([TaskResult.blocked("still stuck")])
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(
            task, item_id="i", spec=self.spec(max_recoveries=1))
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.code, "failed.recovery_exhausted")
        self.assertEqual(result.recoveries, 1)
        self.assertEqual(task.runs, 2)
        self.assertEqual(result.reason, "still stuck")
        self.assertEqual(result.error, "")
        self.assertTrue(result.entered)

    def test_failed_result_is_terminal_and_captured(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = ResultTask([TaskResult.failed("bad action", detail=1)])
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(task.runs, 1)
        self.assertEqual(incident.calls[0][0], "bad action")
        self.assertEqual(incident.kwargs[0]["status"], "failed")
        self.assertEqual(incident.kwargs[0]["evidence"], {"detail": 1})

    def test_limit_result_maps_to_limit_outcome(self):
        ctx = FakeCtx()
        task = ResultTask([TaskResult.limited("debug cap", videos=2)])
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.LIMIT)
        self.assertEqual(result.reason, "debug cap")
        self.assertEqual(result.evidence, {"videos": 2})
        self.assertTrue(result.entered)
        self.assertEqual(task.finishes, 1)

    def test_capture_policy_never_suppresses_capture(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = ResultTask([TaskBlockedError("stuck"), TaskResult.done()])
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i", spec=self.spec(capture_policy="never"))
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(incident.calls, [])
        self.assertEqual(result.incidents, [])

    def test_failed_error_from_start_is_terminal_and_captured(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = StartErrorTask(TaskFailedError(
            "连续签到动作未定义：按钮='去看视频'", {"button": "去看视频"}))
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(result.reason, "连续签到动作未定义：按钮='去看视频'")
        self.assertEqual(result.error, "")
        self.assertFalse(result.entered)
        self.assertEqual(result.evidence, {"button": "去看视频"})
        self.assertEqual(task.starts, 1)
        self.assertEqual(task.runs, 0)
        self.assertEqual(ctx.session.restarts, 0)
        self.assertEqual(len(incident.calls), 1)
        self.assertEqual(incident.calls[0][3], "before")
        self.assertEqual(incident.kwargs[0]["status"], "failed")
        self.assertEqual(incident.kwargs[0]["evidence"],
                         {"button": "去看视频"})

    def test_unavailable_error_from_start_is_terminal(self):
        ctx = FakeCtx()
        incident = FakeIncident()
        task = StartErrorTask(TaskUnavailableError(
            "未找到任务入口", {"task": "连续签到X天得X元"}))
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.UNAVAILABLE)
        self.assertEqual(result.reason, "未找到任务入口")
        self.assertEqual(result.error, "")
        self.assertFalse(result.entered)
        self.assertEqual(result.evidence, {"task": "连续签到X天得X元"})
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(task.starts, 1)
        self.assertEqual(task.runs, 0)
        self.assertEqual(ctx.session.restarts, 0)
        # 默认 on_blocked 策略下 unavailable 不采证
        self.assertEqual(incident.calls, [])

    def test_restart_first_false_keeps_old_ladder_order(self):
        ctx = FakeCtx()
        task = FakeTask(failures=1)
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(
            task, item_id="i", spec=self.spec(restart_first=False))
        self.assertIs(result.outcome, TaskOutcome.DONE)
        self.assertEqual(ctx.nav.ensures, 1)
        self.assertEqual(ctx.session.restarts, 0)

    def test_hema_watch_drama_spec_limits_framework_recovery(self):
        # 河马看剧：任务内恢复主导，框架 BLOCKED 只采证一次后终态结束。
        from coinpilot.apps.hema.tasks.registry import TASK_SPECS
        ctx = FakeCtx()
        incident = FakeIncident()
        task = ResultTask([TaskBlockedError("看剧卡住", {"state": "blocked"})])
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i", spec=TASK_SPECS["watch-drama"])
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.code, "failed.recovery_exhausted")
        self.assertEqual(result.reason, "看剧卡住")
        self.assertEqual(result.evidence.get("state"), "blocked")
        self.assertEqual(result.evidence.get("cause_code"),
                         "blocked.transient")
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(task.runs, 1)
        self.assertEqual(ctx.session.restarts, 0)
        self.assertEqual(len(incident.calls), 1)
        self.assertEqual(incident.calls[0][0], "看剧卡住")
        self.assertEqual(incident.kwargs[0]["status"], "blocked")
        self.assertEqual(incident.kwargs[0]["evidence"],
                         {"state": "blocked"})

    def test_hema_watch_drama_missing_widget_failed_without_restart(self):
        from coinpilot.apps.hema.tasks.registry import TASK_SPECS
        ctx = FakeCtx()
        incident = FakeIncident()
        task = StartErrorTask(TaskFailedError(
            "河马剧场未提供 welfare_ring 控件", {"state": "no_widget"}))
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i", spec=TASK_SPECS["watch-drama"])
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(task.starts, 1)
        self.assertEqual(task.runs, 0)
        self.assertEqual(ctx.session.restarts, 0)
        self.assertEqual(len(incident.calls), 1)
        self.assertEqual(incident.calls[0][3], "before")

    def test_hema_daily_signin_spec_only_captures_failures(self):
        from coinpilot.apps.hema.tasks.registry import TASK_SPECS
        spec = TASK_SPECS["daily-signin"]
        # 成功与已签到（UNAVAILABLE）都不采证
        for value in (TaskResult.done("今日签到成功", state="signed"),
                      TaskResult.unavailable("今日已签到", state="done")):
            ctx = FakeCtx()
            incident = FakeIncident()
            task = ResultTask([value])
            result = TaskExecutor(ctx, self.settings(), incident).execute(
                task, item_id="i", spec=spec)
            self.assertIsNot(result.outcome, TaskOutcome.BLOCKED)
            self.assertEqual(incident.calls, [])
            self.assertEqual(result.incidents, [])
        # 失败（blocked）采证一次
        ctx = FakeCtx()
        incident = FakeIncident()
        task = ResultTask([TaskResult.blocked("无法进入福利中心",
                                              state="enter_failed")])
        result = TaskExecutor(ctx, self.settings(), incident).execute(
            task, item_id="i", spec=spec)
        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertTrue(incident.calls)
        self.assertEqual(incident.kwargs[0]["status"], "blocked")
        self.assertEqual(incident.kwargs[0]["evidence"],
                         {"state": "enter_failed"})


if __name__ == "__main__":
    unittest.main()
