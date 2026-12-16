# -*- coding: utf-8 -*-
"""代理连接、设备身份、配对和令牌认证测试。"""
import io
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from coinpilot.agent.adb import (AdbutilsBackend, InventoryCollector,
                                PairResult, classify_pair_output)
from coinpilot.agent.client import (AgentAuthError, AgentClient,
                                    AgentClientError)
from coinpilot.agent.config import AgentConfig, AgentConfigError, load_config
from coinpilot.contracts import agent as proto
from coinpilot.control import ControlStore, NotFoundError, ServerIdentityMismatch
from coinpilot.control.agent_server import (AgentOffline, AgentRemoteError,
                                             AgentServer)
from coinpilot.control.auth import hash_token


class FakeBackend:
    def __init__(self):
        self.states = {}
        self.identities = {}
        self.infos = {}
        self.connect_calls = []
        self.pair_calls = []
        self.pair_result = PairResult(True, proto.PAIR_OK, "Successfully paired")
        self.pair_delay = 0.0
        self.screenshot_result = (b"FAKEJPEG", "image/jpeg")
        self.screenshot_error = None

    def list_devices(self):
        return dict(self.states)

    def connect(self, address, timeout=10.0):
        self.connect_calls.append((address, timeout))
        return "connected to " + address

    def read_identity(self, serial):
        return self.identities.get(serial)

    def device_info(self, serial):
        return dict(self.infos.get(serial, {}))

    def pair(self, address, pairing_port, pairing_code, timeout=20.0):
        self.pair_calls.append((address, pairing_port, pairing_code, timeout))
        if self.pair_delay:
            time.sleep(self.pair_delay)
        return self.pair_result

    def capture_screenshot(self, address):
        if self.screenshot_error is not None:
            raise RuntimeError(self.screenshot_error)
        return self.screenshot_result


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class AgentConnectionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "control.db"
        self.store = ControlStore(self.db)
        agent, self.token = self.store.create_agent_with_token(
            "linux-1", agent_id="a1")
        self.agent = agent
        self.server = AgentServer(self.store, "127.0.0.1", 0,
                                  heartbeat_interval=0.2,
                                  inventory_interval=0.2).start()
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def config(self, **overrides):
        data = dict(
            agent_id="a1", token=self.token,
            server_host="127.0.0.1", server_port=self.server.port,
            devices=("192.0.2.10:5555",), discover_usb=False,
            connect_timeout=2.0, request_timeout=3.0,
            heartbeat_interval=60.0, inventory_interval=60.0)
        data.update(overrides)
        return AgentConfig(**data)

    def make_client(self, backend=None, config=None):
        client = AgentClient(
            config or self.config(), backend or FakeBackend())
        self.clients.append(client)
        return client

    def test_handshake_and_inventory_register_stable_identity(self):
        backend = FakeBackend()
        address = "192.0.2.10:5555"
        backend.states[address] = "device"
        backend.identities[address] = "serial:ABC12345"
        backend.infos[address] = {"model": "Phone X",
                                  "android_version": "14"}
        client = self.make_client(backend)

        hello = client.connect()
        self.assertEqual(hello["server_id"], self.server.server_id)
        self.assertTrue(client.connected)
        self.assertTrue(wait_until(
            lambda: self.store.get_agent("a1")["status"] == "online"))

        results = client.sync_inventory()
        self.assertEqual(results[0]["outcome"], "accepted")
        device = self.store.get_device("serial:ABC12345")
        self.assertEqual(device["agent_id"], "a1")
        self.assertEqual(device["address"], address)
        self.assertEqual(device["model"], "Phone X")
        self.assertEqual(device["android_version"], "14")
        self.assertEqual(device["connection_status"], "online")

        second = client.sync_inventory()
        self.assertEqual(second[0]["outcome"], "accepted")
        self.assertEqual(second[0]["device_id"], "serial:ABC12345")
        self.assertEqual(self.store.get_device("serial:ABC12345")["address"],
                         address)

        client.close()
        self.assertTrue(wait_until(
            lambda: self.store.get_agent("a1")["status"] == "offline"))
        reconnected = self.make_client(backend)
        self.assertEqual(reconnected.connect()["server_id"],
                         self.server.server_id)
        self.assertEqual(reconnected.sync_inventory()[0]["outcome"],
                         "accepted")

    def test_address_reused_by_another_device_is_blocked(self):
        address = "192.0.2.10:5555"
        backend = FakeBackend()
        backend.states[address] = "device"
        backend.identities[address] = "serial:PHONE-A"
        client = self.make_client(backend)
        client.connect()
        self.assertEqual(client.sync_inventory()[0]["outcome"], "accepted")

        backend.identities[address] = "serial:PHONE-B"
        results = client.sync_inventory()
        result = results[0]
        self.assertEqual(result["outcome"], "address_conflict")
        self.assertEqual(result["expected_identity"], "serial:PHONE-A")
        self.assertEqual(result["actual_identity"], "serial:PHONE-B")
        self.assertEqual(
            self.store.get_device("serial:PHONE-A")["connection_status"],
            "identity_conflict")
        with self.assertRaises(NotFoundError):
            self.store.get_device("serial:PHONE-B")
        events = self.store.list_events()
        self.assertIn("device_identity_conflict", [e["kind"] for e in events])

        # 身份恢复正确后解除冲突。
        backend.identities[address] = "serial:PHONE-A"
        self.assertEqual(client.sync_inventory()[0]["outcome"], "accepted")
        self.assertEqual(
            self.store.get_device("serial:PHONE-A")["connection_status"],
            "online")

    def test_same_identity_at_new_address_updates_address_only(self):
        old_address = "192.0.2.10:5555"
        new_address = "192.0.2.11:5555"
        backend = FakeBackend()
        backend.states[old_address] = "device"
        backend.identities[old_address] = "serial:PHONE-A"
        client = self.make_client(backend)
        client.connect()
        self.assertEqual(client.sync_inventory()[0]["outcome"], "accepted")

        client.config = self.config(devices=(new_address,))
        backend.states = {new_address: "device"}
        backend.identities = {new_address: "serial:PHONE-A"}
        results = client.sync_inventory()
        self.assertEqual(results[0]["outcome"], "address_changed")
        self.assertEqual(results[0]["device_id"], "serial:PHONE-A")
        device = self.store.get_device("serial:PHONE-A")
        self.assertEqual(device["address"], new_address)
        kinds = [e["kind"] for e in self.store.list_events()]
        self.assertIn("device_address_changed", kinds)
        self.assertIn("device_registered", kinds)

    def test_pending_unauthorized_then_promoted(self):
        address = "192.0.2.20:5555"
        backend = FakeBackend()
        backend.states[address] = "unauthorized"
        client = self.make_client(
            backend, config=self.config(devices=(address,)))
        client.connect()
        results = client.sync_inventory()
        self.assertEqual(results[0]["outcome"], "pending")
        pending = self.store.list_pending_devices(agent_id="a1")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["address"], address)
        self.assertEqual(pending[0]["connection_status"], "unauthorized")

        backend.states[address] = "device"
        backend.identities[address] = "android:abcd1234"
        results = client.sync_inventory()
        self.assertEqual(results[0]["outcome"], "accepted")
        self.assertEqual(self.store.get_device("android:abcd1234")["address"],
                         address)
        self.assertEqual(self.store.list_pending_devices(), [])

    def test_ownership_conflict_does_not_move_device(self):
        self.store.add_device("serial:OWNED", "a1", address="192.0.2.30:5555")
        other, other_token = self.store.create_agent_with_token(
            "linux-2", agent_id="a2")
        self.assertEqual(other["id"], "a2")
        results = self.store.apply_inventory("a2", [{
            "kind": "device", "identity": "serial:OWNED",
            "address": "192.0.2.31:5555", "transport": "wireless",
            "connection_status": "online",
        }])
        self.assertEqual(results[0]["outcome"], "ownership_conflict")
        self.assertEqual(self.store.get_device("serial:OWNED")["agent_id"], "a1")

    def test_wrong_token_and_revoked_token_are_rejected(self):
        bad = self.make_client(config=self.config(token="wrong-token"))
        with self.assertRaises(AgentAuthError) as ctx:
            bad.connect()
        self.assertEqual(ctx.exception.code, proto.ERR_AUTH_FAILED)

        unknown = self.make_client(config=self.config(agent_id="missing"))
        with self.assertRaises(AgentAuthError) as ctx:
            unknown.connect()
        self.assertEqual(ctx.exception.code, proto.ERR_UNKNOWN_AGENT)

        backend = FakeBackend()
        client = self.make_client(backend)
        client.connect()
        self.store.revoke_agent_token("a1")
        client.send_heartbeat()
        self.assertTrue(wait_until(lambda: not client.connected))

        again = self.make_client(backend)
        with self.assertRaises(AgentAuthError) as ctx:
            again.connect()
        self.assertEqual(ctx.exception.code, proto.ERR_TOKEN_REVOKED)

    def test_second_controller_identity_is_rejected(self):
        client = self.make_client()
        client.connect()
        old_server_id = self.server.server_id
        self.assertEqual(client.bound_server_id, old_server_id)

        other_db = self.root / "other.db"
        other_store = ControlStore(other_db)
        try:
            other_store.create_agent(
                "linux-1", agent_id="a1", token_hash=hash_token(self.token))
            with AgentServer(other_store, "127.0.0.1", 0) as other_server:
                self.assertNotEqual(other_server.server_id, old_server_id)
                other = self.make_client(config=self.config(
                    server_port=other_server.port,
                    server_id=old_server_id))
                with self.assertRaises(AgentAuthError) as ctx:
                    other.connect()
                self.assertEqual(ctx.exception.code,
                                 proto.ERR_SERVER_MISMATCH)
                # 另一个控制面数据库中的代理也未绑定成功。
                self.assertEqual(other_store.get_agent("a1")["server_id"], "")
        finally:
            other_store.close()

        with self.assertRaises(ServerIdentityMismatch):
            self.store.bind_agent_server("a1", "another-server")

        wrong_expected = self.make_client(
            config=self.config(server_id="different-server"))
        with self.assertRaises(AgentAuthError) as ctx:
            wrong_expected.connect()
        self.assertEqual(ctx.exception.code, proto.ERR_SERVER_MISMATCH)

    def test_pair_request_results_are_distinguished(self):
        backend = FakeBackend()
        client = self.make_client(backend)
        client.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1")))

        cases = [
            (PairResult(True, proto.PAIR_OK, "Successfully paired"),
             True, proto.PAIR_OK),
            (PairResult(False, proto.PAIR_CODE_INVALID, "Wrong password"),
             False, proto.PAIR_CODE_INVALID),
            (PairResult(False, proto.PAIR_REFUSED, "Connection refused"),
             False, proto.PAIR_REFUSED),
            (PairResult(False, proto.PAIR_TIMEOUT, "timed out"),
             False, proto.PAIR_TIMEOUT),
        ]
        for pair_result, ok, code in cases:
            backend.pair_result = pair_result
            result = self.server.request_pair(
                "a1", "192.168.1.20:5555", 37123, "123456", timeout=3.0)
            self.assertEqual(result["ok"], ok)
            self.assertEqual(result["code"], code)
        self.assertEqual(backend.pair_calls[0][:3],
                         ("192.168.1.20:5555", 37123, "123456"))

    def test_screenshot_request_reuses_connection_and_verifies_identity(self):
        import base64
        address = "192.0.2.10:5555"
        backend = FakeBackend()
        backend.states[address] = "device"
        backend.identities[address] = "serial:ABC12345"
        client = self.make_client(backend)
        client.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1")))

        result = self.server.capture_screenshot(
            "a1", "serial:ABC12345", address)
        self.assertEqual(base64.b64decode(result["image_base64"]),
                         b"FAKEJPEG")
        self.assertEqual(result["mime_type"], "image/jpeg")
        self.assertTrue(result["captured_at"])

        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.capture_screenshot("a1", "serial:OTHER", address)
        self.assertEqual(ctx.exception.code, "device_identity_mismatch")

        backend.states[address] = "offline"
        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.capture_screenshot("a1", "serial:ABC12345", address)
        self.assertEqual(ctx.exception.code, "device_unavailable")

        backend.states[address] = "device"
        backend.screenshot_error = "capture boom"
        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.capture_screenshot("a1", "serial:ABC12345", address)
        self.assertEqual(ctx.exception.code, "screenshot_failed")

    def test_pair_request_when_agent_offline(self):
        with self.assertRaises(AgentOffline):
            self.server.request_pair("a1", "192.168.1.20:5555",
                                     37123, "123456")

    def test_plaintext_non_loopback_is_refused(self):
        client = self.make_client(config=self.config(
            server_host="192.0.2.99", allow_insecure=False))
        with self.assertRaises(AgentClientError):
            client.connect()


