# -*- coding: utf-8 -*-
"""连续签到X天得X元：任务行解析、状态判断与点击标题完成签到测试。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.overlays.daily_task_entry import (
    DailyTaskEntryOverlay, title_click_bounds)
from coinpilot.apps.kuaishou.tasks import continuous_signin
from coinpilot.apps.kuaishou.tasks.continuous_signin import ContinuousSigninTask
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskStatus,
                                  TaskUnavailableError)

PKG = "com.kuaishou.nebula"
HOME_ACT = "com.yxcorp.gifshow.HomeActivity"


def node(text="", desc="", cls="android.widget.TextView", clickable=False,
         bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def make_screen(*nodes):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(PKG, HOME_ACT, xml, parse_nodes(xml))


def signin_row_xml(signed=False, title="连续签到14天得0.1元", desc=None,
                   button=None, include_button=True):
    if signed:
        desc = "12.4-12.17 | 已签到12/14天" if desc is None else desc
        button = "查看日历" if button is None else button
    else:
        desc = "12.4-12.17 | 点击领取今天奖励" if desc is None else desc
        button = "立即签到" if button is None else button
    parts = (
        node(title, desc=f"{title}&lt;font color='#000000'&gt;得0.1元&lt;/font&gt;",
             bounds="[165,1218][589,1277]")
        + node(desc, bounds="[165,1284][608,1336]")
    )
    if include_button:
        parts += (
            node("", desc=button, cls="android.view.ViewGroup", clickable=True,
                 bounds="[852,1231][1039,1324]")
            + node(button, bounds="[880,1256][1012,1300]")
        )
    return parts


def signin_screen(signed=False, title="连续签到14天得0.1元", **row_kwargs):
    return make_screen(
        node("任务中心", bounds="[104,169][288,231]"),
        node("看广告得金币", bounds="[165,800][429,859]"),
        signin_row_xml(signed=signed, title=title, **row_kwargs),
        node("刷广告视频赚金币", bounds="[165,1500][517,1559]"),
    )


class FakeCenter:
    def __init__(self, in_center=True):
        self.in_center = in_center
        self.scrolls = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self):
        return True

    def scroll_to_top(self, times=1):
        self.scrolls += times

    def scroll_up_once(self):
        self.scrolls += 1

    def find_task_rows(self, task_key, screen=None):
        return DailyTaskEntryOverlay(None).find_rows_by_rule(
            task_title_rule(task_key), task_key, "连续签到X天得X元",
            screen=screen)


class FakeNav:
    def __init__(self, screens):
        self.screens = list(screens)
        self.index = 0
        self.snapshots = 0

    def snapshot(self):
        self.snapshots += 1
        return self.screens[min(self.index, len(self.screens) - 1)]

    def advance(self):
        self.index = min(self.index + 1, len(self.screens) - 1)


class SequentialNav:
    """每次 snapshot 依次返回下一张屏幕，用于验证重抓快照恢复。"""

    def __init__(self, screens):
        self.screens = list(screens)
        self.index = 0
        self.snapshots = 0

    def snapshot(self):
        self.snapshots += 1
        screen = self.screens[min(self.index, len(self.screens) - 1)]
        self.index = min(self.index + 1, len(self.screens) - 1)
        return screen


class FakeDevice:
    def __init__(self, nav=None):
        self.nav = nav
        self.clicks = []

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.nav is not None:
            self.nav.advance()


def signin_rows(screen):
    return DailyTaskEntryOverlay(None).find_rows_by_rule(
        task_title_rule("continuous-signin"), "continuous-signin",
        "连续签到X天得X元", screen=screen)


def video_pending_screen():
    return signin_screen(
        title="连续签到14天得5.4元",
        desc="12.5-12.18 | 看视频2分钟领取今天奖励",
        button="去看视频")


class FakeFeed:
    """按调用顺序返回挂件文案；用尽后保持最后一条。"""

    def __init__(self, texts, done_after_swipe=False):
        self.texts = list(texts)
        self.index = 0
        self.swipes = 0
        self.done_after_swipe = done_after_swipe

    def task_pendant_text(self, screen=None):
        if not self.texts:
            return ""
        text = self.texts[min(self.index, len(self.texts) - 1)]
        self.index += 1
        return text

    def swipe_next(self):
        self.swipes += 1
        if self.done_after_swipe:
            self.texts = ["已完成"]
            self.index = 0
        return True

    def is_visible(self):
        return True


class VideoNav(FakeNav):
    def __init__(self, screens, feed):
        super().__init__(screens)
        self.feed = feed

    def view(self, module_id):
        if module_id is ModuleId.VIDEO_FEED:
            return self.feed
        return None


class VideoCenter(FakeCenter):
    def __init__(self, nav, video_index, after_video_index):
        super().__init__(True)
        self.nav = nav
        self.video_index = video_index
        self.after_video_index = after_video_index

    def ensure(self):
        if self.nav.index == self.video_index:
            self.nav.index = self.after_video_index
        return True


class ContinuousSigninParsingTest(unittest.TestCase):
    def test_find_pending_row_by_title_prefix(self):
        rows = signin_rows(signin_screen())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.title, "连续签到14天得0.1元")
        self.assertEqual(row.title_bounds, (165, 1218, 589, 1277))
        self.assertEqual(row.description,
                         "12.4-12.17 | 点击领取今天奖励")
        self.assertEqual(row.button_text, "立即签到")
        self.assertEqual(row.button_bounds, (852, 1231, 1039, 1324))
        self.assertTrue(ContinuousSigninTask._is_pending(row))

    def test_find_signed_row_is_not_pending(self):
        rows = signin_rows(signin_screen(signed=True))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.description, "12.4-12.17 | 已签到12/14天")
        self.assertEqual(row.button_text, "查看日历")
        self.assertFalse(ContinuousSigninTask._is_pending(row))
        self.assertEqual(ContinuousSigninTask._row_state(row), "done")

    def test_matches_any_title_with_prefix(self):
        screen = make_screen(
            signin_row_xml(title="连续签到14天得5.4元"),
            node("连续打卡白拿新款手机", bounds="[165,1700][605,1759]"),
        )
        rows = signin_rows(screen)
        self.assertEqual([r.title for r in rows], ["连续签到14天得5.4元"])

    def test_ad_reward_description_with_pending_button_is_pending(self):
        # 201 设备今天：描述变成「看广告领取今天奖励」，按钮仍是「立即签到」
        screen = signin_screen(desc="12.4-12.17 | 看广告领取今天奖励")
        rows = signin_rows(screen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].description,
                         "12.4-12.17 | 看广告领取今天奖励")
        self.assertEqual(rows[0].button_text, "立即签到")
        self.assertEqual(ContinuousSigninTask._row_state(rows[0]), "pending")
        self.assertTrue(ContinuousSigninTask._is_pending(rows[0]))

    def test_missing_button_is_unknown_not_pending_or_done(self):
        # 半成品快照：标题/描述已渲染但右侧按钮没配对出来
        screen = signin_screen(desc="12.4-12.17 | 看广告领取今天奖励",
                               include_button=False)
        rows = signin_rows(screen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(ContinuousSigninTask._row_state(rows[0]), "unknown")
        self.assertFalse(ContinuousSigninTask._is_pending(rows[0]))

    def test_video_button_on_complete_row_is_pending_video(self):
        # 2026-12-18 实测：待领取按钮变为「去看视频」，行是完整的
        screen = signin_screen(
            title="连续签到14天得5.4元",
            desc="12.5-12.18 | 看视频2分钟领取今天奖励",
            button="去看视频")
        rows = signin_rows(screen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].title, "连续签到14天得5.4元")
        self.assertEqual(rows[0].button_text, "去看视频")
        self.assertEqual(ContinuousSigninTask._row_state(rows[0]),
                         "pending_video")

    def test_undefined_button_on_complete_row_is_unsupported(self):
        screen = signin_screen(button="去种树")
        rows = signin_rows(screen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(ContinuousSigninTask._row_state(rows[0]),
                         "unsupported")

    def test_title_variant_falls_back_to_prefix_when_button_paired(self):
        # 标题不再是「连续签到X天得X元」时，有右侧按钮仍可作为兜底识别
        screen = signin_screen(title="连续签到7天领3元")
        rows = signin_rows(screen)
        self.assertEqual(len(rows), 1)
        self.assertEqual(ContinuousSigninTask._row_state(rows[0]), "pending")

    def test_title_variant_without_button_is_not_a_candidate(self):
        # 标题既不符合主正则又没配对到右侧按钮时，不当作任务行
        screen = make_screen(
            node("连续签到7天领3元", bounds="[165,1218][589,1277]"))
        self.assertEqual(signin_rows(screen), [])


class ContinuousSigninTaskTest(unittest.TestCase):
    def make_ctx(self, screens, in_center=True):
        nav = FakeNav(screens)
        device = FakeDevice(nav)
        center = FakeCenter(in_center)
        return SimpleNamespace(device=device, center=center, nav=nav)

    def test_can_start_when_pending_visible(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen()])
        self.assertTrue(task.can_start(ctx))

    def test_can_start_returns_done_when_signed_visible(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen(signed=True)])
        result = task.can_start(ctx)
        self.assertEqual(result.status.value, "done")
        self.assertEqual(result.code, "done.already_done")

    def test_can_start_waits_for_scroll_when_row_offscreen(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([make_screen(node("任务中心"))])
        self.assertTrue(task.can_start(ctx))

    def test_can_start_requires_task_center(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen()], in_center=False)
        self.assertFalse(task.can_start(ctx))

    def test_run_clicks_title_left_and_verifies_signed(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen(), signin_screen(signed=True)])

        self.assertTrue(task.start(ctx))
        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [
            title_click_bounds((165, 1218, 589, 1277)),
        ])
        self.assertEqual(ctx.device.clicks[0], (165, 1218, 334, 1277))

    def test_already_signed_start_does_not_click(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([signin_screen(signed=True)])

        self.assertTrue(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已签到")
        self.assertEqual(result.evidence.get("title"), "连续签到14天得0.1元")
        self.assertEqual(ctx.device.clicks, [])

    def test_undefined_action_fails_terminally_without_clicking(self):
        task = ContinuousSigninTask(poll_interval=0, state_retries=0)
        ctx = self.make_ctx([signin_screen(button="去种树")])

        self.assertTrue(task.can_start(ctx))
        self.assertIsNone(task.is_done(ctx))
        with self.assertRaises(TaskFailedError) as raised:
            task.start(ctx)
        self.assertIn("去种树", raised.exception.reason)
        self.assertEqual(raised.exception.evidence.get("button"), "去种树")
        self.assertEqual(ctx.device.clicks, [])

    def test_run_returns_failed_when_action_becomes_undefined(self):
        task = ContinuousSigninTask(
            action_timeout=0.01, poll_interval=0.005, max_attempts=2)
        ctx = self.make_ctx([
            signin_screen(),
            signin_screen(button="去种树"),
        ])
        self.assertTrue(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertIn("去种树", result.reason)
        self.assertEqual(len(ctx.device.clicks), 1)

    def test_missing_entry_raises_unavailable(self):
        task = ContinuousSigninTask(entry_scrolls=0, poll_interval=0)
        ctx = self.make_ctx([
            make_screen(node("任务中心", bounds="[104,169][288,231]"),
                        node("看广告得金币", bounds="[165,800][429,859]")),
        ])
        with self.assertRaises(TaskUnavailableError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(ctx.device.clicks, [])

    def test_is_done_reads_signed_state(self):
        task = ContinuousSigninTask()
        self.assertTrue(task.is_done(
            self.make_ctx([signin_screen(signed=True)])))
        self.assertFalse(task.is_done(
            self.make_ctx([signin_screen()])))
        self.assertIsNone(task.is_done(
            self.make_ctx([make_screen(node("任务中心"))])))

    def test_ad_reward_description_is_still_clicked(self):
        task = ContinuousSigninTask()
        ctx = self.make_ctx([
            signin_screen(desc="12.4-12.17 | 看广告领取今天奖励"),
            signin_screen(signed=True),
        ])
        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            title_click_bounds((165, 1218, 589, 1277)),
        ])

    def test_partial_snapshot_is_not_treated_as_done(self):
        task = ContinuousSigninTask(poll_interval=0, state_retries=1)
        ctx = self.make_ctx([
            signin_screen(desc="12.4-12.17 | 看广告领取今天奖励",
                          include_button=False),
        ])
        self.assertTrue(task.can_start(ctx))
        self.assertFalse(task.start(ctx))
        self.assertFalse(task._already_done)
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_unknown_recovers_after_resnapshot(self):
        task = ContinuousSigninTask(poll_interval=0, state_retries=1)
        nav = SequentialNav([
            signin_screen(desc="12.4-12.17 | 看广告领取今天奖励",
                          include_button=False),
            signin_screen(desc="12.4-12.17 | 看广告领取今天奖励"),
        ])
        device = FakeDevice(nav)
        ctx = SimpleNamespace(device=device, center=FakeCenter(), nav=nav)
        self.assertTrue(task.start(ctx))
        self.assertIsNotNone(task._row)
        self.assertEqual(task._row.button_text, "立即签到")

    def test_popup_title_without_button_is_not_done(self):
        # 任务中心入口弹窗标题同样以「连续签到」开头且符合标题格式
        popup = make_screen(
            node("任务中心", bounds="[104,169][288,231]"),
            node("连续签到14天得0.1元", bounds="[165,1218][589,1277]"),
        )
        task = ContinuousSigninTask(poll_interval=0, state_retries=1)
        ctx = self.make_ctx([popup])
        self.assertIsNone(task.is_done(ctx))
        self.assertTrue(task.can_start(ctx))
        self.assertFalse(task.start(ctx))
        self.assertFalse(task._already_done)
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_done_mixed_with_unknown_is_not_treated_as_done(self):
        screen = make_screen(
            node("任务中心", bounds="[104,169][288,231]"),
            signin_row_xml(signed=True),
            node("连续签到14天得0.1元", bounds="[165,1800][589,1859]"),
        )
        task = ContinuousSigninTask(poll_interval=0, state_retries=1)
        ctx = self.make_ctx([screen])
        self.assertIsNone(task.is_done(ctx))
        self.assertTrue(task.can_start(ctx))
        self.assertFalse(task.start(ctx))
        self.assertFalse(task._already_done)

    def test_unknown_after_click_is_not_treated_as_signed(self):
        task = ContinuousSigninTask(
            action_timeout=0.01, poll_interval=0.005, max_attempts=1)
        ctx = self.make_ctx([
            signin_screen(),
            signin_screen(include_button=False),
        ])
        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(len(ctx.device.clicks), 1)

    def make_video_ctx(self, screens, feed):
        nav = VideoNav(screens, feed)
        device = FakeDevice(nav)
        center = VideoCenter(nav, video_index=1, after_video_index=2)
        return SimpleNamespace(device=device, center=center, nav=nav)

    def test_watch_video_clicks_button_and_verifies_signed(self):
        feed = FakeFeed(["倒计时 00:05", "已完成"])
        ctx = self.make_video_ctx([
            video_pending_screen(),
            make_screen(node("任务中心")),
            signin_screen(
                title="连续签到14天得5.4元",
                signed=True,
                desc="12.5-12.18 | 已签到1/14天",
                button="查看日历"),
        ], feed)
        task = ContinuousSigninTask()

        self.assertTrue(task.can_start(ctx))
        self.assertTrue(task.start(ctx))
        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "看视频签到完成")
        self.assertEqual(len(ctx.device.clicks), 1)
        # 点的是右侧「去看视频」按钮，不是标题左侧
        self.assertEqual(ctx.device.clicks[0], (852, 1231, 1039, 1324))

    def test_watch_video_then_clicks_title_to_claim(self):
        # 真机实测：看完视频后行先变成「立即签到」，还要再点标题领取
        feed = FakeFeed(["已完成"])
        ctx = self.make_video_ctx([
            video_pending_screen(),
            make_screen(node("任务中心")),
            signin_screen(
                title="连续签到14天得5.4元",
                desc="12.5-12.18 | 点击领取今天奖励",
                button="立即签到"),
            signin_screen(title="连续签到14天得5.4元", signed=True),
        ], feed)
        task = ContinuousSigninTask()

        self.assertTrue(task.start(ctx))
        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "看视频签到完成")
        self.assertEqual(len(ctx.device.clicks), 2)
        self.assertEqual(ctx.device.clicks[0], (852, 1231, 1039, 1324))
        self.assertEqual(ctx.device.clicks[1],
                         title_click_bounds((165, 1218, 589, 1277)))

    def test_watch_video_stalls_then_swipes(self):
        feed = FakeFeed(["00:05"], done_after_swipe=True)
        ctx = self.make_video_ctx([
            video_pending_screen(),
            make_screen(node("任务中心")),
            signin_screen(title="连续签到14天得5.4元", signed=True),
        ], feed)
        task = ContinuousSigninTask()
        with mock.patch.object(
                continuous_signin.config,
                "CONTINUOUS_SIGNIN_VIDEO_SAMPLE_INTERVAL", 0), \
                mock.patch.object(
                    continuous_signin.config,
                    "CONTINUOUS_SIGNIN_VIDEO_SWIPE_WAIT", 0), \
                mock.patch.object(
                    continuous_signin.config,
                    "CONTINUOUS_SIGNIN_VIDEO_STALL_POLLS", 2):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(feed.swipes, 1)

    def test_watch_video_missing_pendant_blocks(self):
        feed = FakeFeed([""])
        ctx = self.make_video_ctx([
            video_pending_screen(),
            make_screen(node("任务中心")),
            signin_screen(signed=True),
        ], feed)
        task = ContinuousSigninTask()
        with mock.patch.object(
                continuous_signin.config,
                "CONTINUOUS_SIGNIN_VIDEO_ENTER_TIMEOUT", 0):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertIn("未检测到视频任务挂件", result.reason)
        self.assertEqual(len(ctx.device.clicks), 1)

    def test_watch_video_then_undefined_action_fails(self):
        feed = FakeFeed(["已完成"])
        ctx = self.make_video_ctx([
            video_pending_screen(),
            make_screen(node("任务中心")),
            signin_screen(title="连续签到14天得5.4元", button="去种树"),
        ], feed)
        task = ContinuousSigninTask()

        self.assertTrue(task.start(ctx))
        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertIn("去种树", result.reason)


if __name__ == "__main__":
    unittest.main()
