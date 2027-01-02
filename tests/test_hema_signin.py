# -*- coding: utf-8 -*-
"""河马剧场「今日签到」：福利中心识别、签到行定位与任务流程测试。"""
import unittest
from unittest import mock

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules import welfare
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.welfare import (WelfareModule, WelfareView,
                                                find_signin_confirm,
                                                find_signin_entry,
                                                find_signin_modal_close,
                                                signin_modal_open,
                                                signin_state)
from coinpilot.apps.hema.tasks.coin_balance import (CoinBalanceTask,
                                                    parse_coin_balance)
from coinpilot.apps.hema.tasks.daily_signin import DailySignInTask
from coinpilot.apps.hema.tasks.registry import TASK_ALIASES
from coinpilot.cli import build_parser, build_task_params
from coinpilot.modules.base import ModuleMatch
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskResult, TaskStatus, TaskUnavailableError


def node(text: str = "", bounds: str = "[0,0][10,10]", clickable: bool = False,
         rid: str = "", cls: str = "android.widget.TextView",
         desc: str = "") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.WELFARE_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def bottom_nav_xml() -> str:
    """新版 MainActivity 底部导航（首页/剧场/赚钱/商城/我的）。"""
    tabs = (
        ("首页", "[0,2173][216,2340]", "[62,2231][154,2285]"),
        ("剧场", "[216,2173][432,2340]", "[278,2231][370,2285]"),
        ("商城", "[648,2173][864,2340]", "[710,2231][802,2285]"),
        ("我的", "[864,2173][1080,2340]", "[926,2231][1018,2285]"),
    )
    parts = []
    for text, container, label in tabs:
        parts.append(node("", bounds=container, clickable=True,
                          cls="android.widget.LinearLayout"))
        parts.append(node(text, bounds=label, rid=config.BOTTOM_TAB_RID))
    parts.append(node("", bounds="[460,2173][621,2330]",
                      rid="com.dz.hmjc:id/lv_welfare_bottom",
                      cls="android.widget.ImageView"))
    return "".join(parts)


def welfare_xml(signin: bool = True, button: bool = True,
                header: bool = True) -> str:
    parts = []
    if header:
        parts.append(node("日常任务", bounds="[27,522][1053,636]"))
    if signin:
        parts.append(node("今日签到 3888", bounds="[63,663][789,729]"))
        parts.append(node("已连签4/7天", bounds="[63,738][255,780]"))
    if signin and button:
        parts.append(node("去签到", bounds="[807,672][1017,774]",
                          clickable=True))
    if not signin:
        parts.append(node("看小视频领金币 最高2923",
                          bounds="[63,663][789,729]"))
        parts.append(node("去观看", bounds="[807,672][1017,774]",
                          clickable=True))
    return "".join(parts)


def modal_xml(confirm: bool = True, done: bool = False) -> str:
    parts = [node("连续签到得金币", bounds="[140,660][940,760]"),
             node("已连续签到5/7天", bounds="[140,780][700,840]"),
             node("", bounds="[894,507][966,579]", clickable=True,
                  cls="android.widget.Image")]
    if done:
        parts.append(node("明日签到可领", bounds="[150,880][560,940]"))
        parts.append(node("看小视频最高再领2923金币",
                          bounds="[156,1581][924,1713]", clickable=True))
    if confirm:
        parts.append(node("立即签到 +3888金币",
                          bounds="[156,1581][924,1713]", clickable=True))
    return "".join(parts)


