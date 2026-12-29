"""金币大挑战流程和编排的安全条件测试。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageDraw

from coinpilot.apps.kuaishou import spec
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.tasks.gold_challenge import (
    GoldChallengeBlockedError, GoldChallengeStageError, GoldChallengeTask,
    _claim_button_bounds, _daily_completed, _is_gold_challenge_page,
    _signup_button_bounds, _today_progress, _video_countdown_seconds,
    _video_progress, _video_wait_budget)
from coinpilot.apps.kuaishou.tasks.registry import TASK_SPECS
from coinpilot.tasks.registry import build_task
from coinpilot.apps.kuaishou.overlays.daily_task_entry import (
    DailyTaskEntryOverlay)
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.plan import load_plan
from coinpilot.screen import Node, Screen
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError


class FakeCenter:
    def __init__(self, in_center=True):
        self.in_center = in_center
        self.scrolls = 0

    def is_task_center(self):
        return self.in_center

    def scroll_to_top(self):
        self.scrolls += 1

    def scroll_up_once(self):
        self.scrolls += 1

    def find_task_rows(self, task_key, screen=None):
        return DailyTaskEntryOverlay(None).find_rows_by_rule(
            task_title_rule(task_key), task_key, task_key, screen=screen)


class SettlingCenter(FakeCenter):
    """模拟 TaskCenter：命中入口后返回标题居中后的新快照。"""

    def __init__(self, settled_screen):
        super().__init__()
        self.settled_screen = settled_screen
        self.settle_calls = []

    def settle_title_screen(self, title, screen=None):
        self.settle_calls.append((title, screen))
        return self.settled_screen


class FakeDevice:
    def __init__(self, serial, *, image=None, fail_click=False):
        self.serial = serial
        self.image = image
        self.clicks = []
        self.fail_click = fail_click
        self.backs = 0
        self.swipes = 0

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.fail_click:
            raise RuntimeError("click result uncertain")

    def screenshot(self):
        return self.image

    def press_back(self):
        self.backs += 1

    def swipe_up(self):
        self.swipes += 1


class FakeCloseButton:
    def __init__(self, candidates=()):
        self.candidates = list(candidates)
        self.clicks = []

    def find(self, kinds=None):
        if self.candidates:
            return self.candidates.pop(0)
        return None

    def click(self, candidate):
        self.clicks.append(candidate)


class FakeAd:
    def __init__(self, visible=True):
        self.visible = visible

    def is_visible(self):
        return self.visible


class FakeClock:
    """用 mock 替换 gold_challenge 里的 time.monotonic/sleep。"""

    def __init__(self, start=1000.0):
        self.now = start

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.0, float(seconds))


class FakeNav:
    def __init__(self, screens, close_candidates=(), ad=None):
        self.screens = list(screens)
        self.snapshots = 0
        self.ensures = []
        self.ad = ad
        self.overlays = SimpleNamespace(
            close_button=FakeCloseButton(close_candidates))

    def snapshot(self):
        self.snapshots += 1
        if len(self.screens) > 1:
            return self.screens.pop(0)
        return self.screens[0]

    def ensure(self, module_id):
        self.ensures.append(module_id)
        return True

    def view(self, module_id):
        if module_id is ModuleId.AD_VIDEO:
            return self.ad
        return None


def event_screen(nodes=(), *, activity="com.kwai.kds.krn.api.page.KwaiRnActivity",
                 extra_text=""):
    """活动页快照：标题「金币大挑战」是图片 logo，无障碍树里没有该文本。"""
    nodes = tuple(nodes)
    if extra_text:
        nodes += (Node(text=extra_text),)
    return Screen(
        spec.APP_PACKAGE, activity,
        "<hierarchy>"
        + '<node text="报名后，完成5日挑战任务，瓜分金币奖池" />'
        + '<node text="1226期金币奖池" />'
        + "</hierarchy>",
        nodes)


def changed_subtitle_event_screen(nodes=()):
    """复现真机：报名后页面出现「投入金币后…」，顶部标题仍是图片 logo。"""
    return Screen(
        spec.APP_PACKAGE, "com.kwai.kds.krn.api.page.KwaiRnActivity",
        "<hierarchy>"
        + '<node text="投入金币后，未完成挑战失去瓜分资格" />'
        + '<node text="1226期金币奖池" />'
        + "</hierarchy>",
        tuple(nodes))


def task_center_screen(action, title=spec.GOLD_CHALLENGE_TASK_TITLE):
    return Screen(
        spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
        "<hierarchy>任务中心</hierarchy>",
        (
            Node(text=title, bounds=(165, 960, 385, 1019)),
            Node(text=action, bounds=(822, 960, 930, 1019)),
        ))


def make_context(task, *, action=spec.GOLD_CHALLENGE_SIGNUP_TEXT,
                 serial="192.168.43.250:5555",
                 screens=None, image=None, fail_click=False,
                 close_candidates=(), in_center=True, ad=None):
    center_screen = task_center_screen(action)
    device = FakeDevice(serial, image=image, fail_click=fail_click)
    center = FakeCenter(in_center)
    nav = FakeNav(screens or [center_screen, center_screen, event_screen()],
                  close_candidates, ad=ad)
    return SimpleNamespace(device=device, center=center, nav=nav)


def claim_entry_screen():
    """领奖阶段任务中心入口：标题「金币大挑战」+「去领奖」。"""
    return Screen(
        spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
        "<hierarchy>任务中心</hierarchy>",
        (
            Node(text="金币大挑战", desc="金币大挑战",
                 bounds=(165, 1251, 385, 1310)),
            Node(text="今日可以瓜分金币啦！", bounds=(165, 1317, 525, 1369)),
            Node(text="去领奖", desc="去领奖", bounds=(896, 1289, 995, 1333)),
            Node(clickable=True, bounds=(852, 1264, 1039, 1357)),
        ))


def claim_popup_screen():
    """进入领奖阶段活动页后的「第N期挑战成功」浮层。"""
    return event_screen((
        Node(text="领奖", bounds=(788, 471, 854, 515)),
        Node(text="第1210期挑战成功", bounds=(170, 600, 910, 700)),
        Node(text="本期你淘汰了30194人，成功获得瓜分奖励",
             bounds=(170, 720, 910, 780)),
        Node(text="+7783", bounds=(400, 900, 680, 1020)),
        Node(text="再来一轮", bounds=(346, 1550, 737, 1620)),
        Node(clickable=True, bounds=(267, 1500, 813, 1710)),
        Node(text="1000金币", bounds=(400, 1640, 680, 1690)),
        Node(text="审核成功后立刻到账", bounds=(260, 1760, 820, 1810)),
    ))


def claim_popup_image_screen():
    """复现 0.201 真机：领奖浮层标题和「再来一轮」按钮都是图片（无文本）。"""
    return event_screen((
        Node(text="领奖", bounds=(788, 471, 854, 515)),
        Node(text="本期你淘汰了29800人，成功获得瓜分奖励",
             bounds=(200, 715, 881, 761)),
        # 浮层底下主页面的「1000金币」按钮（诱饵，不能点）
        Node(clickable=True, bounds=(131, 1304, 950, 1520)),
        Node(text="1000金币", bounds=(463, 1424, 619, 1473)),
        # 浮层「再来一轮」图片按钮：无可读文案的可点击容器 + 内部副标题
        Node(clickable=True, bounds=(257, 1536, 824, 1729)),
        Node(text="1000金币", bounds=(467, 1646, 615, 1692)),
        Node(text="审核成功后立刻到账", bounds=(392, 1757, 689, 1803)),
    ))


def claim_signup_success_screen():
    """点击「再来一轮」后的「报名成功」浮层。"""
    return event_screen((
        Node(text="领奖", bounds=(788, 471, 854, 515)),
        Node(text="报名成功", bounds=(420, 760, 660, 840)),
        Node(text="已报名1216期瓜分竞赛", bounds=(223, 853, 859, 905)),
        Node(text="记得12.17日来打卡", bounds=(346, 1361, 737, 1423)),
        Node(clickable=True, bounds=(291, 1306, 791, 1478)),
        Node(text="打卡中断金币不予退还", bounds=(188, 1509, 894, 1555)),
        Node(clickable=True, bounds=(0, 0, 1080, 2340)),
    ))


def daily_screen(current, total):
    return event_screen((
        Node(text="今日任务", bounds=(113, 1734, 288, 1796)),
        Node(text=f"{current}/{total}", bounds=(288, 1734, 371, 1796)),
        Node(text=spec.GOLD_CHALLENGE_DAILY_TASK_TITLE,
             bounds=(113, 1883, 289, 1942)),
        Node(text=spec.GOLD_CHALLENGE_DAILY_CLAIM_TEXT,
             bounds=(822, 1916, 930, 1965)),
    ))


def _subtask_nodes(title, description, button, y):
    return (
        Node(text=title, bounds=(113, y, 333, y + 59)),
        Node(text=description, bounds=(113, y + 66, 782, y + 128)),
        Node(text=button, bounds=(822, y + 33, 930, y + 82)),
    )


def daily_multi_screen(progress, *, video=("已观看0分钟/2分钟", "去完成"),
                       ad=("已观看0/1", "去观看"),
                       checkin=("点击按钮完成打卡", "去签到")):
    """新版本「今日任务」三子任务页：看视频打卡 / 看1个广告 / 打卡任务。"""
    nodes = [
        Node(text="今日任务", bounds=(113, 1734, 288, 1796)),
        Node(text=f"{progress[0]}/{progress[1]}",
             bounds=(288, 1734, 371, 1796)),
    ]
    if video is not None:
        nodes.extend(_subtask_nodes(
            spec.GOLD_CHALLENGE_VIDEO_TASK_TITLE, video[0], video[1], 1883))
    if ad is not None:
        nodes.extend(_subtask_nodes(
            spec.GOLD_CHALLENGE_AD_TASK_TITLE, ad[0], ad[1], 2049))
    if checkin is not None:
        nodes.extend(_subtask_nodes(
            spec.GOLD_CHALLENGE_DAILY_TASK_TITLE,
            checkin[0], checkin[1], 2215))
    return event_screen(tuple(nodes))


def video_page_screen(countdown="01:00"):
    nodes = ()
    if countdown is not None:
        nodes = (Node(
            text=f"倒计时 {countdown}",
            rid=spec.GOLD_CHALLENGE_VIDEO_COUNTDOWN_RID,
            bounds=(840, 1062, 1080, 1143)),)
    return Screen(
        spec.APP_PACKAGE,
        "com.yxcorp.gifshow.detail.PhotoDetailActivity",
        "<hierarchy/>", nodes)


def ad_page_screen():
    return Screen(
        spec.APP_PACKAGE,
        "com.yxcorp.gifshow.ad.neo.video.award.AwardVideoPlayActivity",
        "<hierarchy>video_countdown</hierarchy>", ())


VIDEO_DONE = ("已观看2分钟/2分钟", "已完成")
AD_DONE = ("已观看1/1", "已完成")
CHECKIN_DONE = ("点击按钮完成打卡", "已完成")


def signup_image(*, orange_button=True):
    image = Image.new("RGB", (1080, 2310), (111, 81, 194))
    if orange_button:
        ImageDraw.Draw(image).rectangle(
            (150, 1350, 930, 1490), fill=(255, 140, 0))
    return image


class GoldChallengeTaskTest(unittest.TestCase):
    def test_one_task_detects_signup_and_submits_once(self):
        task = GoldChallengeTask()
        success = event_screen(extra_text="报名成功")
        ctx = make_context(
            task, image=signup_image(),
            screens=[task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                     task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                     event_screen(), success, success])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        task.run(ctx)

        self.assertEqual(ctx.device.clicks[0], (165, 960, 253, 1019))
        self.assertEqual(ctx.device.clicks[1], _signup_button_bounds(
            signup_image()))
        self.assertEqual(len(ctx.device.clicks), 2)

    def test_signup_stage_is_available_on_each_device(self):
        task = GoldChallengeTask()
        success = event_screen(extra_text="报名成功")
        ctx = make_context(
            task, serial="192.168.0.16:5555",
            action=spec.GOLD_CHALLENGE_SIGNUP_TEXT,
            image=signup_image(),
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                event_screen(), success, success,
            ])

        self.assertTrue(task.can_start(ctx))
        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019),
            _signup_button_bounds(signup_image()),
        ])

    def test_daily_checkin_stage_is_available_on_each_device(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.43.250:5555",
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                daily_screen(0, 1), daily_screen(1, 1),
            ])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965)])

    def test_go_view_entry_means_today_is_done_and_is_not_clicked(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_COMPLETE_TEXT,
            screens=[task_center_screen(spec.GOLD_CHALLENGE_COMPLETE_TEXT)])

        self.assertTrue(task.start(ctx))
        result = task.run(ctx)
        task.finish(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(ctx.device.clicks, [])
        self.assertEqual(len(ctx.nav.ensures), 1)

    def test_start_finds_challenge_entry_after_bounded_scroll(self):
        task = GoldChallengeTask()
        empty_screen = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>任务中心</hierarchy>", ())
        target = task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT)
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            screens=[empty_screen, empty_screen, empty_screen, empty_screen,
                     target])

        self.assertTrue(task.can_start(ctx))
        self.assertEqual(ctx.nav.snapshots, 0)
        self.assertTrue(task.start(ctx))
        self.assertEqual(ctx.center.scrolls, 4)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_start_finds_entry_beyond_eight_scroll_budget(self):
        task = GoldChallengeTask()
        empty_screen = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>任务中心</hierarchy>", ())
        target = task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT)
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            screens=[empty_screen] * 13 + [target])

        self.assertTrue(task.start(ctx))
        self.assertEqual(ctx.center.scrolls, 13)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_start_stops_scrolling_when_task_center_reaches_bottom(self):
        task = GoldChallengeTask()
        empty_screen = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>任务中心</hierarchy>", ())
        bottom_screen = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>任务中心 "
            f"{spec.TASK_CENTER_BOTTOM_HINT}</hierarchy>",
            (Node(text=spec.TASK_CENTER_BOTTOM_HINT,
                  bounds=(165, 2100, 500, 2160)),))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            screens=[empty_screen, empty_screen, empty_screen, empty_screen,
                     bottom_screen])

        with self.assertRaises(TaskUnavailableError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(ctx.center.scrolls, 4)
        self.assertEqual(ctx.device.clicks, [])

    def test_start_dismisses_chest_popup_and_rechecks_entry(self):
        task = GoldChallengeTask()
        popup = SimpleNamespace(kind="label", bounds=(931, 685, 1004, 758))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            close_candidates=(popup, None))

        self.assertTrue(task.start(ctx))

        self.assertEqual(ctx.nav.overlays.close_button.clicks, [popup])
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_start_stops_if_chest_popup_remains(self):
        task = GoldChallengeTask()
        popup = SimpleNamespace(kind="label", bounds=(931, 685, 1004, 758))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            close_candidates=(popup, popup))

        with self.assertRaisesRegex(GoldChallengeStageError, "仍被弹窗遮挡"):
            task.start(ctx)

        self.assertEqual(ctx.device.clicks, [])

    def test_uncertain_entry_click_is_not_repeated(self):
        task = GoldChallengeTask()
        ctx = make_context(task, fail_click=True)

        with self.assertRaisesRegex(RuntimeError, "uncertain"):
            task.start(ctx)
        self.assertFalse(task.start(ctx))
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_finished_task_can_reenter_after_recovery(self):
        # 恢复重试会对同一实例再次调用 start；finish 后必须允许重新进入。
        task = GoldChallengeTask()
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT)
        self.assertTrue(task.start(ctx))
        task.finish(ctx)

        retry = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT)
        self.assertTrue(task.start(retry))
        self.assertEqual(retry.device.clicks, [(165, 960, 253, 1019)])

    def test_daily_checkin_is_detected_and_verified_once(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                daily_screen(0, 1), daily_screen(1, 1),
            ])

        self.assertTrue(task.start(ctx))
        task.run(ctx)

        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965)])
        self.assertEqual(ctx.nav.snapshots, 4)

    def test_daily_checkin_already_done_is_not_clicked_again(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                daily_screen(1, 1),
            ])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_claim_stage_is_detected_and_confirmed(self):
        task = GoldChallengeTask()
        claim_screen = event_screen((
            Node(text="立即领取", clickable=True,
                 bounds=(350, 1900, 730, 1980)),
        ))
        success = event_screen(extra_text="奖励已到账")
        ctx = make_context(
            task, action="去领奖",
            screens=[
                task_center_screen("去领奖"),
                task_center_screen("去领奖"),
                claim_screen, success,
            ])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (350, 1900, 730, 1980)])
        self.assertEqual(_claim_button_bounds(claim_screen),
                         (350, 1900, 730, 1980))

    def test_claim_button_inside_clickable_container_is_recognized(self):
        screen = event_screen((
            Node(text="去领取", bounds=(822, 1916, 930, 1965)),
            Node(clickable=True, bounds=(782, 1894, 969, 1987)),
        ))
        self.assertEqual(_claim_button_bounds(screen),
                         (822, 1916, 930, 1965))

    def test_claim_stage_label_is_not_mistaken_for_claim_button(self):
        # 页面顶部阶段进度条的「领奖」只是阶段名：不可点击、也没有可点击容器。
        screen = event_screen((
            Node(text="领奖", bounds=(788, 471, 854, 515)),
        ))
        self.assertIsNone(_claim_button_bounds(screen))

    def test_full_screen_clickable_overlay_does_not_make_label_a_button(self):
        # 打卡成功弹窗会加一层整屏可点击遮罩；遮罩盖住了阶段标签，但它不是按钮。
        screen = event_screen((
            Node(text="领奖", bounds=(788, 471, 854, 515)),
            Node(clickable=True, bounds=(0, 0, 1080, 2340)),
        ))
        self.assertIsNone(_claim_button_bounds(screen))

    def test_daily_completion_popup_is_recognized_and_dismissed(self):
        task = GoldChallengeTask()
        button = SimpleNamespace(kind="label", bounds=(291, 1306, 791, 1478))
        popup = event_screen((
            Node(text="成今日任务", bounds=(427, 777, 712, 832)),
            Node(text="明日记得来瓜分", bounds=(223, 853, 859, 905)),
            Node(text="我知道了", bounds=(449, 1361, 633, 1423)),
            Node(clickable=True, bounds=(291, 1306, 791, 1478)),
            Node(clickable=True, bounds=(0, 0, 1080, 2340)),
        ))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                daily_screen(0, 1), popup,
            ])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            task.run(ctx)

        self.assertTrue(_daily_completed(popup))
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965),
            button.bounds,
        ])

    def test_foreign_task_row_is_not_used_as_entry(self):
        # 「投币瓜分百亿金币」是任务中心里另一个 3 天挑战活动，
        # 不能当作金币大挑战的入口（12-17 真机误点根因）。
        task = GoldChallengeTask()
        foreign = task_center_screen(
            spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            title=spec.GOLD_CHALLENGE_FOREIGN_TITLE)
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[foreign] * 40)

        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_foreign_title_with_claim_button_is_not_used_as_entry(self):
        task = GoldChallengeTask()
        foreign = task_center_screen(
            "去瓜分", title=spec.GOLD_CHALLENGE_FOREIGN_TITLE)
        ctx = make_context(task, action="去瓜分", screens=[foreign] * 40)

        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_task_title_must_match_exactly(self):
        task = GoldChallengeTask()
        similar = task_center_screen(
            spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            title=spec.GOLD_CHALLENGE_TASK_TITLE + "报名")
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[similar] * 40)

        with self.assertRaises(TaskUnavailableError):
            task.start(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_unknown_entry_button_fails_closed(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action="去分享",
            screens=[task_center_screen("去分享")] * 40)

        with self.assertRaisesRegex(GoldChallengeStageError, "按钮未定义"):
            task.start(ctx)
        self.assertEqual(ctx.device.clicks, [])

    def test_completed_entry_with_done_button_is_not_clicked(self):
        task = GoldChallengeTask()
        completed = task_center_screen("明天再来")
        ctx = make_context(
            task, action="明天再来", screens=[completed])

        self.assertTrue(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [])

    def test_clipped_entry_at_bottom_is_centered_before_reading_button(self):
        task = GoldChallengeTask()
        clipped = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>任务中心</hierarchy>",
            (
                Node(text=spec.GOLD_CHALLENGE_TASK_TITLE,
                     bounds=(165, 2277, 385, 2310)),
                Node(desc="去分享", clickable=True,
                     bounds=(852, 2290, 1039, 2310)),
                Node(desc="我", clickable=True,
                     bounds=(864, 2178, 1080, 2310)),
            ))
        centered = task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT)
        device = FakeDevice("192.168.0.202:5555")
        center = SettlingCenter(centered)
        nav = FakeNav([clipped])
        ctx = SimpleNamespace(device=device, center=center, nav=nav)

        self.assertTrue(task.start(ctx))

        self.assertEqual(len(center.settle_calls), 1)
        self.assertEqual(center.settle_calls[0][0],
                         spec.GOLD_CHALLENGE_TASK_TITLE)
        self.assertEqual(device.clicks, [(165, 960, 253, 1019)])

    def test_signup_ineligible_rule_returns_unavailable_without_retry(self):
        # 复现 202 实测：点「去报名」后进入 KwaiRnActivity，
        # 页面只显示「不符合活动规则，不能参与活动」→ UNAVAILABLE，不点第二次
        task = GoldChallengeTask()
        ineligible = Screen(
            spec.APP_PACKAGE, "com.kwai.kds.krn.api.page.KwaiRnActivity",
            "<hierarchy>不符合活动规则，不能参与活动</hierarchy>",
            (Node(text="不符合活动规则，不能参与活动",
                  bounds=(253, 1291, 827, 1348)),))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_SIGNUP_TEXT,
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                ineligible, ineligible, ineligible,
            ])

        self.assertTrue(task.start(ctx))
        with mock.patch.object(spec, "GOLD_CHALLENGE_PAGE_WAIT", 999):
            with self.assertRaises(TaskUnavailableError) as raised:
                task.run(ctx)
        self.assertEqual(raised.exception.reason, "不符合活动参与规则")
        # 只点击了任务中心入口一次，未做任何重复报名/恢复点击
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_submit_signup_ineligible_popup_returns_unavailable(self):
        # 活动页正常加载但点「1000金币报名」按钮后弹出「不符合活动规则」
        task = GoldChallengeTask()
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_SIGNUP_TEXT,
            image=signup_image(),
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_SIGNUP_TEXT),
                event_screen(),
            ])
        ineligible = Screen(
            spec.APP_PACKAGE, "com.kwai.kds.krn.api.page.KwaiRnActivity",
            "<hierarchy>不符合活动规则</hierarchy>",
            (Node(text="不符合活动规则，不能参与活动"),))
        self.assertTrue(task.start(ctx))

        orig_snapshot = ctx.nav.snapshot
        calls = {"n": 0}

        def seq_snapshot():
            calls["n"] += 1
            if calls["n"] == 1:
                return event_screen()
            return ineligible

        ctx.nav.snapshot = seq_snapshot
        with mock.patch("coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            with self.assertRaises(TaskUnavailableError) as raised:
                task.run(ctx)
        self.assertEqual(raised.exception.reason, "不符合活动参与规则")

    def test_foreign_activity_page_is_rejected_without_waiting(self):
        # 点进「投币瓜分百亿金币」的 3 天挑战 H5 页时立即报错，不等超时。
        task = GoldChallengeTask()
        foreign = Screen(
            spec.APP_PACKAGE,
            "com.yxcorp.gifshow.webview.KwaiYodaWebViewActivity",
            "<hierarchy>3步立赚金币 瓜分百亿金币</hierarchy>", ())
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                foreign,
            ])

        self.assertTrue(task.start(ctx))
        with mock.patch.object(spec, "GOLD_CHALLENGE_PAGE_WAIT", 999):
            with self.assertRaisesRegex(
                    GoldChallengeStageError, "投币瓜分百亿金币"):
                task.run(ctx)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_daily_completion_with_success_popup_does_not_trigger_claim(self):
        task = GoldChallengeTask()
        popup = event_screen(daily_screen(1, 1).nodes + (
            Node(text="领奖", bounds=(788, 471, 854, 515)),
            Node(clickable=True, bounds=(0, 0, 1080, 2340)),
        ))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                daily_screen(0, 1), daily_screen(1, 1), popup,
            ])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965)])

    def test_daily_checkin_ignores_claim_stage_label(self):
        task = GoldChallengeTask()
        event = event_screen(daily_screen(0, 1).nodes + (
            Node(text="领奖", bounds=(788, 471, 854, 515)),
        ))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                event, daily_screen(1, 1),
            ])

        self.assertTrue(task.start(ctx))
        task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965)])

    def test_ambiguous_claim_buttons_fail_closed(self):
        screen = event_screen((
            Node(text="领奖", clickable=True, bounds=(100, 100, 200, 150)),
            Node(text="领奖", clickable=True, bounds=(300, 100, 400, 150)),
        ))
        with self.assertRaisesRegex(GoldChallengeStageError, "多个领奖控件"):
            _claim_button_bounds(screen)

    def test_claim_button_can_be_identified_by_accessibility_description(self):
        screen = event_screen((
            Node(desc="立即领取", clickable=True,
                 bounds=(350, 1900, 730, 1980)),
        ))
        self.assertEqual(_claim_button_bounds(screen),
                         (350, 1900, 730, 1980))

    def test_unknown_event_stage_is_not_clicked(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action="去领奖",
            screens=[
                task_center_screen("去领奖"),
                task_center_screen("去领奖"),
                event_screen(),
            ])

        with mock.patch.object(
                spec, "GOLD_CHALLENGE_STAGE_SETTLE_TIMEOUT", 0), \
                mock.patch(
                    "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            with self.assertRaisesRegex(GoldChallengeStageError, "无法安全识别"):
                task.run(ctx)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_claim_stage_with_go_share_button_is_detected(self):
        # 实测新版任务中心领奖阶段入口按钮是「去瓜分」，行标题仍是
        # 「金币大挑战」，描述「今日可以瓜分金币啦！」。
        task = GoldChallengeTask()
        entry = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>任务中心</hierarchy>",
            (
                Node(text="金币大挑战", desc="金币大挑战",
                     bounds=(165, 1251, 385, 1310)),
                Node(text="今日可以瓜分金币啦！", bounds=(165, 1317, 525, 1369)),
                Node(text="去瓜分", desc="去瓜分",
                     bounds=(896, 1289, 995, 1333)),
                Node(clickable=True, bounds=(852, 1264, 1039, 1357)),
            ))
        ctx = make_context(
            task, action="去瓜分",
            screens=[entry, claim_popup_screen(),
                     claim_signup_success_screen()])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            task.run(ctx)

        self.assertEqual(ctx.device.clicks, [
            (165, 1251, 253, 1310),
            (346, 1550, 737, 1620),
            (291, 1306, 791, 1478),
        ])

    def test_claim_stage_entry_renews_once_and_dismisses_popup(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action="去领奖",
            screens=[claim_entry_screen(), claim_popup_screen(),
                     claim_signup_success_screen()])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            task.run(ctx)

        self.assertEqual(ctx.device.clicks, [
            (165, 1251, 253, 1310),
            (346, 1550, 737, 1620),
            (291, 1306, 791, 1478),
        ])

    def test_claim_stage_already_renewed_page_is_not_clicked(self):
        task = GoldChallengeTask()
        done_page = event_screen((
            Node(text="领奖", bounds=(788, 471, 854, 515)),
            Node(text="记得来打卡", bounds=(346, 1361, 737, 1423)),
            Node(text="12月17日", bounds=(463, 1424, 619, 1473)),
        ))
        ctx = make_context(
            task, action="去领奖",
            screens=[claim_entry_screen(), done_page])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            task.run(ctx)

        self.assertEqual(ctx.device.clicks, [(165, 1251, 253, 1310)])

    def test_claim_popup_without_action_button_fails_closed(self):
        task = GoldChallengeTask()
        popup = event_screen((
            Node(text="领奖", bounds=(788, 471, 854, 515)),
            Node(text="第1210期挑战成功", bounds=(170, 600, 910, 700)),
            Node(text="本期你淘汰了30194人，成功获得瓜分奖励",
                 bounds=(170, 720, 910, 780)),
        ))
        ctx = make_context(
            task, action="去领奖",
            screens=[claim_entry_screen(), popup])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            with self.assertRaisesRegex(
                    GoldChallengeStageError, "领奖浮层"):
                task.run(ctx)

        self.assertEqual(ctx.device.clicks, [(165, 1251, 253, 1310)])

    def test_claim_click_without_success_is_not_retried(self):
        task = GoldChallengeTask()
        ctx = make_context(
            task, action="去领奖",
            screens=[claim_entry_screen(), claim_popup_screen(),
                     claim_popup_screen()])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"), \
                mock.patch.object(
                    spec, "GOLD_CHALLENGE_CLAIM_POLL_TIMEOUT", 0):
            self.assertTrue(task.start(ctx))
            with self.assertRaisesRegex(
                    GoldChallengeStageError, "未显示成功状态"):
                task.run(ctx)

        self.assertEqual(ctx.device.clicks, [
            (165, 1251, 253, 1310),
            (346, 1550, 737, 1620),
        ])

    def test_claim_popup_button_inside_clickable_container_is_recognized(self):
        self.assertEqual(
            _claim_button_bounds(claim_popup_screen()),
            (346, 1550, 737, 1620))

    def test_claim_popup_image_button_is_recognized_above_page_decoy(self):
        # 0.201 真机：按钮是图片，只能按「1000金币」副标题 + 下方说明定位，
        # 且不能误选浮层底下主页面的「1000金币」按钮。
        self.assertEqual(
            _claim_button_bounds(claim_popup_image_screen()),
            (257, 1536, 824, 1729))

    def test_claim_popup_rendered_late_is_waited_and_clicked_once(self):
        task = GoldChallengeTask()
        clock = FakeClock()
        page_before_popup = event_screen((
            Node(text="领奖", bounds=(788, 471, 854, 515)),
            Node(text="投入金币后，未完成挑战失去瓜分资格",
                 bounds=(260, 1244, 821, 1291)),
            Node(clickable=True, bounds=(131, 1304, 950, 1520)),
            Node(text="1000金币", bounds=(463, 1424, 619, 1473)),
        ))
        ctx = make_context(
            task, action="去领奖",
            screens=[claim_entry_screen(), page_before_popup,
                     claim_popup_image_screen(),
                     claim_signup_success_screen()])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.monotonic",
                clock.monotonic), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep",
                clock.sleep):
            self.assertTrue(task.start(ctx))
            task.run(ctx)

        self.assertEqual(ctx.device.clicks, [
            (165, 1251, 253, 1310),
            (257, 1536, 824, 1729),
            (291, 1306, 791, 1478),
        ])

    def test_signup_button_detector_requires_orange_cta_region(self):
        self.assertIsNotNone(_signup_button_bounds(signup_image()))
        self.assertIsNone(
            _signup_button_bounds(signup_image(orange_button=False)))

    def test_daily_stage_waits_for_event_page_to_load(self):
        task = GoldChallengeTask()
        loading = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy/>", ())
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            serial="192.168.0.16:5555",
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                loading, daily_screen(0, 1), daily_screen(1, 1),
                daily_screen(1, 1),
            ])

        self.assertTrue(task.start(ctx))
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            task.run(ctx)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965)])

    def test_unknown_or_wrong_event_page_does_not_click_stage_action(self):
        task = GoldChallengeTask()
        loading = Screen(
            spec.APP_PACKAGE, "HomeActivity", "<hierarchy/>", ())
        ctx = make_context(
            task, screens=[task_center_screen("去报名"),
                           task_center_screen("去报名"), loading],
            image=signup_image())

        self.assertTrue(task.start(ctx))
        with mock.patch.object(spec, "GOLD_CHALLENGE_PAGE_WAIT", 0):
            with self.assertRaisesRegex(GoldChallengeStageError, "活动页超时"):
                task.run(ctx)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_wait_ad_page_recognizes_live_room(self):
        live = Screen(
            spec.APP_PACKAGE,
            "com.yxcorp.gifshow.detail.PhotoDetailActivity",
            '<hierarchy><node resource-id="com.kuaishou.nebula.'
            'live_audience_plugin:id/live_close" /></hierarchy>',
            (Node(rid=spec.AD_LIVE_CLOSE_RIDS[0],
                  bounds=(978, 162, 1050, 234)),))
        task = GoldChallengeTask()
        ctx = SimpleNamespace(
            nav=SimpleNamespace(snapshot=lambda: live), device=FakeDevice("x"))
        self.assertEqual(task._wait_ad_page(ctx, FakeAd(visible=False)),
                         "live")

    def test_event_page_is_recognized_by_activity_and_stable_text(self):
        # 真机活动页标题是图片 logo，无障碍树没有「金币大挑战」文本：
        # 按 KwaiRnActivity + 活动页稳定文案识别，报名前后都能命中
        self.assertTrue(_is_gold_challenge_page(event_screen()))
        self.assertTrue(_is_gold_challenge_page(changed_subtitle_event_screen()))
        self.assertNotIn(spec.GOLD_CHALLENGE_TASK_TITLE, event_screen().xml)
        # 任务中心列表有同名标题，但 Activity 不同，不能当成活动页
        self.assertFalse(_is_gold_challenge_page(
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT)))
        same_title_other_page = Screen(
            spec.APP_PACKAGE, "com.yxcorp.gifshow.HomeActivity",
            "<hierarchy>"
            + f'<node text="{spec.GOLD_CHALLENGE_TASK_TITLE}" />'
            + "</hierarchy>", ())
        self.assertFalse(_is_gold_challenge_page(same_title_other_page))
        # 在 KwaiRnActivity 但页面没有活动页锚点（例如其它 RN 页）也不算
        other_rn_page = Screen(
            spec.APP_PACKAGE, "com.kwai.kds.krn.api.page.KwaiRnActivity",
            "<hierarchy>其他内容</hierarchy>", ())
        self.assertFalse(_is_gold_challenge_page(other_rn_page))

    def test_daily_flow_continues_when_subtitle_changes(self):
        task = GoldChallengeTask()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            changed_subtitle_event_screen(daily_screen(0, 1).nodes),
            changed_subtitle_event_screen(daily_screen(1, 1).nodes),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)

        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019), (822, 1916, 930, 1965)])

    def test_today_progress_uses_the_row_adjacent_to_its_title(self):
        self.assertEqual(_today_progress(daily_screen(0, 1)), (0, 1))
        self.assertIsNone(_today_progress(event_screen()))

    def test_new_daily_subtasks_video_and_ad_complete_to_done(self):
        task = GoldChallengeTask()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_multi_screen((1, 3), checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            video_page_screen("00:30"),
            daily_multi_screen((2, 3), video=VIDEO_DONE,
                               checkin=CHECKIN_DONE),
            ad_page_screen(),
            ad_page_screen(),
            daily_multi_screen((3, 3), video=VIDEO_DONE, ad=AD_DONE,
                               checkin=CHECKIN_DONE),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens, ad=FakeAd())
        session = mock.Mock()
        session.watch_one.return_value = SimpleNamespace(
            kind="claimed", text="已成功领取奖励")
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.AdSession",
                return_value=session), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019),
            (822, 1916, 930, 1965),
            (822, 2082, 930, 2131),
        ])
        self.assertEqual(ctx.device.backs, 1)
        session.watch_one.assert_called_once()

    def test_daily_checkin_continues_with_remaining_subtasks(self):
        task = GoldChallengeTask()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_multi_screen(
                (1, 3), video=VIDEO_DONE,
                checkin=("点击按钮完成打卡", "去完成")),
            daily_multi_screen(
                (2, 3), video=VIDEO_DONE,
                checkin=CHECKIN_DONE),
            ad_page_screen(),
            ad_page_screen(),
            daily_multi_screen(
                (3, 3), video=VIDEO_DONE, ad=AD_DONE,
                checkin=CHECKIN_DONE),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens, ad=FakeAd())
        session = mock.Mock()
        session.watch_one.return_value = SimpleNamespace(
            kind="claimed", text="已成功领取奖励")
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.AdSession",
                return_value=session), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019),
            (822, 2248, 930, 2297),
            (822, 2082, 930, 2131),
        ])
        self.assertEqual(ctx.device.backs, 1)

    def test_daily_all_done_page_returns_done(self):
        # 今日任务 3/3 完成并关闭弹窗后，活动页替换为
        # 「已完成全部任务，明日来瓜分奖池」，不再显示今日任务进度
        task = GoldChallengeTask()
        done = event_screen((
            Node(text="已完成全部任务，明日来瓜分奖池!",
                 bounds=(113, 2215, 900, 2274)),
        ))
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=[
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
                done, done, done, done,
            ])
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)

    def test_video_subtask_partial_progress_is_resumed(self):
        task = GoldChallengeTask()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_multi_screen(
                (2, 3), video=("已观看0分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("02:00"),
            daily_multi_screen(
                (2, 3), video=("已观看1分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (3, 3), video=VIDEO_DONE, ad=AD_DONE,
                checkin=CHECKIN_DONE),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [
            (165, 960, 253, 1019),
            (822, 1916, 930, 1965),
            (822, 1916, 930, 1965),
        ])

    def test_unknown_subtask_button_fails_closed(self):
        task = GoldChallengeTask()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_multi_screen(
                (1, 3), video=("已观看0分钟/2分钟", "去看看"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)

        self.assertTrue(task.start(ctx))
        with self.assertRaisesRegex(GoldChallengeStageError, "按钮未定义"):
            task.run(ctx)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_daily_subtasks_scroll_into_view_when_offscreen(self):
        task = GoldChallengeTask()
        offscreen = event_screen((
            Node(text="今日任务", bounds=(113, 1734, 288, 1796)),
            Node(text="1/3", bounds=(288, 1734, 371, 1796)),
            Node(text=spec.GOLD_CHALLENGE_VIDEO_TASK_TITLE,
                 bounds=(0, 0, 0, 0)),
            Node(text="去完成", bounds=(0, 0, 0, 0)),
        ))
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            offscreen,
            daily_multi_screen(
                (3, 3), video=VIDEO_DONE, ad=AD_DONE,
                checkin=CHECKIN_DONE),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.swipes, 1)
        self.assertEqual(ctx.device.clicks, [(165, 960, 253, 1019)])

    def test_video_subtask_progress_and_countdown_parsing(self):
        self.assertEqual(_video_progress("已观看1分钟/2分钟"), (1, 2))
        self.assertIsNone(_video_progress("已观看0/1"))
        self.assertEqual(
            _video_countdown_seconds(video_page_screen("01:26")), 86)
        self.assertIsNone(_video_countdown_seconds(event_screen()))

    def test_video_wait_budget_is_capped_per_entry(self):
        # 单次进入最多等 1 分钟 + 30s 缓冲，而不是把剩余全量时长一次等完。
        self.assertEqual(_video_wait_budget(120), 90)
        self.assertEqual(_video_wait_budget(60), 90)
        self.assertEqual(_video_wait_budget(300), 90)

    def _video_daily_screens(self):
        return (
            daily_multi_screen(
                (1, 3), video=("已观看0分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            daily_multi_screen(
                (3, 3), video=VIDEO_DONE, ad=AD_DONE, checkin=CHECKIN_DONE),
        )

    def test_video_countdown_stall_swipes_to_next_video(self):
        task = GoldChallengeTask()
        daily_before, daily_done = self._video_daily_screens()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_before,
            video_page_screen("01:00"),  # _wait_leave_event_page
            video_page_screen("01:00"),  # 首次读到倒计时
            video_page_screen("01:00"),  # 停滞 1
            video_page_screen("01:00"),  # 停滞 2
            video_page_screen("01:00"),  # 停滞 3 -> 上滑
            daily_done,
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.swipes, 1)

    def test_video_moving_countdown_does_not_swipe(self):
        task = GoldChallengeTask()
        daily_before, daily_done = self._video_daily_screens()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_before,
            video_page_screen("01:00"),  # _wait_leave_event_page
            video_page_screen("00:59"),
            video_page_screen("00:58"),
            daily_done,
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.swipes, 0)

    def test_video_unreadable_countdown_swipes_after_random_interval(self):
        clock = FakeClock()
        task = GoldChallengeTask()
        daily_before, daily_done = self._video_daily_screens()
        no_countdown = video_page_screen(None)
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_before,
            no_countdown,  # _wait_leave_event_page
        ] + [no_countdown] * 21 + [daily_done]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.monotonic",
                clock.monotonic), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep",
                clock.sleep), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.random.uniform",
                return_value=20.0):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.swipes, 1)

    def test_video_unreadable_countdown_waits_full_random_interval(self):
        clock = FakeClock()
        task = GoldChallengeTask()
        daily_before, daily_done = self._video_daily_screens()
        no_countdown = video_page_screen(None)
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_before,
            no_countdown,  # _wait_leave_event_page
        ] + [no_countdown] * 20 + [daily_done]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.monotonic",
                clock.monotonic), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep",
                clock.sleep), mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.random.uniform",
                return_value=20.0):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.swipes, 0)

    def test_video_wait_params_are_configurable(self):
        task = GoldChallengeTask(
            video_default_seconds=45.0, video_per_entry_seconds=30.0,
            video_extra_buffer=5.0, video_max_wait=100.0,
            video_swipe_min=5.0, video_swipe_max=8.0,
            video_stall_polls=2)
        self.assertEqual(task.video_default_seconds, 45.0)
        self.assertEqual(task.video_per_entry_seconds, 30.0)
        self.assertEqual(task.video_extra_buffer, 5.0)
        self.assertEqual(task.video_max_wait, 100.0)
        self.assertEqual(task.video_swipe_min, 5.0)
        self.assertEqual(task.video_swipe_max, 8.0)
        self.assertEqual(task.video_stall_polls, 2)
        self.assertEqual(_video_wait_budget(
            120, per_entry=30, extra_buffer=5, max_wait=100), 35)
        self.assertEqual(_video_wait_budget(
            10, per_entry=0, extra_buffer=5, max_wait=100), 15)

        built = build_task(
            "gold-challenge",
            {"video_default_seconds": 90.0, "video_swipe_max": 12.0},
            TASK_SPECS)
        self.assertEqual(built.video_default_seconds, 90.0)
        self.assertEqual(built.video_swipe_max, 12.0)
        self.assertEqual(built.video_stall_polls, 3)

    def test_video_progress_resets_attempt_limit_and_completes(self):
        # 2026-12-20 201：连续进入只推进 0/2→1/2，但原 3 次上限直接判失败。
        # 进度增长后应重置连续未推进计数，继续补做直到 2/2。
        task = GoldChallengeTask()
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily_multi_screen(
                (1, 3), video=("已观看0分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (1, 3), video=("已观看0分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (1, 3), video=("已观看0分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (1, 3), video=("已观看0分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (2, 3), video=("已观看1分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (2, 3), video=("已观看1分钟/2分钟", "去完成"),
                ad=AD_DONE, checkin=CHECKIN_DONE),
            video_page_screen("01:00"),
            daily_multi_screen(
                (3, 3), video=VIDEO_DONE, ad=AD_DONE,
                checkin=CHECKIN_DONE),
        ]
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"), \
                mock.patch.object(
                    spec, "GOLD_CHALLENGE_PROGRESS_POLL_TIMEOUT", 0):
            self.assertTrue(task.start(ctx))
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        # 入口 1 次 + 6 次进入视频页（4 次无推进 + 1 次推进到 1/2 + 1 次完成）
        self.assertEqual(len(ctx.device.clicks), 7)

    def test_video_consecutive_no_progress_fails_with_evidence(self):
        task = GoldChallengeTask()
        daily = daily_multi_screen(
            (1, 3), video=("已观看0分钟/2分钟", "去完成"),
            ad=AD_DONE, checkin=CHECKIN_DONE)
        screens = [
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            task_center_screen(spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT),
            daily,
        ]
        for _ in range(4):
            screens.extend([video_page_screen("01:00"), daily])
        ctx = make_context(
            task, action=spec.GOLD_CHALLENGE_DAILY_OPEN_TEXT,
            screens=screens)
        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.gold_challenge.time.sleep"), \
                mock.patch.object(
                    spec, "GOLD_CHALLENGE_PROGRESS_POLL_TIMEOUT", 0):
            self.assertTrue(task.start(ctx))
            with self.assertRaises(GoldChallengeBlockedError) as raised:
                task.run(ctx)

        self.assertIn("video", raised.exception.reason)
        self.assertEqual(raised.exception.evidence.get("attempts"), 4)
        self.assertEqual(raised.exception.evidence.get("limit"), 4)
        self.assertEqual(
            raised.exception.evidence.get("video_progress"), [0, 2])

    def test_single_task_config_covers_all_stages(self):
        plan = load_plan("configs/gold_challenge.toml")
        self.assertEqual([item.key for item in plan.items], ["gold-challenge"])
        self.assertEqual(plan.items[0].item_id, "gold-challenge-signup")
        self.assertEqual(plan.resume.max_attempts, 1)
        self.assertEqual(plan.recovery.max_recoveries, 0)
        self.assertEqual(plan.rounds, 1)

    def test_daily_plan_includes_the_unified_challenge_once(self):
        plan = load_plan("configs/daily.toml")
        challenge_items = [
            item for item in plan.items if item.key == "gold-challenge"]
        self.assertEqual(len(challenge_items), 1)
        self.assertEqual(challenge_items[0].item_id, "ks-gold-challenge")


if __name__ == "__main__":
    unittest.main()
