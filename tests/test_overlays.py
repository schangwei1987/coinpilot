# -*- coding: utf-8 -*-
"""叠加控件测试：关闭候选链、奖励弹窗、日常任务入口。"""
import unittest
from unittest import mock

from ksauto import config
from ksauto.overlays import (CloseButtonOverlay, DailyTaskEntryOverlay,
                             RewardModalOverlay)
from ksauto.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
AWARD = "com.kuaishou.nebula.commercial.AwardVideoPlayActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


class FakeDevice:
    def __init__(self, xml, activity=AWARD, pkg=PKG, size=(1080, 2310)):
        self.xml = xml
        self.activity = activity
        self.pkg = pkg
        self.size = size
        self.clicks = []
        self.taps = []

    def app_current(self):
        return self.pkg, self.activity

    def dump(self):
        return self.xml

    def window_size(self):
        return self.size

    def screenshot(self):
        raise AssertionError("控件识别不应截图")

    def click_bounds(self, bounds):
        self.clicks.append(bounds)

    def tap(self, x, y):
        self.taps.append((x, y))


def screen(xml):
    return Screen(PKG, AWARD, xml, parse_nodes(xml))


class CloseButtonTest(unittest.TestCase):
    def test_close_view_beats_anonymous(self):
        xml = ("<hierarchy>"
               + node(desc="close_view", clickable=True, bounds="[0,0][60,60]")
               + node(cls="android.widget.Image", clickable=True,
                      bounds="[950,100][1010,160]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find()
        self.assertEqual(cand.kind, "close_view")

    def test_live_close_rid(self):
        xml = ("<hierarchy>"
               + node(rid=config.AD_LIVE_CLOSE_RIDS[0], clickable=True,
                      bounds="[900,100][980,180]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find()
        self.assertEqual(cand.kind, "live_rid")

    def test_feed_close_rid(self):
        xml = ("<hierarchy>"
               + node(rid=config.AD_VIDEO_FEED_CLOSE_RID, clickable=True,
                      bounds="[40,200][140,300]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find()
        self.assertEqual(cand.kind, "feed_rid")

    def test_surprise_capsule_taps_right_side(self):
        xml = ("<hierarchy>"
               + node(text="广告", bounds="[910,100][950,140]")
               + node(clickable=True, bounds="[900,80][1010,160]")
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find(kinds=("surprise",))
        self.assertEqual(cand.kind, "surprise")
        x, y = cand.tap_point
        self.assertGreater(x, (910 + 950) // 2)
        self.assertEqual(y, 120)

    def test_anonymous_must_be_top_right(self):
        xml = ("<hierarchy>"
               + node(cls="android.widget.Image", clickable=True,
                      bounds="[100,100][160,160]")  # 左上角，不可用
               + "</hierarchy>")
        cand = CloseButtonOverlay(FakeDevice(xml)).find(kinds=("anonymous",))
        self.assertIsNone(cand)

    def test_dismiss_clicks_candidate(self):
        device = FakeDevice("<hierarchy>"
                            + node(desc="close_view", clickable=True)
                            + "</hierarchy>")
        overlay = CloseButtonOverlay(device)
        with mock.patch("ksauto.overlays.close_button.time.sleep"):
            self.assertTrue(overlay.dismiss(timeout=1.0, kinds=("close_view",)))
        self.assertEqual(device.clicks, [(0, 0, 100, 100)])


class RewardModalTest(unittest.TestCase):
    def test_dismiss_until_title_gone(self):
        device = FakeDevice(
            "<hierarchy>" + node(text=config.CHEST_REWARD_TITLE)
            + node(cls="android.widget.Image", clickable=True,
                   bounds="[980,120][1040,180]")
            + "</hierarchy>")
        overlay = RewardModalOverlay(device, CloseButtonOverlay(device))

        def click(bounds):
            device.clicks.append(bounds)
            device.xml = "<hierarchy></hierarchy>"

        device.click_bounds = click
        with mock.patch("ksauto.overlays.reward_modal.time.sleep"), \
                mock.patch("ksauto.timing.time.sleep"):
            self.assertTrue(overlay.dismiss(timeout=1.0))
        self.assertEqual(len(device.clicks), 1)


class DailyTaskEntryTest(unittest.TestCase):
    def test_pairs_title_with_same_row_button(self):
        xml = ("<hierarchy>"
               + node(text="看广告得金币", bounds="[100,500][400,560]")
               + node(text="领福利", clickable=True, bounds="[800,510][1000,570]")
               + node(text="领福利", clickable=True, bounds="[800,900][1000,960]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertEqual(overlay.find("看广告得金币", "领福利"),
                         (800, 510, 1000, 570))

    def test_missing_title_returns_none(self):
        xml = ("<hierarchy>"
               + node(text="领福利", clickable=True, bounds="[800,510][1000,570]")
               + "</hierarchy>")
        overlay = DailyTaskEntryOverlay(FakeDevice(xml))
        self.assertIsNone(overlay.find("看广告得金币", "领福利"))


if __name__ == "__main__":
    unittest.main()
