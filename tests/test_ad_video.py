# -*- coding: utf-8 -*-
"""AdSession.leave_to：默认超时不能被原样 None 传进 Navigator.wait_target。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot import runtime_defaults
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.ad_video import AdSession


class FakeNav:
    """leave_to 只需要 identify / overlays / device / wait_target。"""

    def __init__(self, module):
        self._module = module
        self.overlays = SimpleNamespace(close_button=mock.Mock())
        self.overlays.close_button.find.return_value = None
        self.device = mock.Mock()
        # 第一次（按返回后 3s 快判）失败，第二次（正式等待）成功
        self.wait_target = mock.Mock(
            side_effect=lambda target, timeout: timeout != 3.0)

    def identify(self):
        return SimpleNamespace(module=self._module)


class LeaveToTest(unittest.TestCase):
    def test_default_timeout_is_resolved_before_wait_target(self):
        nav = FakeNav(ModuleId.VIDEO_FEED)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.ad_video.timing.poll",
                           return_value=None):
            self.assertTrue(AdSession(None).leave_to(nav, ModuleId.CHECKIN))

        timeouts = [c.kwargs["timeout"] for c in nav.wait_target.call_args_list]
        self.assertEqual(timeouts, [3.0, runtime_defaults.NAV_LEAVE_TIMEOUT])

    def test_explicit_timeout_is_passed_through(self):
        nav = FakeNav(ModuleId.VIDEO_FEED)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.ad_video.timing.poll",
                           return_value=None):
            self.assertTrue(
                AdSession(None).leave_to(nav, ModuleId.CHECKIN, timeout=2.0))

        timeouts = [c.kwargs["timeout"] for c in nav.wait_target.call_args_list]
        self.assertEqual(timeouts, [3.0, 2.0])

    def test_already_on_target_returns_true_without_backing(self):
        nav = FakeNav(ModuleId.CHECKIN)
        self.assertTrue(AdSession(None).leave_to(nav, ModuleId.CHECKIN))
        nav.device.press_back.assert_not_called()
        nav.wait_target.assert_not_called()


if __name__ == "__main__":
    unittest.main()
