# -*- coding: utf-8 -*-
"""部署收尾：迁移前备份、保留清理和代理版本兼容。"""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coinpilot.control import ControlStore
from coinpilot.control.compat import (agent_compatible,
                                      current_catalog_version)
from coinpilot.control.db import (LATEST_SCHEMA_VERSION, connect,
                                  current_schema_version)
from coinpilot.control.dispatcher import ControlDispatcher
from coinpilot.control.log_store import LogStore
from coinpilot.control.retention import RetentionManager
from coinpilot.control.server import _backup_before_migration

UTC = timezone.utc
SNAPSHOT = {"tasks": [{"app": "kuaishou", "task": "walk-coin",
                       "params": {}}]}


class FakeServer:
    def __init__(self, connected):
        self.connected = list(connected)
        self.start_calls = 0

    def connected_agent_ids(self):
        return list(self.connected)

    def is_connected(self, agent_id):
        return agent_id in self.connected

    def start_job(self, agent_id, payload, timeout=5.0):
        self.start_calls += 1
        raise AssertionError("不兼容代理不应收到作业")


class RetentionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.log_store = LogStore(self.root / "logs")
        self.store.create_agent("agent", agent_id="a1")
        for device in ("old", "running", "unknown", "recent"):
            self.store.add_device(device, "a1", address=device,
                                  connection_status="online")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _finished_job(self, job_id, device, started, outcome="succeeded"):
        self.store.create_job(device, SNAPSHOT, job_id=job_id, now=started)
        dispatched = self.store.dispatch_next(
            "a1", device_id=device, now=started)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(
            attempt["id"], attempt["lease_token"],
            now=started + timedelta(seconds=1))
        self.store.start_attempt(
            attempt["id"], attempt["lease_token"],
            now=started + timedelta(seconds=2))
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], outcome,
            error="lost" if outcome == "unknown" else "",
            now=started + timedelta(seconds=10))
        self.log_store.accept_chunk("a1", {
            "attempt_id": attempt["id"], "start_seq": 1, "end_seq": 1,
            "entries": [{"seq": 1, "ts": "t", "stream": "output",
                         "text": "line"}],
            "gaps": [],
        })
        return attempt["id"]

    def test_retention_removes_only_expired_terminal_logs_and_events(self):
        old = datetime(2026, 1, 1, tzinfo=UTC)
        recent = datetime(2026, 12, 14, tzinfo=UTC)
        now = datetime(2026, 12, 15, tzinfo=UTC)
        old_attempt = self._finished_job("old-done", "old", old)
        recent_attempt = self._finished_job(
            "recent-done", "recent", recent)

        self.store.create_job("running", SNAPSHOT, job_id="running-job",
                              now=old)
        running = self.store.dispatch_next(
            "a1", device_id="running", now=old)["attempt"]
        self.store.accept_attempt(running["id"], running["lease_token"],
                                  now=old + timedelta(seconds=1))
        self.store.start_attempt(running["id"], running["lease_token"],
                                 now=old + timedelta(seconds=2))
        self.log_store.accept_chunk("a1", {
            "attempt_id": running["id"], "start_seq": 1, "end_seq": 1,
            "entries": [{"seq": 1, "ts": "t", "stream": "output",
                         "text": "running"}], "gaps": [],
        })

        unknown_attempt = self._finished_job(
            "unknown-job", "unknown", old, outcome="unknown")

        manager = RetentionManager(
            self.store, self.log_store, retention_days=14,
            event_retention_days=90)
        summary = manager.run_once(now=now)

        self.assertEqual(self.log_store.read_log("a1", old_attempt), [])
        self.assertEqual(self.log_store.get_meta("a1", old_attempt)
                         ["acked_seq"], 0)
        self.assertTrue(self.log_store.read_log("a1", recent_attempt))
        self.assertTrue(self.log_store.read_log("a1", running["id"]))
        self.assertTrue(self.log_store.read_log("a1", unknown_attempt))
        self.assertGreaterEqual(summary["logs_removed"], 1)
        self.assertGreaterEqual(summary["skipped"], 2)

        remaining = {event["job_id"]
                     for event in self.store.list_events(limit=1000)}
        self.assertNotIn("old-done", remaining)
        self.assertIn("running-job", remaining)
        self.assertIn("unknown-job", remaining)
        self.assertIn("recent-done", remaining)

    def test_delete_attempt_rejects_paths_outside_log_root(self):
        self.assertFalse(self.log_store.delete_attempt("a1", "../../x"))
        self.assertFalse(self.log_store.delete_attempt("a1", "missing"))


class MigrationBackupTest(unittest.TestCase):
    def test_backup_created_only_when_pending_migrations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_db = root / "old.db"
            conn = connect(old_db)
            conn.execute(
                "CREATE TABLE schema_migrations ("
                "version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                "applied_at TEXT NOT NULL)")
            conn.execute(
                "INSERT INTO schema_migrations VALUES (1, 'initial', 't')")
            conn.close()
            backup = _backup_before_migration(old_db, root / "backups")
            self.assertIsNotNone(backup)
            self.assertTrue(backup.exists())
            check = connect(backup)
            try:
                self.assertEqual(current_schema_version(check), 1)
            finally:
                check.close()

            latest_db = root / "latest.db"
            with ControlStore(latest_db):
                pass
            self.assertIsNone(
                _backup_before_migration(latest_db, root / "backups"))
            self.assertEqual(LATEST_SCHEMA_VERSION, 11)