class SigninNodeTest(unittest.TestCase):
    def test_find_entry_on_same_row(self):
        screen = make_screen(welfare_xml())
        entry = find_signin_entry(screen)
        self.assertIsNotNone(entry)
        self.assertEqual(entry.bounds, (807, 672, 1017, 774))

    def test_entry_on_other_row_is_ignored(self):
        xml = welfare_xml() + node(
            "去签到", bounds="[807,1974][1017,2073]", clickable=True)
        screen = make_screen(xml)
        self.assertEqual(find_signin_entry(screen).bounds,
                         (807, 672, 1017, 774))

    def test_pending_state(self):
        state, entry = signin_state(make_screen(welfare_xml()))
        self.assertEqual(state, "pending")
        self.assertIsNotNone(entry)

    def test_done_when_row_button_changed(self):
        xml = (node("日常任务", bounds="[27,522][1053,636]")
               + node("今日签到 3888", bounds="[63,663][789,729]")
               + node("明日再来", bounds="[807,672][1017,774]",
                      clickable=True))
        state, entry = signin_state(make_screen(xml))
        self.assertEqual(state, "done")
        self.assertIsNone(entry)

    def test_row_removed_is_unknown_until_scanned(self):
        # 严格版口径：只有「日常任务」标题、没有「今日签到」行时不能直接判
        # done，需要扫描到列表底部确认（见 DailySignInTask._locate_entry）。
        state, _ = signin_state(make_screen(welfare_xml(signin=False)))
        self.assertEqual(state, "unknown")

    def test_unknown_when_page_not_rendered(self):
        state, _ = signin_state(make_screen("<hierarchy/>"))
        self.assertEqual(state, "unknown")

    def test_hidden_nodes_do_not_count_as_rendered(self):
        xml = (node("日常任务", bounds="[0,0][0,0]")
               + node("今日签到 3888", bounds="[0,0][0,0]"))
        state, _ = signin_state(make_screen(xml))
        self.assertEqual(state, "unknown")

    def test_confirm_button(self):
        confirm = find_signin_confirm(make_screen(modal_xml()))
        self.assertIsNotNone(confirm)
        self.assertEqual(confirm.bounds, (156, 1581, 924, 1713))

    def test_modal_open_and_closed(self):
        self.assertTrue(signin_modal_open(make_screen(modal_xml())))
        self.assertTrue(signin_modal_open(
            make_screen(modal_xml(confirm=False, done=True))))
        self.assertFalse(signin_modal_open(make_screen(welfare_xml())))

    def test_modal_close_is_top_right_anonymous_image(self):
        close = find_signin_modal_close(make_screen(modal_xml()),
                                        (1080, 2310))
        self.assertIsNotNone(close)
        self.assertEqual(close.bounds, (894, 507, 966, 579))

    def test_modal_close_ignores_left_side_or_labeled(self):
        xml = node("", bounds="[100,507][172,579]", clickable=True,
                   cls="android.widget.Image")
        self.assertIsNone(find_signin_modal_close(
            make_screen(xml), (1080, 2310)))
        xml = node("关闭", bounds="[894,507][966,579]", clickable=True,
                   cls="android.widget.Image")
        self.assertIsNone(find_signin_modal_close(
            make_screen(xml), (1080, 2310)))


class WelfareModuleTest(unittest.TestCase):
    def setUp(self):
        self.module = WelfareModule()

    def test_detect_welfare_activity(self):
        match = self.module.detect(make_screen(welfare_xml()))
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.WELFARE)
        self.assertGreaterEqual(match.score, 66)
        self.assertIn(f"text:{config.DAILY_TASKS_HEADER}", match.signals)

    def test_other_activity_is_not_welfare(self):
        xml = node("剧名", rid=config.DRAMA_NAME_NEW_RID)
        screen = make_screen(xml, activity=config.HOME_ACTIVITY)
        self.assertIsNone(self.module.detect(screen))

    def test_main_activity_welfare_tab_is_welfare(self):
        # 3.17+：福利中心内嵌在 MainActivity 的「赚钱」tab，Activity 不变。
        xml = welfare_xml() + bottom_nav_xml()
        screen = make_screen(xml, activity=config.HOME_ACTIVITY)
        match = self.module.detect(screen)
        self.assertIsNotNone(match)
        self.assertIs(match.module, ModuleId.WELFARE)
        self.assertGreaterEqual(match.score, 66)
        self.assertIn("tab:welfare", match.signals)

    def test_hidden_welfare_text_on_main_activity_is_not_welfare(self):
        xml = node("福利中心", bounds="[0,0][0,0]") + node(
            "日常任务", bounds="[0,0][0,0]")
        screen = make_screen(xml, activity=config.HOME_ACTIVITY)
        self.assertIsNone(self.module.detect(screen))

    def test_other_package_is_not_welfare(self):
        screen = make_screen(welfare_xml(), pkg="com.example.other")
        self.assertIsNone(self.module.detect(screen))

    def test_leave_step_presses_back(self):
        nav = type("N", (), {})()
        nav.device = mock.Mock()
        with mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"):
            self.assertTrue(self.module.leave_step(nav))
        nav.device.press_back.assert_called_once()

    def test_leave_step_clicks_home_tab_on_main_activity(self):
        nav = type("N", (), {})()
        nav.device = mock.Mock()
        screen = make_screen(welfare_xml() + bottom_nav_xml(),
                             activity=config.HOME_ACTIVITY)
        nav.snapshot = lambda: screen
        with mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"):
            self.assertTrue(self.module.leave_step(nav))
        nav.device.click_bounds.assert_called_once_with((0, 2173, 216, 2340))
        nav.device.press_back.assert_not_called()

    def test_views_registered(self):
        view = WelfareView(mock.Mock(), mock.Mock())
        self.assertIsInstance(view, WelfareView)


class FakeScreen:
    def __init__(self, pkg=config.APP_PACKAGE,
                 activity=config.WELFARE_ACTIVITY):
        self.pkg = pkg
        self.activity = activity


class FakeDevice:
    def __init__(self, screen):
        self.screen = screen
        self.clicks = []
        self.swipes = 0
        self.backs = 0
        self._activity = screen.activity
        self.on_click = None
        self.on_swipe = None

    def app_current(self):
        return self.screen.pkg, self._activity

    def window_size(self):
        return 1080, 2310

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.on_click is not None:
            self.on_click()

    def swipe(self, *args, **kwargs):
        self.swipes += 1
        if self.on_swipe is not None:
            self.on_swipe()

    def press_back(self):
        self.backs += 1


