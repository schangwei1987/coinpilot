# -*- coding: utf-8 -*-
"""河马剧场「每天打卡白拿现金」：入口定位、活动页解析、浮层与任务流程测试。"""
import unittest
from contextlib import contextmanager
from unittest import mock

from coinpilot.apps.hema import HEMA
from coinpilot.apps.hema import spec as config
from coinpilot.apps.hema.modules import welfare
from coinpilot.apps.hema.modules.ids import ModuleId
from coinpilot.apps.hema.modules.welfare import (
    DAILY_CASH_ROW_QUERY, EntryLookup, WelfareTaskLocator, WelfareScanReport,
    daily_cash_double_modal_open, daily_cash_modal_cancel,
    daily_cash_modal_open, daily_cash_page_state, daily_cash_pending_subtasks,
    daily_cash_progress, daily_cash_row_state, daily_cash_state_with_locator,
    daily_cash_subtask, daily_cash_subtasks, find_modal_close,
    in_daily_cash_page)
from coinpilot.apps.hema.tasks.daily_cash import DailyCashTask
from coinpilot.apps.hema.tasks.registry import TASK_ALIASES
from coinpilot.cli import build_parser, build_task_params
from coinpilot.modules.base import ModuleMatch
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError


WINDOW = (1080, 2310)
ROW_BUTTON = (807, 1509, 1017, 1611)
SIGNIN_BUTTON = (807, 816, 1017, 906)
CANCEL_BUTTON = (633, 1596, 717, 1659)
MODAL_CLOSE = (894, 525, 966, 597)
ABANDON_BUTTON = (554, 1116, 862, 1243)
SKIP_BUTTON = (450, 171, 549, 222)


def node(text: str = "", bounds: str = "[0,0][10,10]", clickable: bool = False,
         rid: str = "", cls: str = "android.widget.TextView",
         desc: str = "") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.WELFARE_ACTIVITY,
                pkg: str = config.APP_PACKAGE) -> Screen:
    return Screen(pkg, activity, xml, parse_nodes(xml))


