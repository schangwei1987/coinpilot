# -*- coding: utf-8 -*-
"""看短剧任务测试：入口兼容、按集上滑、广告跳过、整部刷新与完成判断。"""
import types
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.device import Device
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.short_drama import (
    ShortDramaModule, ShortDramaView, find_continue_hint, find_episode,
    find_inline_ad, find_leave_button, find_share_panel, find_drama_cta,
    entry_kind)
from coinpilot.screen import Screen, parse_nodes
from coinpilot.apps.kuaishou.tasks.watch_short_drama import (
    _DramaState, WatchShortDramaTask)


def make_screen(*nodes, activity="com.kuaishou.nebula.app.activity.PhotoDetailActivity"):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen("com.kuaishou.nebula", activity, xml, parse_nodes(xml))


def node(text="", rid="", bounds="[0,0][100,100]", desc="", clickable=False):
    return (f'<node text="{text}" resource-id="{rid}" '
            f'class="android.widget.TextView" content-desc="{desc}" '
            f'clickable="{"true" if clickable else "false"}" bounds="{bounds}"/>')


def fake_node(text):
    return types.SimpleNamespace(text=text, desc="", bounds=(10, 10, 100, 50))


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

    def test_feed_panel_without_episode_rid_is_not_detail(self):
        # 新版信息流：第N集/全M集在 tube_tk_info_panel 里且没有 rid，
        # 还有「看全集」入口，不能当成详情页（真机 3146612633000U6 实测）
        screen = make_screen(
            node("", rid=config.SHORT_DRAMA_FEED_PANEL_RID,
                 bounds="[33,1953][712,2235]"),
            node("第1集", bounds="[110,2115][200,2226]"),
            node("全120集", bounds="[239,2115][374,2226]"),
            node("看全集", bounds="[560,2137][695,2204]"),
            activity="com.yxcorp.gifshow.HomeActivity")
        self.assertFalse(self.view().in_detail(screen))

    def test_feed_panel_without_entry_is_not_detail(self):
        # 任务进行中入口换成「完整短剧」CTA、面板内仍有无 rid 集数
        screen = make_screen(
            node("", rid=config.SHORT_DRAMA_FEED_PANEL_RID,
                 bounds="[33,1953][712,2235]"),
            node("第1集", bounds="[110,2115][200,2226]"),
            node("全120集", bounds="[239,2115][374,2226]"),
            node("观看完整短剧，继续领金币", bounds="[300,2000][800,2100]"),
            activity="com.yxcorp.gifshow.HomeActivity")
        self.assertFalse(self.view().in_detail(screen))

    def test_detail_caption_without_title_rid_is_detail(self):
        # 新版详情页没有标题 rid，靠 element_caption_label + 选集栏集数
        screen = make_screen(
            node("第2集｜女儿新生别样人生",
                 rid=config.SHORT_DRAMA_CAPTION_RID,
                 bounds="[33,2193][513,2242]"),
            node("选集 · 全120集",
                 rid="com.kuaishou.nebula:id/nasa_similar_photo_bottom_bar_title",
                 bounds="[72,2302][378,2320]"),
            activity="com.yxcorp.gifshow.detail.PhotoDetailActivity")
        self.assertTrue(self.view().in_detail(screen))
        self.assertEqual(find_episode(screen), (2, 120))

    def test_detail_title_is_detail(self):
        screen = make_screen(
            node("挖断那根杆，全村求我别走",
                 rid=config.SHORT_DRAMA_DETAIL_TITLE_RID),
            node("全59集", rid=config.SHORT_DRAMA_TOTAL_RID))
        self.assertTrue(self.view().in_detail(screen))

    def test_view_earnings_widget_marks_task_finished(self):
        view = self.view()
        earnings = make_screen(node("查看收益", bounds="[75,578][195,619]"))
        short = make_screen(node("查收益", bounds="[75,578][195,619]"))
        playing = make_screen(node("看短剧", bounds="[90,578][180,619]"))
        self.assertTrue(view.reward_finished(earnings))
        self.assertTrue(view.reward_finished(short))
        self.assertFalse(view.reward_finished(playing))

    def test_entry_supports_full_series_and_cta(self):
        view = self.view()
        full = make_screen(node("看全集", bounds="[560,2092][695,2158]"))
        cta = make_screen(node("观看完整短剧，继续领金币",
                               bounds="[300,2000][800,2100]"))
        self.assertEqual(view.entry_label(view.entry(full)), "看全集")
        self.assertEqual(view.entry_label(view.entry(cta)),
                         "观看完整短剧，继续领金币")
        self.assertTrue(view.has_entry(full))
        self.assertTrue(view.has_entry(cta))
        self.assertFalse(view.has_entry(make_screen(node("普通视频"))))
        self.assertEqual(entry_kind(view.entry(full)), "full_series")
        self.assertEqual(entry_kind(view.entry(cta)), "cta")
        self.assertEqual(entry_kind(None), "")

    def test_cta_prefers_clickable_container(self):
        # 真机按钮文字节点 clickable=false，包住它的按钮容器才是可点击节点
        screen = make_screen(
            node("", clickable=True, bounds="[0,0][1080,2268]"),
            node("观看完整短剧，继续领金币", clickable=False,
                 bounds="[119,2115][582,2226]"),
            node("", clickable=True, bounds="[33,2115][712,2226]"))
        hit = find_drama_cta(screen)
        self.assertIsNotNone(hit)
        self.assertTrue(hit.clickable)
        self.assertEqual(hit.bounds, (33, 2115, 712, 2226))

    def test_cta_real_snapshot_non_clickable_text(self):
        # 真机 3146612633000U6 快照：面板内 CTA 文字节点无 rid、不可点击
        screen = make_screen(
            node("", rid=config.SHORT_DRAMA_FEED_PANEL_RID,
                 bounds="[33,1953][712,2235]"),
            node("观看完整短剧，继续领金币",
                 bounds="[119,2115][582,2226]"),
            activity="com.yxcorp.gifshow.HomeActivity")
        hit = find_drama_cta(screen)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.bounds, (119, 2115, 582, 2226))
        self.assertEqual(entry_kind(hit), "cta")
        self.assertFalse(ShortDramaParsingTest.view().in_detail(screen))

    def test_cta_ignores_offscreen_node(self):
        screen = make_screen(
            node("观看完整短剧，继续领金币",
                 bounds="[2000,2000][3000,2100]"),
            node("查看完整短剧继续计时", bounds="[300,2000][800,2100]"))
        hit = find_drama_cta(screen)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.text, "查看完整短剧继续计时")

    def test_share_panel_detected(self):
        panel = make_screen(node("分享给朋友",
                                 rid=config.SHORT_DRAMA_SHARE_PANEL_RID))
        self.assertIsNotNone(find_share_panel(panel))
        self.assertIsNone(find_share_panel(make_screen(node("普通视频"))))

    def test_continue_hint_detected(self):
        view = self.view()
        hint = make_screen(node(config.SHORT_DRAMA_CONTINUE_HINT,
                                bounds="[300,2000][800,2100]"))
        self.assertIsNotNone(find_continue_hint(hint))
        self.assertTrue(view.has_continue_hint(hint))
        self.assertFalse(view.has_continue_hint(make_screen(node("普通视频"))))

    def test_leave_button_supports_text_variants(self):
        # 不同版本挽留弹窗按钮文案：狠心离开 / 直接退出 / 坚持离开
        for text in config.SHORT_DRAMA_LEAVE_TEXTS:
            screen = make_screen(node(text, bounds="[200,1200][800,1300]"))
            hit, label = find_leave_button(screen)
            self.assertIsNotNone(hit, text)
            self.assertEqual(label, text)
            self.assertEqual(hit.bounds, (200, 1200, 800, 1300))
        self.assertEqual(find_leave_button(make_screen(node("普通视频"))),
                         (None, ""))

    def test_leave_step_clicks_any_dialog_variant(self):
        class _Nav:
            def __init__(self, screen, normal):
                self._screen = screen
                self.device = FakeDevice(screen=screen)

                def on_click(_bounds):
                    self._screen = normal
                    self.device.screen = normal

                self.device.on_click = on_click

            def snapshot(self):
                return self._screen

        normal = make_screen(node("第1集", bounds="[60,2040][200,2100]"))
        for text in config.SHORT_DRAMA_LEAVE_TEXTS:
            screen = make_screen(
                node(config.SHORT_DRAMA_LEAVE_CONFIRM,
                     bounds="[84,833][996,932]"),
                node(text, bounds="[200,1200][800,1300]"))
            nav = _Nav(screen, normal)
            with mock.patch("coinpilot.apps.kuaishou.modules.short_drama.time.sleep"):
                self.assertTrue(ShortDramaModule().leave_step(nav))
            self.assertEqual(nav.device.clicks, 1, text)
            self.assertEqual(nav.device.backs, 0, text)

    def test_inline_ad_detection(self):
        # 普通详情页常驻的广告/推荐容器不能当成广告
        normal = make_screen(
            node("", rid="com.kuaishou.nebula:id/ad_serial_bottom_right_container",
                 bounds="[0,0][1080,600]"),
            node("",
                 rid="com.kuaishou.nebula:id/nasa_similar_advertisement_content_container",
                 bounds="[0,0][1080,600]"))
        ad = make_screen(
            node("",
                 rid="com.kuaishou.nebula.commercial_neo:id/award_video_player_container",
                 bounds="[0,0][1080,600]"))
        top_badge = make_screen(node("广告", bounds="[20,80][120,130]"))
        bottom_badge = make_screen(node("广告", bounds="[20,2100][220,2180]"))
        activity = make_screen(node("普通视频"),
                               activity="com.kuaishou.nebula.app.activity.AwardVideoPlayActivity")
        self.assertFalse(find_inline_ad(normal))
        self.assertTrue(find_inline_ad(ad))
        self.assertTrue(find_inline_ad(top_badge))
        self.assertFalse(find_inline_ad(bottom_badge))
        self.assertTrue(find_inline_ad(activity))


