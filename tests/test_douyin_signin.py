# -*- coding: utf-8 -*-
"""抖音极速版骨架与「新人签到领金币」：识别、行聚合、状态分类与任务流程。"""
import unittest

from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.douyin import spec as config
from coinpilot.apps.douyin.modules import earn, home
from coinpilot.apps.douyin.modules.earn import (EarnRow, RowLookup,
                                                rows_from_ocr,
                                                signin_row_state)
from coinpilot.apps.douyin.modules.ids import ModuleId
from coinpilot.apps.douyin.overlays import ad_skip_bounds, detect_overlays
from coinpilot.apps.douyin.task_matching import matched_task_key
from coinpilot.apps.douyin.tasks.signin import SigninTask
from coinpilot.modules.base import ModuleMatch
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskResult, TaskStatus,
                                  TaskUnavailableError)

WINDOW = (1080, 2340)


def node(text="", bounds="[0,0][10,10]", clickable=False, rid="",
         desc="", cls="android.widget.TextView") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.HOME_ACTIVITY) -> Screen:
    return Screen(config.APP_PACKAGE, activity, xml, parse_nodes(xml))


def home_xml(panel: bool = False) -> str:
    """43.1 首页实测结构：底部导航 + 顶部 tab（面板打开时二者仍在）。"""
    parts = [
        node("首页", bounds="[57,2233][159,2301]", desc="首页，按钮"),
        node("朋友", bounds="[273,2233][375,2301]", desc="朋友，按钮"),
        node("消息", bounds="[705,2233][807,2301]", desc="消息，按钮"),
        node("我", bounds="[946,2233][997,2301]", desc="我，按钮"),
        node("推荐", bounds="[681,171][777,236]",
             desc="推荐，已选中，按钮"),
        # 右下「开宝箱」浮标：可点击、无文案
        node("", bounds="[427,2160][652,2340]", clickable=True, rid="kfi",
             cls="android.widget.FrameLayout"),
        # 全屏播放器
        node("", bounds="[0,0][1080,2193]", clickable=True, rid="g_p",
             desc="播放视频，按钮"),
    ]
    if panel:
        parts.append(node("", bounds="[0,0][1080,2340]", clickable=True,
                          rid="root_view",
                          cls="android.widget.FrameLayout"))
        parts.append(node("", bounds="[173,881][648,933]",
                          desc="距1月29日签到结束还剩28天",
                          cls="android.view.ViewGroup"))
    return "".join(parts)


def signin_lines(with_button: bool = True, with_desc: bool = True,
                 button_text: str = "去签到"):
    """43.1 面板 OCR 实测布局（标题 / 同行按钮 / 下方描述）。"""
    lines = [
        OcrLine("赚钱任务", (137, 176, 329, 223)),
        OcrLine("金币收益>", (104, 341, 282, 379)),
        OcrLine("限时任务", (49, 702, 237, 749)),
        OcrLine("新人签到领金币", (175, 822, 489, 862)),
    ]
    if with_button:
        lines.append(OcrLine(button_text, (867, 851, 989, 894)))
    if with_desc:
        lines.append(OcrLine("距1月29日签到结束还剩28天",
                             (176, 890, 645, 923)))
    lines.extend([
        OcrLine("看广告赚金币", (175, 1756, 445, 1796)),
        OcrLine("去观看", (865, 1813, 988, 1855)),
        OcrLine("看20秒指定视频任务，单日最高可赚",
                (175, 1829, 769, 1862)),
    ])
    return lines


class RuleMatchTest(unittest.TestCase):
    def test_signin_title_matches(self):
        self.assertEqual(matched_task_key("新人签到领金币"), "signin")
        # 标题后缀变化（金额/天数）仍算同一任务
        self.assertEqual(matched_task_key("新人签到领金币 3500"), "signin")
        self.assertEqual(matched_task_key("看广告赚金币"), "")
        self.assertEqual(matched_task_key(""), "")

    def test_unknown_field_rejected(self):
        from coinpilot.apps.douyin import task_matching

        with self.assertRaises(ValueError):
            task_matching._compile_rule("x", {"patterns": ("^a$",),
                                              "nope": 1})

    def test_rule_requires_title_or_pattern(self):
        from coinpilot.apps.douyin import task_matching

        with self.assertRaises(ValueError):
            task_matching._compile_rule("x", {})


