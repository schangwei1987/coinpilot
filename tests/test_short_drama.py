# -*- coding: utf-8 -*-
"""看短剧任务的主循环测试：全集入口、剧终退出与进度归零。"""
import unittest
from unittest import mock

from ksauto import config
from ksauto.device import Device
from ksauto.modules import ModuleId
from ksauto.modules.short_drama import (ShortDramaView, find_episode,
                                        find_share_panel)
from ksauto.screen import Screen, parse_nodes
from ksauto.tasks.watch_short_drama import _DramaState, WatchShortDramaTask


def make_screen(*nodes):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen("com.kuaishou.nebula",
                  "com.kuaishou.nebula.app.activity.PhotoDetailActivity",
                  xml, parse_nodes(xml))


def node(text="", rid="", bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" '
            f'class="android.widget.TextView" content-desc="" '
            f'clickable="false" bounds="{bounds}"/>')


class ShortDramaParsingTest(unittest.TestCase):
    def test_parse_episode_and_total(self):
        screen = make_screen(
            node("第12集｜挖断那根杆", rid=config.SHORT_DRAMA_CAPTION_RID),
            node("全40集", rid=config.SHORT_DRAMA_TOTAL_RID, bounds="[0,0][0,0]"))
        self.assertEqual(find_episode(screen), (12, 40))

    def test_parse_total_from_feed_label(self):
        screen = make_screen(node("精彩片段·全59集", bounds="[110,2070][254,2180]"))
        self.assertEqual(find_episode(screen), (None, 59))

    def test_missing_episode_info(self):
        self.assertEqual(find_episode(make_screen(node("普通视频"))), (None, None))

    @staticmethod
    def view():
        class _Overlays:
            drama_ring = None

        class _Nav:
            overlays = _Overlays()

        return ShortDramaView(device=None, nav=_Nav())

    def test_feed_channel_is_not_detail(self):
        # 信息流底部「第1集 / 全61集」不能当成详情页
        screen = make_screen(
            node("第1集", rid=config.SHORT_DRAMA_FEED_EPISODE_RID,
                 bounds="[591,1918][712,1981]"),
            node("全61集", bounds="[242,2070][356,2180]"),
            node("看全集", bounds="[560,2092][695,2158]"))
        self.assertFalse(self.view().in_detail(screen))

    def test_detail_title_is_detail(self):
        screen = make_screen(
            node("挖断那根杆，全村求我别走",
                 rid=config.SHORT_DRAMA_DETAIL_TITLE_RID),
            node("全59集", rid=config.SHORT_DRAMA_TOTAL_RID))
        self.assertTrue(self.view().in_detail(screen))

    def test_view_earnings_widget_marks_task_finished(self):
        view = self.view()
        earnings = make_screen(node("查看收益", bounds="[75,578][195,619]"))
        playing = make_screen(node("看短剧", bounds="[90,578][180,619]"))
        self.assertTrue(view.reward_finished(earnings))
        self.assertFalse(view.reward_finished(playing))

    def test_share_panel_detected(self):
        panel = make_screen(node("分享给朋友",
                                 rid=config.SHORT_DRAMA_SHARE_PANEL_RID))
        self.assertIsNotNone(find_share_panel(panel))
        self.assertIsNone(find_share_panel(make_screen(node("普通视频"))))


class FakeDevice:
    def __init__(self):
        self.swipes = 0
        self.clicks = 0
        self.backs = 0

    def swipe_up(self):
        self.swipes += 1

    def click_bounds(self, bounds):
        self.clicks += 1

    def press_back(self):
        self.backs += 1

    def tap(self, *args):
        pass

    def window_size(self):
        return (1080, 2340)


class FakeFeed:
    def is_visible(self):
        return False