def welfare_xml(title: str = "每天打卡白拿现金",
                desc: str = "再打卡29天拿走12元现金",
                button: str = "去领取", visible: bool = True,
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


def page_xml(progress: str = "0/1", done: bool = False,
             modal: bool = False, double: bool = False,
             button: str | None = None, second_subtask: bool = False,
             second_done: bool = False) -> str:
    """202 实测结构：完成30天打卡任务 白拿好礼 / 今日打卡任务 X/Y /
    每日签到 + 去签到 / 阶段1 日历。"""
    parts = [
        node("完成30天打卡任务 白拿好礼", bounds="[0,150][1080,231]"),
        node("现金12元", bounds="[57,321][573,393]"),
        node("已坚持2天" if done else "已坚持1天",
             bounds="[57,426][387,489]"),
        node("挑战进度6.67%距离拿奖还差28天", bounds="[57,501][573,552]"),
        node("更换好礼", bounds="[780,591][924,633]", clickable=True),
        node(f"今日打卡任务 {progress}", bounds="[63,690][1017,759]"),
        node("每日签到", bounds="[177,801][387,864]"),
        node("已完成今日签到" if done else "点击按钮签到",
             bounds="[177,870][387,921]"),
        node(button or ("已完成" if done else "去签到"),
             bounds="[807,816][1017,906]"),
    ]
    if second_subtask:
        parts.extend([
            node("看视频", bounds="[177,930][387,993]"),
            node("点击去观看", bounds="[177,999][387,1040]"),
            node("已完成" if second_done else "去观看",
                 bounds="[807,940][1017,1030]"),
        ])
    parts.append(node("阶段1", bounds="[132,1050][252,1116]"))
    if modal:
        parts.extend([
            node("今日打卡已完成", bounds="[240,600][840,700]"),
            node("再打卡28天可带走商品", bounds="[114,750][966,795]"),
            node("累计打卡天数", bounds="[426,972][654,1017]"),
            node("2", bounds="[489,780][591,1023]"),
            node("看视频最高再领1419积分", bounds="[201,1413][879,1554]",
                 clickable=True),
            node("5s自动领积分", bounds="[363,1596][609,1659]"),
            node("取消", bounds="[633,1596][717,1659]", clickable=True),
            node("", bounds="[894,525][966,597]", clickable=True,
                 cls="android.widget.Image"),
        ])
    if double:
        parts.extend([
            node("再看一个视频即可获得", bounds="[311,1032][771,1094]"),
            node("双倍", bounds="[414,1147][586,1262]"),
            node("金币", bounds="[586,1195][666,1249]"),
            node("领取", bounds="[192,1307][889,1434]", clickable=True),
            node("2s自动领金币", bounds="[365,1469][606,1523]"),
            node("取消", bounds="[637,1469][717,1523]", clickable=True),
        ])
    return "".join(parts)


def ad_xml(prompt: bool = False, skip: bool = True) -> str:
    parts = [node("穿山甲", bounds="[0,117][1080,2310]")]
    if skip:
        parts.append(node("跳过", bounds="[450,171][549,222]"))
    if prompt:
        parts.extend([
            node("再玩一会", bounds="[108,885][937,966]"),
            node("奖励马上到手", bounds="[351,966][729,1040]"),
            node("继续试玩", bounds="[217,1116][525,1243]", clickable=True),
            node("残忍离开", bounds="[554,1116][862,1243]", clickable=True),
        ])
    return "".join(parts)


class FakeView:
    def __init__(self, screen):
        self.screen = screen
        self.entered = 0
        self.enter_ok = True

    def snapshot(self):
        return self.screen

    def is_visible(self, screen=None):
        return welfare.in_welfare_center_screen(screen or self.screen)

    def enter(self, timeout=None):
        self.entered += 1
        return self.enter_ok


class FakeDevice:
    def __init__(self, view):
        self.view = view
        self.clicks = []
        self.taps = []
        self.backs = 0
        self.on_click = None
        self.on_tap = None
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

    def tap(self, x, y):
        self.taps.append((x, y))
        if self.on_tap is not None:
            self.on_tap(x, y)

    def click_bounds(self, bounds):
        self.clicks.append(tuple(bounds))
        if self.on_click is not None:
            self.on_click(tuple(bounds))

    def swipe(self, *args, **kwargs):
        return None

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


def _locator(screen):
    return WelfareTaskLocator(
        mock.Mock(window_size=lambda: WINDOW, swipe=lambda *a, **k: None),
        snapshot=lambda: screen, use_ocr=False)


class DailyCashWelfareRowTest(unittest.TestCase):
    def test_row_state_whitelists(self):
        for button in ("去领取", "去打卡"):
            self.assertEqual(
                welfare.daily_cash_row_state(
                    welfare.WelfareTaskRow(title="每天打卡白拿现金",
                                           button_text=button)),
                "pending")
        for button in ("已打卡", "已领取", "已完成", "明日再来", "明天再来"):
            self.assertEqual(
                welfare.daily_cash_row_state(
                    welfare.WelfareTaskRow(title="每天打卡白拿现金",
                                           button_text=button)),
                "done")
        self.assertEqual(
            welfare.daily_cash_row_state(
                welfare.WelfareTaskRow(title="每天打卡白拿现金",
                                       button_text="去看看")),
            "unsupported")

    def test_row_parser_pairs_title_desc_button(self):
        screen = make_screen(welfare_xml())
        rows = _locator(screen).visible_rows(screen)
        matched = [row for row in rows
                   if DAILY_CASH_ROW_QUERY.matches(row)]
        self.assertEqual(len(matched), 1)
        row = matched[0]
        self.assertEqual(row.title, "每天打卡白拿现金")
        self.assertEqual(row.description, "再打卡29天拿走12元现金")
        self.assertEqual(row.button_text, "去领取")
        self.assertEqual(row.button_bounds, ROW_BUTTON)

    def test_title_rule_matches_dynamic_suffix(self):
        rule = welfare.task_title_rule("daily-cash")
        self.assertTrue(rule.matches_title("每天打卡白拿现金"))
        self.assertTrue(rule.matches_title("每天打卡白拿现金 最高66元"))
        self.assertFalse(rule.matches_title("平分金币 66亿"))
        self.assertFalse(rule.matches_title("看剧领金币 90"))

    def test_other_task_with_same_button_not_matched(self):
        screen = make_screen(
            node("看剧领金币 90", bounds="[63,1500][789,1566]")
            + node("去领取", bounds="[807,1509][1017,1611]",
                   clickable=True))
        rows = [row for row in _locator(screen).visible_rows(screen)
                if DAILY_CASH_ROW_QUERY.matches(row)]
        self.assertEqual(rows, [])

    def test_state_with_locator(self):
        for button, expected in (("去领取", "pending"),
                                 ("已打卡", "done"),
                                 ("去看看", "unsupported")):
            screen = make_screen(welfare_xml(button=button))
            state, row = daily_cash_state_with_locator(
                _locator(screen), screen)
            self.assertEqual(state, expected)
            self.assertIsNotNone(row)

        hidden = make_screen(welfare_xml(visible=False))
        self.assertEqual(
            daily_cash_state_with_locator(_locator(hidden), hidden),
            ("unknown", None))


class DailyCashPageTest(unittest.TestCase):
    def test_in_page_requires_anchor(self):
        self.assertTrue(in_daily_cash_page(
            make_screen(page_xml(), activity=config.WEB_ACTIVITY)))
        self.assertFalse(in_daily_cash_page(
            make_screen(page_xml(), activity=config.WELFARE_ACTIVITY)))
        self.assertFalse(in_daily_cash_page(
            make_screen(node("开红包最高5万金币"),
                        activity=config.WEB_ACTIVITY)))

    def test_progress_parsing(self):
        screen = make_screen(page_xml(progress="0/1"),
                             activity=config.WEB_ACTIVITY)
        self.assertEqual(daily_cash_progress(screen), (0, 1))
        screen = make_screen(page_xml(progress="1/1", done=True),
                             activity=config.WEB_ACTIVITY)
        self.assertEqual(daily_cash_progress(screen), (1, 1))
        # 全角斜杠 / 无空格也能解析（归一化后匹配）
        xml = node("今日打卡任务　2／3", bounds="[63,690][1017,759]")
        self.assertEqual(daily_cash_progress(make_screen(xml)), (2, 3))
        self.assertIsNone(daily_cash_progress(
            make_screen(node("今日打卡任务"))))

    def test_subtask_pending_row(self):
        screen = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        subtasks = daily_cash_subtasks(screen)
        self.assertEqual(len(subtasks), 1)
        subtask = subtasks[0]
        self.assertEqual(subtask.title, "每日签到")
        self.assertEqual(subtask.hint, "点击按钮签到")
        self.assertEqual(subtask.button_text, "去签到")
        self.assertEqual(subtask.button.bounds, SIGNIN_BUTTON)
        self.assertTrue(subtask.is_pending)
        self.assertFalse(subtask.is_done)
        self.assertEqual(daily_cash_pending_subtasks(screen), [subtasks[0]])

    def test_subtask_done_row(self):
        screen = make_screen(page_xml(progress="1/1", done=True),
                             activity=config.WEB_ACTIVITY)
        subtasks = daily_cash_subtasks(screen)
        self.assertEqual(len(subtasks), 1)
        self.assertTrue(subtasks[0].is_done)
        self.assertEqual(subtasks[0].hint, "已完成今日签到")
        self.assertEqual(subtasks[0].button_text, "已完成")
        self.assertEqual(daily_cash_pending_subtasks(screen), [])

    def test_subtask_unsupported_button(self):
        screen = make_screen(page_xml(button="去逛逛"),
                             activity=config.WEB_ACTIVITY)
        subtasks = daily_cash_subtasks(screen)
        self.assertEqual(len(subtasks), 1)
        self.assertTrue(subtasks[0].is_unsupported)
        state, _ = daily_cash_page_state(screen)
        self.assertEqual(state, "unsupported")

    def test_subtask_finder_by_title_hint(self):
        screen = make_screen(page_xml(second_subtask=True),
                             activity=config.WEB_ACTIVITY)
        subtasks = daily_cash_subtasks(screen)
        self.assertEqual([s.title for s in subtasks], ["每日签到", "看视频"])
        self.assertEqual([s.button_text for s in subtasks],
                         ["去签到", "去观看"])
        self.assertEqual(daily_cash_subtask(screen, "看视频").button_text,
                         "去观看")

    def test_page_state(self):
        pending = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        self.assertEqual(daily_cash_page_state(pending), ("pending", (0, 1)))
        done = make_screen(page_xml(progress="1/1", done=True),
                           activity=config.WEB_ACTIVITY)
        self.assertEqual(daily_cash_page_state(done), ("done", (1, 1)))
        # 只有锚点、还没渲染出进度/子任务
        bare = make_screen(node("完成30天打卡任务 白拿好礼"),
                           activity=config.WEB_ACTIVITY)
        self.assertEqual(daily_cash_page_state(bare), ("unknown", None))
        other = make_screen(node("开红包最高5万金币"),
                            activity=config.WEB_ACTIVITY)
        self.assertEqual(daily_cash_page_state(other), ("unknown", None))

    def test_modal_detection_and_cancel(self):
        modal = make_screen(page_xml(progress="1/1", done=True, modal=True),
                            activity=config.WEB_ACTIVITY)
        self.assertTrue(daily_cash_modal_open(modal))
        cancel = daily_cash_modal_cancel(modal)
        self.assertIsNotNone(cancel)
        self.assertEqual(cancel.bounds, CANCEL_BUTTON)
        self.assertIsNotNone(find_modal_close(modal, WINDOW))
        self.assertEqual(find_modal_close(modal, WINDOW).bounds, MODAL_CLOSE)
        self.assertFalse(daily_cash_double_modal_open(modal))

        plain = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        self.assertFalse(daily_cash_modal_open(plain))
        self.assertIsNone(daily_cash_modal_cancel(plain))

        double = make_screen(
            page_xml(progress="1/1", done=True, double=True),
            activity=config.WEB_ACTIVITY)
        self.assertTrue(daily_cash_modal_open(double))
        self.assertTrue(daily_cash_double_modal_open(double))


class DailyCashTaskTest(unittest.TestCase):
    def _bind_signin_flow(self, ctx, page_pending, page_modal, page_done,
                          welfare_screen):
        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_pending
            elif bounds == CANCEL_BUTTON:
                ctx.view.screen = page_done

        def on_tap(x, y):
            if (x, y) == ((SIGNIN_BUTTON[0] + SIGNIN_BUTTON[2]) // 2,
                          (SIGNIN_BUTTON[1] + SIGNIN_BUTTON[3]) // 2):
                ctx.view.screen = page_modal

        ctx.device.on_click = on_click
        ctx.device.on_tap = on_tap
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)

    def test_run_clicks_entry_signs_in_and_closes_modal(self):
        welfare_screen = make_screen(welfare_xml())
        page_pending = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        page_modal = make_screen(
            page_xml(progress="1/1", done=True, modal=True),
            activity=config.WEB_ACTIVITY)
        page_done = make_screen(page_xml(progress="1/1", done=True),
                                activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        self._bind_signin_flow(ctx, page_pending, page_modal, page_done,
                               welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0, close_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.reason, "今日打卡已完成")
        self.assertEqual(result.evidence.get("state"), "finished")
        self.assertEqual(result.evidence.get("progress"), [1, 1])
        self.assertEqual(result.evidence.get("title"),
                         "完成30天打卡任务 白拿好礼")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, CANCEL_BUTTON])
        self.assertNotIn((201, 1413, 879, 1554), ctx.device.clicks)
        self.assertEqual(ctx.device.taps,
                         [((SIGNIN_BUTTON[0] + SIGNIN_BUTTON[2]) // 2,
                           (SIGNIN_BUTTON[1] + SIGNIN_BUTTON[3]) // 2)])
        self.assertEqual(ctx.device.adb_mode_entries, 1)
        self.assertFalse(ctx.device.adb_mode_active)

    def test_success_without_modal(self):
        welfare_screen = make_screen(welfare_xml())
        page_pending = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        page_done = make_screen(page_xml(progress="1/1", done=True),
                                activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        self._bind_signin_flow(ctx, page_pending, page_done, page_done,
                               welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0, close_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON])

    def test_double_modal_cancelled(self):
        welfare_screen = make_screen(welfare_xml())
        page_pending = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        page_modal = make_screen(
            page_xml(progress="1/1", done=True, modal=True, double=True),
            activity=config.WEB_ACTIVITY)
        page_double = make_screen(
            page_xml(progress="1/1", done=True, double=True),
            activity=config.WEB_ACTIVITY)
        page_done = make_screen(page_xml(progress="1/1", done=True),
                                activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_pending
            elif bounds == CANCEL_BUTTON and ctx.view.screen is page_modal:
                ctx.view.screen = page_double
            elif bounds == (637, 1469, 717, 1523):
                ctx.view.screen = page_done

        def on_tap(x, y):
            ctx.view.screen = page_modal

        ctx.device.on_click = on_click
        ctx.device.on_tap = on_tap
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0, close_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(ctx.device.clicks,
                         [ROW_BUTTON, CANCEL_BUTTON, (637, 1469, 717, 1523)])

    def test_modal_missing_x_uses_anonymous_close(self):
        """浮层只有匿名 X 时按右上角 X 关闭。"""
        welfare_screen = make_screen(welfare_xml())
        page_pending = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        modal_xml = page_xml(progress="1/1", done=True, modal=True).replace(
            node("取消", bounds="[633,1596][717,1659]", clickable=True), "")
        page_modal = make_screen(modal_xml, activity=config.WEB_ACTIVITY)
        page_done = make_screen(page_xml(progress="1/1", done=True),
                                activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_pending
            elif bounds == MODAL_CLOSE:
                ctx.view.screen = page_done

        ctx.device.on_click = on_click
        ctx.device.on_tap = (
            lambda x, y: setattr(ctx.view, "screen", page_modal))
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0, close_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON, MODAL_CLOSE])

    def test_ad_fallback_skips_and_abandons(self):
        """没赶上 5 秒取消、被带进广告时：跳过 → 残忍离开 → 回活动页。"""
        welfare_screen = make_screen(welfare_xml())
        page_pending = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        ad_screen = make_screen(
            ad_xml(prompt=False), activity=(
                "com.bytedance.sdk.openadsdk.core.component.reward."
                "activity.TTRewardVideoActivity"))
        prompt_screen = make_screen(
            ad_xml(prompt=True), activity=(
                "com.bytedance.sdk.openadsdk.core.component.reward."
                "activity.TTRewardVideoActivity"))
        page_done = make_screen(page_xml(progress="1/1", done=True),
                                activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_pending
            elif bounds == SKIP_BUTTON:
                ctx.view.screen = prompt_screen
            elif bounds == ABANDON_BUTTON:
                ctx.view.screen = page_done

        ctx.device.on_click = on_click
        ctx.device.on_tap = (
            lambda x, y: setattr(ctx.view, "screen", ad_screen))
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0, close_timeout=0)
        with mock.patch.object(config, "DAILY_CASH_AD_TIMEOUT", 2.0), \
                mock.patch.object(config, "DAILY_CASH_AD_BACK_COOLDOWN", 0), \
                mock.patch("coinpilot.apps.hema.tasks.daily_cash.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(ctx.device.clicks,
                         [ROW_BUTTON, SKIP_BUTTON, ABANDON_BUTTON])
        self.assertEqual(ctx.device.taps,
                         [((SIGNIN_BUTTON[0] + SIGNIN_BUTTON[2]) // 2,
                           (SIGNIN_BUTTON[1] + SIGNIN_BUTTON[3]) // 2)])

    def test_already_done_row_does_not_click(self):
        xml = welfare_xml(desc="再打卡28天拿走12元现金", button="已打卡")
        ctx = make_ctx(xml=xml)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已打卡")
        self.assertEqual(result.evidence.get("state"), "done")
        self.assertEqual(result.evidence.get("button"), "已打卡")
        self.assertEqual(ctx.device.clicks, [])

    def test_not_found_raises_unavailable(self):
        """扫到底且见过任务列表但无该行（如当前账号/版本没有此任务）→ U。"""
        ctx = make_ctx()
        report = WelfareScanReport(pages=6, readable_pages=6,
                                   reached_bottom=True, saw_task_list=True)
        lookup = EntryLookup("not_found", report=report)
        with mock.patch.object(welfare, "locate_task_entry",
                               return_value=lookup):
            with self.assertRaises(TaskUnavailableError) as raised:
                DailyCashTask(max_scrolls=0).run(ctx)

        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(raised.exception.code, "unavailable.entry_missing")
        self.assertEqual(raised.exception.evidence.get("task_key"),
                         "daily-cash")
        self.assertEqual(raised.exception.evidence.get("task"),
                         "每天打卡白拿现金")
        self.assertEqual(raised.exception.evidence.get("saw_task_list"),
                         True)
        self.assertEqual(ctx.device.clicks, [])

    def test_unconfirmed_blocks(self):
        ctx = make_ctx()
        report = WelfareScanReport(pages=3, readable_pages=2,
                                   unreadable_pages=1, reached_bottom=True,
                                   saw_task_list=True)
        lookup = EntryLookup("unconfirmed", report=report)
        with mock.patch.object(welfare, "locate_task_entry",
                               return_value=lookup):
            result = DailyCashTask(max_scrolls=0).run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "unconfirmed")
        self.assertEqual(ctx.device.clicks, [])

    def test_unsupported_row_button_fails_without_click(self):
        ctx = make_ctx(xml=welfare_xml(button="去看看"))
        result = DailyCashTask(max_scrolls=0).run(ctx)

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertEqual(result.evidence.get("state"), "unsupported")
        self.assertEqual(result.evidence.get("button"), "去看看")
        self.assertEqual(ctx.device.clicks, [])

    def test_page_timeout_retries_then_blocked(self):
        welfare_screen = make_screen(welfare_xml())
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = lambda bounds: None
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_attempts=2, max_scrolls=0, page_timeout=0,
                             action_timeout=0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.daily_cash.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "page_timeout")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON] * 2)

    def test_page_loaded_without_recognizable_content_fails(self):
        welfare_screen = make_screen(welfare_xml())
        page_screen = make_screen(
            node("完成30天打卡任务 白拿好礼", bounds="[0,150][1080,231]")
            + node("今日打卡任务", bounds="[63,690][1017,759]"),
            activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", page_screen)
            if b == ROW_BUTTON else None)
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.rule_mismatch")
        self.assertIn("无法识别", result.reason)
        self.assertEqual(result.evidence.get("state"), "page_unrecognized")
        self.assertEqual(ctx.device.clicks, [ROW_BUTTON])

    def test_unsupported_subtask_button_fails(self):
        welfare_screen = make_screen(welfare_xml())
        page_screen = make_screen(page_xml(button="去逛逛"),
                                  activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", page_screen)
            if b == ROW_BUTTON else None)
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertEqual(result.evidence.get("state"), "subtask_unsupported")
        self.assertEqual(ctx.device.taps, [])

    def test_subtask_not_confirmed_retries_then_blocked(self):
        welfare_screen = make_screen(welfare_xml())
        page_screen = make_screen(page_xml(), activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", page_screen)
            if b == ROW_BUTTON else None)
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_attempts=2, max_scrolls=0, page_timeout=0,
                             action_timeout=0)
        with mock.patch(
                "coinpilot.apps.hema.tasks.daily_cash.time.sleep"):
            result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "attempts_exhausted")
        self.assertEqual(result.evidence.get("remaining"), ["每日签到"])
        self.assertEqual(len(ctx.device.taps), 2)

    def test_page_done_on_entry_returns_already_done(self):
        welfare_screen = make_screen(welfare_xml())
        page_done = make_screen(page_xml(progress="1/1", done=True),
                                activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", page_done)
            if b == ROW_BUTTON else None)
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已打卡")
        self.assertEqual(result.evidence.get("state"), "page_done")
        self.assertEqual(ctx.device.taps, [])
        self.assertEqual(ctx.device.backs, 1)

    def test_max_rounds_limits_subtask_rounds(self):
        """进度未满但子任务已完成时继续下一轮；max_rounds 到上限 → limit.cap。"""
        welfare_screen = make_screen(welfare_xml())
        page_pending = make_screen(page_xml(progress="0/2",
                                            second_subtask=True),
                                   activity=config.WEB_ACTIVITY)
        page_partial = make_screen(
            page_xml(progress="0/2", done=True, second_subtask=True),
            activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=welfare_screen)

        def on_click(bounds):
            if bounds == ROW_BUTTON:
                ctx.view.screen = page_pending

        ctx.device.on_click = on_click
        ctx.device.on_tap = (
            lambda x, y: setattr(ctx.view, "screen", page_partial))
        ctx.device.on_back = lambda: setattr(ctx.view, "screen",
                                             welfare_screen)
        task = DailyCashTask(max_scrolls=0, page_timeout=0,
                             action_timeout=0, close_timeout=0, max_rounds=1)

        result = task.run(ctx)

        self.assertEqual(result.status, TaskStatus.LIMIT)
        self.assertEqual(result.code, "limit.cap")
        self.assertEqual(result.evidence.get("rounds"), 1)
        self.assertEqual(len(ctx.device.taps), 1)

    def test_run_blocks_when_enter_fails(self):
        view = FakeView(make_screen(page_xml(),
                                    activity=config.WEB_ACTIVITY))
        device = FakeDevice(view)
        nav = FakeNav(view, device)
        nav.ensure_ok = False
        view.enter_ok = False
        ctx = FakeCtx(view, device, nav)

        result = DailyCashTask().run(ctx)

        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "enter_failed")

    def test_run_blocks_without_welfare_view(self):
        ctx = make_ctx()
        ctx.nav.view_obj = None
        result = DailyCashTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence.get("state"), "no_view")

    def test_start_ensures_welfare(self):
        view = FakeView(make_screen(page_xml(),
                                    activity=config.WEB_ACTIVITY))
        device = FakeDevice(view)
        nav = FakeNav(view, device)
        nav.home_screen = make_screen(welfare_xml())
        ctx = FakeCtx(view, device, nav)

        self.assertTrue(DailyCashTask().start(ctx))
        self.assertEqual(nav.ensure_targets, [ModuleId.WELFARE])
        self.assertTrue(welfare.in_welfare_center_screen(view.screen))

    def test_can_start_in_drama_or_welfare(self):
        ctx = make_ctx()
        self.assertTrue(DailyCashTask().can_start(ctx))

        drama = make_screen("<hierarchy/>", activity=config.PLAYER_ACTIVITY)
        ctx.view.screen = drama
        self.assertTrue(DailyCashTask().can_start(ctx))

        other = make_screen("<hierarchy/>", activity="OtherActivity",
                            pkg="com.example.other")
        ctx.view.screen = other
        self.assertFalse(DailyCashTask().can_start(ctx))

    def test_is_done_reads_welfare_row(self):
        task = DailyCashTask()
        ctx = make_ctx(xml=welfare_xml())
        self.assertFalse(task.is_done(ctx))

        ctx.view.screen = make_screen(welfare_xml(button="已打卡"))
        self.assertTrue(task.is_done(ctx))

        # 只看到日常任务列表头、没有该行 → 交给 run 扫描。
        ctx.view.screen = make_screen(welfare_xml(visible=False))
        self.assertIsNone(task.is_done(ctx))

        ctx.view.screen = make_screen(
            page_xml(), activity=config.WEB_ACTIVITY)
        self.assertIsNone(task.is_done(ctx))

    def test_finish_closes_modal_then_navigates_home(self):
        modal = make_screen(page_xml(progress="1/1", done=True, modal=True),
                            activity=config.WEB_ACTIVITY)
        done = make_screen(page_xml(progress="1/1", done=True),
                           activity=config.WEB_ACTIVITY)
        ctx = make_ctx(screen=modal)
        ctx.device.on_click = (
            lambda b: setattr(ctx.view, "screen", done)
            if b == CANCEL_BUTTON else None)
        task = DailyCashTask(close_timeout=0)
        task.finish(ctx)
        self.assertEqual(ctx.device.clicks, [CANCEL_BUTTON])
        self.assertEqual(ctx.nav.ensure_targets, [ModuleId.WELFARE])

    def test_invalid_params(self):
        with self.assertRaises(ValueError):
            DailyCashTask(max_attempts=0)
        with self.assertRaises(ValueError):
            DailyCashTask(max_rounds=-1)
        with self.assertRaises(ValueError):
            DailyCashTask(max_scrolls=-1)
        with self.assertRaises(ValueError):
            DailyCashTask(page_timeout=-1)
        with self.assertRaises(ValueError):
            DailyCashTask(action_timeout=-1)
        with self.assertRaises(ValueError):
            DailyCashTask(poll_interval=0)


