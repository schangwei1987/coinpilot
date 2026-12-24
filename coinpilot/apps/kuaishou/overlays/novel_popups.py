# -*- coding: utf-8 -*-
"""小说页阻断弹窗守卫（Novel Popup Guard）。

规则驱动「识别 → 关闭 → 验证」：

1. **识别**（``detect``）：按规则表顺序匹配 XML。
   - ``title_anchors``：弹窗独有标题文案（任一命中；只在短文本节点里找，
     并排除小说正文 RID，避免正文里出现同样的词误判）；
   - ``confirm_texts`` / ``confirm_rids``：确认按钮文案 / resource-id。
     配了确认按钮的规则必须能找到按钮节点才算命中；只配标题的规则用于
     自绘弹窗（走关闭 X / 坐标兜底）。
2. **关闭**（``dismiss``）：按规则 ``close`` 声明的策略顺序尝试，
   每次动作后轮询验证弹窗是否消失，没消失就换下一个策略：
   ``confirm`` / ``positive_rid`` / ``label`` / ``anonymous`` /
   ``relative_tap`` / ``back``（默认禁用，仅 ``back_safe=True`` 且按完
   仍在小说页才允许）。
3. **清理**（``clear``）：连续处理叠在页面上的多个弹窗，直到没有命中
   弹窗、超时或超过轮次上限；失败时记录事故现场（如果传入了 recorder）。

新增弹窗只需在 ``DEFAULT_NOVEL_POPUP_RULES`` 增加一条 ``NovelPopupRule``，
不需要改流程代码。``template`` 字段为后续视觉模板识别预留，当前版本只用
XML 规则 + 坐标兜底。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Screen

log = logging.getLogger(__name__)

_SHORT_LABEL_MAX = 40


@dataclass(frozen=True)
class NovelPopupRule:
    """一个小说页弹窗的声明式规则。"""

    key: str
    title_anchors: tuple[str, ...] = ()
    confirm_texts: tuple[str, ...] = ()
    confirm_rids: tuple[str, ...] = ()
    close: tuple[str, ...] = ("confirm",)
    relative_tap: tuple[float, float] | None = None
    template: str | None = None          # 预留：自绘弹窗视觉模板
    back_safe: bool = False
    enabled: bool = True
    priority: int = 100

    def matches_xml(self, screen: Screen) -> bool:
        """只读判断当前快照是否命中该弹窗规则。"""
        if screen.pkg != config.APP_PACKAGE:
            return False
        has_confirm = bool(self.confirm_texts or self.confirm_rids)
        if not self.title_anchors and not has_confirm:
            return False
        if self.title_anchors:
            labels = _short_labels(screen)
            if not any(anchor in labels for anchor in self.title_anchors):
                return False
        if has_confirm:
            return find_confirm_node(screen, self) is not None
        return True


@dataclass(frozen=True)
class NovelPopupMatch:
    """一次检测命中的弹窗。"""

    rule: NovelPopupRule
    source: str = "xml"
    confirm_bounds: tuple[int, int, int, int] | None = None

    @property
    def key(self) -> str:
        return self.rule.key


def _short_labels(screen: Screen) -> set[str]:
    """界面短文案集合（排除小说正文/简介，避免正文词误当弹窗锚点）。"""
    labels = set()
    for node in screen.nodes:
        if node.rid in config.NOVEL_CONTENT_RIDS:
            continue
        label = (node.text or node.desc).strip()
        if label and len(label) <= _SHORT_LABEL_MAX:
            labels.add(label)
    return labels


def find_confirm_node(screen: Screen, rule: NovelPopupRule):
    """规则命中的确认按钮节点（优先 resource-id，其次文案）。"""
    if screen is None:
        return None
    for node in screen.nodes:
        if not node.bounds:
            continue
        if rule.confirm_rids and node.rid in rule.confirm_rids:
            return node
    for node in screen.nodes:
        if not node.bounds:
            continue
        label = (node.text or node.desc).strip()
        if rule.confirm_texts and label in rule.confirm_texts:
            return node
    return None


def _find_by_text(screen: Screen, texts):
    if screen is None or not texts:
        return None
    for node in screen.nodes:
        if not node.bounds:
            continue
        label = (node.text or node.desc).strip()
        if label in texts:
            return node
    return None


def _find_by_rid(screen: Screen, rids):
    if screen is None or not rids:
        return None
    for node in screen.nodes:
        if node.bounds and node.rid in rids:
            return node
    return None


DEFAULT_NOVEL_POPUP_RULES = (
    # 首次进入小说频道的公告弹窗：标题「内容公示」+ 确认按钮「我知道了」
    # （系统 AlertDialog，确认按钮 rid 为 com.kuaishou.nebula:id/positive）。
    # relative_tap 为 1080x2340 下确认按钮 [120,1551][960,1695] 的中心。
    NovelPopupRule(
        key="content_notice",
        title_anchors=(config.NOVEL_POPUP_CONTENT_NOTICE_TITLE,),
        confirm_texts=config.NOVEL_POPUP_CONTENT_NOTICE_CONFIRM_TEXTS,
        confirm_rids=(config.NOVEL_POPUP_POSITIVE_RID,),
        close=("confirm", "positive_rid", "relative_tap"),
        relative_tap=(0.5, 0.694),
    ),
)


class NovelPopupGuard:
    """小说页阻断弹窗的检测 + 关闭 + 验证。"""

    key = "novel_popups"

    def __init__(self, device, close_button=None, rules=None,
                 incident=None):
        self.device = device
        if close_button is None:
            from .close_button import CloseButtonOverlay
            close_button = CloseButtonOverlay(device)
        self.close_button = close_button
        rules = DEFAULT_NOVEL_POPUP_RULES if rules is None else rules
        self.rules = tuple(sorted(rules, key=lambda r: r.priority))
        self.incident = incident
        self.last_cleared: list[str] = []
        self.last_cleared_count = 0
        self._back_disabled: set[str] = set()

    # ---------- 识别 ----------
    def detect(self, screen: Screen = None) -> NovelPopupMatch | None:
        """只读检查当前快照是否命中弹窗规则。"""
        if screen is None:
            screen = self._snapshot()
        if screen is None:
            return None
        for rule in self.rules:
            if not rule.enabled:
                continue
            if rule.matches_xml(screen):
                node = find_confirm_node(screen, rule)
                return NovelPopupMatch(
                    rule, "xml", node.bounds if node is not None else None)
        return None

    # ---------- 关闭 ----------
    def dismiss(self, match_or_screen=None) -> bool:
        """按规则策略顺序关闭一个弹窗；点击后必须验证弹窗消失。"""
        match = match_or_screen
        if match is None or isinstance(match, Screen):
            match = self.detect(match)
        if match is None:
            return False
        rule = match.rule
        for strategy in rule.close:
            if strategy == "back":
                if not rule.back_safe or rule.key in self._back_disabled:
                    continue
            if strategy == "relative_tap" and not rule.relative_tap:
                continue

            screen = self._snapshot()
            if not self._perform(strategy, match, screen):
                continue

            time.sleep(config.NOVEL_POPUP_CLICK_WAIT)

            if strategy == "back" and not self._still_on_novel_page():
                self._back_disabled.add(rule.key)
                log.warning("返回键关闭小说弹窗「%s」后离开了小说页，"
                            "后续禁用 back 策略", rule.key)
                continue

            if self._wait_gone(match):
                log.info("小说弹窗「%s」已通过策略 %s 关闭",
                         rule.key, strategy)
                return True
            log.warning("小说弹窗「%s」策略 %s 点击后仍存在，尝试下一策略",
                        rule.key, strategy)
        return False

    def _perform(self, strategy: str, match: NovelPopupMatch, screen) -> bool:
        """执行单个关闭策略；返回是否真的发出了动作。"""
        rule = match.rule
        try:
            if strategy == "confirm":
                node = _find_by_text(screen, rule.confirm_texts)
                if node is None:
                    return False
                label = (node.text or node.desc).strip()
                log.info("  点击弹窗确认按钮「%s」@ %s", label, node.bounds)
                self.device.click_bounds(node.bounds)
                return True

            if strategy == "positive_rid":
                node = _find_by_rid(screen, rule.confirm_rids)
                if node is None:
                    return False
                label = (node.text or node.desc).strip()
                log.info("  点击弹窗确认控件「%s」(%s) @ %s",
                         label, node.rid.split("/")[-1], node.bounds)
                self.device.click_bounds(node.bounds)
                return True

            if strategy == "label":
                if screen is None:
                    return False
                cand = self.close_button.find(
                    screen=screen, kinds=("close_view", "label"))
                if cand is None:
                    return False
                self.close_button.click(cand)
                return True

            if strategy == "anonymous":
                if screen is None:
                    return False
                cand = self.close_button.find(
                    screen=screen, kinds=("anonymous",))
                if cand is None:
                    return False
                self.close_button.click(cand)
                return True

            if strategy == "relative_tap":
                if not rule.relative_tap:
                    return False
                w, h = self.device.window_size()
                xr, yr = rule.relative_tap
                x, y = int(round(w * xr)), int(round(h * yr))
                log.info("  点击弹窗相对坐标 (%d, %d)", x, y)
                self.device.tap(x, y)
                return True

            if strategy == "back":
                log.info("  按返回键关闭弹窗「%s」", rule.key)
                self.device.press_back()
                return True
        except Exception as e:
            log.debug("小说弹窗关闭策略 %s 执行失败（忽略）: %s", strategy, e)
        return False

    def _wait_gone(self, match: NovelPopupMatch) -> bool:
        """点击后轮询验证弹窗是否消失。"""
        return timing.wait_until(
            lambda: not self._still_visible(match),
            config.NOVEL_POPUP_VERIFY_TIMEOUT,
            interval=config.NOVEL_POPUP_POLL_INTERVAL,
            desc=f"等待小说弹窗 {match.key} 消失")

    def _still_visible(self, match: NovelPopupMatch) -> bool:
        screen = self._snapshot()
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return False
        return match.rule.matches_xml(screen)

    def _still_on_novel_page(self) -> bool:
        """受保护返回键的前后校验：包名不变且仍在小说页。"""
        screen = self._snapshot()
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return False
        from ..modules.novel import is_novel_page
        try:
            return is_novel_page(screen)
        except Exception:
            return False

    # ---------- 清理 ----------
    def clear(self, screen: Screen = None, timeout: float = None,
              max_rounds: int = None, incident=None) -> bool:
        """关闭当前页面上的阻断弹窗，直到没有命中弹窗或失败。

        返回 True 表示当前已无命中弹窗（包括本来就没有）；False 表示存在
        弹窗但所有策略都没关掉、超时或超过连续弹窗上限。
        """
        timeout = (config.NOVEL_POPUP_CLEAR_TIMEOUT
                   if timeout is None else timeout)
        max_rounds = (config.NOVEL_POPUP_MAX_ROUNDS
                      if max_rounds is None else max_rounds)
        self.last_cleared = []
        self.last_cleared_count = 0
        deadline = time.time() + timeout
        while True:
            screen = screen or self._snapshot()
            if screen is None:
                log.warning("小说弹窗清理无法采集屏幕快照")
                return False
            match = self.detect(screen)
            if match is None:
                return True
            if time.time() > deadline:
                log.warning("小说弹窗清理超时（%.1fs）", timeout)
                self._capture_unresolved(match, "清理超时", incident)
                return False
            if len(self.last_cleared) >= max_rounds:
                log.warning("连续关闭 %d 个弹窗后仍有新弹窗「%s」",
                            max_rounds, match.key)
                self._capture_unresolved(match, "连续弹窗超过上限",
                                         incident)
                return False

            log.info("检测到小说弹窗「%s」（来源：%s）",
                     match.key, match.source)
            if not self.dismiss(match):
                log.warning("小说弹窗「%s」无法关闭", match.key)
                self._capture_unresolved(match, "所有关闭策略失败",
                                         incident)
                return False
            self.last_cleared.append(match.key)
            self.last_cleared_count = len(self.last_cleared)
            log.info("已关闭小说弹窗「%s」（本轮第 %d 个）",
                     match.key, self.last_cleared_count)
            screen = None

    # ---------- 事故现场 ----------
    def _capture_unresolved(self, match: NovelPopupMatch, reason: str,
                            incident=None) -> None:
        recorder = incident or self.incident
        if recorder is None:
            return
        extra = {
            "popup_key": match.key,
            "popup_source": match.source,
            "strategies": list(match.rule.close),
            "back_safe": match.rule.back_safe,
        }
        try:
            path = recorder.capture(
                f"小说弹窗无法关闭: {reason}",
                task="novel_popup",
                extra=extra)
            log.info("已保存小说弹窗事故现场: %s", path)
        except Exception as e:
            log.warning("保存小说弹窗事故现场失败（忽略）: %s", e)

    def _snapshot(self):
        try:
            return Screen.capture(self.device)
        except Exception as e:
            log.debug("小说弹窗守卫采集快照失败（忽略）: %s", e)
            return None
