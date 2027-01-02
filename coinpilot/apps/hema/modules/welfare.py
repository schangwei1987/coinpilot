# -*- coding: utf-8 -*-
"""河马剧场福利中心（``WelfareActivity``）页面模块与操作门面。

福利中心的「日常任务」列表里，第一行通常是「今日签到」：

    今日签到 3888          [去签到]
    已连签4/7天

点击「去签到」会弹出一个原生浮层「连续签到得金币」，底部按钮文案为
``立即签到 +3888金币``。点击后当天签到完成，浮层变为「明日签到可领」，
按钮变成「看小视频最高再领N金币」，同时 ``日常任务`` 里的「今日签到」
整行消失。

签到状态判定（``signin_state``）：

- 找到「去签到」按钮                → ``pending``；
- 没按钮但「今日签到」行还在          → ``done``（按钮已变成明日再来）；
- 行和按钮都没有，但能看到「日常任务」→ ``done``（整行已移除）；
- 以上都没有（页面还在渲染）          → ``unknown``。

浮层不在 ``resource-id`` 之外另有标记，但它的标题/按钮文案会进入无障碍树，
关闭 X 是右上角一个无文案的可点击 ``Image``，因此按「右上方 + 近方形 +
无 text/desc/rid」定位。
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from .. import spec as config
from ..rids import find_rid
from ..task_matching import normalize_match_text, task_title_rule
from .... import timing
from ....screen import Bounds, Node, Screen, parse_nodes
from ....modules.base import BaseModule, ModuleMatch
from ....tasks.entry import TaskEntry
from .ids import ModuleId
from .welfare_locator import (
    OcrLine, TaskQuery, WelfareScanReport, WelfareTaskLocator,
    WelfareTaskRow, default_ocr_engine, is_h5_ready, rows_from_nodes,
    rows_from_ocr_lines,
)

log = logging.getLogger(__name__)


# ---------- 页面/活动判断 ----------
def in_welfare_activity(activity: str) -> bool:
    """旧版福利中心及其 H5 页面（看剧任务的领取也走 WebActivity）。"""
    activity = activity or ""
    return (config.WELFARE_ACTIVITY in activity
            or config.WEB_ACTIVITY in activity)


def _has_visible_text(screen: Screen, *hints: str) -> bool:
    """当前屏是否有可见节点包含任一文案（忽略 bounds 为 0 的隐藏节点）。"""
    for node in getattr(screen, "nodes", ()) or ():
        if not node.text or not node.bounds or node.area <= 0:
            continue
        if any(hint and hint in node.text for hint in hints):
            return True
    return False


def is_main_activity_welfare(screen: Screen) -> bool:
    """3.17+ 福利中心内嵌在 MainActivity 的底部「赚钱」tab 里。

    页面仍显示「福利中心 / 日常任务」文案，但 Activity 不再切换为
    ``WelfareActivity``；用 MainActivity + 可见页面文案识别。
    """
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if config.HOME_ACTIVITY not in (screen.activity or ""):
        return False
    return _has_visible_text(screen, *config.WELFARE_CENTER_HINTS)


def _capture_screen(device) -> Screen | None:
    """从设备抓一份快照；测试桩/无 dump 能力的 device 返回 None。"""
    dump = getattr(device, "dump", None)
    if not callable(dump):
        return None
    try:
        pkg, activity = device.app_current()
        xml = dump()
    except Exception:
        return None
    if not xml:
        return None
    return Screen(pkg, activity, xml, parse_nodes(xml))


def in_welfare_device(device, screen: Screen | None = None) -> bool:
    """设备当前是否停在福利中心（旧版 Activity 或新版 MainActivity tab）。"""
    _, activity = device.app_current()
    if in_welfare_activity(activity):
        return True
    if config.HOME_ACTIVITY not in (activity or ""):
        return False
    if screen is None:
        screen = _capture_screen(device)
    return screen is not None and is_main_activity_welfare(screen)


def in_welfare(ctx) -> bool:
    return in_welfare_device(ctx.device)


def in_welfare_center_screen(screen: Screen) -> bool:
    """严格判断是否停在福利中心本体（日常任务列表所在页面）。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if config.WELFARE_ACTIVITY in (screen.activity or ""):
        return True
    return is_main_activity_welfare(screen)


def in_welfare_screen(screen: Screen) -> bool:
    return (screen is not None
            and screen.pkg == config.APP_PACKAGE
            and (in_welfare_activity(screen.activity)
                 or in_welfare_center_screen(screen)))


# ---------- 进入/退出 ----------
def _cta_band(bounds: Bounds) -> Bounds | None:
    """金币控件容器底部的「领N金币」文案条（避开环形进度和关闭 X）。"""
    if not bounds or len(bounds) != 4:
        return None
    x1, y1, x2, y2 = (int(v) for v in bounds)
    width, height = x2 - x1, y2 - y1
    if width <= 0 or height <= 0:
        return None
    margin = int(width * config.WELFARE_CTA_BAND_X_MARGIN_RATIO)
    top_ratio, bottom_ratio = config.WELFARE_CTA_BAND_Y_RATIO
    return (x1 + margin, y1 + int(height * top_ratio),
            x2 - margin, y1 + int(height * bottom_ratio))


def entry_targets(screen: Screen, ring=None) -> list[tuple[str, Bounds]]:
    """按可靠性排序的「进入福利中心」点击目标。

    2027-01-02 真机实测：容器 ``cl_welfare`` 自身不可点，中心落在环形进度
    和「再看 00:41」倒计时上，右上角还有绝不能点的关闭 X。文案节点缺失时
    202 历史 18 次点击容器有 11 次进不去；201 上同样是文案缺失后只点容器
    底部文案条 4 次全部没反应，而点环形进度 4 次全部进入。因此顺序是
    文案 → 环 → 文案条 → 底部赚钱 tab。
    """
    targets: list[tuple[str, Bounds]] = []

    def _add(label: str, bounds) -> None:
        if not bounds or len(bounds) != 4:
            return
        x1, y1, x2, y2 = (int(v) for v in bounds)
        if x2 <= x1 or y2 <= y1:
            return
        value = (x1, y1, x2, y2)
        if any(value == existing for _, existing in targets):
            return
        targets.append((label, value))

    _add("金币控件文案", getattr(
        find_rid(screen, config.WELFARE_TEXT_RID), "bounds", None))
    for rid in (config.WELFARE_RING_RID, config.WELFARE_BKG_RID):
        _add("金币控件环", getattr(find_rid(screen, rid), "bounds", None))
    if ring is not None:
        widget = ring.find(screen)
        _add("金币控件环", getattr(widget, "bounds", None))
    _add("金币控件文案条", _cta_band(getattr(
        find_rid(screen, config.WELFARE_CONTAINER_RID), "bounds", None)))
    _add("底部福利 tab", welfare_tab_bounds(screen))
    return targets


def entry_bounds(screen: Screen, ring=None):
    """看剧页上打开福利中心的入口（优先文案，其次环/文案条/底部 tab）。"""
    targets = entry_targets(screen, ring)
    return targets[0][1] if targets else None


WELFARE_BOTTOM_TAB_RID = "com.dz.hmjc:id/lv_welfare_bottom"


def welfare_tab_bounds(screen: Screen):
    """新版本首页底部「福利」tab 图标节点的 bounds（进入福利中心的入口）。"""
    node = find_rid(screen, WELFARE_BOTTOM_TAB_RID)
    if node is None or not node.bounds:
        return None
    x1, y1, x2, y2 = node.bounds
    if x2 <= x1 or y2 <= y1:
        return None
    return node.bounds


HOME_TAB_TEXT = "首页"


def _is_bottom_tab_text_rid(rid: str) -> bool:
    if not rid:
        return False
    return (rid == config.BOTTOM_TAB_RID
            or rid.endswith(":id/" + config.BOTTOM_TAB_RID.rsplit("/", 1)[-1]))


def bottom_tab_bounds(screen: Screen, label: str):
    """底部文本 tab（首页/剧场/商城/我的）的可点击容器 bounds。

    新版底栏的文字节点 ``textView_only`` 有正常 bounds，真正响应点击的是
    包含它的 LinearLayout；取包含文字中心的最小可点击节点。
    adb dump 回退时文字节点 bounds 可能为 0，此时退回「底栏最左侧可点击
    容器」（即首页 tab）。
    """
    if screen is None or not label:
        return None
    nodes = getattr(screen, "nodes", ()) or ()
    for node in nodes:
        if (node.text.strip() == label
                and _is_bottom_tab_text_rid(node.rid)
                and node.bounds and node.area > 0):
            cx = (node.bounds[0] + node.bounds[2]) / 2.0
            cy = (node.bounds[1] + node.bounds[3]) / 2.0
            containers = [
                n for n in nodes
                if n.clickable and n.bounds and n.area > 0
                and n.bounds[0] <= cx <= n.bounds[2]
                and n.bounds[1] <= cy <= n.bounds[3]
            ]
            if containers:
                return min(containers, key=lambda n: n.area).bounds
            break
    return _bottom_left_tab_bounds(screen)


