# -*- coding: utf-8 -*-
"""任务编排配置、随机表达式与循环调度测试（不需要设备）。"""
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.base import AppProfile
from coinpilot.apps.registry import APP_PROFILES
from coinpilot.orchestrator import PlanRunner
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.plan import (PlanError, format_plan, load_plan, plan_from_dict,
                         resolve_value)
from coinpilot.runtime.checkpoint import RunState
from coinpilot.runtime.state import StateStore
from coinpilot.apps.kuaishou.tasks.registry import TASK_SPECS
from coinpilot.tasks.spec import TaskSpec


class _FakeTask:
    def __init__(self):
        pass


FAKE_APP = AppProfile(
    key="fake",
    label="假应用",
    package="com.fake",
    home_module=ModuleId.TASK_CENTER,
    aliases=("fk", "假"),
    build_modules=lambda: [],
    build_overlays=lambda device: None,
    tasks={"fake-task": TaskSpec("fake-task", "假任务", _FakeTask)},
)


_STATE_TASK_INSTANCES = []


class _StateFakeTask:
    name = "状态假任务"

    def __init__(self):
        _STATE_TASK_INSTANCES.append(self)
        self.runs = 0
        self.finishes = 0

    def can_start(self, ctx):
        return True

    def start(self, ctx):
        return True

    def run(self, ctx):
        self.runs += 1

    def finish(self, ctx):
        self.finishes += 1


FAKE_STATE_APP = AppProfile(
    key="fake-state",
    label="假状态应用",
    package="com.fake.state",
    home_module=ModuleId.TASK_CENTER,
    build_modules=lambda: [],
    build_overlays=lambda device: None,
    tasks={"fake-state-task": TaskSpec("fake-state-task", "状态假任务",
                                       _StateFakeTask)},
)


class _StateFakeNav:
    def ensure(self, target):
        return True


class _FakeSession:
    def __init__(self, profile):
        self.profile = profile
        self.ensured = 0
        self.deactivated = 0
        self.ctx = SimpleNamespace(app=profile, session=self)

    def ensure_home(self):
        self.ensured += 1
        return True

    def deactivate(self):
        self.deactivated += 1

    def make_context(self):
        return self.ctx


class ResolveValueTest(unittest.TestCase):
    def test_literals_pass_through(self):
        for value in (0, 3, 1.5, True, False, "hello", None):
            self.assertEqual(resolve_value(value), value)
        self.assertEqual(resolve_value([1, "a", 2.5]), [1, "a", 2.5])

    def test_random_int_is_inclusive(self):
        seen = set()
        for _ in range(200):
            value = resolve_value("random(10, 20)")
            self.assertIsInstance(value, int)
            self.assertTrue(10 <= value <= 20)
            seen.add(value)
        self.assertGreater(len(seen), 1)

    def test_random_hyphen_range(self):
        for _ in range(50):
            value = resolve_value("random(10-20)")
            self.assertIsInstance(value, int)
            self.assertTrue(10 <= value <= 20)

    def test_random_float(self):
        for _ in range(50):
            value = resolve_value("random(1.5, 2.5)")
            self.assertIsInstance(value, float)
            self.assertTrue(1.5 <= value <= 2.5)

    def test_randint_and_uniform(self):
        self.assertIsInstance(resolve_value("randint(1, 3)"), int)
        self.assertIsInstance(resolve_value("uniform(1, 2)"), float)

    def test_choice_supports_numbers_and_chinese(self):
        self.assertIn(resolve_value("choice(1, 2, 3)"), (1, 2, 3))
        self.assertIn(resolve_value("choice(不错, 拍得真好)"),
                      ("不错", "拍得真好"))
        self.assertIn(resolve_value("choice('a,b', 'c')"), ("a,b", "c"))

    def test_mapping_expression(self):
        value = resolve_value({"random": [5, 6]})
        self.assertIn(value, (5, 6))
        value = resolve_value({"random": {"min": 1.5, "max": 1.5}})
        self.assertEqual(value, 1.5)
        self.assertIn(resolve_value({"choice": ["x", "y"]}), ("x", "y"))

    def test_invalid_expressions(self):
        for expr in ("random(20, 10)", "random(1)", "foo(1, 2)",
                     "random(a, b)", "choice()", "random(1, 2"):
            with self.assertRaises(PlanError, msg=expr):
                resolve_value(expr)

    def test_invalid_mapping_expression(self):
        for value in ({"random": [1]}, {"random": [1, 2], "choice": [1]},
                      {"unknown": [1, 2]}, {"choice": []}):
            with self.assertRaises(PlanError, msg=repr(value)):
                resolve_value(value)


