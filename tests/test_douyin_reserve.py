# -*- coding: utf-8 -*-
"""抖音极速版「预约领金币 / 领金币」：标题规则、行状态、预约页门面与任务流程。"""
import unittest

from PIL import Image

from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.douyin import spec as config
from coinpilot.apps.douyin.modules import earn, home
from coinpilot.apps.douyin.modules.earn import (EarnRow, RowLookup,
                                                reserve_row_state,
                                                rows_from_ocr)
from coinpilot.apps.douyin.modules.ids import ModuleId
from coinpilot.apps.douyin.modules.reserve import (ReserveModule, ReserveView,
                                                   is_reserve_page)
from coinpilot.apps.douyin.task_matching import matched_task_key
from coinpilot.apps.douyin.tasks.reserve import ReserveTask
from coinpilot.modules.base import ModuleMatch
from coinpilot.ocr import OcrLine
from coinpilot.screen import Screen, parse_nodes
from coinpilot.tasks.base import (TaskFailedError, TaskResult, TaskStatus,
                                  TaskUnavailableError)

WINDOW = (1080, 2310)
PAGE_ACTIVITY = ("com.ss.android.ugc.aweme.bullet.ui."
                 "BulletContainerActivity")


def node(text="", bounds="[0,0][10,10]", clickable=False, rid="",
         desc="", cls="android.widget.TextView") -> str:
    return (f'<node text="{text}" resource-id="{rid}" class="{cls}" '
            f'content-desc="{desc}" bounds="{bounds}" '
            f'clickable="{str(clickable).lower()}" />')


def make_screen(xml: str, activity: str = config.HOME_ACTIVITY) -> Screen:
    return Screen(config.APP_PACKAGE, activity, xml, parse_nodes(xml))


def panel_xml(extra_descs=()) -> str:
    parts = [
        node("推荐", bounds="[681,150][777,215]", desc="推荐，已选中，按钮"),
        node("", bounds="[0,0][1080,2310]", clickable=True, rid="root_view",
             cls="android.widget.FrameLayout"),
        node("", bounds="[173,881][648,933]",
             desc="距1月23日签到结束还剩22天",
             cls="android.view.ViewGroup"),
    ]
    for desc in extra_descs:
        parts.append(node("", bounds="[174,1320][541,1361]", desc=desc,
                          cls="android.view.ViewGroup"))
    return "".join(parts)


def page_xml(descs=(), countdown="") -> str:
    parts = [node("", bounds="[0,0][1080,2193]", cls="android.widget.FrameLayout")]
    for desc in descs:
        parts.append(node("", bounds="[100,1300][400,1400]", desc=desc,
                          cls="android.view.ViewGroup"))
    if countdown:
        parts.append(node("", bounds="[486,1707][632,1744]", desc=countdown,
                          cls="android.view.ViewGroup"))
    return "".join(parts)


def reserve_lines(title="预约领金币", button="去预约",
                  desc="今日预约，明日领金币",
                  with_button=True, with_desc=True):
    """面板预约行 OCR 布局（2027-01-01 201/202 实测，标题与按钮同行）。"""
    lines = [
        OcrLine("赚钱任务", (135, 155, 328, 203)),
        OcrLine("限时任务", (49, 682, 236, 729)),
        OcrLine(title, (175, 1250, 401, 1293)),
        OcrLine("最高45", (467, 1252, 612, 1296)),
    ]
    if with_button:
        lines.append(OcrLine(button, (867, 1282, 988, 1324)))
    if with_desc:
        lines.append(OcrLine(desc, (174, 1320, 541, 1361)))
    lines.extend([
        OcrLine("看广告赚金币", (175, 1490, 447, 1535)),
        OcrLine("去观看", (867, 1550, 988, 1592)),
    ])
    return lines


def row_lookup(state, **kwargs):
    row = kwargs.pop("row", None)
    if row is None:
        row = reserve_row(
            title=kwargs.pop("title", "预约领金币"),
            button=kwargs.pop("button", "去预约"),
            desc=kwargs.pop("desc", "今日预约，明日领金币"))
    return RowLookup(state, row=row, pages=1, **kwargs)


def reserve_row(title="预约领金币", button="去预约",
                desc="今日预约，明日领金币",
                button_bounds=(867, 1282, 988, 1324)):
    return EarnRow(
        key="reserve", title=title,
        title_bounds=(175, 1250, 401, 1293), description=desc,
        button_text=button,
        button_bounds=button_bounds if button else None)