class FakeFeed:
    def is_visible(self):
        return False


class FakePage:
    """可脚本化的短剧页：信息流 / 详情页 / 入口 / 广告 / 完成状态。"""

    def __init__(self, visible=False, detail=False, full_series=False,
                 cta=False, title="测试短剧", current=1, total=10,
                 reward_done=False, ad=False,
                 reward_after_snapshots=None, continue_hint=False,
                 channel=True):
        self.visible = visible
        self.detail = detail
        self.full_series = full_series
        self.cta = cta
        self.title_text = title
        self.current = current
        self.total = total
        self.reward_done = reward_done
        self.ad = ad
        self.reward_after_snapshots = reward_after_snapshots
        self.continue_hint = continue_hint
        self.channel = channel
        self._snapshots = 0
        self.enter_calls = 0
        self.share_panel = False
        self.dismiss_calls = 0
        self.episode_calls = 0
        self.swipe_grants_entry = True
        self.swipe_enters_detail = False
        self.reward_after_step_out = False
        self.entry_after_step_out = None

    # 快照与识别
    def snapshot(self):
        self._snapshots += 1
        if (self.reward_after_snapshots is not None
                and self._snapshots >= self.reward_after_snapshots):
            self.reward_done = True
        return self

    def is_visible(self, screen=None):
        return self.visible

    def is_drama_page(self, screen=None):
        return self.visible or self.detail

    def in_detail(self, screen=None):
        return self.detail

    def title(self, screen=None):
        return self.title_text

    def episode(self, screen=None):
        self.episode_calls += 1
        return self.current, self.total

    def reward_finished(self, screen=None):
        return self.reward_done

    def earnings_label(self, screen=None):
        return config.SHORT_DRAMA_EARNINGS_TEXT

    def is_ad(self, screen=None):
        return self.ad

    def has_share_panel(self, screen=None):
        return self.share_panel

    def dismiss_share_panel(self):
        self.dismiss_calls += 1
        self.share_panel = False
        return True

    def has_continue_hint(self, screen=None):
        return self.continue_hint

    def is_channel(self, screen=None):
        return self.channel

    # 入口
    def entry(self, screen=None):
        if self.detail:
            return None
        if self.full_series:
            return fake_node(config.SHORT_DRAMA_FULL_SERIES_TEXT)
        if self.cta:
            return fake_node("观看完整短剧，继续领金币")
        return None

    def has_entry(self, screen=None):
        return self.entry(screen) is not None

    def entry_label(self, entry):
        return entry.text

    def entry_kind(self, entry):
        if entry is None:
            return ""
        return ("full_series"
                if entry.text == config.SHORT_DRAMA_FULL_SERIES_TEXT else "cta")

    def enter_entry(self, screen=None):
        self.enter_calls += 1
        if self.entry() is None:
            return False
        self.detail = True
        self.visible = False
        self.full_series = False
        self.cta = False
        return True

    # 动作
    def on_swipe(self):
        """上滑：详情页切下一集；信息流则回到「看全集」入口。"""
        if self.ad:
            self.ad = False
        if self.continue_hint:
            self.continue_hint = False
        if self.detail:
            self.current += 1
            if self.current > self.total:
                self.detail = False
                self.visible = True
                self.full_series = True
        elif self.swipe_enters_detail:
            self.detail = True
            self.full_series = False
            self.cta = False
            self.continue_hint = False
        elif self.swipe_grants_entry:
            self.full_series = True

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
        self.page.visible = True
        if self.page.reward_after_step_out:
            self.page.reward_done = True
        if self.page.entry_after_step_out == "full_series":
            self.page.full_series = True
        elif self.page.entry_after_step_out == "cta":
            self.page.cta = True
        return True


