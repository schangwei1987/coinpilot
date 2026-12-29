# -*- coding: utf-8 -*-
"""河马剧场「惊喜签到额外领」：入口定位、浮层关闭与任务流程测试。"""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules import welfare
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.welfare import (WelfareView,
                                                find_surprise_signin_modal_dismiss,
                                                surprise_signin_modal_from_ocr,
                                                surprise_signin_modal_open,
                                                surprise_signin_modal_signature,
                                                surprise_signin_row_state,
                                                text_slice_bounds)
from coinpilot.apps.hema.modules.welfare_locator import OcrLine
from coinpilot.apps.hema.tasks import surprise_signin as surprise_module
from coinpilot.apps.hema.tasks.registry import TASK_ALIASES
from coinpilot.apps.hema.tasks.surprise_signin import SurpriseSignInTask
from coinpilot.cli import build_parser, build_task_params
from coinpilot.modules.base import ModuleMatch
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskStatus


WINDOW = (1080, 2310)
ROW_BUTTON = (807, 672, 1017, 774)
VIDEO_BUTTON = (180, 1404, 900, 1536)
MODAL_CLOSE_A = (886, 394, 958, 466)
MODAL_CLOSE_B = (886, 638, 958, 710)
CANCEL_LINE = (365, 1337, 714, 1375)
CANCEL_LINE_B = (365, 1483, 714, 1521)


def node(text: str = "", bounds: str = "[0,0][10,10]", clickable: bool = False,
         rid: str = "", cls: str = "android.widget.TextView",
         desc: str = "") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.HOME_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def balance_xml(label: str = "金币余额(币)") -> str:
    return node(label, bounds="[63,303][540,354]", clickable=True)


def welfare_xml(title: str = "惊喜签到额外领",
                desc: str = "12/14-12/20，每日签到领金币",
                button: str = "去领取", card: bool = True,
                top: bool = True,
                balance_label: str = "金币余额(币)") -> str:
    parts = []
    if top:
        parts.append(balance_xml(balance_label))
    parts.append(node("福利中心", bounds="[50,156][273,212]"))
    if card:
        parts.append(node("惊喜奖励", bounds="[27,522][1053,636]"))
        parts.append(node(title, bounds="[63,663][789,729]"))
        parts.append(node(desc, bounds="[63,738][543,780]"))
        parts.append(node(button, bounds="[807,672][1017,774]",
                          clickable=True))
    parts.append(node("日常任务", bounds="[27,1083][1053,1197]"))
    parts.append(node("看小视频领金币 最高1650",
                      bounds="[63,1224][789,1290]"))
    parts.append(node("去观看", bounds="[807,1233][1017,1335]",
                      clickable=True))
    return "".join(parts)


def reward_modal_xml() -> str:
    return (
        node("恭喜你获得", bounds="[426,832][654,876]")
        + node("57182", bounds="[282,920][712,1045]")
        + node("金币", bounds="[704,990][803,1043]")
        + node("看视频最高再领1650金币", bounds="[233,1198][845,1247]",
               clickable=True)
        + node("3s自动领金币 | 取消", bounds="[365,1337][714,1375]")
        + node("", bounds="[886,394][958,466]", clickable=True,
               cls="android.widget.Image")
    )


def double_modal_xml() -> str:
    return (
        node("再看一个视频即可获得", bounds="[310,1060][770,1110]")
        + node("双倍金币", bounds="[410,1160][670,1230]")
        + node("领取", bounds="[180,1306][900,1410]", clickable=True)
        + node("3s自动领金币 | 取消", bounds="[365,1483][714,1521]")
        + node("", bounds="[886,638][958,710]", clickable=True,
               cls="android.widget.Image")
    )


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def sleep(self, seconds):
        self.now += max(0.001, seconds)

    def monotonic(self):
        return self.now


class FakeView:
    def __init__(self, screen):
        self.screen = screen
        self.closed = 0
        self.entered = 0
        self.enter_ok = True
        self.on_close = None

    def snapshot(self):
        return self.screen

    def is_visible(self, screen=None):
        return welfare.in_welfare_center_screen(screen or self.screen)

    def enter(self, timeout=None):
        self.entered += 1
        return self.enter_ok

    def close_modal(self, timeout=None, is_open=None):
        self.closed += 1
        if self.on_close is not None:
            self.on_close()
        return True


