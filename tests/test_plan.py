# -*- coding: utf-8 -*-
"""任务编排配置、随机表达式与循环调度测试（不需要设备）。"""
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coinpilot.orchestrator import PlanRunner
from coinpilot.plan import (PlanError, format_plan, load_plan, plan_from_dict,
                         resolve_value)
from coinpilot.tasks.registry import TASK_SPECS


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
                          {"version": 2}, {"tasks": []},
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


if __name__ == "__main__":
    unittest.main()