class FakeDevice:
    def __init__(self, page=None, on_click=None, screen=None):
        self.page = page
        self.on_click = on_click
        self.screen = screen
        self.swipes = 0
        self.clicks = 0
        self.backs = 0

    def app_current(self):
        if self.screen is None:
            return "com.kuaishou.nebula", ""
        return self.screen.pkg, self.screen.activity

    def dump(self):
        if self.screen is None:
            return "<hierarchy/>"
        return self.screen.xml

    def swipe_up(self):
        self.swipes += 1
        if self.page is not None:
            self.page.on_swipe()

    def click_bounds(self, bounds):
        self.clicks += 1
        if self.on_click is not None:
            self.on_click(bounds)

    def press_back(self):
        self.backs += 1

    def tap(self, *args):
        pass

    def window_size(self):
        return (1080, 2340)


class FakeTaskCenter:
    """任务中心替身：提供 ensure / is_task_center / find_task_row。"""

    def __init__(self, entry=True, ensure_ok=True, in_center=False):
        self.has_entry = entry
        self.ensure_ok = ensure_ok
        self.in_center = in_center
        self.ensure_calls = 0
        self.scrolls = None

    def ensure(self, timeout=None, restarts=None):
        self.ensure_calls += 1
        return self.ensure_ok

    def is_task_center(self):
        return self.in_center

    def find_task_row(self, task_key, scrolls=0, clear_popups=True):
        self.scrolls = scrolls
        if not self.has_entry:
            return None
        return types.SimpleNamespace(
            task_key=task_key,
            display_name=config.SHORT_DRAMA_TASK_TITLE,
            title=config.SHORT_DRAMA_TASK_TITLE,
            title_bounds=(10, 10, 200, 60),
            title_click_bounds=(10, 10, 200, 60),
            description="",
            button_text="去领取",
            button_bounds=(800, 10, 1000, 60),
            button_clickable=True,
        )

    def scroll_to_top(self, times=1):
        pass