def _bottom_left_tab_bounds(screen: Screen):
    """兜底：底栏最左侧的可点击 tab 容器（首页）。"""
    nodes = [n for n in (getattr(screen, "nodes", ()) or ())
             if n.bounds and n.area > 0]
    if not nodes:
        return None
    max_x = max(n.bounds[2] for n in nodes)
    max_y = max(n.bounds[3] for n in nodes)
    if max_x <= 0 or max_y <= 0:
        return None
    candidates = [
        n for n in nodes
        if n.clickable
        and n.bounds[1] >= max_y * 0.85
        and (n.bounds[2] - n.bounds[0]) <= max_x * 0.5
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda n: (n.bounds[0], n.area)).bounds


def home_tab_bounds(screen: Screen):
    return bottom_tab_bounds(screen, HOME_TAB_TEXT)


def wait_welfare(device, timeout: float = None) -> bool:
    """等待进入福利中心（旧版切换 Activity；新版切到 MainActivity 赚钱 tab）。"""
    return bool(timing.wait_until(
        lambda: in_welfare_device(device),
        config.WELFARE_ENTER_WAIT if timeout is None else timeout,
        interval=0.5, desc="等待福利中心"))


def _in_drama_activity(activity: str) -> bool:
    activity = activity or ""
    return (config.HOME_ACTIVITY in activity
            or config.PLAYER_ACTIVITY in activity)


def _leave_ad_if_needed(device) -> None:
    """点击入口把界面带到广告或其它应用时，先按返回回到河马看剧页。

    201 实测：点金币控件偶发会被广告 SDK 接管（百度激励视频
    ``com.baidu.mobads.sdk.api.AppActivity`` 等），界面不在看剧页时
    不能继续往同一个屏幕上点下一个候选。
    """
    try:
        pkg, activity = device.app_current()
    except Exception:
        return
    if pkg == config.APP_PACKAGE and _in_drama_activity(activity):
        return
    log.info("点击入口后离开看剧页（%s），按返回恢复", activity or pkg)
    try:
        device.press_back()
        timing.wait_until(
            lambda: (device.app_current()[0] == config.APP_PACKAGE
                     and _in_drama_activity(device.app_current()[1])),
            config.WELFARE_ENTER_RECOVER_WAIT, interval=0.5,
            desc="从广告返回看剧页")
    except Exception as e:
        log.debug("从广告返回失败（忽略）: %s", e)


def enter_welfare_device(device, nav=None, ring=None, timeout: float = None,
                         screen: Screen = None) -> bool:
    """基于 device/nav 的进入福利中心辅助（供模块与页面门面共用）。

    按 ``entry_targets`` 的顺序逐个尝试：文案节点/环在 dump 里读得到的
    时候命中第一个就进；201 上文案缺失后只点文案条完全没反应，必须换环
    再试，否则会一直卡在同一个死目标上重试到导航超时。
    """
    if in_welfare_device(device):
        return True
    if screen is None:
        screen = nav.snapshot() if nav is not None else Screen.capture(device)
    targets = entry_targets(screen, ring)
    if not targets:
        log.warning("未找到金币控件/福利 tab，无法进入福利中心")
        return False
    for index, (label, bounds) in enumerate(targets):
        log.info("点击%s进入福利中心 @ %s", label, bounds)
        device.click_bounds(bounds)
        if index == 0:
            wait = timeout
        elif timeout is None:
            wait = config.WELFARE_ENTER_RETRY_WAIT
        else:
            wait = min(timeout, config.WELFARE_ENTER_RETRY_WAIT)
        if wait_welfare(device, wait):
            return True
        _leave_ad_if_needed(device)
    log.warning("%d 个候选入口点击后仍未进入福利中心", len(targets))
    return False


def enter_welfare(ctx, ring=None, timeout: float = None) -> bool:
    """从看剧页点击金币控件进入福利中心；已在福利中心直接返回 True。"""
    if in_welfare(ctx):
        return True
    screen = ctx.nav.snapshot()
    return enter_welfare_device(ctx.device, ctx.nav, ring, timeout,
                                screen=screen)


def h5_ready(screen: Screen) -> bool:
    """福利中心 H5 日常任务文本是否已进入无障碍树。

    旧 Android 上 WebView 默认不暴露 H5 DOM，dump 里只有 WebView 外壳和
    标题；看到日常任务/看剧领金币/今日签到任一文案才说明页面已可识别。
    """
    return is_h5_ready(screen)


# ---------- 统一定位（方案 A） ----------
# 入口身份只从 spec.TASK_TITLE_RULES 取；按钮文案仅作动作/状态约束。
SIGNIN_TASK_KEY = "daily-signin"
DRAMA_REWARD_KEY = "watch-drama-reward"
SPLIT_COIN_TASK_KEY = "split-coin"
SURPRISE_SIGNIN_TASK_KEY = "surprise-signin"
FLIP_CARD_TASK_KEY = config.FLIP_CARD_TASK_KEY
DAILY_CASH_TASK_KEY = config.DAILY_CASH_TASK_KEY
TASK_DISPLAY_NAMES = {
    SIGNIN_TASK_KEY: config.SIGNIN_ROW_TEXT,
    DRAMA_REWARD_KEY: config.WELFARE_DRAMA_ROW_TEXT,
    SPLIT_COIN_TASK_KEY: config.SPLIT_COIN_ROW_TEXT,
    SURPRISE_SIGNIN_TASK_KEY: config.SURPRISE_SIGNIN_ROW_TEXT,
    FLIP_CARD_TASK_KEY: config.FLIP_CARD_ROW_TEXT,
    DAILY_CASH_TASK_KEY: config.DAILY_CASH_ROW_TEXT,
}


def task_query(task_key: str, *, require_button: bool = True) -> TaskQuery:
    """按声明式标题规则构造入口查询。"""
    return TaskQuery.from_rule(task_title_rule(task_key), key=task_key,
                               require_button=require_button)


SIGNIN_QUERY = task_query(SIGNIN_TASK_KEY)
SIGNIN_ROW_QUERY = TaskQuery.from_rule(
    task_title_rule(SIGNIN_TASK_KEY), key="daily-signin-row",
    require_button=False)
DRAMA_CLAIM_QUERY = task_query(DRAMA_REWARD_KEY)
SPLIT_COIN_QUERY = task_query(SPLIT_COIN_TASK_KEY)
SPLIT_COIN_ROW_QUERY = TaskQuery.from_rule(
    task_title_rule(SPLIT_COIN_TASK_KEY), key="split-coin-row",
    require_button=False)
SURPRISE_SIGNIN_QUERY = task_query(SURPRISE_SIGNIN_TASK_KEY)
SURPRISE_SIGNIN_ROW_QUERY = TaskQuery.from_rule(
    task_title_rule(SURPRISE_SIGNIN_TASK_KEY), key="surprise-signin-row",
    require_button=False)
FLIP_CARD_QUERY = task_query(FLIP_CARD_TASK_KEY)
FLIP_CARD_ROW_QUERY = TaskQuery.from_rule(
    task_title_rule(FLIP_CARD_TASK_KEY), key="flip-card-row",
    require_button=False)
DAILY_CASH_QUERY = task_query(DAILY_CASH_TASK_KEY)
DAILY_CASH_ROW_QUERY = TaskQuery.from_rule(
    task_title_rule(DAILY_CASH_TASK_KEY), key="daily-cash-row",
    require_button=False)


