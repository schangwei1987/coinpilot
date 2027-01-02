# -*- coding: utf-8 -*-
"""任务中心入口弹窗守卫（Popup Guard）。

进入任务中心时，快手可能盖一层自绘活动弹窗（邀好友、待打卡、连续签到……），
背景里的「任务中心 / 日常任务」文案仍在，导航器很容易误判"已经到达"，
但任务行实际被遮罩挡住点不了。具体实现已收敛到应用内的
``overlays/popup_guard.py`` 的 ``PopupGuard``，本模块只保留任务中心的
规则表、视觉模式与作用域配置：

1. **识别**：按声明式规则表多路检测
   - XML 文案锚点（最快，优先用弹窗独有文案，避免命中背景任务行）；
   - 视觉模板（assets/popups/*.png，自绘标题区域）；
   - 通用视觉 X（右上角中性灰圆底 + 深色 × 的同款关闭组件）。
2. **关闭**：按规则声明的策略顺序尝试，每次点击后验证弹窗是否消失；
   同一策略无效就换下一个，全部失败则采集事故现场。
   策略：label / anonymous（复用 CloseButtonOverlay）、visual_x、
   center_x（底部居中 X）、relative_tap（规则内归一化坐标）、back
   （默认禁用，仅 back_safe=True 且按完仍在任务中心才允许）。
3. **收尾**：``clear()`` 支持连续关闭多个弹窗，带轮次与总超时上限。
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from .. import spec as config
from .. import vision
from .popup_guard import (
    PopupGuard, PopupMatch, PopupRule as EnginePopupRule, PopupScope,
    find_centered_close as _engine_find_centered_close)
from ....screen import Screen
from .close_button import CloseButtonOverlay

log = logging.getLogger(__name__)

_ASSET_DIR = (Path(__file__).resolve().parent.parent
              / config.TASK_CENTER_POPUP_TEMPLATE_DIR)


class _TaskCenterTimings:
    """任务中心时序参数：保持对 config 常量动态读取（单测会临时改阈值）。"""

    @property
    def settle(self) -> float:
        return config.TASK_CENTER_POPUP_SETTLE

    @property
    def click_wait(self) -> float:
        return config.TASK_CENTER_POPUP_CLICK_WAIT

    @property
    def verify_timeout(self) -> float:
        return config.TASK_CENTER_POPUP_VERIFY_TIMEOUT

    @property
    def poll_interval(self) -> float:
        return config.TASK_CENTER_POPUP_POLL_INTERVAL

    @property
    def clear_timeout(self) -> float:
        return config.TASK_CENTER_POPUP_CLEAR_TIMEOUT

    @property
    def max_rounds(self) -> int:
        return config.TASK_CENTER_POPUP_MAX_ROUNDS


class PopupRule:
    """一个任务中心入口弹窗的声明式规则（应用侧字段，转换为通用规则）。"""

    def __init__(self, key: str, xml_anchors: tuple[str, ...] = (),
                 template: str | None = None,
                 threshold: float | None = None,
                 close: tuple[str, ...] | None = None,
                 relative_tap: tuple[float, float] | None = None,
                 back_safe: bool = False, enabled: bool = True,
                 exclude_ancestor_classes: tuple[str, ...] = ()):
        self.key = key
        self.xml_anchors = xml_anchors
        self.exclude_ancestor_classes = exclude_ancestor_classes
        self.template = template
        self.threshold = (config.TASK_CENTER_POPUP_TEMPLATE_THRESHOLD
                          if threshold is None else threshold)
        self.close = (config.TASK_CENTER_POPUP_CLOSE_STRATEGIES
                      if close is None else close)
        self.relative_tap = relative_tap
        self.back_safe = back_safe
        self.enabled = enabled

    @property
    def template_path(self) -> Path | None:
        if not self.template:
            return None
        path = Path(self.template)
        return path if path.is_absolute() else _ASSET_DIR / path

    def to_rule(self) -> EnginePopupRule:
        return EnginePopupRule(
            key=self.key,
            enabled=self.enabled,
            anchors=self.xml_anchors,
            anchor_mode="xml",
            exclude_ancestor_classes=self.exclude_ancestor_classes,
            template=self.template,
            threshold=self.threshold,
            close=self.close,
            relative_tap=self.relative_tap,
            back_safe=self.back_safe,
            close_classes=config.CLOSE_CLASSES,
            close_min_px=config.CLOSE_MIN_PX,
            close_max_px=config.CLOSE_MAX_PX,
            center_x_max_offset_ratio=(
                config.TASK_CENTER_POPUP_CENTER_X_MAX_OFFSET_RATIO),
            center_x_min_y_ratio=(
                config.TASK_CENTER_POPUP_CENTER_X_MIN_Y_RATIO),
        )

    def matches_xml(self, screen: Screen) -> bool:
        """XML / 无障碍树里是否出现该弹窗的独有文案锚点。"""
        return self.to_rule().matches_xml(screen, scope=_TASK_CENTER_SCOPE)


def _to_engine_rule(rule) -> EnginePopupRule:
    if isinstance(rule, EnginePopupRule):
        return rule
    return rule.to_rule()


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
    # 「浏览内容领金币」弹窗：标题文本节点的父节点的兄弟节点是 X 关闭按钮，
    # 用 parent_sibling 策略按 XML 层级精确点击，不依赖坐标/文案猜测。
    # 任务中心列表里也有同名任务行（在 ScrollView / H5 WebView 内），需排除。
    PopupRule(
        key="browse_content",
        xml_anchors=config.TASK_CENTER_POPUP_BROWSE_HINTS,
        close=("parent_sibling",) + config.TASK_CENTER_POPUP_CLOSE_STRATEGIES,
        exclude_ancestor_classes=config.TASK_CENTER_POPUP_LIST_ANCESTOR_CLASSES,
    ),
    # 「打开快影必得金币」弹窗：标题父节点与右上角 X 容器同属一个父布局
    # （2027-01-02 真机实测：X 容器最小且位于标题右上方，横幅容器中等，
    # 标题卡片容器最大），用 parent_sibling 的方位评分定位 X；任务中心列表
    # 里的同名任务行同样需排除 ScrollView / WebView 祖先。
    PopupRule(
        key="open_kuaiying",
        xml_anchors=config.TASK_CENTER_POPUP_KUAIYING_HINTS,
        close=("parent_sibling",) + config.TASK_CENTER_POPUP_CLOSE_STRATEGIES,
        exclude_ancestor_classes=config.TASK_CENTER_POPUP_LIST_ANCESTOR_CLASSES,
    ),
    # 任务中心「请选择宝箱奖励」选择框：X 是文案为「关闭弹窗」的按钮，
    # 由默认关闭策略里的 label 命中（content-desc/text 含「关闭」）。
    PopupRule(
        key="chest_choice",
        xml_anchors=config.CHEST_CHOICE_TITLE_HINTS,
    ),
)

# 未知新弹窗的通用规则：不猜相对坐标，也不允许按返回键。
UNKNOWN_POPUP_RULE = PopupRule(
    key="unknown_popup",
    close=config.TASK_CENTER_POPUP_CLOSE_STRATEGIES,
)

_CENTER_X_RULE = EnginePopupRule(
    key="_center_x",
    close_classes=config.CLOSE_CLASSES,
    close_min_px=config.CLOSE_MIN_PX,
    close_max_px=config.CLOSE_MAX_PX,
    center_x_max_offset_ratio=(
        config.TASK_CENTER_POPUP_CENTER_X_MAX_OFFSET_RATIO),
    center_x_min_y_ratio=config.TASK_CENTER_POPUP_CENTER_X_MIN_Y_RATIO,
)


def _still_in_task_center(screen: Screen) -> bool:
    """受保护返回键的前后校验：包名不变且仍在任务中心。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    return screen.contains_text(config.TASK_CENTER_HINT,
                                config.TASK_CENTER_TITLE)


