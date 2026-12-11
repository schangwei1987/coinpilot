# -*- coding: utf-8 -*-
"""任务级状态与设备锁测试（不需要设备）。"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from coinpilot.runtime.state import (DeviceLockError, StateStore, device_lock,
                                     safe_name, state_date)


class StateDateTest(unittest.TestCase):
    def test_natural_day(self):
        self.assertEqual(state_date(datetime(2026, 12, 11, 0, 5)),
                         "2026-12-11")

    def test_reset_hour(self):
        self.assertEqual(state_date(datetime(2026, 12, 11, 3, 0),
                                    reset_hour=4), "2026-12-10")
        self.assertEqual(state_date(datetime(2026, 12, 11, 5, 0),
                                    reset_hour=4), "2026-12-11")

    def test_safe_name(self):
        self.assertEqual(safe_name("192.168.1.10:5555"), "192.168.1.10_5555")
        self.assertEqual(safe_name("每日日常"), "每日日常")
        self.assertEqual(safe_name(""), "unknown")
        self.assertEqual(safe_name(":/"), "unknown")


class StateStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_then_roundtrip(self):
        store = StateStore(self.root, device="dev:1", plan_key="每日日常",
                           date="2026-12-11")
        self.assertEqual(store.load(), {})

        data = {
            "schema": 1,
            "items": {"ks-video": {"status": "done", "attempts": 1}},
        }
        path = store.save(data)
        self.assertTrue(path.exists())
        self.assertIn("dev_1", str(path))
        self.assertIn("每日日常", str(path))

        other = StateStore(self.root, device="dev:1", plan_key="每日日常",
                           date="2026-12-11")
        self.assertEqual(other.load(), data)

    def test_save_is_atomic(self):
        store = StateStore(self.root, device="dev", plan_key="p", date="2026-12-11")
        store.save({"a": 1})
        store.save({"a": 2})
        self.assertEqual(store.load(), {"a": 2})
        self.assertFalse(store.path.with_name(store.path.name + ".tmp").exists())

    def test_reset_archives_and_clears(self):
        store = StateStore(self.root, device="dev", plan_key="p",
                           date="2026-12-11")
        store.save({"a": 1})
        backup = store.reset()
        self.assertIsNotNone(backup)
        self.assertTrue(backup.exists())
        self.assertFalse(store.path.exists())
        self.assertEqual(store.load(), {})

    def test_reset_without_archive(self):
        store = StateStore(self.root, device="dev", plan_key="p",
                           date="2026-12-11")
        store.save({"a": 1})
        self.assertIsNone(store.reset(archive=False))
        self.assertFalse(store.path.exists())

    def test_find_states_for_day(self):
        StateStore(self.root, device="dev1", plan_key="p",
                   date="2026-12-11").save({"device": "dev1"})
        StateStore(self.root, device="dev2", plan_key="p",
                   date="2026-12-11").save({"device": "dev2"})
        StateStore(self.root, device="dev1", plan_key="p",
                   date="2026-12-12").save({"device": "dev1"})
        found = StateStore.find(self.root, "p", "2026-12-11")
        self.assertEqual(len(found), 2)
        self.assertTrue(all(path.name == "2026-12-11.json" for path in found))

    def test_device_lock_rejects_second_holder(self):
        with device_lock(self.root, "dev", timeout=0):
            with self.assertRaises(DeviceLockError):
                with device_lock(self.root, "dev", timeout=0):
                    self.fail("第二个锁不应成功")

    def test_device_lock_released_after_exit(self):
        with device_lock(self.root, "dev", timeout=0):
            pass
        with device_lock(self.root, "dev", timeout=0):
            pass


if __name__ == "__main__":
    unittest.main()