@dataclass(frozen=True)
class EntryLookup:
    """按任务键查找入口的结构化结果。

    state：
    - ``found``       命中唯一入口（entry/row 带 source 与 row_bounds）；
    - ``not_found``   扫描到底且所有屏可读，确认入口不存在；
    - ``unconfirmed`` 扫描未到底 / 存在不可读屏 / 同屏多行歧义；
    - ``done``        扫描中看到任务已完成/冷却态文案（如翻卡「距下次翻卡」）；
    - ``left``        定位过程中离开福利中心。
    """

    state: str
    entry: TaskEntry | None = None
    row: WelfareTaskRow | None = None
    report: WelfareScanReport | None = None

    @property
    def found(self) -> bool:
        return self.state == "found" and self.entry is not None

    def evidence(self) -> dict:
        data = {"state": self.state}
        if self.row is not None:
            data.update({
                "title": self.row.title,
                "description": self.row.description,
                "button": self.row.button_text,
                "source": self.row.source,
            })
            if self.row.row_bounds is not None:
                data["row_bounds"] = list(self.row.row_bounds)
        report = self.report
        if report is not None:
            data.update({
                "pages": report.pages,
                "readable_pages": report.readable_pages,
                "unreadable_pages": report.unreadable_pages,
                "reached_bottom": report.reached_bottom,
                "stuck": report.stuck,
                "dom_present": report.dom_present,
            })
            if report.done_hint:
                data["done_hint"] = report.done_hint
        return data


def _row_to_entry(row: WelfareTaskRow, task_key: str,
                  display_name: str = "") -> TaskEntry:
    return row.to_task_entry(
        task_key=task_key,
        display_name=display_name or TASK_DISPLAY_NAMES.get(task_key, ""),
    )


def find_task_rows_matching(screen: Screen, query: TaskQuery,
                            locator: WelfareTaskLocator = None,
                            allow_ocr: bool = True) -> list[WelfareTaskRow]:
    return [row for row in find_task_rows(
        screen, locator=locator, allow_ocr=allow_ocr, query=query)
        if query.matches(row)]


def find_task_rows(screen: Screen, locator: WelfareTaskLocator = None,
                   allow_ocr: bool = True,
                   query: TaskQuery = None) -> list[WelfareTaskRow]:
    """按统一定位器解析当前屏可见任务行（无障碍优先，缺失时 OCR 兜底）。"""
    if locator is not None:
        return locator.visible_rows(screen, allow_ocr=allow_ocr,
                                    query=query)
    rows = rows_from_nodes(screen.nodes, query=query)
    if rows or not allow_ocr:
        return rows
    if query is not None and rows_from_nodes(screen.nodes):
        return []
    engine = default_ocr_engine()
    if engine is None:
        return []
    image = getattr(screen, "image", None)
    if image is None:
        return []
    try:
        lines = engine.recognize(image)
    except Exception as e:
        log.warning("OCR 识别福利中心任务失败（忽略）: %s", e)
        return []
    return rows_from_ocr_lines(lines, query=query)


def find_task_row(screen: Screen, query: TaskQuery,
                  locator: WelfareTaskLocator = None,
                  allow_ocr: bool = True) -> WelfareTaskRow | None:
    rows = find_task_rows_matching(screen, query, locator=locator,
                                   allow_ocr=allow_ocr)
    if len(rows) > 1:
        log.warning("「%s」命中 %d 行，拒绝选择入口: %s",
                    query.key, len(rows), [row.title for row in rows])
        return None
    return rows[0].with_key(query.key) if rows else None


def find_task_entry(screen: Screen, task_key: str, *,
                    locator: WelfareTaskLocator = None,
                    allow_ocr: bool = True) -> TaskEntry | None:
    """只读：当前屏按任务键查找入口（不滚动、不清弹窗）。"""
    query = task_query(task_key, require_button=False)
    row = find_task_row(screen, query, locator=locator, allow_ocr=allow_ocr)
    if row is None:
        return None
    return _row_to_entry(row, task_key)


def locate_task_entry(view, task_key: str, *,
                      locator: WelfareTaskLocator | None = None,
                      max_scrolls: int | None = None,
                      settle: float | None = None,
                      allow_ocr: bool = True,
                      ensure_top: bool = True,
                      display_name: str = "",
                      done_hints: tuple[str, ...] = ()) -> EntryLookup:
    """严格查找任务入口：wait_ready → 当前屏 → 回顶 → 小步扫描 → OCR 兜底。

    保留河马 H5 渲染等待、OCR 兜底与扫描报告；导航/页面离开返回 ``left``，
    由调用方按瞬态处理，不伪装成已完成。
    """
    query = task_query(task_key, require_button=False)
    if locator is None:
        locator = (view.locator() if hasattr(view, "locator")
                   else WelfareTaskLocator(getattr(view, "device", None),
                                           view=view))
    screen = view.snapshot()
    if in_welfare_center_screen(screen):
        screen = locator.wait_ready(
            timeout=config.WELFARE_CONTENT_WAIT,
            poll=config.WELFARE_CONTENT_POLL, screen=screen)
    if not in_welfare_center_screen(screen):
        log.warning("已离开福利中心，停止定位任务入口（%s）", task_key)
        return EntryLookup("left")

    current = locator.find_all(query, screen=screen, allow_ocr=allow_ocr)
    if len(current) > 1:
        log.warning("「%s」当前屏命中 %d 行，拒绝选择入口: %s",
                    task_key, len(current), [row.title for row in current])
        return EntryLookup(
            "unconfirmed",
            report=WelfareScanReport(pages=1, readable_pages=1,
                                     saw_task_list=True))
    if current:
        row = current[0]
        report = WelfareScanReport(row=row, pages=1, readable_pages=1,
                                   saw_task_list=True)
        return EntryLookup("found", _row_to_entry(row, task_key, display_name),
                           row, report)

    report = locator.scan_query(
        query, max_swipes=max_scrolls, settle=settle,
        allow_ocr=allow_ocr, ensure_top=ensure_top,
        done_hints=done_hints)
    if report.row is not None:
        row = report.row
        return EntryLookup("found", _row_to_entry(row, task_key, display_name),
                           row, report)
    if report.done_hint:
        return EntryLookup("done", report=report)
    if (report.reached_bottom and report.unreadable_pages == 0
            and not report.dom_present):
        return EntryLookup("not_found", report=report)
    if report.dom_present and report.reached_bottom:
        log.warning("「%s」扫描到列表底部仍未看到入口，但无障碍树中仍存在"
                    "该标题，按未确认处理（不判入口不存在）", task_key)
    return EntryLookup("unconfirmed", report=report)


def signin_row_state(row: WelfareTaskRow) -> str:
    """行级签到状态：按钮命中声明式规则 → pending，否则视为 done。"""
    rule = task_title_rule(SIGNIN_TASK_KEY)
    return "pending" if rule.matches_button(row.button_text) else "done"


def split_coin_row_state(row: WelfareTaskRow) -> str:
    """行级平分金币状态：按钮命中「去打卡」→ pending，否则 done。"""
    rule = task_title_rule(SPLIT_COIN_TASK_KEY)
    return "pending" if rule.matches_button(row.button_text) else "done"


def split_coin_state_with_locator(locator: WelfareTaskLocator, screen: Screen):
    """当前屏「平分金币」行状态；返回 ``(state, row)``。

    state：``pending`` / ``done`` / ``unknown``（没看到行或同屏多行歧义）。
    行未出现在当前屏时不判 done，由任务继续扫描全列表。
    """
    row = find_task_row(screen, SPLIT_COIN_ROW_QUERY, locator=locator)
    if row is None:
        return "unknown", None
    return split_coin_row_state(row), row


# ---------- 每天打卡白拿现金 ----------
def daily_cash_row_state(row: WelfareTaskRow) -> str:
    """行级「每天打卡白拿现金」状态。

    按钮命中待打卡白名单 → ``pending``；完成类白名单 → ``done``；
    其余文案 → ``unsupported``（不点击，由任务报 failed.unsupported）。
    """
    button = normalize_match_text(row.button_text)
    pending = tuple(normalize_match_text(t)
                    for t in config.DAILY_CASH_ROW_PENDING_TEXTS)
    if button in pending:
        return "pending"
    done = tuple(normalize_match_text(t)
                 for t in config.DAILY_CASH_ROW_DONE_TEXTS)
    if button in done:
        return "done"
    return "unsupported"


def daily_cash_state_with_locator(locator: WelfareTaskLocator,
                                  screen: Screen):
    """当前屏「每天打卡白拿现金」行状态；返回 ``(state, row)``。

    state：``pending`` / ``done`` / ``unsupported`` / ``ambiguous`` /
    ``unknown``（当前屏没看到该行；打卡后整行消失，由任务扫全列表确认）。
    """
    rows = [row for row in locator.visible_rows(
        screen, allow_ocr=True, query=DAILY_CASH_ROW_QUERY)
        if DAILY_CASH_ROW_QUERY.matches(row)]
    if len(rows) > 1:
        log.warning("「%s」当前屏命中 %d 行，拒绝判定状态: %s",
                    config.DAILY_CASH_ROW_TEXT, len(rows),
                    [row.title for row in rows])
        return "ambiguous", None
    if not rows:
        return "unknown", None
    row = rows[0]
    return daily_cash_row_state(row), row


