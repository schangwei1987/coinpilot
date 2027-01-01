# -*- coding: utf-8 -*-
"""抖音极速版「读取金币余额」：面板顶部解析、任务流程与注册一致性。"""
import unittest

from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.douyin import spec as config
from coinpilot.apps.douyin.modules.ids import ModuleId
from coinpilot.apps.douyin.tasks.coin_balance import (CoinBalanceTask,
                                                      parse_coin_balance)
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import TaskFailedError, TaskResult, TaskStatus

WINDOW = (1080, 2310)


def panel_lines(balance="28593", cash="6.58", label="金币收益>",
                with_balance=True):
    """面板第一屏顶部 OCR 布局（2027-01-01 202 / 1080×2310 实测）。"""
    lines = [
        OcrLine("赚钱任务", (135, 155, 328, 203)),
        OcrLine(label, (104, 320, 282, 358)),
        OcrLine("现金收益>", (539, 321, 717, 358)),
        OcrLine(cash, (538, 389, 723, 470)),
        OcrLine("去提现", (831, 394, 943, 433)),
        OcrLine("每天凌晨自动兑换现金", (105, 508, 444, 543)),
        OcrLine("新人签到领金币", (174, 800, 490, 843)),
        # 签到阶段奖励金额：与标题同列但远在下方，不能被当成余额
        OcrLine("24480", (170, 1120, 300, 1160)),
        OcrLine("明日0点领金币", (177, 1249, 473, 1292)),
        OcrLine("最高20000", (513, 1494, 741, 1537)),
    ]
    if with_balance:
        lines.append(OcrLine(balance, (107, 395, 355, 464)))
    return lines


class ParseBalanceTest(unittest.TestCase):
    def test_reads_balance_under_label(self):
        self.assertEqual(parse_coin_balance(panel_lines(), WINDOW),
                         (28593, "28593"))

    def test_task_row_amount_far_below_not_read(self):
        # 签到阶段奖励「24480」与标题同列但在屏幕中部，不在顶部余额区
        coins, raw = parse_coin_balance(panel_lines(), WINDOW)
        self.assertNotEqual(coins, 24480)
        coins, _ = parse_coin_balance(
            panel_lines(with_balance=False), WINDOW)
        self.assertIsNone(coins)

    def test_cash_amount_with_decimal_not_read(self):
        self.assertIsNone(parse_coin_balance(
            panel_lines(with_balance=False), WINDOW)[0])

    def test_cash_amount_pure_digits_excluded_by_column(self):
        # 现金余额即使被 OCR 读成纯数字（658），也在右半屏不同列
        self.assertIsNone(parse_coin_balance(
            panel_lines(cash="658", with_balance=False), WINDOW)[0])

    def test_thousands_separator_accepted(self):
        self.assertEqual(parse_coin_balance(
            panel_lines(balance="28,593"), WINDOW), (28593, "28,593"))

    def test_merged_label_and_number(self):
        # OCR 把标题与数字合并成一行时的兜底
        self.assertEqual(parse_coin_balance(
            panel_lines(label="金币收益>28593", with_balance=False),
            WINDOW), (28593, "28593"))

    def test_label_outside_top_area_ignored(self):
        lines = panel_lines()
        lines[1] = OcrLine("金币收益>", (104, 900, 282, 938))
        self.assertIsNone(parse_coin_balance(lines, WINDOW)[0])

    def test_missing_label(self):
        self.assertIsNone(parse_coin_balance(
            panel_lines(label="金币奖励>"), WINDOW)[0])

    def test_without_window_size_uses_nearest_value(self):
        self.assertEqual(parse_coin_balance(panel_lines(), None),
                         (28593, "28593"))

    def test_empty_lines(self):
        self.assertEqual(parse_coin_balance([], WINDOW), (None, ""))
        self.assertEqual(parse_coin_balance(None, WINDOW), (None, ""))


# ---------- 任务流程假对象 ----------
class FakeDevice:
    def __init__(self, size=WINDOW):
        self.size = size

    def window_size(self):
        return self.size


class FakeEarnView:
    def __init__(self, pages, visible=True, ensure_ok=True):
        self.pages = list(pages)
        self.visible = (list(visible) if isinstance(visible, list)
                        else visible)
        self.ensure_ok = ensure_ok
        self.device = FakeDevice()
        self.ensured = 0
        self.scrolled_top = 0
        self.reads = 0

    def is_visible(self, screen=None):
        if isinstance(self.visible, list):
            return self.visible.pop(0) if len(self.visible) > 1 else self.visible[0]
        return self.visible

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        # 真实 ensure() 会打开面板并回顶：成功后当前屏就是面板第一屏
        if self.ensure_ok and isinstance(self.visible, bool):
            self.visible = True
        return self.ensure_ok

    def scroll_to_top(self, times=None):
        self.scrolled_top += 1
        return True

    def snapshot(self):
        return "panel-screen"

    def ocr_lines(self, screen=None):
        self.reads += 1
        if len(self.pages) > 1:
            return self.pages.pop(0)
        return self.pages[0]


class FakeNav:
    def __init__(self, earn_view, screen=None):
        self.earn_view = earn_view
        self.screen = screen

    def view(self, module_id):
        if module_id != ModuleId.EARN:
            return None
        return self.earn_view

    def snapshot(self):
        return self.screen

    def ensure(self, target=None, timeout=None, restarts=None):
        return True


