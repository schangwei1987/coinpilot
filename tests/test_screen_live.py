# -*- coding: utf-8 -*-
"""实时屏幕：会话扇出、代理视频源、生命周期和 H.264 SPS 解析。"""
import base64
import queue
import socket
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from coinpilot.agent.client import AgentClient
from coinpilot.agent.config import AgentConfig
from coinpilot.agent.screen import (AgentScreenManager, ScrcpySource,
                                    ScreenError, parse_h264_sps)
from coinpilot.control import ControlStore
from coinpilot.control.agent_server import AgentServer, AgentRemoteError
from coinpilot.control.screen_hub import ScreenHub, ScreenUnavailable


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def make_sps(width=1280, height=720, profile=66, level=30) -> bytes:
    bits = []

    def put(value, count):
        for shift in range(count - 1, -1, -1):
            bits.append((value >> shift) & 1)

    def ue(value):
        code = value + 1
        length = code.bit_length()
        put(0, length - 1)
        put(code, length)

    put(profile, 8)
    put(0, 8)
    put(level, 8)
    ue(0)  # sps id
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128,
                   138, 139, 134, 135):
        ue(1)  # chroma_format_idc = 4:2:0
        ue(0)  # bit_depth_luma_minus8
        ue(0)  # bit_depth_chroma_minus8
        put(0, 1)  # qpprime_y_zero_transform_bypass_flag
        put(0, 1)  # seq_scaling_matrix_present_flag
    ue(0)  # log2_max_frame_num_minus4
    ue(0)  # pic_order_cnt_type
    ue(0)  # log2_max_pic_order_cnt_lsb_minus4
    ue(1)  # max_num_ref_frames
    put(0, 1)  # gaps
    ue(width // 16 - 1)
    ue(height // 16 - 1)
    put(1, 1)  # frame_mbs_only_flag
    put(1, 1)  # direct_8x8_inference_flag
    put(0, 1)  # frame_cropping_flag
    while len(bits) % 8:
        bits.append(0)
    data = bytearray()
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        data.append(byte)
    return b"\x00\x00\x00\x01" + bytes([0x67]) + bytes(data)


class FakeAgentServer:
    def __init__(self):
        self.calls = []
        self.stops = []
        self.connected = True
        self.fail = False
        self.screen_handler = None

    def is_connected(self, agent_id):
        return self.connected

    def start_screen(self, agent_id, payload, timeout=12.0):
        self.calls.append((agent_id, dict(payload), timeout))
        if self.fail:
            raise AgentRemoteError("scrcpy_unavailable", "未安装 scrcpy")
        return {"device_id": payload["device_id"], "codec": "avc1.42001E",
                "width": 1280, "height": 720, "fps": 15}

    def stop_screen(self, agent_id, device_id, timeout=5.0):
        self.stops.append((agent_id, device_id))
        return {"stopped": True}


class FakeStore:
    def __init__(self):
        self.device = {"id": "d1", "agent_id": "a1",
                       "address": "192.0.2.10:5555"}

    def get_device(self, device_id):
        if device_id != "d1":
            from coinpilot.control import NotFoundError
            raise NotFoundError(device_id)
        return dict(self.device)


class ScreenHubTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeAgentServer()
        self.store = FakeStore()
        self.hub = ScreenHub(self.store, self.server, reaper=False,
                             idle_timeout=5.0)

    def drain(self, subscriber):
        items = []
        while True:
            try:
                items.append(subscriber.queue.get_nowait())
            except queue.Empty:
                return items

    def test_two_viewers_share_one_session_and_cleanup_when_last_leaves(self):
        meta1, sub1 = self.hub.subscribe("d1")
        meta2, sub2 = self.hub.subscribe("d1")
        self.assertEqual(meta1["codec"], "avc1.42001E")
        self.assertEqual(meta1["width"], 1280)
        self.assertEqual(len(self.server.calls), 1)

        # 没有关键帧前不投递增量帧。
        self.server.screen_handler("a1", "screen_frame", {
            "device_id": "d1", "keyframe": False, "pts": 1, "data": "delta0"})
        self.assertEqual(self.drain(sub1), [])
        self.assertEqual(self.drain(sub2), [])

        self.server.screen_handler("a1", "screen_frame", {
            "device_id": "d1", "keyframe": True, "pts": 2, "data": "key"})
        self.server.screen_handler("a1", "screen_frame", {
            "device_id": "d1", "keyframe": False, "pts": 3, "data": "delta"})
        first = self.drain(sub1)
        second = self.drain(sub2)
        self.assertEqual([item["data"] for item in first], ["key", "delta"])
        self.assertEqual([item["data"] for item in second], ["key", "delta"])

        # 后加入的观看者先收到最近关键帧。
        _, sub3 = self.hub.subscribe("d1")
        self.assertEqual(len(self.server.calls), 1)
        replay = self.drain(sub3)
        self.assertEqual([(item["data"], item["keyframe"]) for item in replay],
                         [("key", True)])

        self.hub.unsubscribe("d1", sub1)
        self.hub.unsubscribe("d1", sub2)
        self.assertEqual(self.server.stops, [])
        self.hub.unsubscribe("d1", sub3)
        self.assertEqual(self.server.stops, [("a1", "d1")])
        self.assertEqual(self.hub.active_sessions(), [])

    def test_agent_end_and_idle_timeout_notify_watchers(self):
        _, sub = self.hub.subscribe("d1")
        self.server.screen_handler("a1", "screen_frame", {
            "device_id": "d1", "keyframe": True, "pts": 1, "data": "key"})
        self.drain(sub)
        self.hub.touch(sub)
        self.assertEqual(self.hub.reap_idle(time.monotonic() + 100), 1)
        items = self.drain(sub)
        self.assertEqual(items[-1]["type"], "end")
        self.assertIn("空闲", items[-1]["error"])
        self.assertEqual(self.server.stops, [("a1", "d1")])

        _, sub2 = self.hub.subscribe("d1")
        self.server.screen_handler("a1", "screen_end", {
            "device_id": "d1", "error": "video ended"})
        items = self.drain(sub2)
        self.assertEqual(items[-1], {"type": "end", "error": "video ended"})
        self.assertEqual(self.hub.active_sessions(), [])

    def test_start_failure_is_reported_and_cleaned_up(self):
        self.server.fail = True
        with self.assertRaises(ScreenUnavailable) as ctx:
            self.hub.subscribe("d1")
        self.assertIn("scrcpy", str(ctx.exception))
        self.assertEqual(self.hub.active_sessions(), [])
        self.server.fail = False
        meta, sub = self.hub.subscribe("d1")
        self.assertEqual(meta["device_id"], "d1")
        self.assertIsNotNone(sub)


class FakeSource:
    created = []

    def __init__(self, address, options):
        self.address = address
        self.options = dict(options)
        self.on_frame = None
        self.on_end = None
        self.stopped = False
        type(self).created.append(self)

    def start(self, on_frame, on_end):
        self.on_frame = on_frame
        self.on_end = on_end
        return {"codec": "avc1.42001E", "width": 640, "height": 360,
                "fps": 10}

    def stop(self):
        self.stopped = True

    def emit(self, data=b"frame", keyframe=True, pts=10):
        self.on_frame(data, keyframe, pts)


class FakeClient:
    def __init__(self):
        self.notifications = []

    def send_notification(self, kind, payload):
        self.notifications.append((kind, dict(payload)))


class ScreenBackend:
    def __init__(self):
        self.states = {"192.0.2.10:5555": "device"}
        self.identities = {"192.0.2.10:5555": "serial:D1"}

    def list_devices(self):
        return dict(self.states)

    def read_identity(self, serial):
        return self.identities.get(serial)


class AgentScreenManagerTest(unittest.TestCase):
    def setUp(self):
        FakeSource.created = []
        self.client = FakeClient()
        self.backend = ScreenBackend()
        self.manager = AgentScreenManager(
            self.client,
            SimpleNamespace(screen_max_size=1280, screen_max_fps=15,
                            screen_bitrate=2_000_000),
            self.backend,
            source_factory=lambda address, options: FakeSource(
                address, options))

    def test_start_is_idempotent_clamps_options_and_forwards_frames(self):
        payload = {"device_id": "serial:D1",
                   "address": "192.0.2.10:5555",
                   "max_size": 4000, "max_fps": 60, "bitrate": 99999999}
        first = self.manager.start(payload)
        second = self.manager.start(payload)
        self.assertEqual(first, second)
        self.assertEqual(len(FakeSource.created), 1)
        source = FakeSource.created[0]
        self.assertEqual(source.options["max_size"], 1280)
        self.assertEqual(source.options["max_fps"], 15)
        self.assertEqual(source.options["bitrate"], 2_000_000)

        source.emit(b"\x01\x02", keyframe=True, pts=99)
        kind, data = self.client.notifications[-1]
        self.assertEqual(kind, "screen_frame")
        self.assertEqual(base64.b64decode(data["data"]), b"\x01\x02")
        self.assertTrue(data["keyframe"])
        self.assertEqual(data["pts"], 99)

        source.on_end("stream error")
        kind, data = self.client.notifications[-1]
        self.assertEqual(kind, "screen_end")
        self.assertEqual(data["error"], "stream error")
        self.assertEqual(self.manager.active_count(), 0)
        self.assertTrue(source.stopped)
        self.assertFalse(self.manager.stop("serial:D1")["stopped"])

    def test_identity_mismatch_and_stop(self):
        with self.assertRaises(ScreenError) as ctx:
            self.manager.start({
                "device_id": "serial:OTHER",
                "address": "192.0.2.10:5555",
            })
        self.assertEqual(ctx.exception.code, "device_identity_mismatch")
        result = self.manager.start({
            "device_id": "serial:D1",
            "address": "192.0.2.10:5555",
        })
        self.assertEqual(result["device_id"], "serial:D1")
        stopped = self.manager.stop("serial:D1")
        self.assertTrue(stopped["stopped"])
        self.assertTrue(FakeSource.created[-1].stopped)
        self.assertEqual(self.manager.active_count(), 0)


class ScreenParsingTest(unittest.TestCase):
    def test_parse_h264_sps_dimensions_and_codec(self):
        meta = parse_h264_sps(make_sps(1280, 720, 66, 30))
        self.assertEqual(meta, {"codec": "avc1.42001E",
                                "width": 1280, "height": 720})
        high = parse_h264_sps(make_sps(720, 1280, 100, 40))
        self.assertEqual(high["codec"], "avc1.640028")
        self.assertEqual((high["width"], high["height"]), (720, 1280))
        self.assertIsNone(parse_h264_sps(b"not a video"))


class ScrcpySourceTest(unittest.TestCase):
    def test_prepare_server_file_extracts_classes_dex_from_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "scrcpy-server.jar"
            plain = root / "scrcpy-server.dex"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("classes.dex", b"dex\n035\x00FAKE")
            plain.write_bytes(b"dex\n035\x00RAW")
            path, cleanup = ScrcpySource._prepare_server_file(str(plain))
            self.assertEqual(path, str(plain))
            self.assertIsNone(cleanup)
            path, cleanup = ScrcpySource._prepare_server_file(str(archive))
            try:
                self.assertEqual(Path(path).read_bytes(),
                                 b"dex\n035\x00FAKE")
            finally:
                Path(path).unlink()
            self.assertEqual(path, cleanup)

    def test_read_loop_parses_scrcpy_meta_and_packets(self):
        config = SimpleNamespace(
            adb_path="adb", scrcpy_version="3.1",
            screen_max_fps=15, screen_max_size=640,
            screen_bitrate=500000)
        source = ScrcpySource("192.0.2.10:5555",
                              {"fps": 5, "max_size": 640}, config)
        frames = []
        ended = []
        source._on_frame = lambda data, key, pts: frames.append(
            (data, key, pts))
        source._on_end = lambda error: ended.append(error)
        server_sock, client_sock = socket.socketpair()
        source._sock = client_sock
        thread = threading.Thread(target=source._read_loop, daemon=True)
        thread.start()
        sps = make_sps(640, 360, 66, 31)

        def packet(flags, payload):
            return (flags.to_bytes(8, "big")
                    + len(payload).to_bytes(4, "big") + payload)

        stream = (
            b"\x00" + b"JER-AN20".ljust(64, b"\x00")
            + b"h264" + (640).to_bytes(4, "big")
            + (360).to_bytes(4, "big")
            + packet(1 << 63, sps)
            + packet(1 << 62 | 1234, b"\x00\x00\x00\x01\x65KEY")
            + packet(5678, b"\x00\x00\x00\x01\x41DELTA"))
        server_sock.sendall(stream)
        self.assertTrue(source._meta_event.wait(2.0))
        time.sleep(0.2)
        server_sock.close()
        thread.join(timeout=2.0)
        client_sock.close()
        self.assertIsNotNone(source._meta)
        self.assertEqual(source._meta["codec"], "avc1.42001F")
        self.assertEqual(source._meta["width"], 640)
        self.assertEqual(source._meta["height"], 352)
        self.assertEqual(source._meta["fps"], 5)
        self.assertEqual(frames[0][0], sps + b"\x00\x00\x00\x01\x65KEY")
        self.assertTrue(frames[0][1])
        self.assertEqual(frames[0][2], 1234)
        self.assertFalse(frames[1][1])
        self.assertEqual(frames[1][2], 5678)
        self.assertTrue(ended)


class ScreenIntegrationTest(unittest.TestCase):
    """真实回环连接：Hub → AgentServer → AgentClient → ScreenManager。"""

    def test_hub_starts_and_stops_single_agent_source(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        store = ControlStore(root / "control.db")
        _, token = store.create_agent_with_token("agent", agent_id="a1")
        store.add_device("serial:D1", "a1", address="192.0.2.10:5555",
                         connection_status="online")
        server = AgentServer(store, "127.0.0.1", 0).start()
        backend = ScreenBackend()
        config = AgentConfig(
            agent_id="a1", token=token, server_host="127.0.0.1",
            server_port=server.port, discover_usb=False,
            run_root=str(root / "attempts"), state_root=str(root / "state"),
            incident_root=str(root / "incidents"))
        client = AgentClient(config, backend)
        FakeSource.created = []
        client.screens.source_factory = lambda address, options: FakeSource(
            address, options)
        client.connect()
        hub = ScreenHub(store, server, reaper=False)
        try:
            self.assertTrue(wait_until(
                lambda: server.is_connected("a1")))
            meta, sub1 = hub.subscribe("serial:D1")
            _, sub2 = hub.subscribe("serial:D1")
            self.assertEqual(meta["width"], 640)
            source = FakeSource.created[0]
            source.emit(b"keydata", True, 1)
            self.assertTrue(wait_until(
                lambda: sub1.queue.qsize() >= 1 and sub2.queue.qsize() >= 1))
            hub.unsubscribe("serial:D1", sub1)
            self.assertFalse(source.stopped)
            hub.unsubscribe("serial:D1", sub2)
            self.assertTrue(wait_until(lambda: source.stopped))
            self.assertTrue(wait_until(
                lambda: client.screens.active_count() == 0))
        finally:
            hub.shutdown()
            client.screens.shutdown()
            client.close()
            server.stop()
            store.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
