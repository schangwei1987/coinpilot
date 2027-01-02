# -*- coding: utf-8 -*-
"""任务注册表测试：键解析、参数白名单与构造。"""
import unittest

from coinpilot.apps.kuaishou.tasks.claim_chest import ClaimChestTask
from coinpilot.apps.kuaishou.tasks.checkin_phone import CheckinPhoneTask
from coinpilot.apps.kuaishou.tasks.continuous_signin import ContinuousSigninTask
from coinpilot.apps.kuaishou.tasks.gold_challenge import GoldChallengeTask
from coinpilot.apps.kuaishou.tasks.meal_subsidy import MealSubsidyTask
from coinpilot.apps.kuaishou.tasks.open_app_8s import OpenApp8sTask
from coinpilot.apps.kuaishou.tasks.open_xifan import OpenXifanTask
from coinpilot.apps.kuaishou.tasks.registry import TASK_SPECS
from coinpilot.apps.kuaishou.tasks.search_coin import SearchCoinTask
from coinpilot.apps.kuaishou.tasks.walk_coin import WalkCoinTask
from coinpilot.apps.kuaishou.tasks.watch_ad import WatchAdTask
from coinpilot.apps.kuaishou.tasks.watch_hot_drama import WatchHotDramaTask
from coinpilot.apps.kuaishou.tasks.watch_live_90s import WatchLive90sTask
from coinpilot.apps.kuaishou.tasks.watch_novel import WatchNovelTask
from coinpilot.apps.kuaishou.tasks.watch_short_drama import WatchShortDramaTask
from coinpilot.apps.kuaishou.tasks.watch_video import WatchVideoTask
from coinpilot.tasks.registry import (build_task, parse_task_list,
                                      resolve_task_key)
from coinpilot.tasks.spec import TaskRegistryError


