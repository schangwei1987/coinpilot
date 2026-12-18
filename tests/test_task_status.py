# -*- coding: utf-8 -*-
"""任务状态记录、统计接口与收益快照。"""
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from coinpilot.apps.hema import spec as hema_spec
from coinpilot.apps.hema.tasks.coin_balance import (
    _load_digit_templates,
    find_coin_strip_node,
    parse_coin_balance as parse_hema_balance,
    parse_coin_balance_image as parse_hema_balance_image)
from coinpilot.apps.kuaishou.tasks.coin_balance import (
    parse_coin_balance as parse_kuaishou_balance)
from coinpilot.control import ControlStore
from coinpilot.control.income import (BALANCE_TASK_KEY, IncomeCollector,
                                      enqueue_balance_jobs, job_plan_apps)
from coinpilot.control.log_store import LogStore
from coinpilot.control.web_server import WebApp, create_http_server
from coinpilot.screen import Node, Screen
from tests.test_web_server import HttpClient

BASE = datetime(2026, 12, 18, 4, 0, tzinfo=timezone.utc)  # 12:00 +08:00
PLAN = {"tasks": [{"app": "kuaishou", "task": "watch-ad", "params": {}}]}
PLAN_PAIR = {"plan": {
    "version": 2, "name": "日常", "default_app": "kuaishou",
    "rounds": 1, "tasks": [
        {"id": "ad", "app": "kuaishou", "task": "watch-ad"},
        {"id": "signin", "app": "hema", "task": "daily-signin"},
    ],
}}


class TaskStatusTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.store.create_agent("agent-1", agent_id="a1")
        self.store.add_device("d1", "a1", name="phone-1",
                              connection_status="online")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _start_attempt(self, job_id="job-1", snapshot=None,
                       device_id="d1", now=BASE):
        job = self.store.create_job(
            device_id, snapshot or PLAN, job_id=job_id, now=now)
        dispatched = self.store.dispatch_next(
            "a1", device_id=device_id, now=now)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(
            attempt["id"], attempt["lease_token"],
            now=now + timedelta(seconds=1))
        self.store.start_attempt(
            attempt["id"], attempt["lease_token"],
            now=now + timedelta(seconds=2))
        return job, attempt

    @staticmethod
    def _step(app, task, outcome="done", **extra):
        data = {
            "app": app, "task": task, "name": "",
            "item_id": "", "round_no": None,
            "outcome": outcome, "entered": True,
            "may_have_side_effects": True, "reason": "",
            "error": "", "evidence": {}, "recoveries": 0,
        }
        data.update(extra)
        return data

    @staticmethod
    def _event(kind, ts, app, task, item_id="", round_no=None):
        return {
            "event": kind, "ts": ts, "app": app, "task": task,
            "item_id": item_id, "round_no": round_no,
        }