class RowParseTest(unittest.TestCase):
    def test_row_with_button_and_description(self):
        rows = rows_from_ocr(signin_lines(), WINDOW)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.key, "signin")
        self.assertEqual(row.title, "新人签到领金币")
        self.assertEqual(row.button_text, "去签到")
        self.assertEqual(row.description, "距1月29日签到结束还剩28天")
        self.assertEqual(row.source, "ocr")
        self.assertEqual(signin_row_state(row), "pending")

    def test_button_without_description_is_still_pending(self):
        rows = rows_from_ocr(signin_lines(with_desc=False), WINDOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(signin_row_state(rows[0]), "pending")

    def test_button_after_signin_becomes_view_means_done(self):
        # 201 真机实测：签到后同排按钮从「去签到」变成「去查看」，不是消失
        rows = rows_from_ocr(signin_lines(button_text="去查看"), WINDOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "去查看")
        self.assertEqual(signin_row_state(rows[0]), "done")

    def test_missing_button_is_unknown_not_done(self):
        # 读不到按钮可能是 OCR 漏读，不能当已完成（否则会漏签）
        rows = rows_from_ocr(signin_lines(with_button=False), WINDOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")
        self.assertEqual(signin_row_state(rows[0]), "unknown")

    def test_incomplete_row_is_unknown(self):
        rows = rows_from_ocr(
            signin_lines(with_button=False, with_desc=False), WINDOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(signin_row_state(rows[0]), "unknown")

    def test_button_of_other_row_is_not_paired(self):
        lines = signin_lines(with_button=False, with_desc=False)
        # 下方「看广告赚金币」行的「去观看」离得太远，不能配给签到行
        rows = rows_from_ocr(lines, WINDOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")

    def test_done_and_unsupported_button_texts(self):
        done = rows_from_ocr(signin_lines(button_text="已完成"), WINDOW)[0]
        self.assertEqual(signin_row_state(done), "done")
        other = rows_from_ocr(signin_lines(button_text="立即领取"), WINDOW)[0]
        self.assertEqual(signin_row_state(other), "unsupported")

    def test_left_column_button_is_not_paired(self):
        lines = signin_lines(with_button=False)
        lines.append(OcrLine("去签到", (60, 852, 180, 894)))
        rows = rows_from_ocr(lines, WINDOW)
        self.assertEqual(rows[0].button_text, "")


class HomeScreenTest(unittest.TestCase):
    def test_home_screen(self):
        self.assertTrue(home.is_home_screen(make_screen(home_xml())))

    def test_panel_is_not_home(self):
        screen = make_screen(home_xml(panel=True))
        self.assertTrue(home.panel_visible(screen))
        self.assertFalse(home.is_home_screen(screen))

    def test_panel_visible_by_countdown_desc(self):
        xml = node("首页", bounds="[57,2233][159,2301]", desc="首页，按钮")
        xml += node("", bounds="[173,881][648,933]",
                     desc="距12月31日签到结束还剩28天")
        self.assertTrue(home.panel_visible(make_screen(xml)))

    def test_other_package_is_not_home(self):
        screen = Screen("com.other", config.HOME_ACTIVITY,
                        home_xml(), parse_nodes(home_xml()))
        self.assertFalse(home.is_home_screen(screen))

    def test_float_bounds(self):
        bounds = home.float_bounds(make_screen(home_xml()))
        self.assertEqual(bounds, (427, 2160, 652, 2340))

    def test_tab_bounds_uses_clickable_container(self):
        xml = home_xml() + node("", bounds="[0,2195][216,2340]",
                                clickable=True,
                                cls="android.widget.FrameLayout")
        self.assertEqual(home.tab_bounds(make_screen(xml), "首页"),
                         (0, 2195, 216, 2340))


class ModuleDetectTest(unittest.TestCase):
    def setUp(self):
        self.modules = {module.id: module for module in DOUYIN.build_modules()}

    def test_home_detected(self):
        match = self.modules[ModuleId.HOME].detect(make_screen(home_xml()))
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.HOME)

    def test_earn_panel_detected(self):
        match = self.modules[ModuleId.EARN].detect(
            make_screen(home_xml(panel=True)))
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.EARN)

    def test_home_not_detected_on_panel(self):
        self.assertIsNone(
            self.modules[ModuleId.HOME].detect(make_screen(home_xml(panel=True))))

    def test_other_always_fallback(self):
        match = self.modules[ModuleId.OTHER].detect(make_screen(""))
        self.assertEqual(match.module, ModuleId.OTHER)


class OverlayTest(unittest.TestCase):
    # 真实 dump 一定含全屏容器（action_bar_root [0,0][1080,2340]），
    # 屏幕高度按节点 bounds 最大 y2 推算，所以夹具必须带上它。
    FULLSCREEN = node("", bounds="[0,0][1080,2340]", rid="action_bar_root",
                      cls="android.widget.LinearLayout")

    def test_ad_skip_inside_top_area(self):
        xml = self.FULLSCREEN + node("5s | 跳过", bounds="[900,120][1040,190]",
                                     clickable=True)
        self.assertEqual(ad_skip_bounds(make_screen(xml)), (900, 120, 1040, 190))
        self.assertEqual(detect_overlays(make_screen(xml)), {"ad_skip"})

    def test_skip_outside_top_area_ignored(self):
        xml = self.FULLSCREEN + node("跳过", bounds="[900,1800][1040,1900]",
                                     clickable=True)
        self.assertIsNone(ad_skip_bounds(make_screen(xml)))
        self.assertEqual(detect_overlays(make_screen(xml)), set())

    def test_registry_exposes_overlay_by_key(self):
        registry = DOUYIN.build_overlays(None)
        self.assertEqual(registry["ad_skip"].key, "ad_skip")
        with self.assertRaises(KeyError):
            registry["nope"]


class FakeDevice:
    def __init__(self):
        self.taps = []
        self.backs = 0

    def tap(self, x, y):
        self.taps.append((x, y))

    def click_bounds(self, bounds):
        x1, y1, x2, y2 = bounds
        self.taps.append(((x1 + x2) // 2, (y1 + y2) // 2))

    def press_back(self):
        self.backs += 1


class FakeView:
    def __init__(self, lookup, popup="明日签到 +3500金币"):
        self.lookup = lookup
        self.popup = popup
        self.clicked = []
        self.closed = 0
        self.ensured = 0
        self.ensure_ok = True
        self.visible = True

    def is_visible(self, screen=None):
        return self.visible

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        return self.ensure_ok

    def locate_row(self, task_key, state_fn, max_swipes=None, interval=None):
        return self.lookup

    def click_row(self, row):
        self.clicked.append(row)

    def wait_signin_popup(self, timeout=None):
        return self.popup

    def close_popup(self, timeout=None):
        self.closed += 1
        return True

    def find_row(self, task_key, screen=None):
        return self.lookup.row


class FakeNav:
    def __init__(self, view, screen):
        self._view = view
        self.screen = screen
        self.ensured = 0

    def view(self, module_id):
        return self._view

    def snapshot(self):
        return self.screen

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensured += 1
        return True

    def identify_screen(self, screen):
        return ModuleMatch(ModuleId.EARN)


class FakeCtx:
    def __init__(self, view, screen=None):
        self.device = FakeDevice()
        self.nav = FakeNav(view, screen or make_screen(home_xml(panel=True)))
        self.app = DOUYIN
        self.center = None

    def progress(self, label=""):
        pass


def row_lookup(state, **kwargs):
    row = EarnRow(key="signin", title="新人签到领金币",
                  title_bounds=(175, 822, 489, 862),
                  description="距1月29日签到结束还剩28天",
                  button_text=kwargs.pop("button", "去签到"),
                  button_bounds=(867, 851, 989, 894))
    return RowLookup(state, row=row, pages=1, **kwargs)


class SigninTaskTest(unittest.TestCase):
    def test_pending_signs_once(self):
        view = FakeView(row_lookup("pending"))
        ctx = FakeCtx(view)
        result = SigninTask().run(ctx)
        self.assertIsInstance(result, TaskResult)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(len(view.clicked), 1)
        # 点击目标是右侧「去签到」按钮，不是标题
        self.assertEqual(view.clicked[0].button_bounds, (867, 851, 989, 894))
        self.assertEqual(result.evidence["state"], "signed")
        self.assertEqual(result.evidence["button"], "去签到")
        self.assertIn("明日签到", result.evidence["popup"])
        # 领奖后必须关浮层
        self.assertGreaterEqual(view.closed, 1)

    def test_already_done_does_not_click(self):
        view = FakeView(row_lookup("done", button="去查看"))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(view.clicked, [])

    def test_entry_missing_raises_unavailable(self):
        view = FakeView(RowLookup("not_found", pages=5, reached_bottom=True))
        with self.assertRaises(TaskUnavailableError) as ctx:
            SigninTask().run(FakeCtx(view))
        self.assertEqual(ctx.exception.code, "unavailable.entry_missing")
        self.assertIn("pages", ctx.exception.evidence)

    def test_missing_ocr_is_env_failure(self):
        view = FakeView(RowLookup("no_ocr", pages=1))
        with self.assertRaises(TaskFailedError) as ctx:
            SigninTask().run(FakeCtx(view))
        self.assertEqual(ctx.exception.code, "failed.env")

    def test_unsupported_button_fails_without_click(self):
        view = FakeView(row_lookup("unsupported", button="领金币"))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertEqual(view.clicked, [])

    def test_incomplete_row_is_blocked(self):
        view = FakeView(row_lookup("unknown", button=""))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(view.clicked, [])

    def test_unconfirmed_side_effect_is_final_failure(self):
        view = FakeView(row_lookup("pending"), popup="")
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")
        # 绝不能重投
        self.assertEqual(len(view.clicked), 1)

    def test_left_panel_is_blocked(self):
        view = FakeView(RowLookup("left", pages=1))
        result = SigninTask().run(FakeCtx(view))
        self.assertEqual(result.status, TaskStatus.BLOCKED)

    def test_no_view_is_blocked(self):
        ctx = FakeCtx(None)
        result = SigninTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_view")

    def test_start_returns_false_when_panel_not_opened(self):
        view = FakeView(RowLookup("pending"))
        view.visible = False
        view.ensure_ok = False
        ctx = FakeCtx(view)
        self.assertFalse(SigninTask().start(ctx))
        result = SigninTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "open_failed")

    def test_is_done_reads_current_panel(self):
        task = SigninTask()
        self.assertFalse(task.is_done(FakeCtx(
            FakeView(row_lookup("pending")))))
        self.assertTrue(task.is_done(FakeCtx(
            FakeView(row_lookup("done", button="去查看")))))
        self.assertIsNone(task.is_done(FakeCtx(
            FakeView(row_lookup("unsupported", button="领金币")))))

    def test_can_start_requires_foreground_app(self):
        task = SigninTask()
        self.assertTrue(task.can_start(FakeCtx(FakeView(None))))
        ctx = FakeCtx(FakeView(None))
        ctx.nav.screen = Screen("com.other", config.HOME_ACTIVITY, "", ())
        self.assertFalse(task.can_start(ctx))

    def test_finish_returns_home(self):
        view = FakeView(row_lookup("done", button="去查看"))
        ctx = FakeCtx(view)
        SigninTask().finish(ctx)
        self.assertEqual(ctx.nav.ensured, 1)
        self.assertGreaterEqual(view.closed, 1)

    def test_invalid_params_rejected(self):
        with self.assertRaises(ValueError):
            SigninTask(enter_timeout=-1)
        with self.assertRaises(ValueError):
            SigninTask(scan_swipes=-1)


class SigninDeclarationTest(unittest.TestCase):
    def test_profile_wires_task(self):
        spec = DOUYIN.task_spec("signin")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "新人签到领金币")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.max_recoveries, 0)
        self.assertIn("signin", DOUYIN.task_declarations)
        self.assertEqual(spec.param_names(),
                         DOUYIN.task_declarations["signin"].param_names)

    def test_cli_params_mapped(self):
        from coinpilot.apps.douyin.cli import TASK_PARAM_CLI

        self.assertEqual(set(TASK_PARAM_CLI), set(DOUYIN.tasks))
        self.assertEqual(set(TASK_PARAM_CLI["signin"]),
                         set(DOUYIN.tasks["signin"].param_names()) - {
                             "scroll_interval"})


if __name__ == "__main__":
    unittest.main()
