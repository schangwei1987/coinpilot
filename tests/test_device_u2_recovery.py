# -*- coding: utf-8 -*-
"""uiautomator2 通道降级与恢复测试（不需要真机）。

复现 2026-12-25 0.202 的故障链：
- 一次 u2 截图返回空后不能永久丢弃 u2，否则只能走 adb uiautomator dump；
- u2 服务存活时 adb ``uiautomator dump`` 会直接失败（输出 Killed、不产出
  文件），所以重置必须真正重启 u2 服务；
- 父进程持有自己启动的服务（``_process`` 非空）时 ``reset_uiautomator()``
  才会 kill 旧服务并重新拉起；子进程里的新连接只会空等 10 秒；
- 没有 u2 句柄时要杀设备端服务进程再重连。
"""
import io
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from coinpilot.device import Device, DeviceError

VALID_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<hierarchy rotation="0">'
    '<node text="ok" bounds="[0,0][10,10]" /></hierarchy>'
)


class _FakeJsonRpc:
    def __init__(self, screenshot="", hierarchy="", screenshot_error=None):
        self.screenshot = screenshot
        self.hierarchy = hierarchy
        self.screenshot_error = screenshot_error

    def takeScreenshot(self, *args, **kwargs):
        if self.screenshot_error is not None:
            raise self.screenshot_error
        return self.screenshot

    def dumpWindowHierarchy(self, *args, **kwargs):
        return self.hierarchy


class _FakeU2:
    def __init__(self, screenshot="", hierarchy="", process=object(),
                 screenshot_error=None):
        self.jsonrpc = _FakeJsonRpc(screenshot, hierarchy, screenshot_error)
        self.settings = {"max_depth": 50}
        self._process = process
        self.reset_calls = 0
        self.reset_error = None

    def reset_uiautomator(self):
        self.reset_calls += 1
        if self.reset_error is not None:
            raise self.reset_error


def _make_device(u2=None, adb_dump="Killed"):
    device = Device.__new__(Device)
    device.serial = "192.168.0.202:5555"
    device._u2 = u2
    device._last_dump_reset = 0.0
    device._last_adb_dump_output = ""
    device._touch_io = mock.Mock()
    device._reconnect_u2 = mock.Mock()
    calls = []

    def shell(cmd, timeout=None):
        calls.append(cmd)
        if "uiautomator dump" in cmd:
            return adb_dump
        if "cat /sdcard/_coinpilot_ui.xml" in cmd:
            return "cat: /sdcard/_coinpilot_ui.xml: No such file or directory"
        return ""

    device._adb_shell = mock.Mock(side_effect=shell)
    device.calls = calls
    return device


class AppCurrentTimeoutTest(unittest.TestCase):
    """app_current 必须走带短超时的 adb shell，不能走 u2/adbutils 默认 600 秒。"""

    def test_app_current_uses_bounded_adb_shell(self):
        fake = _FakeU2()
        fake.app_current = mock.Mock(
            side_effect=AssertionError("不应走 u2.app_current 的 600 秒超时"))
        device = _make_device(fake)
        device._adb_shell = mock.Mock(return_value=(
            "  mCurrentFocus=Window{1 u0 com.kuaishou.nebula/"
            "com.yxcorp.gifshow.HomeActivity}"))

        self.assertEqual(
            device.app_current(),
            ("com.kuaishou.nebula", "com.yxcorp.gifshow.HomeActivity"))
        device._adb_shell.assert_called_once_with(
            "dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'")


class ScreenshotFallbackTest(unittest.TestCase):
    def _pull_writes(self, payload: bytes):
        def pull(remote, local):
            with open(local, "wb") as f:
                f.write(payload)
        return SimpleNamespace(sync=SimpleNamespace(pull=pull))

    def _png_bytes(self, size=(8, 8), color=(1, 2, 3)):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, format="PNG")
        return buf.getvalue()

    def test_empty_screenshot_falls_back_to_adb_without_dropping_u2(self):
        fake = _FakeU2(screenshot="")
        device = _make_device(fake)
        device._adb_device = self._pull_writes(self._png_bytes())
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch("coinpilot.device.tempfile.gettempdir",
                        return_value=tmp), \
             mock.patch("coinpilot.device.time.sleep"):
            img = device.screenshot()
        self.assertEqual(img.size, (8, 8))
        self.assertIs(device._u2, fake)
        self.assertTrue(any("screencap -p" in c for c in device.calls))

    def test_screenshot_exception_falls_back_to_adb_without_dropping_u2(self):
        fake = _FakeU2(screenshot_error=RuntimeError("http timeout"))
        device = _make_device(fake)
        device._adb_device = self._pull_writes(self._png_bytes((6, 6)))
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch("coinpilot.device.tempfile.gettempdir",
                        return_value=tmp), \
             mock.patch("coinpilot.device.time.sleep"):
            img = device.screenshot()
        self.assertEqual(img.size, (6, 6))
        self.assertIs(device._u2, fake)

    def test_adb_screenshot_retries_invalid_png_then_raises(self):
        device = _make_device(None)
        device._adb_device = self._pull_writes(b"not a png")
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch("coinpilot.device.tempfile.gettempdir",
                        return_value=tmp), \
             mock.patch("coinpilot.device.time.sleep"):
            with self.assertRaises(DeviceError):
                device.screenshot()
        self.assertEqual(sum("screencap" in c for c in device.calls), 2)