def _plan_dict(**overrides):
    data = {
        "version": 1,
        "rounds": 2,
        "round_interval": 0,
        "task_interval": 0,
        "tasks": [
            {"task": "watch-video",
             "params": {"max_videos": "random(1, 3)"}},
            {"task": "看广告",
             "params": {"max_rounds": "choice(1, 2)"}},
        ],
    }
    data.update(overrides)
    return data


class PlanFromDictTest(unittest.TestCase):
    def test_basic_plan(self):
        plan = plan_from_dict(_plan_dict())
        self.assertEqual(plan.rounds, 2)
        self.assertEqual([item.key for item in plan.items],
                         ["watch-video", "watch-ad"])
        self.assertEqual(len(plan.enabled_items()), 2)

    def test_defaults(self):
        plan = plan_from_dict({"tasks": [{"task": "claim-chest"}]})
        self.assertEqual(plan.rounds, 1)
        self.assertEqual(plan.round_pause_seconds(), 0.0)
        self.assertEqual(plan.task_pause_seconds(), 0.0)

    def test_params_resolved_per_call(self):
        plan = plan_from_dict(_plan_dict())
        item = plan.items[0]
        self.assertTrue(1 <= item.resolved_params()["max_videos"] <= 3)
        self.assertIn(item.resolved_params()["max_videos"], (1, 2, 3))

    def test_disabled_item_skipped(self):
        plan = plan_from_dict({"tasks": [
            {"task": "watch-video", "enabled": False},
            {"task": "claim-chest"},
        ]})
        self.assertEqual([item.key for item in plan.enabled_items()],
                         ["claim-chest"])

    def test_rounds_zero_is_infinite(self):
        self.assertEqual(plan_from_dict(_plan_dict(rounds=0)).rounds, 0)

    def test_unknown_top_level_key(self):
        with self.assertRaisesRegex(PlanError, "未知顶层配置"):
            plan_from_dict(_plan_dict(typo=1))

    def test_unknown_task(self):
        with self.assertRaisesRegex(PlanError, "未知任务"):
            plan_from_dict({"tasks": [{"task": "no-such-task"}]})

    def test_unknown_param(self):
        with self.assertRaisesRegex(PlanError, "不支持参数"):
            plan_from_dict({"tasks": [
                {"task": "watch-video", "params": {"max_video": 1}},
            ]})

    def test_unknown_item_key(self):
        with self.assertRaisesRegex(PlanError, "未知键"):
            plan_from_dict({"tasks": [
                {"task": "watch-video", "max_videos": 1},
            ]})

    def test_bad_expressions_reported_with_location(self):
        with self.assertRaisesRegex(PlanError, r"tasks\[0\] 参数错误"):
            plan_from_dict({"tasks": [
                {"task": "watch-video",
                 "params": {"max_videos": "random(20, 10)"}},
            ]})

    def test_bad_top_level_values(self):
        for overrides in ({"rounds": -1}, {"rounds": 1.5}, {"rounds": True},
                          {"round_interval": -1}, {"task_interval": "abc"},
                          {"version": 3}, {"version": True}, {"tasks": []},
                          {"tasks": [{"task": "claim-chest",
                                      "enabled": "yes"}]}):
            with self.assertRaises(PlanError, msg=repr(overrides)):
                plan_from_dict(dict(_plan_dict(), **overrides))

    def test_format_plan_contains_params(self):
        text = format_plan(plan_from_dict(_plan_dict(rounds=1)))
        self.assertIn("第 1/1 轮", text)
        self.assertIn("watch-video", text)
        self.assertIn("max_videos=", text)

    def test_format_infinite_plan_marks_sample(self):
        text = format_plan(plan_from_dict(_plan_dict(rounds=0)))
        self.assertIn("无限", text)
        self.assertIn("1 轮示例", text)


