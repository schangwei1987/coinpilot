# -*- coding: utf-8 -*-
"""任务级断点状态与状态感知执行器测试（不需要设备）。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.plan import PlanItem
from coinpilot.runtime.checkpoint import (STATUS_BLOCKED, STATUS_DONE,
                                          STATUS_FAILED, STATUS_INTERRUPTED,
                                          STATUS_UNAVAILABLE, RunState,
                                          StatefulTaskRunner, TaskExecution)
from coinpilot.runtime.state import StateStore
from coinpilot.tasks.base import TaskUnavailableError
from coinpilot.tasks.spec import TaskSpec


class FakeTask:
    name = "假任务"

    def __init__(self, can_start=True, done=None, run_error=False):
        self.can_start_value = can_start
        self.done = done
        self.run_error = run_error
        self.starts = 0
        self.runs = 0
        self.finishes = 0
        self.probes = 0

    def can_start(self, ctx):
        return self.can_start_value

    def start(self, ctx):
        self.starts += 1
        return True

    def run(self, ctx):
        self.runs += 1
        if self.run_error:
            raise RuntimeError("boom")

    def finish(self, ctx):
        self.finishes += 1

    def is_done(self, ctx):
        self.probes += 1
        return self.done


class FakeNav:
    def ensure(self, target):
        return target is ModuleId.TASK_CENTER


class FakeCtx:
    def __init__(self):
        self.nav = FakeNav()
        self.center = None
        self.device = SimpleNamespace(serial="dev")
        self.app = SimpleNamespace(home_module=ModuleId.TASK_CENTER)
        self.session = None


class CheckpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = StateStore(self.root, device="dev", plan_key="daily",
                                date="2026-12-11")
        self.plan = SimpleNamespace(source="configs/daily.toml",
                                    name="daily")
        self.state = RunState(self.store, self.plan, device="dev",
                              run_id="run-1")
        self.ctx = FakeCtx()

    def tearDown(self):
        self.tmp.cleanup()

    def execution(self, task, resume_policy="auto", item_id="item-1",
                  params=None):
        item = PlanItem(key="fake", params=params or {}, app="kuaishou",
                        item_id=item_id, index=1)
        spec = TaskSpec("fake", "假任务", FakeTask,
                        resume_policy=resume_policy)
        return TaskExecution(item=item, task=task, spec=spec,
                             params=item.resolved_params())

    def run_one(self, execution, max_attempts=2, verify_done=True):
        runner = StatefulTaskRunner(
            self.ctx, [execution], self.state, 1,
            max_attempts=max_attempts, verify_done=verify_done)
        return runner.run()

    def test_first_run_marks_done_and_second_skips(self):
        first = FakeTask()
        self.assertTrue(self.run_one(self.execution(first)))
        self.assertEqual(first.runs, 1)
        self.assertEqual(first.finishes, 1)
        record = self.state.item(1, "item-1")
        self.assertEqual(record["status"], STATUS_DONE)

        second = FakeTask()
        self.assertTrue(self.run_one(self.execution(second)))
        self.assertEqual(second.runs, 0)
        self.assertEqual(second.finishes, 0)

    def test_done_state_is_rechecked_when_probe_says_not_done(self):
        self.assertTrue(self.run_one(self.execution(FakeTask())))
        second = FakeTask(done=False)
        self.assertTrue(self.run_one(self.execution(second)))
        self.assertEqual(second.runs, 1)

    def test_interrupt_skips_finish_and_marks_interrupted(self):
        class InterruptTask(FakeTask):
            def run(self, ctx):
                self.runs += 1
                raise KeyboardInterrupt()

        task = InterruptTask()
        with self.assertRaises(KeyboardInterrupt):
            self.run_one(self.execution(task))
        self.assertEqual(task.finishes, 0)
        self.assertEqual(self.state.item(1, "item-1")["status"],
                         STATUS_INTERRUPTED)

    def test_verify_done_false_trusts_state(self):
        self.assertTrue(self.run_one(self.execution(FakeTask())))
        second = FakeTask(done=False)
        self.assertTrue(self.run_one(self.execution(second),
                                     verify_done=False))
        self.assertEqual(second.runs, 0)
        self.assertEqual(second.probes, 0)

    def test_checkpoint_policy_trusts_state(self):
        self.assertTrue(self.run_one(self.execution(FakeTask())))
        second = FakeTask(done=False)
        self.assertTrue(self.run_one(
            self.execution(second, resume_policy="checkpoint")))
        self.assertEqual(second.runs, 0)
        self.assertEqual(second.probes, 0)

    def test_always_policy_reruns_even_when_done(self):
        self.assertTrue(self.run_one(self.execution(FakeTask())))
        second = FakeTask(done=True)
        self.assertTrue(self.run_one(
            self.execution(second, resume_policy="always")))
        self.assertEqual(second.runs, 1)

    def test_locked_device_marks_task_blocked_before_start(self):
        self.ctx.device = SimpleNamespace(
            serial="dev", wake_and_unlock=lambda: False)
        task = FakeTask()
        self.assertTrue(self.run_one(self.execution(task)))
        self.assertEqual(task.starts, 0)
        record = self.state.item(1, "item-1")
        self.assertEqual(record["status"], STATUS_BLOCKED)
        self.assertEqual(record["reason"], "设备锁屏，无法继续")

    def test_unavailable_is_recorded_and_not_run(self):
        task = FakeTask(can_start=False)
        self.assertTrue(self.run_one(self.execution(task)))
        self.assertEqual(task.runs, 0)
        record = self.state.item(1, "item-1")
        self.assertEqual(record["status"], STATUS_UNAVAILABLE)

        # 下一次运行重新检查开始条件
        retry = FakeTask(can_start=True)
        self.assertTrue(self.run_one(self.execution(retry)))
        self.assertEqual(retry.runs, 1)

    def test_start_unavailable_error_records_reason(self):
        class StartUnavailableTask(FakeTask):
            def start(self, ctx):
                self.starts += 1
                raise TaskUnavailableError("未找到任务入口")

        task = StartUnavailableTask()
        self.assertTrue(self.run_one(self.execution(task)))
        record = self.state.item(1, "item-1")
        self.assertEqual(record["status"], STATUS_UNAVAILABLE)
        self.assertEqual(record["reason"], "未找到任务入口")
        self.assertEqual(record["error"], None)
        self.assertFalse(record["entered"])
        self.assertEqual(task.runs, 0)

    def test_failure_retries_until_max_attempts(self):
        first = FakeTask(run_error=True)
        self.assertTrue(self.run_one(self.execution(first)))
        self.assertEqual(first.runs, 1)
        self.assertEqual(self.state.item(1, "item-1")["status"], STATUS_FAILED)

        second = FakeTask(run_error=True)
        self.assertTrue(self.run_one(self.execution(second)))
        self.assertEqual(second.runs, 1)
        self.assertEqual(self.state.item(1, "item-1")["attempts"], 2)

        third = FakeTask(run_error=True)
        self.assertTrue(self.run_one(self.execution(third)))
        self.assertEqual(third.runs, 0)

    def test_params_are_reused_after_attempt(self):
        item = PlanItem(key="fake", params={"max_videos": 1},
                        app="kuaishou", item_id="item-1", index=1)
        self.assertEqual(self.state.params_for(1, item)["max_videos"], 1)
        self.state.mark_running(1, "item-1", app="kuaishou", task="fake",
                               index=1, params={"max_videos": 1})
        item.params = {"max_videos": 99}
        self.assertEqual(self.state.params_for(1, item)["max_videos"], 1)

    def test_round_complete_rules(self):
        self.assertTrue(self.state.round_complete(1, 2))

        self.state.mark_finished(1, "a", STATUS_DONE)
        self.assertTrue(self.state.round_complete(1, 2))

        self.state.mark_finished(1, "b", STATUS_UNAVAILABLE)
        self.assertFalse(self.state.round_complete(1, 2))

        self.state.update_item(1, "b", status=STATUS_FAILED, attempts=1)
        self.assertFalse(self.state.round_complete(1, 2))

        self.state.update_item(1, "b", attempts=2)
        self.assertTrue(self.state.round_complete(1, 2))

        self.state.mark_finished(1, "c", STATUS_INTERRUPTED)
        self.assertFalse(self.state.round_complete(1, 2))

    def test_plan_change_reopens_round(self):
        first = RunState(self.store, self.plan, device="dev",
                         run_id="r1", plan_hash="old")
        first.finish_round(1)
        self.assertTrue(first.round_done(1))

        changed = RunState(self.store, self.plan, device="dev",
                           run_id="r2", plan_hash="new")
        self.assertTrue(changed.plan_changed)
        self.assertFalse(changed.round_done(1))

        same = RunState(self.store, self.plan, device="dev",
                        run_id="r3", plan_hash="new")
        self.assertFalse(same.plan_changed)
        self.assertTrue(same.round_done(1))

    def test_round_done(self):
        self.assertFalse(self.state.round_done(1))
        self.state.finish_round(1)
        self.assertTrue(self.state.round_done(1))
        self.assertTrue(self.store.path.exists())

    def test_blocked_state_retries_until_max_attempts(self):
        self.state.mark_finished(1, "a", STATUS_BLOCKED, reason="卡住",
                                 entered=True)
        self.assertFalse(self.state.round_complete(1, 2))
        self.state.update_item(1, "a", attempts=2)
        self.assertTrue(self.state.round_complete(1, 2))

    def test_mark_finished_keeps_reason_evidence_and_entered(self):
        record = self.state.mark_finished(
            1, "a", STATUS_DONE, reason="ok", evidence={"rounds": 3},
            entered=True, recoveries=1)
        self.assertEqual(record["reason"], "ok")
        self.assertEqual(record["evidence"], {"rounds": 3})
        self.assertTrue(record["entered"])
        self.assertEqual(record["recoveries"], 1)


if __name__ == "__main__":
    unittest.main()
