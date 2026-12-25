# -*- coding: utf-8 -*-
"""SQLite 控制面存储：互斥占用、租约、未知结果、定时去重和备份。"""
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from coinpilot.control import (ControlError, ControlStore,
                               IdempotencyConflict, InvalidTransition,
                               LeaseMismatch, NotFoundError,
                               backup_database, connect,
                               current_schema_version, restore_database)
from coinpilot.control.auth import verify_token
from coinpilot.control.db import LATEST_SCHEMA_VERSION, apply_migrations

BASE = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
PLAN = {"version": 2, "name": "日常", "tasks": [
    {"task": "walk-coin"}]}


class ControlStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "control.db"
        self.store = ControlStore(self.db)
        self.store.create_agent("agent-1", agent_id="a1")
        self.store.add_device("d1", "a1", name="phone-1")
        self.store.add_device("d2", "a1", name="phone-2")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _job(self, device_id="d1", **kwargs):
        return self.store.create_job(device_id, PLAN, now=BASE, **kwargs)

    def _dispatch(self, device_id="d1", **kwargs):
        return self.store.dispatch_next(
            "a1", device_id=device_id, now=kwargs.pop("now", BASE),
            **kwargs)

    def _active(self, device_id="d1", now=BASE, start=True):
        dispatched = self._dispatch(device_id=device_id, now=now)
        self.assertIsNotNone(dispatched)
        attempt = dispatched["attempt"]
        self.store.accept_attempt(attempt["id"], attempt["lease_token"],
                                  now=now + timedelta(seconds=1))
        if start:
            self.store.start_attempt(attempt["id"], attempt["lease_token"],
                                     now=now + timedelta(seconds=2))
        return dispatched["job"], attempt

    def test_schema_migrations_and_backup_restore(self):
        check = connect(self.db)
        try:
            self.assertEqual(current_schema_version(check),
                             LATEST_SCHEMA_VERSION)
        finally:
            check.close()
        self.store.create_job("d2", PLAN, job_id="job-b")
        backup = backup_database(self.db, self.root / "backup" / "snap.db")
        self.assertTrue(backup.exists())
        self.store.create_job("d2", PLAN, job_id="job-c")
        self.assertEqual(len(self.store.list_jobs()), 2)
        self.store.close()

        restored_path = self.root / "empty" / "restored.db"
        restore_database(backup, restored_path)
        with ControlStore(restored_path) as restored:
            self.assertEqual(
                [job["id"] for job in restored.list_jobs()], ["job-b"])
            self.assertEqual(restored.get_device("d1")["name"], "phone-1")
        conn = connect(restored_path)
        try:
            self.assertEqual(apply_migrations(conn), [])
        finally:
            conn.close()

    def test_device_rename_keeps_manual_name(self):
        renamed = self.store.set_device_name("d1", "  客厅手机  ",
                                             actor="admin", now=BASE)
        self.assertEqual(renamed["name"], "客厅手机")
        # 代理重新上报清单不会覆盖人工名。
        self.store.apply_inventory("a1", [{
            "kind": "device", "identity": "d1", "address": "192.0.2.1:5555",
            "connection_status": "online", "name": "reported-name",
        }], now=BASE)
        self.assertEqual(self.store.get_device("d1")["name"], "客厅手机")
        # 清空名称后回落到代理上报名。
        self.store.set_device_name("d1", "", actor="admin", now=BASE)
        self.assertEqual(self.store.get_device("d1")["name"], "")
        with self.assertRaises(ControlError):
            self.store.set_device_name("d1", "x" * 101)

    def test_list_jobs_order_status_filter_and_cursor(self):
        for index in range(4):
            self.store.create_job(
                "d1", PLAN, job_id=f"j{index}",
                now=f"2026-12-17T10:0{index}:00+00:00")
        self.assertEqual(
            [job["id"] for job in self.store.list_jobs(limit=2)],
            ["j0", "j1"])
        self.assertEqual(
            [job["id"] for job in
             self.store.list_jobs(limit=2, order="desc")],
            ["j3", "j2"])
        page = self.store.list_jobs(limit=2, order="desc")
        rest = self.store.list_jobs(
            limit=10, order="desc",
            before_created_at=page[-1]["created_at"],
            before_id=page[-1]["id"])
        self.assertEqual([job["id"] for job in rest], ["j1", "j0"])

        self.store.cancel_job("j0")
        self.store.cancel_job("j1")
        self.assertEqual(
            [job["id"] for job in self.store.list_jobs(
                status="cancelled", limit=1, order="desc")],
            ["j1"])
        self.assertEqual(
            [job["id"] for job in self.store.list_jobs(
                status=("queued", "cancelled"), limit=10, order="desc")],
            ["j3", "j2", "j1", "j0"])
        with self.assertRaises(ControlError):
            self.store.list_jobs(order="random")

    def test_job_status_counts_and_active_by_device(self):
        self.store.create_job("d1", PLAN, job_id="j1")
        self.store.create_job("d1", PLAN, job_id="j2")
        self.store.create_job("d2", PLAN, job_id="j3")
        counts = self.store.job_status_counts()
        self.assertEqual(counts["d1"]["queued"], 2)
        self.assertEqual(counts["d2"]["queued"], 1)
        self.assertEqual(self.store.active_jobs_by_device(), {})
        self._dispatch("d1")
        counts = self.store.job_status_counts()
        self.assertEqual(counts["d1"], {"leased": 1, "queued": 1})
        self.assertEqual(
            self.store.active_jobs_by_device()["d1"]["id"], "j1")

    def test_idempotent_create_and_conflict(self):
        first = self.store.create_job(
            "d1", PLAN, idempotency_key="request-1", now=BASE)
        second = self.store.create_job(
            "d1", PLAN, idempotency_key="request-1", now=BASE)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.store.list_jobs()), 1)

        with self.assertRaises(IdempotencyConflict):
            self.store.create_job(
                "d2", PLAN, idempotency_key="request-1", now=BASE)
        with self.assertRaises(IdempotencyConflict):
            self.store.create_job(
                "d1", {"version": 2, "tasks": [{"task": "search-coin"}]},
                idempotency_key="request-1", now=BASE)

    def test_two_dispatches_cannot_occupy_same_device(self):
        self._job("d1", job_id="j1")
        self._job("d1", job_id="j2")
        other = ControlStore(self.db)
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def worker(store):
            barrier.wait()
            result = store.dispatch_next("a1", device_id="d1", now=BASE)
            with lock:
                results.append(result)

        t1 = threading.Thread(target=worker, args=(self.store,))
        t2 = threading.Thread(target=worker, args=(other,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        other.close()

        won = [result for result in results if result is not None]
        self.assertEqual(len(won), 1)
        self.assertEqual(len(self.store.list_active_attempts(agent_id="a1")), 1)
        statuses = sorted(job["status"]
                          for job in self.store.list_jobs(device_id="d1"))
        self.assertEqual(statuses, ["leased", "queued"])

    def test_different_devices_are_dispatched_independently(self):
        self._job("d1", job_id="j1")
        self._job("d2", job_id="j2")
        first = self._dispatch("d1")
        second = self._dispatch("d2")
        self.assertEqual(first["job"]["id"], "j1")
        self.assertEqual(second["job"]["id"], "j2")
        self.assertEqual(len(self.store.list_active_attempts()), 2)

    def test_attempt_lifecycle_and_manual_retry_creates_new_attempt(self):
        job = self._job("d1", job_id="j1")
        dispatched = self._dispatch("d1")
        attempt = dispatched["attempt"]
        self.assertEqual(attempt["status"], "offered")
        self.assertEqual(dispatched["job"]["status"], "leased")

        with self.assertRaises(LeaseMismatch):
            self.store.accept_attempt(attempt["id"], 999, now=BASE)
        accepted = self.store.accept_attempt(
            attempt["id"], attempt["lease_token"], now=BASE + timedelta(seconds=1))
        self.assertEqual(accepted["status"], "accepted")
        running = self.store.start_attempt(
            attempt["id"], attempt["lease_token"],
            now=BASE + timedelta(seconds=2))
        self.assertEqual(running["status"], "running")
        self.assertEqual(self.store.get_job("j1")["status"], "running")

        renewed = self.store.renew_attempt(
            attempt["id"], attempt["lease_token"],
            now=BASE + timedelta(seconds=30), lease_seconds=120)
        self.assertGreater(renewed["lease_expires_at"],
                           attempt["lease_expires_at"])

        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "succeeded",
            result={"status": "succeeded"},
            now=BASE + timedelta(seconds=40))
        succeeded = self.store.get_job("j1")
        self.assertEqual(succeeded["status"], "succeeded")
        self.assertEqual(succeeded["result"], {"status": "succeeded"})
        with self.assertRaises(InvalidTransition):
            self.store.retry_job("j1", now=BASE + timedelta(seconds=41))

    def test_manual_retry_requeues_and_dispatches_second_attempt(self):
        self._job("d1", job_id="j1")
        job, attempt = self._active("d1")
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "failed",
            error="failed", now=BASE + timedelta(seconds=5))
        retried = self.store.retry_job(
            "j1", now=BASE + timedelta(seconds=6), actor="admin")
        self.assertEqual(retried["status"], "queued")
        self.assertIsNone(retried["result"])
        self.assertIsNone(retried["started_at"])

        again = self._dispatch("d1", now=BASE + timedelta(seconds=7))
        self.assertEqual(again["job"]["id"], "j1")
        self.assertEqual(again["attempt"]["number"], 2)
        self.assertGreater(again["attempt"]["lease_token"],
                           attempt["lease_token"])
        attempts = self.store.list_attempts("j1")
        self.assertEqual([a["status"] for a in attempts],
                         ["failed", "offered"])

    def test_expired_unaccepted_attempt_is_released_safely(self):
        self._job("d1", job_id="j1")
        first = self._dispatch("d1")
        attempt = first["attempt"]
        with self.assertRaises(InvalidTransition):
            self.store.expire_attempt(
                attempt["id"], now=BASE + timedelta(seconds=10))
        with self.assertRaises(InvalidTransition):
            self.store.accept_attempt(
                attempt["id"], attempt["lease_token"],
                now=BASE + timedelta(seconds=61))
        expired = self.store.expire_attempt(
            attempt["id"], now=BASE + timedelta(seconds=61))
        self.assertEqual(expired["status"], "expired")
        job = self.store.get_job("j1")
        self.assertEqual(job["status"], "queued")
        self.assertIsNone(self.store.get_device("d1")["blocked_by_job_id"])

        second = self._dispatch("d1", now=BASE + timedelta(seconds=62))
        self.assertEqual(second["attempt"]["number"], 2)

    def test_delivered_unconfirmed_offer_is_quarantined_not_requeued(self):
        self._job("d1", job_id="j1")
        dispatched = self._dispatch("d1")
        attempt = dispatched["attempt"]
        marked = self.store.mark_attempt_delivered(
            attempt["id"], attempt["lease_token"], now=BASE)
        self.assertIsNotNone(marked["delivered_at"])
        expired = self.store.expire_attempt(
            attempt["id"], now=BASE + timedelta(seconds=61))
        self.assertEqual(expired["status"], "unknown")
        job = self.store.get_job("j1")
        self.assertEqual(job["status"], "unknown")
        self.assertEqual(self.store.get_device("d1")["blocked_by_job_id"], "j1")
        self.assertIsNone(self._dispatch("d1", now=BASE + timedelta(seconds=62)))

    def test_dispatch_can_require_online_device(self):
        self.store.set_device_connection("d1", "offline", now=BASE)
        self._job("d1", job_id="j1")
        self.assertIsNone(self.store.dispatch_next(
            "a1", device_id="d1", now=BASE, require_online=True))
        self.store.set_device_connection("d1", "online", now=BASE)
        dispatched = self.store.dispatch_next(
            "a1", device_id="d1", now=BASE, require_online=True)
        self.assertEqual(dispatched["job"]["id"], "j1")

    def test_accepted_lease_expiry_quarantines_device_until_resolved(self):
        self._job("d1", job_id="j1")
        self._job("d1", job_id="j2")
        _, attempt = self._active("d1")
        expired = self.store.expire_attempt(
            attempt["id"], now=BASE + timedelta(seconds=61))
        self.assertEqual(expired["status"], "unknown")
        self.assertEqual(self.store.get_job("j1")["status"], "unknown")
        device = self.store.get_device("d1")
        self.assertEqual(device["blocked_by_job_id"], "j1")
        self.assertIsNone(self._dispatch("d1", now=BASE + timedelta(seconds=62)))

        resolved = self.store.resolve_unknown_job(
            "j1", "requeue", note="核对手机未执行",
            now=BASE + timedelta(seconds=70), actor="admin")
        self.assertEqual(resolved["status"], "queued")
        self.assertIsNone(self.store.get_device("d1")["blocked_by_job_id"])
        attempts = self.store.list_attempts("j1")
        self.assertEqual(attempts[0]["resolution"],
                         "confirmed_not_executed")
        next_dispatch = self._dispatch("d1", now=BASE + timedelta(seconds=71))
        self.assertIn(next_dispatch["job"]["id"], ("j1", "j2"))

    def test_unknown_outcomes_resolve_by_complete_requeue_or_abandon(self):
        expected = {
            "complete": ("succeeded", "marked_completed"),
            "requeue": ("queued", "confirmed_not_executed"),
            "abandon": ("failed", "abandoned"),
        }
        for index, (decision, (status, resolution)) in enumerate(
                expected.items(), 1):
            device_id = f"u{index}"
            self.store.add_device(device_id, "a1")
            self._job(device_id, job_id=f"unknown-{index}")
            _, attempt = self._active(device_id)
            self.store.finish_attempt(
                attempt["id"], attempt["lease_token"], "unknown",
                error="lost", now=BASE + timedelta(seconds=5))
            self.assertEqual(
                self.store.get_job(f"unknown-{index}")["status"], "unknown")
            self.assertEqual(
                self.store.get_device(device_id)["blocked_by_job_id"],
                f"unknown-{index}")
            result = self.store.resolve_unknown_job(
                f"unknown-{index}", decision, note="人工核对",
                now=BASE + timedelta(seconds=10))
            self.assertEqual(result["status"], status)
            latest = self.store.list_attempts(f"unknown-{index}")[-1]
            self.assertEqual(latest["resolution"], resolution)
            self.assertIsNone(
                self.store.get_device(device_id)["blocked_by_job_id"])

        with self.assertRaises(InvalidTransition):
            self.store.resolve_unknown_job("unknown-1", "requeue")

    def test_unknown_block_does_not_clear_operator_pause(self):
        self._job("d1", job_id="j1")
        _, attempt = self._active("d1")
        self.store.set_device_paused("d1", True, reason="operator")
        self.store.finish_attempt(
            attempt["id"], attempt["lease_token"], "unknown",
            now=BASE + timedelta(seconds=5))
        self.store.resolve_unknown_job(
            "j1", "complete", now=BASE + timedelta(seconds=10))
        device = self.store.get_device("d1")
        self.assertEqual(device["dispatch_paused"], 1)
        self.assertIsNone(device["blocked_by_job_id"])
        self._job("d1", job_id="j2")
        self.assertIsNone(self._dispatch("d1", now=BASE + timedelta(seconds=11)))

        self.store.set_device_paused("d1", False, now=BASE + timedelta(seconds=12))
        dispatched = self._dispatch("d1", now=BASE + timedelta(seconds=13))
        self.assertEqual(dispatched["job"]["id"], "j2")

    def test_device_disable_blocks_dispatch_schedule_jobs_and_inventory(self):
        self._job("d1", job_id="j1")
        self.store.set_device_connection("d1", "online", now=BASE)
        device = self.store.set_device_disabled(
            "d1", True, reason="带手机出门", actor="admin", now=BASE)
        self.assertIsNotNone(device["disabled_at"])
        self.assertEqual(device["disabled_reason"], "带手机出门")
        self.assertEqual(device["connection_status"], "offline")
        # 排队中的作业保留但不下发
        self.assertIsNone(self._dispatch("d1", now=BASE))
        with self.assertRaises(ControlError):
            self._job("d1", job_id="j2")
        # 定时触发跳过并记录原因
        self.store.create_schedule(
            "daily", "0 8 * * *", "Asia/Shanghai", "device", "d1",
            PLAN, schedule_id="s1", busy_policy="skip", now=BASE)
        slot = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
        result = self.store.trigger_schedule_occurrence(
            "s1", slot, "d1", now=BASE)
        self.assertTrue(result["created"])
        self.assertEqual(result["occurrence"]["outcome"], "skipped")
        self.assertEqual(result["occurrence"]["reason"], "device_disabled")
        self.assertIsNone(result["job"])
        # 清单上报不会把已下线设备改回在线
        results = self.store.apply_inventory("a1", [{
            "kind": "device", "address": "192.0.2.10:5555",
            "identity": "d1", "connection_status": "online",
        }])
        self.assertEqual(results[0]["outcome"], "ignored")
        self.assertEqual(
            self.store.get_device("d1")["connection_status"], "offline")
        # 恢复上线后可继续派发排队作业
        self.store.set_device_disabled("d1", False, actor="admin", now=BASE)
        dispatched = self._dispatch("d1", now=BASE)
        self.assertEqual(dispatched["job"]["id"], "j1")
        kinds = [e["kind"] for e in self.store.list_events(device_id="d1")]
        self.assertIn("device_disabled", kinds)
        self.assertIn("device_enabled", kinds)

    def test_device_disable_rejected_with_active_job(self):
        self._job("d1", job_id="j1")
        self._active("d1")
        with self.assertRaises(ControlError):
            self.store.set_device_disabled(
                "d1", True, now=BASE + timedelta(seconds=3))
        self.assertIsNone(self.store.get_device("d1")["disabled_at"])

    def test_restart_reconciliation_is_read_only(self):
        self._job("d1", job_id="j1")
        _, attempt = self._active("d1", now=BASE)
        self.store.close()

        self.store = ControlStore(self.db)
        job = self.store.get_job("j1")
        self.assertEqual(job["status"], "running")
        active = self.store.list_active_attempts(agent_id="a1")
        self.assertEqual([a["id"] for a in active], [attempt["id"]])
        with self.assertRaises(InvalidTransition):
            self.store.expire_attempt(
                attempt["id"], now=BASE + timedelta(seconds=3))
        self.assertEqual(self.store.get_job("j1")["status"], "running")

    def test_schedule_occurrences_are_unique_and_record_skips(self):
        schedule = self.store.create_schedule(
            "daily", "0 8 * * *", "Asia/Shanghai", "device", "d1",
            PLAN, schedule_id="s1", busy_policy="skip", now=BASE)
        scheduled = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
        first = self.store.trigger_schedule_occurrence(
            "s1", scheduled, "d1", now=BASE)
        second = self.store.trigger_schedule_occurrence(
            "s1", scheduled, "d1", now=BASE)
        self.assertTrue(first["created"])
        self.assertIsNotNone(first["job"])
        self.assertFalse(second["created"])
        self.assertEqual(second["job"]["id"], first["job"]["id"])
        self.assertEqual(len(self.store.list_jobs()), 1)

        next_slot = scheduled + timedelta(days=1)
        skipped = self.store.trigger_schedule_occurrence(
            "s1", next_slot, "d1", now=BASE)
        repeat = self.store.trigger_schedule_occurrence(
            "s1", next_slot, "d1", now=BASE)
        self.assertTrue(skipped["created"])
        self.assertEqual(skipped["occurrence"]["outcome"], "skipped")
        self.assertEqual(skipped["occurrence"]["reason"], "device_busy")
        self.assertIsNone(skipped["job"])
        self.assertFalse(repeat["created"])
        self.assertEqual(len(self.store.list_jobs()), 1)
        self.assertEqual(schedule["busy_policy"], "skip")

    def test_schedule_group_target_and_queue_policy(self):
        self.store.create_device_group("组", group_id="g1", now=BASE)
        self.store.set_group_members("g1", ["d1"], now=BASE)
        schedule = self.store.create_schedule(
            "group", "0 8 * * *", "Asia/Shanghai", "group", "g1",
            PLAN, schedule_id="s-group", busy_policy="queue", now=BASE)
        self.assertEqual(schedule["target_type"], "group")
        slot = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
        first = self.store.trigger_schedule_occurrence(
            "s-group", slot, "d1", now=BASE)
        second = self.store.trigger_schedule_occurrence(
            "s-group", slot + timedelta(days=1), "d1", now=BASE)
        self.assertTrue(first["created"])
        self.assertTrue(second["created"])
        self.assertEqual(len(self.store.list_jobs()), 2)
        with self.assertRaises(ControlError):
            self.store.trigger_schedule_occurrence(
                "s-group", slot + timedelta(days=2), "d2", now=BASE)

    def test_template_update_increments_revision(self):
        template = self.store.create_template(
            "日常", PLAN, template_id="t1", now=BASE)
        updated = self.store.update_template(
            "t1", definition={"version": 2, "tasks": [{"task": "walk-coin"},
                                                       {"task": "search-coin"}]},
            now=BASE)
        self.assertEqual(updated["revision"], template["revision"] + 1)
        self.assertEqual(len(updated["definition"]["tasks"]), 2)

    def test_rotate_agent_token_replaces_hash_and_clears_revocation(self):
        agent, old_token = self.store.create_agent_with_token(
            "local", now=BASE)
        revoked = self.store.revoke_agent_token(agent["id"], now=BASE)
        self.assertTrue(revoked["token_revoked_at"])

        rotated, new_token = self.store.rotate_agent_token(
            agent["id"], now=BASE)
        self.assertNotEqual(new_token, old_token)
        self.assertIsNone(rotated["token_revoked_at"])
        self.assertEqual(rotated["status"], "offline")
        self.assertTrue(verify_token(new_token, rotated["token_hash"]))
        self.assertFalse(verify_token(old_token, rotated["token_hash"]))

    def test_set_user_password_invalidates_sessions(self):
        user = self.store.create_user("admin", "secret123", now=BASE)
        session = self.store.create_session(user["id"], now=BASE)
        self.assertIsNotNone(self.store.verify_user("admin", "secret123"))

        self.store.set_user_password("admin", "newpass456", now=BASE)
        self.assertIsNone(self.store.verify_user("admin", "secret123"))
        self.assertIsNotNone(self.store.verify_user("admin", "newpass456"))
        self.assertIsNone(self.store.get_session(session["token"], now=BASE))
        with self.assertRaises(NotFoundError):
            self.store.set_user_password("nobody", "newpass456", now=BASE)


    def test_template_revision_copy_and_delete(self):
        template = self.store.create_template(
            "模板A", PLAN, template_id="t1", now=BASE)
        renamed = self.store.update_template("t1", name="模板B", now=BASE)
        self.assertEqual(renamed["revision"], template["revision"])
        self.assertEqual(renamed["name"], "模板B")
        changed = self.store.update_template(
            "t1", definition={"version": 2, "tasks": [
                {"task": "walk-coin"}, {"task": "search-coin"}]},
            now=BASE)
        self.assertEqual(changed["revision"], template["revision"] + 1)

        copied = self.store.copy_template("t1", now=BASE)
        self.assertEqual(copied["name"], "模板B 副本")
        self.assertEqual(copied["revision"], 1)
        self.assertEqual(copied["definition"], changed["definition"])
        copied2 = self.store.copy_template("t1", now=BASE)
        self.assertEqual(copied2["name"], "模板B 副本 2")

        # 被定时规则引用时拒绝删除。
        self.store.create_schedule(
            "每日", "0 8 * * *", "Asia/Shanghai", "device", "d1",
            changed["definition"], schedule_id="s1", template_id="t1",
            now=BASE)
        with self.assertRaises(ControlError):
            self.store.delete_template("t1", now=BASE)

        # 删除规则后可删除；历史作业只解除模板外键引用。
        self.store.delete_schedule("s1", now=BASE)
        job = self.store.create_job(
            "d1", changed["definition"], template_id="t1", now=BASE)
        deleted = self.store.delete_template("t1", now=BASE)
        self.assertEqual(deleted["name"], "模板B")
        self.assertIsNone(self.store.get_job(job["id"])["template_id"])
        with self.assertRaises(NotFoundError):
            self.store.get_template("t1")

    def test_group_delete_and_schedule_soft_delete(self):
        self.store.create_device_group("一组", group_id="g1", now=BASE)
        self.store.set_group_members("g1", ["d1", "d2"], now=BASE)
        schedule = self.store.create_schedule(
            "早八", "0 8 * * *", "Asia/Shanghai", "group", "g1", PLAN,
            schedule_id="s1", now=BASE)
        self.store.trigger_schedule_occurrence(
            "s1", "2026-12-15T00:00:00+00:00", "d1", now=BASE)
        with self.assertRaises(ControlError):
            self.store.delete_device_group("g1", now=BASE)

        self.store.delete_schedule("s1", now=BASE)
        self.assertEqual(self.store.list_schedules(), [])
        self.assertEqual(len(self.store.list_schedules(include_deleted=True)), 1)
        with self.assertRaises(NotFoundError):
            self.store.get_schedule("s1")
        self.assertEqual(
            self.store.get_schedule("s1", include_deleted=True)["id"], "s1")
        # 历史触发记录保留。
        self.assertEqual(len(self.store.list_schedule_occurrences("s1")), 1)
        with self.assertRaises(NotFoundError):
            self.store.trigger_schedule_occurrence(
                "s1", "2026-12-16T00:00:00+00:00", "d1", now=BASE)
        with self.assertRaises(NotFoundError):
            self.store.update_schedule("s1", name="新名", now=BASE)

        self.store.delete_device_group("g1", now=BASE)
        with self.assertRaises(NotFoundError):
            self.store.get_device_group("g1")

    def test_archive_device_soft_delete_and_restore(self):
        self.store.create_device_group("一组", group_id="g1", now=BASE)
        self.store.set_group_members("g1", ["d1"], now=BASE)
        job = self.store.create_job("d1", PLAN, now=BASE)
        with self.assertRaises(ControlError):
            self.store.archive_device("d1", now=BASE)
        self.store.cancel_job(job["id"], now=BASE)

        archived = self.store.archive_device("d1", actor="admin", now=BASE)
        self.assertIsNotNone(archived["archived_at"])
        self.assertEqual([d["id"] for d in self.store.list_devices()], ["d2"])
        self.assertEqual(
            sorted(d["id"] for d in self.store.list_devices(
                include_archived=True)), ["d1", "d2"])
        self.assertEqual(self.store.list_group_devices("g1"), [])

        # 归档设备不会被派发。
        self.store.create_job("d1", PLAN, now=BASE)
        self.assertIsNone(self.store.dispatch_next("a1", device_id="d1",
                                                   now=BASE))

        restored = self.store.restore_device("d1", actor="admin", now=BASE)
        self.assertIsNone(restored["archived_at"])
        self.assertEqual(
            [d["id"] for d in self.store.list_devices()], ["d1", "d2"])

    def test_users_list_and_kick_sessions(self):
        user = self.store.create_user("admin", "secret123", now=BASE)
        session = self.store.create_session(user["id"], now=BASE)
        users = self.store.list_users(now=BASE)
        self.assertEqual(users[0]["username"], "admin")
        self.assertEqual(users[0]["active_sessions"], 1)
        result = self.store.kick_user_sessions(
            "admin", actor="admin", now=BASE)
        self.assertEqual(result["revoked"], 1)
        self.assertIsNone(self.store.get_session(session["token"], now=BASE))
        self.assertEqual(self.store.list_users(now=BASE)[0]["active_sessions"], 0)
        with self.assertRaises(NotFoundError):
            self.store.kick_user_sessions("nobody", now=BASE)


if __name__ == "__main__":
    unittest.main()
