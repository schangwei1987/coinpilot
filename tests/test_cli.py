# -*- coding: utf-8 -*-
"""命令行参数映射测试：--list-tasks 与 --tasks 共用同一份映射。"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coinpilot.apps.base import AppProfile
from coinpilot.apps.kuaishou.cli import TASK_PARAM_CLI
from coinpilot.apps.registry import APP_PROFILES, get_app
from coinpilot.cli import (_option_map, build_parser, build_task_params,
                           format_task_list, main)
from coinpilot.runtime.state import StateStore, state_date
from coinpilot.apps.kuaishou.tasks.registry import TASK_SPECS
from coinpilot.apps.kuaishou.tasks.watch_ad_video import WatchAdVideoTask
from coinpilot.apps.kuaishou.tasks.watch_novel import WatchNovelTask
from coinpilot.tasks.registry import build_task
from coinpilot.tasks.spec import TaskSpec


class _FakeTask:
    def __init__(self, limit=1, engagement=0.5):
        self.limit = limit
        self.engagement = engagement


def _add_fake_cli_arguments(parser):
    parser.add_argument("--fake-limit", type=int, default=2)
    parser.add_argument("--fake-engagement", type=float, default=0.5)
    parser.add_argument("--fake-no-engagement", action="store_true")


FAKE_APP = AppProfile(
    key="fake",
    label="假应用",
    package="com.example.fake",
    tasks={"fake-task": TaskSpec("fake-task", "假任务", _FakeTask)},
    cli_arguments=_add_fake_cli_arguments,
    cli_task_params={"fake-task": {
        "limit": "fake_limit", "engagement": "fake_engagement"}},
    cli_interaction_params=("engagement",),
    cli_interaction_disable_dest="fake_no_engagement",
)


class TaskParamMapTest(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()
        self.args = self.parser.parse_args([])

    def build_task(self, key, params=None):
        return build_task(key, params, TASK_SPECS)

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
            self.build_task(key, values)

    def test_no_interact_zeroes_probabilities(self):
        args = self.parser.parse_args(["--no-interact"])
        params = build_task_params(args)
        for key in ("watch-video", "watch-ad-video"):
            for name in ("like_prob", "comment_prob", "favorite_prob"):
                self.assertEqual(params[key][name], 0.0)

    def test_novel_minutes_flag_maps_to_max_minutes(self):
        args = self.parser.parse_args(["--novel-minutes", "30"])
        task = self.build_task(
            "watch-novel", build_task_params(args)["watch-novel"])
        self.assertIsInstance(task, WatchNovelTask)
        self.assertEqual(task.max_minutes, 30)

    def test_ad_video_accepts_shared_sampling_flags(self):
        args = self.parser.parse_args(["--sample-interval", "3"])
        task = self.build_task(
            "watch-ad-video", build_task_params(args)["watch-ad-video"])
        self.assertIsInstance(task, WatchAdVideoTask)
        self.assertEqual(task.sample_interval, 3)

    def test_watch_ad_min_reward_flag(self):
        args = self.parser.parse_args(["--ad-min-reward-coins", "40"])
        self.assertEqual(
            build_task_params(args)["watch-ad"]["min_reward_coins"], 40)

    def test_format_lists_cli_option_and_config_only(self):
        text = format_task_list(self.parser)
        self.assertIn("--novel-minutes (max_minutes)", text)
        self.assertIn("--max-ads (max_rounds)", text)
        self.assertIn("仅配置: max_ad_failures", text)
        self.assertIn("仅配置: round_delay_min", text)

    def test_option_map_prefers_long_option(self):
        options = _option_map(self.parser)
        self.assertEqual(options["novel_minutes"], "--novel-minutes")
        self.assertEqual(options["max_ads"], "--max-ads")


class AppCliTest(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()

    def test_format_task_list_for_app(self):
        text = format_task_list(self.parser, get_app("kuaishou"))
        self.assertIn("应用：快手极速版", text)
        self.assertIn("--novel-minutes (max_minutes)", text)

    def test_build_task_params_for_app(self):
        args = self.parser.parse_args([])
        params = build_task_params(args, get_app("kuaishou"))
        self.assertEqual(set(params), set(TASK_SPECS))

    def test_cli_options_are_supplied_by_the_selected_app(self):
        parser = build_parser(FAKE_APP)
        args = parser.parse_args(["--fake-limit", "7"])

        self.assertEqual(
            build_task_params(args, FAKE_APP)["fake-task"],
            {"limit": 7, "engagement": 0.5})
        self.assertIn(
            "--fake-limit (limit)", format_task_list(parser, FAKE_APP))

        args = parser.parse_args(["--fake-no-engagement"])
        self.assertEqual(
            build_task_params(args, FAKE_APP)["fake-task"],
            {"limit": 2, "engagement": 0.0})

    def test_main_builds_parser_for_selected_app(self):
        out = io.StringIO()
        with mock.patch.dict(APP_PROFILES, {"fake": FAKE_APP}):
            with contextlib.redirect_stdout(out):
                code = main(["--app", "fake", "--list-tasks"])

        self.assertEqual(code, 0)
        self.assertIn("--fake-limit (limit)", out.getvalue())

    def test_parser_rejects_missing_mapped_cli_dest(self):
        profile = AppProfile(
            key="bad",
            label="错误映射",
            package="com.example.bad",
            tasks={"fake-task": TaskSpec("fake-task", "假任务", _FakeTask)},
            cli_arguments=_add_fake_cli_arguments,
            cli_task_params={"fake-task": {"limit": "missing_dest"}},
        )

        with self.assertRaisesRegex(ValueError, "missing_dest"):
            build_parser(profile)

    def test_profile_rejects_unknown_task_cli_parameter(self):
        with self.assertRaisesRegex(ValueError, "missing_parameter"):
            AppProfile(
                key="bad",
                label="错误映射",
                package="com.example.bad",
                tasks={"fake-task": TaskSpec(
                    "fake-task", "假任务", _FakeTask)},
                cli_arguments=_add_fake_cli_arguments,
                cli_task_params={
                    "fake-task": {"missing_parameter": "fake_limit"}},
            )

    def test_list_apps_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--list-apps"])
        self.assertEqual(code, 0)
        self.assertIn("kuaishou", out.getvalue())

    def test_device_apps_cli_prints_versions(self):
        fake_device = mock.Mock()
        fake_device.serial = "192.0.2.9:5555"
        fake_device.shell.side_effect = lambda command, timeout=None: (
            "    versionCode=12202\n    versionName=14.11.40.12202\n"
            "    lastUpdateTime=2026-12-25 08:19:42\n"
            if "com.kuaishou.nebula" in command else "")
        out = io.StringIO()
        with mock.patch("coinpilot.device.Device", return_value=fake_device):
            with contextlib.redirect_stdout(out):
                code = main(["--device-apps", "-s", "192.0.2.9:5555"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("14.11.40.12202 (12202)", text)
        self.assertIn("未安装", text)

    def test_device_apps_cli_reports_connect_failure(self):
        from coinpilot.device import DeviceError
        err = io.StringIO()
        with mock.patch("coinpilot.device.Device",
                        side_effect=DeviceError("不在 adb 列表")):
            with contextlib.redirect_stderr(err):
                code = main(["--device-apps", "-s", "192.0.2.9:5555"])
        self.assertEqual(code, 2)
        self.assertIn("设备连接失败", err.getvalue())

    def test_list_tasks_cli_for_app(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--list-tasks", "--app", "kuaishou"])
        self.assertEqual(code, 0)
        self.assertIn("应用：快手极速版", out.getvalue())

    def test_list_tasks_cli_lists_all_apps_by_default(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--list-tasks"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("应用：快手极速版（kuaishou）", text)
        self.assertIn("应用：河马剧场（hema）", text)
        self.assertIn("daily-signin", text)
        self.assertIn("watch-drama", text)

    def test_list_tasks_cli_for_hema(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--list-tasks", "--app", "hema"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("应用：河马剧场（hema）", text)
        self.assertIn("--hema-watch-min (min_watch_seconds)", text)
        self.assertNotIn("watch-video", text)

    def test_default_parser_includes_hema_options(self):
        parser = build_parser()
        options = _option_map(parser)
        self.assertIn("hema_watch_min", options)
        self.assertIn("novel_minutes", options)

        args = parser.parse_args(["--hema-watch-min", "12"])
        params = build_task_params(args, get_app("hema"))["watch-drama"]
        self.assertEqual(params["min_watch_seconds"], 12)

    def test_help_includes_hema_options_by_default(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        text = out.getvalue()
        self.assertIn("--hema-watch-min", text)
        self.assertIn("--novel-minutes", text)
        self.assertIn("河马剧场", text)

    def test_unknown_app_cli(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--list-tasks", "--app", "nope"])
        self.assertEqual(code, 2)
        self.assertIn("未知应用", err.getvalue())

    def test_app_cannot_be_used_with_config(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--config", "configs/daily.toml",
                         "--app", "kuaishou"])
        self.assertEqual(code, 2)
        self.assertIn("--app 只能与 --tasks", err.getvalue())


class ResumeCliTest(unittest.TestCase):
    def _plan_file(self, root):
        plan_path = Path(root) / "plan.toml"
        state_dir = Path(root) / "state"
        plan_path.write_text(
            "version = 2\n"
            "name = \"测试\"\n"
            "state_key = \"test\"\n"
            "[resume]\n"
            f"state_dir = \"{state_dir.as_posix()}\"\n"
            "[[tasks]]\n"
            "id = \"one\"\n"
            "task = \"claim-chest\"\n",
            encoding="utf-8")
        return plan_path, state_dir

    def test_status_prints_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path, state_dir = self._plan_file(tmp)
            store = StateStore(state_dir, device="dev", plan_key="test",
                               date=state_date())
            store.save({
                "schema": 1,
                "device": "dev",
                "date": state_date(),
                "rounds": {"1": {"status": "running", "items": {
                    "one": {"status": "done", "attempts": 1,
                            "duration_s": 12.0},
                }}},
            })
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--config", str(plan_path), "--status",
                             "-s", "dev"])
            self.assertEqual(code, 0)
            text = out.getvalue()
            self.assertIn("one", text)
            self.assertIn("done", text)

    def test_status_without_config(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--status"])
        self.assertEqual(code, 2)
        self.assertIn("--status 需要与 --config", err.getvalue())

    def test_fresh_without_config(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--fresh"])
        self.assertEqual(code, 2)
        self.assertIn("--fresh 需要与 --config", err.getvalue())

    def test_status_and_fresh_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path, _ = self._plan_file(tmp)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = main(["--config", str(plan_path), "--status", "--fresh"])
            self.assertEqual(code, 2)
            self.assertIn("不能同时使用", err.getvalue())

    def test_status_no_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan_path, _ = self._plan_file(tmp)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--config", str(plan_path), "--status"])
            self.assertEqual(code, 0)
            self.assertIn("没有找到", out.getvalue())


class FleetCliTest(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()

    def test_fleet_flags_parse(self):
        args = self.parser.parse_args(
            ["--config", "x.toml", "--devices", "a,b"])
        self.assertEqual(args.devices, "a,b")

        args = self.parser.parse_args(
            ["--config", "x.toml", "--all-devices", "--no-sync-start"])
        self.assertTrue(args.all_devices)
        self.assertFalse(args.sync_start)

        args = self.parser.parse_args(
            ["--config", "x.toml", "--start-at", "123.5",
             "--only-apps", "kuaishou"])
        self.assertEqual(args.start_at, 123.5)
        self.assertEqual(args.only_apps, "kuaishou")

    def test_fleet_dispatch(self):
        with mock.patch("coinpilot.fleet.run_fleet", return_value=7) as run:
            code = main(["--config", "x.toml", "--devices", "a"])
        self.assertEqual(code, 7)
        run.assert_called_once()

    def test_only_apps_requires_config(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--only-apps", "kuaishou"])
        self.assertEqual(code, 2)
        self.assertIn("--only-apps 需要与 --config", err.getvalue())


if __name__ == "__main__":
    unittest.main()
