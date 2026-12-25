# -*- coding: utf-8 -*-
"""任务中心入口查找测试：标题左侧点击范围 + 标题居中滚动。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.task_center import (
    TaskCenter, is_task_center_bottom)
from coinpilot.apps.kuaishou.overlays.daily_task_entry import (
    DailyTaskEntryOverlay)
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.screen import Screen, parse_nodes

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
        self.drags = []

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

    def scroll_drag(self, x1, y1, x2, y2, duration=0.35, hold=0.18):
        self.drags.append((x1, y1, x2, y2, duration, hold))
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
        row = center(device).find_task_row("watch-ad")

        self.assertEqual(len(device.drags), 1)
        _, y1, _, y2, duration, hold = device.drags[0]
        self.assertGreater(y1, y2)  # 标题偏下 → 上滑
        self.assertEqual(duration, config.TASK_SCROLL_DRAG_DURATION)
        self.assertEqual(hold, config.TASK_SCROLL_DRAG_HOLD)
        self.assertIsNotNone(row)
        bounds = row.title_click_bounds
        self.assertEqual(bounds[0], 165)
        self.assertEqual(bounds[2], 165 + int((429 - 165)
                                              * config.TASK_TITLE_CLICK_WIDTH_RATIO))
        cy = (bounds[1] + bounds[3]) / 2
        self.assertGreaterEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MIN_RATIO)
        self.assertLessEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MAX_RATIO)

    def test_already_centered_title_is_not_scrolled(self):
        device = FakeDevice(title_y=1100)
        row = center(device).find_task_row("watch-ad")

        self.assertEqual(device.drags, [])
        self.assertEqual(row.title_click_bounds, (165, 1100, 270, 1159))

    def test_centers_title_near_top_by_scrolling_down(self):
        device = FakeDevice(title_y=300)
        row = center(device).find_task_row("watch-ad")

        self.assertEqual(len(device.drags), 1)
        _, y1, _, y2, _, _ = device.drags[0]
        self.assertLess(y1, y2)  # 标题偏上 → 下滑
        self.assertIsNotNone(row)
        cy = (row.title_click_bounds[1] + row.title_click_bounds[3]) / 2
        self.assertGreaterEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MIN_RATIO)
        self.assertLessEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MAX_RATIO)

    def test_meal_task_row_keeps_button_text_and_left_title_bounds(self):
        device = FakeDevice(title_y=1100, title="到饭点领饭补", button="去补签")
        row = center(device).find_task_row("meal-subsidy")

        self.assertIsNotNone(row)
        self.assertEqual(row.button_text, "去补签")
        self.assertEqual(row.title_click_bounds,
                         (165, 1100, 165 + int(264 * 0.4), 1159))

    def test_progress_with_zero_scrolls_is_readonly(self):
        device = FakeDevice(title_y=2022, title="看热门短剧得海量金币",
                            button="去观看", progress="看20分钟必得600金币 0/5")
        progress = center(device).find_task_progress(
            "看热门短剧得海量金币", scrolls=0)
        self.assertEqual(progress, (0, 5))
        self.assertEqual(device.drags, [])

    def test_task_row_matches_renamed_row(self):
        # 2026-12 起「连续打卡白拿新款手机」改名为「连续打卡 白拿好礼」，
        # 按钮从「去领取」变成「去打卡」；新旧两套标题都要能匹配
        device = FakeDevice(title_y=1100, title=config.CHECKIN_TASK_TITLE,
                            button="去打卡")
        row = center(device).find_task_row("checkin-phone")
        self.assertIsNotNone(row)
        self.assertEqual(row.title, config.CHECKIN_TASK_TITLE)
        self.assertEqual(row.button_text, "去打卡")

    def test_task_row_matches_legacy_row(self):
        device = FakeDevice(title_y=1100, title="连续打卡白拿新款手机",
                            button="去领取")
        row = center(device).find_task_row("checkin-phone")
        self.assertIsNotNone(row)
        self.assertEqual((row.title, row.button_text),
                         ("连续打卡白拿新款手机", "去领取"))

    def test_task_row_matches_wildcard_title(self):
        device = FakeDevice(title_y=1100, title="连续打卡30天白拿大奖",
                            button="去打卡")
        row = center(device).find_task_row("checkin-phone")
        self.assertIsNotNone(row)
        self.assertEqual(row.title, "连续打卡30天白拿大奖")

    def test_task_row_rejects_title_without_baina(self):
        device = FakeDevice(title_y=1100, title="连续打卡30天得好礼",
                            button="去打卡")
        self.assertIsNone(center(device).find_task_row("checkin-phone"))

    def test_task_row_keeps_completed_button_as_status_info(self):
        # 按钮已完成/不可用时行仍可匹配，由任务按按钮文案决定是否点击
        device = FakeDevice(title_y=1100, title=config.CHECKIN_TASK_TITLE,
                            button="已完成")
        row = center(device).find_task_row("checkin-phone")
        self.assertIsNotNone(row)
        self.assertEqual(row.button_text, "已完成")

    def test_task_row_matches_title_without_button_and_keeps_display_name(self):
        device = FakeDevice(title_y=1100, title=config.CHECKIN_TASK_TITLE,
                            button="")
        profile = SimpleNamespace(task_spec=lambda key: SimpleNamespace(
            label="连续打卡白拿好礼"))
        nav = SimpleNamespace(app=profile)
        task_center = TaskCenter(device, nav=nav,
                                 overlays=FakeOverlays(device))

        row = task_center.find_task_row("checkin-phone")

        self.assertEqual(row.task_key, "checkin-phone")
        self.assertEqual(row.display_name, "连续打卡白拿好礼")
        self.assertEqual(row.title, config.CHECKIN_TASK_TITLE)
        self.assertEqual(row.button_text, "")
        self.assertIsNone(row.button_clickable)
        self.assertEqual(row.title_click_bounds,
                         (165, 1100, 165 + int(264 * 0.4), 1159))

    def test_dynamic_title_rule_normalizes_spacing_and_numbers(self):
        device = FakeDevice(
            title_y=1100, title="连续签到 14 天 得 0.1 元",
            button="查看日历")
        row = center(device).find_task_row("continuous-signin")

        self.assertIsNotNone(row)
        self.assertEqual(row.title, "连续签到 14 天 得 0.1 元")
        self.assertEqual(row.display_name, "连续签到X天得X元")

    def test_button_text_ignores_reward_badge_next_to_title(self):
        xml = (
            '<hierarchy>'
            '<node text="搜索赚金币" content-desc="搜索赚金币" '
            'class="android.widget.TextView" clickable="false" '
            'bounds="[165,882][385,941]"/>'
            '<node text="" content-desc="最高60" class="android.view.ViewGroup" '
            'clickable="false" bounds="[395,887][584,937]"/>'
            '<node text="框内搜多得奖励 已完成0/1" content-desc="" '
            'class="android.widget.TextView" clickable="false" '
            'bounds="[165,941][821,1000]"/>'
            '<node text="" content-desc="去搜索" class="android.view.ViewGroup" '
            'clickable="true" bounds="[852,895][1039,988]"/>'
            '<node text="去搜索" content-desc="" class="android.widget.TextView" '
            'clickable="false" bounds="[896,920][995,964]"/>'
            '</hierarchy>')
        screen = Screen(PKG, HOME, xml, parse_nodes(xml))
        rows = DailyTaskEntryOverlay(None).find_rows_by_rule(
            task_title_rule("search-coin"), "search-coin", "搜索赚金币",
            screen=screen)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去搜索")
        self.assertEqual(rows[0].button_bounds, (852, 895, 1039, 988))
        self.assertTrue(rows[0].button_clickable)

    def test_button_text_ignores_bottom_nav_overlapping_clipped_title(self):
        # 2026-12-19 22:12 现场：金币大挑战行滚到屏幕底部被底栏盖住，
        # 标题被裁成 33px 高，底栏「我」与标题重叠 33px 超过真正的「去查看」。
        xml = (
            '<hierarchy>'
            '<node text="金币大挑战" content-desc="金币大挑战" '
            'class="android.widget.TextView" clickable="false" '
            'bounds="[165,2277][385,2310]"/>'
            '<node text="" content-desc="去查看" class="android.view.ViewGroup" '
            'clickable="true" bounds="[852,2290][1039,2310]"/>'
            '<node text="" content-desc="我" class="android.view.ViewGroup" '
            'clickable="true" bounds="[864,2178][1080,2310]"/>'
            '</hierarchy>')
        screen = Screen(PKG, HOME, xml, parse_nodes(xml))
        rows = DailyTaskEntryOverlay(None).find_rows_by_rule(
            task_title_rule("gold-challenge"), "gold-challenge", "金币大挑战",
            screen=screen)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去查看")
        self.assertEqual(rows[0].button_bounds, (852, 2290, 1039, 2310))

    def test_settle_title_screen_scrolls_title_to_center(self):
        device = FakeDevice(title_y=2022)
        task_center = center(device)
        screen = Screen.capture(device)

        settled = task_center.settle_title_screen("看广告得金币", screen)

        self.assertIsNot(settled, screen)
        self.assertEqual(len(device.drags), 1)
        bounds = DailyTaskEntryOverlay(None).title_bounds(
            "看广告得金币", screen=settled)
        cy = (bounds[1] + bounds[3]) / 2
        self.assertGreaterEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MIN_RATIO)
        self.assertLessEqual(cy, HEIGHT * config.TASK_TITLE_CENTER_MAX_RATIO)

    def test_settle_title_screen_keeps_centered_screen(self):
        device = FakeDevice(title_y=1100)
        task_center = center(device)
        screen = Screen.capture(device)

        self.assertIs(task_center.settle_title_screen("看广告得金币", screen),
                      screen)
        self.assertEqual(device.drags, [])

    def test_button_clickability_is_taken_from_enclosing_container(self):
        xml = (
            '<hierarchy>'
            '<node text="看广告得金币" content-desc="" '
            'class="android.widget.TextView" clickable="false" '
            'bounds="[165,1100][429,1159]"/>'
            '<node text="" content-desc="" class="android.view.ViewGroup" '
            'clickable="true" bounds="[852,1080][1039,1180]">'
            '<node text="领福利" content-desc="" '
            'class="android.widget.TextView" clickable="false" '
            'bounds="[880,1100][1012,1150]"/>'
            '</node></hierarchy>')
        screen = Screen(PKG, HOME, xml, parse_nodes(xml))
        rows = DailyTaskEntryOverlay(None).find_rows_by_rule(
            task_title_rule("watch-ad"), "watch-ad", "看广告得金币",
            screen=screen)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "领福利")
        self.assertTrue(rows[0].button_clickable)
        self.assertEqual(rows[0].button_bounds, (852, 1080, 1039, 1180))

    def test_strict_title_rule_rejects_similar_foreign_activity(self):
        device = FakeDevice(title_y=1100, title="投币瓜分百亿金币",
                            button="去报名")
        self.assertIsNone(center(device).find_task_row("gold-challenge"))

    def test_progress_any_title_is_readonly(self):
        device = FakeDevice(title_y=2022, title=config.CHECKIN_TASK_TITLE,
                            button="去打卡",
                            progress="已完成 4/4")
        progress = center(device).find_task_progress_any(
            config.CHECKIN_TASK_TITLES)
        self.assertEqual(progress, (4, 4))
        self.assertEqual(device.swipes, [])

    def test_search_stops_scrolling_once_bottom_marker_is_visible(self):
        device = FakeDevice(title_y=5000,
                            extra_text=config.TASK_CENTER_BOTTOM_HINT)
        row = center(device).find_task_row("watch-ad", scrolls=30)

        self.assertIsNone(row)
        up_swipes = [s for s in device.drags if s[1] > s[3]]
        self.assertEqual(len(up_swipes), 1)


class LongListDevice:
    """模拟可滚动的任务中心长列表：内容坐标 - scroll 偏移。"""

    def __init__(self, rows=(), scroll=0, content_height=8000,
                 top_hint="我的金币", scrollable=True):
        self.rows = list(rows)  # [(title, button, content_y)]
        self.scroll = scroll
        self.content_height = content_height
        self.top_hint = top_hint
        self.scrollable = scrollable
        self.size = (WIDTH, HEIGHT)
        self.drags = []
        self.up_drags = 0
        self.screenshots = 0

    def app_current(self):
        return PKG, HOME

    def window_size(self):
        return self.size

    def _add(self, parts, text, desc, clickable, content_y, height,
             x1, x2):
        y = content_y - self.scroll
        if -height < y < HEIGHT:
            parts.append(node(text=text, desc=desc, clickable=clickable,
                              bounds=f"[{x1},{y}][{x2},{y + height}]"))

    def dump(self):
        parts = []
        if self.top_hint:
            self._add(parts, self.top_hint, "", False, 0, 59, 165, 429)
        for title, button, content_y in self.rows:
            self._add(parts, title, "", False, content_y, 59, 165, 429)
            self._add(parts, "", button, True, content_y + 13, 93, 852, 1039)
        return "<hierarchy>" + "".join(parts) + "</hierarchy>"

    def screenshot(self):
        self.screenshots += 1
        raise AssertionError("正常查找流程不应截图")

    def scroll_drag(self, x1, y1, x2, y2, duration=0.35, hold=0.18):
        self.drags.append((x1, y1, x2, y2, duration, hold))
        if y1 > y2:
            self.up_drags += 1
        if not self.scrollable:
            return
        max_scroll = max(0, self.content_height - HEIGHT)
        self.scroll = max(0, min(max_scroll,
                                 self.scroll + (y1 - y2)))


class UnifiedSearchTest(unittest.TestCase):
    def _center(self, device, nav=None):
        return TaskCenter(device, nav=nav, overlays=FakeOverlays(device))

    def test_scroll_to_top_reaches_top_on_long_list_and_finds_entry(self):
        # 起点在列表下方 6000px（约 5 屏）：固定 3 次回顶到不了顶部，
        # 会漏掉顶部入口；统一查找必须一直回顶到真正顶部再往下找。
        device = LongListDevice(
            rows=[(config.AD_TASK_TITLE, config.AD_CLAIM_TEXT, 750)],
            scroll=6000)
        with mock.patch(
                "coinpilot.apps.kuaishou.modules.task_center.time.sleep"):
            row = self._center(device).find_task_row("watch-ad", scrolls=30)

        self.assertIsNotNone(row)
        self.assertEqual(device.scroll, 0)
        self.assertEqual(device.screenshots, 0)

    def test_scroll_to_top_stops_at_top_anchor(self):
        device = LongListDevice(scroll=3000, top_hint="我的金币")
        with mock.patch(
                "coinpilot.apps.kuaishou.modules.task_center.time.sleep"):
            reached = self._center(device).scroll_to_top()

        self.assertTrue(reached)
        self.assertEqual(device.scroll, 0)
        self.assertEqual(device.screenshots, 0)

    def test_missing_entry_does_not_screenshot_in_normal_flow(self):
        device = LongListDevice(rows=(), scroll=0, content_height=5000)
        with mock.patch(
                "coinpilot.apps.kuaishou.modules.task_center.time.sleep"):
            row = self._center(device).find_task_row("watch-ad", scrolls=30)

        self.assertIsNone(row)
        self.assertEqual(device.screenshots, 0)

    def test_scroll_stuck_stops_early_and_captures_incident(self):
        device = LongListDevice(rows=(), scroll=0, scrollable=False,
                                top_hint="我的金币")
        captures = []

        class FakeIncident:
            def capture(self, reason, **kwargs):
                captures.append((reason, kwargs))

        nav = SimpleNamespace(incident=FakeIncident())
        with mock.patch(
                "coinpilot.apps.kuaishou.modules.task_center.time.sleep"):
            row = self._center(device, nav=nav).find_task_row(
                "watch-ad", scrolls=30)

        self.assertIsNone(row)
        self.assertEqual(device.up_drags, config.TASK_SCROLL_STUCK_LIMIT)
        self.assertEqual(len(captures), 1)
        self.assertEqual(captures[0][0], "任务中心列表滑不动")
        self.assertEqual(captures[0][1].get("suffix"), "stuck")
        self.assertEqual(device.screenshots, 0)

    def test_bottom_hint_requires_visible_node(self):
        hidden_xml = (
            '<hierarchy><node text="查看活动规则" '
            'bounds="[0,0][0,0]"/></hierarchy>')
        self.assertFalse(is_task_center_bottom(
            Screen(PKG, HOME, hidden_xml, parse_nodes(hidden_xml))))
        visible_xml = (
            '<hierarchy><node text="查看活动规则" '
            'bounds="[165,2100][500,2160]"/></hierarchy>')
        self.assertTrue(is_task_center_bottom(
            Screen(PKG, HOME, visible_xml, parse_nodes(visible_xml))))


if __name__ == "__main__":
    unittest.main()
