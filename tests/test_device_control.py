# -*- coding: utf-8 -*-
"""设备控制动作、自动重连监督器和控制面接口测试。"""
import re
import threading
import time
import unittest

from coinpilot.agent.device_control import DeviceController
from coinpilot.agent.device_link import DeviceLinkSupervisor
from coinpilot.apps.inventory import supported_apps
from coinpilot.contracts import agent as proto


class FakeShellBackend:
    """按命令前缀返回预设输出，并记录所有命令。"""

    def __init__(self):
        self.states = {}
        self.identities = {}
        self.commands = []
        self.outputs = []
        self.fail = False
        self.connect_fails = False
        self.volume = 9
        self.volume_max = 15
        self.media_session_supported = True

    def list_devices(self):
        return dict(self.states)

    def connect(self, address, timeout=10.0):
        self.commands.append(("connect", address))
        if self.connect_fails:
            return "failed to connect to " + address
        self.states[address] = "device"
        return "connected"

    def disconnect(self, address):
        self.commands.append(("disconnect", address))

    def reconnect(self, mode="offline"):
        self.commands.append(("reconnect", mode))
        return "reconnecting"

    def read_identity(self, serial):
        return self.identities.get(serial)

    def shell(self, serial, command, timeout=None):
        key = command if isinstance(command, str) else " ".join(command)
        self.commands.append((serial, key))
        if self.fail:
            raise RuntimeError("adb 失败")
        if "volume" in key:
            if key.startswith("cmd media_session") and not self.media_session_supported:
                # Android 10 真机行为：命令不存在但不抛异常。
                return "No shell command implementation."
            match = re.search(r"--set (\d+)", key)
            if match:
                self.volume = max(0, min(self.volume_max, int(match.group(1))))
                return ""
            if "--get" in key:
                return f"volume is {self.volume} in range [0..{self.volume_max}]"
        for needle, value in self.outputs:
            if needle in key:
                return value
        return ""