class FakeNav:
    def __init__(self, screen, view):
        self.screen = screen
        self._view = view
        self.device = None
        self.ensure_calls = 0
        self.ensure_targets = []
        self.ensure_ok = True

    def snapshot(self):
        return self.screen

    def identify_screen(self, screen):
        if screen.pkg != config.APP_PACKAGE:
            return ModuleMatch(ModuleId.OTHER, 0)
        return ModuleMatch(ModuleId.DRAMA, 80)

    def view(self, module_id):
        return self._view if module_id is ModuleId.WELFARE else None

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensure_calls += 1
        self.ensure_targets.append(target)
        return self.ensure_ok


class FakeWelfareView:
    def __init__(self, screen, visible=True):
        self.screen = screen
        self.visible = visible
        self.confirm = None
        self.done = False
        self.closed = 0
        self.scrolls = 0
        self.enter_ok = True

    def snapshot(self):
        return self.screen

    def is_visible(self, screen=None):
        return self.visible

    def enter(self, timeout=None):
        self.visible = self.enter_ok
        return self.enter_ok

    def scroll_to_top(self, times=None):
        self.scrolls += 1

    def wait_signin_modal(self, timeout=None):
        return self.confirm

    def wait_signin_done(self, timeout=None):
        return self.done

    def close_modal(self, timeout=None):
        self.closed += 1
        return True


class FakeCtx:
    def __init__(self, nav, device):
        self.nav = nav
        self.device = device
        nav.device = device

    def progress(self, label=""):
        return None


def make_ctx(view, activity=config.WELFARE_ACTIVITY, xml=None):
    screen = make_screen(xml or welfare_xml(), activity=activity)
    nav = FakeNav(screen, view)
    device = FakeDevice(screen)
    # view 与 nav/device 共用同一份快照来源，便于流程测试。
    if isinstance(view, FakeWelfareView):
        view.screen = screen
    return FakeCtx(nav, device)


