# -*- coding: utf-8 -*-
"""多设备 supervisor / worker 配置测试（不需要真实设备）。"""
import contextlib
import io
import json
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from coinpilot import fleet, worker
from coinpilot.fleet import (FleetDevice, FleetError, _resolve_delay,
                             build_worker_cmd, load_devices, preconnect,
                             resolve_devices, run_fleet)
from coinpilot.runtime.state import safe_name


def make_args(**overrides):
    data = dict(
        config=None, status=False, dry_run=False, list_tasks=False,
        list_apps=False, only_apps=None, start_lead=15.0, serial=None,
        fleet=None, devices=None, all_devices=False, sync_start=None,
        require_all=False, fresh=False, verbose=False, log_level=None,
        log_dir=None,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


def write_devices(root, text):
    path = Path(root) / "devices.toml"
    path.write_text(text, encoding="utf-8")
    return path


class LoadDevicesTest(unittest.TestCase):
    def test_valid_device_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_devices(tmp, """
version = 1
name = "测试"
[[devices]]
serial = "192.168.1.10:5555"
name = "phone-a"
apps = ["ks"]
start_delay = "random(0, 0)"
[[devices]]
serial = "usb-1"
enabled = false
""")
            devices = load_devices(path)
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0].serial, "192.168.1.10:5555")
        self.assertEqual(devices[0].name, "phone-a")
        self.assertEqual(devices[0].apps, ("kuaishou",))
        self.assertTrue(devices[0].enabled)
        self.assertFalse(devices[1].enabled)

    def test_invalid_lists(self):
        cases = [
            ("version = 2\n[[devices]]\nserial = \"a\"\n", "版本"),
            ("foo = 1\n[[devices]]\nserial = \"a\"\n", "未知键"),
            ("[[devices]]\nserial = \"a\"\noops = 1\n", "未知键"),
            ("[[devices]]\nserial = \"a\"\n"
             "[[devices]]\nserial = \"a\"\n", "重复"),
            ("[[devices]]\nserial = \"a\"\napps = [\"nope\"]\n",
             "未知应用"),
            ("[[devices]]\nserial = \"a\"\nstart_delay = \"abc\"\n",
             "必须解析为数字"),
            ("[[devices]]\nserial = \"a\"\nenabled = \"yes\"\n",
             "true/false"),
            ("[[devices]]\nserial = \"\"\n", "serial"),
        ]
        for text, pattern in cases:
            with tempfile.TemporaryDirectory() as tmp:
                path = write_devices(tmp, text)
                with self.assertRaisesRegex(FleetError, pattern):
                    load_devices(path)


class ResolveDevicesTest(unittest.TestCase):
    def test_devices_list_deduplicates(self):
        devices = resolve_devices(make_args(
            devices="a:5555, b:5555, a:5555"))
        self.assertEqual([d.serial for d in devices], ["a:5555", "b:5555"])

    def test_all_devices(self):
        with mock.patch.object(fleet, "_adb_states",
                               return_value={"x": "device", "y": "device"}):
            devices = resolve_devices(make_args(all_devices=True))
        self.assertEqual([d.serial for d in devices], ["x", "y"])

    def test_sources_are_exclusive(self):
        with self.assertRaisesRegex(FleetError, "只能选一个"):
            resolve_devices(make_args(fleet="a.toml", devices="x"))


class DelayTest(unittest.TestCase):
    def test_delay_values(self):
        self.assertEqual(_resolve_delay(5), 5.0)
        self.assertEqual(_resolve_delay("random(0, 0)"), 0.0)
        self.assertEqual(_resolve_delay(-3), 0.0)
        self.assertEqual(_resolve_delay("abc"), 0.0)


