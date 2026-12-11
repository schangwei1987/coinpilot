# -*- coding: utf-8 -*-
"""卡死检测骨架测试（不需要设备）。"""
import unittest

from coinpilot.device import Device
from coinpilot.runtime.watchdog import RecoveryRequested, Watchdog


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


class WatchdogTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.watchdog = Watchdog(io_timeout=10, progress_timeout=20,
                                 clock=self.clock)

    def test_io_timeout(self):
        self.clock.value = 11
        with self.assertRaises(RecoveryRequested) as ctx:
            self.watchdog.check()
        self.assertEqual(ctx.exception.kind, "io")
        self.assertEqual(ctx.exception.reason, "io_timeout")

    def test_progress_timeout(self):
        # 设备操作仍在发生（IO 时钟刷新），但业务进度长时间不推进
        for value in (9, 18):
            self.clock.value = value
            self.watchdog.touch_io()
        self.clock.value = 21
        with self.assertRaises(RecoveryRequested) as ctx:
            self.watchdog.check()
        self.assertEqual(ctx.exception.kind, "progress")

    def test_touch_progress_resets_both_clock(self):
        self.clock.value = 9
        self.watchdog.touch_progress("step")
        self.clock.value = 18
        self.watchdog.check()
        self.clock.value = 20
        with self.assertRaises(RecoveryRequested) as ctx:
            self.watchdog.check()
        self.assertEqual(ctx.exception.kind, "io")

    def test_disabled_timeouts(self):
        watchdog = Watchdog(io_timeout=0, progress_timeout=0, clock=self.clock)
        self.clock.value = 99999
        self.assertIsNone(watchdog.overdue())
        watchdog.check()

    def test_reset(self):
        self.clock.value = 100
        self.watchdog.reset()
        self.clock.value = 105
        self.assertIsNone(self.watchdog.overdue())


class FakeDeviceWatchdog:
    def __init__(self, raise_on_check=False):
        self.raise_on_check = raise_on_check
        self.checks = 0
        self.touches = 0

    def check(self):
        self.checks += 1
        if self.raise_on_check:
            raise RecoveryRequested("io_timeout", 999, "io")

    def touch_io(self):
        self.touches += 1


class DeviceWatchdogTest(unittest.TestCase):
    def test_touch_calls_check_then_touch(self):
        device = object.__new__(Device)
        watchdog = FakeDeviceWatchdog()
        device.watchdog = watchdog
        device._touch_io()
        self.assertEqual(watchdog.checks, 1)
        self.assertEqual(watchdog.touches, 1)

    def test_overdue_raises_before_touch(self):
        device = object.__new__(Device)
        watchdog = FakeDeviceWatchdog(raise_on_check=True)
        device.watchdog = watchdog
        with self.assertRaises(RecoveryRequested):
            device._touch_io()
        self.assertEqual(watchdog.touches, 0)

    def test_no_watchdog_is_noop(self):
        device = object.__new__(Device)
        device._touch_io()


if __name__ == "__main__":
    unittest.main()
