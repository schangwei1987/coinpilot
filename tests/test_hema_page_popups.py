# -*- coding: utf-8 -*-
"""河马弹窗规则表测试：青少年模式弹窗 + 守卫引擎归属。"""
import unittest
from unittest import mock

from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.overlays.page_popups import (
    DRAMA_POPUP_RULES, DramaPopupGuard, find_teen_mode_popup)
from coinpilot.apps.hema.overlays.popup_guard import PopupGuard
from coinpilot.apps.hema.overlays.welfare_popups import WelfarePopupGuard
from coinpilot.screen import Screen, parse_nodes

PKG = config.APP_PACKAGE


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes, pkg=PKG, activity=config.HOME_ACTIVITY):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def teen_popup():
    return make_screen(
        node("青少年模式", bounds="[300,1500][780,1560]"),
        node("开启青少年模式", clickable=True,
             bounds="[372,1993][708,2051]"),
        node("我知道了", clickable=True, bounds="[161,2109][919,2236]"),
    )


def clean_screen():
    return make_screen(node("新西游历险记第二季", bounds="[60,300][1020,360]"))


class FakeDevice:
    def __init__(self, screen, after_click=None, size=(1080, 2340)):
        self.screen = screen
        self.after_click = after_click
        self.size = size
        self.clicks = []
        self.backs = 0

    def app_current(self):
        return self.screen.pkg, self.screen.activity

    def dump(self):
        return self.screen.xml

    def window_size(self):
        return self.size

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.after_click is not None:
            self.screen = self.after_click

    def press_back(self):
        self.backs += 1


class DramaPopupTest(unittest.TestCase):
    def setUp(self):
        sleep_patch = mock.patch(
            "coinpilot.apps.hema.overlays.popup_guard.time.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def test_rule_detects_teen_mode_popup_and_confirm_node(self):
        popup = teen_popup()
        self.assertEqual(DRAMA_POPUP_RULES[0].key, "teen_mode")
        node_ = find_teen_mode_popup(popup)
        self.assertIsNotNone(node_)
        self.assertEqual(node_.bounds, (161, 2109, 919, 2236))
        self.assertIsNone(find_teen_mode_popup(clean_screen()))

    def test_guard_closes_teen_mode_popup_via_rule(self):
        popup = teen_popup()
        normal = clean_screen()
        device = FakeDevice(popup, after_click=normal)
        guard = DramaPopupGuard(device)
        self.assertTrue(guard.clear(screen=popup, settle=0.0))
        self.assertEqual(guard.last_cleared, ["teen_mode"])
        self.assertEqual(device.clicks, [(161, 2109, 919, 2236)])
        self.assertEqual(device.backs, 0)

    def test_hema_guards_use_hema_local_engine(self):
        self.assertTrue(issubclass(WelfarePopupGuard, PopupGuard))
        self.assertTrue(issubclass(DramaPopupGuard, PopupGuard))
        self.assertIn("apps.hema.overlays.popup_guard",
                      PopupGuard.__module__)


if __name__ == "__main__":
    unittest.main()