class PlanAppTest(unittest.TestCase):
    def test_version_2_accepts_app_field(self):
        plan = plan_from_dict({
            "version": 2,
            "default_app": "kuaishou",
            "tasks": [
                {"app": "kuaishou", "task": "watch-video",
                 "params": {"max_videos": 1}},
            ],
        })
        self.assertEqual(plan.default_app, "kuaishou")
        self.assertEqual(plan.items[0].app, "kuaishou")
        self.assertEqual(plan.items[0].index, 1)

    def test_default_app_and_alias(self):
        plan = plan_from_dict({
            "version": 2,
            "default_app": "ks",
            "tasks": [{"task": "claim-chest"}],
        })
        self.assertEqual(plan.default_app, "kuaishou")
        self.assertEqual(plan.items[0].app, "kuaishou")

    def test_unknown_item_app(self):
        with self.assertRaisesRegex(PlanError, "未知应用"):
            plan_from_dict({
                "version": 2,
                "tasks": [{"app": "nope", "task": "watch-video"}],
            })

    def test_unknown_default_app(self):
        with self.assertRaisesRegex(PlanError, "default_app"):
            plan_from_dict({
                "default_app": "nope",
                "tasks": [{"task": "claim-chest"}],
            })

    def test_task_key_is_app_scoped(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            with self.assertRaisesRegex(PlanError, "应用 fake 未知任务"):
                plan_from_dict({
                    "version": 2,
                    "tasks": [{"app": "fake", "task": "watch-video"}],
                })
            plan = plan_from_dict({
                "version": 2,
                "tasks": [{"app": "fk", "task": "fake-task"}],
            })
            self.assertEqual(plan.items[0].app, "fake")
            self.assertEqual(plan.items[0].key, "fake-task")

    def test_bad_app_grouping(self):
        with self.assertRaisesRegex(PlanError, "app_grouping"):
            plan_from_dict({
                "app_grouping": "nope",
                "tasks": [{"task": "claim-chest"}],
            })

    def test_format_plan_shows_app(self):
        plan = plan_from_dict({
            "version": 2,
            "tasks": [{"task": "claim-chest"}],
        })
        text = format_plan(plan)
        self.assertIn("默认应用: kuaishou", text)
        self.assertIn("kuaishou/claim-chest", text)


class PlanAppBlocksTest(unittest.TestCase):
    def _plan(self, grouping="consecutive"):
        return plan_from_dict({
            "version": 2,
            "app_grouping": grouping,
            "tasks": [
                {"task": "watch-video", "params": {"max_videos": 1}},
                {"app": "fake", "task": "fake-task"},
                {"app": "fake", "task": "fake-task"},
                {"task": "claim-chest"},
            ],
        })

    def test_consecutive(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            blocks = self._plan("consecutive").app_blocks()
        self.assertEqual([app for app, _ in blocks],
                         ["kuaishou", "fake", "kuaishou"])
        self.assertEqual([len(items) for _, items in blocks], [1, 2, 1])

    def test_by_app(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            blocks = self._plan("by_app").app_blocks()
        self.assertEqual([app for app, _ in blocks], ["kuaishou", "fake"])
        self.assertEqual([len(items) for _, items in blocks], [2, 2])

    def test_none(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            blocks = self._plan("none").app_blocks()
        self.assertEqual(len(blocks), 4)
        self.assertTrue(all(len(items) == 1 for _, items in blocks))


class PlanResumeTest(unittest.TestCase):
    def test_item_id_default_and_explicit(self):
        plan = plan_from_dict({
            "version": 2,
            "tasks": [
                {"task": "watch-video", "params": {"max_videos": 1}},
                {"id": "ad", "task": "claim-chest"},
            ],
        })
        self.assertEqual(plan.items[0].item_id, "kuaishou:watch-video:1")
        self.assertEqual(plan.items[1].item_id, "ad")

    def test_duplicate_ids_rejected(self):
        with self.assertRaisesRegex(PlanError, "id 重复"):
            plan_from_dict({
                "tasks": [
                    {"id": "x", "task": "claim-chest"},
                    {"id": "x", "task": "watch-ad"},
                ],
            })

    def test_resume_settings(self):
        plan = plan_from_dict({
            "resume": {
                "enabled": False,
                "state_dir": "st",
                "verify_done": False,
                "max_attempts": 3,
            },
            "tasks": [{"task": "claim-chest"}],
        })
        self.assertFalse(plan.resume.enabled)
        self.assertEqual(plan.resume.state_dir, "st")
        self.assertFalse(plan.resume.verify_done)
        self.assertEqual(plan.resume.max_attempts, 3)

    def test_logging_settings(self):
        plan = plan_from_dict({
            "logging": {
                "dir": "lg",
                "level": "debug",
                "file": False,
                "log_tail_lines": 10,
            },
            "tasks": [{"task": "claim-chest"}],
        })
        self.assertEqual(plan.logging.dir, "lg")
        self.assertEqual(plan.logging.level, "DEBUG")
        self.assertFalse(plan.logging.file)
        self.assertEqual(plan.logging.log_tail_lines, 10)

    def test_bad_resume_and_logging(self):
        for overrides in (
            {"resume": {"max_attempts": 0}},
            {"resume": {"unknown": 1}},
            {"resume": "nope"},
            {"logging": {"level": "NOPE"}},
            {"logging": {"unknown": 1}},
            {"logging": "nope"},
        ):
            with self.assertRaises(PlanError, msg=repr(overrides)):
                plan_from_dict(dict({"tasks": [{"task": "claim-chest"}]},
                                    **overrides))

    def test_state_key_and_day_reset(self):
        plan = plan_from_dict({
            "name": "每日日常",
            "tasks": [{"task": "claim-chest"}],
        })
        self.assertEqual(plan.state_key, "每日日常")
        self.assertEqual(plan.day_reset_hour, 0)

        plan = plan_from_dict({
            "state_key": "custom",
            "day_reset_hour": 4,
            "tasks": [{"task": "claim-chest"}],
        })
        self.assertEqual(plan.state_key, "custom")
        self.assertEqual(plan.day_reset_hour, 4)

        for value in (-1, 24, True):
            with self.assertRaisesRegex(PlanError, "day_reset_hour"):
                plan_from_dict({
                    "day_reset_hour": value,
                    "tasks": [{"task": "claim-chest"}],
                })

    def test_recovery_settings(self):
        plan = plan_from_dict({
            "recovery": {
                "io_timeout": 30,
                "progress_timeout": 60,
                "max_recoveries": 1,
                "incident_dir": "inc",
                "capture_on_start_end": True,
                "screenshot_on_error": False,
                "keep_days": 3,
            },
            "tasks": [{"task": "claim-chest"}],
        })
        self.assertEqual(plan.recovery.io_timeout, 30.0)
        self.assertEqual(plan.recovery.progress_timeout, 60.0)
        self.assertEqual(plan.recovery.max_recoveries, 1)
        self.assertEqual(plan.recovery.incident_dir, "inc")
        self.assertTrue(plan.recovery.capture_on_start_end)
        self.assertFalse(plan.recovery.screenshot_on_error)
        self.assertEqual(plan.recovery.keep_days, 3)

        defaults = plan_from_dict({"tasks": [{"task": "claim-chest"}]})
        self.assertEqual(defaults.recovery.io_timeout, 120.0)
        self.assertEqual(defaults.recovery.max_recoveries, 3)

    def test_bad_recovery_settings(self):
        for overrides in (
            {"recovery": {"io_timeout": 0}},
            {"recovery": {"unknown": 1}},
            {"recovery": "nope"},
            {"recovery": {"capture_on_start_end": "yes"}},
            {"recovery": {"max_recoveries": -1}},
        ):
            with self.assertRaises(PlanError, msg=repr(overrides)):
                plan_from_dict(dict({"tasks": [{"task": "claim-chest"}]},
                                    **overrides))

    def test_format_plan_shows_recovery(self):
        text = format_plan(plan_from_dict(
            {"tasks": [{"task": "claim-chest"}]}))
        self.assertIn("卡死恢复", text)

    def test_format_plan_shows_resume_and_id(self):
        plan = plan_from_dict({
            "version": 2,
            "tasks": [{"id": "one", "task": "claim-chest"}],
        })
        text = format_plan(plan)
        self.assertIn("断点续跑: 开", text)
        self.assertIn("id=one", text)


class LoadPlanFileTest(unittest.TestCase):
    def _write(self, directory, name, text):
        path = Path(directory) / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_load_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "plan.toml", """
version = 1
rounds = 1
[[tasks]]
task = "watch-video"
[tasks.params]
max_videos = "random(1, 2)"
""")
            plan = load_plan(path)
            self.assertEqual(plan.rounds, 1)
            self.assertEqual(plan.items[0].key, "watch-video")
            self.assertIn(plan.items[0].resolved_params()["max_videos"], (1, 2))

    def test_load_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "plan.json", """
{"rounds": 1, "tasks": [
  {"task": "claim-chest"},
  {"task": "watch-ad", "params": {"max_rounds": "choice(1, 2)"}},
  {"task": "watch-video", "params": {"max_videos": {"random": [1, 2]}}}
]}
""")
            plan = load_plan(path)
            self.assertEqual([item.key for item in plan.items],
                             ["claim-chest", "watch-ad", "watch-video"])

    def test_unsupported_suffix_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "plan.yaml", "tasks: []\n")
            with self.assertRaisesRegex(PlanError, "不支持"):
                load_plan(path)
            with self.assertRaisesRegex(PlanError, "无法读取"):
                load_plan(Path(tmp) / "missing.toml")

    def test_malformed_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "bad.toml", "tasks = [")
            with self.assertRaisesRegex(PlanError, "解析失败"):
                load_plan(path)


