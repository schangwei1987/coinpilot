# -*- coding: utf-8 -*-
"""命令行参数映射测试：--list-tasks 与 --tasks 共用同一份映射。"""
import unittest

from coinpilot.cli import (TASK_PARAM_CLI, _option_map, build_parser,
                        build_task_params, format_task_list)
from coinpilot.tasks.registry import TASK_SPECS, build_task
from coinpilot.tasks.watch_ad_video import WatchAdVideoTask
from coinpilot.tasks.watch_novel import WatchNovelTask


class TaskParamMapTest(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()
        self.args = self.parser.parse_args([])

    def test_every_task_has_mapping(self):
        self.assertEqual(set(TASK_PARAM_CLI), set(TASK_SPECS))

    def test_mapping_params_exist_on_task(self):
        for key, mapping in TASK_PARAM_CLI.items():
            allowed = set(TASK_SPECS[key].param_names())
            unknown = set(mapping) - allowed
            self.assertFalse(unknown, f"{key} 映射了不存在的参数: {unknown}")

    def test_mapping_dests_are_real_options(self):
        dests = {action.dest for action in self.parser._actions}
        for key, mapping in TASK_PARAM_CLI.items():
            for name, dest in mapping.items():
                self.assertIn(dest, dests,
                              f"{key}.{name} 指向未知 argparse dest: {dest}")

    def test_build_task_params_matches_arguments(self):
        params = build_task_params(self.args)
        self.assertEqual(set(params), set(TASK_SPECS))
        for key, mapping in TASK_PARAM_CLI.items():
            for name, dest in mapping.items():
                self.assertEqual(params[key][name], getattr(self.args, dest))

    def test_build_task_params_constructs_every_task(self):
        for key, values in build_task_params(self.args).items():
            build_task(key, values)

    def test_no_interact_zeroes_probabilities(self):
        args = self.parser.parse_args(["--no-interact"])
        params = build_task_params(args)
        for key in ("watch-video", "watch-ad-video"):
            for name in ("like_prob", "comment_prob", "favorite_prob"):
                self.assertEqual(params[key][name], 0.0)

    def test_novel_minutes_flag_maps_to_max_minutes(self):
        args = self.parser.parse_args(["--novel-minutes", "30"])
        task = build_task("watch-novel", build_task_params(args)["watch-novel"])
        self.assertIsInstance(task, WatchNovelTask)
        self.assertEqual(task.max_minutes, 30)

    def test_ad_video_accepts_shared_sampling_flags(self):
        args = self.parser.parse_args(["--sample-interval", "3"])
        task = build_task("watch-ad-video",
                          build_task_params(args)["watch-ad-video"])
        self.assertIsInstance(task, WatchAdVideoTask)
        self.assertEqual(task.sample_interval, 3)

    def test_format_lists_cli_option_and_config_only(self):
        text = format_task_list(self.parser)
        self.assertIn("--novel-minutes (max_minutes)", text)
        self.assertIn("--max-ads (max_rounds)", text)
        self.assertIn("仅配置: no_progress_pages", text)
        self.assertIn("仅配置: round_delay_min", text)

    def test_option_map_prefers_long_option(self):
        options = _option_map(self.parser)
        self.assertEqual(options["novel_minutes"], "--novel-minutes")
        self.assertEqual(options["max_ads"], "--max-ads")


if __name__ == "__main__":
    unittest.main()
