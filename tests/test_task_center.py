# -*- coding: utf-8 -*-
"""任务中心入口查找测试：标题左侧点击范围 + 标题居中滚动。"""
import unittest

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.task_center import TaskCenter
from coinpilot.apps.kuaishou.overlays.daily_task_entry import (
    DailyTaskEntryOverlay)

PKG = "com.kuaishou.nebula"
HOME = "com.kuaishou.nebula.HomeActivity"
WIDTH, HEIGHT = 1080, 2340


def node(text="", desc="", clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="" class="android.widget.TextView" '
            f'content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


class FakeDevice:
    def __init__(self, title_y, title="看广告得金币", button="领福利",
                 progress=None, extra_text=""):
        self.title = title
        self.button = button
        self.title_y = title_y
        self.progress = progress
        self.extra_text = extra_text
        self.size = (WIDTH, HEIGHT)
        self.swipes = []

    def app_current(self):
        return PKG, HOME

    def dump(self):
        parts = []
        y = self.title_y
        if -100 < y < HEIGHT:
            parts.append(node(text=self.title, bounds=f"[165,{y}][429,{y + 59}]"))
            parts.append(node(desc=self.button, clickable=True,
                              bounds=f"[852,{y + 13}][1039,{y + 106}]"))
            if self.progress:
                parts.append(node(text=self.progress,
                                  bounds=f"[165,{y + 70}][700,{y + 120}]"))
        if self.extra_text:
            parts.append(node(text=self.extra_text))
        return "<hierarchy>" + "".join(parts) + "</hierarchy>"

    def window_size(self):
        return self.size

    def swipe(self, x1, y1, x2, y2, duration=0.25):
        self.swipes.append((x1, y1, x2, y2, duration))
        # 上滑 y1>y2 时内容上移，下滑时内容下移
        self.title_y -= (y1 - y2)


class FakeOverlays:
    def __init__(self, device):
        self.daily_task_entry = DailyTaskEntryOverlay(device)

    def clear_task_center_popups(self, **kwargs):
        return True


def center(device):
    return TaskCenter(device, nav=None, overlays=FakeOverlays(device))


class TitleClickTest(unittest.TestCase):
    def test_centers_title_near_bottom_before_returning_click_bounds(self):
        device = FakeDevice(title_y=2022)
        bounds = center(device).find_task_entry("看广告得金币", "领福利")

        self.assertEqual(len(device.swipes), 1)
        _, y1, _, y2, _ = device.swipes[0]
        self.assertGreater(y1, y2)  # 标题偏下 → 上滑
        self.assertIsNotNone(bounds)
        self.assertEqual(bounds[0], 165)
        self.assertEqual(bounds[2], 165 + int((429 - 165)
                                              * config.TASK_TITLE_CLICK_WIDTH_RATIO))
        cy = (bounds[1] + bounds[3]) / 2
        self.assertGreaterEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MIN_RATIO)
        self.assertLessEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MAX_RATIO)

    def test_already_centered_title_is_not_scrolled(self):
        device = FakeDevice(title_y=1100)
        bounds = center(device).find_task_entry("看广告得金币", "领福利")

        self.assertEqual(device.swipes, [])
        self.assertEqual(bounds, (165, 1100, 270, 1159))

    def test_centers_title_near_top_by_scrolling_down(self):
        device = FakeDevice(title_y=300)
        bounds = center(device).find_task_entry("看广告得金币", "领福利")

        self.assertEqual(len(device.swipes), 1)
        _, y1, _, y2, _ = device.swipes[0]
        self.assertLess(y1, y2)  # 标题偏上 → 下滑
        self.assertIsNotNone(bounds)
        cy = (bounds[1] + bounds[3]) / 2
        self.assertGreaterEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MIN_RATIO)
        self.assertLessEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MAX_RATIO)

    def test_entry_any_returns_left_title_bounds(self):
        device = FakeDevice(title_y=1100, title="到饭点领饭补", button="去补签")
        entry = center(device).find_task_entry_any(
            "到饭点领饭补", ("去补签", "去查看"))
        self.assertIsNotNone(entry)
        text, bounds = entry
        self.assertEqual(text, "去补签")
        self.assertEqual(bounds, (165, 1100, 165 + int(264 * 0.4), 1159))

    def test_progress_with_zero_scrolls_is_readonly(self):
        device = FakeDevice(title_y=2022, title="看热门短剧得海量金币",
                            button="去观看", progress="看20分钟必得600金币 0/5")
        progress = center(device).find_task_progress(
            "看热门短剧得海量金币", scrolls=0)
        self.assertEqual(progress, (0, 5))
        self.assertEqual(device.swipes, [])

    def test_entry_any_title_matches_renamed_row(self):
        # 2026-12 起「连续打卡白拿新款手机」改名为「连续打卡 白拿好礼」，
        # 按钮从「去领取」变成「去打卡」；新旧两套都要能进入
        device = FakeDevice(title_y=1100, title=config.CHECKIN_TASK_TITLE,
                            button=config.CHECKIN_CLAIM_TEXT)
        entry = center(device).find_task_entry_any_title(
            config.CHECKIN_TASK_TITLES, config.CHECKIN_CLAIM_TEXTS)
        self.assertEqual(entry, (config.CHECKIN_TASK_TITLE,
                                 config.CHECKIN_CLAIM_TEXT,
                                 (165, 1100, 165 + int(264 * 0.4), 1159)))

    def test_entry_any_title_matches_legacy_row(self):
        device = FakeDevice(title_y=1100, title="连续打卡白拿新款手机",
                            button="去领取")
        entry = center(device).find_task_entry_any_title(
            config.CHECKIN_TASK_TITLES, config.CHECKIN_CLAIM_TEXTS)
        self.assertIsNotNone(entry)
        title, button, _ = entry
        self.assertEqual((title, button), ("连续打卡白拿新款手机", "去领取"))

    def test_entry_any_title_returns_none_when_button_mismatches(self):
        # 标题对但按钮文案对不上（已完成/不可用）不能当成入口
        device = FakeDevice(title_y=1100, title=config.CHECKIN_TASK_TITLE,
                            button="已完成")
        entry = center(device).find_task_entry_any_title(
            config.CHECKIN_TASK_TITLES, config.CHECKIN_CLAIM_TEXTS)
        self.assertIsNone(entry)

    def test_progress_any_title_is_readonly(self):
        device = FakeDevice(title_y=2022, title=config.CHECKIN_TASK_TITLE,
                            button=config.CHECKIN_CLAIM_TEXT,
                            progress="已完成 4/4")
        progress = center(device).find_task_progress_any(
            config.CHECKIN_TASK_TITLES)
        self.assertEqual(progress, (4, 4))
        self.assertEqual(device.swipes, [])

    def test_search_stops_scrolling_once_bottom_marker_is_visible(self):
        device = FakeDevice(title_y=5000,
                            extra_text=config.TASK_CENTER_BOTTOM_HINT)
        bounds = center(device).find_task_entry(
            "看广告得金币", "领福利", scrolls=30)

        self.assertIsNone(bounds)
        up_swipes = [s for s in device.swipes if s[1] > s[3]]
        self.assertEqual(len(up_swipes), 1)


if __name__ == "__main__":
    unittest.main()