class FakeRunner:
    """记录每轮收到的任务；between_tasks 缺失也不影响。"""

    calls = []
    result = True

    def __init__(self, ctx, tasks, between_tasks=None):
        self.tasks = list(tasks)
        self.between_tasks = between_tasks
        type(self).calls.append(self)

    def run(self):
        if self.between_tasks is not None:
            for _ in range(len(self.tasks) - 1):
                self.between_tasks()
        return type(self).result


class PlanRunnerTest(unittest.TestCase):
    def setUp(self):
        FakeRunner.calls = []
        FakeRunner.result = True

    def _plan(self, rounds=2, tasks=None):
        return plan_from_dict({
            "rounds": rounds,
            "round_interval": 0,
            "task_interval": 0,
            "tasks": tasks or [{"task": "claim-chest"}],
        })

    def test_runs_configured_rounds_and_rebuilds_tasks(self):
        plan = self._plan(rounds=3, tasks=[
            {"task": "watch-video", "params": {"max_videos": 1}},
            {"task": "claim-chest"},
        ])
        self.assertTrue(PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual(len(FakeRunner.calls), 3)
        for call in FakeRunner.calls:
            self.assertEqual(len(call.tasks), 2)
        # 每轮都重新构造任务实例
        self.assertEqual(len({id(call.tasks[0]) for call in FakeRunner.calls}), 3)

    def test_params_resampled_each_round(self):
        plan = self._plan(rounds=2, tasks=[
            {"task": "watch-video", "params": {"max_videos": "random(1, 99)"}},
        ])
        values = iter([11, 22])
        with mock.patch("coinpilot.plan.random.randint", side_effect=values):
            self.assertTrue(PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual([call.tasks[0].max_videos for call in FakeRunner.calls],
                         [11, 22])

    def test_stops_when_round_fails(self):
        FakeRunner.result = False
        plan = self._plan(rounds=3)
        self.assertFalse(PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual(len(FakeRunner.calls), 1)

    def test_runs_one_runner_call_per_app_block(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            plan = plan_from_dict({
                "version": 2,
                "rounds": 1,
                "round_interval": 0,
                "task_interval": 0,
                "tasks": [
                    {"task": "watch-video", "params": {"max_videos": 1}},
                    {"app": "fake", "task": "fake-task"},
                    {"task": "claim-chest"},
                ],
            })
            self.assertTrue(
                PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual(len(FakeRunner.calls), 3)
        self.assertEqual([len(call.tasks) for call in FakeRunner.calls],
                         [1, 1, 1])

    def test_by_app_groups_blocks(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            plan = plan_from_dict({
                "version": 2,
                "rounds": 1,
                "round_interval": 0,
                "task_interval": 0,
                "app_grouping": "by_app",
                "tasks": [
                    {"task": "watch-video", "params": {"max_videos": 1}},
                    {"app": "fake", "task": "fake-task"},
                    {"task": "claim-chest"},
                ],
            })
            self.assertTrue(
                PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual(len(FakeRunner.calls), 2)
        self.assertEqual([len(call.tasks) for call in FakeRunner.calls],
                         [2, 1])

    def test_all_disabled_rounds_do_not_invoke_runner(self):
        plan = self._plan(rounds=2, tasks=[
            {"task": "watch-video", "enabled": False},
        ])
        self.assertTrue(PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual(FakeRunner.calls, [])

    def test_disabled_items_are_not_built(self):
        plan = self._plan(rounds=1, tasks=[
            {"task": "watch-video", "enabled": False},
            {"task": "claim-chest"},
        ])
        self.assertTrue(PlanRunner(object(), plan, runner_cls=FakeRunner).run())
        self.assertEqual([t.name for t in FakeRunner.calls[0].tasks],
                         [TASK_SPECS["claim-chest"].label])


    def test_session_factory_switches_apps(self):
        sessions = {}

        def factory(profile):
            session = _FakeSession(profile)
            sessions[profile.key] = session
            return session

        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            plan = plan_from_dict({
                "version": 2,
                "rounds": 1,
                "round_interval": 0,
                "task_interval": 0,
                "tasks": [
                    {"task": "watch-video", "params": {"max_videos": 1}},
                    {"app": "fake", "task": "fake-task"},
                    {"task": "claim-chest"},
                ],
            })
            self.assertTrue(
                PlanRunner(object(), plan, runner_cls=FakeRunner,
                           session_factory=factory).run())

        self.assertEqual(set(sessions), {"kuaishou", "fake"})
        self.assertEqual(sessions["kuaishou"].ensured, 2)
        self.assertEqual(sessions["fake"].ensured, 1)
        self.assertEqual(sessions["kuaishou"].deactivated, 1)
        self.assertEqual(sessions["fake"].deactivated, 1)


class PlanRunnerStateTest(unittest.TestCase):
    def setUp(self):
        _STATE_TASK_INSTANCES.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_done_round_is_skipped_on_resume(self):
        with mock.patch.dict(APP_PROFILES, {"fake-state": FAKE_STATE_APP}):
            plan = plan_from_dict({
                "version": 2,
                "rounds": 1,
                "tasks": [{"app": "fake-state",
                           "task": "fake-state-task"}],
            })
            store = StateStore(self.root, device="dev", plan_key="p",
                               date="2026-12-11")
            state = RunState(store, plan, device="dev", run_id="r1")
            ctx = SimpleNamespace(
                nav=_StateFakeNav(),
                center=SimpleNamespace(ensure=lambda: True),
                device=SimpleNamespace(serial="dev"),
                app=FAKE_STATE_APP,
                session=None,
            )

            self.assertTrue(PlanRunner(ctx, plan, state=state).run())
            self.assertEqual(len(_STATE_TASK_INSTANCES), 1)
            self.assertEqual(_STATE_TASK_INSTANCES[0].runs, 1)
            self.assertTrue(state.round_done(1))

            # 第二次启动：已完成轮次直接跳过，不再构造任务
            self.assertTrue(PlanRunner(ctx, plan, state=state).run())
            self.assertEqual(len(_STATE_TASK_INSTANCES), 1)


class PlanFilterTest(unittest.TestCase):
    def test_filter_apps(self):
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            plan = plan_from_dict({
                "version": 2,
                "tasks": [
                    {"task": "watch-video", "params": {"max_videos": 1}},
                    {"app": "fake", "task": "fake-task"},
                ],
            })
            plan.filter_apps({"fake"})
        self.assertEqual([item.app for item in plan.items], ["fake"])


if __name__ == "__main__":
    unittest.main()