class TaskRecordStoreTest(TaskStatusTestBase):
    def test_steps_are_split_into_records_with_event_times(self):
        job, attempt = self._start_attempt()
        result = {
            "result": {"status": "succeeded", "steps": [
                self._step("kuaishou", "watch-ad", reason="完成 3 轮",
                           evidence={"rounds": 3}),
            ]},
            "result_missing": False,
            "events": [
                self._event("step_started", "2026-12-18T12:00:05+08:00",
                            "kuaishou", "watch-ad"),
                self._event("step_finished", "2026-12-18T12:05:05+08:00",
                            "kuaishou", "watch-ad"),
            ],
            "exit_code": 0,
        }
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result=result, now=BASE + timedelta(minutes=10))
        records = self.store.list_task_records(day="2026-12-18")
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["device_id"], "d1")
        self.assertEqual(record["app"], "kuaishou")
        self.assertEqual(record["task"], "watch-ad")
        self.assertEqual(record["task_name"], "看广告得金币")
        self.assertEqual(record["job_id"], job["id"])
        self.assertEqual(record["attempt_id"], attempt["id"])
        self.assertEqual(record["outcome"], "done")
        self.assertEqual(record["reason"], "完成 3 轮")
        self.assertEqual(record["evidence"], {"rounds": 3})
        self.assertEqual(record["started_at"], "2026-12-18T12:00:05+08:00")
        self.assertEqual(record["finished_at"], "2026-12-18T12:05:05+08:00")
        self.assertEqual(record["day"], "2026-12-18")
        # 重复回报不会产生第二行
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result=result, now=BASE + timedelta(minutes=10))
        self.assertEqual(
            len(self.store.list_task_records(day="2026-12-18")), 1)

    def test_unknown_result_synthesizes_plan_records(self):
        job, attempt = self._start_attempt(
            job_id="job-unknown", snapshot=PLAN_PAIR)
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "unknown",
            result={"result": None, "result_missing": True, "events": []},
            error="结果文件缺失", now=BASE + timedelta(minutes=5))
        records = self.store.list_task_records(day="2026-12-18")
        self.assertEqual(len(records), 2)
        self.assertEqual({r["outcome"] for r in records}, {"unknown"})
        self.assertEqual({r["task"] for r in records},
                         {"watch-ad", "daily-signin"})
        self.assertTrue(all(r["reason"] == "结果文件缺失"
                            for r in records))

    def test_day_boundary_uses_timezone_and_reset_hour(self):
        store = ControlStore(self.root / "tz.db", day_reset_hour=4)
        try:
            # 2026-12-18 03:00 +08:00 仍属于 12-17
            self.assertEqual(store.day_for("2026-12-17T19:00:00+00:00"),
                             "2026-12-17")
            self.assertEqual(store.day_for("2026-12-17T20:00:00+00:00"),
                             "2026-12-18")
        finally:
            store.close()

    def test_coin_snapshot_written_from_balance_step(self):
        snapshot = {"plan": {
            "version": 2, "name": "余额快照", "default_app": "kuaishou",
            "rounds": 1, "tasks": [
                {"id": "balance-kuaishou", "app": "kuaishou",
                 "task": BALANCE_TASK_KEY},
                {"id": "balance-hema", "app": "hema",
                 "task": BALANCE_TASK_KEY},
            ],
        }}
        job, attempt = self._start_attempt(
            job_id="job-balance", snapshot=snapshot)
        result = {
            "result": {"status": "succeeded", "steps": [
                self._step("kuaishou", BALANCE_TASK_KEY,
                           evidence={"coins": 12345}),
                self._step("hema", BALANCE_TASK_KEY,
                           evidence={"coins": 33000}),
            ]},
            "result_missing": False,
            "events": [],
            "exit_code": 0,
        }
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result=result, now=BASE + timedelta(minutes=1))
        snaps = self.store.list_coin_snapshots(day="2026-12-18")
        self.assertEqual(len(snaps), 2)
        by_app = {snap["app"]: snap for snap in snaps}
        self.assertEqual(by_app["kuaishou"]["coins"], 12345)
        self.assertEqual(by_app["kuaishou"]["coins_per_yuan"], 10000)
        self.assertEqual(by_app["kuaishou"]["amount_yuan"], "1.2345")
        self.assertEqual(by_app["hema"]["amount_yuan"], "1.0000")
        # 内部任务不出现在统计记录查询中
        self.assertEqual(self.store.list_task_records(day="2026-12-18"), [])

    def test_coin_snapshot_accepts_yuan_evidence(self):
        snapshot = {"plan": {
            "version": 2, "name": "余额快照", "default_app": "hema",
            "rounds": 1, "tasks": [
                {"id": "balance-hema", "app": "hema",
                 "task": BALANCE_TASK_KEY},
            ],
        }}
        job, attempt = self._start_attempt(
            job_id="job-hema-balance", snapshot=snapshot)
        result = {
            "result": {"status": "succeeded", "steps": [
                self._step("hema", BALANCE_TASK_KEY,
                           evidence={"yuan": "19.99"}),
            ]},
            "result_missing": False, "events": [], "exit_code": 0,
        }
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result=result, now=BASE + timedelta(minutes=1))
        snaps = self.store.list_coin_snapshots(day="2026-12-18")
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["coins"], 659670)
        self.assertEqual(snaps[0]["coins_per_yuan"], 33000)
        self.assertEqual(snaps[0]["amount_yuan"], "19.9900")


