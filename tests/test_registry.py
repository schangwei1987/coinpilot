# -*- coding: utf-8 -*-
"""任务注册表测试：键解析、参数白名单与构造。"""
import unittest

from coinpilot.tasks.claim_chest import ClaimChestTask
from coinpilot.tasks.checkin_phone import CheckinPhoneTask
from coinpilot.tasks.registry import (TASK_SPECS, TaskRegistryError, build_task,
                                   parse_task_list, resolve_task_key)
from coinpilot.tasks.watch_ad import WatchAdTask
from coinpilot.tasks.watch_hot_drama import WatchHotDramaTask
from coinpilot.tasks.watch_novel import WatchNovelTask
from coinpilot.tasks.watch_short_drama import WatchShortDramaTask
from coinpilot.tasks.watch_video import WatchVideoTask


class RegistryTest(unittest.TestCase):
    def test_all_keys_registered(self):
        self.assertEqual(
            list(TASK_SPECS),
            ["watch-video", "watch-ad", "watch-ad-video",
             "watch-continuous-ad", "watch-short-drama", "watch-hot-drama",
             "checkin-phone", "watch-novel", "claim-chest"])

    def test_parse_default_is_all(self):
        self.assertEqual(parse_task_list(None), list(TASK_SPECS))
        self.assertEqual(parse_task_list(""), list(TASK_SPECS))
        self.assertEqual(parse_task_list("all"), list(TASK_SPECS))

    def test_parse_aliases_and_order(self):
        self.assertEqual(
            parse_task_list("看视频, watch_ad，chest"),
            ["watch-video", "watch-ad", "claim-chest"])
        self.assertEqual(parse_task_list("video,video,ad"),
                         ["watch-video", "watch-ad"])

    def test_unknown_task_raises(self):
        with self.assertRaisesRegex(TaskRegistryError, "未知任务"):
            parse_task_list("watch-video,nope")

    def test_resolve_task_key(self):
        self.assertEqual(resolve_task_key("Watch_Video"), "watch-video")
        self.assertEqual(resolve_task_key("领取宝箱"), "claim-chest")
        self.assertIsNone(resolve_task_key("nope"))
        self.assertIsNone(resolve_task_key(""))

    def test_param_names_from_signature(self):
        names = TASK_SPECS["watch-video"].param_names()
        self.assertIn("max_videos", names)
        self.assertIn("like_prob", names)
        self.assertNotIn("self", names)
        self.assertEqual(TASK_SPECS["claim-chest"].param_names(), ())

    def test_build_task_passes_params(self):
        task = build_task("watch-video", {"max_videos": 3, "like_prob": 0.0})
        self.assertIsInstance(task, WatchVideoTask)
        self.assertEqual(task.max_videos, 3)
        self.assertEqual(task.like_prob, 0.0)

        ad = build_task("watch-ad", {"max_rounds": 2})
        self.assertIsInstance(ad, WatchAdTask)
        self.assertEqual(ad.max_rounds, 2)

        drama = build_task("watch-short-drama", {"max_minutes": 30})
        self.assertIsInstance(drama, WatchShortDramaTask)
        self.assertEqual(drama.max_minutes, 30)

        hot = build_task("watch-hot-drama", {"max_points": 1})
        self.assertIsInstance(hot, WatchHotDramaTask)
        self.assertEqual(hot.max_points, 1)

        chest = build_task("claim-chest")
        self.assertIsInstance(chest, ClaimChestTask)

        checkin = build_task("checkin-phone", {"max_rounds": 2})
        self.assertIsInstance(checkin, CheckinPhoneTask)
        self.assertEqual(checkin.max_rounds, 2)

        novel = build_task("watch-novel", {"max_pages": 3})
        self.assertIsInstance(novel, WatchNovelTask)
        self.assertEqual(novel.max_pages, 3)

    def test_build_task_rejects_unknown_param(self):
        with self.assertRaisesRegex(TaskRegistryError, "不支持参数"):
            build_task("watch-video", {"max_video": 3})

    def test_build_task_rejects_unknown_key(self):
        with self.assertRaisesRegex(TaskRegistryError, "未知任务"):
            build_task("nope")


if __name__ == "__main__":
    unittest.main()