class DailySignInTaskTest(unittest.TestCase):
    def test_run_clicks_entry_and_confirm(self):
        view = FakeWelfareView(make_screen(welfare_xml()))
        view.confirm = find_signin_confirm(make_screen(modal_xml()))
        view.done = True
        ctx = make_ctx(view)
        task = DailySignInTask(max_scrolls=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "今日签到成功")
        self.assertEqual(result.evidence.get("state"), "signed")
        self.assertEqual(result.evidence.get("title"), "今日签到 3888")
        self.assertEqual(result.evidence.get("button"), "立即签到 +3888金币")
        self.assertEqual(ctx.device.clicks, [
            (807, 672, 1017, 774), (156, 1581, 924, 1713)])
        self.assertEqual(view.closed, 1)

    def test_already_signed_does_not_click(self):
        # 整行已移除：列表扫到底且每屏可读 → 确认今日已签到。
        xml = (welfare_xml(signin=False)
               + node("如有疑问参考《活动规则》",
                      bounds="[300,2100][780,2160]"))
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)
        task = DailySignInTask(max_scrolls=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已签到")
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertTrue(result.evidence.get("reached_bottom"))
        self.assertEqual(ctx.device.clicks, [])
        self.assertEqual(view.closed, 0)

    def test_already_signed_row_button_changed(self):
        xml = (node("日常任务", bounds="[27,522][1053,636]")
               + node("今日签到 3888", bounds="[63,663][789,729]")
               + node("明日再来", bounds="[807,672][1017,774]",
                      clickable=True))
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)

        result = DailySignInTask(max_scrolls=0).run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertEqual(result.evidence.get("button"), "明日再来")
        self.assertEqual(ctx.device.clicks, [])

    def test_already_signed_modal_closes_without_confirm(self):
        view = FakeWelfareView(make_screen(welfare_xml()))
        view.confirm = None
        ctx = make_ctx(view)
        done_modal = make_screen(modal_xml(confirm=False, done=True))
        ctx.device.on_click = lambda: setattr(view, "screen", done_modal)
        task = DailySignInTask(max_scrolls=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已签到")
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertEqual(ctx.device.clicks, [(807, 672, 1017, 774)])
        self.assertEqual(view.closed, 1)

    def test_missing_modal_retries_then_blocked(self):
        view = FakeWelfareView(make_screen(welfare_xml()),
                               visible=True)
        view.confirm = None
        ctx = make_ctx(view)
        task = DailySignInTask(max_attempts=2, max_scrolls=0)

        with mock.patch("coinpilot.apps.hema.tasks.daily_signin.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertIn("2 次", result.reason)
        self.assertEqual(result.evidence.get("state"), "modal_missing")
        self.assertEqual(result.evidence.get("title"), "今日签到 3888")
        self.assertEqual(ctx.device.clicks, [(807, 672, 1017, 774)] * 2)
        self.assertEqual(view.closed, 0)

    def test_confirm_without_done_blocked_after_attempts(self):
        view = FakeWelfareView(make_screen(welfare_xml()))
        view.confirm = find_signin_confirm(make_screen(modal_xml()))
        view.done = False
        ctx = make_ctx(view)
        task = DailySignInTask(max_attempts=2, max_scrolls=0)

        with mock.patch("coinpilot.apps.hema.tasks.daily_signin.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "confirm_failed")
        self.assertEqual(result.evidence.get("button"), "立即签到 +3888金币")
        self.assertEqual(ctx.device.clicks, [
            (807, 672, 1017, 774), (156, 1581, 924, 1713)] * 2)
        self.assertEqual(view.closed, 2)

    def test_modal_without_confirm_button_is_failed(self):
        view = FakeWelfareView(make_screen(welfare_xml()))
        view.confirm = None
        ctx = make_ctx(view)
        modal = make_screen(modal_xml(confirm=False, done=False))
        ctx.device.on_click = lambda: setattr(view, "screen", modal)
        task = DailySignInTask(max_attempts=1, max_scrolls=0)

        with mock.patch("coinpilot.apps.hema.tasks.daily_signin.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertIn("无法识别确认按钮", result.reason)
        self.assertEqual(result.evidence.get("state"), "modal_unrecognized")

    def test_no_task_list_raises_unavailable_error(self):
        # 页面可读但完全没有日常任务列表标记 → 确认入口不存在。
        xml = (node("福利中心", bounds="[0,0][1080,267]")
               + node("去百度天天领现金", bounds="[63,900][789,960]")
               + node("去赚钱", bounds="[807,910][1017,990]",
                      clickable=True)
               + node("如有疑问参考《活动规则》",
                      bounds="[300,2100][780,2160]"))
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)
        task = DailySignInTask(max_scrolls=0)

        with mock.patch.object(config, "WELFARE_CONTENT_WAIT", 0), \
                mock.patch("coinpilot.apps.hema.modules."
                           "welfare_locator.time.sleep"):
            with self.assertRaises(TaskUnavailableError) as raised:
                task.run(ctx)

        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(raised.exception.code, "unavailable.entry_missing")
        self.assertEqual(raised.exception.evidence.get("task_key"),
                         "daily-signin")
        self.assertEqual(raised.exception.evidence.get("state"), "not_found")
        self.assertEqual(ctx.device.clicks, [])

    def test_unreadable_pages_block_instead_of_done(self):
        # 行缺失但存在不可读屏（H5 节点缺失且无 OCR）→ BLOCKED，不误报已签到。
        view = FakeWelfareView(make_screen(welfare_xml(signin=False)))
        ctx = make_ctx(view, xml=welfare_xml(signin=False))
        task = DailySignInTask(max_scrolls=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "unconfirmed")
        self.assertEqual(ctx.device.clicks, [])

    def test_run_blocks_when_enter_fails(self):
        view = FakeWelfareView(make_screen(welfare_xml()), visible=False)
        view.enter_ok = False
        ctx = make_ctx(view, activity=config.PLAYER_ACTIVITY)
        ctx.nav.ensure_ok = False
        result = DailySignInTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "enter_failed")

    def test_run_blocks_without_welfare_view(self):
        view = FakeWelfareView(make_screen(welfare_xml()))
        ctx = make_ctx(view)
        ctx.nav._view = None
        result = DailySignInTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "no_view")

    def test_start_ensures_welfare_from_drama(self):
        view = FakeWelfareView(make_screen(welfare_xml()), visible=False)
        ctx = make_ctx(view, activity=config.PLAYER_ACTIVITY)
        task = DailySignInTask()

        self.assertTrue(task.start(ctx))
        self.assertEqual(ctx.nav.ensure_calls, 1)
        self.assertEqual(ctx.nav.ensure_targets, [ModuleId.WELFARE])

    def test_start_falls_back_to_view_enter(self):
        view = FakeWelfareView(make_screen(welfare_xml()), visible=False)
        ctx = make_ctx(view, activity=config.PLAYER_ACTIVITY)
        ctx.nav.ensure_ok = False
        task = DailySignInTask()

        self.assertTrue(task.start(ctx))
        self.assertEqual(ctx.nav.ensure_calls, 1)
        self.assertTrue(view.visible)

    def test_start_fails_when_ensure_and_enter_fail(self):
        view = FakeWelfareView(make_screen(welfare_xml()), visible=False)
        view.enter_ok = False
        ctx = make_ctx(view, activity=config.PLAYER_ACTIVITY)
        ctx.nav.ensure_ok = False
        task = DailySignInTask()

        self.assertFalse(task.start(ctx))

    def test_can_start_in_drama_or_welfare(self):
        view = FakeWelfareView(make_screen(welfare_xml()))
        ctx = make_ctx(view)
        self.assertTrue(DailySignInTask().can_start(ctx))

        drama_screen = make_screen("<hierarchy/>",
                                   activity=config.PLAYER_ACTIVITY)
        ctx.nav.screen = drama_screen
        ctx.device.screen = drama_screen
        self.assertTrue(DailySignInTask().can_start(ctx))

        other = make_screen("<hierarchy/>", activity="OtherActivity",
                            pkg="com.example.other")
        ctx.nav.screen = other
        ctx.device.screen = other
        self.assertFalse(DailySignInTask().can_start(ctx))

    def test_is_done_only_reads_welfare(self):
        task = DailySignInTask()
        view = FakeWelfareView(make_screen(welfare_xml()))
        ctx = make_ctx(view)
        self.assertFalse(task.is_done(ctx))

        # 严格版本：只有「日常任务」标题没有「今日签到」行时不能直接判 done，
        # 交给 run 扫描全列表后再判断。
        ctx.nav.screen = make_screen(welfare_xml(signin=False))
        self.assertIsNone(task.is_done(ctx))

        ctx.nav.screen = make_screen("<hierarchy/>",
                                     activity=config.PLAYER_ACTIVITY)
        self.assertIsNone(task.is_done(ctx))

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            DailySignInTask(max_attempts=0)
        with self.assertRaises(ValueError):
            DailySignInTask(max_scrolls=-1)
        with self.assertRaises(ValueError):
            DailySignInTask(modal_timeout=-1)


class FakeViewDevice:
    """WelfareView 直接持有的 device/nav 假对象。"""

    def __init__(self, activity, screen):
        self.screen = screen
        self.activity = activity
        self.clicks = []
        self.backs = 0
        self.swipes = 0
        self.activity_after_click = None
        self.on_click = None

    def app_current(self):
        return self.screen.pkg, self.activity

    def dump(self):
        return self.screen.xml

    def window_size(self):
        return 1080, 2310

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.activity_after_click is not None:
            self.activity = self.activity_after_click
        if self.on_click is not None:
            self.on_click()

    def press_back(self):
        self.backs += 1

    def swipe(self, *args, **kwargs):
        self.swipes += 1


class FakeViewNav:
    def __init__(self, device):
        self.device = device

    def snapshot(self):
        return self.device.screen


class WelfareViewTest(unittest.TestCase):
    def make_view(self, activity, xml, overlays=None):
        device = FakeViewDevice(activity, make_screen(xml, activity=activity))
        nav = FakeViewNav(device)
        return WelfareView(device, nav, overlays), device

    def test_enter_clicks_welfare_entry(self):
        drama = node("领100金币", rid=config.WELFARE_TEXT_RID,
                     bounds="[861,850][1044,910]", clickable=True)
        view, device = self.make_view(config.PLAYER_ACTIVITY, drama)
        device.activity_after_click = config.WELFARE_ACTIVITY

        self.assertTrue(view.enter(timeout=1))
        self.assertEqual(device.clicks, [(861, 850, 1044, 910)])

    def test_enter_skips_when_already_in_welfare(self):
        view, device = self.make_view(config.WELFARE_ACTIVITY,
                                      welfare_xml())
        self.assertTrue(view.enter(timeout=1))
        self.assertEqual(device.clicks, [])

    def test_enter_main_activity_welfare_tab_by_bottom_tab(self):
        # 3.17+：首页没有金币控件，点底部「赚钱」tab 切到同一 Activity 的福利中心。
        home_xml = node("", bounds="[460,2173][621,2330]",
                        rid="com.dz.hmjc:id/lv_welfare_bottom")
        view, device = self.make_view(config.HOME_ACTIVITY, home_xml)
        welfare_screen = make_screen(welfare_xml() + bottom_nav_xml(),
                                     activity=config.HOME_ACTIVITY)
        device.on_click = lambda: setattr(device, "screen", welfare_screen)

        self.assertTrue(view.enter(timeout=1))
        self.assertEqual(device.clicks, [(460, 2173, 621, 2330)])

    def test_wait_welfare_detects_main_activity_tab(self):
        device = FakeViewDevice(
            config.HOME_ACTIVITY,
            make_screen(welfare_xml() + bottom_nav_xml(),
                        activity=config.HOME_ACTIVITY))
        self.assertTrue(welfare.in_welfare_device(device))
        self.assertTrue(welfare.in_welfare_center_screen(device.screen))

        home = FakeViewDevice(
            config.HOME_ACTIVITY,
            make_screen(node("剧名", rid=config.DRAMA_NAME_NEW_RID)
                        + bottom_nav_xml(),
                        activity=config.HOME_ACTIVITY))
        self.assertFalse(welfare.in_welfare_device(home))
        self.assertFalse(welfare.in_welfare_center_screen(home.screen))

    def test_wait_modal_and_done(self):
        view, _ = self.make_view(config.WELFARE_ACTIVITY, modal_xml())
        self.assertIsNotNone(view.wait_signin_modal(timeout=1))

        done_view, _ = self.make_view(
            config.WELFARE_ACTIVITY, modal_xml(confirm=False, done=True))
        self.assertTrue(done_view.wait_signin_done(timeout=1))

    def test_wait_done_rejects_pending_modal(self):
        view, _ = self.make_view(config.WELFARE_ACTIVITY, modal_xml())
        self.assertFalse(view.wait_signin_done(timeout=0.01))

    def test_close_modal_clicks_top_right_image(self):
        view, device = self.make_view(config.WELFARE_ACTIVITY, modal_xml())
        welfare_screen = make_screen(welfare_xml())
        device.on_click = lambda: setattr(device, "screen", welfare_screen)

        self.assertTrue(view.close_modal(timeout=1))
        self.assertEqual(device.clicks, [(894, 507, 966, 579)])

    def test_close_modal_falls_back_to_back(self):
        xml = (node("连续签到得金币", bounds="[140,660][940,760]")
               + node("明日签到可领", bounds="[150,880][560,940]"))
        view, device = self.make_view(config.WELFARE_ACTIVITY, xml)
        welfare_screen = make_screen(welfare_xml())
        device.on_click = lambda: setattr(device, "screen", welfare_screen)
        # press_back 也视为关闭成功
        original_back = device.press_back

        def back():
            original_back()
            device.screen = welfare_screen

        device.press_back = back

        self.assertTrue(view.close_modal(timeout=1))
        self.assertEqual(device.clicks, [])
        self.assertEqual(device.backs, 1)


class RegistryTest(unittest.TestCase):
    def test_task_registered(self):
        spec = HEMA.tasks["daily-signin"]
        self.assertEqual(spec.label, "今日签到")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.capture_policy, "on_blocked")
        self.assertIn("max_attempts", spec.param_names())
        self.assertEqual(TASK_ALIASES["签到"], "daily-signin")

    def test_cli_params(self):
        parser = build_parser(HEMA)
        args = parser.parse_args(["--hema-signin-attempts", "3",
                                  "--hema-signin-modal-timeout", "2",
                                  "--hema-signin-confirm-timeout", "7",
                                  "--hema-signin-max-scrolls", "1"])
        params = build_task_params(args, HEMA)["daily-signin"]
        self.assertEqual(params["max_attempts"], 3)
        self.assertEqual(params["modal_timeout"], 2)
        self.assertEqual(params["confirm_timeout"], 7)
        self.assertEqual(params["max_scrolls"], 1)