class FakePage:
    """可脚本化的短剧页：信息流 / 详情页 / 有无领金币控件。"""

    def __init__(self, visible=False, detail=False, full_series=False,
                 ring=False, title="测试短剧", episodes=((1, 2),),
                 progress_values=None, end_after_progress=None,
                 end_after_snapshots=None, reward_done=False,
                 reward_after_progress=None, reward_after_snapshots=None):
        self.visible = visible
        self.detail = detail
        self.full_series = full_series
        self.ring = ring
        self.title_text = title
        self._episodes = list(episodes)
        self._episode_calls = 0
        self._progress_values = list(progress_values or [])
        self._progress_calls = 0
        self._snapshots = 0
        self.end_after_progress = end_after_progress
        self.end_after_snapshots = end_after_snapshots
        self.end = False
        self.reward_done = reward_done
        self.reward_after_progress = reward_after_progress
        self.reward_after_snapshots = reward_after_snapshots
        self.timer_cap = False
        self.cta = False
        self.enter_calls = 0
        self.tap_cta_calls = 0
        self.tap_center_calls = 0
        self.share_panel = False
        self.dismiss_calls = 0

    # 快照与识别
    def snapshot(self):
        self._snapshots += 1
        if (self.end_after_snapshots is not None
                and self._snapshots >= self.end_after_snapshots):
            self.end = True
        if (self.reward_after_snapshots is not None
                and self._snapshots >= self.reward_after_snapshots):
            self.reward_done = True
        return self

    def is_visible(self, screen=None):
        return self.visible

    def has_widget(self, screen=None):
        return self.ring

    def in_detail(self, screen=None):
        return self.detail

    def is_drama_page(self, screen=None):
        return self.visible or self.detail

    def title(self, screen=None):
        return self.title_text

    def episode(self, screen=None):
        index = min(self._episode_calls, len(self._episodes) - 1)
        self._episode_calls += 1
        return self._episodes[index]

    def end_hint(self, screen=None):
        return self.end

    def timer_capped(self, screen=None):
        return self.timer_cap

    def reward_finished(self, screen=None):
        return self.reward_done

    # 分享浮层
    def has_share_panel(self, screen=None):
        return self.share_panel

    def dismiss_share_panel(self):
        self.dismiss_calls += 1
        self.share_panel = False
        return True

    # 进度
    def bounds(self, screen=None):
        return (0, 0, 100, 100) if self.ring else None

    def progress(self, bounds=None, screen=None):
        self._progress_calls += 1
        if (self.end_after_progress is not None
                and self._progress_calls >= self.end_after_progress):
            self.end = True
        if (self.reward_after_progress is not None
                and self._progress_calls >= self.reward_after_progress):
            self.reward_done = True
        if not self._progress_values:
            return 0
        if len(self._progress_values) == 1:
            return self._progress_values[0]
        return self._progress_values.pop(0)

    # 动作
    def has_full_series(self, screen=None):
        return self.full_series and not self.detail

    def enter_full_series(self, screen=None):
        self.enter_calls += 1
        self.detail = True
        self.full_series = False
        self.visible = False
        return True

    def has_cta(self, screen=None):
        return self.cta

    def tap_cta(self, screen=None):
        self.tap_cta_calls += 1
        return True

    def tap_center(self):
        self.tap_center_calls += 1

    def wait_detail(self, timeout=None):
        return self.detail

    def wait_left_detail(self, timeout=None):
        return not self.detail


class FakeNav:
    def __init__(self, page):
        self.page = page
        self.overlays = None
        self.step_out_calls = 0

    def view(self, module_id):
        if module_id is ModuleId.SHORT_DRAMA:
            return self.page
        return FakeFeed()

    def step_out(self, module_id):
        self.step_out_calls += 1
        self.page.detail = False
        self.page.visible = False
        return True


class SwipeDevice(FakeDevice):
    """上滑后回到信息流，并让当前视频重新出现「看全集」。"""

    def __init__(self, page):
        super().__init__()
        self.page = page

    def swipe_up(self):
        super().swipe_up()
        self.page.detail = False
        self.page.visible = True
        self.page.full_series = True


class FakeCtx:
    def __init__(self, page, device=None):
        self.page = page
        self.nav = FakeNav(page)
        self.device = device or FakeDevice()
        self.center = None


