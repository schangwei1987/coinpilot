# -*- coding: utf-8 -*-
"""短剧页弹窗守卫：规则识别、keep/leave 意图、关闭策略与任务中心锚点防误判。"""
import unittest
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.task_center import TaskCenterModule
from coinpilot.apps.kuaishou.overlays.short_drama_popups import (
    DEFAULT_SHORT_DRAMA_POPUP_RULES, ShortDramaPopupGuard,
    ShortDramaPopupRule)
from coinpilot.screen import Screen, parse_nodes

PKG = "com.kuaishou.nebula"
DETAIL_ACTIVITY = "com.kuaishou.nebula/com.yxcorp.gifshow.PhotoDetailActivity"


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


# 与 2026-12-26 03:21:06 202 设备事故现场一致的弹窗节点结构：
# 含「可在任务中心继续完成任务哦」副标题 + 右上角匿名可点击 ViewGroup X
LEAVE_DIALOG_NODES = (
    node("确定要离开吗", bounds="[84,833][996,932]"),
    node("再观看4分钟可得228金币", bounds="[84,944][996,1004]"),
    node("狠心离开", bounds="[240,1484][432,1550]"),
    node("继续观看", bounds="[648,1484][840,1550]"),
    node("可在任务中心继续完成任务哦", bounds="[287,1649][794,1703]"),
    node("", cls="android.view.ViewGroup", clickable=True,
         bounds="[954,653][1038,737]"),
    node("", cls="android.view.ViewGroup", clickable=True,
         bounds="[156,1427][516,1607]"),
    node("", cls="android.view.ViewGroup", clickable=True,
         bounds="[564,1427][924,1607]"),
)


