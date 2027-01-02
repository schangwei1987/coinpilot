# -*- coding: utf-8 -*-
"""
抖音极速版「天天预约领金币」页（H5，BulletContainerActivity）门面。

入口
    赚钱任务面板「预约领金币 / 领金币 / 明日0点领金币」行的右侧按钮
    （去预约 / 去领取 / 已预约）点开本页；页面仍是抖音包
    （``com.ss.android.ugc.aweme.lite``）里的
    ``com.ss.android.ugc.aweme.bullet.ui.BulletContainerActivity``。

定位口径（2027-01-01 201/202 实测）
    - 关键按钮在无障碍 content-desc 里（都不可点击，点击走坐标）：
      ``立即预约领取`` / ``直接领`` / ``继续预约明日金币`` / ``开心收下`` /
      ``金币领取成功``；领取页的 ``看视频10秒领`` 被拆成
      ``看视频`` + ``10`` + ``秒`` + ``领`` 四段，用 OCR 整行更稳；
    - 「恭喜预约成功 / 记得明日来领奖励 / 不用提醒我也能来」弹窗**不在**
      无障碍树里，只能 OCR；只点「不用提醒我也能来」（不点「提醒我来领」，
      避免系统通知权限弹窗）；
    - 预约成功后页面（和面板行）出现「已预约，HH:MM:SS后可领取」，无障碍树
      里有倒计时 desc（``HH:MM:SS``），可作免 OCR 的成功判据；
    - 预约成功后随机追加广告类弹窗（惊喜奖励 / 团购限时低价），不点其中按钮，
      回面板时随页面一起丢弃（返回键退出本页一次即回赚钱任务面板）。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..task_matching import normalize_match_text
from . import home
from .ids import ModuleId
from .... import timing
from ....modules.base import BaseModule, ModuleMatch
from ....ocr import default_ocr_engine
from ....screen import Screen

log = logging.getLogger(__name__)

_COUNTDOWN_RE = re.compile(r"^\d{1,2}:\d{2}:\d{2}$")


def _labels(screen: Screen) -> set[str]:
    return home.labels_of(screen)


def is_reserve_page(screen: Screen) -> bool:
    """是否停在「天天预约领金币」H5 页（只读，只看无障碍树）。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    activity = screen.activity or ""
    if config.RESERVE_PAGE_ACTIVITY_HINT not in activity:
        return False
    labels = _labels(screen)
    return any(text in labels for text in config.RESERVE_PAGE_DESC_TEXTS)


class ReserveModule(BaseModule):
    id = ModuleId.RESERVE
    priority = 70

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_reserve_page(screen):
            return None
        return ModuleMatch(self.id, 70, [
            f"activity:{screen.activity}",
            "desc:reserve_page",
        ])

    def leave_step(self, nav) -> bool:
        """返回键一次即回赚钱任务面板（实测 201/202）。"""
        nav.device.press_back()
        time.sleep(1.2)
        return True