def quiet(end_wait=0.0, max_stall_rounds=5, series_max_wait=0.0):
    """把等待/休眠/随机停顿替换掉，避免测试跑真实时间。"""
    return (
        mock.patch("ksauto.tasks.watch_short_drama.time.sleep"),
        mock.patch("ksauto.sampler.time.sleep"),
        mock.patch("ksauto.tasks.watch_short_drama.timing.pause"),
        mock.patch("ksauto.tasks.watch_short_drama.timing.wait_until",
                   return_value=True),
        mock.patch.object(config, "SHORT_DRAMA_END_WAIT", end_wait),
        mock.patch.object(config, "SHORT_DRAMA_MAX_STALL_ROUNDS",
                          max_stall_rounds),
        mock.patch.object(config, "SHORT_DRAMA_SERIES_MAX_WAIT",
                          series_max_wait),
        mock.patch.object(config, "SHORT_DRAMA_WATCH_INTERVAL", 0.0),
    )


class TwoDramaPage(FakePage):
    """每部短剧都从信息流「看全集」进入，进入后重置集数脚本。"""

    def __init__(self):
        super().__init__(visible=True, full_series=True, ring=False,
                         episodes=((1, 1),))
        self.enter_calls = 0

    def title(self, screen=None):
        # 每部短剧标题不同：任务按标题区分「续看」和「下一部」
        return f"测试短剧{max(1, self.enter_calls)}"

    def enter_full_series(self, screen=None):
        self._episode_calls = 0
        self.enter_calls += 1
        self.detail = True
        self.full_series = False
        self.visible = False
        return True


