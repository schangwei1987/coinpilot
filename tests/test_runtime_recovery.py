# -*- coding: utf-8 -*-
"""Watchdog + 恢复阶梯 + 事故现场测试（不需要设备）。"""
import unittest
from pathlib import Path
from types import SimpleNamespace

from coinpilot.runtime.recovery import (RecoverySettings, TaskExecutor,
                                        TaskOutcome)
from coinpilot.runtime.watchdog import RecoveryRequested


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
        self.app = "kuaishou"

    def capture(self, reason, task="", item_id="", suffix="before",
                extra=None):
        self.calls.append((reason, task, item_id, suffix, extra))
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
        self.assertEqual(ctx.nav.ensures, 1)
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

    def test_start_failure_is_unavailable(self):
        ctx = FakeCtx()
        task = FakeTask(start_failures=1)
        result = TaskExecutor(ctx, self.settings(),
                              FakeIncident()).execute(task, item_id="i")
        self.assertIs(result.outcome, TaskOutcome.UNAVAILABLE)
        self.assertEqual(result.recoveries, 0)
        self.assertEqual(task.starts, 1)
        self.assertEqual(task.runs, 0)
        self.assertEqual(task.finishes, 0)
        self.assertEqual(ctx.nav.ensures, 0)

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

    def test_keyboard_interrupt_finishes_and_raises(self):
        class InterruptTask(FakeTask):
            def run(self, ctx):
                self.runs += 1
                raise KeyboardInterrupt()

        ctx = FakeCtx()
        task = InterruptTask()
        with self.assertRaises(KeyboardInterrupt):
            TaskExecutor(ctx, self.settings(),
                         FakeIncident()).execute(task)
        self.assertEqual(task.finishes, 1)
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


if __name__ == "__main__":
    unittest.main()
