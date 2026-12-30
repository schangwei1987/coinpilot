# -*- coding: utf-8 -*-
"""代理作业执行：设备槽位、进程结果、取消、日志续传和暂存缺口。"""
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path

from coinpilot.agent.client import AgentClient
from coinpilot.agent.config import AgentConfig
from coinpilot.agent.jobs import AgentJobManager, JobStartError
from coinpilot.contracts import agent as proto
from coinpilot.control import ControlStore
from coinpilot.control.agent_server import (AgentRemoteError, AgentServer)
from coinpilot.control.log_store import LogStore
from coinpilot.runtime.state import device_lock


ADDRESS = "192.0.2.10:5555"
DEVICE_ID = "serial:TESTDEVICE"

FAKE_JOB = textwrap.dedent('''
    import json, os, signal, sys, time
    from pathlib import Path
    args = sys.argv
    job_path = Path(args[args.index("--job-file") + 1])
    run_dir = job_path.parent
    job = json.loads(job_path.read_text(encoding="utf-8"))
    params = {}
    if "tasks" in job:
        params = job["tasks"][0].get("params") or {}
    elif "plan" in job:
        tasks = job["plan"].get("tasks") or [{}]
        params = tasks[0].get("params") or {}
    mode = params.get("mode", "ok")
    lines = int(params.get("lines", 3))
    delay = float(params.get("delay", 0.0))

    def write_result(status, error="", steps=None):
        with open(run_dir / "run-events.jsonl", "a", encoding="utf-8") as ev:
            ev.write(json.dumps({"event": "job_finished",
                                 "status": status}) + "\\n")
        data = {"schema": 1, "job_id": job["job_id"],
                "attempt_id": job["attempt_id"], "status": status,
                "error": error, "steps": steps or []}
        tmp = run_dir / "result.json.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, run_dir / "result.json")

    def on_cancel(signum, frame):
        print("cancel requested", flush=True)
        write_result("cancelled", "用户中断",
                     [{"outcome": "interrupted", "attempted": True,
                       "may_have_side_effects": True}])
        sys.exit(130)

    if mode == "cancel":
        for name in ("SIGTERM", "SIGBREAK", "SIGINT"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, on_cancel)
                except Exception:
                    pass
        print("ready for cancel", flush=True)
        while True:
            time.sleep(0.05)
    if mode == "long":
        for name in ("SIGTERM", "SIGBREAK", "SIGINT"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, on_cancel)
                except Exception:
                    pass
        print("long running", flush=True)
        deadline = time.time() + float(params.get("seconds", 5))
        while time.time() < deadline:
            time.sleep(0.05)
        write_result("succeeded")
        sys.exit(0)
    if mode == "ignore_cancel":
        for name in ("SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, signal.SIG_IGN)
                except Exception:
                    pass
        print("ignoring cancel", flush=True)
        while True:
            time.sleep(0.05)
    if mode == "fail":
        print("failing", flush=True)
        write_result("failed", "boom")
        sys.exit(0)
    if mode == "missing":
        print("no result", flush=True)
        sys.exit(0)
    if mode == "stream":
        for i in range(1, lines + 1):
            print(f"stream line {i}", flush=True)
            time.sleep(delay)
        write_result("succeeded")
        sys.exit(0)
    if mode == "progress":
        events_path = run_dir / "run-events.jsonl"
        with open(events_path, "a", encoding="utf-8") as ev:
            ev.write(json.dumps({
                "event": "step_started", "seq": 1,
                "ts": "2026-01-01T10:00:00+08:00", "app": "fake",
                "task": "fake", "name": "假任务", "item_id": "s-1",
                "job_id": job["job_id"], "attempt_id": job["attempt_id"],
            }, ensure_ascii=False) + "\\n")
            ev.flush()
        time.sleep(0.4)
        with open(events_path, "a", encoding="utf-8") as ev:
            ev.write(json.dumps({
                "event": "step_finished", "seq": 2,
                "ts": "2026-01-01T10:01:00+08:00", "app": "fake",
                "task": "fake", "name": "假任务", "item_id": "s-1",
                "outcome": "done", "reason": "ok",
                "job_id": job["job_id"], "attempt_id": job["attempt_id"],
            }, ensure_ascii=False) + "\\n")
            ev.flush()
        time.sleep(0.3)
        write_result("succeeded")
        sys.exit(0)
    for i in range(1, lines + 1):
        print(f"line {i}", flush=True)
        if delay:
            time.sleep(delay)
    write_result("succeeded", steps=[{"outcome": "done", "attempted": True,
                                      "may_have_side_effects": True}])
''').lstrip()