class RuleMatchTest(unittest.TestCase):
    def test_reserve_title_variants_match(self):
        self.assertEqual(matched_task_key("预约领金币"), "reserve")
        self.assertEqual(matched_task_key("预约领金币 最高45"), "reserve")
        self.assertEqual(matched_task_key("领金币"), "reserve")
        self.assertEqual(matched_task_key("明日0点领金币"), "reserve")
        self.assertEqual(matched_task_key("领金币 最高9424"), "reserve")

    def test_signin_and_other_rows_not_reserve(self):
        self.assertEqual(matched_task_key("新人签到领金币"), "signin")
        self.assertEqual(matched_task_key("看广告赚金币"), "watch-ad")
        self.assertEqual(matched_task_key("逛街赚钱"), "")
        self.assertEqual(matched_task_key(""), "")


def rows_for(lines, key="reserve"):
    """只取指定任务键的行（面板同时还有看广告等其它已识别行）。"""
    return [row for row in rows_from_ocr(lines, WINDOW) if row.key == key]


class RowParseTest(unittest.TestCase):
    def test_pending_reserve_row(self):
        rows = rows_for(reserve_lines())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.key, "reserve")
        self.assertEqual(row.title, "预约领金币")
        self.assertEqual(row.button_text, "去预约")
        self.assertEqual(row.description, "今日预约，明日领金币")
        self.assertEqual(reserve_row_state(row), "pending_reserve")

    def test_pending_claim_row(self):
        rows = rows_for(reserve_lines(
            title="领金币", button="去领取", desc="已预约，24点前可领取"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(reserve_row_state(rows[0]), "pending_claim")

    def test_reserved_row(self):
        rows = rows_for(reserve_lines(
            title="明日0点领金币", button="已预约",
            desc="已预约，02:49:55后可领取"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "已预约")
        self.assertEqual(reserve_row_state(rows[0]), "reserved")

    def test_reserved_by_description_when_button_occluded(self):
        # 201 实测：预约后行移到限时任务末尾，按钮被右下浮标遮挡，OCR 读不到
        rows = rows_for(reserve_lines(
            title="明日0点领金币", with_button=False,
            desc="已预约，02:48:01后可领取"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].button_text, "")
        self.assertEqual(reserve_row_state(rows[0]), "reserved")

    def test_missing_button_and_description_is_unknown(self):
        rows = rows_for(reserve_lines(
            title="领金币", with_button=False, with_desc=False))
        self.assertEqual(len(rows), 1)
        self.assertEqual(reserve_row_state(rows[0]), "unknown")

    def test_missing_button_with_pending_description_is_unknown(self):
        rows = rows_for(reserve_lines(
            title="预约领金币", with_button=False,
            desc="今日预约，明日领金币"))
        self.assertEqual(reserve_row_state(rows[0]), "unknown")

    def test_unsupported_button(self):
        rows = rows_for(reserve_lines(
            title="预约领金币", button="立即签到",
            desc="今日预约，明日领金币"))
        self.assertEqual(reserve_row_state(rows[0]), "unsupported")

    def test_signin_row_not_reserve(self):
        rows = rows_for(reserve_lines(
            title="新人签到领金币", button="去查看",
            desc="距1月23日签到结束还剩22天"), key="signin")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].key, "signin")


class ReservePageTest(unittest.TestCase):
    def test_reserve_page_detected(self):
        screen = make_screen(page_xml(("领钱进度", "立即预约领取", "直接领")),
                             PAGE_ACTIVITY)
        self.assertTrue(is_reserve_page(screen))
        match = ReserveModule().detect(screen)
        self.assertIsInstance(match, ModuleMatch)
        self.assertEqual(match.module, ModuleId.RESERVE)

    def test_bullet_activity_without_reserve_desc_is_not_page(self):
        screen = make_screen(page_xml(("规则", "看20秒视频")), PAGE_ACTIVITY)
        self.assertFalse(is_reserve_page(screen))
        self.assertIsNone(ReserveModule().detect(screen))

    def test_claim_button_desc_detects_page(self):
        screen = make_screen(page_xml(("领取金币",)), PAGE_ACTIVITY)
        self.assertTrue(is_reserve_page(screen))
        self.assertEqual(ReserveModule().detect(screen).module,
                         ModuleId.RESERVE)

    def test_panel_is_not_reserve_page(self):
        screen = make_screen(panel_xml())
        self.assertFalse(is_reserve_page(screen))

    def test_other_package_not_reserve_page(self):
        xml = page_xml(("领钱进度",))
        screen = Screen("com.other", PAGE_ACTIVITY, xml, parse_nodes(xml))
        self.assertFalse(is_reserve_page(screen))

    def test_page_state_reserve_ready(self):
        screen = make_screen(
            page_xml(("领钱进度", "立即预约领取", "直接领", "看视频10秒领")),
            PAGE_ACTIVITY)
        self.assertEqual(ReserveView(None, _ScreenNav(screen)).page_state(),
                         "reserve_ready")

    def test_page_state_claim_ready(self):
        screen = make_screen(
            page_xml(("领钱进度", "直接领", "看视频", "10", "秒", "领")),
            PAGE_ACTIVITY)
        self.assertEqual(ReserveView(None, _ScreenNav(screen)).page_state(),
                         "claim_ready")

    def test_page_state_claim_ready_by_claim_button_desc(self):
        # 2027-01-02 201 新领取页变体：只有「领取金币」主按钮 desc
        screen = make_screen(
            page_xml(("领钱进度", "领取金币")), PAGE_ACTIVITY)
        self.assertEqual(ReserveView(None, _ScreenNav(screen)).page_state(),
                         "claim_ready")

    def test_page_state_reserved_by_countdown(self):
        # 已预约态仍有「直接领 / 看视频」按钮 desc，必须优先判倒计时
        screen = make_screen(
            page_xml(("领钱进度", "直接领", "看视频", "10", "秒", "领"),
                     countdown="02:47:03"),
            PAGE_ACTIVITY)
        self.assertEqual(ReserveView(None, _ScreenNav(screen)).page_state(),
                         "reserved")

    def test_module_detected_with_popup_still_up(self):
        # 恭喜预约成功弹窗压着页面时，无障碍树里页面 desc 仍在
        screen = make_screen(
            page_xml(("领钱进度", "直接领", "看视频", "10", "秒", "领"),
                     countdown="02:51:12"),
            PAGE_ACTIVITY)
        self.assertEqual(ReserveModule().detect(screen).module,
                         ModuleId.RESERVE)


class _ScreenNav:
    def __init__(self, screen):
        self.screen = screen

    def snapshot(self):
        return self.screen


class FakeEngine:
    def __init__(self, lines):
        self.lines = lines if isinstance(lines, list) else list(lines)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return list(self.lines)


class PageDevice:
    """预约页假设备：只用于 ReserveView 的定位/点击测试。"""

    def __init__(self, xml="", activity=PAGE_ACTIVITY):
        self.xml = xml
        self.activity = activity
        self.taps = []
        self.clicks = []
        self.backs = 0

    def app_current(self):
        return config.APP_PACKAGE, self.activity

    def dump(self):
        return self.xml

    def screenshot(self):
        return Image.new("RGB", (1080, 2310))

    def tap(self, x, y):
        self.taps.append((x, y))

    def click_bounds(self, bounds):
        self.clicks.append(bounds)
        x1, y1, x2, y2 = bounds
        self.taps.append(((x1 + x2) // 2, (y1 + y2) // 2))

    def press_back(self):
        self.backs += 1


class ReserveViewTest(unittest.TestCase):
    def _view(self, descs=(), countdown="", lines=()):
        xml = page_xml(descs, countdown)
        device = PageDevice(xml)
        screen = make_screen(xml, PAGE_ACTIVITY)
        view = ReserveView(device, _ScreenNav(screen))
        if lines:
            view._engine = FakeEngine(lines)
            view._engine_loaded = True
        return view, device

    def test_tap_desc_clicks_center(self):
        view, device = self._view(("立即预约领取",))
        self.assertTrue(view.tap_confirm_reserve())
        self.assertEqual(device.taps, [(250, 1350)])

    def test_tap_confirm_falls_back_to_ocr(self):
        view, device = self._view(("领钱进度",),
                                  lines=[OcrLine("立即预约领取",
                                                 (387, 1359, 693, 1411))])
        self.assertTrue(view.tap_confirm_reserve())
        self.assertEqual(device.taps, [(540, 1385)])

    def test_tap_claim_direct_uses_desc(self):
        view, device = self._view(("直接领",))
        self.assertTrue(view.tap_claim_direct())
        self.assertEqual(device.taps, [(250, 1350)])

    def test_tap_claim_video_uses_ocr_line(self):
        view, device = self._view(
            ("看视频",), lines=[OcrLine("看视频10秒领 9424",
                                       (301, 1370, 786, 1416))])
        self.assertTrue(view.tap_claim_video())
        self.assertEqual(device.taps, [(543, 1393)])

    def test_tap_claim_video_falls_back_to_desc(self):
        view, device = self._view(("看视频",))
        self.assertTrue(view.tap_claim_video())
        self.assertEqual(device.taps, [(250, 1350)])

    def test_tap_claim_button_uses_desc(self):
        view, device = self._view(("领取金币",))
        self.assertTrue(view.tap_claim_button())
        self.assertEqual(device.taps, [(250, 1350)])

    def test_tap_claim_button_falls_back_to_ocr_exact(self):
        view, device = self._view(
            ("领钱进度",), lines=[OcrLine("领取金币",
                                         (438, 1359, 642, 1411))])
        self.assertTrue(view.tap_claim_button())
        self.assertEqual(device.taps, [(540, 1385)])

    def test_tap_claim_button_ignores_progress_text(self):
        # 「今日领取金币」是领钱进度文案，不是按钮，OCR 只认整行「领取金币」
        view, device = self._view(
            ("领钱进度",),
            lines=[OcrLine("今日领取金币", (736, 1998, 935, 2032))])
        self.assertFalse(view.tap_claim_button())
        self.assertEqual(device.taps, [])

    def test_tap_continue_reserve(self):
        view, device = self._view(("继续预约明日金币",))
        self.assertTrue(view.tap_continue_reserve())
        self.assertEqual(device.taps, [(250, 1350)])

    def test_dismiss_reserve_popup_taps_no_remind(self):
        view, device = self._view(
            (), lines=[OcrLine("恭喜预约成功", (407, 982, 674, 1022)),
                       OcrLine("不用提醒我也能来", (410, 1325, 672, 1356))])
        self.assertTrue(view.dismiss_reserve_popup())
        self.assertEqual(device.taps, [(541, 1340)])

    def test_dismiss_popup_absent_does_nothing(self):
        view, device = self._view(
            (), lines=[OcrLine("天天预约领金币", (179, 178, 902, 276))])
        self.assertFalse(view.dismiss_reserve_popup())
        self.assertEqual(device.taps, [])

    def test_wait_reserve_success_by_countdown_desc(self):
        view, _ = self._view(("直接领",), countdown="02:51:12")
        self.assertEqual(view.wait_reserve_success(timeout=0),
                         "countdown:02:51:12")

    def test_wait_reserve_success_by_ocr_popup(self):
        view, _ = self._view(
            (), lines=[OcrLine("恭喜预约成功", (407, 982, 674, 1022))])
        self.assertEqual(view.wait_reserve_success(timeout=0), "恭喜预约成功")

    def test_wait_reserve_success_timeout(self):
        view, _ = self._view((), lines=[OcrLine("规则", (955, 161, 1026, 201))])
        self.assertEqual(view.wait_reserve_success(timeout=0), "")

    def test_claim_success_from_desc(self):
        view, _ = self._view(("金币领取成功", "继续预约明日金币"))
        self.assertEqual(view.claim_success_text(), "金币领取成功")

    def test_claim_success_from_ocr(self):
        view, _ = self._view(
            (), lines=[OcrLine("金币领取成功", (263, 328, 818, 425))])
        self.assertEqual(view.claim_success_text(), "金币领取成功")

    def test_wait_claim_success_taps_reward_once(self):
        # 视频领取：先出现「领取奖励」按钮，点一次后出现成功弹窗
        xml = page_xml(())
        device = PageDevice(xml)
        screen = make_screen(xml, PAGE_ACTIVITY)
        view = ReserveView(device, _ScreenNav(screen))
        lines = [OcrLine("领取奖励", (458, 1304, 622, 1344))]
        view._engine = FakeEngine(lines)
        view._engine_loaded = True
        device.tap = lambda x, y: (device.taps.append((x, y)),
                                   lines.__setitem__(
                                       0, OcrLine("金币领取成功",
                                                  (263, 328, 818, 425))))
        self.assertEqual(view.wait_claim_success(timeout=2, tap_reward=True),
                         "金币领取成功")
        self.assertEqual(len(device.taps), 1)

    def test_wait_claim_success_without_tap_reward_does_not_tap(self):
        view, device = self._view(
            (), lines=[OcrLine("领取奖励", (458, 1304, 622, 1344))])
        self.assertEqual(view.wait_claim_success(timeout=0, tap_reward=False), "")
        self.assertEqual(device.taps, [])


# ---------- 任务流程假对象 ----------
class FakeEarnView:
    def __init__(self, lookups, visible=True, ensure_ok=True):
        self.lookups = list(lookups)
        self.visible = visible
        self.ensure_ok = ensure_ok
        self.clicked = []
        self.ensured = 0
        self.scrolled_top = 0

    def is_visible(self, screen=None):
        return self.visible

    def ensure(self, timeout=None, restarts=None):
        self.ensured += 1
        return self.ensure_ok

    def scroll_to_top(self, times=None):
        self.scrolled_top += 1
        return True

    def locate_row(self, task_key, state_fn, max_swipes=None, interval=None):
        if len(self.lookups) > 1:
            return self.lookups.pop(0)
        return self.lookups[0]

    def click_row(self, row):
        self.clicked.append(row)

    def find_row(self, task_key, screen=None):
        if not self.lookups:
            return None
        return self.lookups[0].row


class FakeReservePage:
    def __init__(self, state="reserve_ready",
                 reserve_success="countdown:02:51:12",
                 claim_success="金币领取成功", page_opened=True,
                 confirm_ok=True, continue_ok=True, video_ok=True,
                 direct_ok=True, button_ok=False, accept_ok=False,
                 visible=True):
        self.state = state
        self.reserve_success = reserve_success
        self.claim_success = claim_success
        self.page_opened = page_opened
        self.confirm_ok = confirm_ok
        self.continue_ok = continue_ok
        self.video_ok = video_ok
        self.direct_ok = direct_ok
        self.button_ok = button_ok
        self.accept_ok = accept_ok
        self.visible = visible
        self.calls = []
        self.claim_timeout = None
        self.claim_tap_reward = None

    def wait_page(self, timeout=None):
        self.calls.append("wait_page")
        return self.page_opened

    def page_state(self, screen=None):
        self.calls.append("page_state")
        return self.state

    def tap_confirm_reserve(self, screen=None):
        self.calls.append("tap_confirm_reserve")
        return self.confirm_ok

    def wait_reserve_success(self, timeout=None, progress=None):
        self.calls.append("wait_reserve_success")
        value = self.reserve_success
        if isinstance(value, list):
            value = value.pop(0) if len(value) > 1 else value[0]
        return value

    def dismiss_reserve_popup(self, timeout=None):
        self.calls.append("dismiss_reserve_popup")
        return True

    def tap_claim_video(self, screen=None):
        self.calls.append("tap_claim_video")
        return self.video_ok

    def tap_claim_direct(self, screen=None):
        self.calls.append("tap_claim_direct")
        return self.direct_ok

    def tap_claim_button(self, screen=None):
        self.calls.append("tap_claim_button")
        return self.button_ok

    def wait_claim_success(self, timeout=None, tap_reward=False, progress=None):
        self.calls.append("wait_claim_success")
        self.claim_timeout = timeout
        self.claim_tap_reward = tap_reward
        if self.claim_success and self.state == "claim_ready":
            # 领奖成功后页面回到未预约态（明日预约入口「立即预约领取」）
            self.state = "reserve_ready"
        return self.claim_success

    def tap_continue_reserve(self, screen=None):
        self.calls.append("tap_continue_reserve")
        return self.continue_ok

    def tap_desc(self, label, screen=None):
        self.calls.append(f"tap_desc:{label}")
        if label == config.CLAIM_ACCEPT_TEXT:
            return self.accept_ok
        return False

    def is_visible(self, screen=None):
        return self.visible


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


class FakeNav:
    def __init__(self, earn_view, reserve_view=None, screen=None):
        self.views = {ModuleId.EARN: earn_view,
                      ModuleId.RESERVE: reserve_view}
        self.screen = screen or make_screen(panel_xml())
        self.ensured = 0

    def view(self, module_id):
        return self.views.get(module_id)

    def snapshot(self):
        return self.screen

    def ensure(self, target=None, timeout=None, restarts=None):
        self.ensured += 1
        return True

    def identify_screen(self, screen):
        return ModuleMatch(ModuleId.EARN)


class FakeCtx:
    def __init__(self, earn_view, reserve_view=None, screen=None):
        self.device = FakeDevice()
        self.nav = FakeNav(earn_view, reserve_view, screen)
        self.app = DOUYIN
        self.center = None
        self.progress_labels = []

    def progress(self, label=""):
        self.progress_labels.append(label)


class ReserveTaskTest(unittest.TestCase):
    def _ctx(self, lookups, page=None, **page_kwargs):
        earn_view = FakeEarnView(lookups)
        if page is None:
            page = FakeReservePage(**page_kwargs)
        ctx = FakeCtx(earn_view, page)
        return ctx, earn_view, page

    def test_reserve_pending_success(self):
        ctx, earn_view, page = self._ctx([
            row_lookup("pending_reserve"),
            row_lookup("reserved", title="明日0点领金币", button="已预约",
                       desc="已预约，02:49:55后可领取"),
        ])
        result = ReserveTask().run(ctx)
        self.assertIsInstance(result, TaskResult)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["state"], "reserved")
        self.assertEqual(result.evidence["verify_state"], "reserved")
        self.assertIn("countdown", result.evidence["popup"])
        # 点击目标是面板行的右侧「去预约」按钮
        self.assertEqual(len(earn_view.clicked), 1)
        self.assertEqual(earn_view.clicked[0].button_bounds,
                         (867, 1282, 988, 1324))
        self.assertIn("tap_confirm_reserve", page.calls)
        self.assertIn("dismiss_reserve_popup", page.calls)

    def test_reserve_confirm_unconfirmed_is_final_failure(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_reserve")], reserve_success="")
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")
        self.assertEqual(len(earn_view.clicked), 1)
        self.assertEqual(page.calls.count("tap_confirm_reserve"), 2)

    def test_reserve_confirm_missing_is_blocked_without_click(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_reserve")], confirm_ok=False)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "confirm_button_missing")
        self.assertEqual(len(earn_view.clicked), 1)

    def test_reserve_page_not_opened_is_blocked(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_reserve")], page_opened=False)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "page_not_opened")

    def test_reserve_retry_tap_once_when_first_unconfirmed(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_reserve"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:49:55后可领取")],
            reserve_success=["", "countdown:02:51:12"])
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(page.calls.count("tap_confirm_reserve"), 2)

    def test_reserved_row_is_already_done(self):
        ctx, earn_view, page = self._ctx([
            row_lookup("reserved", title="明日0点领金币", button="已预约",
                       desc="已预约，02:49:55后可领取"),
        ])
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.already_done")
        self.assertEqual(earn_view.clicked, [])
        self.assertEqual(page.calls, [])

    def test_claim_video_success_and_continue_reserve(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:48:01后可领取")],
            state="claim_ready", claim_success="金币领取成功")
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["state"], "claimed_reserved")
        self.assertEqual(result.evidence["claim_mode"], "video")
        self.assertEqual(result.evidence["claimed"], "金币领取成功")
        self.assertIn("tap_claim_video", page.calls)
        self.assertNotIn("tap_claim_direct", page.calls)
        self.assertTrue(page.claim_tap_reward)
        self.assertEqual(page.claim_timeout, config.RESERVE_VIDEO_TIMEOUT)
        self.assertIn("tap_continue_reserve", page.calls)
        self.assertIn("dismiss_reserve_popup", page.calls)

    def test_claim_direct_mode(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:48:01后可领取")],
            state="claim_ready", claim_success="金币领取成功")
        task = ReserveTask(claim_mode="direct")
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["claim_mode"], "direct")
        self.assertIn("tap_claim_direct", page.calls)
        self.assertNotIn("tap_claim_video", page.calls)
        self.assertFalse(page.claim_tap_reward)

    def test_claim_video_missing_falls_back_to_direct(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:48:01后可领取")],
            state="claim_ready", video_ok=False)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["claim_mode"], "direct")
        self.assertIn("tap_claim_direct", page.calls)

    def test_claim_new_variant_single_button(self):
        # 2027-01-02 201 新领取页变体：无「看视频10秒领 / 直接领」，只有「领取金币」
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:48:01后可领取")],
            state="claim_ready", claim_success="金币领取成功",
            video_ok=False, direct_ok=False, button_ok=True)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["state"], "claimed_reserved")
        self.assertEqual(result.evidence["claim_mode"], "video")
        self.assertEqual(result.evidence["claim_action"], "领取金币")
        self.assertIn("tap_claim_button", page.calls)
        self.assertNotIn("tap_claim_direct", page.calls)
        self.assertTrue(page.claim_tap_reward)
        self.assertEqual(page.claim_timeout, config.RESERVE_VIDEO_TIMEOUT)

    def test_claim_direct_mode_falls_back_to_single_button(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:48:01后可领取")],
            state="claim_ready", claim_success="金币领取成功",
            direct_ok=False, button_ok=True)
        task = ReserveTask(claim_mode="direct")
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["claim_mode"], "direct")
        self.assertEqual(result.evidence["claim_action"], "领取金币")
        self.assertNotIn("tap_claim_video", page.calls)
        self.assertIn("tap_claim_direct", page.calls)
        self.assertIn("tap_claim_button", page.calls)

    def test_claim_video_preferred_over_single_button(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:48:01后可领取")],
            state="claim_ready", video_ok=True, button_ok=True)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.evidence["claim_action"], "看视频10秒领")
        self.assertNotIn("tap_claim_button", page.calls)

    def test_claim_all_buttons_missing_is_blocked(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取")],
            state="claim_ready", video_ok=False, direct_ok=False,
            button_ok=False)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "claim_button_missing")
        self.assertNotIn("wait_claim_success", page.calls)

    def test_claim_unconfirmed_is_final_failure(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取")],
            state="claim_ready", claim_success="")
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.side_effect_unconfirmed")
        self.assertEqual(len(earn_view.clicked), 1)
        self.assertNotIn("tap_continue_reserve", page.calls)

    def test_claim_without_continue_reserve_falls_back_to_reserve_flow(self):
        # 领奖弹窗没有「继续预约明日金币」：回面板看到「去预约」→ 补约
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("pending_reserve"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:49:55后可领取")],
            state="claim_ready", continue_ok=False,
            reserve_success="countdown:02:51:12")
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["state"], "reserved")
        self.assertEqual(result.evidence["claimed"], "金币领取成功")
        self.assertEqual(len(earn_view.clicked), 2)
        self.assertIn("tap_confirm_reserve", page.calls)

    def test_claim_without_continue_reserve_already_reserved(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:49:55后可领取")],
            state="claim_ready", continue_ok=False)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.DONE)
        self.assertEqual(result.code, "done.completed")
        self.assertEqual(result.evidence["state"], "claimed_reserved")

    def test_claim_reserve_unconfirmed_is_blocked(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取"),
             row_lookup("unknown", row=reserve_row(
                 title="领金币", button="", desc="已预约，24点前可领取"))],
            state="claim_ready", reserve_success="")
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "claimed_not_reserved")

    def test_claim_page_unready_is_blocked(self):
        ctx, earn_view, page = self._ctx(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取")],
            state="unknown")
        result = ReserveTask(enter_timeout=0).run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "claim_page_unready")

    def test_entry_missing_raises_unavailable(self):
        ctx, _, _ = self._ctx([RowLookup("not_found", pages=5,
                                         reached_bottom=True)])
        with self.assertRaises(TaskUnavailableError) as cm:
            ReserveTask().run(ctx)
        self.assertEqual(cm.exception.code, "unavailable.entry_missing")
        self.assertIn("pages", cm.exception.evidence)

    def test_missing_ocr_is_env_failure(self):
        ctx, _, _ = self._ctx([RowLookup("no_ocr", pages=1)])
        with self.assertRaises(TaskFailedError) as cm:
            ReserveTask().run(ctx)
        self.assertEqual(cm.exception.code, "failed.env")

    def test_unknown_row_is_blocked(self):
        ctx, earn_view, _ = self._ctx([
            row_lookup("unknown", row=reserve_row(button="", desc=""))])
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(earn_view.clicked, [])

    def test_unsupported_button_fails_without_click(self):
        ctx, earn_view, _ = self._ctx([
            row_lookup("unsupported", row=reserve_row(button="立即签到"))])
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertEqual(result.code, "failed.unsupported")
        self.assertEqual(earn_view.clicked, [])

    def test_left_panel_is_blocked(self):
        ctx, _, _ = self._ctx([RowLookup("left", pages=1)])
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)

    def test_no_view_is_blocked(self):
        ctx = FakeCtx(None, None)
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_view")

    def test_no_page_view_is_blocked(self):
        ctx, earn_view, _ = self._ctx([row_lookup("pending_reserve")])
        ctx.nav.views[ModuleId.RESERVE] = None
        result = ReserveTask().run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "no_page_view")

    def test_start_returns_false_when_panel_not_opened(self):
        earn_view = FakeEarnView([row_lookup("pending_reserve")],
                                 visible=False, ensure_ok=False)
        ctx = FakeCtx(earn_view, FakeReservePage())
        task = ReserveTask()
        self.assertFalse(task.start(ctx))
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.BLOCKED)
        self.assertEqual(result.evidence["state"], "open_failed")

    def test_is_done_reads_current_panel(self):
        task = ReserveTask()
        self.assertTrue(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("reserved", title="明日0点领金币", button="已预约",
                        desc="已预约，02:49:55后可领取")]))))
        self.assertFalse(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("pending_reserve")]))))
        self.assertFalse(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("pending_claim", title="领金币", button="去领取",
                        desc="已预约，24点前可领取")]))))
        self.assertIsNone(task.is_done(FakeCtx(FakeEarnView(
            [row_lookup("unknown", row=reserve_row(button="", desc=""))]))))

    def test_can_start_requires_foreground_app(self):
        task = ReserveTask()
        self.assertTrue(task.can_start(FakeCtx(FakeEarnView([]))))
        ctx = FakeCtx(FakeEarnView([]))
        ctx.nav.screen = Screen("com.other", config.HOME_ACTIVITY, "", ())
        self.assertFalse(task.can_start(ctx))

    def test_finish_returns_to_panel_first_screen(self):
        ctx, earn_view, page = self._ctx([
            row_lookup("reserved", title="明日0点领金币", button="已预约",
                       desc="已预约，02:49:55后可领取")])
        ReserveTask().finish(ctx)
        self.assertEqual(ctx.nav.ensured, 1)
        self.assertGreaterEqual(earn_view.scrolled_top, 1)
        self.assertIn("dismiss_reserve_popup", page.calls)

    def test_start_returns_to_panel_first_screen(self):
        ctx, earn_view, _ = self._ctx([row_lookup("pending_reserve")])
        self.assertTrue(ReserveTask().start(ctx))
        self.assertEqual(earn_view.ensured, 1)

    def test_invalid_params_rejected(self):
        with self.assertRaises(ValueError):
            ReserveTask(enter_timeout=-1)
        with self.assertRaises(ValueError):
            ReserveTask(scan_swipes=-1)
        with self.assertRaises(ValueError):
            ReserveTask(claim_mode="magic")
        with self.assertRaises(ValueError):
            ReserveTask(video_timeout=-1)