class FakeCtx:
    def __init__(self, page):
        self.page = page
        self.nav = FakeNav(page)
        self.device = FakeDevice(page)
        self.center = None


def quiet():
    """把休眠/随机停顿/等待替换掉，避免测试跑真实时间。"""
    return (
        mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.time.sleep"),
        mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.pause"),
        mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.wait_until",
                   return_value=True),
        mock.patch.object(config, "SHORT_DRAMA_NEXT_TIMEOUT", 0.0),
    )


class WatchShortDramaRunTest(unittest.TestCase):
    def run_task(self, task, ctx):
        patches = quiet()
        for p in patches:
            p.start()
        try:
            return task.run(ctx)
        finally:
            for p in patches:
                p.stop()

    @staticmethod
    def task(**kwargs):
        params = dict(max_minutes=0, sample_interval=5.0,
                      episode_seconds_min=5.0, episode_seconds_max=5.0,
                      rotate_minutes_min=30.0, rotate_minutes_max=40.0,
                      swipe_delay_min=0.0, swipe_delay_max=0.0)
        params.update(kwargs)
        return WatchShortDramaTask(**params)

    def test_enters_from_full_series_and_watches_one_episode(self):
        page = FakePage(visible=True, full_series=True)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_episodes=1), ctx)

        self.assertEqual(page.enter_calls, 1)
        # 看满 5 秒后上滑下一集
        self.assertEqual(ctx.device.swipes, 1)
        self.assertEqual(page.current, 2)

    def test_enters_from_complete_drama_cta(self):
        # 任务进行中入口变成「观看完整短剧，继续领金币」，同样能进入剧集
        page = FakePage(visible=True, cta=True)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_episodes=1), ctx)

        self.assertEqual(page.enter_calls, 1)
        self.assertEqual(ctx.device.swipes, 1)

    def test_each_episode_advances_after_configured_seconds(self):
        page = FakePage(detail=True, current=1, total=20)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_episodes=3), ctx)

        # 每集都主动上滑，而不是等自然播完
        self.assertEqual(ctx.device.swipes, 3)
        self.assertEqual(page.current, 4)

    def test_stops_when_widget_shows_view_earnings(self):
        page = FakePage(detail=True, reward_done=True)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_dramas=1), ctx)

        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.nav.step_out_calls, 0)

    def test_stops_mid_episode_when_task_completes(self):
        # 观看中红包变成「查看收益」：立即结束，不退出/不切集
        page = FakePage(detail=True, reward_after_snapshots=2)
        ctx = FakeCtx(page)

        self.run_task(self.task(), ctx)

        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.nav.step_out_calls, 0)

    def test_zero_minutes_does_not_stop_on_time(self):
        # max_minutes=0 表示不限时，只按完成状态/调试上限结束
        page = FakePage(detail=True, current=1, total=20,
                        reward_after_snapshots=4)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_minutes=0), ctx)

        self.assertTrue(page.reward_done)
        self.assertGreaterEqual(ctx.device.swipes, 1)

    def test_rotates_to_next_drama_after_slice(self):
        # 本剧看够 rotate 时间 → 退出详情页并上滑刷新；max_dramas 兜底结束
        page = FakePage(detail=True, current=1, total=100)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_dramas=2,
                                rotate_minutes_min=0.01,
                                rotate_minutes_max=0.01), ctx)

        self.assertGreaterEqual(ctx.nav.step_out_calls, 1)
        self.assertGreaterEqual(ctx.device.swipes, 1)

    def test_ad_is_skipped_by_swiping_after_wait(self):
        # 广告出现在详情页之外（信息流/独立广告视频）：等 10s 后上滑跳过
        page = FakePage(visible=True, ad=True)
        ctx = FakeCtx(page)

        self.run_task(self.task(max_episodes=1, ad_skip_wait=10.0), ctx)

        self.assertFalse(page.ad)
        self.assertGreaterEqual(ctx.device.swipes, 2)
        self.assertEqual(page.enter_calls, 1)

    def test_detail_page_is_never_treated_as_ad(self):
        # 详情页常驻广告容器时，不能把正常剧集当成广告
        page = FakePage(detail=True, current=1, total=20, ad=True)
        state = _DramaState("测试短剧", 1, 20)
        task = self.task()

        self.assertIsNone(task._check(page, page, state))

    def test_persistent_ad_container_keeps_watching(self):
        # 复现真机日志：详情页一直带广告容器，但不能触发「跳过广告+返回」
        page = FakePage(detail=True, current=18, total=64)
        page.is_ad = lambda screen=None: True
        ctx = FakeCtx(page)

        self.run_task(self.task(max_episodes=2), ctx)

        self.assertEqual(ctx.device.swipes, 2)
        self.assertEqual(ctx.nav.step_out_calls, 0)
        self.assertEqual(page.current, 20)

    def test_ends_after_consecutive_no_entry(self):
        page = FakePage(visible=True)
        page.swipe_grants_entry = False
        ctx = FakeCtx(page)

        result = self.run_task(self.task(max_dead=3, max_reentries=0), ctx)

        self.assertEqual(ctx.device.swipes, 2)
        self.assertEqual(result.status.value, "blocked")
        self.assertEqual(result.reason, "连续未识别到短剧详情页")

    def test_share_panel_is_dismissed_not_left(self):
        page = FakePage(detail=True)
        page.share_panel = True
        state = _DramaState("测试短剧", 1, 10)
        task = self.task()

        self.assertIsNone(task._check(page, page, state))
        self.assertEqual(page.dismiss_calls, 1)
        self.assertEqual(state.left_marks, 0)

    def test_left_page_needs_consecutive_confirmation(self):
        page = FakePage(detail=False)
        state = _DramaState("测试短剧", 1, 10)
        task = self.task()
        confirm = config.SHORT_DRAMA_LEFT_CONFIRM

        results = [task._check(page, page, state) for _ in range(confirm)]
        self.assertEqual(results, [None] * (confirm - 1) + ["left"])

    def test_episode_change_is_reported(self):
        page = FakePage(detail=True, current=1, total=10)
        state = _DramaState("测试短剧", 1, 10)
        task = self.task()

        page.current = 2
        self.assertEqual(task._check(page, page, state), "episode")
        self.assertEqual(state.episodes, 1)

    def test_status_check_returns_to_feed_and_ends_when_done(self):
        # 详情页看不到红包控件：周期回信息流读到「查看收益」→ 任务完成
        page = FakePage(detail=True, current=1, total=100)
        page.reward_after_step_out = True
        ctx = FakeCtx(page)

        result = self.run_task(self.task(status_check_interval=0,
                                         status_check_episodes=1), ctx)

        self.assertIsNotNone(result)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(ctx.nav.step_out_calls, 1)
        self.assertEqual(page.enter_calls, 0)

    def test_status_check_reenters_whichever_entry_appears(self):
        # 周期检查未完成：按返回后入口变成 CTA，也要能重新点进去继续看
        page = FakePage(detail=True, current=1, total=100)
        page.entry_after_step_out = "cta"
        ctx = FakeCtx(page)

        result = self.run_task(self.task(max_episodes=2,
                                         status_check_interval=0,
                                         status_check_episodes=1), ctx)

        self.assertIsNotNone(result)
        self.assertEqual(ctx.nav.step_out_calls, 1)
        self.assertEqual(page.enter_calls, 1)
        self.assertEqual(page.current, 3)

    def test_ensure_feed_returns_home_from_task_center(self):
        # 返回后先落到 GrowthRnActivity：按返回回首页，不把任务中心当信息流
        page = FakePage(visible=False)
        ctx = FakeCtx(page)
        calls = {"n": 0}

        class Center:
            def is_task_center(self):
                calls["n"] += 1
                if calls["n"] == 1:
                    page.full_series = True
                    return True
                return False

        ctx.center = Center()
        task = self.task()

        self.assertTrue(task._ensure_feed(ctx, page))
        self.assertEqual(ctx.device.backs, 1)
        self.assertTrue(page.full_series)

    @staticmethod
    def _enter_detail_on_click(page):
        def click(bounds):
            page.detail = True
            page.visible = False
            page.full_series = False
            page.cta = False
            page.continue_hint = False
        return click

    def test_continue_hint_swipes_immediately_without_dead_count(self):
        # 底部提示「上滑继续观看短剧」：直接上滑继续，不计入无入口次数
        page = FakePage(visible=False, continue_hint=True)
        ctx = FakeCtx(page)
        task = self.task(max_episodes=1, max_dead=2)

        result = self.run_task(task, ctx)

        self.assertIsNotNone(result)
        self.assertEqual(result.status.value, "limit")
        self.assertFalse(page.continue_hint)
        self.assertEqual(page.enter_calls, 1)
        self.assertGreaterEqual(ctx.device.swipes, 2)

    def test_continue_hint_is_left_without_confirmation(self):
        page = FakePage(detail=False, continue_hint=True)
        state = _DramaState("测试短剧", 1, 10)
        task = self.task()

        self.assertEqual(task._check(page, page, state), "left")
        self.assertEqual(state.left_marks, 0)

    def test_reenters_channel_via_task_entry_before_giving_up(self):
        page = FakePage(visible=True, channel=True)
        page.swipe_grants_entry = False
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter()
        ctx.device.on_click = self._enter_detail_on_click(page)
        task = self.task(max_dead=2, max_reentries=1, max_episodes=1)

        result = self.run_task(task, ctx)

        self.assertEqual(result.status.value, "limit")
        self.assertGreaterEqual(ctx.center.ensure_calls, 1)
        self.assertEqual(ctx.device.clicks, 1)
        self.assertEqual(page.current, 2)

    def test_reentry_exhausted_blocks(self):
        page = FakePage(visible=True, channel=True)
        page.swipe_grants_entry = False
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter()
        task = self.task(max_dead=2, max_reentries=0)

        result = self.run_task(task, ctx)

        self.assertEqual(result.status.value, "blocked")
        self.assertEqual(result.reason, "连续未识别到短剧详情页")
        self.assertEqual(ctx.center.ensure_calls, 0)

    def test_reentry_unavailable_entry_falls_back_to_blocked(self):
        page = FakePage(visible=True, channel=True)
        page.swipe_grants_entry = False
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter(entry=False)
        task = self.task(max_dead=2, max_reentries=1)

        result = self.run_task(task, ctx)

        self.assertEqual(result.status.value, "blocked")
        self.assertEqual(ctx.center.ensure_calls, 1)

    def test_not_in_channel_waits_then_swipes_to_entry(self):
        # 落到通用信息流（不在短剧频道）：等 10 秒后上滑找入口，不立刻回任务中心
        page = FakePage(visible=False, channel=False)
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter()
        task = self.task(max_episodes=1, max_dead=5, max_reentries=1)

        result = self.run_task(task, ctx)

        self.assertEqual(result.status.value, "limit")
        self.assertEqual(page.enter_calls, 1)
        self.assertEqual(ctx.device.swipes, 2)  # 无入口上滑 + 详情页切集
        self.assertEqual(page.current, 2)
        self.assertEqual(ctx.center.ensure_calls, 0)

    def test_missing_anchor_waits_then_swipes_without_reentry(self):
        # 复现详情页内嵌广告：识别不到详情页锚点 → 等 10 秒后上滑，
        # 不把它当成「不在短剧频道」立刻回任务中心重进。
        page = FakePage(detail=False, visible=False, channel=False)
        page.swipe_grants_entry = False
        page.swipe_enters_detail = True
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter()
        task = self.task(max_episodes=1, max_dead=5, max_reentries=2,
                         ad_skip_wait=10.0)

        result = self.run_task(task, ctx)

        self.assertEqual(result.status.value, "limit")
        self.assertEqual(ctx.center.ensure_calls, 0)
        self.assertEqual(ctx.device.clicks, 0)
        self.assertEqual(page.enter_calls, 0)
        self.assertEqual(page.current, 2)

    def test_missing_anchor_leaves_and_next_after_max_dead(self):
        # 连续 max_dead 次都识别不到详情页锚点：退出当前短剧换下一部
        page = FakePage(detail=False, visible=False, channel=False)
        page.swipe_grants_entry = False
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter()
        ctx.device.on_click = self._enter_detail_on_click(page)
        task = self.task(max_episodes=1, max_dead=2, max_reentries=1)

        result = self.run_task(task, ctx)

        self.assertEqual(result.status.value, "limit")
        self.assertEqual(ctx.center.ensure_calls, 1)
        self.assertEqual(ctx.device.clicks, 1)
        self.assertEqual(page.current, 2)

    def test_leave_and_next_stays_in_channel_when_entry_present(self):
        page = FakePage(detail=True, visible=False, full_series=True)
        ctx = FakeCtx(page)
        task = self.task()
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.time.sleep"), \
             mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.pause"), \
             mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.wait_until",
                        return_value=True):
            task._leave_and_next(ctx, page)
        self.assertEqual(ctx.device.swipes, 1)
        self.assertEqual(ctx.device.clicks, 0)
        self.assertFalse(page.detail)

    def test_leave_and_next_reenters_when_no_entry(self):
        page = FakePage(detail=True, visible=False)
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter()
        ctx.device.on_click = self._enter_detail_on_click(page)
        task = self.task()
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.time.sleep"), \
             mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.pause"), \
             mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.wait_until",
                        return_value=True):
            task._leave_and_next(ctx, page)
        self.assertEqual(ctx.device.clicks, 1)
        self.assertEqual(ctx.device.swipes, 0)
        self.assertTrue(page.detail)

    def test_leave_and_next_reenters_from_task_center(self):
        page = FakePage(detail=True, visible=False)
        ctx = FakeCtx(page)
        ctx.center = FakeTaskCenter(in_center=True)
        ctx.device.on_click = self._enter_detail_on_click(page)
        task = self.task()
        with mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.time.sleep"), \
             mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.pause"), \
             mock.patch("coinpilot.apps.kuaishou.tasks.watch_short_drama.timing.wait_until",
                        return_value=True):
            task._leave_and_next(ctx, page)
        self.assertEqual(ctx.device.clicks, 1)
        self.assertEqual(ctx.device.swipes, 0)
        self.assertEqual(ctx.device.backs, 0)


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
