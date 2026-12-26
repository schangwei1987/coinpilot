# -*- coding: utf-8 -*-
"""打开喜番看剧1分钟：倒计时解析、行状态与任务流程测试。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot.apps.kuaishou.task_matching import task_title_rule
from coinpilot.apps.kuaishou.tasks import open_xifan as task_module
from coinpilot.apps.kuaishou.tasks.open_xifan import (
    STATE_DONE, STATE_PENDING, STATE_UNSUPPORTED, OpenXifanTask,
    parse_countdown_state, parse_countdown_text)
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskStatus,
                                  TaskUnavailableError)
from coinpilot.tasks.entry import TaskEntry

KS_PKG = "com.kuaishou.nebula"
XF_PKG = config.XIFAN_APP_PACKAGE
COUNTDOWN_RID = config.XIFAN_COUNTDOWN_RID


def node(text="", desc="", rid="", cls="android.widget.TextView",
         clickable=False, bounds="[0,0][100,100]", package=None):
    pkg = f' package="{package}"' if package else ""
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"{pkg}/>')


def make_screen(*nodes, activity="com.yxcorp.gifshow.HomeActivity",
                pkg=KS_PKG):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(pkg, activity, xml, parse_nodes(xml))


def countdown_screen(text):
    return make_screen(node(text, rid=COUNTDOWN_RID,
                            bounds="[23,919][209,966]"),
                       activity=".api.component.HomeActivity", pkg=XF_PKG)


def entry(button="去看剧", description="看1分钟立领888金币",
          title="打开喜番看剧1分钟", bounds=(165, 1493, 543, 1552),
          button_bounds=(896, 1531, 995, 1575)):
    return TaskEntry(
        task_key="open-xifan",
        display_name="打开喜番看剧1分钟",
        title=title,
        title_bounds=bounds,
        title_click_bounds=bounds,
        description=description,
        button_text=button,
        button_bounds=button_bounds,
        button_clickable=True)


class CountdownParseTest(unittest.TestCase):
    def test_parse_real_countdown_text(self):
        # 真机文案：「再看 00 : 59」
        self.assertEqual(parse_countdown_text("再看 00 : 59"), 59)
        self.assertEqual(parse_countdown_text("再看 01 : 05"), 65)
        self.assertEqual(parse_countdown_text("再看00：30"), 30)
        self.assertIsNone(parse_countdown_text("点击观看2分钟，立即领取"))
        self.assertIsNone(parse_countdown_text(""))

    def test_countdown_state(self):
        self.assertEqual(parse_countdown_state(countdown_screen("再看 00 : 59")),
                         ("countdown", 59))
        self.assertEqual(parse_countdown_state(countdown_screen("已完成")),
                         ("done", None))
        self.assertEqual(parse_countdown_state(countdown_screen("可返回")),
                         ("done", None))
        self.assertEqual(parse_countdown_state(countdown_screen("奇怪文案")),
                         ("missing", None))
        self.assertEqual(parse_countdown_state(make_screen(
            node("再看 00 : 59", bounds="[23,919][209,966]"))),
            ("missing", None))


class TitleRuleTest(unittest.TestCase):
    def test_pending_and_done_titles_match(self):
        rule = task_title_rule("open-xifan")
        self.assertTrue(rule.matches("打开喜番看剧1分钟", "去看剧"))
        self.assertTrue(rule.matches("打开喜番看剧2分钟", "去看剧"))
        self.assertTrue(rule.matches("看喜番短剧赚金币", "已完成"))
        self.assertFalse(rule.matches("打开美团8秒必得金币", "去领取"))
        self.assertFalse(rule.matches("看短剧领金币", "去领取"))


class RowStateTest(unittest.TestCase):
    def test_pending(self):
        self.assertEqual(
            OpenXifanTask._row_state(entry()), STATE_PENDING)

    def test_done_by_button(self):
        self.assertEqual(
            OpenXifanTask._row_state(entry(
                button="已完成", description="继续看短剧赚更多",
                title="看喜番短剧赚金币")),
            STATE_DONE)

    def test_done_by_description(self):
        self.assertEqual(
            OpenXifanTask._row_state(entry(button="去看看",
                                           description="已完成")),
            STATE_DONE)

    def test_unsupported_button(self):
        self.assertEqual(
            OpenXifanTask._row_state(entry(button="去抽奖")),
            STATE_UNSUPPORTED)


class FakeTime:
    def __init__(self, step=1.0):
        self.t = 0.0
        self.step = step
        self.slept = 0.0

    def monotonic(self):
        self.t += self.step
        return self.t

    def sleep(self, seconds):
        self.slept += seconds
        self.t += seconds


class FakeDevice:
    def __init__(self, app=(KS_PKG, "HomeActivity"), xml=""):
        self.app = app
        self.xml = xml
        self.clicks = []
        self.on_click = None

    def app_current(self):
        return self.app

    def dump(self):
        return self.xml

    def window_size(self):
        return (1080, 2340)

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        if self.on_click is not None:
            self.on_click(bounds)


class FakeCenter:
    def __init__(self, row=None, in_center=True):
        self.row = row
        self.in_center = in_center
        self.scrolls = []
        self.scrolled_top = 0
        self.find_calls = 0

    def is_task_center(self):
        return self.in_center

    def ensure(self, timeout=None, restarts=None):
        return True

    def find_task_row(self, task_key, scrolls=0, clear_popups=True):
        self.find_calls += 1
        self.scrolls.append(scrolls)
        return self.row

    def find_task_rows(self, task_key, screen=None):
        return [self.row] if self.row is not None else []

    def scroll_to_top(self, times=1):
        self.scrolled_top += 1


class FakeNav:
    def __init__(self, device, screen=None):
        self.device = device
        self.screen = screen
        self.ensure_calls = []
        self.ensure_result = True

    def ensure(self, target=None, timeout=None):
        self.ensure_calls.append((target, timeout))
        if self.ensure_result:
            self.device.app = (KS_PKG, "HomeActivity")
        return self.ensure_result

    def snapshot(self):
        return self.screen or make_screen()


def make_ctx(device, center, nav=None):
    return SimpleNamespace(
        device=device, center=center, nav=nav or FakeNav(device),
        app=None, progress=lambda label="": None)


class OpenXifanLifecycleTest(unittest.TestCase):
    def test_can_start_skips_done_row(self):
        row = entry(button="已完成", description="继续看短剧赚更多",
                    title="看喜番短剧赚金币")
        task = OpenXifanTask()
        ctx = make_ctx(FakeDevice(), FakeCenter(row))
        result = task.can_start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")

    def test_can_start_defers_offscreen_entry(self):
        task = OpenXifanTask()
        ctx = make_ctx(FakeDevice(), FakeCenter(None))
        self.assertTrue(task.can_start(ctx))

    def test_can_start_false_outside_task_center(self):
        task = OpenXifanTask()
        ctx = make_ctx(FakeDevice(), FakeCenter(entry(), in_center=False))
        self.assertFalse(task.can_start(ctx))

    def test_is_done_states(self):
        task = OpenXifanTask()
        self.assertTrue(task.is_done(make_ctx(
            FakeDevice(), FakeCenter(entry(button="已完成")))))
        self.assertFalse(task.is_done(make_ctx(
            FakeDevice(), FakeCenter(entry()))))
        self.assertIsNone(task.is_done(make_ctx(
            FakeDevice(), FakeCenter(None))))

    def test_start_clicks_button_and_waits_jump(self):
        device = FakeDevice()
        device.on_click = lambda b: setattr(
            device, "app", (XF_PKG, ".api.component.HomeActivity"))
        center = FakeCenter(entry())
        task = OpenXifanTask()
        ctx = make_ctx(device, center)
        self.assertTrue(task.start(ctx))
        self.assertEqual(device.clicks, [(896, 1531, 995, 1575)])
        self.assertEqual(device.app[0], XF_PKG)

    def test_start_done_raises_unavailable(self):
        row = entry(button="已完成", description="继续看短剧赚更多",
                    title="看喜番短剧赚金币")
        device = FakeDevice()
        task = OpenXifanTask()
        ctx = make_ctx(device, FakeCenter(row))
        result = task.start(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(result.reason, "今日已完成")
        self.assertEqual(device.clicks, [])

    def test_start_unsupported_button_fails_without_click(self):
        device = FakeDevice()
        task = OpenXifanTask()
        ctx = make_ctx(device, FakeCenter(entry(button="去抽奖")))
        with self.assertRaises(TaskFailedError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未定义任务按钮")
        self.assertEqual(device.clicks, [])

    def test_start_missing_entry_raises_unavailable(self):
        device = FakeDevice()
        task = OpenXifanTask(entry_scrolls=5)
        ctx = make_ctx(device, FakeCenter(None))
        with self.assertRaises(TaskUnavailableError) as raised:
            task.start(ctx)
        self.assertEqual(raised.exception.reason, "未找到任务入口")
        self.assertEqual(device.clicks, [])

    def test_start_returns_false_when_click_does_not_jump(self):
        device = FakeDevice()
        task = OpenXifanTask(launch_timeout=0.0)
        ctx = make_ctx(device, FakeCenter(entry()))
        self.assertFalse(task.start(ctx))
        # 先点按钮，未跳转再点标题
        self.assertEqual(len(device.clicks), 2)


class OpenXifanRunTest(unittest.TestCase):
    def _run(self, task, device, center, screens, nav=None):
        device.xml = screens[0] if screens else ""
        fake_time = FakeTime(step=0.5)
        ctx = make_ctx(device, center, nav=nav)
        with mock.patch.object(task_module.time, "monotonic",
                               fake_time.monotonic), \
                mock.patch.object(task_module.time, "sleep", fake_time.sleep), \
                mock.patch.object(task_module, "Screen") as screen_cls:
            screen_cls.capture.side_effect = lambda dev: (
                screens.pop(0) if len(screens) > 1 else screens[0])
            result = task.run(ctx)
        return result, fake_time, ctx

    def test_run_waits_countdown_and_pulls_back(self):
        device = FakeDevice(app=(XF_PKG, ".api.component.HomeActivity"))
        done_row = entry(button="已完成", description="继续看短剧赚更多",
                         title="看喜番短剧赚金币")
        center = FakeCenter(done_row)
        nav = FakeNav(device)
        task = OpenXifanTask(sample_interval=1.0, action_timeout=1.0)
        screens = [countdown_screen("再看 00 : 02"),
                   countdown_screen("再看 00 : 01"),
                   countdown_screen("再看 00 : 00")]
        result, fake_time, ctx = self._run(task, device, center, screens, nav)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertTrue(result.evidence["countdown"])
        self.assertFalse(result.evidence["fallback"])
        self.assertEqual(result.evidence["package"], XF_PKG)
        self.assertEqual(result.evidence["button"], "已完成")
        self.assertEqual(len(nav.ensure_calls), 1)
        self.assertEqual(device.app[0], KS_PKG)

    def test_run_uses_90s_fallback_without_countdown(self):
        device = FakeDevice(app=(XF_PKG, ".api.component.HomeActivity"))
        done_row = entry(button="已完成", description="继续看短剧赚更多",
                         title="看喜番短剧赚金币")
        center = FakeCenter(done_row)
        nav = FakeNav(device)
        task = OpenXifanTask(fallback_seconds=90.0, sample_interval=2.0,
                             action_timeout=1.0)
        empty = make_screen(node("推荐", bounds="[141,2210][231,2252]"),
                            activity=".api.component.HomeActivity", pkg=XF_PKG)
        result, fake_time, ctx = self._run(task, device, center, [empty], nav)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertFalse(result.evidence["countdown"])
        self.assertTrue(result.evidence["fallback"])
        self.assertEqual(result.evidence["wait_reason"], "fallback")
        # 兜底等待至少 90 秒（循环结束条件以单调时钟判断）
        self.assertGreaterEqual(fake_time.t, 90.0)
        self.assertLess(fake_time.t, 100.0)

    def test_run_blocks_when_pull_back_fails(self):
        device = FakeDevice(app=(XF_PKG, ".api.component.HomeActivity"))
        center = FakeCenter(entry())
        nav = FakeNav(device)
        nav.ensure_result = False
        task = OpenXifanTask(sample_interval=1.0)
        screens = [countdown_screen("再看 00 : 00")]
        result, _, _ = self._run(task, device, center, screens, nav)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "拉回快手失败")

    def test_run_blocks_when_row_not_completed_after_return(self):
        device = FakeDevice(app=(XF_PKG, ".api.component.HomeActivity"))
        center = FakeCenter(entry())
        nav = FakeNav(device)
        task = OpenXifanTask(sample_interval=1.0, action_timeout=0.0)
        screens = [countdown_screen("再看 00 : 00")]
        result, _, _ = self._run(task, device, center, screens, nav)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.reason, "返回快手后未确认任务完成")

    def test_run_handles_done_text(self):
        device = FakeDevice(app=(XF_PKG, ".api.component.HomeActivity"))
        done_row = entry(button="已完成", description="继续看短剧赚更多",
                         title="看喜番短剧赚金币")
        center = FakeCenter(done_row)
        nav = FakeNav(device)
        task = OpenXifanTask(sample_interval=1.0, action_timeout=1.0)
        screens = [countdown_screen("已完成")]
        result, _, _ = self._run(task, device, center, screens, nav)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["wait_reason"], "completed")


if __name__ == "__main__":
    unittest.main()