class ReserveView:
    """预约页门面：页面状态、按钮点击、弹窗确认与关闭。"""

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
            image = screen.ensure_image(self.device)
        try:
            return list(engine.recognize(image) or ())
        except Exception as e:  # 引擎异常按「读不到」处理
            log.warning("OCR 识别失败: %s", e)
            return []

    # ---------- 页面 ----------
    def snapshot(self) -> Screen:
        return self.nav.snapshot()

    def is_visible(self, screen: Screen = None) -> bool:
        return is_reserve_page(screen or self.snapshot())

    def page_state(self, screen: Screen = None) -> str:
        """页面状态：reserved / reserve_ready / claim_ready / unknown。

        注意顺序：已预约态的无障碍树里仍有「直接领 / 看视频」按钮 desc，
        必须先判倒计时 desc；初始态（未预约）也有「直接领 / 看视频10秒领」，
        所以「立即预约领取」先于「直接领」。「领取金币」是 2027-01-02 201
        新领取页变体（单个主按钮）的 desc。
        """
        screen = screen or self.snapshot()
        labels = _labels(screen)
        if any(_COUNTDOWN_RE.match(label) for label in labels):
            return "reserved"
        if config.RESERVE_CONFIRM_TEXT in labels:
            return "reserve_ready"
        if config.CLAIM_DIRECT_TEXT in labels:
            return "claim_ready"
        if config.CLAIM_BUTTON_TEXT in labels:
            return "claim_ready"
        return "unknown"

    def wait_page(self, timeout: float = None) -> bool:
        timeout = (config.EARN_PANEL_ENTER_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        return timing.wait_until(
            lambda: is_reserve_page(self.snapshot()), timeout, interval=0.5,
            desc="等待天天预约领金币页")

    # ---------- 无障碍按钮 ----------
    def desc_bounds(self, label: str, screen: Screen = None):
        """按 content-desc 找节点 bounds：精确优先，包含兜底。"""
        screen = screen or self.snapshot()
        fallback = None
        for node in getattr(screen, "nodes", ()) or ():
            desc = (node.desc or "").strip()
            if not desc or node.bounds is None:
                continue
            if desc == label:
                return node.bounds
            if fallback is None and label in desc:
                fallback = node.bounds
        return fallback

    def tap_desc(self, label: str, screen: Screen = None) -> bool:
        bounds = self.desc_bounds(label, screen)
        if bounds is None:
            return False
        x1, y1, x2, y2 = bounds
        log.info("点击预约页「%s」@ %s", label,
                 ((x1 + x2) // 2, (y1 + y2) // 2))
        self.device.click_bounds(bounds)
        return True

    # ---------- OCR 文案 ----------
    def find_ocr(self, contains: str, screen: Screen = None):
        screen = screen or self.capture()
        for line in self.ocr_lines(screen) or ():
            if contains in (line.text or ""):
                return line
        return None

    def _find_ocr_exact(self, texts, screen: Screen = None):
        """整行文案匹配（归一化后相等），避免误点长文案里的关键字。"""
        wanted = {normalize_match_text(t) for t in texts}
        screen = screen or self.capture()
        for line in self.ocr_lines(screen) or ():
            if normalize_match_text(line.text or "") in wanted:
                return line
        return None

    def tap_ocr(self, contains: str, screen: Screen = None) -> bool:
        line = self.find_ocr(contains, screen)
        if line is None:
            return False
        log.info("点击预约页「%s」@ %s", line.text, line.center)
        self.device.tap(*line.center)
        return True

    # ---------- 动作按钮 ----------
    def tap_confirm_reserve(self, screen: Screen = None) -> bool:
        """点「立即预约领取」：无障碍 desc 优先，OCR 兜底。"""
        if self.tap_desc(config.RESERVE_CONFIRM_TEXT, screen):
            return True
        return self.tap_ocr(config.RESERVE_CONFIRM_TEXT, screen)

    def tap_claim_direct(self, screen: Screen = None) -> bool:
        """点「直接领」：无障碍 desc 优先，OCR 兜底。"""
        if self.tap_desc(config.CLAIM_DIRECT_TEXT, screen):
            return True
        return self.tap_ocr(config.CLAIM_DIRECT_TEXT, screen)

    def tap_claim_video(self, screen: Screen = None) -> bool:
        """点「看视频10秒领」：OCR 整行优先，无障碍 desc「看视频」兜底。"""
        line = self.find_ocr(config.CLAIM_VIDEO_TEXT, screen)
        if line is not None:
            log.info("点击预约页「%s」@ %s", line.text, line.center)
            self.device.tap(*line.center)
            return True
        bounds = self.desc_bounds(config.CLAIM_VIDEO_KEY, screen)
        if bounds is None:
            return False
        x1, y1, x2, y2 = bounds
        point = ((x1 + x2) // 2, (y1 + y2) // 2)
        log.info("点击预约页「%s」@ %s", config.CLAIM_VIDEO_KEY, point)
        self.device.tap(*point)
        return True

    def tap_claim_button(self, screen: Screen = None) -> bool:
        """点新领取页变体的「领取金币」主按钮：a11y desc 优先，OCR 整行兜底。

        2027-01-02 201 实测：该页只有「领取金币」一个主按钮（上方「看视频
        奖金 N金币」），desc 同名；OCR 整行匹配，避免误点「今日领取金币」
        这类进度文案。
        """
        if self.tap_desc(config.CLAIM_BUTTON_TEXT, screen):
            return True
        line = self._find_ocr_exact((config.CLAIM_BUTTON_TEXT,), screen)
        if line is None:
            return False
        log.info("点击预约页「%s」@ %s", line.text, line.center)
        self.device.tap(*line.center)
        return True

    def tap_continue_reserve(self, screen: Screen = None) -> bool:
        """点领奖弹窗里的「继续预约明日金币」：无障碍 desc 优先，OCR 兜底。"""
        if self.tap_desc(config.CLAIM_CONTINUE_RESERVE_TEXT, screen):
            return True
        return self.tap_ocr(config.CLAIM_CONTINUE_RESERVE_TEXT, screen)

    # ---------- 确认与弹窗 ----------
    def dismiss_reserve_popup(self, timeout: float = None) -> bool:
        """关闭「恭喜预约成功」弹窗：点 OCR「不用提醒我也能来」。"""
        line = self.find_ocr(config.RESERVE_NO_REMIND_KEY)
        if line is None:
            return False
        log.info("点击「%s」@ %s（不设领奖提醒）", line.text, line.center)
        self.device.tap(*line.center)
        time.sleep(1.2)
        return True

    def wait_reserve_success(self, timeout: float = None,
                             progress=None) -> str:
        """等预约成功：无障碍倒计时 desc（HH:MM:SS）或 OCR「恭喜预约成功」。

        返回命中证据（如 ``countdown:02:51:12`` / 弹窗文案），超时返回空串。
        """
        timeout = (config.RESERVE_POPUP_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        while True:
            screen = self.capture()
            for label in _labels(screen):
                if _COUNTDOWN_RE.match(label):
                    return f"countdown:{label}"
            for line in self.ocr_lines(screen) or ():
                text = (line.text or "").strip()
                for hint in config.RESERVE_SUCCESS_TEXTS:
                    if hint in text:
                        return text
            if time.time() >= deadline:
                return ""
            if callable(progress):
                progress("等待预约成功确认")
            time.sleep(config.RESERVE_POPUP_POLL)

    def claim_success_text(self, screen: Screen = None) -> str:
        """领奖成功证据：无障碍 desc 或 OCR 里的「金币领取成功」/「继续预约明日金币」。"""
        screen = screen or self.capture()
        labels = _labels(screen)
        for hint in config.CLAIM_SUCCESS_TEXTS:
            if hint in labels:
                return hint
        if config.CLAIM_CONTINUE_RESERVE_TEXT in labels:
            return config.CLAIM_CONTINUE_RESERVE_TEXT
        for line in self.ocr_lines(screen) or ():
            text = (line.text or "").strip()
            for hint in config.CLAIM_SUCCESS_TEXTS:
                if hint in text:
                    return text
            if config.CLAIM_CONTINUE_RESERVE_TEXT in text:
                return text
        return ""

    def wait_claim_success(self, timeout: float = None, tap_reward: bool = False,
                           progress=None) -> str:
        """等领奖成功；``tap_reward=True`` 时遇到整行「领取奖励 / 开心收下」点一次。

        视频领取（看视频10秒领）可能先出现视频页/奖励确认按钮，这里统一轮询：
        先判成功证据，再按需点一次奖励确认按钮。超时返回空串。
        """
        timeout = (config.RESERVE_POPUP_TIMEOUT if timeout is None
                   else max(0.0, timeout))
        deadline = time.time() + timeout
        tapped_reward = False
        while True:
            screen = self.capture()
            evidence = self.claim_success_text(screen)
            if evidence:
                return evidence
            if tap_reward and not tapped_reward:
                line = self._find_ocr_exact(
                    config.CLAIM_REWARD_CONFIRM_TEXTS, screen)
                if line is not None:
                    log.info("点击视频奖励确认「%s」@ %s",
                             line.text, line.center)
                    self.device.tap(*line.center)
                    tapped_reward = True
            if time.time() >= deadline:
                return ""
            if callable(progress):
                progress("等待视频奖励确认")
            time.sleep(config.RESERVE_VIDEO_POLL)
