# -*- coding: utf-8 -*-
"""任务中心入口弹窗守卫（Popup Guard）。

进入任务中心时，快手可能盖一层自绘活动弹窗（邀好友、待打卡、连续签到……），
背景里的「任务中心 / 日常任务」文案仍在，导航器很容易误判"已经到达"，
但任务行实际被遮罩挡住点不了。本模块负责：

1. **识别**：按声明式规则表多路检测
   - XML 文案锚点（最快，优先用弹窗独有文案，避免命中背景任务行）；
   - 视觉模板（assets/popups/*.png，自绘标题区域）；
   - 通用视觉 X（右上角中性灰圆底 + 深色 × 的同款关闭组件）。
2. **关闭**：按规则声明的策略顺序尝试，每次点击后验证弹窗是否消失；
   同一策略无效就换下一个，全部失败则采集事故现场。
   策略：label / anonymous（复用 CloseButtonOverlay）、visual_x、
   relative_tap（规则内归一化坐标）、back（默认禁用，仅 back_safe=True
   且按完仍在任务中心才允许）。
3. **收尾**：`clear()` 支持连续关闭多个弹窗，带轮次与总超时上限。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

from .. import spec as config
from .. import vision
from .... import timing
from ....screen import Screen

log = logging.getLogger(__name__)

_ASSET_DIR = (Path(__file__).resolve().parent.parent
              / config.TASK_CENTER_POPUP_TEMPLATE_DIR)


@dataclass(frozen=True)
class PopupRule:
    """一个任务中心入口弹窗的声明式规则。"""

    key: str
    xml_anchors: tuple[str, ...] = ()
    template: str | None = None
    threshold: float = config.TASK_CENTER_POPUP_TEMPLATE_THRESHOLD
    close: tuple[str, ...] = config.TASK_CENTER_POPUP_CLOSE_STRATEGIES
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
        if screen.contains_text(*self.xml_anchors):
            return True
        return screen.contains_text(*self.xml_anchors)


# 已知弹窗（template 资产是 270 宽缩略图坐标系里的标题裁片）。
# relative_tap 为 1080x2310 截图实测的圆形 X 中心归一化坐标，作为最后兜底。
DEFAULT_POPUP_RULES = (
    PopupRule(
        key="invite_friend",
        xml_anchors=config.TASK_CENTER_POPUP_INVITE_HINTS,
        template="invite_friend.png",
        relative_tap=(991 / 1080.0, 387 / 2310.0),
    ),
    PopupRule(
        key="checkin_pending",
        xml_anchors=config.TASK_CENTER_POPUP_CHECKIN_HINTS,
        template="checkin_pending.png",
        relative_tap=(991 / 1080.0, 286 / 2310.0),
    ),
    PopupRule(
        key="continuous_signin",
        xml_anchors=config.TASK_CENTER_POPUP_SIGNIN_HINTS,
        template="continuous_signin.png",
        relative_tap=(1001 / 1080.0, 352 / 2310.0),
    ),
    PopupRule(
        key="invite_reward",
        xml_anchors=config.TASK_CENTER_POPUP_INVITE_REWARD_HINTS,
        close=("center_x",) + config.TASK_CENTER_POPUP_CLOSE_STRATEGIES,
        relative_tap=(539.5 / 1080.0, 1733.5 / 2310.0),
    ),
)

# 未知新弹窗的通用规则：不猜相对坐标，也不允许按返回键。
UNKNOWN_POPUP_RULE = PopupRule(
    key="unknown_popup",
    close=config.TASK_CENTER_POPUP_CLOSE_STRATEGIES,
)


@dataclass(frozen=True)
class PopupMatch:
    """一次检测命中的弹窗。"""

    rule: PopupRule
    source: str  # xml | visual_close | template
    close_bounds: tuple[int, int, int, int] | None = None

    @property
    def key(self) -> str:
        return self.rule.key


def match_xml_rules(screen: Screen, rules=DEFAULT_POPUP_RULES) -> PopupRule | None:
    """只读检查 XML 锚点命中的弹窗规则（不截图，供 detect_overlays 复用）。"""
    for rule in rules:
        if rule.enabled and rule.matches_xml(screen):
            return rule
    return None


class TaskCenterPopupGuard:
    """任务中心入口弹窗的检测 + 关闭 + 验证。"""

    key = "task_center_popups"

    def __init__(self, device, close_button=None, rules=None,
                 incident=None, vision_module=None):
        self.device = device
        if close_button is None:
            from .close_button import CloseButtonOverlay
            close_button = CloseButtonOverlay(device)
        self.close_button = close_button
        self.rules = tuple(DEFAULT_POPUP_RULES if rules is None else rules)
        self.incident = incident
        self._vision = vision_module or vision
        self.last_cleared_count = 0
        self._back_disabled: set[str] = set()

    # ---------- 检测 ----------
    def detect(self, screen: Screen = None, visual: bool = True) -> PopupMatch | None:
        """检测当前快照是否有任务中心入口弹窗。"""
        screen = screen or Screen.capture(self.device)
        if screen.pkg and screen.pkg != config.APP_PACKAGE:
            return None

        # 1) XML 文案锚点：最快，已知弹窗优先走这里
        rule = match_xml_rules(screen, self.rules)
        if rule is not None:
            return PopupMatch(rule, "xml")

        if not visual:
            return None

        image = self._safe_image(screen)
        if image is None:
            return None

        # 2) 通用视觉 X：三张真机截图里 X 是同一款 71x71 灰圆组件
        try:
            bounds = self._vision.find_close_circle(image)
        except Exception as e:
            log.debug("任务中心弹窗圆形 X 识别失败（忽略）: %s", e)
            bounds = None

        template_rule = None
        if bounds is not None:
            # 识别具体规则只是为了日志和 relative_tap 兜底
            template_rule = self._match_template_rule(image)
            return PopupMatch(template_rule or UNKNOWN_POPUP_RULE,
                              "visual_close", close_bounds=bounds)

        # 3) 无标准 X 的自绘弹窗：只有画面明显被遮罩压暗时才跑模板匹配，
        #    避免正常任务中心每次都做一次昂贵的模板搜索
        if self._looks_dimmed(image):
            template_rule = self._match_template_rule(image)
            if template_rule is not None:
                return PopupMatch(template_rule, "template")
        return None

    def _safe_image(self, screen: Screen):
        try:
            return screen.ensure_image(self.device)
        except Exception as e:
            # 测试假设备 / 截图失败时降级为纯 XML 检测
            log.debug("任务中心弹窗视觉识别跳过（截图失败）: %s", e)
            return None

    def _match_template_rule(self, image) -> PopupRule | None:
        for rule in self.rules:
            if not rule.enabled:
                continue
            path = rule.template_path
            if path is None or not path.exists():
                continue
            try:
                if self._vision.match_template(image, str(path),
                                               rule.threshold):
                    log.debug("任务中心弹窗模板命中: %s", rule.key)
                    return rule
            except Exception as e:
                log.debug("弹窗模板匹配失败（%s）: %s", rule.key, e)
        return None

    def _looks_dimmed(self, image) -> bool:
        """画面是否有大范围压暗遮罩（无标准 X 的弹窗兜底门槛）。"""
        try:
            thumb = image.convert("L").resize((135, 289))
            pixels = thumb.tobytes()
            dark = sum(1 for value in pixels if value < 60)
            return (bool(pixels)
                    and dark / len(pixels)
                    >= config.TASK_CENTER_POPUP_DIM_MIN_RATIO)
        except Exception:
            return False

    # ---------- 关闭 ----------
    def clear(self, screen: Screen = None, timeout: float = None,
              settle: float = None, visual: bool = True,
              incident=None, max_rounds: int = None) -> bool:
        """关闭任务中心上的入口弹窗，直到没有阻塞弹窗或失败。

        返回 True 表示当前已无阻塞弹窗（可能本来就无弹窗）；
        False 表示存在弹窗但所有策略都没关掉（已采集事故现场）。
        """
        self.last_cleared_count = 0
        timeout = (config.TASK_CENTER_POPUP_CLEAR_TIMEOUT
                   if timeout is None else timeout)
        max_rounds = (config.TASK_CENTER_POPUP_MAX_ROUNDS
                      if max_rounds is None else max_rounds)
        if settle is None:
            settle = config.TASK_CENTER_POPUP_SETTLE

        # 到达后留一个短暂稳定期，捕获延迟弹出的弹窗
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
                log.warning("任务中心弹窗清理超时（%.1fs）", timeout)
                self._capture_unresolved(match, "清理超时", incident=incident)
                return False
            if self.last_cleared_count >= max_rounds:
                log.warning("连续关闭 %d 个弹窗后仍有新弹窗「%s」",
                            max_rounds, match.key)
                self._capture_unresolved(match, "连续弹窗超过上限",
                                         incident=incident)
                return False

            log.info("检测到任务中心入口弹窗「%s」（来源：%s）",
                     match.key, match.source)
            if not self._dismiss_match(match):
                log.error("任务中心入口弹窗无法关闭：%s", match.key)
                self._capture_unresolved(match, "所有关闭策略失败",
                                         incident=incident)
                return False
            self.last_cleared_count += 1
            log.info("已关闭任务中心入口弹窗「%s」（本轮第 %d 个）",
                     match.key, self.last_cleared_count)
            screen = None

    def _dismiss_match(self, match: PopupMatch) -> bool:
        """按规则策略顺序尝试关闭，点击后必须验证弹窗消失。"""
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

            time.sleep(config.TASK_CENTER_POPUP_CLICK_WAIT)

            if strategy == "back" and not self._still_in_task_center():
                # 返回键把任务中心一起退出了：禁用该弹窗的 back 策略，
                # 交给 Navigator 重新导航回任务中心。
                self._back_disabled.add(rule.key)
                log.warning("返回键关闭弹窗「%s」后离开了任务中心，"
                            "后续禁用 back 策略", match.key)
                continue

            if self._wait_gone(match):
                log.info("弹窗「%s」已通过策略 %s 关闭", match.key, strategy)
                return True
            log.warning("弹窗「%s」策略 %s 点击后仍存在，尝试下一策略",
                        match.key, strategy)
        return False

    def _perform(self, strategy: str, match: PopupMatch, screen) -> bool:
        """执行单个关闭策略；返回是否真的发出了动作。"""
        try:
            if strategy == "label":
                cand = self.close_button.find(
                    screen=screen, kinds=("close_view", "label"))
                if cand is None:
                    return False
                self.close_button.click(cand)
                return True

            if strategy == "anonymous":
                cand = self.close_button.find(
                    screen=screen, kinds=("anonymous",))
                if cand is None:
                    return False
                self.close_button.click(cand)
                return True

            if strategy == "visual_x":
                bounds = match.close_bounds
                if bounds is None:
                    if screen is None:
                        return False
                    image = screen.ensure_image(self.device)
                    bounds = self._vision.find_close_circle(image)
                if bounds is None:
                    return False
                log.info("  点击视觉关闭圆 X @ %s", bounds)
                self.device.click_bounds(bounds)
                return True

            if strategy == "center_x":
                if screen is None:
                    return False
                w, h = self.device.window_size()
                bounds = self._find_centered_close(screen, w, h)
                if bounds is None:
                    return False
                log.info("  点击底部居中关闭 X @ %s", bounds)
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

    @staticmethod
    def _find_centered_close(screen: Screen, w: int, h: int):
        """屏幕下半部、水平居中的无文案方形图标（红包弹窗底部 X）。

        实测 2026-12-29「成功邀请1位好友」弹窗：X 是 89x89 的匿名
        ImageView（无 text/desc/rid），位于 y≈0.75h；同一弹窗的「开」
        按钮是更大的 ViewGroup，勾选项是带文字的 ViewGroup，都不会命中。
        """
        best = None
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if node.text or node.desc or node.rid:
                continue
            if node.cls not in config.CLOSE_CLASSES:
                continue
            x1, y1, x2, y2 = node.bounds
            bw, bh = x2 - x1, y2 - y1
            if not (config.CLOSE_MIN_PX <= bw <= config.CLOSE_MAX_PX):
                continue
            if not (config.CLOSE_MIN_PX <= bh <= config.CLOSE_MAX_PX):
                continue
            if abs(bw - bh) > max(bw, bh) * 0.25:
                continue
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            if abs(cx - w / 2.0) > (
                    w * config.TASK_CENTER_POPUP_CENTER_X_MAX_OFFSET_RATIO):
                continue
            if cy < h * config.TASK_CENTER_POPUP_CENTER_X_MIN_Y_RATIO:
                continue
            area = bw * bh
            if best is None or area < best[0]:
                best = (area, node.bounds)
        return best[1] if best else None

    def _wait_gone(self, match: PopupMatch) -> bool:
        """点击后轮询验证弹窗是否消失。"""
        return timing.wait_until(
            lambda: not self._still_visible(match),
            config.TASK_CENTER_POPUP_VERIFY_TIMEOUT,
            interval=config.TASK_CENTER_POPUP_POLL_INTERVAL,
            desc=f"等待弹窗 {match.key} 消失")

    def _still_visible(self, match: PopupMatch, screen: Screen = None) -> bool:
        screen = screen or Screen.capture(self.device)
        if screen.pkg and screen.pkg != config.APP_PACKAGE:
            return False
        # XML 锚点还在 → 弹窗仍在
        if match.rule.matches_xml(screen):
            return True
        if match.source == "xml":
            return False

        image = self._safe_image(screen)
        if image is None:
            return False
        try:
            if match.source == "visual_close":
                return self._vision.find_close_circle(image) is not None
            if match.source == "template":
                path = match.rule.template_path
                if path is None or not path.exists():
                    return False
                return bool(self._vision.match_template(
                    image, str(path), match.rule.threshold))
        except Exception as e:
            log.debug("弹窗消失验证视觉识别失败（忽略）: %s", e)
        return False

    def _still_in_task_center(self) -> bool:
        """受保护返回键的前后校验：包名不变且仍在任务中心。"""
        try:
            screen = Screen.capture(self.device)
        except Exception:
            return False
        if screen.pkg != config.APP_PACKAGE:
            return False
        return screen.contains_text(config.TASK_CENTER_HINT,
                                    config.TASK_CENTER_TITLE)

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
                f"任务中心弹窗无法关闭: {reason}",
                task="task_center_popup",
                extra=extra)
            log.info("已保存弹窗事故现场: %s", path)
        except Exception as e:
            log.warning("保存弹窗事故现场失败（忽略）: %s", e)