# ---------- 惊喜签到额外领 ----------
def surprise_signin_row_state(row: WelfareTaskRow) -> str:
    """行级惊喜签到状态：按钮命中「去领取」→ pending，否则 done。"""
    rule = task_title_rule(SURPRISE_SIGNIN_TASK_KEY)
    return "pending" if rule.matches_button(row.button_text) else "done"


def surprise_signin_state_with_locator(locator: WelfareTaskLocator,
                                       screen: Screen):
    """当前屏「惊喜签到额外领」行状态；返回 ``(state, row)``。

    - ``pending``：找到标题 +「去领取」按钮；
    - ``done``：找到标题但按钮已不是「去领取」（如已领取）；
    - ``ambiguous``：同屏命中多行，拒绝任选；
    - ``unknown``：当前屏没有该行（可能滚出视口或在下方）。
    """
    rows = [row for row in locator.visible_rows(
        screen, allow_ocr=True, query=SURPRISE_SIGNIN_ROW_QUERY)
        if SURPRISE_SIGNIN_ROW_QUERY.matches(row)]
    if len(rows) > 1:
        log.warning("「%s」当前屏命中 %d 行，拒绝判定状态: %s",
                    config.SURPRISE_SIGNIN_ROW_TEXT, len(rows),
                    [row.title for row in rows])
        return "ambiguous", None
    if not rows:
        return "unknown", None
    row = rows[0]
    return surprise_signin_row_state(row), row


def surprise_signin_title_seen(screen: Screen) -> bool:
    """当前屏是否可见标题文案但没有配对的完整任务行（过渡态）。"""
    needle = config.SURPRISE_SIGNIN_ROW_TEXT
    for node in getattr(screen, "nodes", ()) or ():
        if not node.bounds or node.area <= 0:
            continue
        label = ((node.text or "") + " " + (node.desc or "")).strip()
        if needle in label:
            return True
    return False


def welfare_top_visible(screen: Screen, window_size) -> bool:
    """福利中心顶部余额区是否可见（区分「确实在顶部」与「已滚出屏幕」）。

    新版把顶部「金币余额」改名为「积分余额」，两种文案都算顶部锚点。
    """
    _, height = window_size
    anchors = config.SURPRISE_SIGNIN_TOP_ANCHORS
    for node in getattr(screen, "nodes", ()) or ():
        if not node.bounds or node.area <= 0:
            continue
        label = ((node.text or "") + " " + (node.desc or "")).strip()
        if (any(anchor in label for anchor in anchors)
                and 0 <= node.bounds[1] <= height * 0.45):
            return True
    return False


def _visible_nodes(screen: Screen):
    return [node for node in (getattr(screen, "nodes", ()) or ())
            if node.bounds and node.area > 0]


def _node_label(node) -> str:
    return ((node.text or "") or (node.desc or "")).strip()


def _char_units(ch: str) -> float:
    """估算文本宽度：ASCII 约 0.55 个汉字宽，其余按 1 个汉字宽。"""
    return 0.55 if ord(ch) < 128 else 1.0


def text_slice_bounds(bounds, label: str, substring: str):
    """估算一行文字内某子串的点击 bounds。

    H5 浮层底部的「3s自动领金币 | 取消」可能是一个整行节点，直接点节点中心
    会落在左侧的「自动领金币」上，因此按字符宽度比例取「取消」那一段。
    """
    if not bounds or not label or substring not in label:
        return bounds
    if substring == label:
        return bounds
    x1, y1, x2, y2 = bounds
    if x2 <= x1:
        return bounds
    idx = label.find(substring)
    before = sum(_char_units(ch) for ch in label[:idx])
    span = sum(_char_units(ch) for ch in label[idx:idx + len(substring)])
    total = sum(_char_units(ch) for ch in label) or 1.0
    sx1 = int(round(x1 + (x2 - x1) * before / total))
    sx2 = int(round(x1 + (x2 - x1) * (before + span) / total))
    if sx2 - sx1 < 2:
        return bounds
    return (sx1, y1, sx2, y2)


def surprise_signin_modal_texts(screen: Screen) -> list[str]:
    """当前屏命中的惊喜签到浮层文案（用于证据与浮层识别）。"""
    hits = []
    for node in _visible_nodes(screen):
        label = _node_label(node)
        if label and any(hint in label
                         for hint in config.SURPRISE_SIGNIN_MODAL_HINTS):
            hits.append(label)
    return hits


def surprise_signin_modal_signature_from_texts(texts) -> tuple[str, ...]:
    """把浮层文案归一到稳定的浮层类别签名（忽略倒计时数字变化）。"""
    hits = set()
    for text in texts or ():
        for hint in config.SURPRISE_SIGNIN_MODAL_HINTS:
            if hint in (text or ""):
                hits.add(hint)
    return tuple(sorted(hits))


def surprise_signin_modal_signature(screen: Screen) -> tuple[str, ...]:
    """当前屏浮层签名；空元组表示没有惊喜签到浮层。"""
    return surprise_signin_modal_signature_from_texts(
        surprise_signin_modal_texts(screen))


def surprise_signin_modal_open(screen: Screen) -> bool:
    return bool(surprise_signin_modal_signature(screen))


def _surprise_cancel_target(screen: Screen):
    cancel = config.SURPRISE_SIGNIN_MODAL_CANCEL_TEXT
    candidates = []
    for node in _visible_nodes(screen):
        label = _node_label(node)
        if cancel not in label or len(label) > 40:
            continue
        candidates.append((not node.clickable, -node.bounds[3],
                           node.bounds[0], node, label))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:3])
    _, _, _, node, label = candidates[0]
    return text_slice_bounds(node.bounds, label, cancel), "cancel"


def find_surprise_signin_modal_dismiss(screen: Screen, window_size,
                                       prefer: str = "cancel"):
    """浮层的安全关闭目标：优先「取消」文案，其次右上角匿名 X。

    返回 ``(bounds, method)`` 或 ``None``；绝不返回「看视频最高再领 /
    再看一个视频 / 领取」等追加视频按钮。
    """
    cancel = _surprise_cancel_target(screen)
    xnode = find_modal_close(screen, window_size)
    close_x = (xnode.bounds, "close_x") if xnode is not None else None
    ordered = (cancel, close_x) if prefer == "cancel" else (close_x, cancel)
    for item in ordered:
        if item is not None:
            return item
    return None


def surprise_signin_modal_from_ocr(lines, window_size=None):
    """OCR 兜底：返回 ``(opened, cancel_bounds)``。"""
    texts = [getattr(line, "text", "") or "" for line in lines or ()]
    opened = bool(surprise_signin_modal_signature_from_texts(texts))
    cancel = config.SURPRISE_SIGNIN_MODAL_CANCEL_TEXT
    cancel_bounds = None
    for line in lines or ():
        text = getattr(line, "text", "") or ""
        bounds = getattr(line, "bounds", None)
        if cancel in text and bounds:
            cancel_bounds = text_slice_bounds(bounds, text, cancel)
            opened = True
            break
    return opened, cancel_bounds


# ---------- 翻卡领积分 ----------
def flip_card_row_state(row: WelfareTaskRow) -> str:
    """行级翻卡状态：按钮命中领金币/领积分 → pending，完成类 → done。"""
    button = normalize_match_text(row.button_text)
    entries = tuple(normalize_match_text(t)
                    for t in config.FLIP_CARD_ENTRY_TEXTS)
    if button in entries:
        return "pending"
    done = tuple(normalize_match_text(t) for t in config.FLIP_CARD_DONE_TEXTS)
    if button in done:
        return "done"
    return "unsupported"


def flip_card_state_with_locator(locator: WelfareTaskLocator,
                                 screen: Screen):
    """当前屏「翻卡领积分」行状态；返回 ``(state, row)``。

    state：``pending`` / ``done`` / ``unsupported`` / ``ambiguous`` /
    ``unknown``（当前屏没看到该行）。
    """
    rows = [row for row in locator.visible_rows(
        screen, allow_ocr=True, query=FLIP_CARD_ROW_QUERY)
        if FLIP_CARD_ROW_QUERY.matches(row)]
    if len(rows) > 1:
        log.warning("「%s」当前屏命中 %d 行，拒绝判定状态: %s",
                    config.FLIP_CARD_ROW_TEXT, len(rows),
                    [row.title for row in rows])
        return "ambiguous", None
    if not rows:
        return "unknown", None
    row = rows[0]
    return flip_card_row_state(row), row