class ReserveDeclarationTest(unittest.TestCase):
    def test_profile_wires_task(self):
        spec = DOUYIN.task_spec("reserve")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.label, "预约领金币")
        self.assertEqual(spec.resume_policy, "checkpoint")
        self.assertEqual(spec.max_recoveries, 0)
        self.assertIn("reserve", DOUYIN.task_declarations)
        self.assertEqual(spec.param_names(),
                         DOUYIN.task_declarations["reserve"].param_names)

    def test_cli_params_mapped(self):
        from coinpilot.apps.douyin.cli import TASK_PARAM_CLI

        self.assertEqual(set(TASK_PARAM_CLI), set(DOUYIN.tasks))
        self.assertEqual(set(TASK_PARAM_CLI["reserve"]),
                         set(DOUYIN.tasks["reserve"].param_names()) - {
                             "scroll_interval"})

    def test_aliases_resolve(self):
        from coinpilot.tasks.registry import resolve_task_key

        self.assertEqual(resolve_task_key("领金币", DOUYIN.tasks), "reserve")
        self.assertEqual(resolve_task_key("预约领金币", DOUYIN.tasks),
                         "reserve")
        self.assertEqual(resolve_task_key("天天预约领金币", DOUYIN.tasks),
                         "reserve")


if __name__ == "__main__":
    unittest.main()
