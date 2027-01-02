# -*- coding: utf-8 -*-
"""Web 接口：登录、CSRF、任务目录、提交幂等、取消、待处理和日志。"""
import base64
import http.client
import json
import queue
import tempfile
import threading
import time
import unittest
from http.cookies import SimpleCookie
from pathlib import Path

from coinpilot.control import ControlStore
from coinpilot.control.log_store import LogStore
from coinpilot.control.compat import current_catalog_version
from coinpilot.control.screen_hub import ScreenUnavailable
from coinpilot.control.web_server import WebApp, create_http_server
from coinpilot.version import APP_VERSION, BUILD_ID


class HttpClient:
    def __init__(self, port):
        self.port = port
        self.cookie = ""
        self.csrf = ""

    def request(self, method, path, body=None, headers=None,
                csrf=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        send_headers = dict(headers or {})
        if self.cookie:
            send_headers["Cookie"] = self.cookie
        if method != "GET" and csrf and self.csrf:
            send_headers["X-CSRF-Token"] = self.csrf
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            send_headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=data, headers=send_headers)
            response = conn.getresponse()
            raw = response.read()
            response_headers = dict(response.getheaders())
            for name, value in response.getheaders():
                if name.lower() == "set-cookie":
                    cookie = SimpleCookie()
                    cookie.load(value)
                    morsel = cookie.get("coinpilot_session")
                    if morsel is not None:
                        self.cookie = (
                            "" if morsel.value == ""
                            else f"coinpilot_session={morsel.value}")
            parsed = None
            if raw:
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except Exception:
                    parsed = raw.decode("utf-8", errors="replace")
            return response.status, parsed, response_headers
        finally:
            conn.close()


class WebServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.store.create_user("admin", "secret123")
        self.log_store = LogStore(self.root / "logs")
        from coinpilot.control.attachment_store import AttachmentStore
        self.attachments = AttachmentStore(self.root / "logs", self.store)
        self.stop = threading.Event()
        self.app = WebApp(
            self.store, log_store=self.log_store,
            attachment_store=self.attachments,
            web_root=Path(__file__).resolve().parents[1] / "web",
            stop_event=self.stop)
        self.httpd = create_http_server(self.app, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.client = HttpClient(self.port)

    def tearDown(self):
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)
        self.store.close()
        self.tmp.cleanup()

    def login(self):
        status, data, _ = self.client.request(
            "POST", "/api/login",
            {"username": "admin", "password": "secret123"})
        self.assertEqual(status, 200)
        self.client.csrf = data["csrf_token"]
        return data

    def add_device(self):
        self.store.create_agent("linux-1", agent_id="a1")
        self.store.add_device(
            "serial:DEV1", "a1", name="phone-1",
            address="192.0.2.10:5555", connection_status="online")

    def test_static_page_and_unauthorized_api(self):
        status, body, headers = self.client.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("coinpilot", body)
        self.assertIn("width=device-width", body)
        self.assertNotIn("__BUILD_ID__", body)
        self.assertIn("app.js?v=" + BUILD_ID, body)
        self.assertIn("plan.js?v=" + BUILD_ID, body)
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("X-Coinpilot-Build"), BUILD_ID)
        status, css, _ = self.client.request("GET", "/style.css")
        self.assertEqual(status, 200)
        self.assertIn("@media (max-width: 720px)", css)
        status, plan_js, _ = self.client.request("GET", "/plan.js")
        self.assertEqual(status, 200)
        self.assertIn("CoinpilotPlan", plan_js)

        status, data, _ = self.client.request("GET", "/api/devices")
        self.assertEqual(status, 401)
        self.assertEqual(data["error"]["code"], "unauthorized")
        status, data, _ = self.client.request(
            "POST", "/api/jobs", {"device_id": "x", "tasks": []})
        self.assertEqual(status, 401)

    def test_login_csrf_and_logout(self):
        status, data, _ = self.client.request(
            "POST", "/api/login",
            {"username": "admin", "password": "wrong"})
        self.assertEqual(status, 401)
        self.assertEqual(data["error"]["code"], "invalid_credentials")

        status, data, headers = self.client.request(
            "POST", "/api/login",
            {"username": "admin", "password": "secret123"})
        self.assertEqual(status, 200)
        self.assertTrue(data["authenticated"])
        cookie_header = headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie_header)
        self.assertIn("SameSite=Strict", cookie_header)
        self.client.csrf = data["csrf_token"]

        status, data, _ = self.client.request("GET", "/api/session")
        self.assertEqual(status, 200)
        self.assertEqual(data["user"]["username"], "admin")
        self.assertEqual(data["build_id"], BUILD_ID)
        self.assertEqual(data["server_version"], APP_VERSION)
        self.add_device()
        status, data, _ = self.client.request("GET", "/api/devices")
        self.assertEqual(status, 200)
        self.assertEqual(data["devices"][0]["id"], "serial:DEV1")

        status, data, _ = self.client.request(
            "POST", "/api/logout", {}, csrf=False)
        self.assertEqual(status, 403)
        self.assertEqual(data["error"]["code"], "csrf_invalid")

        status, _, _ = self.client.request("POST", "/api/logout", {})
        self.assertEqual(status, 200)
        status, _, _ = self.client.request("GET", "/api/devices")
        self.assertEqual(status, 401)

    def test_catalog_submit_idempotency_and_validation(self):
        self.add_device()
        self.login()
        status, catalog, _ = self.client.request("GET", "/api/catalog")
        self.assertEqual(status, 200)
        app = next(item for item in catalog["apps"] if item["key"] == "kuaishou")
        task = next(item for item in app["tasks"] if item["key"] == "walk-coin")
        self.assertIn("max_rounds",
                      [param["name"] for param in task["params"]])

        status, data, _ = self.client.request(
            "POST", "/api/jobs",
            {"device_id": "serial:DEV1",
             "tasks": [{"app": "kuaishou", "task": "walk-coin",
                        "params": {"max_rounds": 3}}]},
            headers={"Idempotency-Key": "submit-1"})
        self.assertEqual(status, 201)
        job_id = data["job"]["id"]
        self.assertEqual(data["job"]["status"], "queued")
        self.assertEqual(data["job"]["created_by"], "admin")
        self.assertEqual(
            data["job"]["plan_snapshot"]["tasks"][0]["params"]["max_rounds"],
            3)

        status, repeated, _ = self.client.request(
            "POST", "/api/jobs",
            {"device_id": "serial:DEV1",
             "tasks": [{"app": "kuaishou", "task": "walk-coin",
                        "params": {"max_rounds": 3}}]},
            headers={"Idempotency-Key": "submit-1"})
        self.assertEqual(status, 201)
        self.assertEqual(repeated["job"]["id"], job_id)
        self.assertEqual(len(self.store.list_jobs()), 1)

        status, data, _ = self.client.request(
            "POST", "/api/jobs",
            {"device_id": "serial:DEV1",
             "tasks": [{"app": "kuaishou", "task": "walk-coin",
                        "params": {"max_rounds": -1}}]},
            headers={"Idempotency-Key": "submit-2"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_params")
        self.assertEqual(len(self.store.list_jobs()), 1)

        status, data, _ = self.client.request(
            "POST", "/api/jobs",
            {"device_id": "serial:DEV1",
             "tasks": [{"app": "kuaishou", "task": "walk-coin"}]})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "idempotency_key_required")

        status, data, _ = self.client.request(
            "POST", f"/api/jobs/{job_id}/cancel", {})
        self.assertEqual(status, 200)
        self.assertEqual(data["job"]["status"], "cancelled")

    def test_device_rename_and_job_list_shows_title_and_device_name(self):
        self.add_device()
        self.login()

        status, data, _ = self.client.request(
            "POST", "/api/devices/serial:DEV1/name", {"name": "客厅手机"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["device"]["name"], "客厅手机")
        self.assertEqual(
            self.store.get_device("serial:DEV1")["name"], "客厅手机")

        status, data, _ = self.client.request(
            "POST", "/api/jobs",
            {"device_id": "serial:DEV1",
             "tasks": [{"app": "kuaishou", "task": "walk-coin"}]},
            headers={"Idempotency-Key": "title-1"})
        self.assertEqual(status, 201, data)
        self.assertEqual(data["job"]["title"], "快手极速版 · 走路赚金币")
        self.assertEqual(data["job"]["device_name"], "客厅手机")
        self.assertEqual(data["job"]["task_count"], 1)
        self.assertEqual(data["job"]["source_label"], "手动")

        status, data, _ = self.client.request("GET", "/api/jobs")
        self.assertEqual(status, 200, data)
        job = data["jobs"][0]
        self.assertEqual(job["title"], "快手极速版 · 走路赚金币")
        self.assertEqual(job["device_name"], "客厅手机")
        self.assertIsNone(data["next_cursor"])

        # 清空名称后回落为空，由前端显示设备编号。
        status, data, _ = self.client.request(
            "POST", "/api/devices/serial:DEV1/name", {"name": ""})
        self.assertEqual(status, 200)
        self.assertEqual(data["device"]["name"], "")

        status, data, _ = self.client.request(
            "POST", "/api/devices/serial:DEV1/name", {"name": "x" * 101})
        self.assertEqual(status, 400)

    def test_jobs_list_is_newest_first_and_supports_cursor_and_status(self):
        self.add_device()
        self.login()
        for index in range(5):
            self.store.create_job(
                "serial:DEV1",
                {"tasks": [{"app": "kuaishou", "task": "walk-coin"}]},
                job_id=f"job-{index}",
                title=f"任务 {index}",
                now=f"2026-12-17T10:0{index}:00+00:00")

        status, data, _ = self.client.request("GET", "/api/jobs?limit=3")
        self.assertEqual(status, 200, data)
        self.assertEqual([job["id"] for job in data["jobs"]],
                         ["job-4", "job-3", "job-2"])
        cursor = data["next_cursor"]
        self.assertIsNotNone(cursor)

        status, data, _ = self.client.request(
            "GET", "/api/jobs?limit=3&before_created_at="
                  + cursor["created_at"] + "&before_id=" + cursor["id"])
        self.assertEqual(status, 200, data)
        self.assertEqual([job["id"] for job in data["jobs"]],
                         ["job-1", "job-0"])
        self.assertIsNone(data["next_cursor"])

        # 状态过滤下推到 SQL：即使 limit 很小也能取到匹配作业。
        self.store.cancel_job("job-0")
        status, data, _ = self.client.request(
            "GET", "/api/jobs?limit=1&status=cancelled")
        self.assertEqual(status, 200, data)
        self.assertEqual([job["id"] for job in data["jobs"]], ["job-0"])

        status, data, _ = self.client.request(
            "GET", "/api/jobs?before_created_at=2026-12-17T10:00:00+00:00")
        self.assertEqual(status, 400)

    def test_devices_aggregate_counts_do_not_scan_all_jobs(self):
        self.add_device()
        self.login()
        for index in range(3):
            self.store.create_job(
                "serial:DEV1",
                {"tasks": [{"app": "kuaishou", "task": "walk-coin"}]},
                job_id=f"job-{index}")
        status, data, _ = self.client.request("GET", "/api/devices")
        self.assertEqual(status, 200, data)
        device = data["devices"][0]
        self.assertEqual(device["queued_jobs"], 3)
        self.assertIsNone(device["active_job"])

        self.store.dispatch_next("a1", device_id="serial:DEV1")
        status, data, _ = self.client.request("GET", "/api/devices")
        device = data["devices"][0]
        self.assertEqual(device["queued_jobs"], 2)
        self.assertEqual(device["active_job"]["id"], "job-0")

    def test_schedule_occurrences_include_device_name(self):
        self.add_device()
        self.login()
        schedule = self.store.create_schedule(
            "早八", "0 8 * * *", "Asia/Shanghai", "device", "serial:DEV1",
            {"tasks": [{"app": "kuaishou", "task": "walk-coin"}]},
            schedule_id="s1")
        self.store.trigger_schedule_occurrence(
            schedule["id"], "2026-12-17T00:00:00+00:00", "serial:DEV1")
        status, data, _ = self.client.request(
            "GET", f"/api/schedules/{schedule['id']}/occurrences")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["occurrences"][0]["device_name"], "phone-1")

        status, data, _ = self.client.request("GET", "/api/jobs")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["jobs"][0]["title"], "早八")
        self.assertEqual(data["jobs"][0]["device_name"], "phone-1")
        self.assertEqual(data["jobs"][0]["source_label"], "定时·早八")

    def test_unknown_result_requires_explicit_resolution(self):
        self.add_device()
        self.login()
        job = self.store.create_job(
            "serial:DEV1",
            {"tasks": [{"app": "kuaishou", "task": "walk-coin"}]})
        dispatched = self.store.dispatch_next(
            "a1", device_id="serial:DEV1", require_online=True)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"])
        self.store.start_attempt(attempt["id"], attempt["lease_token"])
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "unknown",
            error="结果文件缺失")
        self.assertEqual(self.store.get_job(job["id"])["status"], "unknown")

        status, detail, _ = self.client.request(
            "GET", f"/api/jobs/{job['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["job"]["status"], "unknown")
        self.assertEqual(detail["job"]["attempts"][0]["status"], "unknown")

        status, data, _ = self.client.request(
            "POST", f"/api/jobs/{job['id']}/resolve",
            {"decision": "requeue", "note": "核对未执行"})
        self.assertEqual(status, 200)
        self.assertEqual(data["job"]["status"], "queued")
        self.assertIsNone(
            self.store.get_device("serial:DEV1")["blocked_by_job_id"])
        attempts = self.store.list_attempts(job["id"])
        self.assertEqual(attempts[0]["resolution"],
                         "confirmed_not_executed")

        status, data, _ = self.client.request(
            "POST", f"/api/jobs/{job['id']}/resolve",
            {"decision": "abandon"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "conflict")

    def test_templates_groups_batch_submit_and_schedules(self):
        self.store.create_agent("linux-1", agent_id="a1")
        for device_id in ("d1", "d2", "d3"):
            self.store.add_device(device_id, "a1", address=device_id,
                                  connection_status="online")
        self.login()

        status, data, _ = self.client.request(
            "POST", "/api/templates", {
                "name": "组合计划",
                "rounds": 2,
                "task_interval": 0.1,
                "tasks": [
                    {"app": "kuaishou", "task": "walk-coin",
                     "params": {"max_rounds": 2}},
                    {"app": "hema", "task": "daily-signin",
                     "params": {"max_attempts": 2}},
                ],
            })
        self.assertEqual(status, 201, data)
        template = data["template"]
        template_id = template["id"]
        self.assertEqual(template["revision"], 1)
        self.assertEqual(
            len(template["definition"]["plan"]["tasks"]), 2)

        status, old_job, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "d3", "template_id": template_id,
                "resume": "continue",
            }, headers={"Idempotency-Key": "old-snapshot"})
        self.assertEqual(status, 201, old_job)
        old_snapshot = old_job["job"]["plan_snapshot"]

        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template_id}", {
                "name": "组合计划 v2",
                "rounds": 1,
                "tasks": [
                    {"app": "kuaishou", "task": "walk-coin",
                     "params": {"max_rounds": 1}},
                ],
            })
        self.assertEqual(status, 200, data)
        self.assertEqual(data["template"]["revision"], 2)
        updated_template = data["template"]

        status, data, _ = self.client.request(
            "POST", "/api/groups", {
                "name": "一组", "device_ids": ["d1", "d2"]})
        self.assertEqual(status, 201, data)
        group_id = data["group"]["id"]
        status, data, _ = self.client.request(
            "POST", f"/api/groups/{group_id}",
            {"device_ids": ["d1", "d2"]})
        self.assertEqual(status, 200)

        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "group_id": group_id, "template_id": template_id,
                "resume": "fresh",
            }, headers={"Idempotency-Key": "group-submit"})
        self.assertEqual(status, 201, data)
        self.assertIsNone(data["job"])
        self.assertEqual(len(data["jobs"]), 2)
        self.assertEqual(sorted(job["device_id"] for job in data["jobs"]),
                         ["d1", "d2"])
        first_ids = sorted(job["id"] for job in data["jobs"])
        for job in data["jobs"]:
            detail = self.store.get_job(job["id"])
            self.assertEqual(detail["resume"], "fresh")
            self.assertEqual(
                len(detail["plan_snapshot"]["plan"]["tasks"]), 1)

        status, repeated, _ = self.client.request(
            "POST", "/api/jobs", {
                "group_id": group_id, "template_id": template_id,
                "resume": "fresh",
            }, headers={"Idempotency-Key": "group-submit"})
        self.assertEqual(status, 201)
        self.assertEqual(sorted(job["id"] for job in repeated["jobs"]),
                         first_ids)
        self.assertEqual(len(self.store.list_jobs()), 3)

        # 模板更新不影响旧作业快照。
        self.assertEqual(
            len(self.store.get_job(old_job["job"]["id"])["plan_snapshot"]
                ["plan"]["tasks"]), 2)
        self.assertEqual(
            len(old_snapshot["plan"]["tasks"]), 2)

        # 规则预览与调度规则创建使用同一套计算。
        status, preview, _ = self.client.request(
            "POST", "/api/schedules/preview", {
                "cron": "0 8 * * *", "timezone": "Asia/Shanghai",
                "count": 2, "after": "2026-12-14T23:00:00Z",
            })
        self.assertEqual(status, 200, preview)
        self.assertEqual(
            preview["times"],
            ["2026-12-15T08:00:00+08:00",
             "2026-12-16T08:00:00+08:00"])

        status, data, _ = self.client.request(
            "POST", "/api/schedules", {
                "name": "早八", "cron": "0 8 * * *",
                "timezone": "Asia/Shanghai",
                "target_type": "device", "target_id": "d1",
                "template_id": template_id,
                "busy_policy": "queue", "misfire_policy": "skip",
                "grace_seconds": 3600,
            })
        self.assertEqual(status, 201, data)
        schedule = data["schedule"]
        self.assertIsNotNone(schedule["next_fire_at"])
        self.assertEqual(schedule["plan_snapshot"],
                         updated_template["definition"])
        self.assertEqual(
            len(schedule["plan_snapshot"]["plan"]["tasks"]), 1)

        status, data, _ = self.client.request(
            "GET", f"/api/schedules/{schedule['id']}/preview?count=2")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["times"]), 2)

        status, data, _ = self.client.request(
            "POST", f"/api/schedules/{schedule['id']}",
            {"cron": "30 9 * * *", "enabled": False})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["schedule"]["cron"], "30 9 * * *")
        self.assertEqual(data["schedule"]["enabled"], 0)
        self.assertIsNotNone(data["schedule"]["next_fire_at"])

        status, data, _ = self.client.request(
            "GET", f"/api/schedules/{schedule['id']}/occurrences")
        self.assertEqual(status, 200)
        self.assertEqual(data["occurrences"], [])

        status, data, _ = self.client.request(
            "POST", "/api/schedules", {
                "name": "坏规则", "cron": "61 * * * *",
                "timezone": "Asia/Shanghai",
                "target_type": "device", "target_id": "d1",
                "template_id": template_id,
            })
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_schedule")

    def test_schedule_multi_cron_api(self):
        self.add_device()
        self.login()
        status, data, _ = self.client.request(
            "POST", "/api/templates", {
                "name": "模板多时间点", "rounds": 1,
                "tasks": [{"app": "kuaishou", "task": "walk-coin"}],
            })
        self.assertEqual(status, 201, data)
        template_id = data["template"]["id"]

        # 预览支持 crons 数组：合并排序，停用项不参与。
        status, data, _ = self.client.request(
            "POST", "/api/schedules/preview", {
                "crons": [
                    {"cron": "0 8 * * *", "enabled": True},
                    {"cron": "0 20 * * *", "enabled": False},
                    {"cron": "30 12 * * *", "enabled": True},
                ],
                "timezone": "Asia/Shanghai", "count": 3,
                "after": "2026-12-14T23:00:00Z",
            })
        self.assertEqual(status, 200, data)
        self.assertEqual(data["times"], [
            "2026-12-15T08:00:00+08:00",
            "2026-12-15T12:30:00+08:00",
            "2026-12-16T08:00:00+08:00"])

        status, data, _ = self.client.request(
            "POST", "/api/schedules", {
                "name": "多时间点", "crons": [
                    {"cron": "0 8 * * *", "enabled": True},
                    {"cron": "0 20 * * *", "enabled": False},
                    {"cron": "30 12 * * *", "enabled": True},
                ],
                "timezone": "Asia/Shanghai",
                "target_type": "device", "target_id": "serial:DEV1",
                "template_id": template_id,
            })
        self.assertEqual(status, 201, data)
        schedule = data["schedule"]
        self.assertEqual(schedule["cron"],
                         "0 8 * * *\n# 0 20 * * *\n30 12 * * *")

        # 全部时间点停用被拒绝。
        status, data, _ = self.client.request(
            "POST", f"/api/schedules/{schedule['id']}", {
                "crons": [{"cron": "0 8 * * *", "enabled": False}],
            })
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_schedule")

        # 多行里的非法行给出所在行号。
        status, data, _ = self.client.request(
            "POST", f"/api/schedules/{schedule['id']}", {
                "cron": "0 8 * * *\n61 * * * *",
            })
        self.assertEqual(status, 400)
        self.assertIn("第 2 行", data["error"]["message"])

        # 改回单条表达式后，规则预览仍可用。
        status, data, _ = self.client.request(
            "POST", f"/api/schedules/{schedule['id']}", {
                "crons": [{"cron": "0 8 * * *", "enabled": True}],
            })
        self.assertEqual(status, 200, data)
        self.assertEqual(data["schedule"]["cron"], "0 8 * * *")
        status, data, _ = self.client.request(
            "GET", f"/api/schedules/{schedule['id']}/preview?count=2")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["times"]), 2)

    def test_crud_delete_copy_archive_users_and_backup(self):
        self.add_device()
        self.login()
        status, data, _ = self.client.request(
            "POST", "/api/templates", {
                "name": "模板一", "rounds": 1,
                "tasks": [{"app": "kuaishou", "task": "walk-coin"}],
            })
        self.assertEqual(status, 201, data)
        template_id = data["template"]["id"]

        # 仅改名不递增修订号。
        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template_id}", {"name": "模板一改"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["template"]["revision"], 1)
        self.assertEqual(data["template"]["name"], "模板一改")

        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template_id}/copy", {})
        self.assertEqual(status, 201, data)
        copied_id = data["template"]["id"]
        self.assertEqual(data["template"]["name"], "模板一改 副本")
        status, data, _ = self.client.request(
            "POST", f"/api/templates/{copied_id}/delete", {})
        self.assertEqual(status, 200, data)

        status, data, _ = self.client.request(
            "POST", "/api/groups", {"name": "一组", "device_ids": ["serial:DEV1"]})
        self.assertEqual(status, 201, data)
        group_id = data["group"]["id"]
        status, data, _ = self.client.request(
            "POST", "/api/schedules", {
                "name": "早八", "cron": "0 8 * * *",
                "timezone": "Asia/Shanghai", "target_type": "device",
                "target_id": "serial:DEV1", "template_id": template_id,
                "resume": "fresh",
            })
        self.assertEqual(status, 201, data)
        schedule_id = data["schedule"]["id"]
        self.assertEqual(data["schedule"]["resume"], "fresh")
        # 被定时规则引用的模板/设备组不能删除。
        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template_id}/delete", {})
        self.assertEqual(status, 400)
        self.assertIn("定时规则", data["error"]["message"])
        status, data, _ = self.client.request(
            "POST", f"/api/groups/{group_id}/delete", {})
        self.assertEqual(status, 200, data)

        # 删除定时规则后模板可删除，历史触发记录仍可读取。
        self.store.trigger_schedule_occurrence(
            schedule_id, "2026-12-17T00:00:00+00:00", "serial:DEV1")
        status, data, _ = self.client.request(
            "POST", f"/api/schedules/{schedule_id}/delete", {})
        self.assertEqual(status, 200, data)
        status, data, _ = self.client.request("GET", "/api/schedules")
        self.assertEqual(data["schedules"], [])
        status, data, _ = self.client.request(
            "GET", f"/api/schedules/{schedule_id}/occurrences")
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["occurrences"]), 1)
        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template_id}/delete", {})
        self.assertEqual(status, 200, data)

        # 手动提交优先级。
        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1", "priority": 7,
                "tasks": [{"app": "kuaishou", "task": "walk-coin"}],
            }, headers={"Idempotency-Key": "prio-1"})
        self.assertEqual(status, 201, data)
        self.assertEqual(self.store.get_job(data["job"]["id"])["priority"], 7)

        # 有未完成作业时不能删除设备；取消后可归档，并支持恢复。
        status, data, _ = self.client.request(
            "POST", "/api/devices/serial:DEV1/delete", {})
        self.assertEqual(status, 400)
        job_id = data["error"] and None
        jobs = self.store.list_jobs(device_id="serial:DEV1")
        for job in jobs:
            if job["status"] == "queued":
                self.store.cancel_job(job["id"])
        status, data, _ = self.client.request(
            "POST", "/api/devices/serial:DEV1/delete", {})
        self.assertEqual(status, 200, data)
        self.assertIsNotNone(data["device"]["archived_at"])
        status, data, _ = self.client.request("GET", "/api/devices")
        self.assertEqual(data["devices"], [])
        status, data, _ = self.client.request(
            "GET", "/api/devices?include_archived=1")
        self.assertEqual(len(data["devices"]), 1)
        status, data, _ = self.client.request(
            "POST", "/api/devices/serial:DEV1/restore", {})
        self.assertEqual(status, 200, data)
        self.assertIsNone(data["device"]["archived_at"])

        # 用户管理：列表、新建、重置密码、踢下线。
        status, data, _ = self.client.request("GET", "/api/users")
        self.assertEqual(status, 200, data)
        self.assertEqual([u["username"] for u in data["users"]], ["admin"])
        status, data, _ = self.client.request(
            "POST", "/api/users", {"username": "bob", "password": "pw123456"})
        self.assertEqual(status, 201, data)
        bob = HttpClient(self.port)
        status, data, _ = bob.request(
            "POST", "/api/login",
            {"username": "bob", "password": "pw123456"})
        self.assertEqual(status, 200, data)
        status, data, _ = self.client.request(
            "POST", "/api/users/bob/kick", {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["result"]["revoked"], 1)
        status, _, _ = bob.request("GET", "/api/session")
        self.assertEqual(status, 200)
        status, data, _ = self.client.request(
            "POST", "/api/users/bob/password", {"password": "newpass789"})
        self.assertEqual(status, 200, data)

        # 系统页立即备份。
        status, data, _ = self.client.request(
            "POST", "/api/system/backup", {})
        self.assertEqual(status, 201, data)
        backup_name = data["backup"]["name"]
        backup_path = Path(self.app.store.path).parent / "backups" / backup_name
        self.assertTrue(backup_path.exists())

    def test_screenshot_endpoint_auth_cache_and_failure_isolation(self):
        self.add_device()
        self.store.add_device("serial:DEV2", "a1", name="phone-2",
                              address="192.0.2.11:5555",
                              connection_status="online")
        calls = []
        failing = {"value": False}

        def provider(device_id):
            calls.append(device_id)
            if failing["value"]:
                raise RuntimeError("agent offline")
            return {
                "image_base64": base64.b64encode(b"FAKEJPEG").decode("ascii"),
                "mime_type": "image/jpeg",
                "captured_at": "2026-12-14T10:00:00+08:00",
            }

        self.app.screenshot_provider = provider
        status, data, _ = self.client.request(
            "GET", "/api/devices/serial:DEV1/screenshot")
        self.assertEqual(status, 401)
        self.assertEqual(data["error"]["code"], "unauthorized")

        self.login()
        status, body, headers = self.client.request(
            "GET", "/api/devices/serial:DEV1/screenshot")
        self.assertEqual(status, 200)
        self.assertEqual(body, "FAKEJPEG")
        self.assertEqual(headers.get("Content-Type"), "image/jpeg")
        self.assertEqual(headers.get("X-Screenshot-Cached"), "0")
        self.assertEqual(headers.get("X-Screenshot-Captured-At"),
                         "2026-12-14T10:00:00+08:00")
        self.assertEqual(calls, ["serial:DEV1"])

        # 取图失败时返回上次截图和原获取时间，不改变设备在线状态。
        failing["value"] = True
        status, body, headers = self.client.request(
            "GET", "/api/devices/serial:DEV1/screenshot")
        self.assertEqual(status, 200)
        self.assertEqual(body, "FAKEJPEG")
        self.assertEqual(headers.get("X-Screenshot-Cached"), "1")
        self.assertEqual(headers.get("X-Screenshot-Captured-At"),
                         "2026-12-14T10:00:00+08:00")
        self.assertEqual(
            self.store.get_device("serial:DEV1")["connection_status"],
            "online")

        # 从未成功取到画面的设备返回明确错误。
        status, data, _ = self.client.request(
            "GET", "/api/devices/serial:DEV2/screenshot")
        self.assertEqual(status, 503)
        self.assertEqual(data["error"]["code"], "screenshot_unavailable")

        status, data, _ = self.client.request(
            "GET", "/api/devices/missing/screenshot")
        self.assertEqual(status, 404)

    def test_screen_stream_ndjson_meta_frames_and_end(self):
        self.add_device()

        class FakeHub:
            def __init__(self):
                self.unsubscribed = []
                self.fail = False

            def subscribe(self, device_id, timeout=None):
                if self.fail:
                    raise ScreenUnavailable("scrcpy 未安装")
                from types import SimpleNamespace
                subscriber = SimpleNamespace(queue=queue.Queue())
                subscriber.queue.put({
                    "type": "frame", "keyframe": True, "pts": 1,
                    "data": base64.b64encode(b"key").decode("ascii")})

                def finish():
                    time.sleep(0.05)
                    subscriber.queue.put({"type": "end", "error": ""})

                threading.Thread(target=finish, daemon=True).start()
                return {
                    "device_id": device_id, "codec": "avc1.42001E",
                    "width": 1280, "height": 720, "fps": 15,
                }, subscriber

            def touch(self, subscriber):
                pass

            def unsubscribe(self, device_id, subscriber):
                self.unsubscribed.append(device_id)

        hub = FakeHub()
        self.app.screen_hub = hub
        unauth = HttpClient(self.port)
        status, data, _ = unauth.request(
            "GET", "/api/devices/serial:DEV1/screen/stream")
        self.assertEqual(status, 401)
        self.assertEqual(data["error"]["code"], "unauthorized")

        self.login()
        status, body, headers = self.client.request(
            "GET", "/api/devices/serial:DEV1/screen/stream")
        self.assertEqual(status, 200)
        self.assertTrue(headers.get("Content-Type", "").startswith(
            "application/x-ndjson"))
        lines = [json.loads(line) for line in body.splitlines() if line]
        self.assertEqual([line["type"] for line in lines],
                         ["meta", "frame", "end"])
        self.assertEqual(lines[0]["codec"], "avc1.42001E")
        self.assertEqual(base64.b64decode(lines[1]["data"]), b"key")
        self.assertEqual(hub.unsubscribed, ["serial:DEV1"])

        hub.fail = True
        status, data, _ = self.client.request(
            "GET", "/api/devices/serial:DEV1/screen/stream")
        self.assertEqual(status, 503)
        self.assertEqual(data["error"]["code"], "screen_unavailable")

    def test_agent_upgrade_flag_and_agents_endpoint(self):
        self.login()
        self.store.create_agent(
            "legacy", agent_id="old", version="0.1",
            capabilities={"inventory": True})
        self.store.add_device("serial:OLD", "old", address="192.0.2.30:5555",
                              connection_status="online")
        self.store.create_agent(
            "new", agent_id="new", version="0.12",
            capabilities={"inventory": True, "jobs": True,
                          "catalog_version": current_catalog_version()})
        self.store.add_device("serial:NEW", "new",
                              address="192.0.2.31:5555",
                              connection_status="online")
        status, data, _ = self.client.request("GET", "/api/agents")
        self.assertEqual(status, 200)
        agents = {item["id"]: item for item in data["agents"]}
        self.assertFalse(agents["old"]["compatible"])
        self.assertTrue(agents["old"]["upgrade_reasons"])
        self.assertTrue(agents["new"]["compatible"])
        self.assertNotIn("token_hash", agents["old"])

        status, data, _ = self.client.request("GET", "/api/devices")
        devices = {item["id"]: item for item in data["devices"]}
        self.assertTrue(devices["serial:OLD"]["agent_upgrade_required"])
        self.assertFalse(devices["serial:NEW"]["agent_upgrade_required"])

    def test_log_and_event_cursor_endpoints(self):
        self.add_device()
        self.login()
        job = self.store.create_job(
            "serial:DEV1",
            {"tasks": [{"app": "kuaishou", "task": "walk-coin"}]})
        dispatched = self.store.dispatch_next(
            "a1", device_id="serial:DEV1", require_online=True)
        attempt = dispatched["attempt"]
        ack = self.log_store.accept_chunk("a1", {
            "attempt_id": attempt["id"],
            "start_seq": 1, "end_seq": 3,
            "entries": [
                {"seq": 1, "ts": "t1", "stream": "output", "text": "第一行"},
                {"seq": 2, "ts": "t2", "stream": "output", "text": "第二行"},
            ],
            "gaps": [{"from": 3, "to": 3}],
        })
        self.assertEqual(ack["acked_seq"], 3)

        status, data, _ = self.client.request(
            "GET", f"/api/attempts/{attempt['id']}/log?after_seq=0")
        self.assertEqual(status, 200)
        self.assertEqual(data["acked_seq"], 3)
        self.assertEqual(data["gaps"], [{"from": 3, "to": 3}])
        self.assertEqual([item["text"] for item in data["entries"]],
                         ["第一行", "第二行"])
        status, data, _ = self.client.request(
            "GET", f"/api/attempts/{attempt['id']}/log?after_seq=1")
        self.assertEqual([item["seq"] for item in data["entries"]], [2])

        status, data, _ = self.client.request(
            "GET", f"/api/events?job_id={job['id']}&after_id=0")
        self.assertEqual(status, 200)
        kinds = [event["kind"] for event in data["events"]]
        self.assertIn("job_created", kinds)
        self.assertIn("job_dispatched", kinds)
        self.assertGreaterEqual(data["last_id"], 1)


    def test_template_snapshot_ids_enabled_expressions_and_state_key(self):
        self.add_device()
        self.login()
        status, data, _ = self.client.request(
            "POST", "/api/templates", {
                "name": "每日日常",
                "rounds": 1,
                "task_interval": "random(5, 15)",
                "tasks": [
                    {"id": "s-video", "app": "kuaishou",
                     "task": "watch-video",
                     "params": {"max_videos": 20,
                                "like_prob": "random(0.2, 0.4)"}},
                    {"id": "s-signin", "app": "hema",
                     "task": "daily-signin", "enabled": False,
                     "params": {}},
                ],
            })
        self.assertEqual(status, 201, data)
        template = data["template"]
        plan = template["definition"]["plan"]
        self.assertEqual(plan["state_key"], "每日日常")
        self.assertEqual(plan["task_interval"], "random(5, 15)")
        self.assertEqual([t["id"] for t in plan["tasks"]],
                         ["s-video", "s-signin"])
        self.assertEqual(plan["tasks"][0]["params"]["like_prob"],
                         "random(0.2, 0.4)")
        self.assertIs(plan["tasks"][1]["enabled"], False)

        # 重名 id 被拒绝。
        status, data, _ = self.client.request(
            "POST", "/api/templates", {
                "name": "重复 id",
                "tasks": [
                    {"id": "dup", "app": "kuaishou", "task": "walk-coin"},
                    {"id": "dup", "app": "kuaishou", "task": "walk-coin"},
                ],
            })
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_params")

        # 只改名不改定义（修订号不变），state_key 也保持创建时的值。
        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template['id']}",
            {"name": "每日日常 改名"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["template"]["revision"], 1)
        plan = data["template"]["definition"]["plan"]
        self.assertEqual(plan["state_key"], "每日日常")

        # 保存时只带部分计划字段也会从原快照补齐其余字段。
        status, data, _ = self.client.request(
            "POST", f"/api/templates/{template['id']}",
            {"rounds": 2, "tasks": plan["tasks"]})
        self.assertEqual(status, 200, data)
        plan = data["template"]["definition"]["plan"]
        self.assertEqual(plan["rounds"], 2)
        self.assertEqual(plan["task_interval"], "random(5, 15)")
        self.assertEqual(plan["state_key"], "每日日常")
        self.assertIs(plan["tasks"][1]["enabled"], False)

    def test_template_export_toml_and_json(self):
        self.add_device()
        self.login()
        status, data, _ = self.client.request(
            "POST", "/api/templates", {
                "name": "导出测试",
                "rounds": 1,
                "task_interval": 5,
                "tasks": [{"id": "s1", "app": "kuaishou",
                           "task": "watch-video",
                           "params": {"max_videos": 20,
                                      "like_prob": "random(0.2, 0.4)"}}],
            })
        self.assertEqual(status, 201, data)
        template = data["template"]
        template_id = template["id"]

        status, body, headers = self.client.request(
            "GET", f"/api/templates/{template_id}/export?format=toml")
        self.assertEqual(status, 200)
        self.assertIn('attachment; filename="', headers["Content-Disposition"])
        self.assertIn("UTF-8''", headers["Content-Disposition"])
        self.assertIn("version = 2", body)
        self.assertIn("[[tasks]]", body)
        self.assertIn('id = "s1"', body)
        self.assertIn('like_prob = "random(0.2, 0.4)"', body)
        import tomllib
        exported = tomllib.loads(body)
        self.assertEqual(exported, template["definition"]["plan"])

        status, body, headers = self.client.request(
            "GET", f"/api/templates/{template_id}/export?format=json")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertEqual(body, template["definition"]["plan"])

        status, data, _ = self.client.request(
            "GET", f"/api/templates/{template_id}/export?format=xml")
        self.assertEqual(status, 400)
        anonymous = HttpClient(self.port)
        status, data, _ = anonymous.request(
            "GET", f"/api/templates/{template_id}/export?format=toml")
        self.assertEqual(status, 401)

    def test_template_import_create_conflict_overwrite_and_invalid(self):
        self.add_device()
        self.login()
        configs = Path(__file__).resolve().parents[1] / "configs"
        daily = (configs / "daily.toml").read_text(encoding="utf-8")
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": daily, "filename": "daily.toml"})
        self.assertEqual(status, 201, data)
        template = data["template"]
        self.assertEqual(template["name"], "每日日常")
        plan = template["definition"]["plan"]
        self.assertEqual(plan["state_key"], "daily")
        self.assertEqual(plan["tasks"][0]["id"], "ks-video")
        self.assertEqual(plan["task_interval"], "random(5, 15)")

        # 同名冲突。
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": daily, "filename": "daily.toml"})
        self.assertEqual(status, 409)
        self.assertEqual(data["error"]["code"], "template_exists")

        # 指定新名称另存。
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": daily, "name": "每日日常 副本"})
        self.assertEqual(status, 201, data)
        self.assertEqual(data["template"]["name"], "每日日常 副本")

        # 覆盖现有模板，定义变化时修订号递增。
        changed = daily.replace("rounds = 1", "rounds = 2", 1)
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": changed, "name": "每日日常", "overwrite": True,
             "template_id": template["id"]})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["template"]["revision"], 2)
        self.assertEqual(
            data["template"]["definition"]["plan"]["rounds"], 2)

        # dry_run 只校验并返回预览，不写入。
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": daily, "filename": "daily.toml", "dry_run": True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["preview"]["name"], "每日日常")
        self.assertEqual(
            len(data["preview"]["plan"]["tasks"]), 18)
        self.assertNotIn(
            "每日日常 预演",
            [item["name"] for item in self.store.list_templates()])

        # JSON 内容导入。
        plan_json = json.dumps({"version": 2, "name": "JSON 模板",
                                "rounds": 1,
                                "tasks": [{"app": "kuaishou",
                                           "task": "walk-coin"}]})
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": plan_json, "format": "auto"})
        self.assertEqual(status, 201, data)
        self.assertEqual(data["template"]["name"], "JSON 模板")

        # 多设备清单不是计划配置。
        devices = (configs / "devices.toml").read_text(encoding="utf-8")
        status, data, _ = self.client.request(
            "POST", "/api/templates/import",
            {"content": devices, "filename": "devices.toml"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_params")
        self.assertIn("未知顶层配置", data["error"]["message"])

        status, data, _ = self.client.request(
            "POST", "/api/templates/import", {"content": "version = [oops"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_params")

        status, data, _ = self.client.request(
            "POST", "/api/templates/import", {"content": "   "})
        self.assertEqual(status, 400)

    def test_job_submit_plan_and_expression_tasks(self):
        self.add_device()
        self.login()
        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1",
                "tasks": [{"app": "kuaishou", "task": "watch-video",
                           "params": {"max_videos": 3,
                                      "like_prob": "random(0.1, 0.2)"}}],
            }, headers={"Idempotency-Key": "expr-1"})
        self.assertEqual(status, 201, data)
        job = self.store.get_job(data["job"]["id"])
        params = job["plan_snapshot"]["tasks"][0]["params"]
        self.assertEqual(params["max_videos"], 3)
        self.assertIsInstance(params["like_prob"], float)
        self.assertGreaterEqual(params["like_prob"], 0.1)
        self.assertLessEqual(params["like_prob"], 0.2)

        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1",
                "tasks": [{"app": "kuaishou", "task": "watch-video",
                           "params": {"like_prob": "random(2, 1)"}}],
            }, headers={"Idempotency-Key": "expr-bad"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_params")

        plan = {
            "version": 2,
            "name": "手动计划 · 两步",
            "default_app": "kuaishou",
            "state_key": "manual-test-1",
            "rounds": 1,
            "task_interval": 0,
            "tasks": [
                {"id": "s1", "app": "kuaishou", "task": "walk-coin",
                 "params": {"max_rounds": "random(1, 2)"}},
                {"id": "s2", "app": "hema", "task": "daily-signin",
                 "params": {}},
            ],
        }
        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1", "plan": plan, "resume": "fresh",
            }, headers={"Idempotency-Key": "plan-1"})
        self.assertEqual(status, 201, data)
        detail = self.store.get_job(data["job"]["id"])
        self.assertEqual(detail["plan_snapshot"], {"plan": plan})
        self.assertEqual(detail["title"], "手动计划 · 两步")
        self.assertEqual(detail["resume"], "fresh")

        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1",
                "plan": {"version": 2, "rounds": 1,
                         "tasks": [{"app": "kuaishou",
                                    "task": "walk-coin"}]},
            }, headers={"Idempotency-Key": "plan-noname"})
        self.assertEqual(status, 400)

        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1",
                "plan": {"version": 2, "name": "坏计划",
                         "tasks": [{"app": "kuaishou",
                                    "task": "no-such-task"}]},
            }, headers={"Idempotency-Key": "plan-bad"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "invalid_params")

        status, data, _ = self.client.request(
            "POST", "/api/jobs", {
                "device_id": "serial:DEV1", "template_id": "x",
                "plan": plan,
            }, headers={"Idempotency-Key": "plan-mixed"})
        self.assertEqual(status, 400)

    def test_job_summary_tasks_and_progress(self):
        self.add_device()
        self.login()
        snapshot = {
            "plan": {
                "version": 2, "name": "每日日常", "rounds": 1,
                "task_interval": 5, "state_key": "daily",
                "tasks": [
                    {"app": "kuaishou", "task": "watch-novel",
                     "params": {"max_minutes": 200}},
                    {"app": "kuaishou", "task": "walk-coin", "params": {}},
                    {"app": "hema", "task": "watch-drama",
                     "enabled": False, "params": {}},
                ],
            }
        }
        job = self.store.create_job("serial:DEV1", snapshot,
                                    title="每日日常")
        status, data, _ = self.client.request("GET", "/api/jobs")
        self.assertEqual(status, 200)
        row = next(item for item in data["jobs"] if item["id"] == job["id"])
        self.assertEqual([t["app"] for t in row["tasks"]],
                         ["kuaishou", "kuaishou", "hema"])
        self.assertEqual(row["tasks"][0]["task_label"], "看小说领金币")
        self.assertEqual(row["tasks"][2]["enabled"], False)
        self.assertEqual(row["progress"],
                         {"state": "queued", "index": 0, "total": 2,
                          "current": ""})
        dispatched = self.store.dispatch_next(
            "a1", device_id="serial:DEV1", require_online=True)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"])
        self.store.start_attempt(attempt["id"], attempt["lease_token"])
        status, data, _ = self.client.request("GET", "/api/jobs")
        row = next(item for item in data["jobs"] if item["id"] == job["id"])
        self.assertEqual(row["progress"]["state"], "running")
        self.assertEqual(row["progress"]["total"], 2)
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result={"result": {"steps": [
                {"app": "kuaishou", "task": "watch-novel",
                 "name": "看小说领金币", "outcome": "done", "reason": ""},
                {"app": "kuaishou", "task": "walk-coin",
                 "name": "走路赚金币", "outcome": "done", "reason": ""},
            ]}})
        status, data, _ = self.client.request("GET", "/api/jobs")
        row = next(item for item in data["jobs"] if item["id"] == job["id"])
        self.assertEqual(row["progress"],
                         {"state": "done", "index": 2, "total": 2,
                          "current": ""})

    def test_job_progress_events_update_running_progress(self):
        self.add_device()
        self.login()
        snapshot = {"plan": {"version": 2, "name": "t", "rounds": 1,
                             "tasks": [
                                 {"app": "kuaishou", "task": "watch-novel",
                                  "id": "s-1", "params": {}},
                                 {"app": "kuaishou", "task": "walk-coin",
                                  "id": "s-2", "params": {}},
                             ]}}
        job = self.store.create_job("serial:DEV1", snapshot)
        dispatched = self.store.dispatch_next(
            "a1", device_id="serial:DEV1", require_online=True)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"])
        self.store.start_attempt(attempt["id"], attempt["lease_token"])
        events = [
            {"event": "step_started", "seq": 1,
             "ts": "2026-01-01T10:00:00+08:00", "app": "kuaishou",
             "task": "watch-novel", "name": "看小说领金币",
             "item_id": "s-1", "attempt_id": attempt["id"]},
            {"event": "step_finished", "seq": 2,
             "ts": "2026-01-01T10:05:00+08:00", "app": "kuaishou",
             "task": "watch-novel", "name": "看小说领金币",
             "item_id": "s-1", "attempt_id": attempt["id"],
             "outcome": "done", "reason": "完成"},
            {"event": "step_started", "seq": 3,
             "ts": "2026-01-01T10:05:10+08:00", "app": "kuaishou",
             "task": "walk-coin", "name": "走路赚金币",
             "item_id": "s-2", "attempt_id": attempt["id"]},
        ]
        payload = {"attempt_id": attempt["id"],
                   "lease_token": attempt["lease_token"], "events": events}
        self.store.record_attempt_progress("a1", payload)
        self.store.record_attempt_progress("a1", payload)  # 重复上报幂等
        status, data, _ = self.client.request("GET", "/api/jobs")
        row = next(item for item in data["jobs"] if item["id"] == job["id"])
        self.assertEqual(row["progress"]["state"], "running")
        self.assertEqual(row["progress"]["index"], 2)
        self.assertEqual(row["progress"]["total"], 2)
        self.assertEqual(row["progress"]["current"],
                         "快手极速版 · 走路赚金币")
        status, detail, _ = self.client.request(
            "GET", f"/api/jobs/{job['id']}")
        self.assertEqual(status, 200)
        finished = [event for event in detail["job"]["events"]
                    if event["kind"] == "step_finished"]
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0]["detail"]["outcome"], "done")

    def test_job_attachments_zip(self):
        import base64
        import io
        import zipfile
        self.add_device()
        self.login()
        job = self.store.create_job(
            "serial:DEV1",
            {"tasks": [{"app": "kuaishou", "task": "gold-challenge"}]},
            title="每日日常")
        dispatched = self.store.dispatch_next(
            "a1", device_id="serial:DEV1", require_online=True)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"])
        self.store.start_attempt(attempt["id"], attempt["lease_token"])
        incident_id = "20261222-131931_192.168.43.138_5555_kuaishou_金币大挑战_15980"
        incident = json.dumps({
            "reason": "看视频打卡超时", "task": "金币大挑战",
            "phase": "before", "app": "kuaishou",
        }, ensure_ascii=False).encode("utf-8")
        self.attachments.accept("a1", {
            "attempt_id": attempt["id"], "incident_id": incident_id,
            "relative_path": "incident.json", "file_name": "incident.json",
            "content_type": "application/json",
            "content_base64": base64.b64encode(incident).decode("ascii"),
        })
        self.attachments.accept("a1", {
            "attempt_id": attempt["id"], "incident_id": incident_id,
            "relative_path": "screen_before.png",
            "file_name": "screen_before.png", "content_type": "image/png",
            "content_base64": base64.b64encode(b"PNGDATA").decode("ascii"),
        })
        self.log_store.accept_chunk("a1", {
            "attempt_id": attempt["id"], "start_seq": 1, "end_seq": 1,
            "entries": [{"seq": 1, "ts": "t1", "stream": "output",
                         "text": "12:00:00 [INFO] 检查任务：金币大挑战"}],
            "gaps": [],
        })
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET",
                         f"/api/jobs/{job['id']}/attachments/zip",
                         headers={"Cookie": self.client.cookie})
            response = conn.getresponse()
            body = response.read()
        finally:
            conn.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "application/zip")
        disposition = response.getheader("Content-Disposition")
        self.assertIn("attachment;", disposition)
        self.assertIn("UTF-8''", disposition)
        self.assertIn(".zip", disposition)
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            names = archive.namelist()
            self.assertIn("00_说明.txt", names)
            self.assertIn("第1次尝试_任务日志.log", names)
            dir_name = next(name for name in names
                            if name.startswith("第1次尝试_") and
                            "金币大挑战" in name and name.endswith("/") is False
                            and name.endswith("screen_before.png"))
            self.assertIn("screen_before.png", dir_name)
            readme = archive.read("00_说明.txt").decode("utf-8")
            self.assertIn("每日日常", readme)
            self.assertIn("看视频打卡超时", readme)
            self.assertIn("screen_before.png", readme)
            log_text = archive.read("第1次尝试_任务日志.log").decode("utf-8")
            self.assertIn("检查任务：金币大挑战", log_text)

        empty_job = self.store.create_job(
            "serial:DEV1",
            {"tasks": [{"app": "kuaishou", "task": "walk-coin"}]})
        status, data, _ = self.client.request(
            "GET", f"/api/jobs/{empty_job['id']}/attachments/zip")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "no_attachments")


if __name__ == "__main__":
    unittest.main()