@dataclass(frozen=True)
class FlipCardDialog:
    """翻卡浮层（``dlContinueDialog``）解析结果。"""

    variant: str          # initial | result | incomplete | unknown
    continue_bounds: Bounds | None = None
    continue_text: str = ""
    claim_bounds: Bounds | None = None
    abandon_bounds: Bounds | None = None
    close_bounds: Bounds | None = None
    texts: tuple[str, ...] = ()

    def evidence(self) -> dict:
        data = {
            "variant": self.variant,
            "continue_text": self.continue_text,
            "texts": list(self.texts),
        }
        for name, bounds in (("continue_bounds", self.continue_bounds),
                             ("claim_bounds", self.claim_bounds),
                             ("abandon_bounds", self.abandon_bounds),
                             ("close_bounds", self.close_bounds)):
            if bounds is not None:
                data[name] = list(bounds)
        return data


def flip_card_dialog(screen: Screen) -> FlipCardDialog | None:
    """解析翻卡浮层；不在翻卡浮层时返回 ``None``。

    三种变体共用 ``dlContinueDialog`` 与左右按钮：右侧按钮文案以
    「继续看视频翻」开头；左侧按钮是「立即领取」或「放弃翻卡」；
    右上角 X 的 resource-id 为 ``imgContinueClose``。
    """
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return None
    nodes = list(_visible_nodes(screen))
    if not nodes:
        return None
    labels = [_node_label(node) for node in nodes]
    has_rid = any(node.rid == config.FLIP_CARD_DIALOG_RID for node in nodes)
    has_marker = any(
        (config.FLIP_CARD_CONTINUE_PREFIX in label
         or config.FLIP_CARD_ABANDON_TEXT in label
         or config.FLIP_CARD_INCOMPLETE_HINT in label
         or any(hint in label for hint in config.FLIP_CARD_RESULT_HINTS)
         or any(hint in label for hint in config.FLIP_CARD_INITIAL_HINTS))
        for label in labels)
    if not (has_rid or has_marker):
        return None

    def _compact(text: str) -> str:
        return normalize_match_text(text)

    def _clickable(predicate):
        for node in nodes:
            if not node.clickable or not node.bounds:
                continue
            label = _node_label(node)
            if predicate(_compact(label)):
                return node, label
        return None, ""

    continue_prefixes = tuple(
        _compact(prefix) for prefix in config.FLIP_CARD_CONTINUE_PREFIXES)
    continue_node, continue_text = _clickable(
        lambda label: any(label.startswith(prefix)
                          for prefix in continue_prefixes))
    claim_node, _ = _clickable(
        lambda label: label == _compact(config.FLIP_CARD_CLAIM_TEXT))
    abandon_node, _ = _clickable(
        lambda label: label == _compact(config.FLIP_CARD_ABANDON_TEXT))
    close_node = next(
        (node for node in nodes
         if node.rid == config.FLIP_CARD_CLOSE_RID and node.bounds),
        None)

    visible_texts = tuple(label for label in labels if label)[:16]
    if any(config.FLIP_CARD_INCOMPLETE_HINT in label for label in labels):
        variant = "incomplete"
    elif any(any(hint in label for hint in config.FLIP_CARD_UNLOCK_HINTS)
             for label in labels):
        variant = "unlock"
    elif abandon_node is not None or any(
            any(hint in label for hint in config.FLIP_CARD_RESULT_HINTS)
            for label in labels):
        variant = "result"
    elif any(any(hint in label for hint in config.FLIP_CARD_INITIAL_HINTS)
             for label in labels):
        variant = "initial"
    else:
        variant = "unknown"
    return FlipCardDialog(
        variant=variant,
        continue_bounds=continue_node.bounds if continue_node else None,
        continue_text=continue_text,
        claim_bounds=claim_node.bounds if claim_node else None,
        abandon_bounds=abandon_node.bounds if abandon_node else None,
        close_bounds=close_node.bounds if close_node else None,
        texts=visible_texts,
    )


def flip_card_dialog_open(screen: Screen) -> bool:
    return flip_card_dialog(screen) is not None


def flip_card_start_card_bounds(screen: Screen,
                                window_size: tuple[int, int] | None = None,
                                nodes=None):
    """「领金币」按钮置灰时，返回可点击的「翻个位」卡片 bounds。

    0.202 实测当天未翻过任何一位时，领金币按钮 clickable=false，需要先点
    卡片「翻个位」（开）；卡片文字节点本身不可点，真正响应点击的是包住它
    的 clickable View。``nodes`` 可传入含 OCR 节点的可见节点列表。
    """
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return None
    if nodes is None:
        nodes = list(_visible_nodes(screen))
    else:
        nodes = [node for node in nodes
                 if node.bounds and node.area > 0]
    if not nodes:
        return None
    candidates = []
    for node in nodes:
        label = _node_label(node)
        if not label or config.FLIP_CARD_START_CARD_HINT not in label:
            continue
        x1, y1, x2, y2 = node.bounds
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        rank = 0 if label.startswith("翻个位") else 1
        for other in nodes:
            if not other.clickable or not other.bounds:
                continue
            ox1, oy1, ox2, oy2 = other.bounds
            if ox1 <= cx <= ox2 and oy1 <= cy <= oy2:
                candidates.append((rank, other.bounds))
                break
        else:
            candidates.append((rank + 2, node.bounds))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def flip_card_start_card_open(screen: Screen,
                              window_size: tuple[int, int] | None = None,
                              nodes=None) -> bool:
    """「翻个位」卡片是否仍显示「开」（当天还没翻过任何一位）。

    0.202 实测首次进入时「领金币」置灰不可点，必须点「翻个位」卡片；而
    OCR 兜底识别出的行拿不到 clickable 属性（恒为可点），只能看卡片上的
    「开」字样判断首次状态。DOM 的 clickable 容器覆盖整张卡；OCR 节点只有
    「翻个位」文字本身，「开」在它正上方，所以向上放宽搜索区域，水平方向
    只认同一列，避免误配相邻卡片。``nodes`` 可传入含 OCR 节点的列表。
    """
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if nodes is None:
        nodes = list(_visible_nodes(screen))
    else:
        nodes = [node for node in nodes
                 if node.bounds and node.area > 0]
    bounds = flip_card_start_card_bounds(screen, window_size, nodes=nodes)
    if bounds is None:
        return False
    x1, y1, x2, y2 = bounds
    w = max(1, x2 - x1)
    h = max(1, y2 - y1)
    pad_x = int(w * 0.25)
    rx1, rx2 = x1 - pad_x, x2 + pad_x
    pad_y = min(max(int(h * 3.0), 120), 260)
    ry1, ry2 = y1 - pad_y, y2 + int(h * 0.5)
    mark = normalize_match_text(config.FLIP_CARD_OPEN_MARK)
    for node in nodes:
        if normalize_match_text(_node_label(node)) != mark:
            continue
        nx = (node.bounds[0] + node.bounds[2]) / 2.0
        ny = (node.bounds[1] + node.bounds[3]) / 2.0
        if rx1 <= nx <= rx2 and ry1 <= ny <= ry2:
            return True
    return False