class DeviceControlTest(unittest.TestCase):
    def make(self):
        backend = FakeShellBackend()
        backend.outputs = [
            ("dumpsys power", "mWakefulness=Awake"),
            ("dumpsys window", "mCurrentFocus=Window{1 u0 com.app/.Main}"),
            ("dumpsys battery", "level: 77\nstatus: 2"),
            ("screen_brightness_mode", "1"),
            ("screen_brightness", "128"),
            ("--get", "volume is 9 in range [0..15]"),
            ("stay_on_while_plugged_in", "7"),
        ]
        return backend, DeviceController(backend, sleep=lambda _s: None)

    def test_status_reports_state(self):
        backend, controller = self.make()
        state = controller.status("192.0.2.10:5555")
        self.assertTrue(state["screen_on"])
        self.assertFalse(state["locked"])
        self.assertEqual(state["battery"], 77)
        self.assertTrue(state["charging"])
        self.assertEqual(state["brightness"], 128)
        self.assertEqual(state["brightness_percent"], 50)
        self.assertEqual(state["volume_percent"], 60)
        self.assertFalse(state["muted"])
        self.assertTrue(state["stay_awake"])

    def test_dim_saves_and_restores_brightness(self):
        backend, controller = self.make()
        # 手动亮度：恢复时应写回原亮度值而不是切回自动。
        backend.outputs = [
            (needle, "0" if needle == "screen_brightness_mode" else value)
            for needle, value in backend.outputs
        ]
        result = controller.control("dev", "dim")
        self.assertTrue(result["ok"])
        self.assertIn(("dev", "settings put system screen_brightness 0"),
                      backend.commands)
        backend.outputs = [("screen_brightness", "0")] + backend.outputs[1:]
        controller.control("dev", "restore_brightness")
        self.assertIn(
            ("dev", "settings put system screen_brightness 128"),
            backend.commands)

    def test_mute_saves_and_restores_volume(self):
        backend, controller = self.make()
        result = controller.control("dev", "mute")
        self.assertTrue(result["ok"], result)
        self.assertEqual(backend.volume, 0)
        result = controller.control("dev", "unmute")
        self.assertTrue(result["ok"], result)
        self.assertEqual(backend.volume, 9)

    def test_volume_falls_back_when_media_session_is_missing(self):
        # Android 10（43.250 实测）：cmd media_session 返回无实现，
        # 必须回退到 media volume 并回读确认。
        backend, controller = self.make()
        backend.media_session_supported = False
        result = controller.control("dev", "mute")
        self.assertTrue(result["ok"], result)
        self.assertEqual(backend.volume, 0)
        self.assertTrue(any(
            cmd.startswith("media volume") for _s, cmd in backend.commands))

    def test_volume_failure_when_no_command_works(self):
        backend, controller = self.make()
        backend.media_session_supported = False
        original = backend.shell

        def broken(serial, command, timeout=None):
            key = command if isinstance(command, str) else " ".join(command)
            if "volume" in key and "--set" in key:
                backend.commands.append((serial, key))
                return ""
            return original(serial, command, timeout=timeout)

        backend.shell = broken
        result = controller.control("dev", "mute")
        self.assertFalse(result["ok"])
        self.assertIn("音量", result["message"])

    def test_wake_and_screen_off_send_keyevents(self):
        backend, controller = self.make()
        backend.outputs = [("dumpsys power", "mWakefulness=Asleep")] + \
            backend.outputs[1:]
        controller.control("dev", "wake")
        self.assertIn(("dev", "input keyevent KEYCODE_WAKEUP"),
                      backend.commands)
        controller.control("dev", "screen_off")
        self.assertIn(("dev", "input keyevent KEYCODE_SLEEP"),
                      backend.commands)

    def test_unknown_action_is_rejected(self):
        backend, controller = self.make()
        result = controller.control("dev", "shell_anything")
        self.assertFalse(result["ok"])
        self.assertIn("不支持", result["message"])
        self.assertFalse(any("shell_anything" in cmd
                             for _s, cmd in backend.commands))

    def test_shell_failure_is_reported_not_raised(self):
        backend, controller = self.make()
        backend.fail = True
        result = controller.control("dev", "dim")
        self.assertFalse(result["ok"])
        self.assertIn("adb 失败", result["message"])

    def test_apps_reads_supported_packages_only(self):
        # 应用清单只取注册表：新增应用不需要改这条断言。
        backend, controller = self.make()
        versions = {
            "com.kuaishou.nebula": ("12202", "14.11.40.12202"),
            "com.dz.hmjc": ("11031800", "3.18.0"),
        }
        packages = [app["package"] for app in supported_apps()]
        backend.outputs = [
            (f"dumpsys package {package}",
             "    versionCode=%s minSdk=21 targetSdk=30\n"
             "    versionName=%s\n"
             "    lastUpdateTime=2026-12-31 11:58:24\n"
             % versions.get(package, ("1", "1.0.0")))
            for package in packages
        ]
        result = controller.control("dev", "apps")
        self.assertTrue(result["ok"], result)
        # 只读动作不附带设备状态，避免额外 dumpsys。
        self.assertNotIn("state", result)
        apps = {app["key"]: app for app in result["apps"]}
        self.assertEqual(apps["kuaishou"]["version_name"], "14.11.40.12202")
        self.assertEqual(apps["kuaishou"]["version_code"], 12202)
        self.assertEqual(apps["hema"]["version_name"], "3.18.0")
        self.assertTrue(all(app["installed"] for app in result["apps"]))
        package_cmds = [cmd for _s, cmd in backend.commands
                        if "dumpsys package" in cmd]
        self.assertEqual(len(package_cmds), len(packages))
        self.assertFalse(any("dumpsys power" in cmd
                             for _s, cmd in backend.commands))

    def test_apps_reports_missing_package(self):
        backend, controller = self.make()
        backend.outputs = [
            ("dumpsys package com.kuaishou.nebula", ""),
            ("dumpsys package com.dz.hmjc", ""),
        ]
        result = controller.control("dev", "apps")
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(not app["installed"] for app in result["apps"]))


