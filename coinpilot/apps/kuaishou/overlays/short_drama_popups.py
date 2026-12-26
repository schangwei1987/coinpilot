# -*- coding: utf-8 -*-
"""短剧页阻断弹窗守卫（Short Drama Popup Guard）。

与 ``NovelPopupGuard`` 同构，负责短剧页（信息流/详情页/退出转场）上的
阻断弹窗「识别 → 关闭 → 验证 → 清理」。未来推广到其它模块时可把基类提到
全局共用，当前先保持短剧自己的规则表。

1. **识别**（``detect``）：按规则表 ``priority`` 顺序匹配 XML。
   - ``title_anchors``：弹窗独有标题文案（要求短文本节点精确/子串命中，
     避免命中普通正文或底部任务列表）；
   - ``confirm_texts``：若规则声明了 ``confirm_texts``，必须能在当前屏
     找到对应按钮才算命中（可跨模式用 ``stay_texts`` / ``leave_texts``）；
   - ``share_panel``：走现有 ``find_share_panel`` 语义（底部分享面板）。
2. **关闭**（``dismiss``）：按规则 ``close`` 声明的策略顺序尝试，每次动作
   后轮询验证弹窗是否消失：
   ``confirm`` / ``label`` / ``close_tap`` / ``back``。
3. **意图（``purpose``）**：
   - ``purpose="keep"``（默认，正常观看/核对进度前的清场）：挽留弹窗
     点「继续观看」/ 右上角 X / 返回，目标是**留在当前页继续看**；
   - ``purpose="leave"``（主动退出短剧页/详情页时）：挽留弹窗直接点
     「狠心离开 / 直接退出 / 坚持离开」，目标是**真正退出播放页**。

新增弹窗只需在 ``DEFAULT_SHORT_DRAMA_POPUP_RULES`` 增加一条
``ShortDramaPopupRule``，不需要改流程代码。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from ....screen import Screen
from .close_button import CloseButtonOverlay

log = logging.getLogger(__name__)

_SHORT_LABEL_MAX = 40


@dataclass(frozen=True)
class ShortDramaPopupRule:
    """一个短剧页弹窗的声明式规则（字段命名与 NovelPopupRule 对齐）。"""

    key: str
    title_anchors: tuple[str, ...] = ()
    confirm_texts: tuple[str, ...] = ()
    confirm_rids: tuple[str, ...] = ()
    close: tuple[str, ...] = ("confirm", "label", "back")
    leave_confirm_texts: tuple[str, ...] = ()
    leave_close: tuple[str, ...] | None = None
    relative_tap: tuple[float, float] | None = None
    template: str | None = None          # 预留：自绘弹窗视觉模板
    share_panel: bool = False            # 匹配底部分享浮层（find_share_panel）
    back_safe: bool = False
    enabled: bool = True
    priority: int = 100

    def effective_confirm_texts(self, purpose: str = "keep") -> tuple[str, ...]:
        if purpose == "leave" and self.leave_confirm_texts:
            return self.leave_confirm_texts
        return self.confirm_texts

    def effective_close(self, purpose: str = "keep") -> tuple[str, ...]:
        if purpose == "leave" and self.leave_close is not None:
            return self.leave_close
        return self.close

    def matches_xml(self, screen: Screen, purpose: str = "keep") -> bool:
        """只读判断当前快照是否命中该弹窗规则。"""
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return False
        if self.share_panel:
            from ..modules.short_drama import find_share_panel
            return find_share_panel(screen) is not None

        confirm_texts = self.effective_confirm_texts(purpose)
        has_confirm = bool(confirm_texts or self.confirm_rids)
        if not self.title_anchors and not has_confirm:
            return False
        if self.title_anchors:
            labels = _short_labels(screen)
            # 标题锚点：允许短文案节点包含锚点（兼容带副标题的合并节点），
            # 但要求节点文本长度受限，避免正文/任务列表长文本误命中。
            if not any(
                    any(anchor in label for anchor in self.title_anchors)
                    for label in labels):
                return False
        if has_confirm and find_confirm_node(screen, self, purpose) is not None:
            return True
        # 标题锚点已命中但确认按钮不在无障碍树（自绘文案按钮）时，只要规则
        # 还配有非 confirm 的兜底关闭策略（close_tap / label / back）也允许命中。
        if self.title_anchors:
            fallback = [s for s in self.effective_close(purpose) if s != "confirm"]
            return bool(fallback)
        return False


@dataclass(frozen=True)
class ShortDramaPopupMatch:
    """一次检测命中的弹窗。"""

    rule: ShortDramaPopupRule
    source: str = "xml"
    confirm_bounds: tuple[int, int, int, int] | None = None
    purpose: str = "keep"

    @property
    def key(self) -> str:
        return self.rule.key


def _short_labels(screen: Screen) -> set[str]:
    labels = set()
    for node in screen.nodes:
        label = (node.text or node.desc or "").strip()
        if label and len(label) <= _SHORT_LABEL_MAX:
            labels.add(label)
    return labels


def find_confirm_node(screen: Screen, rule: ShortDramaPopupRule,
                      purpose: str = "keep"):
    """规则命中的确认按钮节点（优先 resource-id，其次文案；有 bounds 才取）。"""
    if screen is None:
        return None
    for node in screen.nodes:
        if node.bounds and rule.confirm_rids and node.rid in rule.confirm_rids:
            return node
    texts = rule.effective_confirm_texts(purpose)
    for text in texts:
        for node in screen.nodes:
            if not node.bounds:
                continue
            if text in ((node.text or "").strip(), (node.desc or "").strip()):
                return node
    return None


DEFAULT_SHORT_DRAMA_POPUP_RULES = (
    # 短剧详情页「确定要离开吗 / 再观看N分钟可得X金币」挽留弹窗。
    # keep：点「继续观看」留下；leave：点「狠心离开」退出。
    # 关闭 X 在无障碍树里常是匿名 ViewGroup，故用 close_tap 坐标兜底。
    ShortDramaPopupRule(
        key="leave_confirm",
        title_anchors=(config.SHORT_DRAMA_LEAVE_CONFIRM,),
        confirm_texts=config.SHORT_DRAMA_POPUP_STAY_TEXTS,
        leave_confirm_texts=config.SHORT_DRAMA_LEAVE_TEXTS,
        close=("confirm", "close_tap", "back"),
        leave_close=("confirm",),
        relative_tap=config.SHORT_DRAMA_POPUP_CLOSE_TAP,
        back_safe=True,
        priority=10,
    ),
    # 详情页长按或注入手势误触弹出的「分享给朋友」浮层：
    # 必须按返回关闭，不能当成离开详情页。
    ShortDramaPopupRule(
        key="share_panel",
        share_panel=True,
        close=("back",),
        back_safe=True,
        priority=20,
    ),
)


class ShortDramaPopupGuard:
    """短剧页阻断弹窗的检测 + 关闭 + 验证（结构对齐 NovelPopupGuard）。"""

    key = "short_drama_popups"

    def __init__(self, device, close_button=None, rules=None, incident=None):
        self.device = device
        self.close_button = close_button or CloseButtonOverlay(device)
        rules = DEFAULT_SHORT_DRAMA_POPUP_RULES if rules is None else rules
        self.rules = tuple(sorted(rules, key=lambda r: r.priority))
        self.incident = incident
        self.last_cleared: list[str] = []
        self.last_cleared_count = 0
        self._back_disabled: set[str] = set()

    # ---------- 识别 ----------
    def detect(self, screen: Screen = None, purpose: str = "keep"
               ) -> ShortDramaPopupMatch | None:
        """只读检查当前快照是否命中弹窗规则。"""
        if screen is None:
            screen = self._snapshot()
        if screen is None:
            return None
        for rule in self.rules:
            if not rule.enabled:
                continue
            if rule.matches_xml(screen, purpose=purpose):
                node = find_confirm_node(screen, rule, purpose)
                return ShortDramaPopupMatch(
                    rule, "xml", node.bounds if node is not None else None,
                    purpose=purpose)
        return None

    # ---------- 关闭 ----------
    def dismiss(self, match_or_screen=None, purpose: str = "keep") -> bool:
        """按规则策略顺序关闭一个弹窗；点击后必须验证弹窗消失。"""
        match = match_or_screen
        if match is None or isinstance(match, Screen):
            match = self.detect(match, purpose=purpose)
        if match is None:
            return False
        rule = match.rule
        purpose = match.purpose or purpose
        strategies = rule.effective_close(purpose)
        for strategy in strategies:
            if strategy == "back":
                if not rule.back_safe or rule.key in self._back_disabled:
                    continue

            screen = self._snapshot()
            if not self._perform(strategy, match, screen):
                continue

            time.sleep(config.SHORT_DRAMA_POPUP_CLICK_WAIT)

            if strategy == "back" and not self._still_on_kuaishou_page():
                self._back_disabled.add(rule.key)
                log.warning("返回键关闭短剧弹窗「%s」后离开了快手，"
                            "后续禁用 back 策略", rule.key)
                continue

            if self._wait_gone(match):
                log.info("短剧弹窗「%s」已通过策略 %s 关闭", rule.key, strategy)
                return True
            log.warning("短剧弹窗「%s」策略 %s 点击后仍存在，尝试下一策略",
                        rule.key, strategy)
        return False

    def _perform(self, strategy: str, match: ShortDramaPopupMatch,
                 screen: Screen | None) -> bool:
        rule = match.rule
        try:
            if strategy == "confirm":
                if screen is None:
                    return False
                node = find_confirm_node(screen, rule, match.purpose)
                if node is None:
                    return False
                label = (node.text or node.desc or "").strip()
                log.info("  点击短剧弹窗「%s」按钮「%s」@ %s",
                         rule.key, label, node.bounds)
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

            if strategy == "close_tap":
                if not rule.relative_tap or screen is None:
                    return False
                # 若弹窗内有明确离开按钮且当前是退出场景，confirm 已覆盖；
                # 这里点弹窗右上角 X（优先弹窗顶部附近的相对坐标）
                xr, yr = rule.relative_tap
                # 以弹窗标题节点的纵向位置为基准修正 X 位置（右上角 X 一般在
                # 标题附近或略上方），无标题则用固定比例。
                pos = self._close_tap_point(screen, rule, xr, yr)
                log.info("  点击短剧弹窗「%s」右上角关闭坐标 (%d, %d)",
                         rule.key, pos[0], pos[1])
                self.device.tap(*pos)
                return True

            if strategy == "back":
                log.info("  按返回键关闭短剧弹窗「%s」", rule.key)
                self.device.press_back()
                return True
        except Exception as e:
            log.debug("短剧弹窗关闭策略 %s 执行失败（忽略）: %s", strategy, e)
        return False

    @staticmethod
    def _close_tap_point(screen: Screen, rule: ShortDramaPopupRule,
                         xr: float, yr: float) -> tuple[int, int]:
        """优先找弹窗标题上方的匿名可点击 X 节点 bounds；找不到退回比例坐标。"""
        title_y1 = None
        title_x2 = None
        for node in screen.nodes:
            label = (node.text or node.desc or "").strip()
            if (node.bounds
                    and any(a in label for a in rule.title_anchors)):
                title_y1 = node.bounds[1]
                title_x2 = node.bounds[2]
                break

        if title_y1 is not None:
            best = None
            for node in screen.nodes:
                if not node.clickable or not node.bounds:
                    continue
                x1, y1, x2, y2 = node.bounds
                bw, bh = x2 - x1, y2 - y1
                # 匿名小方块 X（实测 [954,653][1038,737]，约 84x84）
                if (node.text or node.desc or node.rid) or not (30 <= bw <= 160 and 30 <= bh <= 160):
                    continue
                if y2 > title_y1 or y1 < title_y1 - 360:
                    continue
                if title_x2 is not None and x2 < title_x2 - 120:
                    continue
                if best is None or (x1 + y1) > (best.bounds[0] + best.bounds[1]):
                    best = node
            if best is not None:
                bx1, by1, bx2, by2 = best.bounds
                return ((bx1 + bx2) // 2, (by1 + by2) // 2)

        try:
            w, h = screen.nodes[0].bounds[2], screen.nodes[0].bounds[3]
            if w < 720:
                raise ValueError("root too small")
        except Exception:
            w, h = 1080, 2310
        return (int(round(w * xr)), int(round(h * yr)))

    def _wait_gone(self, match: ShortDramaPopupMatch) -> bool:
        return timing.wait_until(
            lambda: not self._still_visible(match),
            config.SHORT_DRAMA_POPUP_VERIFY_TIMEOUT,
            interval=config.SHORT_DRAMA_POPUP_POLL_INTERVAL,
            desc=f"等待短剧弹窗 {match.key} 消失")

    def _still_visible(self, match: ShortDramaPopupMatch) -> bool:
        screen = self._snapshot()
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return False
        return match.rule.matches_xml(screen, purpose=match.purpose)

    def _still_on_kuaishou_page(self) -> bool:
        screen = self._snapshot()
        return screen is not None and screen.pkg == config.APP_PACKAGE

    # ---------- 清理 ----------
    def clear(self, screen: Screen = None, timeout: float = None,
              max_rounds: int = None, incident=None,
              purpose: str = "keep") -> bool:
        """关闭当前页面上的阻断弹窗，直到没有命中弹窗或失败。

        返回 True 表示当前已无命中弹窗（包括本来就没有）；False 表示存在
        弹窗但所有策略都没关掉、超时或超过连续弹窗上限。
        """
        timeout = (config.SHORT_DRAMA_POPUP_CLEAR_TIMEOUT
                   if timeout is None else timeout)
        max_rounds = (config.SHORT_DRAMA_POPUP_MAX_ROUNDS
                      if max_rounds is None else max_rounds)
        self.last_cleared = []
        self.last_cleared_count = 0
        deadline = time.time() + timeout
        while True:
            screen = screen or self._snapshot()
            if screen is None:
                log.warning("短剧弹窗清理无法采集屏幕快照")
                return False
            match = self.detect(screen, purpose=purpose)
            if match is None:
                return True
            if time.time() > deadline:
                log.warning("短剧弹窗清理超时（%.1fs）", timeout)
                self._capture_unresolved(match, "清理超时", incident)
                return False
            if len(self.last_cleared) >= max_rounds:
                log.warning("连续关闭 %d 个短剧弹窗后仍有新弹窗「%s」",
                            max_rounds, match.key)
                self._capture_unresolved(match, "连续弹窗超过上限", incident)
                return False

            log.info("检测到短剧弹窗「%s」（来源：%s，意图：%s）",
                     match.key, match.source, purpose)
            if not self.dismiss(match, purpose=purpose):
                log.warning("短剧弹窗「%s」无法关闭", match.key)
                self._capture_unresolved(match, "所有关闭策略失败", incident)
                return False
            self.last_cleared.append(match.key)
            self.last_cleared_count = len(self.last_cleared)
            log.info("已关闭短剧弹窗「%s」（本轮第 %d 个）",
                     match.key, self.last_cleared_count)
            screen = None

    # ---------- 事故现场 ----------
    def _capture_unresolved(self, match: ShortDramaPopupMatch, reason: str,
                            incident=None) -> None:
        recorder = incident or self.incident
        if recorder is None:
            return
        extra = {
            "popup_key": match.key,
            "popup_source": match.source,
            "purpose": match.purpose,
            "strategies": list(match.rule.effective_close(match.purpose)),
            "back_safe": match.rule.back_safe,
        }
        try:
            path = recorder.capture(
                f"短剧弹窗无法关闭: {reason}",
                task="short_drama_popup",
                extra=extra)
            log.info("已保存短剧弹窗事故现场: %s", path)
        except Exception as e:
            log.warning("保存短剧弹窗事故现场失败（忽略）: %s", e)

    def _snapshot(self):
        try:
            return Screen.capture(self.device)
        except Exception as e:
            log.debug("短剧弹窗守卫采集快照失败（忽略）: %s", e)
            return None
