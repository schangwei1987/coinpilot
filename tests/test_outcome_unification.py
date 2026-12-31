# -*- coding: utf-8 -*-
"""结果语义统一：原因码、DayState、完成条件解析与断点 L 重检。"""
import ast
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from coinpilot.apps.kuaishou import spec as ks_spec
from coinpilot.apps.kuaishou.modules.meal import all_slots_claimed, slot_states
from coinpilot.apps.kuaishou.modules.walk import (
    all_milestones_claimed, remaining_milestone_texts)
from coinpilot.apps.kuaishou.overlays.chest import ChestOverlay
from coinpilot.apps.kuaishou.tasks.claim_chest import ClaimChestTask
from coinpilot.runtime.checkpoint import RunState, StatefulTaskRunner, TaskExecution
from coinpilot.runtime.observer import STEP_DONE, STEP_LIMIT
from coinpilot.runtime.state import DayState, StateStore
from coinpilot.runner import TaskRunner
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskBlockedError, TaskFailedError,
                                  TaskResult, TaskStatus, TaskUnavailableError)
from coinpilot.tasks.spec import TaskSpec

PKG = "com.kuaishou.nebula"
ACT = "com.yxcorp.gifshow.HomeActivity"


def make_screen(*nodes, activity=ACT):
    xml = "<hierarchy>" + "".join(nodes) + "</hierarchy>"
    return Screen(PKG, activity, xml, parse_nodes(xml))


def node(text, desc="", bounds="[0,0][100,100]", cls="android.widget.TextView",
         clickable=False):
    return (f'<node text="{text}" content-desc="{desc}" class="{cls}" '
            f'clickable="{"true" if clickable else "false"}" '
            f'bounds="{bounds}"/>')


class TaskResultCodeTest(unittest.TestCase):
    def test_default_and_explicit_codes(self):
        self.assertEqual(TaskResult().code, "done.completed")
        self.assertEqual(TaskResult.limited("未达").code, "limit.incomplete")
        self.assertEqual(
            TaskResult.done("今日已完成", code="done.already_done").code,
            "done.already_done")
        self.assertEqual(TaskResult.unavailable("无入口").code,
                         "unavailable.generic")
        self.assertEqual(TaskResult.blocked("卡住").code,
                         "blocked.transient")
        self.assertEqual(TaskResult.failed("失败").code, "failed.generic")

    def test_error_codes(self):
        self.assertEqual(TaskUnavailableError("x").code,
                         "unavailable.generic")
        self.assertEqual(TaskBlockedError("x").code, "blocked.transient")
        self.assertEqual(TaskFailedError("x", code="failed.env").code,
                         "failed.env")


class DayStateTest(unittest.TestCase):
    def test_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = DayState(tmp, "dev-1", "kuaishou", date="2026-12-27")
            first.update("claim-chest", chest_index=3, chest_total=20)
            second = DayState(tmp, "dev-1", "kuaishou", date="2026-12-27")
            self.assertEqual(second.get("claim-chest", "chest_index"), 3)
            self.assertEqual(second.get("claim-chest", "chest_total"), 20)
            other_day = DayState(tmp, "dev-1", "kuaishou",
                                 date="2026-12-28")
            self.assertEqual(
                other_day.get("claim-chest", "chest_index", default=0), 0)


class MealCompletionTest(unittest.TestCase):
    def test_all_four_slots_claimed(self):
        screen = make_screen(
            node("早饭·已领"), node("午饭已补签"),
            node("晚饭已完成"), node("夜宵已领"))
        self.assertEqual(set(slot_states(screen).values()), {"done"})
        self.assertTrue(all_slots_claimed(screen))

    def test_upcoming_slot_is_not_complete(self):
        screen = make_screen(
            node("早饭·已领"), node("午饭已补签"), node("晚饭已补签"),
            node("夜宵"), node("00:43:12后领夜宵补贴", clickable=True))
        states = slot_states(screen)
        self.assertEqual(states["早饭"], "done")
        self.assertNotEqual(states["夜宵"], "done")
        self.assertFalse(all_slots_claimed(screen))

    def test_lunch_card_without_slot_label_is_matched_by_column(self):
        """实测 2026-12-29：午饭卡只渲染「已补签」，不带时段名，不能判成 missing。"""
        screen = make_screen(
            node("明早5:00领补贴", bounds="[0,255][1080,384]"),
            node("+48金币", bounds="[99,501][255,567]"),
            node("早饭·已领", bounds="[99,579][258,633]"),
            node("05:00-09:00", bounds="[96,627][258,672]"),
            node("+32金币", bounds="[342,501][498,567]"),
            node("已补签", bounds="[366,579][474,633]"),
            node("11:00-14:00", bounds="[339,627][501,672]"),
            node("+32金币", bounds="[582,501][738,567]"),
            node("晚饭·已领", bounds="[582,579][741,633]"),
            node("17:00-20:00", bounds="[579,627][741,672]"),
            node("+48金币", bounds="[825,504][981,570]"),
            node("夜宵·已领", bounds="[822,579][981,633]"),
            node("21:00-24:00", bounds="[822,627][984,675]"),
            node("明日5:00领早饭补贴", clickable=True,
                 bounds="[183,1623][897,1806]"))
        self.assertEqual(set(slot_states(screen).values()), {"done"})
        self.assertTrue(all_slots_claimed(screen))