def flip_card_cooldown_present(screen: Screen) -> bool:
    """入口行是否已变成「距下次翻卡」冷却卡片（今日 4 位已翻完）。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    for node in _visible_nodes(screen):
        label = _node_label(node)
        if any(hint in label for hint in config.FLIP_CARD_COOLDOWN_HINTS):
            return True
    xml = getattr(screen, "xml", "") or ""
    return any(hint in xml for hint in config.FLIP_CARD_COOLDOWN_HINTS)


def signin_target_entry(target, screen: Screen | None = None) -> TaskEntry:
    """把签到 pending 目标（Node 或 WelfareTaskRow）统一成 TaskEntry。"""
    if isinstance(target, WelfareTaskRow):
        return _row_to_entry(target, SIGNIN_TASK_KEY, config.SIGNIN_ROW_TEXT)
    anchor = _find_row_anchor(screen) if screen is not None else None
    row = WelfareTaskRow(
        title=((anchor.text or "").strip() if anchor is not None
               else config.SIGNIN_ROW_TEXT),
        title_bounds=anchor.bounds if anchor is not None else None,
        button_text=((target.text or "").strip()
                     if target is not None else config.SIGNIN_ENTRY_TEXT),
        button_bounds=target.bounds if target is not None else None,
        source="a11y",
    )
    return _row_to_entry(row, SIGNIN_TASK_KEY, config.SIGNIN_ROW_TEXT)


def signin_state_with_locator(locator: WelfareTaskLocator, screen: Screen):
    """签到状态（严格版：只看当前屏实际找到的「今日签到」行）。

    - 有「今日签到」行 + 按钮命中规则（去签到）→ ``pending``；
    - 有「今日签到」行但按钮不是「去签到」→ ``done``；
    - 没看到「今日签到」行 → ``unknown``（不能仅凭「日常任务」标题判 done，
      需要继续扫描全列表，见 ``DailySignInTask._locate_entry``）；
    - 同屏命中多行 → ``unknown`` 并告警（拒绝随意取第一行）。

    返回 ``(state, target)``；``target`` 对 ``pending`` 可能是 Node
    或 ``WelfareTaskRow``，两者都有可点击的 ``bounds``。
    """
    button = find_signin_entry(screen)
    if button is not None:
        return "pending", button
    if _find_row_anchor(screen) is not None:
        return "done", None
    query = task_query(SIGNIN_TASK_KEY, require_button=False)
    rows = [row for row in locator.visible_rows(
        screen, allow_ocr=True, query=query)
        if query.matches(row)]
    if len(rows) > 1:
        log.warning("「今日签到」当前屏命中 %d 行，拒绝判定状态: %s",
                    len(rows), [row.title for row in rows])
        return "unknown", None
    if rows:
        row = rows[0]
        if signin_row_state(row) == "pending":
            return "pending", row.with_key(SIGNIN_QUERY.key)
        return "done", None
    return "unknown", None


def leave_welfare(ctx) -> None:
    """退出福利中心：旧版按返回；新版点底部「首页」tab 回到看剧页。"""
    for _ in range(config.WELFARE_LEAVE_BACKS):
        screen = _capture_screen(ctx.device)
        if screen is not None:
            if not in_welfare_screen(screen):
                return
            if is_main_activity_welfare(screen):
                bounds = home_tab_bounds(screen)
                if bounds is not None:
                    ctx.device.click_bounds(bounds)
                    time.sleep(1.0)
                    continue
        elif not in_welfare(ctx):
            return
        ctx.device.press_back()
        time.sleep(1.0)
    if in_welfare(ctx):
        log.warning("多次返回后仍在福利中心")


# ---------- 滚动 ----------
def scroll_welfare_down(ctx) -> None:
    """在福利中心里向下翻（看后面的任务行）。"""
    w, h = ctx.device.window_size()
    ctx.device.swipe(
        w // 2, int(h * config.WELFARE_SCROLL_FROM_RATIO),
        w // 2, int(h * config.WELFARE_SCROLL_TO_RATIO),
        duration=0.4)


def scroll_welfare_to_top(ctx, times: int = None) -> None:
    """向下拖拽内容回到「日常任务」附近（今日签到在列表最前面）。"""
    times = config.SIGNIN_MAX_SCROLLS if times is None else times
    w, h = ctx.device.window_size()
    for _ in range(times):
        ctx.device.swipe(
            w // 2, int(h * config.SIGNIN_SCROLL_TOP_FROM_RATIO),
            w // 2, int(h * config.SIGNIN_SCROLL_TOP_TO_RATIO),
            duration=0.4)
        time.sleep(config.SIGNIN_SCROLL_WAIT)


# ---------- 今日签到节点 ----------
def _row_overlap(a, b) -> int:
    if not a or not b:
        return 0
    return min(a[3], b[3]) - max(a[1], b[1])


def _visible(node: Node) -> bool:
    return bool(node.bounds) and node.area > 0


def _find_row_anchor(screen: Screen) -> Node | None:
    for node in screen.nodes:
        if node.text and config.SIGNIN_ROW_TEXT in node.text and _visible(node):
            return node
    return None


def _has_daily_tasks_header(screen: Screen) -> bool:
    return any(config.DAILY_TASKS_HEADER in (node.text or "")
               and _visible(node) for node in screen.nodes)


def find_signin_entry(screen: Screen) -> Node | None:
    """「今日签到」同一行右侧的「去签到」按钮；没有返回 None。"""
    row = _find_row_anchor(screen)
    candidates = []
    for node in screen.nodes:
        if (not node.clickable or not node.bounds
                or node.text.strip() != config.SIGNIN_ENTRY_TEXT):
            continue
        if row is not None and row.bounds:
            if _row_overlap(row.bounds, node.bounds) <= 0:
                continue
        candidates.append(node)
    return min(candidates, key=lambda n: n.bounds[1]) if candidates else None


def signin_state(screen: Screen):
    """严格版签到状态（与 ``signin_state_with_locator`` 同口径）。

    返回 ``("pending", button)`` / ``("done", None)`` / ``("unknown", None)``。
    不再凭「日常任务」标题单独判 done：整行消失需要扫描到列表底部后由
    ``DailySignInTask._locate_entry`` 判定。

    旧调用方如需兼容宽松判定请显式迁移；此函数保留名称，语义已收敛。
    """
    button = find_signin_entry(screen)
    if button is not None:
        return "pending", button
    if _find_row_anchor(screen) is not None:
        # 行还在、按钮已不是「去签到」（如明日再来/已签到）。
        return "done", None
    return "unknown", None


def find_signin_confirm(screen: Screen) -> Node | None:
    """签到浮层底部「立即签到 +N金币」按钮。"""
    for node in screen.nodes:
        if (node.clickable and node.bounds
                and node.text.strip().startswith(config.SIGNIN_CONFIRM_TEXT)):
            return node
    return None


def signin_modal_open(screen: Screen) -> bool:
    xml = screen.xml or ""
    return (config.SIGNIN_MODAL_HINT in xml
            or config.SIGNIN_DONE_TEXT in xml
            or find_signin_confirm(screen) is not None)


def find_modal_close(screen: Screen, window_size, *,
                     x_ratio_min: float | None = None,
                     y_ratio_max: float | None = None):
    """浮层右上角无文案的可点击关闭 X（签到 / 平分金币浮层共用）。"""
    w, h = window_size
    x_ratio_min = (config.MODAL_CLOSE_X_RATIO_MIN
                   if x_ratio_min is None else x_ratio_min)
    y_ratio_max = (config.MODAL_CLOSE_Y_RATIO_MAX
                   if y_ratio_max is None else y_ratio_max)
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        if node.text or node.desc or node.rid:
            continue
        if "Image" not in node.cls:
            continue
        x1, y1, x2, y2 = node.bounds
        if x1 < w * x_ratio_min:
            continue
        if y1 > h * y_ratio_max:
            continue
        return node
    return None


def find_signin_modal_close(screen: Screen, window_size):
    """签到浮层右上角无文案的可点击关闭 X（兼容旧接口）。"""
    return find_modal_close(screen, window_size)


# ---------- 平分金币活动页（WebActivity H5） ----------
def in_split_coin_page(screen: Screen) -> bool:
    """是否停在「平分金币」H5 活动页（通用 WebActivity 上的特定活动）。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if config.WEB_ACTIVITY not in (screen.activity or ""):
        return False
    xml = screen.xml or ""
    return any(hint in xml for hint in config.SPLIT_COIN_PAGE_HINTS)


def _visible_text_node(screen: Screen, text: str):
    """当前屏可见、文案包含 ``text`` 的节点。"""
    for node in getattr(screen, "nodes", ()) or ():
        if (node.text and text in node.text
                and node.bounds and node.area > 0):
            return node
    return None


def find_split_coin_checkin_button(screen: Screen, window_size):
    """活动页的打卡按钮。

    43.1 实测待打卡按钮是无文案的居中大号 clickable TextView，因此按几何
    定位：TextView、宽度 >= 45% 屏宽、高度 >= 3% 屏高、中心位于 40%~80%
    屏高；同时排除「看视频最高再领 / 开启活动提醒 / 明天再来」等控件。
    文案非空时只接受「立即打卡 / 去打卡 / 打卡」候选。
    """
    w, h = window_size
    y_min, y_max = config.SPLIT_COIN_BUTTON_Y_RANGE
    excluded = (config.SPLIT_COIN_VIDEO_HINT, config.SPLIT_COIN_REMIND_TEXT,
                config.SPLIT_COIN_PAGE_DONE_TEXT, "返回", "规则")
    candidates = []
    for node in getattr(screen, "nodes", ()) or ():
        if not node.clickable or not node.bounds or node.area <= 0:
            continue
        if "TextView" not in (node.cls or ""):
            continue
        x1, y1, x2, y2 = node.bounds
        if (x2 - x1) < w * config.SPLIT_COIN_BUTTON_MIN_WIDTH_RATIO:
            continue
        if (y2 - y1) < h * config.SPLIT_COIN_BUTTON_MIN_HEIGHT_RATIO:
            continue
        cy = (y1 + y2) / 2.0
        if not (h * y_min <= cy <= h * y_max):
            continue
        text = (node.text or "").strip()
        if any(text.startswith(prefix) for prefix in excluded):
            continue
        if text and not any(
                text == candidate or text.startswith(candidate)
                for candidate in config.SPLIT_COIN_CHECKIN_BUTTON_TEXTS):
            continue
        candidates.append(node)
    if not candidates:
        return None
    return max(candidates, key=lambda n: n.area)


