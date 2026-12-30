# -*- coding: utf-8 -*-
"""控制面派发、租约恢复、取消和模板导入集成测试。"""
import sys
import tempfile
import time
import unittest
from pathlib import Path

from coinpilot.agent.client import AgentClient
from coinpilot.agent.config import AgentConfig
from coinpilot.agent.jobs import AgentJobManager
from coinpilot.control import ControlStore
from coinpilot.control.agent_server import AgentServer
from coinpilot.control.dispatcher import ControlDispatcher
from coinpilot.control.log_store import LogStore
from coinpilot.control.templates import (create_job_from_template,
                                          import_plan_template)
from tests.test_agent_jobs import FAKE_JOB, wait_until


class MultiBackend:
    def __init__(self, states, identities):
        self.states = dict(states)
        self.identities = dict(identities)

    def list_devices(self):
        return dict(self.states)

    def read_identity(self, serial):
        return self.identities.get(serial)


class DispatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / "fake_job.py"
        self.script.write_text(FAKE_JOB, encoding="utf-8")
        self.store = ControlStore(self.root / "control.db")
        self.log_store = LogStore(self.root / "logs")
        self.server = AgentServer(
            self.store, "127.0.0.1", 0,
            heartbeat_interval=1.0, inventory_interval=60.0,
            log_store=self.log_store).start()
        self.clients = {}
        self.dispatchers = []

    def tearDown(self):
        for dispatcher in reversed(self.dispatchers):
            dispatcher.stop()
        for client in self.clients.values():
            client.jobs.shutdown()
            client.close()
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def add_client(self, agent_id, device_id, address, **overrides):
        _, token = self.store.create_agent_with_token(
            "linux-" + agent_id, agent_id=agent_id)
        self.store.add_device(
            device_id, agent_id, name=device_id, address=address,
            connection_status="online")
        backend = MultiBackend({address: "device"}, {address: device_id})
        data = dict(
            agent_id=agent_id,
            server_host="127.0.0.1", server_port=self.server.port,
            discover_usb=False, connect_timeout=2.0, request_timeout=2.0,
            heartbeat_interval=60.0, inventory_interval=60.0,
            run_root=str(self.root / agent_id / "attempts"),
            state_root=str(self.root / agent_id / "state"),
            incident_root=str(self.root / agent_id / "incidents"),
            log_spool_max_lines=1000, log_spool_max_bytes=1024 * 1024,
            log_chunk_lines=50, log_flush_interval=0.03,
            cancel_grace_seconds=0.5, lease_renew_interval=0.08)
        data.update(overrides)
        data["token"] = token
        config = AgentConfig(**data)
        client = AgentClient(config, backend)
        client.jobs = AgentJobManager(
            client, config, backend,
            command_builder=lambda path: [sys.executable, str(self.script),
                                          "--job-file", str(path)])
        self.clients[agent_id] = client
        client.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected(agent_id)))
        return client

    def start_dispatcher(self, **kwargs):
        data = dict(lease_seconds=1.0, tick_interval=0.03,
                    startup_grace=0.0, start_timeout=1.5)
        data.update(kwargs)
        dispatcher = ControlDispatcher(self.store, self.server, **data)
        dispatcher.start()
        self.dispatchers.append(dispatcher)
        return dispatcher

    @staticmethod
    def snapshot(mode="ok", lines=2, delay=0.0, seconds=2.0):
        return {"tasks": [{
            "app": "fake", "task": "fake",
            "params": {"mode": mode, "lines": lines, "delay": delay,
                       "seconds": seconds},
        }]}

    def wait_job(self, job_id, statuses=("succeeded",), timeout=10.0):
        self.assertTrue(wait_until(
            lambda: self.store.get_job(job_id)["status"] in statuses,
            timeout=timeout),
            f"job {job_id}: {self.store.get_job(job_id)['status']}")
        return self.store.get_job(job_id)

    def test_dispatch_runs_jobs_sequentially_and_records_results(self):
        self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        first = self.store.create_job(
            "serial:D1", self.snapshot("ok", lines=2), job_id="j1")
        second = self.store.create_job(
            "serial:D1", self.snapshot("ok", lines=2), job_id="j2")
        self.start_dispatcher(lease_seconds=1.5)

        job1 = self.wait_job("j1")
        job2 = self.wait_job("j2")
        self.assertEqual((job1["status"], job2["status"]),
                         ("succeeded", "succeeded"))
        attempts1 = self.store.list_attempts("j1")
        attempts2 = self.store.list_attempts("j2")
        self.assertEqual(len(attempts1), 1)
        self.assertEqual(len(attempts2), 1)
        self.assertEqual(attempts1[0]["status"], "succeeded")
        self.assertEqual(attempts2[0]["status"], "succeeded")
        self.assertEqual(attempts1[0]["number"], 1)
        self.assertEqual(attempts2[0]["number"], 1)
        self.assertEqual(job1["result"]["result"]["status"], "succeeded")
        self.assertTrue(job1["result"]["events"])
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta(
                "a1", attempts1[0]["id"])["acked_seq"] >= 2))
        self.assertIsNone(
            self.store.get_device("serial:D1")["blocked_by_job_id"])

    def test_disconnect_quarantines_only_that_agent_and_manual_requeue(self):
        client1 = self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        self.add_client("a2", "serial:D2", "192.0.2.20:5555")
        self.store.create_job(
            "serial:D1", self.snapshot("long", seconds=1.2), job_id="j-long")
        self.store.create_job(
            "serial:D2", self.snapshot("ok", lines=1), job_id="j-other")
        dispatcher = self.start_dispatcher(lease_seconds=0.4)

        self.wait_job("j-other")
        self.wait_job("j-long", statuses=("running",))

        client1.close()
        job = self.wait_job("j-long", statuses=("unknown",), timeout=5.0)
        self.assertEqual(job["status"], "unknown")
        self.assertEqual(
            self.store.get_device("serial:D1")["blocked_by_job_id"], "j-long")
        self.assertEqual(self.store.get_job("j-other")["status"], "succeeded")
        self.assertEqual(len(self.store.list_attempts("j-long")), 1)

        client1.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1")))
        self.assertTrue(wait_until(
            lambda: client1.jobs.active_count() == 0, timeout=5.0))
        self.assertEqual(self.store.get_job("j-long")["status"], "unknown")

        resolved = self.store.resolve_unknown_job(
            "j-long", "requeue", note="核对后重排")
        self.assertEqual(resolved["status"], "queued")
        done = self.wait_job("j-long", timeout=6.0)
        self.assertEqual(done["status"], "succeeded")
        attempts = self.store.list_attempts("j-long")
        self.assertEqual([item["number"] for item in attempts], [1, 2])
        self.assertEqual(attempts[0]["status"], "unknown")
        self.assertEqual(attempts[1]["status"], "succeeded")
        self.assertEqual(dispatcher.store.get_job("j-other")["status"],
                         "succeeded")

    def test_controller_restart_does_not_drop_running_attempt(self):
        self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        self.store.create_job(
            "serial:D1", self.snapshot("long", seconds=0.8), job_id="j1")
        first = self.start_dispatcher(lease_seconds=0.4)
        self.wait_job("j1", statuses=("running",))
        first.stop()
        self.dispatchers.remove(first)

        second = self.start_dispatcher(
            lease_seconds=0.4, startup_grace=0.4)
        done = self.wait_job("j1", statuses=("succeeded",), timeout=6.0)
        self.assertEqual(done["status"], "succeeded")
        attempts = self.store.list_attempts("j1")
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0]["status"], "succeeded")
        self.assertIsNotNone(second)

    def test_cancel_queued_and_running_jobs(self):
        self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        queued = self.store.create_job(
            "serial:D1", self.snapshot("ok"), job_id="j-queued")
        dispatcher = self.start_dispatcher(startup_grace=10.0)
        cancelled = dispatcher.cancel_job("j-queued", actor="admin")
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.store.list_attempts("j-queued"), [])

        self.store.create_job(
            "serial:D1", self.snapshot("cancel"), job_id="j-cancel")
        dispatcher.startup_grace = 0.0
        dispatcher._started = time.monotonic() - 10.0
        self.wait_job("j-cancel", statuses=("running",))
        attempt = self.store.list_attempts("j-cancel")[-1]
        self.assertTrue(wait_until(
            lambda: self.log_store.get_meta(
                "a1", attempt["id"])["acked_seq"] >= 1))
        dispatcher.cancel_job("j-cancel", actor="admin")
        done = self.wait_job("j-cancel", statuses=("cancelled",), timeout=5.0)
        self.assertEqual(done["status"], "cancelled")
        self.assertEqual(done["result"]["result"]["status"], "cancelled")
        self.assertIsNone(
            self.store.get_device("serial:D1")["blocked_by_job_id"])

    def test_draining_agent_keeps_job_queued_until_replacement_connects(self):
        client = self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        client.jobs.begin_drain()
        self.store.create_job(
            "serial:D1", self.snapshot("ok", lines=1), job_id="j-drain")
        self.start_dispatcher(lease_seconds=1.5)
        self.assertTrue(wait_until(
            lambda: len(self.store.list_attempts("j-drain")) == 1
            and self.store.list_attempts("j-drain")[0]["status"]
            == "rejected", timeout=5.0))
        time.sleep(0.3)
        attempts = self.store.list_attempts("j-drain")
        # 排空期间不再向该代理重复投递，也不把作业标成结果未知。
        self.assertEqual(len(attempts), 1)
        self.assertIn("agent_draining", attempts[0]["error"])
        self.assertEqual(self.store.get_job("j-drain")["status"], "queued")
        self.assertIsNone(
            self.store.get_device("serial:D1")["blocked_by_job_id"])

        # 旧代理退出，新代理连接接管后继续派发同一作业。
        client.jobs.shutdown()
        client.close()
        self.assertTrue(wait_until(
            lambda: not self.server.is_connected("a1"), timeout=3.0))
        backend = MultiBackend(
            {"192.0.2.10:5555": "device"},
            {"192.0.2.10:5555": "serial:D1"})
        replacement = AgentClient(client.config, backend)
        replacement.jobs = AgentJobManager(
            replacement, client.config, backend,
            command_builder=lambda path: [sys.executable, str(self.script),
                                          "--job-file", str(path)])
        self.clients["a1"] = replacement
        replacement.connect()
        self.assertTrue(wait_until(
            lambda: self.server.is_connected("a1"), timeout=3.0))
        done = self.wait_job("j-drain", timeout=8.0)
        self.assertEqual(done["status"], "succeeded")
        attempts = self.store.list_attempts("j-drain")
        self.assertEqual([item["number"] for item in attempts], [1, 2])
        self.assertEqual([item["status"] for item in attempts],
                         ["rejected", "succeeded"])
        self.assertIsNone(
            self.store.get_device("serial:D1")["blocked_by_job_id"])

    def test_device_unavailable_rejects_without_retry_storm(self):
        client = self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        client.jobs.backend.states.clear()
        self.store.create_job(
            "serial:D1", self.snapshot("ok", lines=1), job_id="j-unavailable")
        self.start_dispatcher(lease_seconds=1.5)
        self.assertTrue(wait_until(
            lambda: len(self.store.list_attempts("j-unavailable")) == 1
            and self.store.list_attempts("j-unavailable")[0]["status"]
            == "rejected", timeout=5.0))
        time.sleep(0.4)
        attempts = self.store.list_attempts("j-unavailable")
        # 冷却期间不重复创建拒绝尝试，也不把作业标成结果未知。
        self.assertEqual(len(attempts), 1)
        self.assertIn("device_unavailable", attempts[0]["error"])
        self.assertEqual(
            self.store.get_job("j-unavailable")["status"], "queued")
        self.assertIsNone(
            self.store.get_device("serial:D1")["blocked_by_job_id"])
        client.jobs.backend.states["192.0.2.10:5555"] = "device"
        done = self.wait_job("j-unavailable", timeout=8.0)
        self.assertEqual(done["status"], "succeeded")
        attempts = self.store.list_attempts("j-unavailable")
        self.assertEqual([item["status"] for item in attempts],
                         ["rejected", "succeeded"])

    def test_device_unavailable_backoff_grows_and_marks_device_offline(self):
        self.add_client("a1", "serial:D1", "192.0.2.10:5555")
        dispatcher = ControlDispatcher(self.store, self.server)
        self.assertEqual(
            [dispatcher._device_backoff_seconds(n)
             for n in (1, 2, 3, 4, 10)],
            [2.0, 4.0, 8.0, 16.0, 300.0])
        dispatcher._note_device_failure("a1", "serial:D1")
        self.assertEqual(dispatcher._device_failures[("a1", "serial:D1")], 1)
        self.assertEqual(
            self.store.get_device("serial:D1")["connection_status"], "online")
        dispatcher._note_device_failure("a1", "serial:D1")
        dispatcher._note_device_failure("a1", "serial:D1")
        self.assertEqual(dispatcher._device_failures[("a1", "serial:D1")], 3)
        self.assertEqual(
            self.store.get_device("serial:D1")["connection_status"], "offline")
        dispatcher.reset_device_retry("serial:D1")
        self.assertNotIn(("a1", "serial:D1"), dispatcher._device_failures)
        self.assertNotIn(("a1", "serial:D1"), dispatcher._device_retry_after)

    def test_default_lease_seconds_is_120(self):
        from coinpilot.control.server import build_parser
        args = build_parser().parse_args([])
        self.assertEqual(args.lease_seconds, 120.0)
        dispatcher = ControlDispatcher(self.store, self.server)
        self.assertEqual(dispatcher.lease_seconds, 120.0)

    def test_template_import_preserves_plan_snapshot(self):
        path = self.root / "plan.toml"
        path.write_text(
            "version = 2\n"
            "name = \"模板测试\"\n"
            "rounds = 2\n"
            "default_app = \"kuaishou\"\n"
            "[[tasks]]\n"
            "id = \"walk\"\n"
            "task = \"walk-coin\"\n"
            "params = { max_rounds = \"random(1, 3)\" }\n",
            encoding="utf-8")
        template = import_plan_template(
            self.store, path, name="导入模板", template_id="t1")
        self.assertEqual(template["definition"]["plan"]["rounds"], 2)
        self.assertEqual(
            template["definition"]["plan"]["tasks"][0]["params"]["max_rounds"],
            "random(1, 3)")
        self.store.create_agent("template-agent", agent_id="a1")
        self.store.add_device("serial:TEMPLATE", "a1",
                              connection_status="online")
        job = create_job_from_template(
            self.store, "serial:TEMPLATE", "t1")
        self.assertEqual(job["plan_snapshot"], template["definition"])
        payload = ControlDispatcher._start_payload(
            job, {"id": "attempt-x", "lease_token": 1},
            {"address": "192.0.2.99:5555"})
        self.assertEqual(payload["plan"], template["definition"]["plan"])
        self.assertEqual(
            payload["plan"]["tasks"][0]["params"]["max_rounds"],
            "random(1, 3)")


if __name__ == "__main__":
    unittest.main()