class ResetDumpServiceTest(unittest.TestCase):
    def test_reset_uses_parent_u2_reset_when_it_owns_process(self):
        fake = _FakeU2(process=object())
        device = _make_device(fake)
        device._reset_dump_service()
        self.assertEqual(fake.reset_calls, 1)
        device._reconnect_u2.assert_not_called()
        self.assertFalse(any("pkill" in c for c in device.calls))
        self.assertIs(device._u2, fake)

    def test_reset_kills_device_server_and_reconnects_without_u2(self):
        device = _make_device(None)

        def reconnect():
            device._u2 = _FakeU2(hierarchy=VALID_XML)

        device._reconnect_u2.side_effect = reconnect
        with mock.patch("coinpilot.device.time.sleep"):
            device._reset_dump_service()
        self.assertTrue(any("wetest[.]uia2[.]Main" in c for c in device.calls))
        device._reconnect_u2.assert_called_once()
        self.assertIsNotNone(device._u2)

    def test_reset_kills_server_when_u2_has_no_process_handle(self):
        # 服务不是本进程启动的（_process=None）时，reset_uiautomator 不会
        # kill 任何东西，必须走杀进程 + 重连。
        fake = _FakeU2(process=None)
        device = _make_device(fake)
        device._reconnect_u2.side_effect = (
            lambda: setattr(device, "_u2", _FakeU2(hierarchy=VALID_XML)))
        with mock.patch("coinpilot.device.time.sleep"):
            device._reset_dump_service()
        self.assertEqual(fake.reset_calls, 0)
        self.assertTrue(any("pkill" in c for c in device.calls))
        device._reconnect_u2.assert_called_once()

    def test_reset_falls_back_to_restart_when_parent_reset_raises(self):
        fake = _FakeU2(process=object())
        fake.reset_error = RuntimeError("boom")
        device = _make_device(fake)
        device._reconnect_u2.side_effect = (
            lambda: setattr(device, "_u2", _FakeU2(hierarchy=VALID_XML)))
        with mock.patch("coinpilot.device.time.sleep"):
            device._reset_dump_service()
        self.assertEqual(fake.reset_calls, 1)
        self.assertTrue(any("pkill" in c for c in device.calls))
        device._reconnect_u2.assert_called_once()

    def test_reset_respects_cooldown(self):
        fake = _FakeU2(process=object())
        device = _make_device(fake)
        device._last_dump_reset = time.time()
        device._reset_dump_service()
        self.assertEqual(fake.reset_calls, 0)
        device._reconnect_u2.assert_not_called()

    def test_adb_dump_records_raw_output_on_failure(self):
        device = _make_device(None, adb_dump="Killed")
        xml = device._adb_dump_once()
        self.assertIn("No such file", xml)
        self.assertEqual(device._last_adb_dump_output, "Killed")
        device._u2 = _FakeU2(process=object())
        with self.assertLogs("coinpilot.device", level="WARNING") as cm:
            device._reset_dump_service()
        self.assertTrue(any("Killed" in line for line in cm.output))


class RetryAfterResetTest(unittest.TestCase):
    def test_retry_reconnects_missing_u2(self):
        device = _make_device(None)
        good = _FakeU2(hierarchy=VALID_XML)
        device._reconnect_u2.side_effect = (
            lambda: setattr(device, "_u2", good))
        self.assertEqual(device._retry_after_reset(""), VALID_XML)
        device._reconnect_u2.assert_called_once()

    def test_retry_returns_last_when_reconnect_fails(self):
        device = _make_device(None)
        self.assertEqual(device._retry_after_reset("old"), "old")
        device._reconnect_u2.assert_called_once()

    def test_dump_recovers_after_parent_reset(self):
        fake = _FakeU2(hierarchy="")

        def reset():
            fake.reset_calls += 1
            fake.jsonrpc.hierarchy = VALID_XML

        fake.reset_uiautomator = reset
        device = _make_device(fake, adb_dump="Killed")
        with mock.patch("coinpilot.device.time.sleep"):
            xml = device.dump()
        self.assertEqual(xml, VALID_XML)
        self.assertEqual(fake.reset_calls, 1)
        self.assertIs(device._u2, fake)

    def test_dump_recovers_by_restarting_server_when_u2_missing(self):
        device = _make_device(None, adb_dump="Killed")
        good = _FakeU2(hierarchy=VALID_XML)
        device._reconnect_u2.side_effect = (
            lambda: setattr(device, "_u2", good))
        with mock.patch("coinpilot.device.time.sleep"):
            xml = device.dump()
        self.assertEqual(xml, VALID_XML)
        self.assertTrue(any("wetest[.]uia2[.]Main" in c for c in device.calls))
        device._reconnect_u2.assert_called_once()


if __name__ == "__main__":
    unittest.main()