class IncomeCollectorTest(TaskStatusTestBase):
    def test_enqueue_balance_job_and_deduplicate(self):
        jobs = enqueue_balance_jobs(
            self.store, ["d1"], apps=["kuaishou", "hema"], now=BASE)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["title"], "余额快照")
        self.assertEqual(job_plan_apps(jobs[0]["plan_snapshot"]), [])
        # 快照作业关闭断点续跑，避免同日后续作业整轮被跳过
        self.assertEqual(
            jobs[0]["plan_snapshot"]["plan"]["resume"], {"enabled": False})
        # 已有待执行的余额快照作业时不重复投递
        self.assertEqual(
            enqueue_balance_jobs(
                self.store, ["d1"], apps=["kuaishou"], now=BASE), [])

    def test_collector_default_runs_at_minute_50_every_hour(self):
        collector = IncomeCollector(self.store)
        self.assertTrue(collector.enabled)
        tz = timezone(timedelta(hours=8))
        self.assertEqual(
            collector.next_run(datetime(2026, 12, 18, 23, 0, tzinfo=tz)),
            datetime(2026, 12, 18, 23, 50, tzinfo=tz))
        self.assertEqual(
            collector.next_run(datetime(2026, 12, 18, 23, 50, 1, tzinfo=tz)),
            datetime(2026, 12, 19, 0, 50, tzinfo=tz))
        self.assertEqual(
            collector.next_run(datetime(2026, 12, 19, 0, 49, tzinfo=tz)),
            datetime(2026, 12, 19, 0, 50, tzinfo=tz))

    def test_collector_can_be_disabled(self):
        for cron in ("", "0", "off", "none"):
            collector = IncomeCollector(self.store, cron=cron)
            self.assertFalse(collector.enabled, cron)
            self.assertIsNone(collector.next_run(BASE))
            collector.start()
            self.assertIsNone(collector._thread)


class TaskStatusApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.store.create_user("admin", "secret123")
        self.store.create_agent("agent-1", agent_id="a1")
        self.store.add_device("d1", "a1", name="phone-1",
                              connection_status="online")
        self.store.add_device("d2", "a1", name="phone-2",
                              connection_status="offline")
        self.stop = threading.Event()
        self.app = WebApp(
            self.store, log_store=LogStore(self.root / "logs"),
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

    def _finish_job(self, job_id, device_id, steps, outcome="succeeded",
                    now=BASE):
        job = self.store.create_job(device_id, PLAN, job_id=job_id, now=now)
        dispatched = self.store.dispatch_next(
            "a1", device_id=device_id, now=now)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"],
                                  now=now + timedelta(seconds=1))
        self.store.start_attempt(attempt["id"], attempt["lease_token"],
                                 now=now + timedelta(seconds=2))
        result = {
            "result": {"status": outcome, "steps": steps},
            "result_missing": False, "events": [], "exit_code": 0,
        }
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], outcome,
            result=result, now=now + timedelta(minutes=5))
        return job

    def test_requires_login(self):
        status, _, _ = self.client.request("GET", "/api/task-status")
        self.assertEqual(status, 401)
        status, _, _ = self.client.request("GET", "/api/income")
        self.assertEqual(status, 401)

    def test_task_status_and_records_and_income(self):
        self.login()
        done = TaskStatusTestBase._step("kuaishou", "watch-ad", reason="ok")
        failed = TaskStatusTestBase._step(
            "kuaishou", "watch-ad", outcome="failed", reason="失败")
        self._finish_job("job-done", "d1", [done])
        self._finish_job("job-fail", "d1", [failed],
                         outcome="failed", now=BASE + timedelta(minutes=1))
        balance = {"plan": {
            "version": 2, "name": "余额快照", "default_app": "kuaishou",
            "rounds": 1, "tasks": [
                {"id": "balance-kuaishou", "app": "kuaishou",
                 "task": BALANCE_TASK_KEY},
            ],
        }}
        job = self.store.create_job("d1", balance, job_id="job-bal",
                                    now=BASE + timedelta(minutes=2))
        dispatched = self.store.dispatch_next(
            "a1", device_id="d1", now=BASE + timedelta(minutes=2))
        attempt = dispatched["attempt"]
        self.store.accept_attempt(
            attempt["id"], attempt["lease_token"],
            now=BASE + timedelta(minutes=2, seconds=1))
        self.store.start_attempt(
            attempt["id"], attempt["lease_token"],
            now=BASE + timedelta(minutes=2, seconds=2))
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result={
                "result": {"status": "succeeded", "steps": [
                    TaskStatusTestBase._step(
                        "kuaishou", BALANCE_TASK_KEY,
                        evidence={"coins": 50000}),
                ]},
                "result_missing": False, "events": [], "exit_code": 0,
            },
            now=BASE + timedelta(minutes=3))

        status, data, _ = self.client.request(
            "GET", "/api/task-status?day=2026-12-18")
        self.assertEqual(status, 200)
        self.assertEqual(data["day"], "2026-12-18")
        self.assertEqual(data["timezone"], "Asia/Shanghai")
        app_map = {app["key"]: app for app in data["apps"]}
        self.assertNotIn(BALANCE_TASK_KEY,
                         [t["key"] for t in app_map["kuaishou"]["tasks"]])
        devices = {d["id"]: d for d in data["devices"]}
        cell = devices["d1"]["cells"]["kuaishou:watch-ad"]
        self.assertEqual(cell["state"], "done")
        self.assertEqual(cell["record_count"], 2)
        self.assertEqual(devices["d1"]["stats"],
                         {"executed": 1, "valid": 1, "success": 1,
                          "success_rate": 1.0})
        self.assertEqual(devices["d2"]["cells"]["kuaishou:watch-ad"]["state"],
                         "notrun")
        self.assertEqual(devices["d2"]["stats"]["success_rate"], None)

        status, records, _ = self.client.request(
            "GET", "/api/task-records?day=2026-12-18&device_id=d1"
                  "&app=kuaishou&task=watch-ad")
        self.assertEqual(status, 200)
        self.assertEqual(len(records["records"]), 2)
        self.assertEqual(records["records"][0]["outcome"], "failed")
        self.assertEqual(records["records"][0]["params"], {})

        status, income, _ = self.client.request(
            "GET", "/api/income?day=2026-12-18")
        self.assertEqual(status, 200)
        self.assertEqual(income["summary"]["total_yuan"], "5.0000")
        self.assertEqual(income["summary"]["by_app"]["kuaishou"], "5.0000")
        self.assertEqual(income["rates"]["kuaishou"], 10000)
        d1_income = {d["id"]: d for d in income["devices"]}["d1"]
        ks = [a for a in d1_income["apps"] if a["app"] == "kuaishou"][0]
        self.assertEqual(ks["coins"], 50000)
        self.assertEqual(ks["amount_yuan"], "5.0000")
        self.assertIsNotNone(income["summary"]["latest_captured_at"])

    def test_income_collect_endpoint(self):
        self.login()
        status, data, _ = self.client.request(
            "POST", "/api/income/collect", {"device_id": "d1"})
        self.assertEqual(status, 200)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["jobs"][0]["title"], "余额快照")


