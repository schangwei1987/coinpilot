# -*- coding: utf-8 -*-
"""河马剧场「平分金币」：入口定位、活动页状态、浮层与任务流程测试。"""
import unittest
from contextlib import contextmanager
from unittest import mock

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules import welfare
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.welfare import (WelfareView,
                                                find_modal_close,
                                                find_split_coin_checkin_button,
                                                in_split_coin_page,
                                                split_coin_confirmed,
                                                split_coin_done,
                                                split_coin_modal_open,
                                                split_coin_page_state,
                                                split_coin_row_state)
from coinpilot.apps.hema.tasks.registry import TASK_ALIASES
from coinpilot.apps.hema.tasks.split_coin import SplitCoinTask
from coinpilot.cli import build_parser, build_task_params
from coinpilot.modules.base import ModuleMatch
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskResult, TaskStatus, TaskUnavailableError


WINDOW = (1080, 2340)
ROW_BUTTON = (807, 1509, 1017, 1611)
CHECKIN_BUTTON = (246, 1428, 834, 1596)
VIDEO_BUTTON = (180, 1404, 900, 1536)
MODAL_CLOSE = (894, 744, 966, 816)
REMIND_VIEW = (45, 2094, 1035, 2133)


def node(text: str = "", bounds: str = "[0,0][10,10]", clickable: bool = False,
         rid: str = "", cls: str = "android.widget.TextView",
         desc: str = "") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.WELFARE_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def welfare_xml(title: str = "平分金币 66亿",
                desc: str = "再打卡5天可获平分资格",
                button: str = "去打卡", visible: bool = True,
                header: bool = True) -> str:
    parts = []
    if header:
        parts.append(node("日常任务", bounds="[27,522][1053,636]"))
    if not visible:
        parts.append(node(title, bounds="[0,0][0,0]"))
        parts.append(node(desc, bounds="[0,0][0,0]"))
        parts.append(node(button, bounds="[0,0][0,0]", clickable=True))
        return "".join(parts)
    parts.append(node(title, bounds="[63,1500][789,1566]"))
    parts.append(node(desc, bounds="[63,1575][429,1617]"))
    parts.append(node(button, bounds="[807,1509][1017,1611]",
                      clickable=True))
    return "".join(parts)


def page_xml(button_text: str = "",
             desc: str = "再连续打卡5天，获得平分资格",
             modal: bool = False) -> str:
    parts = [
        node("河马剧场", bounds="[0,0][1080,2202]",
             cls="android.webkit.WebView"),
        node("返回", bounds="[33,150][123,240]", clickable=True,
             cls="android.widget.Image"),
        node("规则", bounds="[957,150][1047,240]", clickable=True,
             cls="android.widget.Image"),
        node("连续打卡7天", bounds="[0,249][1080,357]"),
        node("平分66亿金币", bounds="[0,366][1080,471]"),
        node("12.23准时开奖", bounds="[0,468][1080,516]"),
        node(button_text, bounds="[246,1428][834,1596]", clickable=True),
        node(desc, bounds="[90,1674][990,1722]"),
        node("", bounds="[45,2094][1035,2133]", clickable=True,
             cls="android.view.View"),
        node("开启活动提醒", bounds="[414,2094][606,2133]"),
    ]
    if modal:
        parts.extend([
            node("", bounds="[894,744][966,816]", clickable=True,
                 cls="android.widget.Image"),
            node("已完成今日打卡", bounds="[159,915][921,972]"),
            node("已有51.5万人打卡，预计可平分10金币",
                 bounds="[159,981][693,1062]"),
            node("看视频最高再领 2664 金币", bounds="[180,1404][900,1536]",
                 clickable=True),
        ])
    return "".join(parts)


class FakeView:
    """与 ctx.nav 共用 screen 的福利中心门面假对象。"""

    def __init__(self, screen):
        self.screen = screen
        self.closed = 0
        self.entered = 0
        self.enter_ok = True
        self.on_close = None
        self.close_calls = []

    def snapshot(self):
        return self.screen

    def is_visible(self, screen=None):
        return welfare.in_welfare_center_screen(screen or self.screen)

    def enter(self, timeout=None):
        self.entered += 1
        return self.enter_ok

    def close_modal(self, timeout=None, is_open=None):
        self.closed += 1
        self.close_calls.append(is_open)
        if self.on_close is not None:
            self.on_close()
        return True


