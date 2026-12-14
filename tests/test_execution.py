# -*- coding: utf-8 -*-
"""直接构造运行描述执行任务：不经过 argparse，也不依赖当前目录。"""
import logging
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from coinpilot.apps.base import AppProfile
from coinpilot.apps.registry import APP_PROFILES
from coinpilot.cli import main
from coinpilot.execution import (DeviceTarget, ExecutionRequest, LogOptions,
                                 ResumeMode, RunPaths, TaskRequest,
                                 run_execution)
from coinpilot.plan import load_plan
from coinpilot.runtime.state import safe_name, state_date
from coinpilot.tasks.base import TaskContext
from coinpilot.tasks.spec import TaskSpec


class RecordingTask:
    name = "记录任务"
    instances = []

    def __init__(self, limit=1):
        self.limit = limit
        self.starts = 0
        self.runs = 0
        type(self).instances.append(self)

    def can_start(self, ctx):
        return True

    def start(self, ctx):
        self.starts += 1
        return True

    def run(self, ctx):
        self.runs += 1

    def finish(self, ctx):
        pass


FAKE_APP = AppProfile(
    key="fake",
    label="假应用",
    package="com.example.fake",
    tasks={"record": TaskSpec("record", "记录任务", RecordingTask)},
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
    last_address = None

    def __init__(self, serial=None):
        type(self).last_address = serial
        self.serial = serial or "connected-device"


class ExecutionEntryTest(unittest.TestCase):
    def setUp(self):
        RecordingTask.instances = []
        _FakeDevice.last_address = None

    def _request(self, root, **kwargs):
        paths = RunPaths(
            log_root=root / "logs",
            state_root=root / "state",
            incident_root=root / "incidents",
        )
        defaults = dict(
            device=DeviceTarget(address="192.0.2.10:5555"),
            paths=paths,
            log=LogOptions(level=logging.INFO, console=False),
            app="fake",
            tasks=(TaskRequest("fake", "record", {"limit": 7}),),
        )
        defaults.update(kwargs)
        return ExecutionRequest(**defaults)

    def test_runs_tasks_directly_and_writes_logs_to_given_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "attempt-run"
            request = self._request(
                root, log=LogOptions(level=logging.INFO, console=False,
                                     run_id="run-fixed"))
            request = replace(request, paths=replace(
                request.paths, run_dir=run_dir))
            with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}), \
                    mock.patch("coinpilot.execution.Device", _FakeDevice), \
                    mock.patch("coinpilot.execution.AppSession",
                               _FakeSession):
                code = run_execution(request)

            self.assertEqual(code, 0)
            self.assertEqual(_FakeDevice.last_address, "192.0.2.10:5555")
            self.assertEqual(len(RecordingTask.instances), 1)
            task = RecordingTask.instances[0]
            self.assertEqual((task.limit, task.starts, task.runs), (7, 1, 1))
            self.assertTrue((run_dir / "run.log").exists())
            self.assertTrue((run_dir / "events.jsonl").exists())
            self.assertTrue((run_dir / "summary.json").exists())

    def test_cli_only_builds_run_description(self):
        with mock.patch("coinpilot.cli.run_execution",
                        return_value=7) as run:
            code = main([
                "--tasks", "claim-chest", "-s", "192.0.2.20:5555",
                "--no-log-file",
            ])

        self.assertEqual(code, 7)
        request = run.call_args.args[0]
        self.assertEqual(request.device.address, "192.0.2.20:5555")
        self.assertIsNone(request.device.identity)
        self.assertEqual([task.key for task in request.tasks],
                         ["claim-chest"])
        self.assertEqual(request.tasks[0].app, "kuaishou")
        self.assertFalse(request.log.file)
        self.assertFalse(request.log.jsonl)
        self.assertEqual(request.resume, ResumeMode.CONTINUE)

    def test_plan_uses_identity_for_state_and_address_for_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_path = root / "plan.toml"
            plan_path.write_text(
                "version = 2\n"
                "name = \"测试计划\"\n"
                "default_app = \"fake\"\n"
                "state_key = \"demo\"\n"
                "[resume]\n"
                f"state_dir = \"{(root / 'ignored-state').as_posix()}\"\n"
                "[[tasks]]\n"
                "id = \"one\"\n"
                "task = \"record\"\n",
                encoding="utf-8",
            )
            with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
                plan = load_plan(plan_path)
                request = self._request(
                    root,
                    device=DeviceTarget(address="10.0.0.5:5555",
                                        identity="phone-identity"),
                    plan=plan,
                    tasks=(),
                    resume=ResumeMode.FRESH,
                )
                with mock.patch("coinpilot.execution.Device", _FakeDevice), \
                        mock.patch("coinpilot.execution.AppSession",
                                   _FakeSession):
                    self.assertEqual(run_execution(request), 0)
                    self.assertEqual(run_execution(request), 0)

            self.assertEqual(_FakeDevice.last_address, "10.0.0.5:5555")
            self.assertEqual(len(RecordingTask.instances), 2)
            state_dir = (root / "state" / safe_name("phone-identity")
                         / safe_name(plan.state_key))
            self.assertTrue(
                (state_dir / f"{state_date(reset_hour=plan.day_reset_hour)}"
                             ".json").exists())
            self.assertTrue(list(state_dir.glob("*.bak-*")))
            self.assertFalse((root / "ignored-state").exists())


if __name__ == "__main__":
    unittest.main()
