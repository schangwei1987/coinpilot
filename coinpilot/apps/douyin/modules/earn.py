# -*- coding: utf-8 -*-
"""
抖音极速版「赚钱任务」面板：行解析、定位与页面门面。

43.1 实测：面板是自绘 View，标题/按钮/金额都不进无障碍树（无障碍树里
只剩几行任务描述），因此：

- 行解析一律基于 OCR 行（``OcrLine``）做「标题 + 同行按钮 + 下方描述」
  聚合，而不是无障碍节点；
- 缺少 ``rapidocr_onnxruntime`` 时 ``ocr_lines`` 返回 ``None``，由任务判
  ``failed.env``，不能把「读不到」当成「没有入口」；
- 面板覆盖层用无障碍特征（``home.panel_visible``）判定，不耗 OCR。
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .. import spec as config
from ..task_matching import matched_task_key, normalize_match_text
from . import home
from .ids import ModuleId
from ....modules.base import BaseModule, ModuleMatch
from ....ocr import default_ocr_engine
from ....screen import Screen

log = logging.getLogger(__name__)

_BUTTON_TEXTS = {normalize_match_text(t) for t in config.ROW_BUTTON_TEXTS}
_DONE_TEXTS = {normalize_match_text(t) for t in config.ROW_DONE_BUTTON_TEXTS}
_DIGITS_RE = re.compile(r"\d+")
_AD_COOLDOWN_RE = re.compile(config.AD_COOLDOWN_BUTTON_PATTERN)


def _is_button_text(text: str) -> bool:
    """右侧按钮文案：白名单，或「看广告赚金币」冷却倒计时 MM:SS。"""
    return (text in _BUTTON_TEXTS or text in _DONE_TEXTS
            or bool(_AD_COOLDOWN_RE.fullmatch(text)))


@dataclass(frozen=True)
class EarnRow:
    """面板里的一行任务（来源只有 OCR）。"""

    key: str
    title: str
    title_bounds: tuple
    description: str = ""
    button_text: str = ""
    button_bounds: tuple | None = None
    row_bounds: tuple | None = None
    source: str = "ocr"


@dataclass(frozen=True)
class RowLookup:
    """定位结果：state 区分 pending/done/unsupported/unknown/not_found 等。"""

    state: str
    row: EarnRow | None = None
    pages: int = 0
    reached_bottom: bool = False
    evidence: dict = field(default_factory=dict)


def _center_y(bounds) -> float:
    return (bounds[1] + bounds[3]) / 2


def _union(bounds_list) -> tuple | None:
    items = [b for b in bounds_list if b]
    if not items:
        return None
    return (min(b[0] for b in items), min(b[1] for b in items),
            max(b[2] for b in items), max(b[3] for b in items))


def rows_from_ocr(lines, window_size) -> list[EarnRow]:
    """把 OCR 行聚合成面板任务行（标题 + 同行按钮 + 下方描述）。"""
    width, height = window_size
    if width <= 0 or height <= 0:
        return []
    lines = [line for line in lines or () if (line.text or "").strip()]
    band = max(8, int(height * config.ROW_BUTTON_Y_BAND_RATIO))
    desc_gap = height * config.ROW_DESC_MAX_GAP_RATIO
    button_x = width * config.ROW_BUTTON_MIN_X_RATIO

    rows: list[EarnRow] = []
    for line in lines:
        key = matched_task_key(line.text)
        if not key:
            continue
        title_bounds = line.bounds
        title_cy = _center_y(title_bounds)

        button = None
        for other in lines:
            if other is line:
                continue
            text = normalize_match_text(other.text)
            if not _is_button_text(text):
                continue
            if other.bounds[0] < button_x:
                continue
            if abs(_center_y(other.bounds) - title_cy) > band:
                continue
            if button is None or other.bounds[0] > button.bounds[0]:
                button = other

        description = ""
        desc_bounds = None
        # 描述与标题同列：横向必须与标题有重叠，排除左侧图标文字
        # （「看广告赚金币」行左侧的「AD」图标文字 y 在标题下方、x 在最左，
        # 不排除会被误当成描述；201/202 实测）。
        candidates = [
            other for other in lines
            if other is not line
            and other.bounds[0] < button_x
            and other.bounds[1] >= title_bounds[3] - 2
            and other.bounds[1] - title_bounds[3] <= desc_gap
            and other.bounds[2] > title_bounds[0]
            and other.bounds[0] < title_bounds[2]
        ]
        if candidates:
            first = min(candidates, key=lambda item: item.bounds[1])
            description = first.text.strip()
            desc_bounds = first.bounds

        rows.append(EarnRow(
            key=key,
            title=line.text.strip(),
            title_bounds=tuple(title_bounds),
            description=description,
            button_text=button.text.strip() if button is not None else "",
            button_bounds=tuple(button.bounds) if button is not None else None,
            row_bounds=_union([title_bounds, desc_bounds,
                               button.bounds if button is not None else None]),
        ))
    return rows


def row_state(row: EarnRow, entry_texts, done_texts) -> str:
    """单行状态：pending / done / unsupported / unknown。

    - 右侧按钮命中待处理文案 → pending；
    - 右侧按钮命中完成文案 → done（43.1/201 实测：签到后按钮从「去签到」
      变成「去查看」，不是消失）；
    - 读不到按钮 → unknown（可能是 OCR 漏读，不能当已完成，交框架重试）；
    - 其它按钮文案 → unsupported（终态失败，不点）。
    """
    button = normalize_match_text(row.button_text)
    if not button:
        return "unknown"
    entries = {normalize_match_text(t) for t in entry_texts}
    if button in entries:
        return "pending"
    if button in {normalize_match_text(t) for t in done_texts}:
        return "done"
    return "unsupported"


def signin_row_state(row: EarnRow) -> str:
    return row_state(row, config.SIGNIN_ENTRY_TEXTS,
                     config.ROW_DONE_BUTTON_TEXTS)


def reserve_desc_state(description: str) -> str:
    """按行描述判预约任务三态；不匹配返回空串（归一化后 fullmatch）。"""
    text = normalize_match_text(description or "")
    if not text:
        return ""
    for state, pattern in config.RESERVE_DESC_PATTERNS.items():
        if re.fullmatch(pattern, text):
            return state
    return ""


def reserve_row_state(row: EarnRow) -> str:
    """预约领金币 / 领金币行状态：pending_reserve / pending_claim / reserved
    / unknown / unsupported。

    - 按钮「去预约 / 立即预约」→ pending_reserve；
    - 按钮「去领取 / 立即领取 / 领取」→ pending_claim；
    - 按钮「已预约」→ reserved；
    - 按钮读不到但描述是「已预约，HH:MM:SS后可领取」→ reserved（201 实测
      预约后该行移到限时任务末尾，按钮被右下浮标遮挡）；
    - 其余按钮文案 → unsupported；读不到按钮且描述不足 → unknown。
    """
    button = normalize_match_text(row.button_text)
    if button:
        if button in {normalize_match_text(t)
                      for t in config.RESERVE_ENTRY_TEXTS}:
            return "pending_reserve"
        if button in {normalize_match_text(t)
                      for t in config.CLAIM_ENTRY_TEXTS}:
            return "pending_claim"
        if button in {normalize_match_text(t)
                      for t in config.RESERVED_BUTTON_TEXTS}:
            return "reserved"
        return "unsupported"
    if reserve_desc_state(row.description) == "reserved":
        return "reserved"
    return "unknown"


def ad_desc_done(description: str) -> bool:
    """「看广告赚金币」行描述是否是冷却态（20分钟看一次广告…）。"""
    text = normalize_match_text(description or "")
    if not text:
        return False
    return any(re.fullmatch(pattern, text)
               for pattern in config.AD_DONE_DESC_PATTERNS)


def ad_row_state(row: EarnRow) -> str:
    """看广告赚金币行状态：pending / done / unknown / unsupported。

    - 按钮「去观看」→ pending；
    - 按钮是「MM:SS」冷却倒计时（20 分钟看一次广告）→ done；
    - 按钮是完成文案（ROW_DONE_BUTTON_TEXTS）→ done；
    - 按钮读不到但描述是「20分钟看一次广告…」→ done（OCR 漏读按钮）；
    - 其余按钮文案 → unsupported；读不到按钮且描述不足 → unknown。
    """
    button = normalize_match_text(row.button_text)
    if button:
        if button in {normalize_match_text(t)
                      for t in config.AD_ENTRY_TEXTS}:
            return "pending"
        if _AD_COOLDOWN_RE.fullmatch(button) or button in _DONE_TEXTS:
            return "done"
        return "unsupported"
    if ad_desc_done(row.description):
        return "done"
    return "unknown"


def watch_row_state(row: EarnRow) -> str:
    """「连续看视频N天赚M元」卡片状态：pending_claim / pending_watch / done
    / unknown / unsupported。

    - 按钮「立即领取」→ pending_claim（当日 4 档里程碑打包领取，一天一次）；
    - 按钮「去看视频」→ pending_watch（今日已领，继续看只累加当日进度）；
    - 按钮是完成类文案 → done；
    - 读不到按钮 → unknown（OCR 漏读，不能当已领，交框架重试）；
    - 其余按钮文案 → unsupported（终态失败，不点）。
    """
    button = normalize_match_text(row.button_text)
    if button:
        if button in {normalize_match_text(t)
                      for t in config.WATCH_CLAIM_TEXTS}:
            return "pending_claim"
        if button in {normalize_match_text(t)
                      for t in config.WATCH_WATCH_TEXTS}:
            return "pending_watch"
        if button in _DONE_TEXTS:
            return "done"
        return "unsupported"
    return "unknown"


def panel_hints(screen: Screen) -> list[str]:
    labels = home.labels_of(screen)
    return [anchor for anchor in config.EARN_PANEL_ANCHORS if anchor in labels]


def panel_ocr_keywords(lines) -> list[str]:
    """OCR 行里命中的面板页识别关键字（赚钱任务 / 金币收益 / 现金收益）。

    面板是自绘 View，标题与收益卡都不进无障碍树，只能靠 OCR 认页面。
    """
    hits: list[str] = []
    for line in lines or ():
        text = normalize_match_text(getattr(line, "text", "") or "")
        for keyword in config.EARN_PANEL_OCR_KEYWORDS:
            if (normalize_match_text(keyword) in text
                    and keyword not in hits):
                hits.append(keyword)
    return hits


def panel_ocr_hit(lines) -> bool:
    """OCR 行是否命中面板页识别关键字（任一）。"""
    return bool(panel_ocr_keywords(lines))


def panel_at_top_ocr(lines) -> bool:
    """OCR 行是否显示面板第一屏：标题「赚钱任务」只在第一屏出现。

    滚下去后标题栏变成「金币收益 … 现金收益 … 返回顶部」，「金币收益 /
    现金收益」吸顶常驻，不能用来判是否回顶。
    """
    keyword = normalize_match_text(config.EARN_PANEL_TOP_OCR_KEYWORD)
    return any(keyword in normalize_match_text(getattr(line, "text", "") or "")
               for line in lines or ())


def _screen_signature(screen: Screen) -> tuple:
    """可见节点指纹：数字归一化后比较，用于判断面板是否还能滑。"""
    parts = []
    for node in getattr(screen, "nodes", ()) or ():
        if not node.bounds or node.area <= 0:
            continue
        parts.append((node.bounds, _DIGITS_RE.sub("#", node.desc or ""),
                      _DIGITS_RE.sub("#", node.text or "")))
    return tuple(sorted(parts))


class EarnModule(BaseModule):
    id = ModuleId.EARN
    priority = 60

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not home.panel_visible(screen):
            return None
        signals = [f"activity:{screen.activity}"]
        if home.panel_overlay_bounds(screen) is not None:
            signals.append("overlay:root_view")
        else:
            signals.append("desc:signin_countdown")
        return ModuleMatch(self.id, 80, signals)

    def leave_step(self, nav) -> bool:
        """关面板/浮层：返回键实测有效，且不会退出应用。"""
        nav.device.press_back()
        time.sleep(1.2)
        return True


class EarnView:
    """赚钱任务面板门面：打开、回顶、读行、点击与浮层关闭。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.overlays = overlays
        self._engine = None
        self._engine_loaded = False

    # ---------- OCR ----------
    def ocr_engine(self):
        """懒加载 OCR 引擎；未安装依赖时返回 None（由任务判 failed.env）。"""
        if not self._engine_loaded:
            self._engine = default_ocr_engine()
            self._engine_loaded = True
        return self._engine

    def capture(self) -> Screen:
        return Screen.capture(self.device, image=True)

    def ocr_lines(self, screen: Screen = None):
        """返回 OCR 行；OCR 不可用时返回 None（区别于「读到 0 行」）。"""
        engine = self.ocr_engine()
        if engine is None:
            return None
        screen = screen or self.capture()
        image = screen.image
        if image is None:
            try:
                image = screen.ensure_image(self.device)
            except Exception as e:  # 截图失败按「读不到」处理
                log.warning("截图失败，无法 OCR: %s", e)
                return []
        try:
            return list(engine.recognize(image) or ())
        except Exception as e:  # 引擎异常按「读不到」处理
            log.warning("OCR 识别失败: %s", e)
            return []

    # ---------- 页面 ----------
    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    def is_visible(self, screen: Screen = None) -> bool:
        """是否在赚钱任务面板：无障碍覆盖层优先，OCR 关键字兜底。

        面板是自绘 View，标题与收益卡都不进无障碍树；202 实测覆盖层
        root_view 也可能取不到，用 OCR 关键字（赚钱任务 / 金币收益 /
        现金收益）兜底，任一命中即认为在面板页。
        """
        screen = screen or self.snapshot()
        if home.panel_visible(screen):
            return True
        return panel_ocr_hit(self.ocr_lines(screen))

    def is_start_page(self) -> bool:
        """赚钱任务面板是起点页（所有任务的起点/终点）；无需视觉识别。

        导航循环每轮都会调到这里，只走无障碍覆盖层，不做 OCR。
        """
        return home.panel_visible(self.snapshot())

    def at_top(self, screen: Screen = None) -> bool:
        """面板是否停在第一屏：无障碍描述（201）或 OCR 标题「赚钱任务」（202）。"""
        screen = screen or self.snapshot()
        if home.panel_at_top(screen):
            return True
        return panel_at_top_ocr(self.ocr_lines(screen))

    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        """回到赚钱任务面板第一屏（所有任务的起点/终点）：面板可见并回顶。"""
        if not self.nav.ensure(ModuleId.EARN, timeout=timeout,
                               restarts=restarts):
            return False
        self.scroll_to_top()
        return self.is_visible()

    def scroll_down(self) -> None:
        width, height = self.device.window_size()
        self.device.swipe(
            int(width * 0.5), int(height * config.EARN_PANEL_SCROLL_FROM_RATIO),
            int(width * 0.5), int(height * config.EARN_PANEL_SCROLL_TO_RATIO),
            0.3)

    def scroll_to_top(self, times: int = None) -> bool:
        """面板回顶到第一屏：一直下拉到顶部锚点可见或画面不再变化。"""
        if not self.is_visible():
            return False
        limit = (config.EARN_PANEL_SCROLL_TOP_MAX if times is None
                 else max(1, times))
        screen = self.snapshot()
        if self.at_top(screen):
            return True
        width, height = self.device.window_size()
        prev = _screen_signature(screen)
        for _ in range(limit):
            self.device.swipe(
                int(width * 0.5),
                int(height * config.EARN_PANEL_SCROLL_TO_RATIO),
                int(width * 0.5),
                int(height * config.EARN_PANEL_SCROLL_FROM_RATIO), 0.3)
            time.sleep(0.5)
            screen = self.snapshot()
            if self.at_top(screen):
                return True
            sig = _screen_signature(screen)
            if sig and sig == prev:
                return True   # 画面不再变化：已到物理顶部（或滑不动）
            prev = sig
        log.warning("面板回顶达到上限 %d 次仍未确认到第一屏", limit)
        return False

    # ---------- 行定位 ----------
    def find_row(self, task_key: str, screen: Screen = None) -> EarnRow | None:
        """只读：当前屏按任务键查行（不滑动、不点击）。"""
        screen = screen or self.capture()
        lines = self.ocr_lines(screen)
        if not lines:
            return None
        for row in rows_from_ocr(lines, self.device.window_size()):
            if row.key == task_key:
                return row
        return None

    def locate_row(self, task_key: str,
                   state_fn: Callable[[EarnRow], str],
                   max_swipes: int = None,
                   interval: float = None) -> RowLookup:
        """回顶后逐屏下滑查行，并返回状态分类结果。"""
        max_swipes = (config.EARN_PANEL_SCAN_SWIPES
                      if max_swipes is None else max(0, max_swipes))
        interval = (config.EARN_PANEL_SCROLL_INTERVAL
                    if interval is None else max(0.0, interval))
        self.scroll_to_top()
        pages = 0
        last_signature = None
        moved = True
        for index in range(max_swipes + 1):
            screen = self.capture()
            pages += 1
            if not home.panel_visible(screen):
                return RowLookup("left", pages=pages)
            lines = self.ocr_lines(screen)
            if lines is None:
                return RowLookup("no_ocr", pages=pages)
            for row in rows_from_ocr(lines, self.device.window_size()):
                if row.key == task_key:
                    return RowLookup(state_fn(row), row=row, pages=pages)
            signature = _screen_signature(screen)
            moved = signature != last_signature
            last_signature = signature
            if index >= max_swipes or not moved:
                break
            self.scroll_down()
            time.sleep(interval)
        return RowLookup("not_found", pages=pages,
                         reached_bottom=not moved or pages > max_swipes)

    def click_row(self, row: EarnRow) -> None:
        """点右侧按钮（无按钮时点标题）。"""
        bounds = row.button_bounds or row.title_bounds
        x1, y1, x2, y2 = bounds
        log.info("点击「%s」@ %s", row.button_text or row.title,
                 (int((x1 + x2) / 2), int((y1 + y2) / 2)))
        self.device.tap((x1 + x2) // 2, (y1 + y2) // 2)

    # ---------- 浮层 ----------
    def wait_signin_popup(self, timeout: float = None) -> str:
        """等签到浮层文案；返回命中的文案，超时返回空串。"""
        timeout = (config.SIGNIN_POPUP_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            screen = self.capture()
            for line in self.ocr_lines(screen) or ():
                text = (line.text or "").strip()
                for hint in config.SIGNIN_POPUP_HINTS:
                    if hint in text:
                        return text
            if time.time() >= deadline:
                return ""
            time.sleep(config.SIGNIN_POPUP_POLL)

    def close_popup(self, timeout: float = None) -> bool:
        """按一次返回键关闭浮层（实测不会退出面板），并确认仍在本应用内。"""
        if self.snapshot().pkg != config.APP_PACKAGE:
            return False
        self.device.press_back()
        time.sleep(1.2)
        return self.snapshot().pkg == config.APP_PACKAGE

    # ---------- 「立即领取」奖励弹窗（看视频任务）----------
    def watch_popup_lines(self, screen: Screen = None):
        """当前 OCR 行；领取弹窗标题命中时返回全部行，否则返回空列表。"""
        lines = self.ocr_lines(screen)
        if not lines:
            return []
        for line in lines:
            text = (line.text or "").strip()
            if any(hint in text for hint in config.WATCH_POPUP_HINTS):
                return list(lines)
        return []

    def wait_watch_popup(self, timeout: float = None) -> str:
        """等「恭喜获得看视频奖励」领取弹窗；返回命中的标题，超时返回空串。"""
        timeout = (config.WATCH_POPUP_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            lines = self.watch_popup_lines()
            if lines:
                for line in lines:
                    text = (line.text or "").strip()
                    if any(hint in text for hint in config.WATCH_POPUP_HINTS):
                        return text
            if time.time() >= deadline:
                return ""
            time.sleep(config.WATCH_POPUP_POLL)

    def wait_watch_popup_gone(self, timeout: float = None) -> bool:
        """等领取弹窗消失（OCR 不再命中弹窗标题）。"""
        timeout = (config.WATCH_POPUP_CLOSE_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            if not self.watch_popup_lines():
                return True
            if time.time() >= deadline:
                return False
            time.sleep(config.WATCH_POPUP_POLL)

    def tap_popup_accept(self, screen: Screen = None) -> bool:
        """点领取弹窗的「开心收下」（只认整行文案，不点「看广告再赚N」）。"""
        target = {normalize_match_text(t)
                  for t in config.WATCH_POPUP_ACCEPT_TEXTS}
        for line in self.watch_popup_lines(screen) or ():
            if normalize_match_text(line.text or "") not in target:
                continue
            x1, y1, x2, y2 = line.bounds
            point = ((x1 + x2) // 2, (y1 + y2) // 2)
            log.info("点击「%s」@ %s", line.text.strip(), point)
            self.device.tap(*point)
            time.sleep(config.WATCH_POPUP_CLOSE_TIMEOUT)
            return True
        log.warning("领取弹窗里没有「%s」按钮",
                    "/".join(config.WATCH_POPUP_ACCEPT_TEXTS))
        return False