_TASK_CENTER_SCOPE = PopupScope(
    name="task_center",
    package=config.APP_PACKAGE,
    display_name="任务中心入口弹窗",
    incident_title="任务中心弹窗无法关闭",
    incident_task="task_center_popup",
    timings=_TaskCenterTimings(),
    still_on_page=_still_in_task_center,
    unknown_rule=_to_engine_rule(UNKNOWN_POPUP_RULE),
    visual_mode="close_circle",
    visual_default=True,
    template_dir=_ASSET_DIR,
    template_threshold=config.TASK_CENTER_POPUP_TEMPLATE_THRESHOLD,
    dim_min_ratio=config.TASK_CENTER_POPUP_DIM_MIN_RATIO,
)


def match_xml_rules(screen: Screen, rules=DEFAULT_POPUP_RULES) -> PopupRule | None:
    """只读检查 XML 锚点命中的弹窗规则（不截图，供 detect_overlays 复用）。"""
    for rule in rules:
        if rule.enabled and rule.matches_xml(screen):
            return rule
    return None


class TaskCenterPopupGuard(PopupGuard):
    """任务中心入口弹窗的检测 + 关闭 + 验证（通用引擎适配器）。"""

    key = "task_center_popups"

    def __init__(self, device, close_button=None, rules=None,
                 incident=None, vision_module=None):
        if close_button is None:
            close_button = CloseButtonOverlay(device)
        app_rules = DEFAULT_POPUP_RULES if rules is None else rules
        super().__init__(
            device, _TASK_CENTER_SCOPE,
            tuple(_to_engine_rule(rule) for rule in app_rules),
            close_button=close_button,
            vision=vision_module or vision, incident=incident)

    # ---------- 兼容原有签名 ----------
    def detect(self, screen: Screen = None, visual: bool = True,
               purpose: str = "keep") -> PopupMatch | None:
        """检测当前快照是否有任务中心入口弹窗。"""
        return super().detect(screen, purpose=purpose, visual=visual)

    def clear(self, screen: Screen = None, timeout: float = None,
              settle: float = None, visual: bool = True,
              incident=None, max_rounds: int = None) -> bool:
        """关闭任务中心上的入口弹窗，直到没有阻塞弹窗或失败。

        返回 True 表示当前已无阻塞弹窗（可能本来就无弹窗）；
        False 表示存在弹窗但所有策略都没关掉（已采集事故现场）。
        """
        return super().clear(
            screen=screen, timeout=timeout, max_rounds=max_rounds,
            incident=incident, settle=settle, visual=visual)

    @staticmethod
    def _find_centered_close(screen: Screen, w: int, h: int):
        """屏幕下半部、水平居中的无文案方形图标（红包弹窗底部 X）。"""
        return _engine_find_centered_close(screen, w, h, _CENTER_X_RULE)