def split_coin_done(screen: Screen) -> bool:
    """活动页已显示「明天再来」（今日已打卡）。"""
    return (in_split_coin_page(screen)
            and _visible_text_node(screen, config.SPLIT_COIN_PAGE_DONE_TEXT)
            is not None)


def split_coin_page_state(screen: Screen, window_size) -> tuple[str, object]:
    """活动页状态：``pending`` / ``done`` / ``unknown`` + 打卡按钮节点。"""
    if not in_split_coin_page(screen):
        return "unknown", None
    if split_coin_done(screen):
        return "done", None
    button = find_split_coin_checkin_button(screen, window_size)
    if button is not None:
        return "pending", button
    return "unknown", None


def split_coin_modal_open(screen: Screen) -> bool:
    """「已完成今日打卡」浮层是否打开。"""
    if not in_split_coin_page(screen):
        return False
    return any(
        config.SPLIT_COIN_MODAL_HINT in (node.text or "")
        for node in getattr(screen, "nodes", ()) or ())


def split_coin_confirmed(screen: Screen) -> bool:
    """打卡成功信号：出现成功浮层，或背景按钮已变成「明天再来」。"""
    if split_coin_modal_open(screen):
        return True
    return split_coin_done(screen)


# ---------- 每天打卡白拿现金活动页（WebActivity H5） ----------
@dataclass(frozen=True)
class DailyCashSubtask:
    """打卡活动页的一个今日子任务行：左侧标题 + 下方提示 + 右侧按钮。"""

    title: str
    hint: str
    button: object
    title_bounds: tuple | None = None

    @property
    def key(self) -> str:
        """归一化标题，用作重试计数的稳定 key。"""
        return normalize_match_text(self.title)

    @property
    def button_text(self) -> str:
        return (getattr(self.button, "text", "") or "").strip()

    def _button_state(self) -> str:
        button = normalize_match_text(self.button_text)
        pending = tuple(normalize_match_text(t)
                        for t in config.DAILY_CASH_SUBTASK_PENDING_TEXTS)
        if button in pending:
            return "pending"
        done = tuple(normalize_match_text(t)
                     for t in config.DAILY_CASH_SUBTASK_DONE_TEXTS)
        if button in done:
            return "done"
        return "unsupported"

    @property
    def is_pending(self) -> bool:
        return self._button_state() == "pending"

    @property
    def is_done(self) -> bool:
        return self._button_state() == "done"

    @property
    def is_unsupported(self) -> bool:
        return self._button_state() == "unsupported"


def _daily_cash_visible_nodes(screen: Screen):
    for node in getattr(screen, "nodes", ()) or ():
        if node.bounds and node.area > 0:
            yield node


def _daily_cash_label(node) -> str:
    return ((node.text or "") or (node.desc or "")).strip()


def _has_word(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z]", text or ""))


