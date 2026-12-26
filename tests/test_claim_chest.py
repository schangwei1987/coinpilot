import re
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.video_feed import VideoFeedView
from coinpilot.apps.kuaishou.tasks.claim_chest import ClaimChestTask
from coinpilot.screen import Screen
from coinpilot.tasks.base import TaskStatus

PKG = "com.kuaishou.nebula"
HOME_ACTIVITY = "com.yxcorp.gifshow.HomeActivity"


class FakeChest:
    def __init__(self, state="countdown", response="video"):
        self.state = state
        self.response = response
        self.choice = (5, 6, 7, 8)
        self.choice_visible = False
        self.reward = False
        self.closed = 0
        self.progress = None

    def find_claim(self):
        return (1, 2, 3, 4) if self.state == "claim" else None

    def find_countdown(self):
        return "00:56 领58" if self.state == "countdown" else ""

    def claim_text(self):
        return "点击领100"

    def wait_claim_response(self):
        if self.response == "video":
            self.choice_visible = True
        return self.response

    def find_video_choice(self):
        return self.choice if self.choice_visible else None

    def reward_progress(self):
        return self.progress

    def reward_visible(self):
        return self.reward

    def close_reward(self):
        self.closed += 1
        self.reward = False
        return True


class FakeDevice:
    def __init__(self):
        self.clicks = []

    def click_bounds(self, bounds):
        self.clicks.append(bounds)


class FakeCenter:
    def __init__(self, in_center=True):
        self.in_center = in_center

    def is_task_center(self):
        return self.in_center

    def ensure(self):
        self.in_center = True
        return True


class FakeFeed:
    """按顺序返回挂件文案的假 VideoFeedView。"""

    def __init__(self, texts):
        self.texts = list(texts)
        self.index = 0
        self.swipes = 0

    def _next_text(self):
        text = self.texts[min(self.index, len(self.texts) - 1)]
        self.index += 1
        return text

    def task_pendant_text(self, screen=None):
        return screen.text if screen is not None else self._next_text()

    def task_pendant_seconds(self, screen=None):
        m = re.search(r"(\d{1,2}):(\d{2})", self.task_pendant_text(screen))
        if not m:
            return None
        return int(m.group(1)) * 60 + int(m.group(2))

    def task_pendant_done(self, screen=None):
        return self.task_pendant_text(screen).startswith("已完成")

    def task_pendant_bounds(self, screen=None):
        return (840, 903, 1080, 1143)

    def swipe_next(self):
        self.swipes += 1
        return True


class FakeNav:
    def __init__(self, chest, feed=None):
        self.chest = chest
        self.feed = feed

    def overlay(self, key):
        if key != "chest":
            raise KeyError(key)
        return self.chest

    def view(self, module_id):
        if module_id is ModuleId.VIDEO_FEED and self.feed is not None:
            return self.feed
        raise KeyError(module_id)

    def snapshot(self):
        return SimpleNamespace(text=self.feed._next_text())


class FakeDayState:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, task_key, key, default=None):
        return self.data.get(task_key, {}).get(key, default)

    def update(self, task_key, **values):
        self.data.setdefault(task_key, {}).update(values)
        return dict(self.data[task_key])


class FakeContext:
    def __init__(self, chest, feed=None, in_center=True, day_state=None):
        self.center = FakeCenter(in_center)
        self.nav = FakeNav(chest, feed)
        self.device = FakeDevice()
        self.day_state = day_state


def pendant_xml(text):
    return ("<hierarchy>"
            + f'<node text="" resource-id="{config.CHEST_VIDEO_PENDANT_CONTAINER_RID}" '
              'class="android.widget.FrameLayout" content-desc="" clickable="true" '
              'bounds="[840,903][1080,1143]"/>'
            + f'<node text="{text}" '
              f'resource-id="{config.CHEST_VIDEO_PENDANT_RID}" '
              'class="android.widget.TextView" content-desc="" clickable="false" '
              'bounds="[840,1023][1080,1143]"/>'
            + "</hierarchy>")


class StaticDevice:
    def __init__(self, xml):
        self.xml = xml

    def app_current(self):
        return PKG, HOME_ACTIVITY

    def dump(self):
        return self.xml


class StaticNav:
    def __init__(self, device):
        self.device = device
        self.overlays = SimpleNamespace(video_ring=None)

    def snapshot(self):
        return Screen.capture(self.device)


class PendantParsingTest(unittest.TestCase):
    def _feed(self, text):
        device = StaticDevice(pendant_xml(text))
        return VideoFeedView(device, StaticNav(device))

    def test_plain_mm_ss_countdown(self):
        self.assertEqual(self._feed("00:17").task_pendant_seconds(), 17)

    def test_countdown_with_prefix(self):
        self.assertEqual(self._feed("倒计时 04:55").task_pendant_seconds(), 295)

    def test_done_text(self):
        self.assertTrue(self._feed("已完成").task_pendant_done())

    def test_non_countdown_is_not_seconds(self):
        self.assertIsNone(self._feed("广告").task_pendant_seconds())

    def test_bounds_prefer_clickable_container(self):
        self.assertEqual(self._feed("00:17").task_pendant_bounds(),
                         (840, 903, 1080, 1143))