class DeviceLinkSupervisorTest(unittest.TestCase):
    def make(self):
        backend = FakeShellBackend()
        config = type("Config", (), {"connect_timeout": 1.0})()
        client = type("Client", (), {
            "device_addresses": lambda self: list(backend.states),
            "_last_inventory": 0.0,
        })()
        # 每次读时钟前进 0.5 秒，让等待循环能在有限次数内结束。
        ticks = iter(range(0, 100000))
        supervisor = DeviceLinkSupervisor(
            client, backend, config,
            clock=lambda: next(ticks) * 0.5, wall=lambda: 1000.0,
            sleep=lambda _s: None)
        return backend, client, supervisor

    def test_wireless_reconnect_disconnects_first_and_checks_identity(self):
        backend, client, supervisor = self.make()
        backend.states = {"192.0.2.10:5555": "device"}
        backend.identities = {"192.0.2.10:5555": "serial:AAA"}
        supervisor.note_online("192.0.2.10:5555", "serial:AAA")
        backend.states = {"192.0.2.10:5555": "offline"}
        result = supervisor.reconnect_now("192.0.2.10:5555")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["identity"], "serial:AAA")
        names = [cmd[0] for cmd in backend.commands]
        self.assertIn("disconnect", names)
        self.assertIn("connect", names)
        self.assertLess(names.index("disconnect"), names.index("connect"))

    def test_identity_change_is_a_conflict_and_stops_retry(self):
        backend, client, supervisor = self.make()
        backend.states = {"192.0.2.10:5555": "device"}
        backend.identities = {"192.0.2.10:5555": "serial:BBB"}
        supervisor.note_online("192.0.2.10:5555", "serial:AAA")
        result = supervisor.reconnect_now("192.0.2.10:5555")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "identity_conflict")
        snapshot = supervisor.snapshot()
        self.assertEqual(snapshot["192.0.2.10:5555"]["state"],
                         "identity_conflict")

    def test_usb_offline_does_not_pretend_success(self):
        backend, client, supervisor = self.make()
        backend.states = {"usb-1": "offline"}
        result = supervisor.reconnect_now("usb-1")
        self.assertFalse(result["ok"])
        self.assertIn("USB", result["message"])
        self.assertNotIn("connect", [cmd[0] for cmd in backend.commands])
        self.assertIn("reconnect", [cmd[0] for cmd in backend.commands])

    def test_usb_missing_reports_clear_reason(self):
        backend, client, supervisor = self.make()
        backend.states = {}
        result = supervisor.reconnect_now("usb-1")
        self.assertFalse(result["ok"])
        self.assertIn("USB", result["message"])

    def test_failures_back_off(self):
        backend, client, supervisor = self.make()
        backend.states = {"192.0.2.10:5555": "offline"}
        backend.connect_fails = True
        supervisor.reconnect_now("192.0.2.10:5555")
        first = supervisor.snapshot()["192.0.2.10:5555"]
        self.assertEqual(first["attempt"], 1)
        self.assertFalse(first["active"])
        self.assertGreater(first["next_retry_at"], 1000.0)

    def test_inventory_no_longer_blocks_on_connect(self):
        from coinpilot.agent.adb import InventoryCollector
        backend = FakeShellBackend()
        backend.states = {}
        collector = InventoryCollector(
            backend, ["192.0.2.50:5555"], discover_usb=False,
            reconnect_snapshot={})
        entries = collector.collect()
        self.assertEqual(entries[0]["connection_status"], "unreachable")
        self.assertNotIn("connect", [cmd[0] for cmd in backend.commands])

    def test_reconnect_info_is_attached_to_pending_entries(self):
        from coinpilot.agent.adb import InventoryCollector
        backend = FakeShellBackend()
        backend.states = {}
        snapshot = {"192.0.2.50:5555": {"state": "reconnecting", "active": True,
                                         "attempt": 2, "next_retry_at": 123.0,
                                         "last_error": "timeout"}}
        collector = InventoryCollector(
            backend, ["192.0.2.50:5555"], discover_usb=False,
            reconnect_snapshot=snapshot)
        entries = collector.collect()
        self.assertEqual(entries[0]["reconnect"]["attempt"], 2)
        self.assertTrue(entries[0]["reconnect"]["active"])


