# -*- coding: utf-8 -*-
"""执行器观察回调：只收集结果，不改变任务流程。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.base import AppProfile
from coinpilot.apps.registry import APP_PROFILES
from coinpilot.orchestrator import PlanRunner
from coinpilot.plan import PlanItem, plan_from_dict
from coinpilot.runner import TaskRunner
from coinpilot.runtime.checkpoint import (RunState, StatefulTaskRunner,
                                          TaskExecution)
from coinpilot.runtime.observer import (STEP_BLOCKED, STEP_DONE, STEP_FAILED,
                                       STEP_SKIPPED, STEP_UNAVAILABLE, StepRef)
from coinpilot.runtime.state import StateStore
from coinpilot.tasks.base import TaskFailedError, TaskUnavailableError
from coinpilot.tasks.spec import TaskSpec


class Collector:
    def __init__(self):
        self.rounds = []
        self.begins = []
        self.ends = []

    def on_round_start(self, round_no, total):
        self.rounds.append(("start", round_no, total))

    def on_round_end(self, round_no, ok, reason=""):
        self.rounds.append(("end", round_no, ok))

    def on_step_begin(self, step):
        self.begins.append(step)

    def on_step_end(self, step, outcome, **kwargs):
        self.ends.append((step, outcome, kwargs))


class _FakeTask:
    name = "观察任务"

    def __init__(self, can_start=True, start=True):
        self.can_start_value = can_start
        self.start_value = start
        self.runs = 0

    def can_start(self, ctx):
        return self.can_start_value

    def start(self, ctx):
        return self.start_value

    def run(self, ctx):
        self.runs += 1

    def finish(self, ctx):
        pass


class _FakeNav:
    def ensure(self, target):
        return True


class _Ctx:
    def __init__(self, app=None):
        self.device = SimpleNamespace(serial="dev")
        self.nav = _FakeNav()
        self.center = None
        self.app = app or SimpleNamespace(key="app", home_module="home")
        self.session = None


class TaskRunnerObserverTest(unittest.TestCase):
    def test_reports_done_skipped_and_start_failed_with_refs(self):
        ctx = _Ctx()
        refs = [
            StepRef(app="app", task="a", name="A"),
            StepRef(app="app", task="b", name="B"),
            StepRef(app="app", task="c", name="C"),
        ]
        tasks = [_FakeTask(), _FakeTask(can_start=False),
                 _FakeTask(start=False)]
        observer = Collector()
        runner = TaskRunner(ctx, tasks, observer=observer, step_refs=refs)

        self.assertTrue(runner.run())
        self.assertEqual(observer.begins, refs)
        self.assertEqual([item[0] for item in observer.ends], refs)
        self.assertEqual([item[1] for item in observer.ends],
                         [STEP_DONE, STEP_UNAVAILABLE, STEP_FAILED])
        self.assertEqual([item[2]["attempted"] for item in observer.ends],
                         [True, False, False])
        self.assertEqual([item[2]["entered"] for item in observer.ends],
                         [True, False, False])
        self.assertEqual(tasks[0].runs, 1)
        self.assertEqual(tasks[1].runs, 0)

    def test_start_task_error_maps_to_step_outcome(self):
        class StartErrorTask(_FakeTask):
            def __init__(self, error):
                super().__init__()
                self.error = error

            def start(self, ctx):
                raise self.error

        ctx = _Ctx()
        tasks = [
            StartErrorTask(TaskFailedError("bad action")),
            StartErrorTask(TaskUnavailableError("entry missing")),
        ]
        observer = Collector()
        runner = TaskRunner(ctx, tasks, observer=observer)
        self.assertTrue(runner.run())
        self.assertEqual([item[1] for item in observer.ends],
                         [STEP_FAILED, STEP_UNAVAILABLE])
        # start 阶段失败没有进入 run()，不算已执行
        self.assertTrue(all(not item[2]["attempted"]
                            for item in observer.ends))
        self.assertTrue(all(not item[2]["entered"]
                            for item in observer.ends))

    def test_observer_error_does_not_interrupt_task(self):
        class Broken(Collector):
            def on_step_end(self, step, outcome, **kwargs):
                raise RuntimeError("observer failed")

        ctx = _Ctx()
        task = _FakeTask()
        with self.assertLogs("coinpilot.runtime.observer", level="WARNING"):
            self.assertTrue(
                TaskRunner(ctx, [task], observer=Broken()).run())
        self.assertEqual(task.runs, 1)

    def test_interrupt_skips_finish(self):
        class InterruptTask(_FakeTask):
            def __init__(self):
                super().__init__()
                self.finishes = 0

            def run(self, ctx):
                super().run(ctx)
                raise KeyboardInterrupt()

            def finish(self, ctx):
                self.finishes += 1

        ctx = _Ctx()
        task = InterruptTask()
        with self.assertRaises(KeyboardInterrupt):
            TaskRunner(ctx, [task]).run()
        # 取消/中断时跳过收尾导航，尽快让上层写 result.json
        self.assertEqual(task.runs, 1)
        self.assertEqual(task.finishes, 0)


class CheckpointObserverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        store = StateStore(self.root, device="dev", plan_key="plan",
                           date="2026-12-14")
        plan = SimpleNamespace(source="plan.toml", name="plan")
        self.state = RunState(store, plan, device="dev", run_id="run-1")
        self.ctx = _Ctx()
        self.item = PlanItem(key="fake", params={}, app="app",
                             item_id="item-1", index=1)
        self.task = _FakeTask()

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, observer):
        execution = TaskExecution(
            item=self.item, task=self.task,
            spec=TaskSpec("fake", "观察任务", _FakeTask),
            params={})
        runner = StatefulTaskRunner(
            self.ctx, [execution], self.state, 1,
            observer=observer)
        return runner.run()

    def test_first_run_done_then_checkpoint_skip(self):
        first = Collector()
        self.assertTrue(self._run(first))
        self.assertEqual(first.ends[0][1], STEP_DONE)
        self.assertTrue(first.ends[0][2]["attempted"])
        self.assertEqual(first.ends[0][0],
                         StepRef(app="app", task="fake",
                                 name="观察任务", item_id="item-1",
                                 round_no=1))

        self.task = _FakeTask()
        second = Collector()
        self.assertTrue(self._run(second))
        self.assertEqual(second.ends[0][1], STEP_DONE)
        self.assertEqual(second.ends[0][2]["code"], "done.already_done")
        self.assertFalse(second.ends[0][2]["attempted"])
        self.assertEqual(self.task.runs, 0)


class RecordingPlanTask:
    name = "计划任务"

    def can_start(self, ctx):
        return True

    def start(self, ctx):
        return True

    def run(self, ctx):
        pass

    def finish(self, ctx):
        pass


PLAN_APP = AppProfile(
    key="fake",
    label="假应用",
    package="com.example.fake",
    tasks={"fake-task": TaskSpec("fake-task", "计划任务",
                                RecordingPlanTask)},
    home_module="home",
)


class PlanObserverTest(unittest.TestCase):
    def test_round_and_step_events_include_item_and_round(self):
        observer = Collector()
        ctx = _Ctx(app=PLAN_APP)
        with mock.patch.dict(APP_PROFILES, {"fake": PLAN_APP}):
            plan = plan_from_dict({
                "version": 2,
                "rounds": 2,
                "round_interval": 0,
                "task_interval": 0,
                "default_app": "fake",
                "tasks": [{"app": "fake", "task": "fake-task"}],
            })
            self.assertTrue(
                PlanRunner(ctx, plan, observer=observer).run())

        self.assertEqual(observer.rounds, [
            ("start", 1, 2), ("end", 1, True),
            ("start", 2, 2), ("end", 2, True),
        ])
        self.assertEqual([e[1] for e in observer.ends],
                         [STEP_DONE, STEP_DONE])
        self.assertEqual([e[0].round_no for e in observer.ends], [1, 2])
        self.assertEqual({e[0].task for e in observer.ends}, {"fake-task"})
        self.assertTrue(all(e[0].item_id for e in observer.ends))


if __name__ == "__main__":
    unittest.main()