class CoinBalanceEvidenceTest(unittest.TestCase):
    def test_done_evidence_has_standard_fields_and_balance(self):
        xml = (node("福利中心", bounds="[0,0][1080,267]")
               + node("21056金币", bounds="[84,276][270,324]"))
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)

        result = CoinBalanceTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence.get("coins"), 21056)
        self.assertEqual(result.evidence.get("source"), "21056金币")
        for key in ("title", "description", "button", "state"):
            self.assertIn(key, result.evidence)
        self.assertEqual(result.evidence.get("state"), "read")

    def test_blocked_evidence_has_standard_fields(self):
        xml = node("福利中心", bounds="[0,0][1080,267]")
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)

        with mock.patch.object(config, "BALANCE_READ_ATTEMPTS", 1), \
                mock.patch("coinpilot.apps.hema.tasks.coin_balance.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare_locator.time.sleep"):
            result = CoinBalanceTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.code, "blocked.transient")
        for key in ("title", "description", "button", "state"):
            self.assertIn(key, result.evidence)
        self.assertEqual(result.evidence.get("state"), "missing")

    def test_sticky_balance_fallback_when_top_nodes_missing(self):
        # 0.202 残缺 H5 树：顶部只有「日常任务」标题，余额标签/数字条缺失；
        # 小滑一段后吸顶栏的纯文本「N积分」进入无障碍树即可读取。
        partial_xml = (node("福利中心", bounds="[0,0][1080,267]")
                       + node("日常任务", bounds="[27,522][1053,636]"))
        sticky_xml = (node("福利中心", bounds="[0,0][1080,267]")
                      + node("14225积分", bounds="[84,273][270,324]")
                      + node("日常任务", bounds="[27,522][1053,636]"))
        sticky = make_screen(sticky_xml)
        view = FakeWelfareView(make_screen(partial_xml))
        ctx = make_ctx(view, xml=partial_xml)

        def swipe():
            ctx.nav.screen = sticky
            view.screen = sticky
            ctx.device.screen = sticky

        ctx.device.on_swipe = swipe

        with mock.patch.object(config, "BALANCE_READ_ATTEMPTS", 1), \
                mock.patch("coinpilot.apps.hema.tasks.coin_balance.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare_locator.time.sleep"):
            result = CoinBalanceTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence.get("coins"), 14225)
        self.assertEqual(result.evidence.get("source"), "14225积分")
        self.assertEqual(result.evidence.get("state"), "read")
        self.assertEqual(ctx.device.swipes, 1)

    def test_reload_welfare_fallback_when_partial_tree(self):
        # 吸顶文本也读不到时，离开并重新进入福利中心（重载 H5 页面）再读。
        partial_xml = (node("福利中心", bounds="[0,0][1080,267]")
                       + node("日常任务", bounds="[27,522][1053,636]"))
        reloaded_xml = (node("福利中心", bounds="[0,0][1080,267]")
                        + node("16067积分", bounds="[84,273][270,324]")
                        + node("日常任务", bounds="[27,522][1053,636]"))
        partial = make_screen(partial_xml)
        drama = make_screen(partial_xml, activity=config.PLAYER_ACTIVITY)
        reloaded = make_screen(reloaded_xml)
        view = FakeWelfareView(partial)
        ctx = make_ctx(view, xml=partial_xml)
        leaves = []
        enters = []

        def leave(_ctx):
            leaves.append(1)
            view.visible = False
            ctx.nav.screen = drama
            ctx.device.screen = drama
            ctx.device._activity = config.PLAYER_ACTIVITY

        def enter(timeout=None):
            enters.append(timeout)
            view.visible = True
            view.screen = reloaded
            ctx.nav.screen = reloaded
            ctx.device.screen = reloaded
            ctx.device._activity = config.WELFARE_ACTIVITY
            return True

        with mock.patch.object(welfare, "leave_welfare", side_effect=leave), \
                mock.patch.object(view, "enter", side_effect=enter), \
                mock.patch.object(config, "BALANCE_READ_ATTEMPTS", 1), \
                mock.patch("coinpilot.apps.hema.tasks.coin_balance.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare_locator.time.sleep"):
            result = CoinBalanceTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("coins"), 16067)
        self.assertEqual(result.evidence.get("source"), "16067积分")
        self.assertEqual(result.evidence.get("state"), "read")
        self.assertEqual(len(leaves), 1)
        self.assertEqual(len(enters), 1)
        self.assertEqual(ctx.device.swipes, 1)  # 吸顶兜底小滑一次

    def test_reload_skipped_when_still_in_welfare(self):
        # 无法离开福利中心时不重载页面，避免原地循环。
        xml = (node("福利中心", bounds="[0,0][1080,267]")
               + node("日常任务", bounds="[27,522][1053,636]"))
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)
        enters = []

        with mock.patch.object(welfare, "leave_welfare", return_value=None), \
                mock.patch.object(view, "enter",
                                  side_effect=lambda timeout=None: enters.append(1) or True), \
                mock.patch.object(config, "BALANCE_READ_ATTEMPTS", 1), \
                mock.patch("coinpilot.apps.hema.tasks.coin_balance.time.sleep"), \
                mock.patch("coinpilot.apps.hema.modules.welfare_locator.time.sleep"):
            result = CoinBalanceTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "missing")
        self.assertEqual(enters, [])

    def test_reads_jifen_balance_top_text(self):
        xml = (node("福利中心", bounds="[0,0][1080,267]")
               + node("16067积分", bounds="[84,273][270,324]"))
        view = FakeWelfareView(make_screen(xml))
        ctx = make_ctx(view, xml=xml)

        result = CoinBalanceTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("coins"), 16067)
        self.assertEqual(result.evidence.get("source"), "16067积分")
        self.assertEqual(result.evidence.get("state"), "read")

    def test_starts_mid_list_scrolls_to_top_before_reading(self):
        top_xml = (node("福利中心", bounds="[0,0][1080,267]")
                   + node("16067积分", bounds="[84,273][270,324]")
                   + node("日常任务", bounds="[27,522][1053,636]"))
        mid_xml = (node("福利中心", bounds="[0,0][1080,267]")
                   + node("看小视频领积分 最高3300",
                          bounds="[63,900][789,966]")
                   + node("去观看", bounds="[807,909][1017,1011]",
                          clickable=True)
                   + node("0积分", bounds="[573,1614][648,1653]"))
        top = make_screen(top_xml)
        mid = make_screen(mid_xml)
        view = FakeWelfareView(mid)
        nav = FakeNav(mid, view)
        device = FakeDevice(mid)

        def swipe():
            nav.screen = top
            view.screen = top
            device.screen = top

        device.on_swipe = swipe
        ctx = FakeCtx(nav, device)
        with mock.patch(
                "coinpilot.apps.hema.modules.welfare_locator.time.sleep"):
            result = CoinBalanceTask().run(ctx)

        self.assertGreaterEqual(device.swipes, 1)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("coins"), 16067)
        self.assertEqual(result.evidence.get("source"), "16067积分")

    def test_mid_list_jifen_not_misread_as_balance(self):
        # 顶部余额滚出屏幕时，列表里的「0积分」不能被当作余额。
        xml = (node("福利中心", bounds="[0,0][1080,267]")
               + node("看小视频领积分 最高3300",
                      bounds="[63,900][789,966]")
               + node("0积分", bounds="[573,1614][648,1653]"))
        screen = make_screen(xml)
        self.assertEqual(parse_coin_balance(screen, (1080, 2310)),
                         (None, ""))