class FakeDevice:
    def __init__(self, view):
        self.view = view
        self.clicks = []
        self.swipes = []
        self.backs = 0
        self.on_click = None
        self.on_swipe = None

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
        self.swipes.append(args)
        if self.on_swipe is not None:
            self.on_swipe(args)

    def press_back(self):
        self.backs += 1

    def screenshot(self):
        raise AssertionError("测试不应触发截图/OCR")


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


def make_ctx(xml: str | None = None,
             activity: str = config.HOME_ACTIVITY, screen=None):
    if screen is None:
        xml = welfare_xml() if xml is None else xml
        screen = make_screen(xml, activity=activity)
    view = FakeView(screen)
    device = FakeDevice(view)
    nav = FakeNav(view, device)
    nav.home_screen = make_screen(welfare_xml())
    return FakeCtx(view, device, nav)


def cancel_bounds(line_bounds=CANCEL_LINE):
    return text_slice_bounds(line_bounds, "3s自动领金币 | 取消", "取消")


def make_task(**kwargs):
    defaults = dict(enter_timeout=0, confirm_timeout=2.0,
                    close_timeout=0.0, poll_interval=0.1,
                    max_attempts=1, max_modals=4, max_scrolls=0,
                    scroll_interval=0.0, max_ad_steps=4)
    defaults.update(kwargs)
    return SurpriseSignInTask(**defaults)


def run_with_clock(task, ctx, clock=None):
    clock = clock or FakeClock()
    fake_time = SimpleNamespace(sleep=clock.sleep,
                                monotonic=clock.monotonic)
    with mock.patch.object(surprise_module, "time", fake_time), \
            mock.patch.object(config, "WELFARE_CONTENT_WAIT", 0), \
            mock.patch.object(config, "WELFARE_CONTENT_POLL", 0):
        return task.run(ctx)


class SurpriseSignInRowTest(unittest.TestCase):
    def test_rule_and_row_states(self):
        self.assertEqual(
            surprise_signin_row_state(
                welfare.WelfareTaskRow(title="惊喜签到额外领",
                                       button_text="去领取")),
            "pending")
        self.assertEqual(
            surprise_signin_row_state(
                welfare.WelfareTaskRow(title="惊喜签到额外领",
                                       button_text="已领取")),
            "done")

    def test_row_parser_pairs_title_desc_button(self):
        screen = make_screen(welfare_xml())
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW, swipe=lambda *a, **k: None),
            snapshot=lambda: screen, use_ocr=False)
        rows = [row for row in locator.visible_rows(screen)
                if welfare.SURPRISE_SIGNIN_ROW_QUERY.matches(row)]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.title, "惊喜签到额外领")
        self.assertEqual(row.description, "12/14-12/20，每日签到领金币")
        self.assertEqual(row.button_text, "去领取")
        self.assertEqual(row.button_bounds, ROW_BUTTON)

    def test_state_with_locator(self):
        for button, expected in (("去领取", "pending"),
                                 ("已领取", "done")):
            screen = make_screen(welfare_xml(button=button))
            locator = welfare.WelfareTaskLocator(
                mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
                use_ocr=False)
            state, row = welfare.surprise_signin_state_with_locator(
                locator, screen)
            self.assertEqual(state, expected)
            self.assertIsNotNone(row)

        empty = make_screen(welfare_xml(card=False))
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: empty,
            use_ocr=False)
        self.assertEqual(
            welfare.surprise_signin_state_with_locator(locator, empty),
            ("unknown", None))

    def test_other_title_not_matched(self):
        xml = (node("今日签到 3888", bounds="[63,663][789,729]")
               + node("去签到", bounds="[807,672][1017,774]", clickable=True))
        screen = make_screen(xml)
        locator = welfare.WelfareTaskLocator(
            mock.Mock(window_size=lambda: WINDOW), snapshot=lambda: screen,
            use_ocr=False)
        rows = [row for row in locator.visible_rows(screen)
                if welfare.SURPRISE_SIGNIN_ROW_QUERY.matches(row)]
        self.assertEqual(rows, [])

    def test_top_visible_requires_balance_header_in_upper_area(self):
        screen = make_screen(welfare_xml())
        self.assertTrue(welfare.welfare_top_visible(screen, WINDOW))
        points = make_screen(welfare_xml(balance_label="积分余额"))
        self.assertTrue(welfare.welfare_top_visible(points, WINDOW))
        low = make_screen(
            node("金币余额(币)", bounds="[63,1500][540,1550]"))
        self.assertFalse(welfare.welfare_top_visible(low, WINDOW))
        low_points = make_screen(
            node("积分余额", bounds="[63,1500][540,1550]"))
        self.assertFalse(welfare.welfare_top_visible(low_points, WINDOW))
        offscreen = make_screen(
            node("金币余额(币)", bounds="[0,0][0,0]"))
        self.assertFalse(welfare.welfare_top_visible(offscreen, WINDOW))


