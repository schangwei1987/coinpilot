# -*- coding: utf-8 -*-
"""作业文件模式：校验、运行目录、事件、结果和取消。"""
import contextlib
import io
import json
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from coinpilot.apps.base import AppProfile
from coinpilot.apps.registry import APP_PROFILES
from coinpilot.cli import main
from coinpilot.job_mode import (JobFileError, _CancelGuard, read_job_file,
                                run_job_file)
from coinpilot.runtime.state import safe_name, state_date
from coinpilot.tasks.base import TaskContext, TaskResult
from coinpilot.tasks.declaration import ParamSpec, TaskDeclaration
from coinpilot.tasks.spec import TaskSpec


class JobTask:
    name = "作业任务"
    instances = []

    def __init__(self, limit=1, behavior="ok"):
        self.limit = limit
        self.behavior = behavior
        self.starts = 0
        self.runs = 0
        self.finishes = 0
        type(self).instances.append(self)

    def can_start(self, ctx):
        return True

    def start(self, ctx):
        self.starts += 1
        return True

    def run(self, ctx):
        self.runs += 1
        if self.behavior == "error":
            raise RuntimeError("boom")
        if self.behavior == "cancel":
            raise KeyboardInterrupt
        if self.behavior == "evidence":
            return TaskResult.done("没有可操作的时段", rounds=3)
        if self.behavior == "unavailable":
            return TaskResult.unavailable("今日已签到", state="done")
        if self.behavior == "blocked":
            return TaskResult.blocked("弹窗挡路", popup="x")

    def finish(self, ctx):
        self.finishes += 1


FAKE_APP = AppProfile(
    key="fake",
    label="假应用",
    package="com.example.fake",
    tasks={"run": TaskSpec("run", "作业任务", JobTask, aliases=("执行",))},
    task_declarations={
        "run": TaskDeclaration(
            key="run",
            label="作业任务",
            description="测试用任务",
            params=(
                ParamSpec("limit", "int", "数量", "测试数量", default=1,
                          minimum=0),
                ParamSpec("behavior", "string", "行为", "测试行为",
                          default="ok",
                          choices=("ok", "error", "cancel", "evidence",
                                   "unavailable", "blocked")),
            ),
        ),
    },
    home_module="home",
)


class _FakeNav:
    center = None

    def ensure(self, target):
        return True


class _FakeSession:
    def __init__(self, device, profile):
        self.device = device
        self.profile = profile
        self.nav = _FakeNav()

    def ensure_home(self):
        return True

    def make_context(self):
        return TaskContext(device=self.device, nav=self.nav,
                           center=None, app=self.profile, session=self)

    def deactivate(self):
        pass


class _FakeDevice:
    instances = 0

    def __init__(self, address=None):
        type(self).instances += 1
        self.serial = address or "connected-device"

    def screenshot(self):
        return Image.new("RGB", (1, 1))

    def dump(self):
        return "<hierarchy/>"