def in_daily_cash_page(screen: Screen) -> bool:
    """是否停在「每天打卡白拿现金」H5 活动页（WebActivity + 页面锚点）。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if config.WEB_ACTIVITY not in (screen.activity or ""):
        return False
    xml = screen.xml or ""
    return any(hint in xml for hint in config.DAILY_CASH_PAGE_HINTS)


def _daily_cash_progress_node(screen: Screen):
    pattern = re.compile(config.DAILY_CASH_PROGRESS_RE)
    for node in _daily_cash_visible_nodes(screen):
        if pattern.fullmatch(normalize_match_text(node.text or "")):
            return node
    return None


def daily_cash_progress(screen: Screen):
    """「今日打卡任务 X/Y」→ ``(done, total)``；读不到返回 None。"""
    node = _daily_cash_progress_node(screen)
    if node is None:
        return None
    m = re.fullmatch(config.DAILY_CASH_PROGRESS_RE,
                     normalize_match_text(node.text or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _daily_cash_stage_node(screen: Screen):
    """日历区起点「阶段N」节点（子任务区在进度行与日历之间）。"""
    for node in _daily_cash_visible_nodes(screen):
        label = normalize_match_text(_daily_cash_label(node))
        if label.startswith("阶段"):
            return node
    return None


def _daily_cash_description(title, button, nodes):
    """标题正下方、左对齐、最近的描述节点（如「点击按钮签到」）。"""
    if title is None or not title.bounds:
        return None
    tx1, ty1, tx2, ty2 = title.bounds
    best = None
    for node in nodes:
        if node is title or node is button or not node.bounds:
            continue
        label = _daily_cash_label(node)
        if not label or not _has_word(label):
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 <= tx1 or x1 >= tx2:
            continue
        if not (ty2 - 4 <= y1 <= ty2 + 95):
            continue
        if best is None or y1 < best.bounds[1]:
            best = node
    return best


def daily_cash_subtasks(screen: Screen):
    """解析活动页「今日打卡任务」区的子任务行（标题 + 提示 + 按钮）。

    子任务区位于进度行「今日打卡任务 X/Y」与日历「阶段N」之间；右侧按钮
    是右半屏文案节点，左侧同一行最上方的文案节点作为标题。按钮文案不在
    待做/完成白名单的行也会返回（``is_unsupported``），供任务报
    ``failed.unsupported``；按按钮 y 从上到下排序。
    """
    nodes = list(_daily_cash_visible_nodes(screen))
    if not nodes:
        return []
    progress_node = _daily_cash_progress_node(screen)
    stage_node = _daily_cash_stage_node(screen)
    min_y = progress_node.bounds[3] - 4 if progress_node is not None else 0
    max_y = stage_node.bounds[1] + 4 if stage_node is not None else 10 ** 9
    width = max((n.bounds[2] for n in nodes), default=1080)
    progress_re = re.compile(config.DAILY_CASH_PROGRESS_RE)
    result = []
    for button in nodes:
        if button is progress_node or not button.bounds:
            continue
        label = _daily_cash_label(button)
        if not label or not _has_word(label):
            continue
        if progress_re.fullmatch(normalize_match_text(label)):
            continue
        x1, y1, x2, y2 = button.bounds
        if x1 < width * config.DAILY_CASH_SUBTASK_LEFT_X_RATIO:
            continue
        if y1 < min_y or y2 > max_y:
            continue
        # 同一行左侧最上方的文案节点作为标题
        title = None
        best_overlap = 0
        for node in nodes:
            if node is button or not node.bounds:
                continue
            tlabel = _daily_cash_label(node)
            if not tlabel or not _has_word(tlabel):
                continue
            tx1, ty1, tx2, ty2 = node.bounds
            if tx2 > x1 + 4:
                continue
            overlap = _row_overlap(node.bounds, button.bounds)
            if overlap <= 0:
                continue
            if (title is None or ty1 < title.bounds[1]
                    or (ty1 == title.bounds[1]
                        and overlap > best_overlap)):
                title = node
                best_overlap = overlap
        if title is None:
            continue
        desc = _daily_cash_description(title, button, nodes)
        result.append(DailyCashSubtask(
            title=_daily_cash_label(title),
            hint=_daily_cash_label(desc) if desc is not None else "",
            button=button,
            title_bounds=title.bounds,
        ))
    result.sort(key=lambda s: (s.button.bounds[1], s.button.bounds[0]))
    return result


def daily_cash_pending_subtasks(screen: Screen):
    """当前页待完成的子任务行（按从上到下排序）。"""
    return [s for s in daily_cash_subtasks(screen) if s.is_pending]


def daily_cash_subtask(screen: Screen, title_hint: str):
    """按标题片段找子任务行（待完成/已完成都算）；没有返回 None。"""
    for subtask in daily_cash_subtasks(screen):
        if title_hint in subtask.title:
            return subtask
    return None


def daily_cash_page_state(screen: Screen) -> tuple[str, object]:
    """活动页状态：``pending`` / ``done`` / ``unsupported`` / ``unknown``。

    第二项为进度 ``(done, total)`` 或 None：
    - 进度 X/Y 满 → done；
    - 存在待完成子任务 → pending；
    - 有子任务行但按钮都不在白名单 → unsupported；
    - 页面锚点在但进度/子任务还没渲染出来 → unknown。
    """
    if not in_daily_cash_page(screen):
        return "unknown", None
    progress = daily_cash_progress(screen)
    if progress is not None and progress[1] > 0 and progress[0] >= progress[1]:
        return "done", progress
    subtasks = daily_cash_subtasks(screen)
    if any(s.is_pending for s in subtasks):
        return "pending", progress
    if subtasks:
        return "unsupported", progress
    return "unknown", progress


def daily_cash_modal_cancel(screen: Screen):
    """打卡浮层上的「取消」节点（成功浮层 / 双倍追加浮层共用）。"""
    for node in _daily_cash_visible_nodes(screen):
        if _daily_cash_label(node) == config.DAILY_CASH_MODAL_CANCEL_TEXT:
            return node
    return None


def daily_cash_modal_open(screen: Screen) -> bool:
    """打卡成功/追加视频浮层是否打开（页面上有「取消」或成功锚点文案）。"""
    if screen is None:
        return False
    if daily_cash_modal_cancel(screen) is not None:
        return True
    if not in_daily_cash_page(screen):
        return False
    return any(config.DAILY_CASH_MODAL_HINT in _daily_cash_label(node)
               for node in _daily_cash_visible_nodes(screen))


def daily_cash_double_modal_open(screen: Screen) -> bool:
    """「再看一个视频即可获得双倍金币」追加浮层是否打开。"""
    if screen is None:
        return False
    labels = [_daily_cash_label(node)
              for node in _daily_cash_visible_nodes(screen)]
    if any(anchor in label
           for anchor in config.DAILY_CASH_DOUBLE_MODAL_ANCHORS
           for label in labels):
        return True
    return (any(config.DAILY_CASH_DOUBLE_MODAL_TITLE in label
                for label in labels)
            and any(config.DAILY_CASH_MODAL_COUNTDOWN_HINT in label
                    for label in labels))


class WelfareModule(BaseModule):
    id = ModuleId.WELFARE
    priority = 55

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not in_welfare_center_screen(screen):
            return None
        score = 66
        signals = [f"activity:{screen.activity}"]
        if is_main_activity_welfare(screen):
            signals.append("tab:welfare")
        if _has_daily_tasks_header(screen):
            signals.append(f"text:{config.DAILY_TASKS_HEADER}")
            score = 70
        return ModuleMatch(self.id, score, signals)

    def leave_step(self, nav) -> bool:
        """离开福利中心：旧版按一次返回；新版点底部「首页」tab。

        3.17+ 福利中心是 MainActivity 的一个 tab，按返回键不会切页
        （实测无反应），必须点底部「首页」回到看剧页。
        """
        snapshot = getattr(nav, "snapshot", None)
        screen = None
        if callable(snapshot):
            try:
                screen = snapshot()
            except Exception:
                screen = None
        if screen is not None and is_main_activity_welfare(screen):
            bounds = home_tab_bounds(screen)
            if bounds is None:
                log.warning("未找到底部「首页」tab，无法离开福利中心")
                return False
            log.info("点击底部首页 tab 离开福利中心 @ %s", bounds)
            nav.device.click_bounds(bounds)
            time.sleep(1.0)
            return True
        nav.device.press_back()
        time.sleep(1.0)
        return True


class WelfareView:
    """福利中心操作门面：进入、回顶、签到入口、统一任务定位与浮层。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.ring = getattr(overlays, "welfare_ring", None)

    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    # ---------- 统一定位（方案 A） ----------
    def locator(self, **kwargs) -> WelfareTaskLocator:
        return WelfareTaskLocator(self.device, view=self, **kwargs)

    def wait_ready(self, timeout: float = None, poll: float = None):
        return self.locator().wait_ready(timeout=timeout, poll=poll)

    def ensure_top(self, max_swipes: int = None, settle: float = None) -> bool:
        return self.locator().scroll_to_top(max_swipes=max_swipes,
                                            settle=settle)

    def visible_tasks(self, screen: Screen = None,
                      allow_ocr: bool = True) -> list[WelfareTaskRow]:
        return self.locator().visible_rows(screen=screen,
                                           allow_ocr=allow_ocr)

    def locate_task(self, query: TaskQuery, screen: Screen = None,
                    **kwargs) -> WelfareTaskRow | None:
        return self.locator().locate(query, screen=screen, **kwargs)

    def find_task(self, query: TaskQuery, screen: Screen = None,
                  allow_ocr: bool = True) -> WelfareTaskRow | None:
        return self.locator().find(query, screen=screen,
                                   allow_ocr=allow_ocr)

    def find_task_entry(self, task_key: str, screen: Screen = None,
                        allow_ocr: bool = True) -> TaskEntry | None:
        """只读：当前屏按任务键查找入口（不滚动，供 is_done/can_start）。"""
        screen = screen or self.snapshot()
        return find_task_entry(screen, task_key, locator=self.locator(),
                               allow_ocr=allow_ocr)

    def locate_task_entry(self, task_key: str, **kwargs) -> EntryLookup:
        """严格扫描查找入口（wait_ready → 回顶 → 小步扫描 → OCR 兜底）。"""
        return locate_task_entry(self, task_key, **kwargs)

    def click_task(self, row: WelfareTaskRow, query: TaskQuery = None,
                   screen: Screen = None,
                   verify=None) -> bool:
        return self.locator().click(row, query=query, screen=screen,
                                    verify=verify)

    # ---------- 页面 ----------
    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        return self.nav.ensure(ModuleId.WELFARE, timeout=timeout,
                               restarts=restarts)

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(ModuleId.WELFARE, timeout=timeout)

    def is_visible(self, screen: Screen = None) -> bool:
        return in_welfare_center_screen(screen or self.snapshot())

    def is_start_page(self) -> bool:
        """福利中心是本应用的起点页；无需视觉识别。"""
        return self.is_visible()

    def enter(self, timeout: float = None) -> bool:
        return enter_welfare(self, self.ring, timeout)

    def scroll_down(self) -> None:
        scroll_welfare_down(self)

    def scroll_to_top(self, times: int = None) -> None:
        scroll_welfare_to_top(self, times)

    # ---------- 今日签到 ----------
    def signin_state(self, screen: Screen = None):
        return signin_state(screen or self.snapshot())

    def find_signin_entry(self, screen: Screen = None):
        return find_signin_entry(screen or self.snapshot())

    def wait_signin_modal(self, timeout: float = None):
        timeout = config.SIGNIN_MODAL_TIMEOUT if timeout is None else timeout
        return timing.poll(lambda: find_signin_confirm(self.snapshot()),
                           timeout, interval=0.5, desc="等待签到浮层")

    def wait_signin_done(self, timeout: float = None) -> bool:
        timeout = (config.SIGNIN_CONFIRM_TIMEOUT
                   if timeout is None else timeout)

        def done():
            screen = self.snapshot()
            if not in_welfare_center_screen(screen):
                return False
            if find_signin_confirm(screen) is not None:
                return False
            return config.SIGNIN_DONE_TEXT in (screen.xml or "")

        return timing.wait_until(done, timeout, interval=0.5,
                                 desc="等待签到成功")

    def close_modal(self, timeout: float = None, is_open=None) -> bool:
        """关闭浮层：优先右上角匿名 X，找不到时按返回键兜底。

        ``is_open`` 默认按签到浮层判断；平分金币等其它浮层可传入自己的
        判定函数复用同一套关闭/确认逻辑。
        """
        is_open = signin_modal_open if is_open is None else is_open
        screen = self.snapshot()
        if not is_open(screen):
            return True
        node = find_modal_close(screen, self.device.window_size())
        if node is not None:
            log.info("关闭浮层 @ %s", node.bounds)
            self.device.click_bounds(node.bounds)
        else:
            # 兜底：返回键通常只关 H5 浮层；即使直接退出福利中心，
            # 后续导航也会把它当作离开页面处理。
            self.device.press_back()
        return timing.wait_until(
            lambda: not is_open(self.snapshot()),
            config.SIGNIN_CLOSE_TIMEOUT if timeout is None else timeout,
            interval=0.5, desc="关闭浮层")