class SurpriseSignInModalTest(unittest.TestCase):
    def test_reward_and_double_modals_detected(self):
        reward = make_screen(reward_modal_xml())
        self.assertTrue(surprise_signin_modal_open(reward))
        sig = surprise_signin_modal_signature(reward)
        self.assertIn("恭喜你获得", sig)
        self.assertIn("看视频最高再领", sig)

        double = make_screen(double_modal_xml())
        self.assertTrue(surprise_signin_modal_open(double))
        sig2 = surprise_signin_modal_signature(double)
        self.assertIn("再看一个视频", sig2)
        self.assertIn("双倍金币", sig2)
        self.assertNotEqual(sig, sig2)

        plain = make_screen(welfare_xml())
        self.assertFalse(surprise_signin_modal_open(plain))
        self.assertEqual(surprise_signin_modal_signature(plain), ())

    def test_signature_ignores_countdown_number(self):
        xml_a = node("恭喜你获得", bounds="[426,832][654,876]") + node(
            "3s自动领金币 | 取消", bounds="[365,1337][714,1375]")
        xml_b = node("恭喜你获得", bounds="[426,832][654,876]") + node(
            "2s自动领金币 | 取消", bounds="[365,1337][714,1375]")
        self.assertEqual(surprise_signin_modal_signature(make_screen(xml_a)),
                         surprise_signin_modal_signature(make_screen(xml_b)))

    def test_cancel_slice_avoids_auto_claim_side(self):
        screen = make_screen(reward_modal_xml())
        target = find_surprise_signin_modal_dismiss(screen, WINDOW)
        self.assertIsNotNone(target)
        bounds, method = target
        self.assertEqual(method, "cancel")
        x1, y1, x2, y2 = bounds
        self.assertEqual(y1, 1337)
        # 「取消」位于整行右侧，点击中心必须落在右半段而不是「自动领金币」。
        center_x = (x1 + x2) / 2.0
        self.assertGreater(center_x, 640)
        self.assertLessEqual(center_x, 714)
        self.assertNotEqual(bounds, VIDEO_BUTTON)

    def test_cancel_exact_node_and_close_x_fallback(self):
        xml = (node("恭喜你获得", bounds="[426,832][654,876]")
               + node("取消", bounds="[640,1330][710,1380]", clickable=True))
        target = find_surprise_signin_modal_dismiss(make_screen(xml), WINDOW)
        self.assertEqual(target, ((640, 1330, 710, 1380), "cancel"))

        xml_no_cancel = (
            node("恭喜你获得", bounds="[426,832][654,876]")
            + node("", bounds="[886,394][958,466]", clickable=True,
                   cls="android.widget.Image"))
        target = find_surprise_signin_modal_dismiss(
            make_screen(xml_no_cancel), WINDOW)
        self.assertEqual(target, (MODAL_CLOSE_A, "close_x"))

    def test_prefer_close_x(self):
        screen = make_screen(reward_modal_xml())
        bounds, method = find_surprise_signin_modal_dismiss(
            screen, WINDOW, prefer="close_x")
        self.assertEqual(method, "close_x")
        self.assertEqual(bounds, MODAL_CLOSE_A)

    def test_dismiss_never_targets_video_cta(self):
        xml = (node("看视频最高再领1650金币",
                    bounds="[233,1198][845,1247]", clickable=True)
               + node("", bounds="[886,394][958,466]", clickable=True,
                      cls="android.widget.Image"))
        for prefer in ("cancel", "close_x"):
            target = find_surprise_signin_modal_dismiss(
                make_screen(xml), WINDOW, prefer=prefer)
            self.assertNotEqual(target[0], VIDEO_BUTTON)

    def test_ocr_fallback(self):
        lines = [
            OcrLine("恭喜你获得", (426, 832, 654, 876)),
            OcrLine("3s自动领金币「取消", (365, 1337, 714, 1375)),
        ]
        opened, bounds = surprise_signin_modal_from_ocr(lines)
        self.assertTrue(opened)
        self.assertIsNotNone(bounds)
        center_x = (bounds[0] + bounds[2]) / 2.0
        self.assertGreater(center_x, 640)

        opened, bounds = surprise_signin_modal_from_ocr(
            [OcrLine("日常任务", (27, 1083, 1053, 1197))])
        self.assertFalse(opened)
        self.assertIsNone(bounds)


