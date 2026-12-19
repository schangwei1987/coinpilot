# -*- coding: utf-8 -*-
"""失败附件：代理上传、控制面归档、网页读取和保留清理。"""
import base64
import http.client
import json
import sys
import tempfile
import threading
import textwrap
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.test_device_management import WebClient

from coinpilot.agent.client import AgentClient
from coinpilot.agent.config import AgentConfig
from coinpilot.agent.jobs import AgentJobManager
from coinpilot.control import ControlStore
from coinpilot.control.agent_server import AgentServer
from coinpilot.control.attachment_store import (MAX_ATTACHMENT_BYTES,
                                                AttachmentStore)
from coinpilot.control.log_store import LogStore
from coinpilot.control.retention import RetentionManager
from coinpilot.control.web_server import WebApp, create_http_server


ADDRESS = "192.0.2.10:5555"
DEVICE_ID = "serial:ATTDEVICE"

FAKE_JOB = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path
    job_path = Path(sys.argv[sys.argv.index("--job-file") + 1])
    run_dir = job_path.parent
    job = json.loads(job_path.read_text(encoding="utf-8"))
    incident_root = Path(job["runtime"]["incident_dir"])
    out = incident_root / "20261215-000001_phone_app_task_1"
    out.mkdir(parents=True, exist_ok=True)
    (out / "screen_before.png").write_bytes(b"\\x89PNGFAKEIMAGE")
    (out / "incident.json").write_text(
        json.dumps({"reason": "stuck"}, ensure_ascii=False), encoding="utf-8")
    result = {"schema": 1, "job_id": job["job_id"],
              "attempt_id": job["attempt_id"], "status": "failed",
              "error": "stuck", "steps": [{"outcome": "failed",
              "attempted": True, "may_have_side_effects": True}]}
    tmp = run_dir / "result.json.tmp"
    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, run_dir / "result.json")
    print("job finished", flush=True)
