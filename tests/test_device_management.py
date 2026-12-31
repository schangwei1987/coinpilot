# -*- coding: utf-8 -*-
"""设备登记、配对、改地址、暂停派发和网页接口测试。"""
import http.client
import json
import re
import tempfile
import threading
import time
import unittest
from http.cookies import SimpleCookie
from pathlib import Path

from coinpilot.agent.client import AgentClient
from coinpilot.agent.config import AgentConfig
from coinpilot.contracts import agent as proto
from coinpilot.control import ControlStore
from coinpilot.control.agent_server import AgentServer
from coinpilot.control.web_server import WebApp, create_http_server


class FakeBackend:
    def __init__(self):
        self.states = {}
        self.identities = {}
        self.infos = {}
        self.connect_calls = []
        self.pair_calls = []
        self.shell_calls = []
        self.connect_fails = False
        self.volume = 6
        self.pair_result = type(
            "Pair", (), {"ok": True, "code": proto.PAIR_OK,
                         "message": "Successfully paired"})()

    def list_devices(self):
        return dict(self.states)

    def connect(self, address, timeout=10.0):
        self.connect_calls.append((address, timeout))
        if self.connect_fails:
            return "failed to connect to " + address
        # 真机上未授权设备 adb connect 不会自动变成 device，这里保持原状态。
        if self.states.get(address) == "unauthorized":
            return "connected to " + address
        self.states[address] = "device"
        return "connected to " + address

    def disconnect(self, address):
        # 与真机一致：断开传输层；未授权设备重新 connect 后仍是 unauthorized。
        if self.states.get(address) == "device":
            self.states.pop(address, None)

    def reconnect(self, mode="offline", timeout=5.0):
        return "reconnecting"

    def read_identity(self, serial):
        return self.identities.get(serial)

    def device_info(self, serial):
        return dict(self.infos.get(serial, {}))

    def pair(self, address, pairing_port, pairing_code, timeout=20.0):
        self.pair_calls.append((address, pairing_port, pairing_code, timeout))
        return self.pair_result

    def shell(self, serial, command, timeout=None):
        key = command if isinstance(command, str) else " ".join(command)
        self.shell_calls.append((serial, key))
        if "dumpsys power" in key:
            return "mWakefulness=Awake"
        if "dumpsys window" in key:
            return "mCurrentFocus=Window{1 u0 com.app/.Main}"
        if "dumpsys battery" in key:
            return "level: 66\nstatus: 3"
        if "screen_brightness_mode" in key:
            return "1"
        if "screen_brightness" in key:
            return "90"
        if "volume" in key:
            match = re.search(r"--set (\d+)", key)
            if match:
                self.volume = max(0, min(15, int(match.group(1))))
                return ""
            if "--get" in key:
                return f"volume is {self.volume} in range [0..15]"
        if "stay_on_while_plugged_in" in key:
            return "0"
        if "dumpsys package com.kuaishou.nebula" in key:
            return ("    versionCode=12202 minSdk=21 targetSdk=30\n"
                    "    versionName=14.11.40.12202\n"
                    "    lastUpdateTime=2026-12-25 08:19:42\n")
        if "dumpsys package" in key:
            return ""
        return ""


