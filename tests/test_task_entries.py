# -*- coding: utf-8 -*-
"""任务入口条件测试：找不到对应入口时必须返回 False（跳过，不执行）。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.tasks.claim_chest import ClaimChestTask
from coinpilot.apps.kuaishou.tasks.watch_ad import WatchAdTask
from coinpilot.apps.kuaishou.tasks.watch_ad_video import WatchAdVideoTask
from coinpilot.apps.kuaishou.tasks.watch_continuous_ad import WatchContinuousAdTask
from coinpilot.apps.kuaishou.tasks.watch_short_drama import WatchShortDramaTask
from coinpilot.apps.kuaishou.tasks.watch_video import WatchVideoTask
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry


class FakePage:
    def __init__(self, visible=False, form="none", full_series=False,
                 cta=False, earnings=False):
        self._visible = visible
        self._form = form
        self._full_series = full_series
        self._cta = cta
        self._earnings = earnings

    def is_visible(self):
        return self._visible

    def is_drama_page(self):
        return self._visible

    def in_detail(self):
        return False

    def entry_kind(self, entry=None):
        return "cta"

    def has_full_series(self):
        return self._full_series

    def has_entry(self):
        return self._full_series or self._cta

    def reward_finished(self):
        return self._earnings

    def in_activity(self):
        return self._form != "none"

    def form(self):
        return self._form


class FakeFeed(FakePage):
    def __init__(self, visible=False, home_tab=None, widget=False):
        super().__init__(visible=visible)
        self.home_tab = home_tab
        self.widget = widget

    def home_tab_bounds(self):
        return self.home_tab

    def enter_from_home_tab(self):
        if self._visible:
            return True
        if self.home_tab is None:
            return False
        self._visible = True
        return True

    def has_widget(self):
        return self.widget

    def wait_widget(self, timeout=None):
        return self.widget

    def ring_bounds(self):
        return (0, 0, 100, 100)

    def swipe_next(self):
        return True


class FakeChest(FakePage):
    def __init__(self, claim=None, countdown=""):
        super().__init__()
        self._claim = claim
        self._countdown = countdown

    def find_claim(self):
        return self._claim

    def find_countdown(self):
        return self._countdown

    def find_video_choice(self):
        return None


class FakeCenter:
    def __init__(self, in_center=True, action=None, entries=None,
                 ad_entry=None, progress=None):
        self.in_center = in_center
        self.action = action
        self.entries = entries or {}
        self.ad_entry = ad_entry
        self.progress = progress or {}
        self.last_scrolls = {}

    def is_task_center(self):
        return self.in_center

    def action_point(self):
        return self.action

    def find_task_row(self, task_key, scrolls=0, clear_popups=True):
        self.last_scrolls[task_key] = scrolls
        definitions = {
            "watch-ad": (config.AD_TASK_TITLE, config.AD_CLAIM_TEXT),
            "watch-ad-video": (
                config.AD_VIDEO_TASK_TITLE, config.AD_CLAIM_TEXT),
            "watch-continuous-ad": (
                config.CONTINUOUS_AD_TASK_TITLE,
                "领金币"),
            "watch-short-drama": (
                config.SHORT_DRAMA_TASK_TITLE,
                "去领取"),
        }
        title, button = definitions[task_key]
        bounds = (self.ad_entry if task_key == "watch-ad"
                  else self.entries.get((title, button)))
        if bounds is None:
            return None
        return TaskEntry(
            task_key, title, title, bounds, bounds,
            button_text=button, button_bounds=bounds,
            button_clickable=True)

    def daily_task_progress(self, title):
        return self.progress.get(title)

    def ensure(self, timeout=None, restarts=None):
        self.in_center = True
        return True

    def scroll_to_top(self, times=1):
        pass


class FakeNav:
    def __init__(self, feed=None, ad_page=None, chest_page=None,
                 ad_video_page=None, short_drama_page=None):
        self._views = {
            ModuleId.VIDEO_FEED: feed or FakeFeed(),
            ModuleId.AD_VIDEO: ad_page or FakePage(),
            ModuleId.AD_VIDEO_FEED: ad_video_page or FakePage(),
            ModuleId.SHORT_DRAMA: short_drama_page or FakePage(),
        }
        self._overlays = {"chest": chest_page or FakeChest()}

    def view(self, module_id):
        return self._views.get(module_id) or FakePage()

    def overlay(self, key):
        return self._overlays[key]


class FakeCtx:
    def __init__(self, center, feed=None, ad_page=None,
                 chest_page=None, ad_video_page=None, short_drama_page=None):
        self.center = center
        self.nav = FakeNav(feed=feed, ad_page=ad_page, chest_page=chest_page,
                           ad_video_page=ad_video_page,
                           short_drama_page=short_drama_page)
        self.device = None


class TaskEntryTest(unittest.TestCase):
    def test_watch_ad_video_defers_entry_lookup_to_start(self):
        # 任务中心列表懒加载，入口可能不在当前屏；can_start 只确认在任务
        # 中心，交给 start() 回顶逐屏查找。
        task = WatchAdVideoTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(in_center=True))
        self.assertTrue(task.can_start(ctx))

    def test_watch_ad_video_accepts_old_entry(self):
        task = WatchAdVideoTask(max_videos=1)
        entries = {(config.AD_VIDEO_TASK_TITLE,
                    config.AD_CLAIM_TEXT): (0, 0, 10, 10)}
        ctx = FakeCtx(FakeCenter(in_center=True, entries=entries))
        self.assertTrue(task.can_start(ctx))

    def test_watch_ad_video_does_not_use_continuous_entry(self):
        task = WatchAdVideoTask(max_videos=1)
        entries = {(config.CONTINUOUS_AD_TASK_TITLE,
                    "领金币"): (0, 0, 10, 10)}
        center = FakeCenter(in_center=True, entries=entries)
        ctx = FakeCtx(center)
        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)
        self.assertEqual(center.last_scrolls.get("watch-ad-video"),
                         config.AD_VIDEO_ENTRY_SCROLLS)

    def test_continuous_ad_accepts_new_entry(self):
        task = WatchContinuousAdTask(max_videos=1)
        entries = {(config.CONTINUOUS_AD_TASK_TITLE,
                    "领金币"): (0, 0, 10, 10)}
        ctx = FakeCtx(FakeCenter(in_center=True, entries=entries))
        self.assertTrue(task.can_start(ctx))

    def test_continuous_ad_does_not_use_old_entry(self):
        task = WatchContinuousAdTask(max_videos=1)
        entries = {(config.AD_VIDEO_TASK_TITLE,
                    config.AD_CLAIM_TEXT): (0, 0, 10, 10)}
        center = FakeCenter(in_center=True, entries=entries)
        ctx = FakeCtx(center)
        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)
        self.assertEqual(center.last_scrolls.get("watch-continuous-ad"),
                         config.CONTINUOUS_AD_ENTRY_SCROLLS)

    def test_continuous_ad_skips_when_not_task_center(self):
        task = WatchContinuousAdTask(max_videos=1)
        entries = {(config.CONTINUOUS_AD_TASK_TITLE,
                    "领金币"): (0, 0, 10, 10)}
        ctx = FakeCtx(FakeCenter(in_center=False, entries=entries))
        self.assertFalse(task.can_start(ctx))

    def test_continuous_ad_accepts_feed_page(self):
        task = WatchContinuousAdTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      ad_video_page=FakePage(form="feed"))
        self.assertTrue(task.can_start(ctx))

    def test_watch_ad_defers_entry_lookup_to_start(self):
        task = WatchAdTask(max_rounds=1)
        ctx = FakeCtx(FakeCenter(in_center=True, ad_entry=None))
        self.assertTrue(task.can_start(ctx))

    def test_missing_entry_start_raises_unavailable_for_remaining_tasks(self):
        cases = [
            (WatchAdTask(max_rounds=1), "watch-ad"),
            (WatchAdVideoTask(max_videos=1), "watch-ad-video"),
            (WatchContinuousAdTask(max_videos=1), "watch-continuous-ad"),
            (WatchShortDramaTask(max_minutes=1), "watch-short-drama"),
        ]
        for task, task_key in cases:
            with self.subTest(task=task_key):
                ctx = FakeCtx(FakeCenter(in_center=True))
                with self.assertRaises(TaskUnavailableError) as raised:
                    task.start(ctx)
                self.assertEqual(raised.exception.reason, "未找到任务入口")
                self.assertEqual(raised.exception.evidence.get("task_key"),
                                 task_key)

    def test_watch_ad_accepts_entry(self):
        task = WatchAdTask(max_rounds=1)
        ctx = FakeCtx(FakeCenter(in_center=True, ad_entry=(1, 2, 3, 4)))
        self.assertTrue(task.can_start(ctx))

    def test_claim_chest_skips_when_not_claimable(self):
        task = ClaimChestTask()
        ctx = FakeCtx(FakeCenter(in_center=True), chest_page=FakeChest(None))
        result = task.can_start(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.incomplete")

    def test_claim_chest_accepts_claimable(self):
        task = ClaimChestTask()
        ctx = FakeCtx(FakeCenter(in_center=True),
                      chest_page=FakeChest((1, 2, 3, 4)))
        self.assertTrue(task.can_start(ctx))

    def test_claim_chest_starts_while_cooling_down(self):
        task = ClaimChestTask()
        ctx = FakeCtx(FakeCenter(in_center=True),
                      chest_page=FakeChest(countdown="00:56 领58"))
        self.assertTrue(task.can_start(ctx))

    def test_watch_video_skips_without_home_tab(self):
        task = WatchVideoTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(in_center=True, action=(100, 200)))
        self.assertFalse(task.can_start(ctx))

    def test_watch_video_accepts_home_tab(self):
        task = WatchVideoTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(in_center=True),
                      feed=FakeFeed(home_tab=(0, 2200, 108, 2310)))
        self.assertTrue(task.can_start(ctx))

    def test_watch_video_accepts_already_on_feed(self):
        task = WatchVideoTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      feed=FakeFeed(visible=True))
        self.assertTrue(task.can_start(ctx))

    def test_watch_video_start_enters_from_home_tab(self):
        task = WatchVideoTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(in_center=True),
                      feed=FakeFeed(home_tab=(0, 2200, 108, 2310), widget=True))
        self.assertTrue(task.start(ctx))

    def test_watch_video_missing_widget_is_blocked_not_done(self):
        task = WatchVideoTask(max_dead=2, swipe_delay_min=0,
                              swipe_delay_max=0)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      feed=FakeFeed(visible=True, widget=False))
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.watch_video.time.sleep"), \
                mock.patch(
                    "coinpilot.apps.kuaishou.tasks.watch_video.timing.pause"):
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertIn("挂件缺失", result.reason)
        self.assertEqual(result.evidence.get("no_widget_streak"), 2)

    def test_watch_ad_is_done_from_progress(self):
        task = WatchAdTask(max_rounds=1)
        ctx = FakeCtx(FakeCenter(
            in_center=True,
            progress={config.AD_TASK_TITLE: (1, 1)}))
        self.assertTrue(task.is_done(ctx))

        ctx = FakeCtx(FakeCenter(
            in_center=True,
            progress={config.AD_TASK_TITLE: (0, 1)}))
        self.assertFalse(task.is_done(ctx))

        ctx = FakeCtx(FakeCenter(in_center=True))
        self.assertIsNone(task.is_done(ctx))

    def test_watch_ad_video_is_done_from_progress(self):
        task = WatchAdVideoTask(max_videos=1)
        ctx = FakeCtx(FakeCenter(
            in_center=True,
            progress={config.AD_VIDEO_TASK_TITLE: (50, 50)}))
        self.assertTrue(task.is_done(ctx))

    def test_hot_drama_is_done_from_progress(self):
        from coinpilot.apps.kuaishou.tasks.watch_hot_drama import WatchHotDramaTask
        task = WatchHotDramaTask(max_minutes=1)
        ctx = FakeCtx(FakeCenter(
            in_center=True,
            progress={config.HOT_DRAMA_TASK_TITLE: (5, 5)}))
        self.assertTrue(task.is_done(ctx))

    def test_short_drama_defers_offscreen_entry_to_start(self):
        # 任务中心列表懒加载，入口可能不在当前屏；can_start 不因当前屏
        # 看不到行就跳过，交给 start() 回顶后逐屏查找。
        task = WatchShortDramaTask(max_minutes=1)
        ctx = FakeCtx(FakeCenter(in_center=True))
        self.assertTrue(task.can_start(ctx))

    def test_short_drama_start_searches_entry_with_configured_scrolls(self):
        task = WatchShortDramaTask(max_minutes=1, entry_scrolls=7)
        center = FakeCenter(in_center=True)
        ctx = FakeCtx(center)
        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)
        self.assertEqual(center.last_scrolls.get("watch-short-drama"), 7)

    def test_short_drama_accepts_entry(self):
        task = WatchShortDramaTask(max_minutes=1)
        entries = {(config.SHORT_DRAMA_TASK_TITLE,
                    "去领取"): (0, 0, 10, 10)}
        ctx = FakeCtx(FakeCenter(in_center=True, entries=entries))
        self.assertTrue(task.can_start(ctx))

    def test_short_drama_accepts_already_on_page(self):
        task = WatchShortDramaTask(max_minutes=1)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      short_drama_page=FakePage(visible=True))
        self.assertTrue(task.can_start(ctx))

    def test_short_drama_skips_when_not_task_center(self):
        task = WatchShortDramaTask(max_minutes=1)
        entries = {(config.SHORT_DRAMA_TASK_TITLE,
                    "去领取"): (0, 0, 10, 10)}
        ctx = FakeCtx(FakeCenter(in_center=False, entries=entries))
        self.assertFalse(task.can_start(ctx))

    def test_short_drama_accepts_global_full_series_entry(self):
        # 全局入口：信息流当前视频左下角有「看全集」，不需要任务中心
        task = WatchShortDramaTask(max_minutes=1)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      feed=FakeFeed(visible=True),
                      short_drama_page=FakePage(full_series=True))
        self.assertTrue(task.can_start(ctx))

    def test_short_drama_accepts_global_complete_drama_entry(self):
        # 任务进行中入口变成「观看完整短剧，继续领金币」，同样可开始
        task = WatchShortDramaTask(max_minutes=1)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      feed=FakeFeed(visible=True),
                      short_drama_page=FakePage(cta=True))
        self.assertTrue(task.can_start(ctx))

    def test_short_drama_rejects_feed_without_full_series(self):
        task = WatchShortDramaTask(max_minutes=1)
        ctx = FakeCtx(FakeCenter(in_center=False),
                      feed=FakeFeed(visible=True),
                      short_drama_page=FakePage())
        self.assertFalse(task.can_start(ctx))

    def test_short_drama_skips_when_reward_becomes_view_earnings(self):
        # 红包控件变成「查看收益」= 今日任务已完成，不再开始
        task = WatchShortDramaTask(max_minutes=1)
        entries = {(config.SHORT_DRAMA_TASK_TITLE,
                    "去领取"): (0, 0, 10, 10)}
        ctx = FakeCtx(FakeCenter(in_center=True, entries=entries),
                      short_drama_page=FakePage(visible=True, earnings=True))
        result = task.can_start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")


if __name__ == "__main__":
    unittest.main()
