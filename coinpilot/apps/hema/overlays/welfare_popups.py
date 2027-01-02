# -*- coding: utf-8 -*-
"""福利中心入口弹窗守卫。

进入福利中心（本应用的起点页）时可能盖一层入口弹窗，背景里的
「福利中心 / 日常任务」文案仍在，导航器容易误判“已到达”，但任务行实际
被遮罩挡住点不了。具体实现已收敛到河马应用内的 ``overlays/popup_guard.py``
的 ``PopupGuard``，本模块只保留福利中心的规则表与作用域配置：

1. **识别**：
   - XML 文案锚点（优先用弹窗独有文案，避免命中背景任务行）；
   - 视觉模板（``assets/popups/*.png``，需视觉模块支持 ``match_template``）；
   - 未知遮挡层由调用方注入的 ``unknown_detector`` 判定（默认无）。
2. **关闭**：按规则声明的策略顺序尝试，每次动作后验证弹窗消失且仍在
   福利中心。策略：label / anonymous / visual_x / relative_tap / back
   （默认禁用，仅 ``back_safe=True`` 且按完仍在福利中心才允许）。
3. **收尾**：``clear()`` 支持连续关闭多个弹窗，带轮次与总超时上限。

约束：

- 只在 Navigator 到达起点页（福利中心）时调用，不在任务流程中调用；
- 明确排除签到业务浮层（「连续签到得金币」/「立即签到」/「明日签到可领」），
  避免提前关掉任务要操作的弹窗；
- 未知弹窗不盲点：没有匹配规则的遮挡层只记录日志/事故现场并返回未清除；
- 规则表 ``DEFAULT_WELFARE_POPUP_RULES`` 只含真机确认的翻卡结果浮层与
  「翻倍任务开启」弹窗。
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from .. import spec as config
from .popup_guard import (
    PopupGuard, PopupMatch, PopupRule as EnginePopupRule, PopupScope,
    PopupTimings)
from ....screen import Screen

log = logging.getLogger(__name__)

_ASSET_DIR = (Path(__file__).resolve().parent.parent
              / config.WELFARE_POPUP_TEMPLATE_DIR)


class _WelfareTimings:
    """福利中心时序参数：保持对 config 常量动态读取（单测会临时改阈值）。"""

    @property
    def settle(self) -> float:
        return config.WELFARE_POPUP_SETTLE

    @property
    def click_wait(self) -> float:
        return config.WELFARE_POPUP_CLICK_WAIT

    @property
    def verify_timeout(self) -> float:
        return config.WELFARE_POPUP_VERIFY_TIMEOUT

    @property
    def poll_interval(self) -> float:
        return config.WELFARE_POPUP_POLL_INTERVAL

    @property
    def clear_timeout(self) -> float:
        return config.WELFARE_POPUP_CLEAR_TIMEOUT

    @property
    def max_rounds(self) -> int:
        return config.WELFARE_POPUP_MAX_ROUNDS


class PopupRule:
    """一个福利中心入口弹窗的声明式规则（应用侧字段，转换为通用规则）。"""

    def __init__(self, key: str, xml_anchors: tuple[str, ...] = (),
                 template: str | None = None,
                 threshold: float | None = None,
                 confirm_texts: tuple[str, ...] = (),
                 confirm_clickable: bool = False,
                 confirm_rids: tuple[str, ...] = (),
                 close: tuple[str, ...] | None = None,
                 relative_tap: tuple[float, float] | None = None,
                 back_safe: bool = False, enabled: bool = True):
        self.key = key
        self.xml_anchors = xml_anchors
        self.template = template
        self.threshold = (config.WELFARE_POPUP_TEMPLATE_THRESHOLD
                          if threshold is None else threshold)
        self.confirm_texts = confirm_texts
        self.confirm_clickable = confirm_clickable
        self.confirm_rids = confirm_rids
        self.close = (config.WELFARE_POPUP_CLOSE_STRATEGIES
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
            confirm_texts=self.confirm_texts,
            confirm_clickable=self.confirm_clickable,
            confirm_rids=self.confirm_rids,
            template=self.template,
            threshold=self.threshold,
            close=self.close,
            relative_tap=self.relative_tap,
            back_safe=self.back_safe,
        )

    def matches_xml(self, screen: Screen) -> bool:
        """XML / 无障碍树里是否出现该弹窗的独有文案锚点。"""
        if not self.xml_anchors:
            return False
        return screen.contains_text(*self.xml_anchors)


def _to_engine_rule(rule) -> EnginePopupRule:
    if isinstance(rule, EnginePopupRule):
        return rule
    return rule.to_rule()


# 已知入口弹窗：只落地真机确认过的规则，不盲点未知遮挡层。
# 翻卡领金币结果浮层（2026-12-29 设备 201 实测）：
#   「太幸运了，恭喜你直接翻出 8金币」+「放弃翻卡」/「继续看视频翻十位」，
#   盖住福利中心任务列表；只点左侧「放弃翻卡」，绝不点右侧继续看视频。
DEFAULT_WELFARE_POPUP_RULES: tuple[PopupRule, ...] = (
    PopupRule(
        key="flip_card_result",
        xml_anchors=(config.WELFARE_FLIP_CARD_POPUP_ANCHOR,),
        confirm_texts=(config.WELFARE_FLIP_CARD_POPUP_CONFIRM,),
        confirm_clickable=True,
        close=("confirm", "anonymous", "label"),
    ),
    # 2027-01-02 0.202 实测「翻倍任务开启」弹窗：「看内容领取金币」+「去看内容」
    # （会跳走，绝不点），关闭走右上角 iv_stay_close。常盖在签到浮层上面，
    # is_signin_modal 会因背景里的「立即签到」误判成签到浮层而跳过，故排除
    # 判定里放行带本弹窗锚点的画面。
    PopupRule(
        key="stay_promo",
        xml_anchors=(config.WELFARE_STAY_POPUP_ANCHOR,),
        confirm_rids=(config.WELFARE_STAY_POPUP_CLOSE_RID,),
        close=("confirm_rid",),
    ),
)

# 未知新弹窗：不猜相对坐标、不点视觉 X、也不允许按返回键。
UNKNOWN_POPUP_RULE = PopupRule(
    key="unknown_popup",
    close=(),
)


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
    # 2027-01-02 0.202：「翻倍任务开启」原生弹窗会盖在签到浮层上，画面里
    # 仍有背景的「立即签到 +N积分」；此时应识别/关闭翻倍弹窗，不能整屏
    # 当成签到业务浮层跳过。
    if config.WELFARE_STAY_POPUP_ANCHOR in (getattr(screen, "xml", "") or ""):
        return False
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


def _still_in_welfare(screen: Screen) -> bool:
    """关闭后校验：包名不变且仍在福利中心（或其 H5 页面）。"""
    if screen is None:
        return False
    from ..modules.welfare import in_welfare_screen
    try:
        return in_welfare_screen(screen)
    except Exception:
        return False


def _make_scope(device, unknown_detector=None) -> PopupScope:
    def anonymous_close(screen):
        return _anonymous_close(screen, device.window_size())

    return PopupScope(
        name="welfare",
        package=config.APP_PACKAGE,
        display_name="福利中心入口弹窗",
        incident_title="福利中心入口弹窗无法关闭",
        incident_task="welfare_popup",
        timings=_WelfareTimings(),
        still_on_page=_still_in_welfare,
        require_stay_on_page=True,
        exclude=is_signin_modal,
        unknown_rule=_to_engine_rule(UNKNOWN_POPUP_RULE),
        unknown_detector=unknown_detector,
        visual_mode="template",
        visual_default=True,
        template_dir=_ASSET_DIR,
        template_threshold=config.WELFARE_POPUP_TEMPLATE_THRESHOLD,
        label_close=_labeled_close,
        anonymous_close=anonymous_close,
    )


class WelfarePopupGuard(PopupGuard):
    """福利中心入口弹窗的检测 + 关闭 + 验证（通用引擎适配器）。"""

    key = "home_popups"

    def __init__(self, device, rules=None, incident=None, vision_module=None,
                 unknown_detector=None):
        self.unknown_detector = unknown_detector
        app_rules = DEFAULT_WELFARE_POPUP_RULES if rules is None else rules
        scope = _make_scope(device, unknown_detector=unknown_detector)
        super().__init__(
            device, scope,
            tuple(_to_engine_rule(rule) for rule in app_rules),
            close_button=None, vision=vision_module, incident=incident)

    # ---------- 兼容原有签名 ----------
    def detect(self, screen: Screen = None, visual: bool = True,
               purpose: str = "keep") -> PopupMatch | None:
        """检测当前快照是否有福利中心入口弹窗。"""
        return super().detect(screen, purpose=purpose, visual=visual)

    def clear(self, screen: Screen = None, timeout: float = None,
              settle: float = None, visual: bool = True,
              incident=None, max_rounds: int = None) -> bool:
        """关闭福利中心上的入口弹窗，直到没有阻塞弹窗或失败。

        返回 True 表示当前已无阻塞弹窗（可能本来就无弹窗）；
        False 表示存在弹窗但未清除（未知弹窗/所有策略失败/离开福利中心）。
        """
        return super().clear(
            screen=screen, timeout=timeout, max_rounds=max_rounds,
            incident=incident, settle=settle, visual=visual)
