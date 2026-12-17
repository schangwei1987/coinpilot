# -*- coding: utf-8 -*-
"""福利中心入口弹窗守卫（参考快手 TaskCenterPopupGuard）。

进入福利中心（本应用的起点页）时可能盖一层入口弹窗，背景里的
「福利中心 / 日常任务」文案仍在，导航器容易误判“已到达”，但任务行实际
被遮罩挡住点不了。本模块负责：

1. **识别**：按声明式规则表检测
   - XML 文案锚点（优先用弹窗独有文案，避免命中背景任务行）；
   - 视觉模板（``assets/popups/*.png``，需视觉模块支持 ``match_template``）；
   - 未知遮挡层由调用方注入的 ``unknown_detector`` 判定（首版默认无）。
2. **关闭**：按规则声明的策略顺序尝试，每次动作后必须重新截图/识别验证：
   **仍在福利中心且弹窗消失** 才计成功。
   策略：label / anonymous / visual_x / relative_tap / back（默认禁用，
   仅 ``back_safe=True`` 且按完仍在福利中心才允许）。
3. **收尾**：``clear()`` 支持连续关闭多个弹窗，带轮次与总超时上限。

约束：

- 只在 Navigator 到达起点页（福利中心）时调用，不在任务流程中调用；
- 明确排除签到业务浮层（「连续签到得金币」/「立即签到」/「明日签到可领」），
  避免提前关掉任务要操作的弹窗；
- 未知弹窗不盲点：没有匹配规则的遮挡层只记录日志/事故现场并返回未清除；
- 首版 ``DEFAULT_WELFARE_POPUP_RULES`` 为空（尚无真机确认规则），
  此时守卫等价于空操作。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

from .. import spec as config
from .... import timing
from ....screen import Screen

log = logging.getLogger(__name__)

_ASSET_DIR = (Path(__file__).resolve().parent.parent
              / config.WELFARE_POPUP_TEMPLATE_DIR)


@dataclass(frozen=True)
class PopupRule:
    """一个福利中心入口弹窗的声明式规则。"""

    key: str
    xml_anchors: tuple[str, ...] = ()
    template: str | None = None
    threshold: float = config.WELFARE_POPUP_TEMPLATE_THRESHOLD
    close: tuple[str, ...] = config.WELFARE_POPUP_CLOSE_STRATEGIES
    relative_tap: tuple[float, float] | None = None
    back_safe: bool = False
    enabled: bool = True

    @property
    def template_path(self) -> Path | None:
        if not self.template:
            return None
        path = Path(self.template)
        return path if path.is_absolute() else _ASSET_DIR / path

    def matches_xml(self, screen: Screen) -> bool:
        """XML / 无障碍树里是否出现该弹窗的独有文案锚点。"""
        if not self.xml_anchors:
            return False
        return screen.contains_text(*self.xml_anchors)


# 已知入口弹窗：待真机 --dump-ui / --inspect 采集后再补规则。
# 首版为空，守卫等价于空操作（不盲点，不引入风险）。
DEFAULT_WELFARE_POPUP_RULES: tuple[PopupRule, ...] = ()

# 未知新弹窗：不猜相对坐标、不点视觉 X、也不允许按返回键。
UNKNOWN_POPUP_RULE = PopupRule(
    key="unknown_popup",
    close=(),
)


@dataclass(frozen=True)
class PopupMatch:
    """一次检测命中的弹窗。"""

    rule: PopupRule
    source: str  # xml | template | unknown
    close_bounds: tuple[int, int, int, int] | None = None

    @property
    def key(self) -> str:
        return self.rule.key


def match_xml_rules(screen: Screen,
                    rules=DEFAULT_WELFARE_POPUP_RULES) -> PopupRule | None:
    """只读检查 XML 锚点命中的弹窗规则（不截图）。"""
    for rule in rules:
        if rule.enabled and rule.matches_xml(screen):
            return rule
    return None


def is_signin_modal(screen: Screen) -> bool:
    """是否签到业务浮层（「连续签到得金币」/「立即签到」/「明日签到可领」）。

    入口弹窗守卫必须跳过这类浮层，避免提前关掉任务要操作的弹窗。
    """
    xml = getattr(screen, "xml", "") or ""
    for hint in config.WELFARE_POPUP_EXCLUDED_HINTS:
        if hint and hint in xml:
            return True
    for node in getattr(screen, "nodes", ()) or ():
        text = (getattr(node, "text", "") or "").strip()
        if (getattr(node, "clickable", False)
                and getattr(node, "bounds", None)
                and text.startswith(config.SIGNIN_CONFIRM_TEXT)):
            return True
    return False


def _labeled_close(screen: Screen):
    """XML 可读的关闭控件（文案/描述为关闭/跳过/×）。"""
    labels = set(config.WELFARE_POPUP_CLOSE_LABELS)
    candidates = []
    for node in getattr(screen, "nodes", ()) or ():
        if not node.clickable or not node.bounds:
            continue
        text = (node.text or "").strip()
        desc = (node.desc or "").strip()
        if text in labels or desc in labels:
            candidates.append(node)
    if not candidates:
        return None
    return min(candidates, key=lambda n: (n.bounds[1], -n.bounds[2]))


def _anonymous_close(screen: Screen, window_size):
    """右上方无文案的可点击 Image（关闭 X）。"""
    w, h = window_size
    for node in getattr(screen, "nodes", ()) or ():
        if not node.clickable or not node.bounds:
            continue
        if node.text or node.desc or node.rid:
            continue
        if "Image" not in (node.cls or ""):
            continue
        x1, y1, _, _ = node.bounds
        if x1 < w * config.WELFARE_POPUP_CLOSE_X_RATIO_MIN:
            continue
        if y1 > h * config.WELFARE_POPUP_CLOSE_Y_RATIO_MAX:
            continue
        return node
    return None


class WelfarePopupGuard:
    """福利中心入口弹窗的检测 + 关闭 + 验证。"""

    key = "home_popups"

    def __init__(self, device, rules=None, incident=None, vision_module=None,
                 unknown_detector=None):
        self.device = device
        self.rules = tuple(
            DEFAULT_WELFARE_POPUP_RULES if rules is None else rules)
        self.incident = incident
        self._vision = vision_module
        self.unknown_detector = unknown_detector
        self.last_cleared_count = 0
        self._back_disabled: set[str] = set()

    # ---------- 检测 ----------
    def detect(self, screen: Screen = None,
               visual: bool = True) -> PopupMatch | None:
        """检测当前快照是否有福利中心入口弹窗。"""
        if not self.rules and self.unknown_detector is None:
            # 首版没有确认规则：等价空操作，避免无谓截图/误判。
            return None
        screen = screen or Screen.capture(self.device)
        if screen.pkg and screen.pkg != config.APP_PACKAGE:
            return None
        if is_signin_modal(screen):
            return None

        rule = match_xml_rules(screen, self.rules)
        if rule is not None:
            return PopupMatch(rule, "xml")

        if visual:
            template_rule = self._match_template_rule(screen)
            if template_rule is not None:
                return PopupMatch(template_rule, "template")

        if self.unknown_detector is not None:
            try:
                if self.unknown_detector(screen):
                    return PopupMatch(UNKNOWN_POPUP_RULE, "unknown")
            except Exception as e:
                log.debug("福利中心弹窗未知遮挡层判定失败（忽略）: %s", e)
        return None

    def _match_template_rule(self, screen: Screen) -> PopupRule | None:
        matcher = getattr(self._vision, "match_template", None)
        if matcher is None:
            return None
        image = None
        for rule in self.rules:
            if not rule.enabled:
                continue
            path = rule.template_path
            if path is None or not path.exists():
                continue
            try:
                if image is None:
                    image = screen.ensure_image(self.device)
                if matcher(image, str(path), rule.threshold):
                    log.debug("福利中心弹窗模板命中: %s", rule.key)
                    return rule
            except Exception as e:
                log.debug("福利中心弹窗模板匹配失败（%s）: %s", rule.key, e)
        return None

    # ---------- 关闭 ----------
    def clear(self, screen: Screen = None, timeout: float = None,
              settle: float = None, visual: bool = True,
              incident=None, max_rounds: int = None) -> bool:
        """关闭福利中心上的入口弹窗，直到没有阻塞弹窗或失败。

        返回 True 表示当前已无阻塞弹窗（可能本来就无弹窗）；
        False 表示存在弹窗但未清除（未知弹窗/所有策略失败/离开福利中心）。
        """
        self.last_cleared_count = 0
        if not self.rules and self.unknown_detector is None:
            return True
        timeout = (config.WELFARE_POPUP_CLEAR_TIMEOUT
                   if timeout is None else timeout)
        max_rounds = (config.WELFARE_POPUP_MAX_ROUNDS
                      if max_rounds is None else max_rounds)
        if settle is None:
            settle = config.WELFARE_POPUP_SETTLE

        if settle > 0:
            time.sleep(settle)
            screen = None

        deadline = time.time() + timeout
        while True:
            screen = screen or Screen.capture(self.device)
            match = self.detect(screen, visual=visual)
            if match is None:
                return True
            if time.time() > deadline:
                log.warning("福利中心入口弹窗清理超时（%.1fs）", timeout)
                self._capture_unresolved(match, "清理超时", incident=incident)
                return False
            if self.last_cleared_count >= max_rounds:
                log.warning("连续关闭 %d 个弹窗后仍有新弹窗「%s」",
                            max_rounds, match.key)
                self._capture_unresolved(match, "连续弹窗超过上限",
                                         incident=incident)
                return False

            log.info("检测到福利中心入口弹窗「%s」（来源：%s）",
                     match.key, match.source)
            if match.rule is UNKNOWN_POPUP_RULE or not match.rule.close:
                log.warning("未知福利中心入口弹窗（%s），不盲点，仅记录现场",
                            match.key)
                self._capture_unresolved(match, "未知弹窗，未匹配规则",
                                         incident=incident)
                return False
            if not self._dismiss_match(match):
                log.error("福利中心入口弹窗无法关闭：%s", match.key)
                self._capture_unresolved(match, "所有关闭策略失败",
                                         incident=incident)
                return False
            self.last_cleared_count += 1
            log.info("已关闭福利中心入口弹窗「%s」（本轮第 %d 个）",
                     match.key, self.last_cleared_count)
            screen = None

    def _dismiss_match(self, match: PopupMatch) -> bool:
        """按规则策略顺序尝试关闭，点击后必须验证消失且仍在福利中心。"""
        rule = match.rule
        for strategy in rule.close:
            if strategy == "back":
                if not rule.back_safe or rule.key in self._back_disabled:
                    continue
            if strategy == "relative_tap" and not rule.relative_tap:
                continue

            try:
                screen = Screen.capture(self.device)
            except Exception as e:
                log.debug("弹窗关闭前采集快照失败（忽略）: %s", e)
                screen = None

            if not self._perform(strategy, match, screen):
                continue

            time.sleep(config.WELFARE_POPUP_CLICK_WAIT)

            if not self._still_in_welfare():
                log.warning("弹窗「%s」策略 %s 后离开福利中心",
                            match.key, strategy)
                if strategy == "back":
                    self._back_disabled.add(rule.key)
                return False

            if self._wait_gone(match) and self._still_in_welfare():
                log.info("弹窗「%s」已通过策略 %s 关闭", match.key, strategy)
                return True
            if not self._still_in_welfare():
                log.warning("弹窗「%s」策略 %s 关闭过程中离开福利中心",
                            match.key, strategy)
                if strategy == "back":
                    self._back_disabled.add(rule.key)
                return False
            log.warning("弹窗「%s」策略 %s 点击后仍存在，尝试下一策略",
                        match.key, strategy)
        return False

    def _perform(self, strategy: str, match: PopupMatch, screen) -> bool:
        """执行单个关闭策略；返回是否真的发出了动作。"""
        try:
            if strategy == "label":
                if screen is None:
                    return False
                cand = _labeled_close(screen)
                if cand is None:
                    return False
                log.info("  点击关闭控件「%s」@ %s",
                         cand.text or cand.desc, cand.bounds)
                self.device.click_bounds(cand.bounds)
                return True

            if strategy == "anonymous":
                if screen is None:
                    return False
                cand = _anonymous_close(screen,
                                        self.device.window_size())
                if cand is None:
                    return False
                log.info("  点击右上角关闭 X @ %s", cand.bounds)
                self.device.click_bounds(cand.bounds)
                return True

            if strategy == "visual_x":
                bounds = match.close_bounds
                if bounds is None:
                    finder = getattr(self._vision, "find_close_circle", None)
                    if finder is None or screen is None:
                        return False
                    image = screen.ensure_image(self.device)
                    bounds = finder(image)
                if bounds is None:
                    return False
                log.info("  点击视觉关闭圆 X @ %s", bounds)
                self.device.click_bounds(bounds)
                return True

            if strategy == "relative_tap":
                if not match.rule.relative_tap:
                    return False
                w, h = self.device.window_size()
                xr, yr = match.rule.relative_tap
                x, y = int(round(w * xr)), int(round(h * yr))
                log.info("  点击弹窗相对坐标 X (%d,%d)", x, y)
                self.device.tap(x, y)
                return True

            if strategy == "back":
                log.info("  按返回键关闭弹窗「%s」", match.key)
                self.device.press_back()
                return True
        except Exception as e:
            log.debug("弹窗关闭策略 %s 执行失败（忽略）: %s", strategy, e)
        return False

    def _wait_gone(self, match: PopupMatch) -> bool:
        return timing.wait_until(
            lambda: not self._still_visible(match),
            config.WELFARE_POPUP_VERIFY_TIMEOUT,
            interval=config.WELFARE_POPUP_POLL_INTERVAL,
            desc=f"等待弹窗 {match.key} 消失")

    def _still_visible(self, match: PopupMatch,
                       screen: Screen = None) -> bool:
        screen = screen or Screen.capture(self.device)
        if screen.pkg and screen.pkg != config.APP_PACKAGE:
            return False
        if is_signin_modal(screen):
            return False
        if match.source == "xml":
            return match.rule.matches_xml(screen)
        if match.source == "template":
            matcher = getattr(self._vision, "match_template", None)
            path = match.rule.template_path
            if matcher is None or path is None or not path.exists():
                return False
            try:
                image = screen.ensure_image(self.device)
                return bool(matcher(image, str(path), match.rule.threshold))
            except Exception as e:
                log.debug("弹窗消失验证模板匹配失败（忽略）: %s", e)
                return False
        if match.source == "unknown":
            if self.unknown_detector is None:
                return False
            try:
                return bool(self.unknown_detector(screen))
            except Exception:
                return False
        return False

    def _still_in_welfare(self) -> bool:
        """关闭后校验：包名不变且仍在福利中心（或其 H5 页面）。"""
        try:
            screen = Screen.capture(self.device)
        except Exception:
            return False
        if screen.pkg != config.APP_PACKAGE:
            return False
        activity = screen.activity or ""
        return (config.WELFARE_ACTIVITY in activity
                or config.WEB_ACTIVITY in activity)

    # ---------- 事故现场 ----------
    def _capture_unresolved(self, match: PopupMatch, reason: str,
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
                f"福利中心入口弹窗无法关闭: {reason}",
                task="welfare_popup",
                extra=extra)
            log.info("已保存弹窗事故现场: %s", path)
        except Exception as e:
            log.warning("保存弹窗事故现场失败（忽略）: %s", e)