class PreconnectTest(unittest.TestCase):
    class Clock:
        def __init__(self):
            self.value = 0.0

        def __call__(self):
            self.value += 1
            return self.value

    def test_wireless_connects_then_ready(self):
        calls = []
        states = iter([{}, {"dev:5555": "device"}])
        self.assertTrue(preconnect(
            "dev:5555", retries=1, timeout=5.0,
            states_fn=lambda: next(states),
            connect_fn=lambda serial: calls.append(serial),
            sleep=lambda _: None, clock=self.Clock()))
        self.assertEqual(calls, ["dev:5555"])

    def test_usb_missing_fails(self):
        self.assertFalse(preconnect(
            "usb-1", timeout=0, states_fn=lambda: {}, sleep=lambda _: None))

    def test_wireless_retries(self):
        calls = []
        self.assertFalse(preconnect(
            "dev:5555", retries=2, timeout=0, interval=0,
            states_fn=lambda: {},
            connect_fn=lambda serial: calls.append(serial),
            sleep=lambda _: None, clock=self.Clock()))
        self.assertEqual(calls, ["dev:5555", "dev:5555"])


class WorkerCommandTest(unittest.TestCase):
    def test_command_contains_device_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = make_args(config="configs/daily.toml", fresh=True,
                             verbose=True, log_level="INFO")
            device = FleetDevice(serial="dev:5555", apps=("kuaishou",))
            cmd = build_worker_cmd(device, args, Path(tmp), 123.0)
        self.assertIn("-m", cmd)
        self.assertIn("coinpilot.worker", cmd)
        self.assertIn("dev:5555", cmd)
        self.assertIn("--only-apps", cmd)
        self.assertIn("kuaishou", cmd)
        self.assertIn("--start-at", cmd)
        self.assertIn("123.000", cmd)
        self.assertIn("--fresh", cmd)
        self.assertIn("--verbose", cmd)
        self.assertIn("--log-level", cmd)


class FleetRunTest(unittest.TestCase):
    class FakeProc:
        def __init__(self, *args, **kwargs):
            self.returncode = 0
            self.terminated = False
            self.killed = False

        def poll(self):
            return self.returncode

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

    def tearDown(self):
        logging.getLogger().handlers.clear()

    def _config(self, root):
        path = Path(root) / "daily.toml"
        path.write_text(
            "version = 2\n"
            "[[tasks]]\n"
            "id = \"one\"\n"
            "task = \"claim-chest\"\n",
            encoding="utf-8")
        return path

    def test_missing_config_returns_2(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = run_fleet(make_args(devices="dev:5555"))
        self.assertEqual(code, 2)
        self.assertIn("--config", err.getvalue())

    def test_offline_require_all_returns_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = self._config(tmp)
            with mock.patch.object(fleet, "preconnect", return_value=False):
                code = run_fleet(make_args(
                    config=str(config), devices="dev:5555",
                    require_all=True, log_dir=str(Path(tmp) / "logs")))
        self.assertEqual(code, 2)

    def test_successful_run_writes_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = self._config(tmp)
            log_dir = Path(tmp) / "logs"
            args = make_args(config=str(config), devices="dev:5555",
                             log_dir=str(log_dir), sync_start=False,
                             start_lead=0)
            with mock.patch.object(fleet, "preconnect", return_value=True), \
                    mock.patch.object(fleet.subprocess, "Popen",
                                      side_effect=self.FakeProc):
                code = run_fleet(args)
            self.assertEqual(code, 0)

            fleet_dirs = list(log_dir.glob("fleet-*"))
            self.assertEqual(len(fleet_dirs), 1)
            summary = json.loads(
                (fleet_dirs[0] / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["devices"][0]["status"], "ok")
            self.assertEqual(summary["devices"][0]["exit_code"], 0)
            self.assertTrue(
                (fleet_dirs[0] / safe_name("dev:5555") / "console.log").exists())
            self.assertTrue((fleet_dirs[0] / "supervisor.log").exists())


class WorkerParserTest(unittest.TestCase):
    def test_worker_parser(self):
        args = worker.build_parser().parse_args([
            "--serial", "dev:5555", "--config", "daily.toml",
            "--log-dir", "logs/dev", "--only-apps", "kuaishou",
            "--start-at", "123.5", "--fresh", "--verbose",
        ])
        self.assertEqual(args.serial, "dev:5555")
        self.assertEqual(args.config, "daily.toml")
        self.assertEqual(args.log_dir, "logs/dev")
        self.assertEqual(args.only_apps, "kuaishou")
        self.assertEqual(args.start_at, 123.5)
        self.assertTrue(args.fresh)
        self.assertTrue(args.verbose)


if __name__ == "__main__":
    unittest.main()