class FakeBackend:
    def __init__(self):
        self.states = {ADDRESS: "device"}
        self.identities = {ADDRESS: DEVICE_ID}

    def list_devices(self):
        return dict(self.states)

    def read_identity(self, serial):
        return self.identities.get(serial)


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class AgentJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / "fake_job.py"
        self.script.write_text(FAKE_JOB, encoding="utf-8")
        self.store = ControlStore(self.root / "control.db")
        _, self.token = self.store.create_agent_with_token(
            "linux-1", agent_id="a1")
        self.log_store = LogStore(self.root / "logs")
        self.server = AgentServer(
            self.store, "127.0.0.1", 0,
            heartbeat_interval=1.0, inventory_interval=60.0,
            log_store=self.log_store).start()
        self.backend = FakeBackend()
        self.client = None

    def tearDown(self):
        if self.client is not None:
            self.client.jobs.shutdown()
            self.client.close()
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def make_client(self, **overrides):
        data = dict(
            agent_id="a1", token=self.token,
            server_host="127.0.0.1", server_port=self.server.port,
            discover_usb=False, connect_timeout=2.0, request_timeout=3.0,
            heartbeat_interval=60.0, inventory_interval=60.0,
            run_root=str(self.root / "attempts"),
            state_root=str(self.root / "device-state"),
            incident_root=str(self.root / "incidents"),
            log_spool_max_lines=1000, log_spool_max_bytes=1024 * 1024,
            log_chunk_lines=50, log_flush_interval=0.05,
            cancel_grace_seconds=1.0,
        )
        data.update(overrides)
        config = AgentConfig(**data)
        client = AgentClient(config, self.backend)
        client.jobs = AgentJobManager(
            client, config, self.backend,
            command_builder=lambda path: [sys.executable, str(self.script),
                                          "--job-file", str(path)])
        self.client = client
        client.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1")))
        return client

    def payload(self, attempt_id="att-1", *, mode="ok", lines=3, delay=0.0,
                job_id="job-1", lease_token=None):
        payload = {
            "job_id": job_id,
            "attempt_id": attempt_id,
            "device": {"id": DEVICE_ID, "address": ADDRESS},
            "resume": "continue",
            "tasks": [{"app": "fake", "task": "fake",
                       "params": {"mode": mode, "lines": lines,
                                  "delay": delay}}],
        }
        if lease_token is not None:
            payload["lease_token"] = lease_token
        return payload

    def wait_result(self, attempt_id, timeout=8.0):
        self.assertTrue(wait_until(
            lambda: self.server.get_job_result(attempt_id) is not None,
            timeout=timeout))
        return self.server.get_job_result(attempt_id)

    def test_job_start_runs_entry_and_uploads_logs_and_result(self):
        client = self.make_client()
        started = self.server.start_job("a1", self.payload(lines=3))
        self.assertTrue(started["accepted"])
        self.assertEqual(started["attempt_id"], "att-1")
        run_dir = Path(started["run_dir"])
        self.assertTrue((run_dir / "job.json").exists())
        job_doc = __import__("json").loads(
            (run_dir / "job.json").read_text("utf-8"))
        self.assertEqual(job_doc["device"]["identity"], DEVICE_ID)
        self.assertEqual(job_doc["device"]["address"], ADDRESS)
        self.assertEqual(job_doc["schema"], 1)
        self.assertEqual(
            Path(job_doc["runtime"]["state_dir"]).name[:6], "serial")
        self.assertIn("incident_dir", job_doc["runtime"])

        result = self.wait_result("att-1")
        self.assertEqual(result["outcome"], "succeeded")
        self.assertEqual(result["exit_code"], 0)
        self.assertFalse(result["result_missing"])
        self.assertEqual(result["result"]["status"], "succeeded")
        self.assertEqual(result["device_id"], DEVICE_ID)
        self.assertEqual(result["events"],
                         [{"event": "job_finished",
                           "status": "succeeded"}])

        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta("a1", "att-1")["acked_seq"] >= 3))
        logs = self.log_store.read_log("a1", "att-1")
        self.assertEqual([item["seq"] for item in logs], [1, 2, 3])
        self.assertEqual([item["text"] for item in logs],
                         ["line 1", "line 2", "line 3"])
        self.assertTrue((run_dir / "agent-output.jsonl").exists())
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 0))

    def test_renew_runs_independently_of_blocked_log_upload(self):
        client = self.make_client(lease_renew_interval=0.05)
        renew_calls = []

        def renew(attempt_id, lease_token, **kwargs):
            renew_calls.append((attempt_id, lease_token))
            return {"attempt_id": attempt_id,
                    "lease_expires_at": "2026-01-01T00:00:00+00:00"}

        client.renew_attempt = renew
        upload_entered = threading.Event()
        release_upload = threading.Event()
        orig_chunk = client.send_log_chunk

        def blocked_chunk(payload, **kwargs):
            upload_entered.set()
            release_upload.wait(5.0)
            return orig_chunk(payload, **kwargs)

        client.send_log_chunk = blocked_chunk
        try:
            started = self.server.start_job("a1", self.payload(
                "att-renew", mode="stream", lines=2, delay=0.3,
                job_id="job-renew", lease_token=11))
            self.assertTrue(started["accepted"])
            self.assertTrue(upload_entered.wait(3.0),
                            "日志上传没有被调用")
            # 日志上传卡住期间，独立续租线程仍按间隔续租
            self.assertTrue(wait_until(lambda: len(renew_calls) >= 2,
                                       timeout=3.0),
                            f"续租次数不足: {renew_calls}")
            self.assertTrue(all(lease == 11
                                for _, lease in renew_calls))
        finally:
            client.send_log_chunk = orig_chunk
            release_upload.set()
        result = self.wait_result("att-renew")
        self.assertEqual(result["outcome"], "succeeded")

    def test_step_progress_events_uploaded_during_run(self):
        self.make_client()
        self.store.add_device(DEVICE_ID, "a1", address=ADDRESS,
                              connection_status="online")
        job = self.store.create_job(
            DEVICE_ID, {"tasks": [{"app": "fake", "task": "fake"}]})
        dispatched = self.store.dispatch_next(
            "a1", device_id=DEVICE_ID, require_online=True)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"])
        self.store.start_attempt(attempt["id"], attempt["lease_token"])
        started = self.server.start_job("a1", self.payload(
            attempt["id"], mode="progress", job_id=job["id"],
            lease_token=attempt["lease_token"]))
        self.assertTrue(started["accepted"])
        self.wait_result(attempt["id"])
        self.assertTrue(wait_until(
            lambda: len([e for e in self.store.list_events(job_id=job["id"])
                         if e["kind"] in ("step_started", "step_finished")])
            >= 2))
        events = [e for e in self.store.list_events(job_id=job["id"])
                  if e["kind"] in ("step_started", "step_finished")]
        self.assertEqual(events[0]["kind"], "step_started")
        self.assertEqual(events[1]["kind"], "step_finished")
        self.assertEqual(events[1]["detail"]["outcome"], "done")
        self.assertEqual(events[1]["detail"]["attempt_id"], attempt["id"])

    def test_failed_and_missing_result_outcomes_are_distinct(self):
        self.make_client()
        self.server.start_job("a1", self.payload(
            "att-fail", mode="fail", job_id="job-fail"))
        failed = self.wait_result("att-fail")
        self.assertEqual(failed["outcome"], "failed")
        self.assertEqual(failed["result"]["status"], "failed")
        self.assertEqual(failed["error"], "boom")
        self.assertFalse(failed["result_missing"])

        self.server.start_job("a1", self.payload(
            "att-missing", mode="missing", job_id="job-missing"))
        missing = self.wait_result("att-missing")
        self.assertEqual(missing["outcome"], "unknown")
        self.assertTrue(missing["result_missing"])
        self.assertIn("结果文件缺失", missing["error"])
        self.wait_result("att-fail")  # 已完成结果仍保留

    def test_device_slot_identity_and_file_lock_are_checked(self):
        client = self.make_client()
        self.server.start_job("a1", self.payload(
            "att-long", mode="long", job_id="job-long"))
        self.assertTrue(wait_until(
            lambda: client.jobs.active_count() == 1))
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta("a1", "att-long")["acked_seq"]
            >= 1))
        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.start_job("a1", self.payload(
                "att-second", job_id="job-second"))
        self.assertEqual(ctx.exception.code, "device_busy")

        self.server.cancel_job("a1", "att-long", reason="测试取消")
        self.assertEqual(self.wait_result("att-long")["outcome"], "cancelled")
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 0))

        state_dir = client.jobs._device_state_dir(DEVICE_ID)
        with device_lock(root=state_dir, device=DEVICE_ID, timeout=0):
            with self.assertRaises(AgentRemoteError) as ctx:
                self.server.start_job("a1", self.payload(
                    "att-locked", job_id="job-locked"))
        self.assertEqual(ctx.exception.code, "device_locked")

        self.backend.identities[ADDRESS] = "serial:OTHER"
        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.start_job("a1", self.payload(
                "att-wrong", job_id="job-wrong"))
        self.assertEqual(ctx.exception.code, "device_identity_mismatch")

        self.backend.states[ADDRESS] = "offline"
        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.start_job("a1", self.payload(
                "att-offline", job_id="job-offline"))
        self.assertEqual(ctx.exception.code, "device_unavailable")

    def test_cancel_uses_grace_and_forced_kill_reports_cancelled(self):
        client = self.make_client(cancel_grace_seconds=0.3)
        self.server.start_job("a1", self.payload(
            "att-cancel", mode="cancel", job_id="job-cancel"))
        self.assertTrue(wait_until(
            lambda: client.jobs.active_count() == 1))
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta("a1", "att-cancel")["acked_seq"]
            >= 1))
        self.server.cancel_job("a1", "att-cancel", reason="用户取消")
        result = self.wait_result("att-cancel")
        self.assertEqual(result["outcome"], "cancelled")
        self.assertEqual(result["result"]["status"], "cancelled")
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 0))

        self.server.start_job("a1", self.payload(
            "att-ignore", mode="ignore_cancel", job_id="job-ignore"))
        self.assertTrue(wait_until(
            lambda: client.jobs.active_count() == 1))
        self.server.cancel_job("a1", "att-ignore", reason="强制停止")
        result = self.wait_result("att-ignore")
        # 取消宽限到期被强杀、没写出 result.json：仍按取消上报，
        # 不再进入「结果未知」等人工处理
        self.assertEqual(result["outcome"], "cancelled")
        self.assertTrue(result["result_missing"])
        self.assertEqual(result["error"], "用户中断")
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 0))

    def test_disconnect_resumes_ordered_logs_without_duplicates(self):
        client = self.make_client(log_spool_max_lines=1000)
        self.server.start_job("a1", self.payload(
            "att-stream", mode="stream", lines=12, delay=0.03,
            job_id="job-stream"))
        time.sleep(0.08)
        client.close()
        time.sleep(0.15)
        client.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1")))
        result = self.wait_result("att-stream", timeout=10.0)
        self.assertEqual(result["outcome"], "succeeded")
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta("a1", "att-stream")["acked_seq"]
            >= 12, timeout=5.0))
        logs = self.log_store.read_log("a1", "att-stream")
        seqs = [item["seq"] for item in logs]
        self.assertEqual(seqs, list(range(1, 13)))
        self.assertEqual(logs[0]["text"], "stream line 1")
        self.assertEqual(logs[-1]["text"], "stream line 12")

    def test_duplicate_job_start_same_attempt_is_idempotent(self):
        client = self.make_client()
        payload = self.payload("att-dup", mode="long", job_id="job-dup",
                               lease_token=7)
        first = self.server.start_job("a1", payload)
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 1))
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta("a1", "att-dup")["acked_seq"]
            >= 1))
        second = self.server.start_job("a1", payload)
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["run_dir"], first["run_dir"])
        self.assertEqual(second["pid"], first["pid"])
        self.assertEqual(client.jobs.active_count(), 1)

        self.server.cancel_job("a1", "att-dup", reason="测试结束")
        self.assertEqual(self.wait_result("att-dup")["outcome"], "cancelled")
        self.assertTrue(wait_until(
            lambda: self.server.get_job_result("att-dup") is not None))
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 0))

    def test_draining_rejects_new_jobs_while_existing_can_finish(self):
        client = self.make_client()
        self.server.start_job("a1", self.payload(
            "att-running", mode="long", job_id="job-running"))
        self.assertTrue(wait_until(lambda: client.jobs.active_count() == 1))
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta(
                "a1", "att-running")["acked_seq"] >= 1))
        client.jobs.begin_drain()
        with self.assertRaises(AgentRemoteError) as ctx:
            self.server.start_job("a1", self.payload(
                "att-new", job_id="job-new"))
        self.assertEqual(ctx.exception.code, "agent_draining")
        self.assertEqual(client.jobs.active_count(), 1)
        self.server.cancel_job("a1", "att-running", reason="测试结束")
        self.assertEqual(self.wait_result("att-running")["outcome"],
                         "cancelled")

    def test_spool_cap_records_gap_and_task_continues(self):
        self.make_client(log_spool_max_lines=3)
        self.server.start_job("a1", self.payload(
            "att-gap", mode="stream", lines=10, delay=0.0,
            job_id="job-gap"))
        result = self.wait_result("att-gap")
        self.assertEqual(result["outcome"], "succeeded")
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta("a1", "att-gap")["acked_seq"]
            >= 10))
        meta = self.log_store.get_meta("a1", "att-gap")
        self.assertEqual(meta["acked_seq"], 10)
        covered = set()
        for gap in meta["gaps"]:
            covered.update(range(gap["from"], gap["to"] + 1))
        self.assertTrue(set(range(4, 11)) <= covered)
        self.assertEqual(len(self.log_store.read_log("a1", "att-gap")), 3)


if __name__ == "__main__":
    unittest.main()
