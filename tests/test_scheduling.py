# -*- coding: utf-8 -*-
"""Cron、时区、夏令时和定时调度器测试。"""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from coinpilot.control import ControlStore
from coinpilot.control.scheduling import (ScheduleRuleError,
                                          ScheduleScheduler, create_schedule,
                                          parse_cron, preview_next)

UTC = timezone.utc
BASE = datetime(2026, 12, 14, 23, 0, tzinfo=UTC)
SNAPSHOT = {"tasks": [{"app": "kuaishou", "task": "walk-coin",
                       "params": {}}]}


class CronTimezoneTest(unittest.TestCase):
    def test_invalid_cron_rejected(self):
        for text in ("", "* * * *", "60 * * * *", "*/0 * * * *",
                     "a * * * *", "1-2-3 * * * *"):
            with self.subTest(text=text):
                with self.assertRaises(ScheduleRuleError):
                    parse_cron(text)

    def test_cross_day_timezone(self):
        times = preview_next("0 8 * * *", "Asia/Shanghai", 3, BASE)
        self.assertEqual(
            [item.isoformat() for item in times],
            ["2026-12-15T08:00:00+08:00",
             "2026-12-16T08:00:00+08:00",
             "2026-12-17T08:00:00+08:00"])
        utc_times = preview_next("0 8 * * *", "UTC", 1, BASE)
        self.assertEqual(utc_times[0].isoformat(), "2026-12-15T08:00:00+00:00")

    def test_dst_spring_gap_is_skipped_and_fall_repeats_once(self):
        # 2026-03-08 02:30 纽约不存在，跳到 03-09。
        spring = preview_next(
            "30 2 * * *", "America/New_York", 2,
            datetime(2026, 3, 7, 12, 0, tzinfo=UTC))
        self.assertEqual(
            [item.isoformat() for item in spring],
            ["2026-03-09T02:30:00-04:00",
             "2026-03-10T02:30:00-04:00"])
        # 2026-11-01 01:30 只触发一次（EDT），下一次是 11-02（EST）。
        fall = preview_next(
            "30 1 * * *", "America/New_York", 2,
            datetime(2026, 10, 31, 12, 0, tzinfo=UTC))
        self.assertEqual(
            [item.isoformat() for item in fall],
            ["2026-11-01T01:30:00-04:00",
             "2026-11-02T01:30:00-05:00"])

    def test_weekday_cron(self):
        times = preview_next("30 9 * * 1", "Asia/Shanghai", 2, BASE)
        self.assertEqual(times[0].isoformat(), "2026-12-21T09:30:00+08:00")
        self.assertEqual(times[1].isoformat(), "2026-12-28T09:30:00+08:00")