class WatchShortDramaRunTest(unittest.TestCase):
    def run_task(self, task, ctx, **kwargs):
        patches = quiet(**kwargs)
        for p in patches:
            p.start()
        try:
            task.run(ctx)
        finally:
            for p in patches:
                p.stop()

    def test_ends_after_consecutive_no_full_series(self):
        task = WatchShortDramaTask(max_minutes=0, max_dead=3,
                                   swipe_delay_min=0, swipe_delay_max=0)
        ctx = FakeCtx(FakePage(visible=True, full_series=False))

        self.run_task(task, ctx)

        # 第 1、2 次没有「看全集」后各上滑一次；第 3 次达到上限直接结束
        self.assertEqual(ctx.device.swipes, 2)

    def test_enters_full_series_and_watches_to_end(self):
        task = WatchShortDramaTask(max_minutes=0, max_dramas=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        page = FakePage(visible=True, full_series=True, ring=False,
                        episodes=((1, 2), (2, 2)))
        ctx = FakeCtx(page)

        self.run_task(task, ctx)

        self.assertEqual(page.enter_calls, 1)
        self.assertFalse(page.detail)
        self.assertEqual(ctx.nav.step_out_calls, 1)
        # 剧终退出详情页后上滑一次，接着由 max_dramas 结束
        self.assertEqual(ctx.device.swipes, 1)

    def test_follows_episodes_and_ignores_progress_ring(self):
        # 不读进度弧：只等「第N集」自然推进，最后在最后一集播完后退出。
        task = WatchShortDramaTask(max_minutes=0, max_dramas=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        page = FakePage(detail=True, ring=True,
                        episodes=((1, 3), (2, 3), (3, 3)))
        ctx = FakeCtx(page)

        self.run_task(task, ctx)

        self.assertEqual(page.enter_calls, 0)
        self.assertEqual(page._progress_calls, 0)
        # 只有剧终退出详情页后的那次上滑
        self.assertEqual(ctx.device.swipes, 1)
        self.assertEqual(ctx.nav.step_out_calls, 1)

    def test_stops_when_widget_shows_view_earnings(self):
        # 红包控件已经是「查看收益」：任务直接结束，不再进详情/上滑
        task = WatchShortDramaTask(max_minutes=0, max_dramas=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        page = FakePage(detail=True, reward_done=True)
        ctx = FakeCtx(page)

        self.run_task(task, ctx)

        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.nav.step_out_calls, 0)

    def test_stops_mid_drama_when_widget_becomes_view_earnings(self):
        # 观看中途红包变成「查看收益」：立即结束，不退出/不切下一部
        task = WatchShortDramaTask(max_minutes=0, max_dramas=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        page = FakePage(detail=True, episodes=((1, 5),),
                        reward_after_snapshots=3)
        ctx = FakeCtx(page)

        self.run_task(task, ctx)

        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.nav.step_out_calls, 0)

    def test_timer_cap_clicks_cta_without_switching(self):
        task = WatchShortDramaTask(max_minutes=0, max_dramas=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        page = FakePage(detail=True, episodes=((1, 2), (2, 2)))
        page.timer_cap = True
        ctx = FakeCtx(page)

        self.run_task(task, ctx)

        self.assertGreaterEqual(page.tap_cta_calls, 1)
        self.assertEqual(ctx.device.swipes, 1)

    def test_loops_to_next_drama_full_series(self):
        # 看完一部 → 退出详情 → 上滑下一部 → 再点「看全集」
        task = WatchShortDramaTask(max_minutes=0, max_dramas=2,
                                   swipe_delay_min=0, swipe_delay_max=0)
        page = TwoDramaPage()
        ctx = FakeCtx(page, device=SwipeDevice(page))

        self.run_task(task, ctx)

        self.assertEqual(page.enter_calls, 2)
        self.assertEqual(ctx.device.swipes, 2)

    def test_share_panel_is_dismissed_not_left(self):
        # 分享浮层盖住了详情页锚点，但不是离开详情页：点掉后继续看
        task = WatchShortDramaTask(max_minutes=0)
        page = FakePage(detail=False)
        page.share_panel = True
        state = _DramaState("测试短剧", 1, 10)

        self.assertIsNone(task._check(page, page, state))
        self.assertEqual(page.dismiss_calls, 1)
        self.assertEqual(state.left_marks, 0)

    def test_left_page_needs_consecutive_confirmation(self):
        # 单次转场读不到锚点不算离开；连续 N 次才认定本集播完
        task = WatchShortDramaTask(max_minutes=0)
        page = FakePage(detail=False)
        state = _DramaState("测试短剧", 1, 10)
        confirm = config.SHORT_DRAMA_LEFT_CONFIRM

        results = [task._check(page, page, state) for _ in range(confirm)]
        self.assertEqual(results, [None] * (confirm - 1) + ["left_page"])

    def test_zero_minutes_means_unlimited(self):
        task = WatchShortDramaTask(max_minutes=0, max_dramas=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        self.assertEqual(task.max_minutes, 0)
        page = FakePage(visible=True, full_series=True, episodes=((1, 1),))
        ctx = FakeCtx(page)

        self.run_task(task, ctx)

        self.assertEqual(ctx.device.swipes, 1)


class DeviceGestureTest(unittest.TestCase):
    """点击/上滑必须走 adb：u2 注入的手势在快手播放页会变成长按/分享浮层。"""

    def make_device(self, adb_side_effect=None):
        device = Device.__new__(Device)
        device._u2 = mock.Mock()
        device._adb_shell = mock.Mock(return_value="",
                                      side_effect=adb_side_effect)
        return device

    def test_swipe_prefers_adb_input_swipe(self):
        device = self.make_device()
        device.swipe(10, 20, 30, 40, duration=0.3)
        device._adb_shell.assert_called_once_with(
            ["input", "swipe", "10", "20", "30", "40", "300"])
        device._u2.swipe.assert_not_called()

    def test_swipe_falls_back_to_u2(self):
        device = self.make_device(adb_side_effect=RuntimeError("adb down"))
        device.swipe(10, 20, 30, 40, duration=0.3)
        device._u2.swipe.assert_called_once_with(
            10, 20, 30, 40, duration=0.3)

    def test_tap_prefers_adb_input_tap(self):
        device = self.make_device()
        device.tap(10, 20)
        device._adb_shell.assert_called_once_with(["input", "tap", "10", "20"])
        device._u2.click.assert_not_called()

    def test_tap_falls_back_to_u2(self):
        device = self.make_device(adb_side_effect=RuntimeError("adb down"))
        device.tap(10, 20)
        device._u2.click.assert_called_once_with(10, 20)


if __name__ == "__main__":
    unittest.main()