class SurpriseSignInTaskTest(unittest.TestCase):
    def _bind_modal_flow(self, ctx, welfare_after, modal_1, modal_2=None):
        """点击去领取后依次展示浮层；点取消/关闭 X 推进到下一屏。"""
        cancel1 = cancel_bounds()
        cancel2 = cancel_bounds(CANCEL_LINE_B)

        def on_click(bounds):
            screen = ctx.view.screen
            if bounds == ROW_BUTTON:
                ctx.view.screen = modal_1
            elif bounds == cancel1:
                ctx.view.screen = modal_2 or welfare_after
            elif bounds == cancel2:
                ctx.view.screen = welfare_after
            elif bounds == MODAL_CLOSE_A:
                ctx.view.screen = modal_2 or welfare_after
            elif bounds == MODAL_CLOSE_B:
                ctx.view.screen = welfare_after
            del screen

        ctx.device.on_click = on_click
        return cancel1, cancel2

    def test_run_claims_and_closes_two_modal_types(self):
        welfare_after = make_screen(welfare_xml(card=False))
        reward = make_screen(reward_modal_xml())
        double = make_screen(double_modal_xml())
        ctx = make_ctx()
        cancel1, cancel2 = self._bind_modal_flow(
            ctx, welfare_after, reward, double)
        task = make_task()

        result = run_with_clock(task, ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "惊喜签到成功")
        self.assertEqual(result.evidence.get("state"), "card_removed")
        self.assertEqual(result.evidence.get("title"), "惊喜签到额外领")
        self.assertEqual(result.evidence.get("button"), "去领取")
        self.assertEqual(result.evidence.get("modal_rounds"), 2)
        self.assertEqual(result.evidence.get("modal_methods"),
                         ["cancel", "cancel"])
        modals = result.evidence.get("modals")
        self.assertTrue(any("恭喜你获得" in text for text in modals))
        self.assertTrue(any("再看一个视频" in text for text in modals))
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, cancel1, cancel2])
        self.assertNotIn(VIDEO_BUTTON, ctx.device.clicks)

    def test_cancel_not_closing_falls_back_to_close_x(self):
        welfare_after = make_screen(welfare_xml(card=False))
        reward = make_screen(reward_modal_xml())
        ctx = make_ctx()

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = reward
            elif bounds == MODAL_CLOSE_A:
                ctx.view.screen = welfare_after

        ctx.device.on_click = on_click
        task = make_task()

        result = run_with_clock(task, ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("modal_methods"), ["close_x"])
        self.assertEqual(ctx.device.clicks[0], ROW_BUTTON)
        self.assertEqual(ctx.device.clicks[-1], MODAL_CLOSE_A)
        self.assertEqual(len(ctx.device.clicks), 3)

    def test_already_claimed_row_does_not_click(self):
        ctx = make_ctx(xml=welfare_xml(button="已领取"))
        result = run_with_clock(make_task(), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已领取")
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertEqual(result.evidence.get("button"), "已领取")
        self.assertEqual(ctx.device.clicks, [])

    def test_absent_card_at_top_is_already_done(self):
        ctx = make_ctx(xml=welfare_xml(card=False))
        result = run_with_clock(make_task(), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已领取")
        self.assertEqual(result.evidence.get("state"), "absent")
        self.assertEqual(ctx.device.clicks, [])

    def test_absent_card_on_points_balance_device_is_already_done(self):
        # 新版顶部为「积分余额」且卡片下线：应直接判 absent，不再回顶拖拽。
        xml = (balance_xml("积分余额")
               + node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,522][1053,636]"))
        ctx = make_ctx(xml=xml)
        result = run_with_clock(make_task(max_scrolls=3), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已领取")
        self.assertEqual(result.evidence.get("state"), "absent")
        self.assertEqual(ctx.device.swipes, [])
        self.assertEqual(ctx.device.clicks, [])

    def test_points_balance_device_still_claims_when_card_present(self):
        ctx = make_ctx(
            xml=welfare_xml(balance_label="积分余额"))
        reward = make_screen(reward_modal_xml())
        welfare_after = make_screen(
            welfare_xml(card=False, balance_label="积分余额"))

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = reward
            elif bounds == cancel_bounds():
                ctx.view.screen = welfare_after

        ctx.device.on_click = on_click
        result = run_with_clock(make_task(), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.reason, "惊喜签到成功")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, cancel_bounds()])

    def test_scrolled_page_swipes_to_top_then_finds_card(self):
        scrolled = make_screen(
            node("看小视频领金币 最高1650", bounds="[63,300][789,366]")
            + node("去观看", bounds="[807,309][1017,411]", clickable=True)
            + node("日常任务", bounds="[27,180][1053,260]"))
        top = make_screen(welfare_xml())
        ctx = make_ctx(screen=scrolled)
        ctx.device.on_swipe = lambda _args: setattr(ctx.view, "screen", top)
        reward = make_screen(reward_modal_xml())
        welfare_after = make_screen(welfare_xml(card=False))

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = reward
            elif bounds == cancel_bounds():
                ctx.view.screen = welfare_after

        ctx.device.on_click = on_click
        result = run_with_clock(make_task(max_scrolls=2), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(len(ctx.device.swipes), 1)
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, cancel_bounds()])

    def test_unconfirmed_when_not_at_top_and_no_scroll_budget(self):
        scrolled = make_screen(
            node("日常任务", bounds="[27,180][1053,260]"))
        ctx = make_ctx(screen=scrolled)
        result = run_with_clock(make_task(max_scrolls=0), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "not_at_top")
        self.assertEqual(ctx.device.clicks, [])

    def test_incomplete_title_only_is_blocked(self):
        xml = (balance_xml()
               + node("惊喜签到额外领", bounds="[63,663][789,729]")
               + node("日常任务", bounds="[27,1083][1053,1197]"))
        ctx = make_ctx(xml=xml)
        result = run_with_clock(make_task(), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "incomplete_row")
        self.assertEqual(ctx.device.clicks, [])

    def test_ambiguous_rows_block(self):
        xml = (balance_xml()
               + node("福利中心", bounds="[50,156][273,212]")
               + node("惊喜签到额外领", bounds="[63,663][789,729]")
               + node("12/14-12/20，每日签到领金币",
                      bounds="[63,738][543,780]")
               + node("去领取", bounds="[807,672][1017,774]", clickable=True)
               + node("惊喜签到额外领", bounds="[63,900][789,966]")
               + node("12/14-12/20，每日签到领金币",
                      bounds="[63,975][543,1017]")
               + node("去领取", bounds="[807,909][1017,1011]", clickable=True))
        ctx = make_ctx(xml=xml)
        result = run_with_clock(make_task(), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "ambiguous")
        self.assertEqual(ctx.device.clicks, [])

    def test_auto_ad_escorted_then_done(self):
        welfare_after = make_screen(welfare_xml(card=False))
        ad_xml = (
            node("53 | 跳过", bounds="[780,150][960,230]", clickable=True)
        )
        ad = make_screen(ad_xml,
                         activity="com.sigmob.sdk.base.common."
                                  "PortraitAdActivity")
        confirm_xml = (
            node("是否放弃领奖?", bounds="[300,1000][780,1100]")
            + node("是", bounds="[230,1200][380,1280]", clickable=True)
            + node("否", bounds="[600,1200][760,1280]", clickable=True)
        )
        confirm = make_screen(
            confirm_xml,
            activity="com.sigmob.sdk.base.common.PortraitAdActivity")
        ctx = make_ctx()

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = ad
            elif bounds == (780, 150, 960, 230):
                ctx.view.screen = confirm
            elif bounds == (230, 1200, 380, 1280):
                ctx.view.screen = welfare_after

        ctx.device.on_click = on_click
        result = run_with_clock(make_task(close_timeout=0.0), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("ad_escapes"), 1)
        self.assertEqual(result.evidence.get("state"), "card_removed")
        # 不能点「否」按钮。
        self.assertNotIn((600, 1200, 760, 1280), ctx.device.clicks)

    def test_auto_ad_stuck_blocks(self):
        ad = make_screen(
            node("广告", bounds="[0,2000][200,2100]"),
            activity="com.qq.e.ads.PortraitADActivity")
        ctx = make_ctx()
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", ad) if b == ROW_BUTTON
            else None)
        result = run_with_clock(
            make_task(max_ad_steps=2, confirm_timeout=1.0), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "ad_stuck")
        self.assertEqual(result.reason, "自动弹出的广告无法关闭")
        self.assertGreaterEqual(ctx.device.backs, 2)

    def test_modal_unclosed_blocks(self):
        reward = make_screen(reward_modal_xml())
        ctx = make_ctx()
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", reward)
            if b == ROW_BUTTON else None)
        result = run_with_clock(make_task(close_timeout=0.0), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "modal_unclosed")
        self.assertNotIn(VIDEO_BUTTON, ctx.device.clicks)

    def test_too_many_modals_blocks(self):
        reward = make_screen(reward_modal_xml())
        double = make_screen(double_modal_xml())
        welfare_after = make_screen(welfare_xml(card=False))
        ctx = make_ctx()
        cancel1 = cancel_bounds()
        cancel2 = cancel_bounds(CANCEL_LINE_B)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = reward
            elif bounds == cancel1:
                ctx.view.screen = double
            elif bounds == cancel2:
                ctx.view.screen = reward

        ctx.device.on_click = on_click
        ctx.view.screen = make_screen(welfare_xml())
        del welfare_after
        result = run_with_clock(make_task(max_modals=1), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "too_many_modals")
        self.assertEqual(result.evidence.get("modal_rounds"), 1)

    def test_modal_seen_counts_success_when_card_refresh_lags(self):
        reward = make_screen(reward_modal_xml())
        still_there = make_screen(welfare_xml())
        ctx = make_ctx()
        cancel1 = cancel_bounds()

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = reward
            elif bounds == cancel1:
                ctx.view.screen = still_there

        ctx.device.on_click = on_click
        result = run_with_clock(make_task(confirm_timeout=0.5), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("state"), "modal_seen")
        self.assertFalse(result.evidence.get("verified"))

    def test_click_without_effect_retries_then_blocks(self):
        ctx = make_ctx()
        result = run_with_clock(
            make_task(confirm_timeout=0.5, max_attempts=2), ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertIn("2 次", result.reason)
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, ROW_BUTTON])

    def test_row_done_after_click_is_done(self):
        claimed_row = make_screen(welfare_xml(button="已领取"))
        ctx = make_ctx()
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", claimed_row)
            if b == ROW_BUTTON else None)
        result = run_with_clock(make_task(), ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence.get("state"), "row_done")
        self.assertEqual(result.evidence.get("button"), "已领取")

    def test_absent_entry_is_already_done_and_enter_failure_blocks(self):
        # 有日常任务列表但没有卡片，且余额区可见 → 已领取（done.already_done）。
        xml = (balance_xml()
               + node("福利中心", bounds="[50,156][273,212]")
               + node("日常任务", bounds="[27,1083][1053,1197]"))
        ctx = make_ctx(xml=xml)
        result = run_with_clock(make_task(), ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.evidence.get("state"), "absent")

        # 进入福利中心失败 → BLOCKED enter_failed。
        other = make_screen("<hierarchy/>", activity="OtherActivity")
        view = FakeView(other)
        device = FakeDevice(view)
        nav = FakeNav(view, device)
        nav.ensure_ok = False
        view.enter_ok = False
        ctx2 = FakeCtx(view, device, nav)
        result2 = run_with_clock(make_task(), ctx2)
        self.assertEqual(result2.status, TaskStatus.BLOCKED)
        self.assertEqual(result2.evidence.get("state"), "enter_failed")

    def test_run_blocks_without_welfare_view(self):
        ctx = make_ctx()
        ctx.nav.view_obj = None
        result = SurpriseSignInTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "no_view")

    def test_start_ensures_welfare(self):
        view = FakeView(make_screen("<hierarchy/>",
                                    activity="OtherActivity"))
        device = FakeDevice(view)
        nav = FakeNav(view, device)
        nav.home_screen = make_screen(welfare_xml())
        ctx = FakeCtx(view, device, nav)

        self.assertTrue(make_task().start(ctx))
        self.assertEqual(nav.ensure_targets, [ModuleId.WELFARE])
        self.assertTrue(welfare.in_welfare_center_screen(view.screen))

    def test_can_start_in_drama_or_welfare(self):
        ctx = make_ctx()
        self.assertTrue(make_task().can_start(ctx))

        drama = make_screen("<hierarchy/>", activity=config.PLAYER_ACTIVITY)
        ctx.view.screen = drama
        self.assertTrue(make_task().can_start(ctx))

        other = make_screen("<hierarchy/>", activity="OtherActivity",
                            pkg="com.example.other")
        ctx.view.screen = other
        self.assertFalse(make_task().can_start(ctx))

    def test_is_done_reads_welfare_row(self):
        task = make_task()
        ctx = make_ctx(xml=welfare_xml())
        self.assertFalse(task.is_done(ctx))

        ctx.view.screen = make_screen(welfare_xml(button="已领取"))
        self.assertTrue(task.is_done(ctx))

        ctx.view.screen = make_screen(welfare_xml(card=False))
        self.assertIsNone(task.is_done(ctx))

        ctx.view.screen = make_screen(reward_modal_xml())
        self.assertIsNone(task.is_done(ctx))

    def test_finish_closes_residual_modal(self):
        reward = make_screen(reward_modal_xml())
        welfare_after = make_screen(welfare_xml(card=False))
        ctx = make_ctx(screen=reward)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", welfare_after))
        fake_time = SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0)
        with mock.patch.object(surprise_module, "time", fake_time):
            make_task().finish(ctx)
        self.assertEqual(ctx.device.clicks, [cancel_bounds()])

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            SurpriseSignInTask(poll_interval=0)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(max_attempts=0)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(max_modals=0)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(max_scrolls=-1)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(max_ad_steps=0)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(enter_timeout=-1)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(confirm_timeout=-1)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(close_timeout=-1)
        with self.assertRaises(ValueError):
            SurpriseSignInTask(scroll_interval=-1)