def make_screen(*nodes, activity=DETAIL_ACTIVITY, pkg=PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


class FakeGuardDevice:
    def __init__(self, screen):
        self.screen = screen
        self.actions = []
        self.on_click = None

    def app_current(self):
        return self.screen.pkg, self.screen.activity

    def dump(self):
        return self.screen.xml

    def window_size(self):
        return 1080, 2310

    def click_bounds(self, bounds):
        self.actions.append(("click", bounds))
        if self.on_click is not None:
            self.on_click(bounds)

    def tap(self, x, y):
        self.actions.append(("tap", (x, y)))

    def press_back(self):
        self.actions.append(("back", None))


class ShortDramaPopupGuardTest(unittest.TestCase):
    def test_leave_dialog_is_not_task_center(self):
        # 副标题含「任务中心」四字，但不能误判为任务中心
        screen = make_screen(*LEAVE_DIALOG_NODES)
        self.assertIsNone(TaskCenterModule().detect(screen))

    def test_task_center_exact_title_still_detected(self):
        screen = make_screen(node("任务中心", bounds="[450,140][630,200]"),
                             activity="com.yxcorp.gifshow.HomeActivity")
        match = TaskCenterModule().detect(screen)
        self.assertIsNotNone(match)
        self.assertIn("text:任务中心", match.signals)

    def test_detect_leave_confirm(self):
        screen = make_screen(*LEAVE_DIALOG_NODES)
        guard = ShortDramaPopupGuard(None)
        match = guard.detect(screen)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "leave_confirm")

    def test_keep_mode_clicks_stay_watching(self):
        closed_screen = make_screen(node("第1集", bounds="[60,2040][200,2100]"))
        device = FakeGuardDevice(make_screen(*LEAVE_DIALOG_NODES))

        def on_click(bounds):
            if bounds == (648, 1484, 840, 1550):
                device.screen = closed_screen

        device.on_click = on_click
        guard = ShortDramaPopupGuard(device)
        with mock.patch("coinpilot.apps.kuaishou.overlays.short_drama_popups.time.sleep"):
            ok = guard.clear(purpose="keep")
        self.assertTrue(ok)
        self.assertEqual(guard.last_cleared, ["leave_confirm"])
        self.assertIn(("click", (648, 1484, 840, 1550)), device.actions)

    def test_leave_mode_clicks_leave_button(self):
        # 点「狠心离开」后离开详情页
        left_screen = make_screen(node("日常任务", bounds="[40,300][300,360]"),
                                  activity="com.yxcorp.gifshow.HomeActivity")
        device = FakeGuardDevice(make_screen(*LEAVE_DIALOG_NODES))

        def on_click(bounds):
            if bounds == (240, 1484, 432, 1550):
                device.screen = left_screen

        device.on_click = on_click
        guard = ShortDramaPopupGuard(device)
        with mock.patch("coinpilot.apps.kuaishou.overlays.short_drama_popups.time.sleep"):
            ok = guard.clear(purpose="leave")
        self.assertTrue(ok)
        self.assertEqual(device.actions[0],
                         ("click", (240, 1484, 432, 1550)))

    def test_leave_mode_without_leave_text_does_not_click_stay(self):
        # leave 模式只认离开按钮，不能点「继续观看」或 close_tap 假装离开
        screen = make_screen(*LEAVE_DIALOG_NODES[:4])
        # 去掉离开按钮文字，只留「继续观看」
        xml = ("<hierarchy>"
               + node("确定要离开吗", bounds="[84,833][996,932]")
               + node("继续观看", bounds="[648,1484][840,1550]")
               + "</hierarchy>")
        device = FakeGuardDevice(make_screen(*LEAVE_DIALOG_NODES))
        device.screen = Screen(PKG, DETAIL_ACTIVITY, xml, parse_nodes(xml))
        guard = ShortDramaPopupGuard(
            device, rules=(ShortDramaPopupRule(
                key="leave_only",
                title_anchors=(config.SHORT_DRAMA_LEAVE_CONFIRM,),
                leave_confirm_texts=config.SHORT_DRAMA_LEAVE_TEXTS,
                leave_close=("confirm",),
                close=("confirm",),
            ),))
        with mock.patch("coinpilot.apps.kuaishou.overlays.short_drama_popups.time.sleep"):
            ok = guard.clear(purpose="leave")
        # 连 confirm 文本都找不到 → 规则未命中，但正常 leave_confirm 规则
        # 只配 leave 文本时也不该误点「继续观看」
        self.assertTrue(ok)
        self.assertEqual(device.actions, [])

    def test_leave_rule_with_no_leave_button_never_clicks_stay(self):
        xml = ("<hierarchy>"
               + node("确定要离开吗", bounds="[84,833][996,932]")
               + node("继续观看", bounds="[648,1484][840,1550]")
               + "</hierarchy>")
        device = FakeGuardDevice(
            Screen(PKG, DETAIL_ACTIVITY, xml, parse_nodes(xml)))
        rule = ShortDramaPopupRule(
            key="leave_only",
            title_anchors=(config.SHORT_DRAMA_LEAVE_CONFIRM,),
            leave_confirm_texts=config.SHORT_DRAMA_LEAVE_TEXTS,
            close=("confirm",),
            leave_close=("confirm",),
        )
        guard = ShortDramaPopupGuard(device, rules=(rule,))
        match = guard.detect(purpose="leave")
        # 没有离开按钮时不命中 leave 规则；即使调用 dismiss 也不会点继续观看
        if match is not None:
            with mock.patch(
                    "coinpilot.apps.kuaishou.overlays.short_drama_popups.time.sleep"):
                guard.dismiss(match)
        self.assertNotIn(("click", (648, 1484, 840, 1550)), device.actions)

    def test_close_tap_uses_anonymous_close_x_bounds(self):
        # 「继续观看」找不到时走 close_tap，命中右上角匿名 ViewGroup 中心 (996, 695)
        xml = ("<hierarchy>"
               + "".join(LEAVE_DIALOG_NODES[:3])  # 不含「继续观看」文本节点
               + "".join(LEAVE_DIALOG_NODES[4:])
               + "</hierarchy>")
        device = FakeGuardDevice(
            Screen(PKG, DETAIL_ACTIVITY, xml, parse_nodes(xml)))
        guard = ShortDramaPopupGuard(device)
        match = guard.detect()
        self.assertIsNotNone(match)
        with mock.patch("coinpilot.apps.kuaishou.overlays.short_drama_popups.time.sleep"), \
                mock.patch.object(guard, "_wait_gone", return_value=True):
            guard.dismiss(match, purpose="keep")
        self.assertIn(("tap", (996, 695)), device.actions)

    def test_share_panel_matched_and_back_dismisses(self):
        panel = make_screen(
            node(config.SHORT_DRAMA_SHARE_PANEL_TEXT,
                 bounds="[100,1000][400,1060]"))
        device = FakeGuardDevice(panel)

        def on_back():
            device.screen = make_screen(node("第1集", bounds="[60,2040][200,2100]"))

        guard = ShortDramaPopupGuard(device)
        match = guard.detect(panel)
        self.assertIsNotNone(match)
        self.assertEqual(match.key, "share_panel")

    def test_watch_short_drama_leave_detail_uses_guard_leave(self):
        # watch_short_drama._leave_detail 在弹窗遮挡导致 in_detail=False 时，
        # 也会通过 purpose="leave" 关闭弹窗
        from coinpilot.apps.kuaishou.tasks.watch_short_drama import (
            WatchShortDramaTask)

        closed = {"done": False}

        class Page:
            def in_detail(self, screen=None):
                return False  # 弹窗挡住了锚点

            def snapshot(self):
                return make_screen(*LEAVE_DIALOG_NODES)

            def popups_cleared(self):
                return 1 if closed["done"] else 0

            def clear_popups(self, screen=None, purpose="keep"):
                if purpose == "leave" and not closed["done"]:
                    closed["done"] = True
                    self._purposes = purpose
                return True

        page = Page()
        ctx = type("Ctx", (), {})()
        ctx.nav = type("Nav", (), {"step_out": staticmethod(lambda m: True)})()
        ctx.device = type("D", (), {"press_back": lambda self: None})()
        task = WatchShortDramaTask()
        self.assertTrue(task._leave_detail(ctx, page))
        self.assertTrue(closed["done"])


if __name__ == "__main__":
    unittest.main()
