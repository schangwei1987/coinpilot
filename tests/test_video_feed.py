# -*- coding: utf-8 -*-
"""视频流模块测试：底部标签识别不受侧边栏同名节点干扰。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou.modules.video_feed import (
    VideoFeedModule, VideoFeedView)
from coinpilot.screen import Screen, parse_nodes


def make_screen(*nodes, activity="com.kuaishou.nebula.HomeActivity"):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen("com.kuaishou.nebula", activity, xml, parse_nodes(xml))


def node(text="", desc="", bounds="[0,0][100,100]", clickable=False):
    return (f'<node text="{text}" resource-id="" class="android.view.ViewGroup" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


class FakeDevice:
    def __init__(self):
        self.clicks = []
        self.backs = 0

    def click_bounds(self, bounds):
        self.clicks.append(bounds)

    def press_back(self):
        self.backs += 1


class FakeNav:
    def __init__(self, screen):
        self._screen = screen
        self.device = FakeDevice()

    def snapshot(self):
        return self._screen


class VideoFeedTabTest(unittest.TestCase):
    def test_leave_step_skips_sidebar_and_clicks_bottom_tab(self):
        # 侧边栏里的「去赚钱」先出现在控件树里，不能点到它
        screen = make_screen(
            node(desc="去赚钱", bounds="[287,285][545,510]", clickable=True),
            node(desc="去赚钱", bounds="[648,2178][864,2310]", clickable=True),
        )
        nav = FakeNav(screen)
        with mock.patch(
                "coinpilot.apps.kuaishou.modules.video_feed.time.sleep"):
            self.assertTrue(VideoFeedModule().leave_step(nav))
        self.assertEqual(nav.device.clicks, [(648, 2178, 864, 2310)])

    def test_leave_step_waits_when_only_sidebar_tab_present(self):
        # 底栏暂时识别不到时继续等转场，不点侧边栏节点，也不按返回
        screen = make_screen(
            node(desc="去赚钱", bounds="[287,285][545,510]", clickable=True))
        nav = FakeNav(screen)
        with mock.patch(
                "coinpilot.apps.kuaishou.modules.video_feed.time.sleep"):
            self.assertFalse(VideoFeedModule().leave_step(nav))
        self.assertEqual(nav.device.clicks, [])
        self.assertEqual(nav.device.backs, 0)

    def test_home_tab_bounds_ignores_hidden_sidebar_node(self):
        class _Overlays:
            video_ring = None

        class _Nav:
            overlays = _Overlays()

            def __init__(self, screen):
                self._screen = screen

            def snapshot(self):
                return self._screen

        screen = make_screen(
            node(desc="首页", bounds="[10,200][100,300]", clickable=True),
            node(desc="首页", bounds="[0,2178][216,2310]", clickable=True),
        )
        view = VideoFeedView(device=None, nav=_Nav(screen))
        self.assertEqual(view.home_tab_bounds(), (0, 2178, 216, 2310))


if __name__ == "__main__":
    unittest.main()