class AgentHelpersTest(unittest.TestCase):
    def test_pair_output_classification(self):
        self.assertTrue(classify_pair_output(
            0, "Successfully paired to 192.168.1.10:37123").ok)
        self.assertEqual(classify_pair_output(
            1, "Failed: Wrong password").code, proto.PAIR_CODE_INVALID)
        self.assertEqual(classify_pair_output(
            1, "Failed: Connection refused").code, proto.PAIR_REFUSED)
        self.assertEqual(classify_pair_output(
            1, "", timed_out=True).code, proto.PAIR_TIMEOUT)

    def test_identity_uses_hardware_serial_then_android_id(self):
        backend = AdbutilsBackend()
        with mock.patch.object(backend, "shell",
                               side_effect=["SERIAL123", ""]) as shell:
            self.assertEqual(backend.read_identity("dev"),
                             "serial:SERIAL123")
            shell.assert_called_once()

        with mock.patch.object(
                backend, "shell",
                side_effect=["unknown", "abcd12345678"]):
            self.assertEqual(backend.read_identity("dev"),
                             "android:abcd12345678")
        with mock.patch.object(
                backend, "shell", side_effect=["unknown", "null"]):
            self.assertIsNone(backend.read_identity("dev"))

    def test_screenshot_capture_uses_device_layer_and_compresses_jpeg(self):
        backend = AdbutilsBackend()
        fake_device = mock.Mock()
        fake_device.screenshot.return_value = Image.new("RGB", (200, 100),
                                                        color=(10, 20, 30))
        with mock.patch("coinpilot.device.Device", return_value=fake_device):
            data, mime = backend.capture_screenshot("192.0.2.1:5555",
                                                    max_side=50)
        self.assertEqual(mime, "image/jpeg")
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.format, "JPEG")
        self.assertEqual(image.size, (50, 25))

    def test_list_devices_keeps_non_ready_adb_states(self):
        backend = AdbutilsBackend()
        fake_adb = mock.Mock()
        fake_adb.list.return_value = [
            mock.Mock(serial="192.0.2.10:5555", state="unauthorized"),
            mock.Mock(serial="192.0.2.11:5555", state="offline"),
            mock.Mock(serial="usb-serial", state="device"),
        ]
        fake_module = type("Module", (), {"adb": fake_adb})
        with mock.patch.object(backend, "_adbutils",
                               return_value=fake_module):
            states = backend.list_devices()
        self.assertEqual(states, {
            "192.0.2.10:5555": "unauthorized",
            "192.0.2.11:5555": "offline",
            "usb-serial": "device",
        })
        fake_adb.list.assert_called_once_with()

    def test_inventory_reports_unreachable_configured_address(self):
        backend = FakeBackend()
        backend.states = {}
        collector = InventoryCollector(
            backend, ["192.0.2.50:5555"], discover_usb=False)
        entries = collector.collect()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["kind"], "pending")
        self.assertEqual(entries[0]["connection_status"], "unreachable")
        self.assertEqual(backend.connect_calls[0][0], "192.0.2.50:5555")

    def test_config_loads_token_from_env(self):
        path = Path(tempfile.mkdtemp()) / "agent.toml"
        try:
            path.write_text(
                "[control]\nhost = \"127.0.0.1\"\nport = 8765\n"
                "[agent]\nid = \"a1\"\nname = \"box\"\n", encoding="utf-8")
            with mock.patch.dict(os.environ,
                                 {"COINPILOT_AGENT_TOKEN": "secret-token"}):
                config = load_config(path)
            self.assertEqual(config.agent_id, "a1")
            self.assertEqual(config.token, "secret-token")
            self.assertEqual(config.server_port, 8765)

            path.write_text(
                "[control]\nhost = \"127.0.0.1\"\nport = 1\n"
                "[agent]\nid = \"a1\"\ntoken = \"x\"\nunknown = 1\n",
                encoding="utf-8")
            with self.assertRaises(AgentConfigError):
                load_config(path)
        finally:
            path.unlink(missing_ok=True)
            path.parent.rmdir()


if __name__ == "__main__":
    unittest.main()