class FakeCtx:
    def __init__(self, earn_view, screen=None):
        self.device = FakeDevice()
        self.nav = FakeNav(earn_view, screen)
        self.app = DOUYIN
        self.center = None
        self.progress_labels = []

    def progress(self, label=""):
        self.progress_labels.append(label)


class CoinBalanceTaskTest(unittest.TestCase):
    def _ctx(self, pages, visible=True, ensure_ok=True):
        view = FakeEarnView(pages, visible=visible, ensure_ok=ensure_ok)
        return FakeCtx(view), view

    def test_success_needs_two_equal_reads(self):
        ctx, view = self._ctx([panel_lines()] * 3)
        result = CoinBalanceTask().run(ctx)
        self.assertIsInstance(result, TaskResult)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["coins"], 28593)
        self.assertEqual(result.evidence["source"], "28593")
        self.assertEqual(result.evidence["state"], "read")
        self.assertEqual(result.evidence["title"], "金币收益")
        self.assertEqual(view.reads, 2)

    def test_unstable_readings_adopt_last(self):
        ctx, view = self._ctx([panel_lines(balance="28593"),
                               panel_lines(balance="19716"),
                               panel_lines(balance="16923")])
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["coins"], 16923)
        self.assertEqual(view.reads, 3)

    def test_first_read_missing_then_rendered(self):
        ctx, view = self._ctx([panel_lines(with_balance=False),
                               panel_lines(), panel_lines()])
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["coins"], 28593)
        self.assertIn("等待金币收益渲染", ctx.progress_labels)

    def test_missing_balance_is_blocked(self):
        ctx, _ = self._ctx([panel_lines(with_balance=False)])
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "missing")

    def test_missing_ocr_is_env_failure(self):
        ctx, _ = self._ctx([None])
        with self.assertRaises(TaskFailedError) as caught:
            CoinBalanceTask().run(ctx)
        self.assertEqual(caught.exception.code, "failed.env")

    def test_left_panel_is_blocked(self):
        ctx, _ = self._ctx([panel_lines()], visible=[True, False])
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "left")

    def test_no_view_is_blocked(self):
        ctx = FakeCtx(None)
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_view")

    def test_open_failed_is_blocked(self):
        ctx, view = self._ctx([panel_lines()], visible=False,
                              ensure_ok=False)
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "open_failed")
        self.assertEqual(view.ensured, 1)

    def test_start_returns_to_panel_first_screen(self):
        ctx, view = self._ctx([panel_lines()], visible=False)
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.ensured, 1)

    def test_visible_panel_scrolls_to_top_before_reading(self):
        # 面板已打开但被前面的任务滚过：余额只在第一屏，必须先回顶
        ctx, view = self._ctx([panel_lines()] * 2, visible=True)
        result = CoinBalanceTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(view.scrolled_top, 1)
        self.assertEqual(view.ensured, 0)

    def test_can_start_requires_app_foreground(self):
        panel_xml = (
            '<node text="" resource-id="root_view" content-desc="" '
            'bounds="[0,0][1080,2310]" clickable="true" />')
        ctx = FakeCtx(None, screen=Screen(config.APP_PACKAGE,
                                          config.HOME_ACTIVITY, panel_xml,
                                          parse_nodes(panel_xml)))
        self.assertTrue(CoinBalanceTask().can_start(ctx))
        other = (
            '<node text="" resource-id="root_view" content-desc="" '
            'bounds="[0,0][1080,2310]" clickable="true" />')
        ctx.nav.screen = Screen("com.other.app", "OtherActivity", other,
                                parse_nodes(other))
        self.assertFalse(CoinBalanceTask().can_start(ctx))


class CoinBalanceRegistrationTest(unittest.TestCase):
    def test_profile_wires_task(self):
        spec = DOUYIN.task_spec("coin-balance")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "读取金币余额")
        self.assertEqual(spec.resume_policy, "always")
        self.assertEqual(spec.max_recoveries, 0)
        self.assertEqual(spec.capture_policy, "on_blocked")
        self.assertIs(spec.factory, CoinBalanceTask)

    def test_declaration_matches_task_params(self):
        self.assertIn("coin-balance", DOUYIN.task_declarations)
        self.assertEqual(
            DOUYIN.task_spec("coin-balance").param_names(),
            DOUYIN.task_declarations["coin-balance"].param_names)

    def test_cli_params_mapped(self):
        from coinpilot.apps.douyin.cli import TASK_PARAM_CLI

        self.assertEqual(set(TASK_PARAM_CLI), set(DOUYIN.tasks))
        self.assertEqual(TASK_PARAM_CLI["coin-balance"], {})

    def test_balance_snapshot_includes_douyin(self):
        from coinpilot.control.income import (build_balance_snapshot,
                                             supported_balance_apps)

        self.assertIn("douyin", supported_balance_apps())
        tasks = build_balance_snapshot()["plan"]["tasks"]
        douyin = [item for item in tasks if item["app"] == "douyin"]
        self.assertEqual(len(douyin), 1)
        self.assertEqual(douyin[0]["task"], config.BALANCE_TASK_KEY)


if __name__ == "__main__":
    unittest.main()
