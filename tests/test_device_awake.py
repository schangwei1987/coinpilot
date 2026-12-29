# -*- coding: utf-8 -*-
"""设备亮屏/锁屏检测与唤醒解锁测试（不需要真机）。"""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from coinpilot.device import Device
from coinpilot.runtime.recovery import RecoverySettings, TaskExecutor, TaskOutcome
from coinpilot.tasks.spec import TaskSpec


class _DeviceFactory:
    def __init__(self, responses):
        self.responses = responses

    def __call__(self):
        device = Device.__new__(Device)
        calls = []
        self.calls = calls

        def shell(cmd, timeout=None):
            key = cmd if isinstance(cmd, str) else " ".join(cmd)
            calls.append(key)
            for needle, value in self.responses:
                if needle in key:
                    if callable(value):
                        return value()
                    if isinstance(value, list):
                        return value.pop(0)
                    return value
            return ""

        device._adb_shell = mock.Mock(side_effect=shell)
        device.window_size = mock.Mock(return_value=(1080, 2340))
        device.swipe = mock.Mock()
        return device


class DeviceAwakeTest(unittest.TestCase):
    def test_is_locked_detects_window_and_policy_signals(self):
        for output in (
                "mDreamingLockscreen=true",
                "mShowingLockscreen=true",
                "isStatusBarKeyguard=true",
                "keyguard_lock_screen_panel",
                "hw_keyguard_indication_text",
                "mCurrentFocus=Window{1 u0 com.android.systemui/Keyguard}"):
            factory = _DeviceFactory([("dumpsys window", output)])
            self.assertTrue(factory().is_locked(), output)

    def test_is_locked_false_for_normal_app(self):
        factory = _DeviceFactory([
            ("dumpsys window", "mCurrentFocus=Window{1 u0 com.kwai.nebula/.Home}"),
        ])
        self.assertFalse(factory().is_locked())

    def test_is_screen_on_reads_wakefulness(self):
        on = _DeviceFactory([("dumpsys power", "mWakefulness=Awake")])()
        off = _DeviceFactory([("dumpsys power", "mWakefulness=Asleep")])()
        self.assertTrue(on.is_screen_on())
        self.assertFalse(off.is_screen_on())

    def test_wake_and_unlock_swipes_when_locked(self):
        window = iter(["mDreamingLockscreen=true",
                       "mCurrentFocus=Window{1 u0 com.dz.hmjc/.MainActivity}"])
        factory = _DeviceFactory([
            ("dumpsys power", "mWakefulness=Awake"),
            ("dumpsys window", lambda: next(window, "")),
        ])
        device = factory()
        with mock.patch("coinpilot.device.time.sleep"):
            self.assertTrue(device.wake_and_unlock())

        device.swipe.assert_called_once_with(
            540, int(2340 * 0.85), 540, int(2340 * 0.25), duration=0.25)

    def test_wake_and_unlock_returns_false_if_still_locked(self):
        factory = _DeviceFactory([
            ("dumpsys power", "mWakefulness=Awake"),
            ("dumpsys window", "isStatusBarKeyguard=true"),
        ])
        device = factory()
        with mock.patch("coinpilot.device.time.sleep"):
            self.assertFalse(device.wake_and_unlock(retries=2))
        self.assertEqual(device.swipe.call_count, 2)

    def test_wake_and_unlock_sends_wakeup_when_screen_off(self):
        factory = _DeviceFactory([
            ("dumpsys power", "mWakefulness=Asleep"),
            ("dumpsys window", "mCurrentFocus=Window{1 u0 com.dz.hmjc/.Main}"),
        ])
        device = factory()
        with mock.patch("coinpilot.device.time.sleep"):
            self.assertTrue(device.wake_and_unlock())
        self.assertTrue(any("KEYCODE_WAKEUP" in c for c in factory.calls))
        device.swipe.assert_not_called()

    def test_keep_screen_awake_sets_stayon(self):
        factory = _DeviceFactory([])
        device = factory()
        self.assertTrue(device.keep_screen_awake())
        self.assertIn("svc power stayon true", factory.calls)


class _FakeDevice:
    serial = "dev"

    def __init__(self, locked=False):
        self._locked = locked

    def is_locked(self):
        return self._locked


class _FakeTask:
    name = "假任务"

    def start(self, ctx):
        return False

    def run(self, ctx):
        return None

    def finish(self, ctx):
        pass


class _FakeIncident:
    app = "kuaishou"

    def __init__(self):
        self.calls = []

    def capture(self, reason, **kwargs):
        self.calls.append((reason, kwargs))
        return Path("incident")


class LockedStartReasonTest(unittest.TestCase):
    def test_start_failure_reports_locked_device(self):
        ctx = SimpleNamespace(
            device=_FakeDevice(locked=True),
            nav=SimpleNamespace(ensure=lambda target: True),
            session=SimpleNamespace(restart=lambda: True,
                                    deactivate=lambda: None,
                                    ensure_home=lambda: True),
            app=SimpleNamespace(key="kuaishou",
                                home_module="task_center"),
            watchdog=None,
        )
        spec = TaskSpec("fake", "假任务", _FakeTask, max_recoveries=0)
        result = TaskExecutor(
            ctx, RecoverySettings(io_timeout=10, progress_timeout=20),
            _FakeIncident()).execute(_FakeTask(), spec=spec)

        self.assertIs(result.outcome, TaskOutcome.FAILED)
        self.assertEqual(result.code, "failed.recovery_exhausted")
        self.assertEqual(result.reason, "设备锁屏，无法进入任务页面")
        self.assertEqual(result.evidence, {"locked": True})


if __name__ == "__main__":
    unittest.main()