class JobModeTest(unittest.TestCase):
    def setUp(self):
        JobTask.instances = []
        _FakeDevice.instances = 0
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app_patch = mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP})
        self.device_patch = mock.patch("coinpilot.execution.Device",
                                       _FakeDevice)
        self.session_patch = mock.patch("coinpilot.execution.AppSession",
                                        _FakeSession)
        self.app_patch.start()
        self.device_patch.start()
        self.session_patch.start()

    def tearDown(self):
        self.session_patch.stop()
        self.device_patch.stop()
        self.app_patch.stop()
        self.tmp.cleanup()

    def write_job(self, data, name="attempt-1"):
        run_dir = self.root / name
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / "job.json"
        path.write_text(
            data if isinstance(data, str)
            else json.dumps(data, ensure_ascii=False),
            encoding="utf-8")
        return path

    def job(self, *, tasks=None, plan=None, resume="continue",
            runtime=None, job_id="job-1", attempt_id="attempt-1"):
        data = {
            "schema": 1,
            "job_id": job_id,
            "attempt_id": attempt_id,
            "device": {
                "address": "192.0.2.5:5555",
                "identity": "phone-identity",
            },
            "resume": resume,
            "runtime": runtime or {},
        }
        if tasks is not None:
            data["tasks"] = tasks
        if plan is not None:
            data["plan"] = plan
        return data

    def run_quiet(self, path):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return run_job_file(path)

    def test_task_job_writes_input_logs_events_and_result(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "执行",
            "params": {"limit": 3},
        }]))
        code = self.run_quiet(path)

        self.assertEqual(code, 0)
        ran = [task for task in JobTask.instances if task.runs]
        self.assertEqual(len(ran), 1)
        self.assertEqual((ran[0].limit, ran[0].runs), (3, 1))
        run_dir = path.parent
        for name in ("run.log", "events.jsonl", "run-events.jsonl",
                     "result.json", "summary.json"):
            self.assertTrue((run_dir / name).exists(), name)
        self.assertFalse((run_dir / "plan.json").exists())

        result = json.loads((run_dir / "result.json").read_text("utf-8"))
        self.assertEqual(result["schema"], 1)
        self.assertEqual(result["job_id"], "job-1")
        self.assertEqual(result["attempt_id"], "attempt-1")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["error"], "")
        self.assertEqual(result["resume"], "continue")
        self.assertEqual(len(result["steps"]), 1)
        step = result["steps"][0]
        self.assertEqual(step["app"], "fake")
        self.assertEqual(step["task"], "run")
        self.assertEqual(step["outcome"], "done")
        self.assertTrue(step["attempted"])
        self.assertTrue(step["may_have_side_effects"])
        self.assertFalse(step["resumable"])

        events = [
            json.loads(line) for line in
            (run_dir / "run-events.jsonl").read_text("utf-8").splitlines()
        ]
        self.assertEqual([e["event"] for e in events], [
            "job_started", "step_started", "step_finished", "job_finished",
        ])
        self.assertEqual([e["seq"] for e in events], [1, 2, 3, 4])
        self.assertTrue(all(e["job_id"] == "job-1" for e in events))
        self.assertTrue(all(e["attempt_id"] == "attempt-1" for e in events))
        self.assertEqual(events[-1]["status"], "succeeded")

    def plan_payload(self):
        return {
            "version": 2,
            "name": "作业计划",
            "state_key": "demo",
            "default_app": "fake",
            "rounds": 1,
            "tasks": [{"id": "one", "task": "run"}],
        }

    def test_plan_job_snapshots_plan_and_skips_completed_round(self):
        state_dir = self.root / "persistent-state"
        incidents = self.root / "incidents"
        runtime = {"state_dir": str(state_dir),
                   "incident_dir": str(incidents)}
        first = self.write_job(
            self.job(plan=self.plan_payload(), runtime=runtime),
            name="attempt-1")
        second = self.write_job(
            self.job(plan=self.plan_payload(), runtime=runtime,
                     job_id="job-1", attempt_id="attempt-2"),
            name="attempt-2")
        third = self.write_job(
            self.job(plan=self.plan_payload(), runtime=runtime,
                     resume="fresh", attempt_id="attempt-3"),
            name="attempt-3")

        self.assertEqual(self.run_quiet(first), 0)
        self.assertEqual(self.run_quiet(second), 0)
        self.assertEqual(self.run_quiet(third), 0)

        ran = [task for task in JobTask.instances if task.runs]
        self.assertEqual(len(ran), 2)
        snapshot = first.parent / "plan.json"
        self.assertTrue(snapshot.exists())
        self.assertEqual(json.loads(snapshot.read_text("utf-8")),
                         self.plan_payload())
        saved = (state_dir / safe_name("phone-identity") / "demo"
                 / f"{state_date()}.json")
        self.assertTrue(saved.exists())

        result_one = json.loads(
            (first.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result_one["status"], "succeeded")
        self.assertEqual(result_one["steps"][0]["outcome"], "done")
        self.assertTrue(result_one["steps"][0]["resumable"])

        result_two = json.loads(
            (second.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result_two["status"], "succeeded")
        step = result_two["steps"][0]
        self.assertEqual(step["outcome"], "done")
        self.assertEqual(step["reason_code"], "done.already_done")
        self.assertFalse(step["attempted"])
        self.assertFalse(step["may_have_side_effects"])
        self.assertTrue(step["resumable"])
        events = [
            json.loads(line) for line in
            (second.parent / "run-events.jsonl").read_text("utf-8")
            .splitlines()
        ]
        self.assertIn("step_finished", [e["event"] for e in events])

        result_three = json.loads(
            (third.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result_three["resume"], "fresh")
        self.assertEqual(result_three["status"], "succeeded")
        self.assertEqual(result_three["steps"][0]["outcome"], "done")
        self.assertTrue(list(saved.parent.glob("*.bak-*")))

    def test_step_result_carries_reason_evidence_and_side_effect_rules(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "run",
            "params": {"behavior": "evidence"},
        }]))
        self.assertEqual(self.run_quiet(path), 0)
        result = json.loads(
            (path.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result["status"], "succeeded")
        step = result["steps"][0]
        self.assertEqual(step["outcome"], "done")
        self.assertTrue(step["attempted"])
        self.assertTrue(step["entered"])
        self.assertTrue(step["may_have_side_effects"])
        self.assertEqual(step["reason"], "没有可操作的时段")
        self.assertEqual(step["error"], "")
        self.assertEqual(step["evidence"], {"rounds": 3})
        self.assertEqual(step["recoveries"], 0)
        self.assertEqual(step["incidents"], [])

    def test_unavailable_step_is_not_side_effect_and_job_succeeds(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "run",
            "params": {"behavior": "unavailable"},
        }]))
        self.assertEqual(self.run_quiet(path), 0)
        result = json.loads(
            (path.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result["status"], "succeeded")
        step = result["steps"][0]
        self.assertEqual(step["outcome"], "unavailable")
        self.assertTrue(step["entered"])
        self.assertFalse(step["may_have_side_effects"])
        self.assertEqual(step["reason"], "今日已签到")
        self.assertEqual(step["evidence"], {"state": "done"})

    def test_blocked_step_is_distinct_from_failed(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "run",
            "params": {"behavior": "blocked"},
        }]))
        self.assertEqual(self.run_quiet(path), 0)
        result = json.loads(
            (path.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result["status"], "failed")
        step = result["steps"][0]
        self.assertEqual(step["outcome"], "failed")
        self.assertEqual(step["reason_code"], "failed.recovery_exhausted")
        self.assertTrue(step["entered"])
        self.assertTrue(step["may_have_side_effects"])
        self.assertEqual(step["reason"], "弹窗挡路")
        self.assertEqual(step["evidence"]["popup"], "x")
        self.assertEqual(step["evidence"]["cause_code"], "blocked.transient")
        self.assertGreaterEqual(step["recoveries"], 1)

    def test_task_failure_is_failed_result_with_normal_process_exit(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "run",
            "params": {"behavior": "error"},
        }]))
        code = self.run_quiet(path)

        self.assertEqual(code, 0)
        result = json.loads(
            (path.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"], "部分步骤未完成")
        step = result["steps"][0]
        self.assertEqual(step["outcome"], "failed")
        self.assertTrue(step["attempted"])
        self.assertTrue(step["may_have_side_effects"])
        self.assertIn("boom", step["error"])

    def test_cancel_writes_cancelled_result_and_returns_130(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "run",
            "params": {"behavior": "cancel"},
        }]))
        code = self.run_quiet(path)

        self.assertEqual(code, 130)
        result = json.loads(
            (path.parent / "result.json").read_text("utf-8"))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["error"], "用户中断")
        step = result["steps"][0]
        self.assertEqual(step["outcome"], "failed")
        self.assertEqual(step["reason_code"], "failed.interrupted")
        self.assertEqual(step["reason"], "用户中断")
        self.assertTrue(step["attempted"])
        self.assertTrue(step["may_have_side_effects"])
        # 取消时跳过收尾导航，保证 result.json 能在代理宽限内写出
        self.assertEqual(JobTask.instances[-1].finishes, 0)

    def test_invalid_jobs_fail_before_device_or_outputs(self):
        cases = {
            "bad-version": self.job(tasks=[{"app": "fake", "task": "run"}])
            | {"schema": 99},
            "unknown-task": self.job(
                tasks=[{"app": "fake", "task": "missing"}]),
            "unknown-param": self.job(
                tasks=[{"app": "fake", "task": "run",
                        "params": {"nope": 1}}]),
            "invalid-value": self.job(
                tasks=[{"app": "fake", "task": "run",
                        "params": {"behavior": "other"}}]),
            "both": self.job(
                tasks=[{"app": "fake", "task": "run"}],
                plan=self.plan_payload()),
            "fresh-tasks": self.job(
                tasks=[{"app": "fake", "task": "run"}], resume="fresh"),
            "unknown-field": self.job(
                tasks=[{"app": "fake", "task": "run"}]) | {"extra": 1},
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                path = self.write_job(data, name=name)
                with self.assertRaises(JobFileError):
                    read_job_file(path)
                for output in ("result.json", "run-events.jsonl",
                               "run.log", "plan.json"):
                    self.assertFalse((path.parent / output).exists())
        self.assertEqual(_FakeDevice.instances, 0)

        bad = self.write_job("{not json", name="bad-json")
        with self.assertRaises(JobFileError):
            read_job_file(bad)
        self.assertEqual(_FakeDevice.instances, 0)

    def test_existing_run_output_is_rejected(self):
        path = self.write_job(self.job(tasks=[{
            "app": "fake", "task": "run",
        }]))
        (path.parent / "result.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(JobFileError, "已有执行产物"):
            self.run_quiet(path)
        self.assertEqual(_FakeDevice.instances, 0)

    def test_sigbreak_guard_on_windows(self):
        if not hasattr(signal, "SIGBREAK"):
            self.skipTest("当前平台没有 SIGBREAK")
        guard = _CancelGuard()
        guard.install()
        try:
            with self.assertRaises(KeyboardInterrupt):
                signal.raise_signal(signal.SIGBREAK)
            self.assertTrue(guard.requested)
        finally:
            guard.restore()

    def test_sigterm_guard_turns_signal_into_finally_friendly_interrupt(self):
        guard = _CancelGuard()
        guard.install()
        try:
            with self.assertRaises(KeyboardInterrupt):
                signal.raise_signal(signal.SIGTERM)
            self.assertTrue(guard.requested)
        finally:
            guard.restore()

    def test_cli_job_file_branch_and_conflicts(self):
        with mock.patch("coinpilot.job_mode.run_job_file",
                        return_value=0) as run:
            self.assertEqual(main(["--job-file", "some.json"]), 0)
        run.assert_called_once_with("some.json")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--job-file", "some.json", "--tasks", "watch-ad"])
        self.assertEqual(code, 2)
        self.assertIn("--job-file 不能与 --tasks", err.getvalue())

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--job-file", str(self.root / "missing.json")])
        self.assertEqual(code, 2)
        self.assertIn("作业文件错误", err.getvalue())


if __name__ == "__main__":
    unittest.main()