class ClaimChestTaskTest(unittest.TestCase):
    def test_waits_for_cooldown_and_claims_until_no_countdown(self):
        chest = FakeChest()
        task = ClaimChestTask()
        ctx = FakeContext(chest)
        claims = []

        def claim_one(context, chest_overlay, bounds, progress=None):
            self.assertTrue(context.center.is_task_center())
            self.assertIsNotNone(bounds)
            claims.append(True)
            chest_overlay.state = "countdown" if len(claims) == 1 else "done"
            return "claimed"

        intervals = []

        def poll_once(seconds):
            intervals.append(seconds)
            chest.state = "claim"

        with (mock.patch.object(task, "_claim_one", side_effect=claim_one),
              mock.patch("coinpilot.apps.kuaishou.tasks.claim_chest.time.sleep",
                         side_effect=poll_once) as sleep):
            task.run(ctx)

        self.assertEqual(len(claims), 2)
        self.assertEqual(intervals, [60, 60])
        self.assertEqual(sleep.call_count, len(intervals))

    def test_selects_video_reward_and_watches_video(self):
        chest = FakeChest(state="claim")
        task = ClaimChestTask()
        ctx = FakeContext(chest)

        with mock.patch.object(task, "_watch_video_reward",
                               return_value=True) as watch:
            self.assertEqual(task._claim_one(ctx, chest, (1, 2, 3, 4)),
                             "claimed")

        self.assertEqual(ctx.device.clicks, [
            (1, 2, 3, 4),
            chest.choice,
        ])
        watch.assert_called_once_with(ctx)
        # 视频分支不应关闭任何奖励弹窗：下一次点宝箱才会直接到账
        self.assertEqual(chest.closed, 0)

    def test_resumes_existing_choice_without_tapping_chest_again(self):
        chest = FakeChest()
        chest.choice_visible = True
        task = ClaimChestTask()
        ctx = FakeContext(chest)

        with mock.patch.object(task, "_watch_video_reward",
                               return_value=True) as watch:
            self.assertEqual(task._claim_one(ctx, chest), "claimed")

        self.assertEqual(ctx.device.clicks, [chest.choice])
        watch.assert_called_once_with(ctx)

    def test_direct_reward_is_closed(self):
        chest = FakeChest(state="claim", response="reward")
        task = ClaimChestTask()
        ctx = FakeContext(chest)

        self.assertEqual(task._claim_one(ctx, chest, (1, 2, 3, 4)),
                         "claimed")
        self.assertEqual(ctx.device.clicks, [(1, 2, 3, 4)])
        self.assertEqual(chest.closed, 1)

    def test_cooling_response_closes_hint_and_asks_to_retry(self):
        chest = FakeChest(state="claim", response="cooling")
        task = ClaimChestTask()
        ctx = FakeContext(chest)

        self.assertEqual(task._claim_one(ctx, chest, (1, 2, 3, 4)),
                         "cooling")
        self.assertEqual(ctx.device.clicks, [(1, 2, 3, 4)])
        self.assertEqual(chest.closed, 1)

    def test_video_watch_failure_is_not_reported_as_success(self):
        chest = FakeChest(state="claim")
        task = ClaimChestTask()
        ctx = FakeContext(chest)

        with mock.patch.object(task, "_watch_video_reward",
                               return_value=False):
            self.assertEqual(task._claim_one(ctx, chest, (1, 2, 3, 4)),
                             "failed")

    def test_watch_video_until_done_then_taps_pendant(self):
        feed = FakeFeed(["00:17", "00:16", "已完成", "已完成"])
        chest = FakeChest()
        task = ClaimChestTask()
        ctx = FakeContext(chest, feed)

        with mock.patch("coinpilot.apps.kuaishou.tasks.claim_chest.time.sleep"):
            self.assertTrue(task._watch_video_reward(ctx))

        self.assertEqual(ctx.device.clicks, [(840, 903, 1080, 1143)])

    def test_watch_video_swipes_when_countdown_stalls(self):
        feed = FakeFeed(["00:12", "00:12", "00:12", "00:12",
                         "00:12", "00:12", "00:11", "已完成", "已完成"])
        chest = FakeChest()
        task = ClaimChestTask()
        ctx = FakeContext(chest, feed)

        with mock.patch("coinpilot.apps.kuaishou.tasks.claim_chest.time.sleep"):
            self.assertTrue(task._watch_video_reward(ctx))

        self.assertEqual(feed.swipes, 1)
        self.assertEqual(ctx.device.clicks, [(840, 903, 1080, 1143)])

    def test_claim_failure_is_not_reported_as_success(self):
        chest = FakeChest()
        chest.state = "claim"
        task = ClaimChestTask()
        ctx = FakeContext(chest)

        with mock.patch.object(task, "_claim_one", return_value="failed"):
            with self.assertRaisesRegex(RuntimeError, "宝箱领取未能确认"):
                task.run(ctx)

    def test_run_returns_limited_when_no_more_chests_unconfirmed(self):
        chest = FakeChest(state="done")
        task = ClaimChestTask()
        ctx = FakeContext(chest)
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.incomplete")
        self.assertFalse(result.evidence["confirmed"])
        self.assertEqual(result.evidence["chest_total"], 20)

    def test_run_returns_done_when_daily_total_reached(self):
        chest = FakeChest(state="done")
        task = ClaimChestTask()
        day_state = FakeDayState(
            {"claim-chest": {"chest_index": 20, "chest_total": 20}})
        ctx = FakeContext(chest, day_state=day_state)
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["chest_index"], 20)

    def test_run_returns_blocked_when_task_center_unreachable(self):
        chest = FakeChest(state="claim")
        task = ClaimChestTask()
        ctx = FakeContext(chest, in_center=False)
        ctx.center.ensure = lambda: False
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "无法回到任务中心")


if __name__ == "__main__":
    unittest.main()
