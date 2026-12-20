# -*- coding: utf-8 -*-
"""系统页接口：版本、代理兼容、迁移备份、保留设置和存储概况。"""
import json
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tests.test_device_management import WebClient

from coinpilot.control import ControlStore
from coinpilot.control.compat import current_catalog_version
from coinpilot.control.db import LATEST_SCHEMA_VERSION
from coinpilot.control.log_store import LogStore
from coinpilot.control.web_server import WebApp, create_http_server
from coinpilot.version import APP_VERSION, BUILD_ID


class SystemPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.store.create_user("admin", "secret123")
        self.store.create_agent_with_token("linux-1", agent_id="a1")
        capabilities = {"jobs": True, "catalog_version": current_catalog_version()}
        self.store.update_agent_heartbeat(
            "a1", version="1.2.3", protocol_version=1,
            capabilities=capabilities, status="online")
        self.store.create_agent("old-agent", agent_id="a2")
        self.log_store = LogStore(self.root / "logs")
        self.log_store.accept_chunk("a1", {
            "attempt_id": "att-1", "start_seq": 1, "end_seq": 1,
            "entries": [{"seq": 1, "ts": "t", "stream": "output",
                         "text": "hello world"}],
            "gaps": [],
        })
        backup_dir = self.root / "backups"
        backup_dir.mkdir()
        backup = backup_dir / "control-before-v5-20261215-000000.db"
        backup.write_bytes(b"backup")
        self.stop = threading.Event()
        self.app = WebApp(
            self.store, log_store=self.log_store, stop_event=self.stop,
            web_root=Path(__file__).resolve().parents[1] / "web",
            backup_dir=backup_dir,
            retention_config={"log_days": 14.0, "event_days": 90.0,
                              "interval_seconds": 3600.0})
        self.httpd = create_http_server(self.app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.web = WebClient(self.port)

    def tearDown(self):
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)
        self.store.close()
        self.tmp.cleanup()

    def login(self):
        status, data = self.web.request(
            "POST", "/api/login",
            {"username": "admin", "password": "secret123"})
        self.assertEqual(status, 200)
        self.web.csrf = data["csrf_token"]

    def test_system_requires_login_and_returns_summary(self):
        status, data = self.web.request("GET", "/api/system")
        self.assertEqual(status, 401)
        self.login()
        status, data = self.web.request("GET", "/api/system")
        self.assertEqual(status, 200, data)
        version = data["version"]
        self.assertEqual(version["app_version"], APP_VERSION)
        self.assertEqual(version["build_id"], BUILD_ID)
        self.assertEqual(version["schema_latest"], LATEST_SCHEMA_VERSION)
        self.assertEqual(
            version["schema_version"],
            self.store.list_migrations()[-1]["version"])
        self.assertEqual(len(data["migrations"]), version["schema_version"])

        agents = {item["id"]: item for item in data["agents"]}
        self.assertTrue(agents["a1"]["compatible"])
        self.assertEqual(agents["a1"]["version"], "1.2.3")
        self.assertFalse(agents["a2"]["compatible"])
        self.assertTrue(agents["a2"]["upgrade_reasons"])

        self.assertEqual(len(data["backups"]), 1)
        self.assertEqual(data["backups"][0]["name"],
                         "control-before-v5-20261215-000000.db")
        self.assertEqual(data["backups"][0]["bytes"], 6)
        self.assertTrue(data["backups"][0]["modified_at"])

        self.assertEqual(data["retention"]["log_days"], 14.0)
        self.assertEqual(data["retention"]["event_days"], 90.0)
        storage = data["storage"]
        self.assertGreater(storage["database_bytes"], 0)
        self.assertEqual(storage["logs"]["attempts"], 1)
        self.assertGreater(storage["logs"]["bytes"], 0)

    def test_page_has_system_navigation(self):
        status, body, headers = self._get_text("/")
        self.assertEqual(status, 200)
        self.assertIn('data-view="system"', body)
        self.assertIn("系统", body)
        self.assertIn('data-view="about"', body)
        self.assertIn("关于本站", body)

    def test_about_requires_login_and_returns_version_and_changelog(self):
        status, _ = self.web.request("GET", "/api/about")
        self.assertEqual(status, 401)
        self.login()
        status, data = self.web.request("GET", "/api/about")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["name"], "CoinPilot")
        self.assertEqual(data["version"]["version"], APP_VERSION)
        self.assertEqual(data["version"]["app_version"], APP_VERSION)
        self.assertIn("date", data["version"])
        self.assertIn("seq", data["version"])
        self.assertIn("commit", data["version"])
        self.assertIn("api_version", data["version"])
        self.assertTrue(data["changelog"])
        for day in data["changelog"]:
            self.assertRegex(day["date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertTrue(day["items"])

    def _get_text(self, path):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return (response.status,
                    response.read().decode("utf-8"),
                    dict(response.getheaders()))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