class MultiCronTest(unittest.TestCase):
    """一条规则多个时间点：合并预览、去重、停用行与校验。"""

    def test_preview_merges_enabled_entries(self):
        text = "0 8 * * *\n# 0 20 * * *\n30 12 * * *"
        times = preview_next(text, "Asia/Shanghai", 4, BASE)
        self.assertEqual([item.isoformat() for item in times], [
            "2026-12-15T08:00:00+08:00",
            "2026-12-15T12:30:00+08:00",
            "2026-12-16T08:00:00+08:00",
            "2026-12-16T12:30:00+08:00"])

    def test_same_instant_deduplicated(self):
        # 12-15 是周二，两条都命中 08:00，只返回一次。
        times = preview_next("0 8 * * *\n0 8 * * 2", "Asia/Shanghai", 3, BASE)
        self.assertEqual([item.isoformat() for item in times], [
            "2026-12-15T08:00:00+08:00",
            "2026-12-16T08:00:00+08:00",
            "2026-12-17T08:00:00+08:00"])

    def test_serialize_round_trip_and_disabled(self):
        from coinpilot.control.scheduling import (serialize_cron_entries,
                                                  split_cron_entries)
        text = serialize_cron_entries([
            {"cron": "0 8 * * *", "enabled": True},
            {"cron": "0 20 * * *", "enabled": False},
        ])
        self.assertEqual(text, "0 8 * * *\n# 0 20 * * *")
        self.assertEqual(split_cron_entries(text),
                         [("0 8 * * *", True), ("0 20 * * *", False)])

    def test_validation_reports_line_and_requires_enabled(self):
        from coinpilot.control.scheduling import validate_cron_entries
        with self.assertRaises(ScheduleRuleError) as ctx:
            validate_cron_entries("0 8 * * *\n61 * * * *")
        self.assertIn("第 2 行", str(ctx.exception))
        with self.assertRaises(ScheduleRuleError):
            validate_cron_entries("0 8 * * 8")
        with self.assertRaises(ScheduleRuleError):
            validate_cron_entries("# 0 8 * * *\n# 0 20 * * *")
        with self.assertRaises(ScheduleRuleError):
            validate_cron_entries("\n".join(["0 8 * * *"] * 21))


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ControlStore(self.root / "control.db")
        self.store.create_agent("linux-1", agent_id="a1")
        for device_id in ("d1", "d2", "d3"):
            self.store.add_device(device_id, "a1", address=device_id,
                                  connection_status="online")
        self.due = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
        self.scheduler = ScheduleScheduler(self.store, tick_interval=1.0)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _schedule(self, schedule_id="s1", target_type="device",
                  target_id="d1", **kwargs):
        defaults = dict(misfire_policy="skip", grace_seconds=3600)
        defaults.update(kwargs)
        return create_schedule(
            self.store, "每日", "0 8 * * *", "Asia/Shanghai",
            target_type, target_id, SNAPSHOT, schedule_id=schedule_id,
            now=BASE, **defaults)

    def test_due_trigger_creates_job_and_is_idempotent(self):
        schedule = self._schedule()
        self.assertEqual(
            datetime.fromisoformat(schedule["next_fire_at"]).astimezone(UTC),
            self.due)
        self.scheduler.tick(self.due.replace(second=1))
        jobs = self.store.list_jobs()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["source"], "schedule")
        self.assertEqual(jobs[0]["status"], "queued")
        occurrences = self.store.list_schedule_occurrences("s1")
        self.assertEqual(len(occurrences), 1)
        self.assertEqual(occurrences[0]["outcome"], "queued")
        self.assertIsNotNone(occurrences[0]["job_id"])

        # 重复 tick、重启新的调度器都不会重复创建。
        self.scheduler.tick(self.due.replace(second=1))
        ScheduleScheduler(self.store).tick(self.due.replace(second=1))
        self.assertEqual(len(self.store.list_jobs()), 1)
        self.assertEqual(len(self.store.list_schedule_occurrences("s1")), 1)
        next_at = datetime.fromisoformat(
            self.store.get_schedule("s1")["next_fire_at"])
        self.assertEqual(next_at.astimezone(UTC),
                         datetime(2026, 12, 16, 0, 0, tzinfo=UTC))

    def test_group_expands_to_each_device_and_membership_is_snapshot(self):
        self.store.create_device_group("班组", group_id="g1")
        self.store.set_group_members("g1", ["d1", "d2"])
        self._schedule(schedule_id="s-group", target_type="group",
                       target_id="g1", busy_policy="queue")
        self.scheduler.tick(self.due.replace(second=1))
        jobs = self.store.list_jobs()
        self.assertEqual(sorted(job["device_id"] for job in jobs),
                         ["d1", "d2"])
        # 修改成员不影响已生成作业；下一次触发使用新成员。
        self.store.set_group_members("g1", ["d1"])
        self.assertEqual(len(self.store.list_jobs()), 2)
        self.scheduler.tick(datetime(2026, 12, 16, 0, 0, 1, tzinfo=UTC))
        new_jobs = self.store.list_jobs()
        self.assertEqual(len(new_jobs), 3)
        self.assertEqual(
            sorted(job["device_id"] for job in new_jobs
                   if job["scheduled_for"].startswith("2026-12-16")),
            ["d1"])

    def test_busy_skip_and_queue_policies(self):
        # d3 已有排队作业，定时触发时默认跳过。
        self.store.create_job("d3", SNAPSHOT)
        self._schedule(schedule_id="s-skip", target_id="d3",
                       busy_policy="skip")
        self.scheduler.tick(self.due.replace(second=1))
        occurrences = self.store.list_schedule_occurrences("s-skip")
        self.assertEqual(occurrences[0]["outcome"], "skipped")
        self.assertEqual(occurrences[0]["reason"], "device_busy")
        self.assertIsNone(occurrences[0]["job_id"])
        self.assertEqual(len(self.store.list_jobs()), 1)

        self.store.add_device("d4", "a1", address="d4",
                              connection_status="online")
        self.store.create_job("d4", SNAPSHOT)
        self._schedule(schedule_id="s-queue", target_id="d4",
                       busy_policy="queue")
        self.scheduler.tick(self.due.replace(second=1))
        occurrences = self.store.list_schedule_occurrences("s-queue")
        self.assertEqual(occurrences[0]["outcome"], "queued")
        self.assertIsNotNone(occurrences[0]["job_id"])

    def test_missed_triggers_skip_or_run_only_latest_within_grace(self):
        self._schedule(schedule_id="s-skip", misfire_policy="skip")
        self.scheduler.tick(self.due.replace(second=1))
        self.assertEqual(len(self.store.list_jobs()), 1)
        # 停机到 12-18 01:00：错过 12-16、12-17、12-18 三次，默认都不补。
        now = datetime(2026, 12, 18, 1, 0, tzinfo=UTC)
        self.scheduler.tick(now)
        occurrences = self.store.list_schedule_occurrences("s-skip")
        skipped = [item for item in occurrences
                   if item["outcome"] == "skipped"]
        self.assertEqual(len(skipped), 3)
        self.assertTrue(all(item["reason"] == "misfire"
                            for item in skipped))
        self.assertEqual(len(self.store.list_jobs()), 1)
        self.assertEqual(
            datetime.fromisoformat(
                self.store.get_schedule("s-skip")["next_fire_at"]
            ).astimezone(UTC),
            datetime(2026, 12, 19, 0, 0, tzinfo=UTC))

        self.store.add_device("d5", "a1", address="d5",
                              connection_status="online")
        self._schedule(schedule_id="s-latest", target_id="d5",
                       busy_policy="queue",
                       misfire_policy="latest", grace_seconds=3 * 86400)
        self.scheduler.tick(self.due.replace(second=1))
        self.assertEqual(len(self.store.list_jobs()), 2)
        self.scheduler.tick(now)
        latest_jobs = [job for job in self.store.list_jobs()
                       if job["schedule_id"] == "s-latest"]
        self.assertEqual(len(latest_jobs), 2)
        self.assertTrue(any(
            job["scheduled_for"].startswith("2026-12-18") for job in latest_jobs))
        latest_occ = self.store.list_schedule_occurrences("s-latest")
        self.assertEqual(
            sorted((item["outcome"], item.get("reason") or "")
                   for item in latest_occ),
            [("queued", ""), ("queued", ""),
             ("skipped", "misfire"), ("skipped", "misfire")])

    def test_empty_target_allowed_only_when_disabled(self):
        from coinpilot.control import ControlError
        from coinpilot.control.scheduling import update_schedule
        schedule = create_schedule(
            self.store, "余额快照", "50 * * * *", "Asia/Shanghai",
            "device", "", SNAPSHOT, schedule_id="s-empty",
            enabled=False, now=BASE)
        self.assertEqual(schedule["target_id"], "")
        self.assertFalse(schedule["enabled"])
        # 空目标规则即使被 tick 也不会创建作业
        self.store.update_schedule(
            "s-empty", enabled=True,
            next_fire_at=self.due.isoformat(), update_next_fire=True, now=BASE)
        self.scheduler.tick(self.due.replace(second=1))
        self.assertEqual(self.store.list_jobs(), [])
        with self.assertRaises(ControlError):
            update_schedule(self.store, "s-empty", enabled=True, now=BASE)
        with self.assertRaises(ControlError):
            create_schedule(
                self.store, "新规则", "50 * * * *", "Asia/Shanghai",
                "device", "", SNAPSHOT, schedule_id="s-bad",
                enabled=True, now=BASE)

    def test_update_rule_recalculates_future_only(self):
        schedule = self._schedule()
        updated = create_schedule(
            self.store, "每日", "30 9 * * *", "Asia/Shanghai",
            "device", "d1", SNAPSHOT, schedule_id="s2", now=BASE)
        self.assertEqual(
            datetime.fromisoformat(updated["next_fire_at"]).astimezone(UTC),
            datetime(2026, 12, 15, 1, 30, tzinfo=UTC))
        self.assertIsNotNone(schedule["id"])
        from coinpilot.control.scheduling import update_schedule
        changed = update_schedule(
            self.store, "s2", cron="0 10 * * *", now=BASE)
        self.assertEqual(
            datetime.fromisoformat(changed["next_fire_at"]).astimezone(UTC),
            datetime(2026, 12, 15, 2, 0, tzinfo=UTC))

    def test_multi_cron_advances_through_enabled_entries(self):
        schedule = create_schedule(
            self.store, "多时间点", "0 8 * * *\n# 0 20 * * *\n30 12 * * *",
            "Asia/Shanghai", "device", "d1", SNAPSHOT, schedule_id="s-multi",
            busy_policy="queue", misfire_policy="skip", grace_seconds=0,
            now=BASE)
        self.assertEqual(schedule["cron"],
                         "0 8 * * *\n# 0 20 * * *\n30 12 * * *")
        self.assertEqual(
            datetime.fromisoformat(schedule["next_fire_at"]).astimezone(UTC),
            self.due)
        # 08:00 触发后，下一次应落在当天 12:30，而不是被停用的 20:00。
        self.scheduler.tick(self.due.replace(second=1))
        self.assertEqual(
            datetime.fromisoformat(
                self.store.get_schedule("s-multi")["next_fire_at"]
            ).astimezone(UTC),
            datetime(2026, 12, 15, 4, 30, tzinfo=UTC))
        self.scheduler.tick(datetime(2026, 12, 15, 4, 30, 1, tzinfo=UTC))
        jobs = [job for job in self.store.list_jobs()
                if job["schedule_id"] == "s-multi"]
        self.assertEqual(len(jobs), 2)
        occurrences = self.store.list_schedule_occurrences("s-multi")
        self.assertEqual(
            sorted(item["scheduled_for"] for item in occurrences),
            ["2026-12-15T00:00:00.000+00:00",
             "2026-12-15T04:30:00.000+00:00"])
        # 20:00 那条已停用：停到当晚也不产生新作业。
        self.scheduler.tick(datetime(2026, 12, 15, 12, 0, 1, tzinfo=UTC))
        self.assertEqual(
            len([job for job in self.store.list_jobs()
                 if job["schedule_id"] == "s-multi"]), 2)


if __name__ == "__main__":
    unittest.main()