class WalkCompletionTest(unittest.TestCase):
    def test_future_milestone_is_not_complete(self):
        screen = make_screen(
            node("今日步数"),
            node("再走6655步领188金币", cls=ks_spec.WALK_BUTTON_CLASS,
                 clickable=True))
        self.assertFalse(all_milestones_claimed(screen))
        self.assertEqual(len(remaining_milestone_texts(screen)), 1)

    def test_no_claim_and_no_future_hint_is_complete(self):
        screen = make_screen(node("今日步数"), node("已领取264金币"))
        self.assertTrue(all_milestones_claimed(screen))


class ChestProgressParsingTest(unittest.TestCase):
    def test_parses_total_and_current_index(self):
        screen = make_screen(
            node(ks_spec.CHEST_REWARD_TITLE),
            node("今天共有20个宝箱可开启"),
            node("", desc="41金币 第3个 "),
            node("", desc="89金币 第4个 "),
            node("", desc="?金币 第20个 "))
        overlay = ChestOverlay(device=None)
        self.assertEqual(overlay.reward_progress(screen),
                         {"index": 3, "total": 20})

    def test_missing_total_returns_none(self):
        screen = make_screen(node("第3个"))
        self.assertIsNone(ChestOverlay(device=None).reward_progress(screen))

    def test_capture_progress_persists_daily_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            day_state = DayState(tmp, "dev-1", "kuaishou",
                                 date="2026-12-27")
            chest = SimpleNamespace(reward_progress=lambda: {
                "index": 3, "total": 20})
            ctx = SimpleNamespace(day_state=day_state)
            progress = {"index": 0}
            ClaimChestTask()._capture_progress(ctx, chest, progress)
            self.assertEqual(progress, {"index": 3, "total": 20})
            self.assertEqual(
                DayState(tmp, "dev-1", "kuaishou", date="2026-12-27")
                .get("claim-chest", "chest_index"), 3)


class _StepTask:
    name = "结果任务"

    def __init__(self, results):
        self.results = list(results)
        self.runs = 0
        self.finishes = 0

    def can_start(self, ctx):
        return True

    def start(self, ctx):
        return True

    def run(self, ctx):
        self.runs += 1
        value = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        return value

    def finish(self, ctx):
        self.finishes += 1


class _Collector:
    def __init__(self):
        self.ends = []

    def on_step_begin(self, step):
        pass

    def on_step_end(self, step, outcome, **kwargs):
        self.ends.append((outcome, kwargs))


class _Ctx:
    def __init__(self):
        self.device = SimpleNamespace(serial="dev")
        self.nav = SimpleNamespace(ensure=lambda target: True)
        self.center = None
        self.app = SimpleNamespace(key="kuaishou", home_module="home")
        self.session = None
        self.task_entry = None


class OutcomeFlowTest(unittest.TestCase):
    def test_can_start_result_done_skips_run(self):
        class DonePrecheckTask(_StepTask):
            def can_start(self, ctx):
                return TaskResult.done("今日已完成",
                                       code="done.already_done")

        task = DonePrecheckTask([])
        observer = _Collector()
        self.assertTrue(TaskRunner(_Ctx(), [task], observer=observer).run())
        self.assertEqual(task.runs, 0)
        outcome, kwargs = observer.ends[0]
        self.assertEqual(outcome, STEP_DONE)
        self.assertEqual(kwargs["code"], "done.already_done")
        self.assertFalse(kwargs["entered"])

    def test_limit_is_rechecked_on_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(Path(tmp), device="dev", plan_key="plan",
                               date="2026-12-27")
            state = RunState(store, SimpleNamespace(source="plan.toml",
                                                    name="plan"),
                             device="dev", run_id="run-1")
            item = SimpleNamespace(key="fake", params={}, app="app",
                                   item_id="item-1", index=1, enabled=True)
            spec = TaskSpec("fake", "结果任务", lambda: _StepTask([]))
            ctx = _Ctx()

            first = _StepTask([TaskResult.limited("未达完成条件")])
            observer = _Collector()
            runner = StatefulTaskRunner(
                ctx, [TaskExecution(item=item, task=first, spec=spec,
                                    params={})],
                state, 1, observer=observer)
            self.assertTrue(runner.run())
            self.assertEqual(observer.ends[0][0], STEP_LIMIT)

            # 下一次执行：L 不跳过，重新执行后可转为 D
            second = _StepTask([TaskResult.done("已完成")])
            observer = _Collector()
            runner = StatefulTaskRunner(
                ctx, [TaskExecution(item=item, task=second, spec=spec,
                                    params={})],
                state, 1, observer=observer)
            self.assertTrue(runner.run())
            self.assertEqual(second.runs, 1)
            self.assertEqual(observer.ends[0][0], STEP_DONE)


class RunAnnotationContractTest(unittest.TestCase):
    def test_kuaishou_run_returns_task_result(self):
        root = (Path(__file__).resolve().parents[1] / "coinpilot" / "apps"
                / "kuaishou" / "tasks")
        files = sorted(root.glob("*.py"))
        checked = 0
        for path in files:
            if path.name in ("base.py", "declarations.py", "registry.py",
                             "__init__.py"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == "run":
                    checked += 1
                    ann = ast.unparse(node.returns) if node.returns else ""
                    self.assertEqual(ann, "TaskResult",
                                     f"{path.name} run() 缺少 -> TaskResult")
        self.assertEqual(checked, 20)


if __name__ == "__main__":
    unittest.main()