class AgentCompatibilityTest(unittest.TestCase):
    def test_incompatible_agent_is_not_dispatched(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ControlStore(Path(tmp) / "control.db")
            try:
                store.create_agent("legacy", agent_id="old",
                                   version="0.1",
                                   capabilities={"inventory": True})
                store.add_device("d1", "old", address="d1",
                                 connection_status="online")
                store.create_job("d1", SNAPSHOT, job_id="j1")
                server = FakeServer(["old"])
                dispatcher = ControlDispatcher(
                    store, server, lease_seconds=30, startup_grace=0)
                try:
                    self.assertEqual(dispatcher.dispatch_available(), 0)
                    self.assertEqual(server.start_calls, 0)
                    self.assertEqual(store.get_job("j1")["status"], "queued")
                    self.assertEqual(store.list_active_attempts(), [])
                finally:
                    dispatcher.stop()

                compatible = {
                    "capabilities": {
                        "inventory": True, "jobs": True,
                        "catalog_version": current_catalog_version(),
                    },
                }
                self.assertTrue(agent_compatible(compatible))
                self.assertFalse(agent_compatible(
                    {"capabilities": {"jobs": True,
                                      "catalog_version": "wrong"}}))
                self.assertFalse(agent_compatible(
                    {"capabilities": {"inventory": True}}))
            finally:
                store.close()


class DeploymentFilesTest(unittest.TestCase):
    def setUp(self):
        self.deploy = Path(__file__).resolve().parents[1] / "deploy"

    def test_compose_does_not_publish_agent_port_or_public_web_by_default(self):
        compose = (self.deploy / "docker-compose.yml").read_text(
            encoding="utf-8")
        self.assertNotIn("8765:8765", compose)
        self.assertIn(
            "${COINPILOT_WEB_BIND:-127.0.0.1}:${COINPILOT_WEB_PORT:-8080}:8080",
            compose)
        self.assertIn("${COINPILOT_DATA_DIR:-./data}/agent:/var/lib/coinpilot",
                      compose)
        tls = (self.deploy / "docker-compose.tls.yml").read_text(
            encoding="utf-8")
        self.assertIn("--agent-tls-cert", tls)
        self.assertIn("--secure-cookies", tls)
        self.assertIn("nginx", tls)
        usb = (self.deploy / "docker-compose.usb.yml").read_text(
            encoding="utf-8")
        self.assertIn("/dev/bus/usb:/dev/bus/usb", usb)
        nginx = (self.deploy / "nginx" / "coinpilot.conf").read_text(
            encoding="utf-8")
        self.assertIn("proxy_buffering off", nginx)
        self.assertIn("ssl_certificate", nginx)
        self.assertTrue((self.deploy / "README.md").exists())

    def test_server_image_runs_non_root_and_excludes_runtime_data(self):
        dockerfile = (self.deploy / "server" / "Dockerfile").read_text(
            encoding="utf-8")
        self.assertIn("USER coinpilot", dockerfile)
        self.assertIn("VOLUME [\"/data\"]", dockerfile)
        for forbidden in ("COPY configs", "COPY state", "COPY data",
                          "COPY debug", "COPY logs"):
            self.assertNotIn(forbidden, dockerfile)
        agent_dockerfile = (self.deploy / "agent" / "Dockerfile").read_text(
            encoding="utf-8")
        self.assertIn("SCRCPY_VERSION", agent_dockerfile)
        self.assertIn("/usr/local/share/scrcpy/scrcpy-server",
                      agent_dockerfile)
        self.assertIn("HOME=/var/lib/coinpilot", agent_dockerfile)
        self.assertIn("/var/lib/coinpilot/.android", agent_dockerfile)
        self.assertIn("adb", agent_dockerfile)
        template = (self.deploy / "agent" / "agent.docker.toml").read_text(
            encoding="utf-8")
        self.assertIn("allow_insecure = true", template)

    def test_agent_tls_context_requires_both_files(self):
        from coinpilot.control import server as control_server
        parser = control_server.build_parser()
        args = parser.parse_args([
            "--agent-tls-cert", "a.crt", "--agent-tls-key", "a.key"])
        self.assertEqual(args.agent_tls_cert, "a.crt")
        self.assertEqual(args.agent_tls_key, "a.key")
        self.assertIsNone(control_server._agent_ssl_context(None, None))
        with self.assertRaises(ValueError):
            control_server._agent_ssl_context("a.crt", None)
        from unittest import mock
        fake = mock.Mock()
        with mock.patch.object(control_server.ssl, "SSLContext",
                               return_value=fake) as context_cls:
            result = control_server._agent_ssl_context("a.crt", "a.key")
        self.assertIs(result, fake)
        fake.load_cert_chain.assert_called_once_with(
            certfile="a.crt", keyfile="a.key")
        self.assertTrue(context_cls.called)


if __name__ == "__main__":
    unittest.main()