class FakeDevice:
    def __init__(self, view):
        self.view = view
        self.clicks = []
        self.swipes = 0
        self.backs = 0
        self.on_click = None
        self.on_back = None
        self.adb_mode_entries = 0
        self.adb_mode_active = False

    @contextmanager
    def adb_dump_mode(self):
        self.adb_mode_entries += 1
        self.adb_mode_active = True
        try:
            yield self
        finally:
            self.adb_mode_active = False

    def app_current(self):
        screen = self.view.screen
        return screen.pkg, screen.activity

    def window_size(self):
        return WINDOW

    def click_bounds(self, bounds):
        self.clicks.append(tuple(bounds))
        if self.on_click is not None:
            self.on_click(tuple(bounds))

    def swipe(self, *args, **kwargs):
        self.swipes += 1

    def press_back(self):
        self.backs += 1
        if self.on_back is not None:
            self.on_back()


class FakeNav:
    def __init__(self, view, device):
        self.view_obj = view
        self.device = device
        self.ensure_ok = True
        self.ensure_targets = []
        self.home_screen = None
        self.app = HEMA

    def snapshot(self):
        return self.view_obj.screen

    def identify_screen(self, screen):
        if screen.pkg != config.APP_PACKAGE:
            return ModuleMatch(ModuleId.OTHER, 0)
        return ModuleMatch(ModuleId.DRAMA, 80)

    def view(self, module_id):
        return self.view_obj if module_id is ModuleId.WELFARE else None

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensure_targets.append(target)
        if self.ensure_ok and self.home_screen is not None:
            self.view_obj.screen = self.home_screen
        return self.ensure_ok


class FakeCtx:
    def __init__(self, view, device, nav):
        self.view = view
        self.device = device
        self.nav = nav

    def progress(self, label=""):
        return None


def make_ctx(xml: str | None = None, activity=config.WELFARE_ACTIVITY,
             screen=None):
    if screen is None:
        xml = welfare_xml() if xml is None else xml
        screen = make_screen(xml, activity=activity)
    view = FakeView(screen)
    device = FakeDevice(view)
    nav = FakeNav(view, device)
    nav.home_screen = make_screen(welfare_xml())
    return FakeCtx(view, device, nav)


class SplitCoinWelfareRowTest(unittest.TestCase):
    def test_title_rule_matches_dynamic_pool(self):
        state = welfare.split_coin_row_state(
            welfare.WelfareTaskRow(title="平分金币 66亿",
                                   button_text="去打卡"))
        self.assertEqual(state, "pending")
        state = welfare.split_coin_row_state(
            welfare.WelfareTaskRow(title="平分金币 66亿",
                                   button_text="已打卡"))
        self.assertEqual(state, "done")

    def test_row_parser_pairs_title_desc_button(self):
        screen = make_screen(welfare_xml())
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW, swipe=lambda *a, **k: None),
            snapshot=lambda: screen, use_ocr=False)
        rows = locator.visible_rows(screen)
        split = [row for row in rows
                 if welfare.SPLIT_COIN_ROW_QUERY.matches(row)]
        self.assertEqual(len(split), 1)
        row = split[0]
        self.assertEqual(row.title, "平分金币 66亿")
        self.assertEqual(row.description, "再打卡5天可获平分资格")
        self.assertEqual(row.button_text, "去打卡")
        self.assertEqual(row.button_bounds, ROW_BUTTON)

    def test_other_task_title_not_matched(self):
        screen = make_screen(
            node("看剧领金币 90", bounds="[63,1500][789,1566]")
            + node("去领取", bounds="[807,1509][1017,1611]", clickable=True))
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
            use_ocr=False)
        rows = [row for row in locator.visible_rows(screen)
                if welfare.SPLIT_COIN_ROW_QUERY.matches(row)]
        self.assertEqual(rows, [])

    def test_state_with_locator(self):
        for button, expected in (("去打卡", "pending"),
                                 ("已打卡", "done")):
            screen = make_screen(welfare_xml(button=button))
            locator = welfare.WelfareTaskLocator(
                mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
                use_ocr=False)
            state, row = welfare.split_coin_state_with_locator(locator, screen)
            self.assertEqual(state, expected)
            self.assertIsNotNone(row)

        hidden = make_screen(welfare_xml(visible=False))
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: hidden,
            use_ocr=False)
        self.assertEqual(
            welfare.split_coin_state_with_locator(locator, hidden),
            ("unknown", None))