class WebClient:
    def __init__(self, port):
        self.port = port
        self.cookie = ""
        self.csrf = ""

    def request(self, method, path, body=None, csrf=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if method != "GET" and csrf and self.csrf:
            headers["X-CSRF-Token"] = self.csrf
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            for name, value in response.getheaders():
                if name.lower() == "set-cookie":
                    cookie = SimpleCookie()
                    cookie.load(value)
                    morsel = cookie.get("coinpilot_session")
                    if morsel is not None:
                        self.cookie = (
                            "" if morsel.value == ""
                            else f"coinpilot_session={morsel.value}")
            parsed = json.loads(raw.decode("utf-8")) if raw else None
            return response.status, parsed
        finally:
            conn.close()


class DeviceManagementTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.store.create_user("admin", "secret123")
        _, self.token = self.store.create_agent_with_token(
            "linux-1", agent_id="a1")
        self.server = AgentServer(self.store, "127.0.0.1", 0,
                                  heartbeat_interval=60.0,
                                  inventory_interval=60.0).start()
        self.backend = FakeBackend()
        self.state_root = self.root / "device-state"
        self.config = AgentConfig(
            agent_id="a1", token=self.token,
            server_host="127.0.0.1", server_port=self.server.port,
            discover_usb=False, connect_timeout=2.0, request_timeout=3.0,
            heartbeat_interval=60.0, inventory_interval=60.0,
            run_root=str(self.root / "attempts"),
            state_root=str(self.state_root),
            incident_root=str(self.root / "incidents"))
        self.client = AgentClient(self.config, self.backend)
        self.client.connect()
        self.stop = threading.Event()
        self.app = WebApp(self.store, stop_event=self.stop,
                          web_root=Path(__file__).resolve().parents[1] / "web",
                          agent_server=self.server)
        self.httpd = create_http_server(self.app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.http_thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True)
        self.http_thread.start()
        self.web = WebClient(self.port)
        status, data = self.web.request(
            "POST", "/api/login",
            {"username": "admin", "password": "secret123"})
        self.assertEqual(status, 200)
        self.web.csrf = data["csrf_token"]

    def tearDown(self):
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.http_thread.join(timeout=2.0)
        self.client.close()
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def test_register_pairs_and_names_device(self):
        address = "192.0.2.10:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:REG1"
        status, data = self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": address, "name": "客厅手机"},
            csrf=False)
        self.assertEqual(status, 403)
        status, data = self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": address, "name": "客厅手机"})
        self.assertEqual(status, 201, data)
        self.assertTrue(data["ok"])
        self.assertIn((address, 2.0), self.backend.connect_calls)
        registry = json.loads(
            (self.state_root / "control-devices.json").read_text(
                encoding="utf-8"))
        self.assertEqual(registry["devices"][0]["address"], address)
        self.assertEqual(registry["devices"][0]["name"], "客厅手机")

        results = self.client.sync_inventory()
        self.assertEqual(results[0]["outcome"], "accepted")
        device = self.store.get_device("serial:REG1")
        self.assertEqual(device["name"], "客厅手机")
        self.assertEqual(device["address"], address)

        status, data = self.web.request(
            "POST", "/api/devices/pair",
            {"agent_id": "a1", "address": address,
             "pairing_port": 37123, "pairing_code": "123456"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["pairing"]["ok"])
        self.assertEqual(self.backend.pair_calls[0][:3],
                         (address, 37123, "123456"))
        events = [e["kind"] for e in self.store.list_events()]
        self.assertIn("device_registration_requested", events)
        self.assertIn("device_paired", events)
        # 配对码不写入事件。
        detail = next(e["detail"] for e in self.store.list_events()
                      if e["kind"] == "device_paired")
        self.assertNotIn("pairing_code", detail)

    def test_pairing_failure_is_classified(self):
        self.backend.pair_result = type(
            "Pair", (), {"ok": False, "code": proto.PAIR_CODE_INVALID,
                         "message": "Wrong password"})()
        status, data = self.web.request(
            "POST", "/api/devices/pair",
            {"agent_id": "a1", "address": "192.0.2.10",
             "pairing_port": 37123, "pairing_code": "000000"})
        self.assertEqual(status, 200)
        self.assertFalse(data["pairing"]["ok"])
        self.assertEqual(data["pairing"]["code"], proto.PAIR_CODE_INVALID)
        detail = next(e for e in self.store.list_events()
                      if e["kind"] == "device_pairing_failed")
        self.assertEqual(detail["detail"]["code"], proto.PAIR_CODE_INVALID)
        status, data = self.web.request(
            "POST", "/api/devices/pair",
            {"agent_id": "a1", "address": "192.0.2.10",
             "pairing_port": 0, "pairing_code": "1"})
        self.assertEqual(status, 400)

    def test_pause_resume_and_identity_conflict_event(self):
        status, _ = self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": "192.0.2.10:5555"})
        self.assertEqual(status, 201)
        self.backend.states["192.0.2.10:5555"] = "device"
        self.backend.identities["192.0.2.10:5555"] = "serial:PAUSE1"
        self.client.sync_inventory()
        device_id = "serial:PAUSE1"
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/pause",
            {"paused": True, "reason": "维护"})
        self.assertEqual(status, 200, data)
        self.assertTrue(self.store.get_device(device_id)["dispatch_paused"])
        self.assertEqual(self.store.get_device(device_id)["paused_reason"],
                         "维护")
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/pause", {"paused": False})
        self.assertEqual(status, 200)
        self.assertFalse(self.store.get_device(device_id)["dispatch_paused"])
        events = self.store.list_events(device_id=device_id)
        kinds = [e["kind"] for e in events]
        self.assertIn("device_paused", kinds)
        self.assertIn("device_resumed", kinds)
        paused_event = next(e for e in events if e["kind"] == "device_paused")
        self.assertEqual(paused_event["actor"], "admin")

    def test_disable_and_enable_device_syncs_agent(self):
        address = "192.0.2.80:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:OFF1"
        status, _ = self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": address})
        self.assertEqual(status, 201)
        self.client.sync_inventory()
        device_id = "serial:OFF1"
        self.assertIn(address, self.client.device_addresses())

        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/disable",
            {"reason": "带手机出门"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["device"]["disabled_at"])
        self.assertEqual(data["device"]["disabled_reason"], "带手机出门")
        self.assertEqual(data["device"]["connection_status"], "offline")
        deadline = time.time() + 3.0
        while time.time() < deadline and address in self.client.device_addresses():
            time.sleep(0.05)
        self.assertNotIn(address, self.client.device_addresses())
        registry_path = self.state_root / "control-devices.json"
        deadline = time.time() + 3.0
        registry = {}
        while time.time() < deadline:
            try:
                registry = json.loads(registry_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                registry = {}
            if address in (registry.get("control_disabled") or []):
                break
            time.sleep(0.05)
        self.assertIn(address, registry["control_disabled"])
        self.assertNotIn(address, self.backend.states)
        # 已下线设备拒绝重连与控制
        status, _ = self.web.request(
            "POST", f"/api/devices/{device_id}/reconnect", {})
        self.assertEqual(status, 400)
        status, _ = self.web.request(
            "POST", f"/api/devices/{device_id}/control",
            {"action": "wake"})
        self.assertEqual(status, 400)

        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/enable", {})
        self.assertEqual(status, 200, data)
        self.assertIsNone(data["device"]["disabled_at"])
        deadline = time.time() + 3.0
        while time.time() < deadline and address not in self.client.device_addresses():
            time.sleep(0.05)
        self.assertIn(address, self.client.device_addresses())
        deadline = time.time() + 3.0
        while time.time() < deadline and address not in self.backend.states:
            time.sleep(0.05)
        self.assertIn(address, self.backend.states)
        kinds = [e["kind"] for e in self.store.list_events(device_id=device_id)]
        self.assertIn("device_disabled", kinds)
        self.assertIn("device_enabled", kinds)

    def test_change_address_and_reconnect(self):
        old_address = "192.0.2.10:5555"
        new_address = "192.0.2.11:5555"
        self.backend.states[old_address] = "device"
        self.backend.identities[old_address] = "serial:MOVE1"
        self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": old_address})
        self.client.sync_inventory()
        device_id = "serial:MOVE1"

        self.backend.states[new_address] = "device"
        self.backend.identities[new_address] = "serial:MOVE1"
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/address",
            {"address": new_address})
        self.assertEqual(status, 200, data)
        self.assertIn((new_address, 2.0), self.backend.connect_calls)
        self.client.sync_inventory()
        device = self.store.get_device(device_id)
        self.assertEqual(device["address"], new_address)
        kinds = [e["kind"] for e in self.store.list_events()]
        self.assertIn("device_address_update_requested", kinds)
        self.assertIn("device_address_changed", kinds)

        before = len(self.backend.connect_calls)
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/reconnect", {})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(len(self.backend.connect_calls), before + 1)
        self.assertIn("device_reconnect_requested",
                      [e["kind"] for e in self.store.list_events()])

    def test_reconnect_failure_does_not_mark_online(self):
        address = "192.0.2.40:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:RECON1"
        self.web.request("POST", "/api/devices/register",
                         {"agent_id": "a1", "address": address})
        self.client.sync_inventory()
        device_id = "serial:RECON1"
        self.backend.states[address] = "offline"
        self.backend.connect_fails = True
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/reconnect", {})
        self.assertEqual(status, 200, data)
        self.assertFalse(data["ok"])
        self.assertIn("failed to connect", data["message"])
        self.assertNotEqual(
            self.store.get_device(device_id)["connection_status"], "online")
        detail = next(e["detail"] for e in self.store.list_events(
            device_id=device_id)
            if e["kind"] == "device_reconnect_requested")
        self.assertFalse(detail["ok"])
        self.assertTrue(detail["message"])

    def test_control_status_and_action(self):
        address = "192.0.2.50:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:CTRL1"
        self.web.request("POST", "/api/devices/register",
                         {"agent_id": "a1", "address": address})
        self.client.sync_inventory()
        device_id = "serial:CTRL1"

        status, data = self.web.request(
            "GET", f"/api/devices/{device_id}/status")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["state"]["screen_on"])
        self.assertEqual(data["state"]["battery"], 66)

        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/control",
            {"action": "mute"})
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertTrue(any("--set 0" in cmd
                            for _serial, cmd in self.backend.shell_calls))
        self.assertIn("device_control_requested",
                      [e["kind"] for e in self.store.list_events()])

        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/control",
            {"action": "status"})
        self.assertEqual(status, 400)
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/control",
            {"action": "rm -rf /"})
        self.assertEqual(status, 400)
        status, data = self.web.request(
            "POST", f"/api/devices/{device_id}/control",
            {"action": "apps"})
        self.assertEqual(status, 400)

    def test_device_apps_endpoint_and_cache(self):
        address = "192.0.2.70:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:APPS1"
        self.web.request("POST", "/api/devices/register",
                         {"agent_id": "a1", "address": address})
        self.client.sync_inventory()
        device_id = "serial:APPS1"

        status, data = self.web.request("GET", f"/api/devices/{device_id}/apps")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["cached"])
        apps = {app["key"]: app for app in data["apps"]}
        self.assertTrue(apps["kuaishou"]["installed"])
        self.assertEqual(apps["kuaishou"]["version_name"], "14.11.40.12202")
        self.assertEqual(apps["kuaishou"]["version_code"], 12202)
        self.assertFalse(apps["hema"]["installed"])

        # 60 秒内命中缓存，不再触发 adb。
        package_calls = [cmd for _s, cmd in self.backend.shell_calls
                         if "dumpsys package" in cmd]
        status, data = self.web.request("GET", f"/api/devices/{device_id}/apps")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["cached"])
        self.assertEqual(
            len([cmd for _s, cmd in self.backend.shell_calls
                 if "dumpsys package" in cmd]), len(package_calls))

        status, data = self.web.request(
            "GET", f"/api/devices/{device_id}/apps?refresh=1")
        self.assertEqual(status, 200, data)
        self.assertFalse(data["cached"])
        self.assertGreater(
            len([cmd for _s, cmd in self.backend.shell_calls
                 if "dumpsys package" in cmd]), len(package_calls))

    def test_device_apps_requires_agent_capability(self):
        address = "192.0.2.71:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:APPS2"
        self.web.request("POST", "/api/devices/register",
                         {"agent_id": "a1", "address": address})
        self.client.sync_inventory()
        # 模拟旧代理：能力表里没有 device_apps。
        capabilities = dict(self.client.capabilities())
        capabilities.pop("device_apps", None)
        self.store.update_agent_heartbeat("a1", capabilities=capabilities)
        status, data = self.web.request(
            "GET", "/api/devices/serial:APPS2/apps")
        self.assertEqual(status, 409, data)
        self.assertEqual(data["error"]["code"], "agent_upgrade_required")

    def test_control_requires_csrf_and_known_device(self):
        status, _ = self.web.request(
            "POST", "/api/devices/serial:NONE/control",
            {"action": "wake"}, csrf=False)
        self.assertEqual(status, 403)
        status, _ = self.web.request(
            "POST", "/api/devices/serial:NONE/control", {"action": "wake"})
        self.assertEqual(status, 404)

    def test_devices_api_exposes_control_support(self):
        address = "192.0.2.60:5555"
        self.backend.states[address] = "device"
        self.backend.identities[address] = "serial:CAP1"
        self.web.request("POST", "/api/devices/register",
                         {"agent_id": "a1", "address": address})
        self.client.sync_inventory()
        status, data = self.web.request("GET", "/api/devices")
        self.assertEqual(status, 200)
        device = next(item for item in data["devices"]
                      if item["id"] == "serial:CAP1")
        self.assertTrue(device["control_supported"])
        self.assertTrue(device["apps_supported"])
        self.assertIsInstance(device["reconnect"], dict)

    def test_pending_and_offline_agent_errors(self):
        address = "192.0.2.20:5555"
        self.backend.states[address] = "unauthorized"
        self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": address, "name": "待授权"})
        self.client.sync_inventory()
        status, data = self.web.request("GET", "/api/devices")
        self.assertEqual(status, 200)
        pending = data["pending_devices"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["address"], address)
        self.assertEqual(pending[0]["connection_status"], "unauthorized")

        self.store.create_agent("offline-agent", agent_id="a2")
        status, data = self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a2", "address": "192.0.2.30:5555"})
        self.assertEqual(status, 503)
        self.assertEqual(data["error"]["code"], "agent_offline")
        status, data = self.web.request(
            "POST", "/api/devices/register",
            {"agent_id": "a1", "address": "   "})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
