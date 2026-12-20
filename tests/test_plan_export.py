# -*- coding: utf-8 -*-
"""计划配置 TOML 写出器：与 configs/*.toml 往返一致。"""
import pathlib
import tomllib
import unittest

from coinpilot.plan import load_plan, plan_from_dict
from coinpilot.plan_export import dump_plan_toml

CONFIGS = pathlib.Path(__file__).resolve().parents[1] / "configs"


class PlanExportTest(unittest.TestCase):
    def test_round_trip_all_configs(self):
        for name in ("daily.toml", "all_tasks.toml", "gold_challenge.toml",
                     "smoke.toml"):
            path = CONFIGS / name
            raw = tomllib.loads(path.read_text(encoding="utf-8-sig"))
            dumped = dump_plan_toml(raw)
            self.assertEqual(tomllib.loads(dumped), raw, name)
            # 写出的文件可被计划加载器读取，且计划内容不变。
            parsed = plan_from_dict(tomllib.loads(dumped), source=name)
            original = load_plan(path)
            self.assertEqual(parsed.name, original.name)
            self.assertEqual([item.item_id for item in parsed.items],
                             [item.item_id for item in original.items])
            self.assertEqual(parsed.rounds, original.rounds)

    def test_string_escaping_and_value_types(self):
        raw = {
            "version": 2,
            "name": '带"引号"和\\反斜杠',
            "rounds": 1,
            "task_interval": 1.0,
            "description": "第一行\n第二行\t制表",
            "tasks": [{
                "id": "t1",
                "app": "kuaishou",
                "task": "watch-video",
                "enabled": False,
                "params": {
                    "max_videos": 20,
                    "like_prob": "random(0.2, 0.4)",
                    "comment_prob": {"random": [0.01, 0.05]},
                    "favorite_prob": 0.15,
                    "choices": ["a", "b"],
                },
            }],
        }
        dumped = dump_plan_toml(raw, header=False)
        loaded = tomllib.loads(dumped)
        self.assertEqual(loaded, raw)
        self.assertIsInstance(loaded["task_interval"], float)
        self.assertIsInstance(loaded["tasks"][0]["params"]["max_videos"], int)
        self.assertEqual(
            loaded["tasks"][0]["params"]["comment_prob"],
            {"random": [0.01, 0.05]})

    def test_sections_and_order(self):
        raw = {
            "version": 2,
            "name": "顺序",
            "resume": {"enabled": False, "max_attempts": 3},
            "rounds": 2,
            "tasks": [{"app": "kuaishou", "task": "walk-coin"}],
        }
        dumped = dump_plan_toml(raw, header=False)
        self.assertEqual(tomllib.loads(dumped), raw)
        self.assertLess(dumped.index("version = 2"), dumped.index("[resume]"))
        self.assertLess(dumped.index("[resume]"), dumped.index("[[tasks]]"))
        self.assertNotIn("[tasks.params]", dumped)

    def test_rejects_unsupported_values(self):
        with self.assertRaises(ValueError):
            dump_plan_toml({"version": 2, "value": object()})
        with self.assertRaises(ValueError):
            dump_plan_toml({"version": 2, "value": float("nan")})


if __name__ == "__main__":
    unittest.main()