class SplitCoinPageTest(unittest.TestCase):
    def test_in_page_requires_activity_and_anchor(self):
        self.assertTrue(in_split_coin_page(
            make_screen(page_xml(), activity=config.WEB_ACTIVITY)))
        self.assertFalse(in_split_coin_page(
            make_screen(page_xml(), activity=config.WELFARE_ACTIVITY)))
        self.assertFalse(in_split_coin_page(
            make_screen(node("开红包最高5万金币"),
                        activity=config.WEB_ACTIVITY)))

    def test_pending_blank_button(self):
        screen = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        state, button = split_coin_page_state(screen, WINDOW)
        self.assertEqual(state, "pending")
        self.assertEqual(button.bounds, CHECKIN_BUTTON)

    def test_pending_with_label_button(self):
        screen = make_screen(page_xml(button_text="立即打卡"),
                             activity=config.WEB_ACTIVITY)
        state, button = split_coin_page_state(screen, WINDOW)
        self.assertEqual(state, "pending")
        self.assertEqual(button.bounds, CHECKIN_BUTTON)

    def test_done_when_buy_again(self):
        screen = make_screen(
            page_xml(button_text="明天再来",
                     desc="再连续打卡4天，获得平分资格"),
            activity=config.WEB_ACTIVITY)
        state, button = split_coin_page_state(screen, WINDOW)
        self.assertEqual(state, "done")
        self.assertIsNone(button)
        self.assertTrue(split_coin_done(screen))

    def test_button_finder_ignores_video_and_reminder(self):
        xml = (page_xml() + node("看视频最高再领 2664 金币",
                                 bounds="[180,1404][900,1536]",
                                 clickable=True))
        # 去掉空白打卡按钮，只剩视频按钮与提醒开关：都不能被识别为打卡按钮。
        xml = xml.replace(
            node("", bounds="[246,1428][834,1596]", clickable=True), "")
        screen = make_screen(xml, activity=config.WEB_ACTIVITY)
        self.assertIsNone(find_split_coin_checkin_button(screen, WINDOW))

    def test_modal_open_and_confirmed(self):
        modal = make_screen(page_xml(modal=True),
                            activity=config.WEB_ACTIVITY)
        self.assertTrue(split_coin_modal_open(modal))
        self.assertTrue(split_coin_confirmed(modal))

        plain = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        self.assertFalse(split_coin_modal_open(plain))
        self.assertFalse(split_coin_confirmed(plain))

        done = make_screen(page_xml(button_text="明天再来"),
                           activity=config.WEB_ACTIVITY)
        self.assertTrue(split_coin_confirmed(done))

    def test_generic_modal_close_matches_anonymous_top_right_image(self):
        modal = make_screen(page_xml(modal=True),
                            activity=config.WEB_ACTIVITY)
        close = find_modal_close(modal, WINDOW)
        self.assertIsNotNone(close)
        self.assertEqual(close.bounds, MODAL_CLOSE)

        xml = node("", bounds="[100,744][172,816]", clickable=True,
                   cls="android.widget.Image")
        self.assertIsNone(find_modal_close(
            make_screen(xml, activity=config.WEB_ACTIVITY), WINDOW))

    def test_close_modal_uses_custom_is_open(self):
        """WelfareView.close_modal 可复用到平分金币浮层。"""
        modal_xml = page_xml(modal=True)
        modal_screen = make_screen(modal_xml, activity=config.WEB_ACTIVITY)
        plain_screen = make_screen(page_xml(button_text="明天再来"),
                                   activity=config.WEB_ACTIVITY)

        class Device:
            def __init__(self):
                self.screen = modal_screen
                self.clicks = []
                self.backs = 0

            def window_size(self):
                return WINDOW

            def click_bounds(self, bounds):
                self.clicks.append(tuple(bounds))
                self.screen = plain_screen

            def press_back(self):
                self.backs += 1

        class Nav:
            def __init__(self, device):
                self.device = device

            def snapshot(self):
                return self.device.screen

        device = Device()
        view = WelfareView(device, Nav(device))
        self.assertTrue(view.close_modal(
            timeout=0, is_open=welfare.split_coin_modal_open))
        self.assertEqual(device.clicks, [MODAL_CLOSE])


