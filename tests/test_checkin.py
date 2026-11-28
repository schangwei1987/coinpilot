# -*- coding: utf-8 -*-
"""连续打卡白拿新款手机：活动页识别、进度、子任务点击与结束条件。"""
import unittest
from unittest import mock

from ksauto import config
from ksauto.modules import ModuleId
from ksauto.modules.checkin import (CheckinModule, CheckinView,
                                    find_pending_buttons, find_progress_node,
                                    is_checkin_page, parse_progress)
from ksauto.screen import Screen, parse_nodes
from ksauto.tasks.checkin_phone import CheckinPhoneTask

PKG = "com.kuaishou.nebula"
ACT = "com.kuaishou.nebula.webview.KwaiYodaWebViewActivity"

PENDING_BOUNDS = "[819,1131][1038,1236]"
TASK_CENTER_XML = ("<hierarchy>"
                   "<node text=\"任务中心\" resource-id=\"\" "
                   "class=\"android.widget.TextView\" content-desc=\"\" "
                   "clickable=\"false\" bounds=\"[104,169][288,231]\"/>"
                   "</hierarchy>")


def node(text="", desc="", cls="android.widget.TextView", clickable=False,
         bounds="[0,0][100,100]"):
    return (f'<node text="{text}" resource-id="" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


def page_xml(done, total, button_text="去签到",
             button_cls=config.CHECKIN_BUTTON_CLASS):
    return ("<hierarchy>"
            + node("完成365天打卡任务 白拿好礼", bounds="[120,153][960,240]")
            + node("今日打卡任务", bounds="[57,1017][309,1068]")
            + node(f"{done}/{total}", bounds="[327,1011][393,1068]")
            + node("每日签到", bounds="[255,1128][792,1182]")
            + node(button_text, cls=button_cls, clickable=True,
                   bounds=PENDING_BOUNDS)
            + "</hierarchy>")


def make_screen(xml):
    return Screen(PKG, ACT, xml, parse_nodes(xml))


class FakeDevice:
    """按点击次数返回不同界面：第一次点击后切到「已完成」页。"""

    def __init__(self, screens):
        self.screens = list(screens)
        self.index = 0
        self.clicks = []

    def app_current(self):
        return PKG, ACT

    def dump(self):
        return self.screens[min(self.index, len(self.screens) - 1)]

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        self.index = min(self.index + 1, len(self.screens) - 1)


class FakeCenter:
    def __init__(self, in_center=True, entry=None):
        self.in_center = in_center
        self.entry = entry

    def is_task_center(self):
        return self.in_center

    def find_task_entry(self, title, button_text, scrolls=0):
        return self.entry


class FakeNav:
    def __init__(self, view):
        self._view = view

    def view(self, module_id):
        return self._view


class FakeCtx:
    def __init__(self, center, view):
        self.center = center
        self.nav = FakeNav(view)
        self.device = None


class CheckinParsingTest(unittest.TestCase):
    def test_detect_pending_page(self):
        screen = make_screen(page_xml(0, 1))
        match = CheckinModule().detect(screen)
        self.assertEqual(match.module, ModuleId.CHECKIN)
        self.assertEqual(match.score, 66)
        self.assertIn("checkin_pending", match.signals)

    def test_detect_completed_page(self):
        match = CheckinModule().detect(make_screen(page_xml(1, 1, "已完成")))
        self.assertEqual(match.module, ModuleId.CHECKIN)
        self.assertNotIn("checkin_pending", match.signals)

    def test_other_pages_are_not_checkin(self):
        screen = make_screen("<hierarchy>"
                             + node("任务中心", bounds="[104,169][288,231]")
                             + "</hierarchy>")
        self.assertIsNone(CheckinModule().detect(screen))

    def test_parse_progress(self):
        self.assertEqual(parse_progress("0/1"), (0, 1))
        self.assertEqual(parse_progress(" 1 / 3 "), (1, 3))
        self.assertIsNone(parse_progress("打卡"))

    def test_find_progress_and_pending(self):
        screen = make_screen(page_xml(0, 2))
        self.assertEqual(find_progress_node(screen).text, "0/2")
        pending = find_pending_buttons(screen)
        self.assertEqual([n.text for n in pending], ["去签到"])
        self.assertEqual(pending[0].bounds, (819, 1131, 1038, 1236))

    def test_pending_button_requires_button_class(self):
        # 普通 TextView 文案即使以「去」开头也不当成子任务按钮
        screen = make_screen(page_xml(0, 1, "去签到",
                                      button_cls="android.widget.TextView"))
        self.assertEqual(find_pending_buttons(screen), [])

    def test_is_checkin_page(self):
        self.assertTrue(is_checkin_page(make_screen(page_xml(0, 1))))
        self.assertFalse(is_checkin_page(make_screen(
            "<hierarchy>" + node("日常任务") + "</hierarchy>")))

    def test_view_finished_only_when_done_equals_total(self):
        view = CheckinView(device=None, nav=None)
        self.assertFalse(view.is_finished(make_screen(page_xml(0, 1))))
        self.assertTrue(view.is_finished(make_screen(page_xml(1, 1, "已完成"))))


class CheckinTaskTest(unittest.TestCase):
    def test_can_start_on_pending_page(self):
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=False),
                      CheckinView(FakeDevice([page_xml(0, 1)]), None))
        self.assertTrue(task.can_start(ctx))

    def test_skip_when_page_already_finished(self):
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=False),
                      CheckinView(FakeDevice([page_xml(1, 1, "已完成")]), None))
        self.assertFalse(task.can_start(ctx))

    def test_can_start_when_entry_found(self):
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True, entry=(852, 676, 1039, 769)),
                      CheckinView(FakeDevice([TASK_CENTER_XML]), None))
        self.assertTrue(task.can_start(ctx))

    def test_skip_when_not_task_center(self):
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=False),
                      CheckinView(FakeDevice([TASK_CENTER_XML]), None))
        self.assertFalse(task.can_start(ctx))

    def test_run_clicks_sign_and_stops_when_finished(self):
        device = FakeDevice([page_xml(0, 1), page_xml(1, 1, "已完成")])
        view = CheckinView(device, None)
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True), view)

        with mock.patch("ksauto.tasks.checkin_phone.timing.pause"), \
                mock.patch("ksauto.modules.checkin.time.sleep"), \
                mock.patch("ksauto.timing.time.sleep"):
            task.run(ctx)

        self.assertEqual(device.clicks, [(819, 1131, 1038, 1236)])

    def test_run_does_nothing_when_already_finished(self):
        device = FakeDevice([page_xml(1, 1, "已完成")])
        view = CheckinView(device, None)
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True), view)

        with mock.patch("ksauto.timing.time.sleep"):
            task.run(ctx)

        self.assertEqual(device.clicks, [])


if __name__ == "__main__":
    unittest.main()