class SurpriseSignInRegistryTest(unittest.TestCase):
    def test_task_registered(self):
        spec = HEMA.tasks["surprise-signin"]
        self.assertEqual(spec.label, "惊喜签到额外领")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.capture_policy, "on_blocked")
        self.assertIn("max_modals", spec.param_names())
        self.assertEqual(TASK_ALIASES["惊喜签到额外领"], "surprise-signin")
        self.assertEqual(TASK_ALIASES["京喜签到额外领"], "surprise-signin")

    def test_cli_params(self):
        parser = build_parser(HEMA)
        args = parser.parse_args([
            "--hema-surprise-attempts", "3",
            "--hema-surprise-confirm-timeout", "5",
            "--hema-surprise-close-timeout", "0.5",
            "--hema-surprise-poll-interval", "0.1",
            "--hema-surprise-max-modals", "2",
            "--hema-surprise-max-scrolls", "4",
            "--hema-surprise-max-ad-steps", "6",
        ])
        params = build_task_params(args, HEMA)["surprise-signin"]
        self.assertEqual(params["max_attempts"], 3)
        self.assertEqual(params["confirm_timeout"], 5)
        self.assertEqual(params["close_timeout"], 0.5)
        self.assertEqual(params["poll_interval"], 0.1)
        self.assertEqual(params["max_modals"], 2)
        self.assertEqual(params["max_scrolls"], 4)
        self.assertEqual(params["max_ad_steps"], 6)


if __name__ == "__main__":
    unittest.main()