class SplitCoinTaskTest(unittest.TestCase):
    def _bind_flow(self, ctx, page_screen, modal_screen, closed_screen,
                   welfare_screen):
        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_screen
            elif bounds == CHECKIN_BUTTON:
                ctx.view.screen = modal_screen

        def on_close():
            ctx.view.screen = closed_screen

        def on_back():
            ctx.view.screen = welfare_screen

        ctx.device.on_click = on_click
        ctx.view.on_close = on_close
        ctx.device.on_back = on_back

    def test_run_clicks_entry_and_checkin_then_closes_modal(self):
        welfare_screen = make_screen(welfare_xml())
        page_screen = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        modal_screen = make_screen(page_xml(modal=True),
                                   activity=config.WEB_ACTIVITY)
        closed_screen = make_screen(
            page_xml(button_text="明天再来",
                     desc="再连续打卡4天，获得平分资格"),
            activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        self._bind_flow(ctx, page_screen, modal_screen, closed_screen,
                        welfare_screen)
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0, close_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "平分金币打卡成功")
        self.assertEqual(result.evidence.get("state"), "checked_in")
        self.assertTrue(result.evidence.get("modal"))
        self.assertEqual(result.evidence.get("title"), "连续打卡7天")
        self.assertEqual(result.evidence.get("button"),
                         config.SPLIT_COIN_MODAL_HINT)
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, CHECKIN_BUTTON])
        self.assertNotIn(VIDEO_BUTTON, ctx.device.clicks)
        self.assertNotIn(REMIND_VIEW, ctx.device.clicks)
        self.assertEqual(ctx.view.closed, 1)
        self.assertIs(ctx.view.close_calls[0],
                      welfare.split_coin_modal_open)
        self.assertEqual(ctx.device.adb_mode_entries, 1)
        self.assertFalse(ctx.device.adb_mode_active)

    def test_success_via_button_change_without_modal(self):
        welfare_screen = make_screen(welfare_xml())
        page_screen = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        done_screen = make_screen(
            page_xml(button_text="明天再来",
                     desc="再连续打卡4天，获得平分资格"),
            activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_screen
            elif bounds == CHECKIN_BUTTON:
                ctx.view.screen = done_screen

        ctx.device.on_click = on_click
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0, close_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("state"), "checked_in")
        self.assertFalse(result.evidence.get("modal"))
        self.assertEqual(ctx.view.closed, 0)

    def test_already_checked_in_row_does_not_click(self):
        xml = welfare_xml(desc="再打卡4天可获平分资格", button="已打卡")
        ctx = make_ctx(xml=xml)
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已打卡")
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertEqual(result.evidence.get("button"), "已打卡")
        self.assertEqual(ctx.device.clicks, [])

    def test_stale_row_page_done_returns_already_done(self):
        welfare_screen = make_screen(welfare_xml())
        done_page = make_screen(
            page_xml(button_text="明天再来",
                     desc="再连续打卡4天，获得平分资格"),
            activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", done_page)
            if b == ROW_BUTTON else None)
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已打卡")
        self.assertEqual(result.evidence.get("state"), "page_done")
        self.assertEqual(result.evidence.get("button"),
                         config.SPLIT_COIN_PAGE_DONE_TEXT)
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON])
        self.assertEqual(ctx.device.backs, 1)

    def test_not_found_raises_unavailable_error(self):
        xml = (node("日常任务", bounds="[27,522][1053,636]")
               + node("看剧领金币 90", bounds="[63,663][789,729]")
               + node("去领取", bounds="[807,672][1017,774]", clickable=True)
               + node("如有疑问参考《活动规则》",
                      bounds="[300,2100][780,2160]"))
        ctx = make_ctx(xml=xml)
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)

        with self.assertRaises(TaskUnavailableError) as raised:
            task.run(ctx)

        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(raised.exception.code, "unavailable.entry_missing")
        self.assertEqual(raised.exception.evidence.get("task_key"),
                         "split-coin")
        self.assertEqual(raised.exception.evidence.get("task"), "平分金币")
        self.assertEqual(ctx.device.clicks, [])

    def test_unreadable_pages_block(self):
        ctx = make_ctx(xml=node("日常任务", bounds="[27,522][1053,636]"))
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)
        with mock.patch.object(config, "WELFARE_CONTENT_WAIT", 0), \
                mock.patch("coinpilot.apps.hema.modules."
                           "welfare_locator.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "unconfirmed")
        self.assertEqual(ctx.device.clicks, [])

    def test_modal_missing_retries_then_blocked(self):
        welfare_screen = make_screen(welfare_xml())
        page_screen = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_screen

        ctx.device.on_click = on_click
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = SplitCoinTask(max_attempts=2, max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.split_coin.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertIn("2 次", result.reason)
        self.assertEqual(result.evidence.get("state"), "confirm_failed")
        self.assertEqual(ctx.device.clicks,
                         [ROW_BUTTON, CHECKIN_BUTTON] * 2)
        self.assertEqual(ctx.device.backs, 2)

    def test_page_timeout_retries_then_blocked(self):
        welfare_screen = make_screen(welfare_xml())
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = lambda bounds: None
        task = SplitCoinTask(max_attempts=2, max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.split_coin.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "page_timeout")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON] * 2)

    def test_page_loaded_without_recognizable_button_fails(self):
        welfare_screen = make_screen(welfare_xml())
        page_xml_no_button = "".join([
            node("连续打卡7天", bounds="[0,249][1080,357]"),
            node("12.23准时开奖", bounds="[0,468][1080,516]"),
            node("再连续打卡5天，获得平分资格",
                 bounds="[90,1674][990,1722]"),
        ])
        page_screen = make_screen(page_xml_no_button,
                                  activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", page_screen)
            if b == ROW_BUTTON else None)
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = SplitCoinTask(max_scrolls=0, page_timeout=0,
                             confirm_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.rule_mismatch")
        self.assertIn("无法识别", result.reason)
        self.assertEqual(result.evidence.get("state"),
                         "button_unrecognized")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON])

    def test_run_blocks_when_enter_fails(self):
        view = FakeView(make_screen(page_xml(),
                                    activity=config.WEB_ACTIVITY))
        device = FakeDevice(view)
        nav = FakeNav(view, device)
        nav.ensure_ok = False
        view.enter_ok = False
        ctx = FakeCtx(view, device, nav)

        result = SplitCoinTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "enter_failed")

    def test_run_blocks_without_welfare_view(self):
        ctx = make_ctx()
        ctx.nav.view_obj = None
        result = SplitCoinTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "no_view")

    def test_start_ensures_welfare(self):
        view = FakeView(make_screen(page_xml(),
                                    activity=config.WEB_ACTIVITY))
        device = FakeDevice(view)
        nav = FakeNav(view, device)
        nav.home_screen = make_screen(welfare_xml())
        ctx = FakeCtx(view, device, nav)

        self.assertTrue(SplitCoinTask().start(ctx))
        self.assertEqual(nav.ensure_targets, [ModuleId.WELFARE])
        self.assertTrue(welfare.in_welfare_center_screen(view.screen))

    def test_can_start_in_drama_or_welfare(self):
        ctx = make_ctx()
        self.assertTrue(SplitCoinTask().can_start(ctx))

        drama = make_screen("<hierarchy/>", activity=config.PLAYER_ACTIVITY)
        ctx.view.screen = drama
        self.assertTrue(SplitCoinTask().can_start(ctx))

        other = make_screen("<hierarchy/>", activity="OtherActivity",
                            pkg="com.example.other")
        ctx.view.screen = other
        self.assertFalse(SplitCoinTask().can_start(ctx))

    def test_is_done_reads_welfare_row(self):
        task = SplitCoinTask()
        ctx = make_ctx(xml=welfare_xml())
        self.assertFalse(task.is_done(ctx))

        ctx.view.screen = make_screen(welfare_xml(button="已打卡"))
        self.assertTrue(task.is_done(ctx))

        # 只看到日常任务列表头、没有平分金币行 → 交给 run 扫描。
        ctx.view.screen = make_screen(welfare_xml(visible=False))
        self.assertIsNone(task.is_done(ctx))

        ctx.view.screen = make_screen(
            page_xml(), activity=config.WEB_ACTIVITY)
        self.assertIsNone(task.is_done(ctx))

    def test_finish_closes_split_modal(self):
        modal = make_screen(page_xml(modal=True),
                            activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=modal)
        task = SplitCoinTask(close_timeout=0)
        task.finish(ctx)
        self.assertEqual(ctx.view.closed, 1)
        self.assertIs(ctx.view.close_calls[0],
                      welfare.split_coin_modal_open)

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            SplitCoinTask(max_attempts=0)
        with self.assertRaises(ValueError):
            SplitCoinTask(max_scrolls=-1)
        with self.assertRaises(ValueError):
            SplitCoinTask(page_timeout=-1)
        with self.assertRaises(ValueError):
            SplitCoinTask(confirm_timeout=-1)


class SplitCoinRegistryTest(unittest.TestCase):
    def test_task_registered(self):
        spec = HEMA.tasks["split-coin"]
        self.assertEqual(spec.label, "平分金币")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.capture_policy, "on_blocked")
        self.assertIn("max_attempts", spec.param_names())
        self.assertEqual(TASK_ALIASES["平分金币"], "split-coin")
        self.assertEqual(TASK_ALIASES["pingfen"], "split-coin")

    def test_cli_params(self):
        parser = build_parser(HEMA)
        args = parser.parse_args([
            "--hema-split-attempts", "3",
            "--hema-split-page-timeout", "2",
            "--hema-split-confirm-timeout", "7",
            "--hema-split-max-scrolls", "1",
        ])
        params = build_task_params(args, HEMA)["split-coin"]
        self.assertEqual(params["max_attempts"], 3)
        self.assertEqual(params["page_timeout"], 2)
        self.assertEqual(params["confirm_timeout"], 7)
        self.assertEqual(params["max_scrolls"], 1)


if __name__ == "__main__":
    unittest.main()