''').lstrip()


class FakeBackend:
    def __init__(self):
        self.states = {ADDRESS: "device"}
        self.identities = {ADDRESS: DEVICE_ID}

    def list_devices(self):
        return dict(self.states)

    def read_identity(self, serial):
        return self.identities.get(serial)


def wait_until(predicate, timeout=6.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class AttachmentUploadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / "fake_job.py"
        self.script.write_text(FAKE_JOB, encoding="utf-8")
        self.store = ControlStore(self.root / "control.db")
        _, self.token = self.store.create_agent_with_token(
            "linux-1", agent_id="a1")
        self.store.add_device(DEVICE_ID, "a1", address=ADDRESS,
                              connection_status="online")
        self.job = self.store.create_job(
            DEVICE_ID, {"tasks": [{"app": "fake", "task": "fake",
                                   "params": {}}]}, job_id="job-att")
        dispatched = self.store.dispatch_next("a1", device_id=DEVICE_ID)
        self.attempt = dispatched["attempt"]
        self.store.accept_attempt(
            self.attempt["id"], self.attempt["lease_token"])
        self.log_store = LogStore(self.root / "logs")
        self.attachments = AttachmentStore(self.root / "logs", self.store)
        self.server = AgentServer(
            self.store, "127.0.0.1", 0,
            heartbeat_interval=60.0, inventory_interval=60.0,
            log_store=self.log_store,
            attachment_store=self.attachments).start()
        self.backend = FakeBackend()
        config = AgentConfig(
            agent_id="a1", token=self.token,
            server_host="127.0.0.1", server_port=self.server.port,
            discover_usb=False, connect_timeout=2.0, request_timeout=3.0,
            heartbeat_interval=60.0, inventory_interval=60.0,
            run_root=str(self.root / "attempts"),
            state_root=str(self.root / "device-state"),
            incident_root=str(self.root / "incidents"),
            log_spool_max_lines=1000, log_spool_max_bytes=1024 * 1024,
            log_chunk_lines=50, log_flush_interval=0.05,
            cancel_grace_seconds=1.0)
        self.client = AgentClient(config, self.backend)
        self.client.jobs = AgentJobManager(
            self.client, config, self.backend,
            command_builder=lambda path: [sys.executable, str(self.script),
                                          "--job-file", str(path)])
        self.client.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1")))

    def tearDown(self):
        self.client.jobs.shutdown()
        self.client.close()
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def test_job_failure_uploads_incident_files_and_cleans_staging(self):
        payload = {
            "job_id": self.job["id"],
            "attempt_id": self.attempt["id"],
            "device": {"id": DEVICE_ID, "address": ADDRESS},
            "resume": "continue",
            "tasks": [{"app": "fake", "task": "fake", "params": {}}],
        }
        started = self.server.start_job("a1", payload)
        self.assertTrue(started["accepted"])
        self.assertTrue(wait_until(
            lambda: self.server.get_job_result(self.attempt["id"])
            is not None))
        result = self.server.get_job_result(self.attempt["id"])
        self.assertEqual(result["outcome"], "failed")

        rows = self.store.list_attachments(self.attempt["id"])
        self.assertEqual(len(rows), 2)
        by_name = {row["file_name"]: row for row in rows}
        self.assertEqual(by_name["screen_before.png"]["content_type"],
                         "image/png")
        self.assertEqual(by_name["incident.json"]["content_type"],
                         "application/json")
        self.assertEqual(by_name["screen_before.png"]["incident_id"],
                         "20261215-000001_phone_app_task_1")
        self.assertEqual(
            self.attachments.read_content(by_name["screen_before.png"]),
            b"\x89PNGFAKEIMAGE")
        self.assertEqual(
            self.attachments.read_content(by_name["incident.json"]),
            b'{"reason": "stuck"}')
        # 确认后清理代理侧现场文件。
        self.assertTrue(wait_until(
            lambda: not (self.root / "incidents").exists()
            or not any((self.root / "incidents").rglob("screen_before.png"))))
        events = [e["kind"] for e in self.store.list_events(
            job_id=self.job["id"])]
        self.assertIn("attachment_received", events)
        self.assertTrue(wait_until(
            lambda: self.client.jobs.active_count() == 0))

    def test_existing_incident_files_are_not_reuploaded(self):
        root = self.client.jobs._device_incident_dir(DEVICE_ID)
        old = root / "20261214-000001_old"
        old.mkdir(parents=True)
        (old / "screen_before.png").write_bytes(b"OLD")
        self.server.start_job("a1", {
            "job_id": self.job["id"], "attempt_id": self.attempt["id"],
            "device": {"id": DEVICE_ID, "address": ADDRESS},
            "resume": "continue",
            "tasks": [{"app": "fake", "task": "fake", "params": {}}],
        })
        self.assertTrue(wait_until(
            lambda: self.server.get_job_result(self.attempt["id"])
            is not None))
        names = [row["file_name"]
                 for row in self.store.list_attachments(self.attempt["id"])]
        self.assertEqual(sorted(names), ["incident.json", "screen_before.png"])
        row = next(r for r in self.store.list_attachments(self.attempt["id"])
                   if r["file_name"] == "screen_before.png")
        self.assertEqual(
            self.attachments.read_content(row), b"\x89PNGFAKEIMAGE")
        self.assertTrue((old / "screen_before.png").exists())


class AttachmentStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        _, self.token = self.store.create_agent_with_token(
            "linux-1", agent_id="a1")
        self.store.add_device("dev", "a1", address="addr",
                              connection_status="online")
        self.store.create_job(
            "dev", {"tasks": [{"app": "fake", "task": "fake",
                               "params": {}}]}, job_id="j1")
        attempt = self.store.dispatch_next(
            "a1", device_id="dev")["attempt"]
        self.attempt = self.store.accept_attempt(
            attempt["id"], attempt["lease_token"])
        self.attachments = AttachmentStore(self.root / "logs", self.store)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def payload(self, content=b"hello", **overrides):
        data = {
            "attempt_id": self.attempt["id"],
            "incident_id": "inc-1",
            "relative_path": "screen_before.png",
            "file_name": "screen_before.png",
            "content_base64": base64.b64encode(content).decode("ascii"),
        }
        data.update(overrides)
        return data

    def test_accept_is_idempotent_and_rejects_bad_input(self):
        first = self.attachments.accept("a1", self.payload())
        second = self.attachments.accept("a1", self.payload())
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.store.list_attachments(self.attempt["id"])),
                         1)
        with self.assertRaises(Exception):
            self.attachments.accept("a1", self.payload(
                content=b"changed"))
        with self.assertRaises(Exception):
            self.attachments.accept("a1", self.payload(
                relative_path="../../etc/passwd"))
        with self.assertRaises(Exception):
            self.attachments.accept("a1", self.payload(incident_id="../x"))
        with self.assertRaises(Exception):
            self.attachments.accept("a1", self.payload(
                content_base64="not-base64"))
        oversized = base64.b64encode(
            b"x" * (MAX_ATTACHMENT_BYTES + 1)).decode("ascii")
        with self.assertRaises(Exception):
            self.attachments.accept("a1", self.payload(
                content_base64=oversized))

    def test_accept_rejects_other_agent(self):
        self.store.create_agent("other", agent_id="a2")
        with self.assertRaises(Exception):
            self.attachments.accept("a2", self.payload())

    def test_web_download_requires_login_and_returns_content(self):
        ack = self.attachments.accept("a1", self.payload(b"PNGDATA"))
        incident_meta = {
            "reason": "stuck", "suffix": "before", "recoveries": 2,
            "app": "kuaishou", "task": "看广告得金币", "status": "failed",
            "attempt": 3, "module": {"module": "task_center"},
        }
        self.attachments.accept("a1", self.payload(
            json.dumps(incident_meta, ensure_ascii=False).encode("utf-8"),
            relative_path="incident.json", file_name="incident.json",
            content_type="application/json"))
        # 另一个事故现场的 incident.json 损坏，不能影响接口返回。
        self.attachments.accept("a1", self.payload(
            b"not-json", incident_id="inc-2",
            relative_path="incident.json", file_name="incident.json",
            content_type="application/json"))
        stop = threading.Event()
        app = WebApp(
            self.store, stop_event=stop,
            web_root=Path(__file__).resolve().parents[1] / "web",
            attachment_store=self.attachments)
        httpd = create_http_server(app, "127.0.0.1", 0)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            web = WebClient(port)
            status, _ = web.request("GET", f"/api/attachments/{ack['id']}/content")
            self.assertEqual(status, 401)
            status, _ = web.request(
                "POST", "/api/login",
                {"username": "admin", "password": "wrong"})
            self.store.create_user("admin", "secret123")
            status, data = web.request(
                "POST", "/api/login",
                {"username": "admin", "password": "secret123"})
            self.assertEqual(status, 200)
            status, _ = web.request(
                "POST", "/api/login",
                {"username": "admin", "password": "secret123"})
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("GET", f"/api/attachments/{ack['id']}/content",
                             headers={"Cookie": web.cookie})
                response = conn.getresponse()
                body = response.read()
                self.assertEqual(response.status, 200)
                self.assertEqual(body, b"PNGDATA")
                self.assertEqual(response.getheader("Content-Type"),
                                 "image/png")
                self.assertIn("screen_before.png",
                              response.getheader("Content-Disposition"))
            finally:
                conn.close()
            status, data = web.request(
                "GET", f"/api/attempts/{self.attempt['id']}/attachments")
            self.assertEqual(status, 200)
            self.assertEqual(len(data["attachments"]), 3)
            incidents = {item["incident_id"]: item
                         for item in data["incidents"]}
            self.assertEqual(set(incidents), {"inc-1", "inc-2"})
            self.assertEqual(incidents["inc-1"]["file_count"], 2)
            self.assertEqual(incidents["inc-1"]["reason"], "stuck")
            self.assertEqual(incidents["inc-1"]["suffix"], "before")
            self.assertEqual(incidents["inc-1"]["recoveries"], 2)
            self.assertEqual(incidents["inc-1"]["module"], "task_center")
            self.assertEqual(incidents["inc-1"]["task"], "看广告得金币")
            self.assertEqual(incidents["inc-2"]["file_count"], 1)
            self.assertNotIn("reason", incidents["inc-2"])
            status, data = web.request(
                "GET", f"/api/jobs/{self.store.get_attempt(self.attempt['id'])['job_id']}")
            self.assertEqual(status, 200)
            attempt = data["job"]["attempts"][0]
            self.assertEqual(len(attempt["attachments"]), 3)
            job_incidents = {item["incident_id"]: item
                             for item in attempt["incidents"]}
            self.assertEqual(set(job_incidents), {"inc-1", "inc-2"})
            self.assertEqual(job_incidents["inc-1"]["reason"], "stuck")
            self.assertEqual(job_incidents["inc-1"]["attempt"], 3)
            self.assertEqual(job_incidents["inc-1"]["status"], "failed")
            status, _ = web.request("GET", "/api/attachments/missing/content")
            self.assertEqual(status, 404)
        finally:
            stop.set()
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2.0)

    def test_retention_removes_expired_attachments_only(self):
        self.attachments.accept("a1", self.payload(b"old"))
        attempt_id = self.attempt["id"]
        old = datetime(2026, 1, 1, tzinfo=timezone.utc)
        key = self.store.get_attempt(attempt_id)["lease_token"]
        self.store.start_attempt(attempt_id, key, now=old)
        self.store.finish_attempt(attempt_id, key, "failed", error="boom",
                                  now=old + timedelta(seconds=5))
        manager = RetentionManager(
            self.store, LogStore(self.root / "logs"), retention_days=14,
            event_retention_days=90)
        summary = manager.run_once(now=datetime(2026, 12, 15,
                                                tzinfo=timezone.utc))
        self.assertEqual(self.store.list_attachments(attempt_id), [])
        self.assertEqual(summary["attachments_removed"], 1)


if __name__ == "__main__":
    unittest.main()