class RegistryTest(unittest.TestCase):
    def build_task(self, key, params=None):
        return build_task(key, params, TASK_SPECS)

    def parse_tasks(self, value):
        return parse_task_list(value, TASK_SPECS)

    def resolve_key(self, name):
        return resolve_task_key(name, TASK_SPECS)

    def test_all_keys_registered(self):
        # 任务集合的「防误删」由 docs/standards/TASK_STANDARD.md §7 清单守卫
        # （tests/test_task_catalog.py::TaskStandardDocTest）；
        # 这里只校验注册表自身的形状与别名解析。
        keys = list(TASK_SPECS)
        self.assertEqual(len(keys), len(set(keys)))
        for key, spec in TASK_SPECS.items():
            self.assertEqual(spec.key, key)
            self.assertRegex(key, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
            self.assertTrue(spec.label.strip())
            for alias in spec.aliases:
                self.assertEqual(
                    self.resolve_key(alias), key,
                    f"{key} 的别名 {alias!r} 解析到了其它任务")

    def test_parse_default_is_all(self):
        self.assertEqual(self.parse_tasks(None), list(TASK_SPECS))
        self.assertEqual(self.parse_tasks(""), list(TASK_SPECS))
        self.assertEqual(self.parse_tasks("all"), list(TASK_SPECS))

    def test_parse_aliases_and_order(self):
        self.assertEqual(
            self.parse_tasks("看视频, watch_ad，chest"),
            ["watch-video", "watch-ad", "claim-chest"])
        self.assertEqual(self.parse_tasks("video,video,ad"),
                         ["watch-video", "watch-ad"])

    def test_unknown_task_raises(self):
        with self.assertRaisesRegex(TaskRegistryError, "未知任务"):
            self.parse_tasks("watch-video,nope")

    def test_resolve_task_key(self):
        self.assertEqual(self.resolve_key("Watch_Video"), "watch-video")
        self.assertEqual(self.resolve_key("领取宝箱"), "claim-chest")
        self.assertIsNone(self.resolve_key("nope"))
        self.assertIsNone(self.resolve_key(""))

    def test_param_names_from_signature(self):
        names = TASK_SPECS["watch-video"].param_names()
        self.assertIn("max_videos", names)
        self.assertIn("like_prob", names)
        self.assertNotIn("self", names)
        self.assertEqual(TASK_SPECS["claim-chest"].param_names(), ())

    def test_build_task_passes_params(self):
        task = self.build_task("watch-video", {"max_videos": 3, "like_prob": 0.0})
        self.assertIsInstance(task, WatchVideoTask)
        self.assertEqual(task.max_videos, 3)
        self.assertEqual(task.like_prob, 0.0)

        ad = self.build_task("watch-ad", {"max_rounds": 2})
        self.assertIsInstance(ad, WatchAdTask)
        self.assertEqual(ad.max_rounds, 2)

        drama = self.build_task("watch-short-drama", {"max_minutes": 30})
        self.assertIsInstance(drama, WatchShortDramaTask)
        self.assertEqual(drama.max_minutes, 30)

        hot = self.build_task("watch-hot-drama", {"max_points": 1})
        self.assertIsInstance(hot, WatchHotDramaTask)
        self.assertEqual(hot.max_points, 1)

        live90 = self.build_task("watch-live-90s", {"max_rounds": 2})
        self.assertIsInstance(live90, WatchLive90sTask)
        self.assertEqual(live90.max_rounds, 2)
        self.assertEqual(self.resolve_key("\u770b\u76f4\u64ad90\u79d2"),
                         "watch-live-90s")

        chest = self.build_task("claim-chest")
        self.assertIsInstance(chest, ClaimChestTask)

        checkin = self.build_task("checkin-phone", {"max_rounds": 2})
        self.assertIsInstance(checkin, CheckinPhoneTask)
        self.assertEqual(checkin.max_rounds, 2)

        novel = self.build_task("watch-novel", {"max_pages": 3})
        self.assertIsInstance(novel, WatchNovelTask)
        self.assertEqual(novel.max_pages, 3)

        search = self.build_task("search-coin", {"max_rounds": 1})
        self.assertIsInstance(search, SearchCoinTask)
        self.assertEqual(search.max_rounds, 1)
        self.assertEqual(self.resolve_key("搜索赚金币"), "search-coin")

        challenge = self.build_task("gold-challenge")
        self.assertIsInstance(challenge, GoldChallengeTask)
        self.assertEqual(self.parse_tasks(
            "\u91d1\u5e01\u5927\u6311\u6218\u62a5\u540d,"
            "gold-challenge-daily-open"),
            ["gold-challenge"])

        meal = self.build_task("meal-subsidy", {"max_rounds": 2})
        self.assertIsInstance(meal, MealSubsidyTask)
        self.assertEqual(meal.max_rounds, 2)
        self.assertEqual(self.resolve_key("\u5230\u996d\u70b9\u9886\u996d\u8865"), "meal-subsidy")
        self.assertEqual(self.resolve_key("\u5230\u996d\u5e97\u9886\u996d\u8865"), "meal-subsidy")

        walk = self.build_task("walk-coin", {"max_rounds": 2})
        self.assertIsInstance(walk, WalkCoinTask)
        self.assertEqual(walk.max_rounds, 2)
        self.assertEqual(self.resolve_key("\u8d70\u8def\u8d5a\u91d1\u5e01"), "walk-coin")
        self.assertEqual(self.resolve_key("\u8d70\u8def"), "walk-coin")

        signin = self.build_task("continuous-signin", {"max_attempts": 1})
        self.assertIsInstance(signin, ContinuousSigninTask)
        self.assertEqual(signin.max_attempts, 1)
        self.assertEqual(self.resolve_key("\u8fde\u7eed\u7b7e\u5230"), "continuous-signin")

        xifan = self.build_task("open-xifan", {"fallback_seconds": 45})
        self.assertIsInstance(xifan, OpenXifanTask)
        self.assertEqual(xifan.fallback_seconds, 45)
        self.assertEqual(self.resolve_key("\u559c\u756a"), "open-xifan")
        self.assertEqual(self.resolve_key("\u6253\u5f00\u559c\u756a\u770b\u52671\u5206\u949f"),
                         "open-xifan")

        open_app = self.build_task("open-app-8s", {"stay_seconds_min": 8})
        self.assertIsInstance(open_app, OpenApp8sTask)
        self.assertEqual(open_app.stay_seconds_min, 8)
        self.assertEqual(
            self.resolve_key("\u6253\u5f00xx8\u79d2\u5fc5\u5f97\u91d1\u5e01"),
            "open-app-8s")

    def test_build_task_rejects_unknown_param(self):
        with self.assertRaisesRegex(TaskRegistryError, "不支持参数"):
            self.build_task("watch-video", {"max_video": 3})

    def test_build_task_rejects_unknown_key(self):
        with self.assertRaisesRegex(TaskRegistryError, "未知任务"):
            self.build_task("nope")


if __name__ == "__main__":
    unittest.main()
