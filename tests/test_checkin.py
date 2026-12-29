# -*- coding: utf-8 -*-
"""连续打卡白拿新款手机：活动页识别、进度、子任务点击与结束条件。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.checkin import (
                                       CheckinModule, CheckinView, Subtask,
                                    find_pending_buttons,
                                    find_pending_subtasks,
                                    find_progress_node, find_subtask,
                                    is_checkin_page, parse_progress,
                                    parse_subtask_progress)
from coinpilot.screen import Screen, parse_nodes
from coinpilot.apps.kuaishou.tasks.checkin_phone import CheckinPhoneTask
from coinpilot.tasks.base import TaskStatus, TaskUnavailableError
from coinpilot.tasks.entry import TaskEntry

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


def multi_page_xml(ad_progress=(2, 10), ad_button="去观看",
                   video_button="去观看", sign_button="去签到",
                   popup=False):
    """实测的三行子任务页：视频 / 签到 / 广告 + 可能的底部弹窗。"""
    a, b = ad_progress
    xml = ("<hierarchy>"
           + node("完成365天打卡任务 白拿好礼", bounds="[120,132][960,219]")
           + node("今日打卡任务", bounds="[57,786][309,840]")
           + node("0/3", bounds="[327,780][399,840]")
           + node("观看精彩视频", bounds="[255,900][792,954]")
           + node("看5分钟完成打卡", bounds="[255,963][792,1011]")
           + node(video_button, cls=config.CHECKIN_BUTTON_CLASS,
                  clickable=True, bounds="[819,900][1038,1008]")
           + node("每日签到", bounds="[255,1068][792,1122]")
           + node("点击签到按钮", bounds="[255,1134][792,1179]")
           + node(sign_button, cls=config.CHECKIN_BUTTON_CLASS,
                  clickable=True, bounds="[819,1071][1038,1176]")
           + node(f"观看广告（{a}/{b}）", bounds="[255,1239][792,1293]")
           + node("观看10个广告完成打卡", bounds="[255,1302][792,1350]")
           + node(ad_button, cls=config.CHECKIN_BUTTON_CLASS,
                  clickable=True, bounds="[819,1239][1038,1347]"))
    if popup:
        xml += (node("可任选一方式完成任务", bounds="[225,1173][855,1260]")
                + node("1.观看广告完成任务", bounds="[87,1600][480,1687]")
                # 日历数字与弹窗按钮同一行且在左侧，不能被当子任务标题
                + node("22", bounds="[111,2067][156,2106]")
                + node("去看广告", cls="android.widget.Button", clickable=True,
                       bounds="[198,1965][882,2154]")
                + node("", cls="android.view.View", clickable=True,
                       bounds="[963,942][1041,1020]"))
    return xml + "</hierarchy>"


def download_page_xml(button_text="去下载", popup=False,
                      popup_action="去下载"):
    """下载并体验子任务页；可选带底部子任务弹窗。"""
    xml = ("<hierarchy>"
           + node("完成365天打卡任务 白拿好礼", bounds="[120,132][960,219]")
           + node("今日打卡任务", bounds="[57,786][309,840]")
           + node("2/3", bounds="[327,780][399,840]")
           + node("下载并体验元宝", bounds="[255,900][792,954]")
           + node("问问 AI，完成一次有效体验", bounds="[255,963][792,1011]")
           + node(button_text, cls=config.CHECKIN_BUTTON_CLASS,
                  clickable=True, bounds="[819,900][1038,1008]"))
    if popup:
        xml += (node("可任选一方式完成任务", bounds="[225,1173][855,1260]")
                + node("1.下载指定APP并体验", bounds="[87,1335][513,1422]")
                + node("下载指定APP并体验", bounds="[150,1440][744,1506]")
                + node("2.跳过今日任务", bounds="[87,1617][567,1704]")
                + node("支付0.55元+9500金币", bounds="[150,1722][744,1788]")
                + node(popup_action, cls="android.widget.Button", clickable=True,
                       bounds="[198,1965][882,2154]")
                + node("", cls="android.view.View", clickable=True,
                       bounds="[963,942][1041,1020]"))
    return xml + "</hierarchy>"


def countdown_xml(text="倒计时 04:55"):
    return ("<hierarchy>"
            + f'<node text="{text}" resource-id="{config.CHECKIN_VIDEO_COUNTDOWN_RID}" '
              'class="android.widget.TextView" content-desc="" clickable="false" '
              'bounds="[840,1041][1080,1122]"/>'
            + "</hierarchy>")


class FakeDevice:
    """按点击次数返回不同界面：第一次点击后切到「已完成」页。"""

    def __init__(self, screens):
        self.screens = list(screens)
        self.index = 0
        self.clicks = []
        self.taps = []
        self.back_presses = 0

    def app_current(self):
        return PKG, ACT

    def dump(self):
        return self.screens[min(self.index, len(self.screens) - 1)]

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        self.index = min(self.index + 1, len(self.screens) - 1)

    def tap(self, x, y):
        self.taps.append((x, y))
        self.index = min(self.index + 1, len(self.screens) - 1)

    def press_back(self):
        self.back_presses += 1

    def window_size(self):
        return 1080, 2310

    def screenshot(self):
        raise RuntimeError("no screenshot in fake device")


class FakeCenter:
    def __init__(self, in_center=True, entry=None, progress=None):
        self.in_center = in_center
        # entry: (title, button_text, bounds)
        self.entry = entry
        self.progress = progress

    def is_task_center(self):
        return self.in_center

    def ensure(self):
        return True

    def scroll_to_top(self, times=1):
        return None

    def find_task_row(self, task_key, scrolls=0):
        if self.entry is None:
            return None
        title, button_text, bounds = self.entry
        if task_key != "checkin-phone":
            return None
        if title not in config.CHECKIN_TASK_TITLES:
            return None
        return TaskEntry(
            task_key, "连续打卡白拿好礼", title, bounds, bounds,
            button_text=button_text, button_bounds=bounds,
            button_clickable=True)

    def find_task_progress_any(self, titles, scrolls=0):
        return self.progress


class FakeNav:
    def __init__(self, view):
        self._view = view

    def view(self, module_id):
        return self._view


class FakeCtx:
    def __init__(self, center, view):
        self.center = center
        self.nav = FakeNav(view)
        self.device = getattr(view, "device", None)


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

    def test_task_center_row_is_not_checkin_page(self):
        # 任务中心里同名的任务行不是活动页（活动页锚点只认「今日打卡任务」/
        # 「完成365天打卡任务」，不按任务行标题猜）
        xml = ("<hierarchy>"
               + node("连续打卡 白拿好礼", bounds="[165,1963][529,2022]")
               + "</hierarchy>")
        screen = Screen(PKG, ACT, xml, parse_nodes(xml))
        self.assertFalse(is_checkin_page(screen))
        self.assertIsNone(CheckinModule().detect(screen))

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
        result = task.can_start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")

    def test_can_start_when_entry_found(self):
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True,
                                 entry=(config.CHECKIN_TASK_TITLE,
                                        "去打卡",
                                        (852, 676, 1039, 769))),
                      CheckinView(FakeDevice([TASK_CENTER_XML]), None))
        self.assertTrue(task.can_start(ctx))

    def test_start_clicks_new_entry_title_and_button(self):
        # 2026-12 起任务行改名：「连续打卡 白拿好礼」+「去打卡」
        device = FakeDevice([TASK_CENTER_XML, page_xml(0, 1)])
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True,
                                 entry=(config.CHECKIN_TASK_TITLE,
                                        "去打卡",
                                        (852, 676, 1039, 769))),
                      CheckinView(device, None))
        self.assertTrue(task.start(ctx))
        self.assertEqual(device.clicks, [(852, 676, 1039, 769)])

    def test_start_accepts_legacy_entry_title_and_button(self):
        # 老版本客户端仍是「连续打卡白拿新款手机」+「去领取」
        device = FakeDevice([TASK_CENTER_XML, page_xml(0, 1)])
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True,
                                 entry=("连续打卡白拿新款手机", "去领取",
                                        (852, 676, 1039, 769))),
                      CheckinView(device, None))
        self.assertTrue(task.start(ctx))
        self.assertEqual(device.clicks, [(852, 676, 1039, 769)])

    def test_start_raises_unavailable_when_entry_missing(self):
        device = FakeDevice([TASK_CENTER_XML])
        task = CheckinPhoneTask()
        center = FakeCenter(in_center=True)
        ctx = FakeCtx(center, CheckinView(device, None))
        with self.assertRaises(TaskUnavailableError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(device.clicks, [])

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

        with mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.timing.pause"), \
                mock.patch("coinpilot.apps.kuaishou.modules.checkin.time.sleep"), \
                mock.patch("coinpilot.timing.time.sleep"):
            task.run(ctx)

        # 点按钮下部中心（避开右上角「快速通」）
        self.assertEqual(device.taps, [(928, 1209)])
        self.assertEqual(device.clicks, [])

    def test_run_does_nothing_when_already_finished(self):
        device = FakeDevice([page_xml(1, 1, "已完成")])
        view = CheckinView(device, None)
        task = CheckinPhoneTask()
        ctx = FakeCtx(FakeCenter(in_center=True), view)

        with mock.patch("coinpilot.timing.time.sleep"):
            task.run(ctx)

        self.assertEqual(device.clicks, [])


class CheckinSubtaskParsingTest(unittest.TestCase):
    def test_pending_subtasks_pair_titles(self):
        screen = make_screen(multi_page_xml(popup=True))
        subs = find_pending_subtasks(screen)
        self.assertEqual([s.title for s in subs],
                         ["观看精彩视频", "每日签到", "观看广告（2/10）"])
        self.assertEqual([s.key for s in subs],
                         ["观看精彩视频", "每日签到", "观看广告"])
        self.assertEqual(subs[2].progress, (2, 10))
        # 弹窗底部「去看广告」没有行标题，不能混进子任务
        self.assertNotIn("去看广告", [s.button_text for s in subs])

    def test_pending_download_subtask_pairs_title(self):
        screen = make_screen(download_page_xml())
        subs = find_pending_subtasks(screen)
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0].title, "下载并体验元宝")
        self.assertEqual(subs[0].key, "下载并体验元宝")
        self.assertEqual(subs[0].button_text, "去下载")

    def test_popup_action_download(self):
        screen = make_screen(download_page_xml(button_text="去体验",
                                               popup=True))
        view = CheckinView(device=None, nav=None)
        self.assertEqual(view.popup_action_text(screen), "去下载")

    def test_parse_subtask_progress_fullwidth(self):
        self.assertEqual(parse_subtask_progress("观看广告（2/10）"), (2, 10))
        self.assertEqual(parse_subtask_progress("观看广告(3/10)"), (3, 10))
        self.assertIsNone(parse_subtask_progress("观看精彩视频"))

    def test_find_subtask_done(self):
        screen = make_screen(multi_page_xml(ad_progress=(10, 10),
                                            ad_button="已完成"))
        sub = find_subtask(screen, "观看广告")
        self.assertIsNotNone(sub)
        self.assertTrue(sub.is_done)
        self.assertEqual(sub.progress, (10, 10))

    def test_tap_subtask_lower_center(self):
        device = FakeDevice([multi_page_xml()])
        view = CheckinView(device, None)
        sub = find_pending_subtasks(make_screen(multi_page_xml()))[2]
        view.tap_subtask(sub)
        x, y = device.taps[0]
        bx1, by1, bx2, by2 = sub.button.bounds
        self.assertEqual(x, (bx1 + bx2) // 2)
        self.assertGreater(y, (by1 + by2) // 2)   # 点在下半部分
        self.assertLessEqual(y, by2)

    def test_popup_action_and_close(self):
        device = FakeDevice([multi_page_xml(popup=True), multi_page_xml()])
        view = CheckinView(device, None)
        self.assertTrue(view.popup_open())
        self.assertEqual(view.popup_action_text(), "去看广告")
        self.assertTrue(view.close_popup())
        # 弹窗右上角匿名 View 的 bounds
        self.assertEqual(device.clicks, [(963, 942, 1041, 1020)])

    def test_video_countdown_seconds(self):
        view = CheckinView(FakeDevice([countdown_xml()]), None)
        self.assertEqual(view.video_countdown_seconds(), 295)
        view2 = CheckinView(FakeDevice([countdown_xml("倒计时 00:00")]), None)
        self.assertEqual(view2.video_countdown_seconds(), 0)

    def test_attempts_keyed_by_title_not_button_text(self):
        task = CheckinPhoneTask()
        subs = find_pending_subtasks(make_screen(multi_page_xml()))
        picked = task._pick(subs, {"观看精彩视频": task.nav_max_attempts,
                                   "每日签到": task.max_attempts})
        # 视频/签到都已用完重试次数；广告不能被两个「去观看」共用计数拖垮
        self.assertEqual(picked.key, "观看广告")

    def test_dispatch_video_sign_ad(self):
        task = CheckinPhoneTask()
        subs = find_pending_subtasks(make_screen(multi_page_xml()))
        page = mock.Mock()
        with mock.patch.object(task, "_run_video_subtask",
                               return_value=True) as video, \
                mock.patch.object(task, "_run_ad_subtask",
                                  return_value=True) as ad, \
                mock.patch.object(task, "_run_tap_subtask",
                                  return_value=True) as tap:
            task._run_pending(None, page, subs[0])
            task._run_pending(None, page, subs[1])
            task._run_pending(None, page, subs[2])
        video.assert_called_once()
        tap.assert_called_once()
        ad.assert_called_once()

    def test_dispatch_download_subtask(self):
        task = CheckinPhoneTask()
        subs = find_pending_subtasks(make_screen(download_page_xml()))
        with mock.patch.object(task, "_run_download_subtask",
                               return_value=True) as download:
            task._run_pending(None, mock.Mock(), subs[0])
        download.assert_called_once()

    def test_pick_skips_download_task_already_handled(self):
        task = CheckinPhoneTask()
        subs = find_pending_subtasks(make_screen(download_page_xml()))
        self.assertIsNotNone(task._pick(subs, {}))
        self.assertIsNone(task._pick(subs, {}, {subs[0].key}))

    def test_run_handles_download_once_then_ends(self):
        task = CheckinPhoneTask()
        sub = find_pending_subtasks(
            make_screen(download_page_xml()))[0]
        page = mock.Mock()
        page.snapshot.return_value = object()
        page.is_checkin_page.return_value = True
        page.progress.return_value = (2, 3)
        page.is_finished.return_value = False
        page.pending_subtasks.return_value = [sub]
        ctx = FakeCtx(FakeCenter(in_center=True), page)
        with mock.patch.object(task, "_run_download_subtask",
                               return_value=True) as download, \
                mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.timing.pause"):
            task.run(ctx)
        download.assert_called_once()


class FakeAdPage:
    """广告子任务测试页：每次 watch_one 进度 +1，10/10 时按钮变已完成。"""

    def __init__(self, done=8, total=10):
        self.done = done
        self.total = total
        self.taps = 0
        self.closed = 0

    def subtask(self, hint):
        done = self.done
        button_text = "去观看" if done < self.total else "已完成"
        button = SimpleNamespace(text=button_text,
                                 bounds=(819, 1239, 1038, 1347))
        return Subtask(f"观看广告（{done}/{self.total}）", "",
                       button, (done, self.total))

    def popup_open(self):
        return True

    def popup_action_text(self):
        return config.CHECKIN_POPUP_ACTION_AD

    def tap_popup_action(self):
        self.taps += 1
        return True

    def wait_subtask_progress(self, hint, before, timeout=None):
        return True

    def close_popup(self):
        self.closed += 1
        return True

    def watch_one(self):
        self.done += 1
        return "claimed"


class FakeDownloadPage:
    """下载并体验子任务测试页：popup 关闭 -> tap_subtask 打开 -> 点去下载。"""

    def __init__(self):
        self.popup = False
        self.subtask_taps = 0
        self.action_taps = 0
        self.closed = 0

    def subtask(self, hint):
        button = SimpleNamespace(text="去下载",
                                 bounds=(819, 900, 1038, 1008))
        return Subtask("下载并体验元宝", "问问 AI", button)

    def popup_open(self):
        return self.popup

    def popup_action_text(self):
        return config.CHECKIN_POPUP_ACTION_DOWNLOAD if self.popup else ""

    def tap_subtask(self, subtask):
        self.subtask_taps += 1
        self.popup = True
        return True

    def wait_popup(self):
        return True

    def tap_popup_action(self):
        self.action_taps += 1
        return True

    def close_popup(self):
        self.closed += 1
        self.popup = False
        return True

    def is_checkin_page(self):
        return True


class FakeFeed:
    def __init__(self):
        self.swipes = 0

    def is_visible(self):
        return True

    def swipe_next(self):
        self.swipes += 1
        return True


class FakeVideoPage:
    def __init__(self, seconds):
        self.seconds = list(seconds)
        self.taps = 0
        self.closed = 0

    def subtask(self, hint):
        button = SimpleNamespace(text="去观看", bounds=(819, 900, 1038, 1008))
        return Subtask("观看精彩视频", "看5分钟完成打卡", button)

    def popup_open(self):
        return True

    def popup_action_text(self):
        return config.CHECKIN_POPUP_ACTION_VIDEO

    def tap_popup_action(self):
        self.taps += 1
        return True

    def video_countdown_seconds(self, screen=None):
        if not self.seconds:
            return None
        if len(self.seconds) > 1:
            return self.seconds.pop(0)
        return self.seconds[0]

    def snapshot(self):
        return SimpleNamespace(xml="")

    def wait_subtask_done(self, hint, timeout=None):
        return True

    def close_popup(self):
        self.closed += 1
        return True


class FakeViewsNav:
    def __init__(self, ad=None, feed=None):
        self.ad = ad
        self.feed = feed

    def view(self, module_id):
        if module_id is ModuleId.AD_VIDEO:
            return self.ad
        if module_id is ModuleId.VIDEO_FEED:
            return self.feed
        return None


class CheckinSubtaskFlowTest(unittest.TestCase):
    def test_ad_subtask_loops_to_done(self):
        task = CheckinPhoneTask()
        page = FakeAdPage(done=8, total=10)
        ctx = SimpleNamespace(nav=mock.Mock(), device=mock.Mock())
        session = mock.Mock()
        session.watch_one.side_effect = lambda: SimpleNamespace(
            kind=page.watch_one())
        session.leave_to.return_value = True
        with         mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.AdSession",
                        return_value=session), \
                mock.patch.object(task, "_wait_ad_page", return_value=True):
            ok = task._run_ad_subtask(ctx, page,
                                      page.subtask("观看广告"))
        self.assertTrue(ok)
        self.assertEqual(page.taps, 2)
        self.assertEqual(page.closed, 1)

    def test_download_subtask_waits_and_returns_to_app(self):
        task = CheckinPhoneTask(download_wait=30.0)
        page = FakeDownloadPage()
        device = SimpleNamespace(
            app_current=lambda: ("com.huawei.appmarket",
                                 ".service.distribution.deeplink."
                                 "fulldetail.DisFullDetailActivity"),
            launch=mock.Mock(return_value=True))
        ctx = SimpleNamespace(device=device, nav=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.time.sleep") \
                as sleep:
            ok = task._run_download_subtask(ctx, page, page.subtask("下载并体验"))
        self.assertTrue(ok)
        self.assertEqual(page.subtask_taps, 1)
        self.assertEqual(page.action_taps, 1)
        self.assertEqual(page.closed, 1)
        ctx.nav.ensure.assert_called_once_with(ModuleId.TASK_CENTER)
        device.launch.assert_not_called()
        sleep.assert_called_once_with(30.0)

    def test_download_subtask_fails_when_still_in_app(self):
        task = CheckinPhoneTask(download_wait=30.0)
        page = FakeDownloadPage()
        device = SimpleNamespace(app_current=lambda: (PKG, ACT),
                                 launch=mock.Mock(return_value=True))
        ctx = SimpleNamespace(device=device, nav=mock.Mock())
        with mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone."
                        "timing.wait_until", return_value=False):
            ok = task._run_download_subtask(ctx, page,
                                            page.subtask("下载并体验"))
        self.assertFalse(ok)
        self.assertEqual(page.closed, 1)
        device.launch.assert_not_called()

    def test_ensure_checkin_already_on_page(self):
        task = CheckinPhoneTask()
        page = mock.Mock()
        page.is_checkin_page.return_value = True
        ctx = SimpleNamespace(nav=mock.Mock(), center=mock.Mock())
        self.assertTrue(task._ensure_checkin(ctx, page))
        ctx.nav.leave.assert_not_called()

    def test_ensure_checkin_reenters_from_task_center(self):
        task = CheckinPhoneTask()
        page = mock.Mock()
        page.is_checkin_page.return_value = False
        ctx = SimpleNamespace(nav=mock.Mock(), center=mock.Mock())
        ctx.center.is_task_center.return_value = True
        with mock.patch.object(task, "start", return_value=True) as start:
            self.assertTrue(task._ensure_checkin(ctx, page))
        ctx.nav.leave.assert_called_once_with(ModuleId.TASK_CENTER)
        start.assert_called_once_with(ctx)

    def test_video_subtask_swipes_when_stalled(self):
        task = CheckinPhoneTask()
        # 初始等待读 4、first 读 4；循环里再连续三个 4 触发一次上滑，最后归零
        page = FakeVideoPage([4, 4, 4, 4, 4, 0])
        feed = FakeFeed()
        ctx = SimpleNamespace(nav=FakeViewsNav(feed=feed),
                              device=mock.Mock())
        with         mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.time.sleep"), \
                mock.patch.object(task, "_dismiss_completion_dialog"), \
                mock.patch.object(task, "_ensure_checkin", return_value=True):
            ok = task._run_video_subtask(ctx, page,
                                         page.subtask("观看精彩视频"))
        self.assertTrue(ok)
        self.assertEqual(feed.swipes, 1)
        self.assertEqual(page.taps, 1)
        self.assertEqual(page.closed, 1)

    def test_video_subtask_allows_long_countdown_past_old_cap(self):
        task = CheckinPhoneTask()
        # 倒计时 120 分钟：跑到 500s 时仍应继续，直到倒计时归零
        page = FakeVideoPage([7200, 7100, 0])
        counter = mock.Mock(wraps=page.video_countdown_seconds)
        page.video_countdown_seconds = counter
        feed = FakeFeed()
        ctx = SimpleNamespace(nav=FakeViewsNav(feed=feed),
                              device=mock.Mock())
        with         mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.timing.wait_until",
                        return_value=True), \
                mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.tasks.checkin_phone.time.time",
                           side_effect=[0.0, 0.0, 500.0]), \
                mock.patch.object(task, "_dismiss_completion_dialog"), \
                mock.patch.object(task, "_ensure_checkin", return_value=True):
            ok = task._run_video_subtask(ctx, page,
                                         page.subtask("观看精彩视频"))
        self.assertTrue(ok)
        # first + 7100 + 归零：500s 时仍继续循环（旧 420s 上限会在第 2 次后退出）
        self.assertEqual(counter.call_count, 3)
        self.assertEqual(page.taps, 1)


if __name__ == "__main__":
    unittest.main()