class EntryDevice:
    """记录点击的假设备：点中 ``enters_on`` 这个 bounds 才算进入福利中心。"""

    def __init__(self, enters_on=None, activity=config.HOME_ACTIVITY):
        self.enters_on = enters_on
        self.activity = activity
        self.clicks = []
        self.backs = 0

    def app_current(self):
        return config.APP_PACKAGE, self.activity

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if bounds == self.enters_on:
            self.activity = config.WELFARE_ACTIVITY

    def press_back(self):
        self.backs += 1
        self.activity = config.HOME_ACTIVITY


class WelfareEntryTargetTest(unittest.TestCase):
    """2027-01-02 真机实测几何：容器中心是环形进度/倒计时，入口只点文案或环。"""

    CONTAINER = (860, 605, 1080, 922)
    CLOSE_X = (1008, 695, 1051, 738)
    CTA = (879, 850, 1028, 910)

    def _home_xml(self, cta: bool = True) -> str:
        parts = [
            node("", bounds="[860,605][1080,922]",
                 rid=config.WELFARE_CONTAINER_RID,
                 cls="android.widget.ViewGroup"),
            node("", bounds="[1008,695][1051,738]", clickable=True,
                 rid=config.WELFARE_CLOSE_RID, cls="android.widget.ImageView"),
            node("", bounds="[884,738][1022,876]", clickable=True,
                 rid=config.WELFARE_BKG_RID, cls="android.widget.Button"),
            node("", bounds="[884,738][1022,876]",
                 rid=config.WELFARE_RING_RID, cls="android.widget.View"),
        ]
        if cta:
            parts.append(node("领40金币", bounds="[879,850][1028,910]",
                              clickable=True, rid=config.WELFARE_TEXT_RID))
        return "".join(parts)

    def test_prefers_cta_text(self):
        screen = make_screen(self._home_xml())
        self.assertEqual(welfare.entry_bounds(screen), self.CTA)

    def test_container_falls_back_to_ring(self):
        # 文案节点缺失时先点环形进度（201 实测 4/4，文案条 0/4）。
        screen = make_screen(self._home_xml(cta=False))
        self.assertEqual(welfare.entry_bounds(screen), (884, 738, 1022, 876))

    def test_cta_band_avoids_container_center_and_close_x(self):
        # 文案条只能当环之后的后备，且不能覆盖容器整体/关闭 X。
        screen = make_screen(self._home_xml(cta=False))
        targets = welfare.entry_targets(screen)
        labels = [label for label, _ in targets]
        self.assertIn("金币控件文案条", labels)
        self.assertLess(labels.index("金币控件环"),
                        labels.index("金币控件文案条"))
        x1, y1, x2, y2 = dict(targets)["金币控件文案条"]
        self.assertGreaterEqual(y1, self.CTA[1])
        self.assertLessEqual(y2, self.CONTAINER[3])
        self.assertTrue(self.CONTAINER[0] < x1 < x2 < self.CONTAINER[2])
        self.assertFalse(
            x1 < self.CLOSE_X[2] and x2 > self.CLOSE_X[0]
            and y1 < self.CLOSE_X[3] and y2 > self.CLOSE_X[1],
            "文案条不能覆盖关闭 X")
        self.assertNotEqual((x1, y1, x2, y2), self.CONTAINER)

    def test_targets_never_include_close_x(self):
        for cta in (True, False):
            screen = make_screen(self._home_xml(cta=cta))
            targets = welfare.entry_targets(screen)
            self.assertTrue(targets)
            self.assertNotIn(self.CLOSE_X, [bounds for _, bounds in targets])

    def test_enter_tries_next_target_until_success(self):
        # 201 实测：环没点中时（例如界面被广告抢走/无反应）换文案条再试。
        ring = (884, 738, 1022, 876)
        screen = make_screen(self._home_xml(cta=False))
        band = dict(welfare.entry_targets(screen))["金币控件文案条"]
        device = EntryDevice(enters_on=band)

        with mock.patch.object(config, "WELFARE_ENTER_RETRY_WAIT", 0.01), \
                mock.patch("coinpilot.timing.time.sleep"):
            ok = welfare.enter_welfare_device(device, timeout=0.01,
                                             screen=screen)

        self.assertTrue(ok)
        self.assertEqual(device.clicks, [ring, band])

    def test_enter_returns_false_after_all_targets(self):
        device = EntryDevice(enters_on=None)
        screen = make_screen(self._home_xml())

        with mock.patch.object(config, "WELFARE_ENTER_RETRY_WAIT", 0.01), \
                mock.patch("coinpilot.timing.time.sleep"):
            ok = welfare.enter_welfare_device(device, timeout=0.01,
                                             screen=screen)

        self.assertFalse(ok)
        self.assertEqual(len(device.clicks), 3)

    def test_enter_recovers_when_tap_opens_ad(self):
        # 201 上点入口可能把界面带到百度激励广告；换下一个目标前先按返回。
        ring = (884, 738, 1022, 876)
        screen = make_screen(self._home_xml(cta=False))
        band = dict(welfare.entry_targets(screen))["金币控件文案条"]
        device = EntryDevice(enters_on=band)

        original = device.click_bounds

        def click_then_ad(bounds):
            original(bounds)
            if bounds == ring:
                device.activity = "com.baidu.mobads.sdk.api.AppActivity"

        device.click_bounds = click_then_ad
        with mock.patch.object(config, "WELFARE_ENTER_RETRY_WAIT", 0.01), \
                mock.patch("coinpilot.timing.time.sleep"):
            ok = welfare.enter_welfare_device(device, timeout=0.01,
                                             screen=screen)

        self.assertTrue(ok)
        self.assertEqual(device.backs, 1)


if __name__ == "__main__":
    unittest.main()