class DailyCashRegistryTest(unittest.TestCase):
    def test_task_registered(self):
        spec = HEMA.tasks["daily-cash"]
        self.assertEqual(spec.label, "每天打卡白拿现金")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.capture_policy, "on_blocked")
        self.assertIn("max_attempts", spec.param_names())
        self.assertEqual(TASK_ALIASES["每天打卡白拿现金"], "daily-cash")
        self.assertEqual(TASK_ALIASES["每天打卡"], "daily-cash")
        self.assertEqual(TASK_ALIASES["daily_cash"], "daily-cash")

    def test_cli_params(self):
        parser = build_parser(HEMA)
        args = parser.parse_args([
            "--hema-cash-attempts", "3",
            "--hema-cash-page-timeout", "2",
            "--hema-cash-action-timeout", "7",
            "--hema-cash-poll-interval", "0.5",
            "--hema-cash-max-rounds", "4",
            "--hema-cash-max-scrolls", "1",
        ])
        params = build_task_params(args, HEMA)["daily-cash"]
        self.assertEqual(params["max_attempts"], 3)
        self.assertEqual(params["page_timeout"], 2)
        self.assertEqual(params["action_timeout"], 7)
        self.assertEqual(params["poll_interval"], 0.5)
        self.assertEqual(params["max_rounds"], 4)
        self.assertEqual(params["max_scrolls"], 1)


if __name__ == "__main__":
    unittest.main()