class CoinBalanceParseTest(unittest.TestCase):
    def test_kuaishou_balance_from_content_desc(self):
        screen = Screen("com.kuaishou.nebula", "HomeActivity", "", (
            Node(desc="金币 10924", text="金币: "),
            Node(text="看广告得金币"),
        ))
        self.assertEqual(parse_kuaishou_balance(screen), (10924, "金币 10924"))
        self.assertEqual(
            parse_kuaishou_balance(Screen("com.kuaishou.nebula", "", "", ())),
            (None, ""))

    def test_kuaishou_balance_from_my_coins_section(self):
        screen = Screen("com.kuaishou.nebula", "HomeActivity", "", (
            Node(text="任务中心", bounds=(104, 169, 288, 231)),
            Node(text="我的金币", bounds=(93, 324, 225, 363)),
            Node(desc="我的金币", bounds=(93, 324, 562, 363)),
            Node(desc="10133", bounds=(93, 402, 331, 467)),
            Node(desc="瓜分百亿", bounds=(346, 393, 562, 476)),
            Node(text="我的现金", bounds=(588, 324, 720, 363)),
            Node(desc="14.55", bounds=(586, 402, 797, 467)),
        ))
        self.assertEqual(parse_kuaishou_balance(screen), (10133, "10133"))

    def test_hema_balance_prefers_topmost(self):
        screen = Screen("com.dz.hmjc", "WelfareActivity", "", (
            Node(text="4395金币", bounds=(579, 1941, 948, 1989)),
            Node(text="21056金币", bounds=(84, 276, 270, 324)),
            Node(text="今日还可领取 3296 金币"),
        ))
        self.assertEqual(parse_hema_balance(screen), (21056, "21056金币"))
        self.assertEqual(
            parse_hema_balance(Screen("com.dz.hmjc", "", "", ())),
            (None, ""))

    def test_hema_balance_from_custom_digit_strip_image(self):
        def strip_screen(digits):
            count = len(digits)
            return Screen("com.dz.hmjc", "WelfareActivity", "", (
                Node(text="金币余额(币)", bounds=(63, 303, 540, 354)),
                Node(text="0123456789" * count,
                     bounds=(63, 351, 63 + 12 + 48 * count, 468)),
                Node(text="现金余额(元)", bounds=(549, 303, 1053, 354)),
                Node(text="19.99", bounds=(549, 351, 774, 468)),
                Node(text="去提现", bounds=(783, 369, 963, 453)),
            ))

        def strip_image(digits):
            img = Image.new("RGB", (1080, 2340), (255, 90, 80))
            asset_dir = (Path(__file__).resolve().parent.parent
                         / "coinpilot" / "apps" / "hema"
                         / hema_spec.BALANCE_DIGIT_DIR)
            y = 351 + (117 - 40) // 2
            for index, ch in enumerate(digits):
                mask = Image.open(asset_dir / f"{ch}.png").convert("L")
                x = 63 + 6 + index * 48
                img.paste((255, 255, 255), (x, y), mask)
            return img

        screen = strip_screen("79323")
        self.assertIsNotNone(find_coin_strip_node(screen))
        self.assertEqual(parse_hema_balance(screen), (None, ""))
        self.assertEqual(
            parse_hema_balance_image(screen, strip_image("79323")),
            (79323, "79323"))
        self.assertEqual(
            parse_hema_balance_image(strip_screen("9534"), strip_image("9534")),
            (9534, "9534"))
        # 现金余额绝不作为金币余额兜底
        blank = Image.new("RGB", (1080, 2340), (255, 90, 80))
        self.assertEqual(
            parse_hema_balance_image(screen, blank), (None, ""))
        self.assertEqual(
            parse_hema_balance_image(Screen("com.dz.hmjc", "", "", ()), blank),
            (None, ""))
        # 位数不匹配（缺字形）时拒绝猜测
        self.assertEqual(
            parse_hema_balance_image(screen, strip_image("7932")), (None, ""))

    def test_hema_digit_templates_cover_all_digits(self):
        templates = _load_digit_templates()
        self.assertEqual(set(templates), set("0123456789"))
        for digit, items in templates.items():
            self.assertTrue(items, digit)
            for item in items:
                self.assertEqual(item.size, hema_spec.BALANCE_DIGIT_SIZE)


if __name__ == "__main__":
    unittest.main()
