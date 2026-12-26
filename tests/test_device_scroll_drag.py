# -*- coding: utf-8 -*-
"""Device.scroll_drag 无惯性拖拽测试（不需要真机）。

河马福利中心 ``adb_dump_mode`` 会临时停掉 uiautomator2，此时列表扫描
仍需要无惯性拖拽（避免 ``input swipe`` 惯性冲过任务行）。u2 不可用时
应使用 adb ``input motionevent`` 分段注入；设备不支持时再回退 swipe。
"""
import unittest
from unittest import mock

from coinpilot.device import Device


class _FakeTouch:
    def __init__(self):
        self.events = []

    def down(self, x, y):
        self.events.append(("down", x, y))

    def move(self, x, y):
        self.events.append(("move", x, y))

    def up(self, x, y):
        self.events.append(("up", x, y))


class _FakeU2:
    def __init__(self):
        self.touch = _FakeTouch()


def _make_device(u2=None):
    device = Device.__new__(Device)
    device.serial = "192.168.43.1:5555"
    device._u2 = u2
    device._adb_shell = mock.Mock(return_value="")
    device.swipe = mock.Mock()
    return device


class ScrollDragTest(unittest.TestCase):
    def test_uses_u2_touch_when_available(self):
        u2 = _FakeU2()
        device = _make_device(u2=u2)
        with mock.patch("coinpilot.device.time.sleep"):
            device.scroll_drag(540, 1600, 540, 800)
        kinds = [e[0] for e in u2.touch.events]
        self.assertEqual(kinds[0], "down")
        self.assertEqual(kinds[-1], "up")
        self.assertIn("move", kinds)
        device._adb_shell.assert_not_called()
        device.swipe.assert_not_called()

    def test_adb_motionevent_when_u2_missing(self):
        device = _make_device(u2=None)
        device.scroll_drag(540, 1600, 540, 800,
                           duration=0.35, hold=0.18, steps=4)
        device._adb_shell.assert_called_once()
        cmd = device._adb_shell.call_args[0][0]
        self.assertIn("input motionevent DOWN 540 1600", cmd)
        self.assertIn("input motionevent MOVE", cmd)
        self.assertIn("sleep 0.18", cmd)
        self.assertIn("input motionevent UP 540 800", cmd)
        device.swipe.assert_not_called()

    def test_unsupported_motionevent_falls_back_to_swipe(self):
        device = _make_device(u2=None)
        device._adb_shell = mock.Mock(return_value="Usage: input ...")
        device.scroll_drag(540, 1600, 540, 800,
                           duration=0.35, hold=0.18)
        device.swipe.assert_called_once()
        args, kwargs = device.swipe.call_args
        self.assertEqual(args, (540, 1600, 540, 800))
        self.assertAlmostEqual(kwargs["duration"], 0.53)

    def test_adb_error_falls_back_to_swipe(self):
        device = _make_device(u2=None)
        device._adb_shell = mock.Mock(side_effect=RuntimeError("adb down"))
        device.scroll_drag(540, 1600, 540, 800,
                           duration=0.35, hold=0.18)
        device.swipe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