class AgentChannelControlTest(unittest.TestCase):
    """通过真实 AgentServer/AgentClient 通道验证控制请求与重连语义。"""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from coinpilot.agent.client import AgentClient
        from coinpilot.agent.config import AgentConfig
        from coinpilot.control import ControlStore
        from coinpilot.control.agent_server import AgentServer

        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = ControlStore(root / "control.db")
        _, token = self.store.create_agent_with_token("linux-1", agent_id="a1")
        self.server = AgentServer(self.store, "127.0.0.1", 0,
                                  heartbeat_interval=60.0,
                                  inventory_interval=60.0).start()
        self.backend = FakeShellBackend()
        self.backend.outputs = [
            ("dumpsys power", "mWakefulness=Awake"),
            ("dumpsys window", "mCurrentFocus=Window{1 u0 com.app/.Main}"),
            ("dumpsys battery", "level: 55\nstatus: 3"),
            ("screen_brightness_mode", "0"),
            ("screen_brightness", "200"),
            ("--get", "volume is 12 in range [0..15]"),
            ("stay_on_while_plugged_in", "0"),
        ]
        config = AgentConfig(
            agent_id="a1", token=token,
            server_host="127.0.0.1", server_port=self.server.port,
            discover_usb=False, connect_timeout=1.0, request_timeout=5.0,
            heartbeat_interval=60.0, inventory_interval=60.0,
            run_root=str(root / "attempts"),
            state_root=str(root / "state"),
            incident_root=str(root / "incidents"))
        self.client = AgentClient(config, self.backend)
        self.client.connect()
        self._wait(lambda: self.server.is_connected("a1"))

    def tearDown(self):
        self.client.close()
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def _wait(self, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    def test_control_requires_matching_device_identity(self):
        self.backend.states = {"192.0.2.10:5555": "device"}
        self.backend.identities = {"192.0.2.10:5555": "serial:AAA"}
        self.server.control_device("a1", {
            "device_id": "serial:AAA", "address": "192.0.2.10:5555",
            "action": "status"})
        with self.assertRaises(Exception) as ctx:
            self.server.control_device("a1", {
                "device_id": "serial:OTHER", "address": "192.0.2.10:5555",
                "action": "status"})
        self.assertEqual(getattr(ctx.exception, "code", ""),
                         "device_identity_mismatch")

    def test_control_rejects_unreachable_device(self):
        self.backend.states = {"192.0.2.10:5555": "offline"}
        with self.assertRaises(Exception) as ctx:
            self.server.control_device("a1", {
                "device_id": "serial:AAA", "address": "192.0.2.10:5555",
                "action": "wake"})
        self.assertEqual(getattr(ctx.exception, "code", ""),
                         "device_unavailable")

    def test_control_returns_state(self):
        self.backend.states = {"192.0.2.10:5555": "device"}
        self.backend.identities = {"192.0.2.10:5555": "serial:AAA"}
        result = self.server.control_device("a1", {
            "device_id": "serial:AAA", "address": "192.0.2.10:5555",
            "action": "status"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"]["battery"], 55)
        self.assertFalse(result["state"]["screen_on"] is None)

    def test_reconnect_reports_failure_state(self):
        self.backend.states = {"192.0.2.10:5555": "offline"}
        self.backend.connect_fails = True
        result = self.server.reconnect_device("a1", "192.0.2.10:5555")
        self.assertFalse(result["ok"])
        self.assertIn(result["state"], ("offline", "unreachable"))

    def test_agent_advertises_control_capability(self):
        agent = self.store.get_agent("a1")
        self.assertTrue(agent["capabilities"].get("device_control"))


if __name__ == "__main__":
    unittest.main()
