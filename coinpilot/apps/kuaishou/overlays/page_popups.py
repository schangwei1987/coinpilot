# -*- coding: utf-8 -*-
"""其它页面散落阻断弹窗的规则表。

把原先散落在任务/模块里的阻断弹窗统一声明为规则，复用应用内公共弹窗
守卫引擎（``popup_guard.py``）：

- 广告页挽留框（``close_view``）；
- 退出直播间挽留弹窗（点「退出直播间/离开直播间/狠心离开/确认离开」）；
- 饭补领奖浮层（底部居中无文案 X）与饭补确认弹窗；
- 走路奖励确认弹窗；
- 抽奖结果弹窗（「开心收下」/右上角关闭 X）。

业务弹窗（打卡子任务抽屉、投币瓜分 OCR 弹窗、金币大挑战领奖浮层等）
仍留在各自流程里，不进本规则表。
"""
from __future__ import annotations

import logging

from .. import spec as config
from .... import timing
from ....screen import Screen
from .close_button import CloseButtonOverlay
from .popup_guard import PopupGuard, PopupRule, PopupScope, PopupTimings

log = logging.getLogger(__name__)


def _scope(name: str, display_name: str,
           timings: PopupTimings) -> PopupScope:
    return PopupScope(
        name=name,
        package=config.APP_PACKAGE,
        display_name=display_name,
        incident_title=f"{display_name}无法关闭",
        incident_task=f"{name}_popup",
        timings=timings,
    )


# ---- 广告页挽留框 ----
AD_POPUP_SCOPE = _scope("ad", "广告弹窗", PopupTimings(
    settle=0.0, click_wait=config.CLOSE_TAP_WAIT,
    verify_timeout=2.0, poll_interval=0.2,
    clear_timeout=3.0, max_rounds=1))

AD_POPUP_RULES = (
    PopupRule(
        key="ad_retention",
        anchors=(config.AD_CLOSE_DESC,),   # close_view
        anchor_mode="exact",
        close=("close_view",),
    ),
)

# ---- 退出直播间挽留弹窗 ----
LIVE_POPUP_SCOPE = _scope("live", "直播弹窗", PopupTimings(
    settle=0.0, click_wait=1.0,
    verify_timeout=1.0, poll_interval=0.2,
    clear_timeout=3.0, max_rounds=1))

LIVE_POPUP_RULES = (
    PopupRule(
        key="live_exit_retention",
        confirm_texts=config.LIVE_EXIT_POPUP_TEXTS,
        close=("confirm",),
    ),
)

# ---- 饭补领奖浮层 / 饭补确认弹窗 ----
MEAL_POPUP_SCOPE = _scope("meal", "饭补弹窗", PopupTimings(
    settle=0.0, click_wait=0.8,
    verify_timeout=1.0, poll_interval=0.2,
    clear_timeout=3.0, max_rounds=2))

MEAL_REWARD_POPUP_RULES = (
    PopupRule(
        key="meal_reward",
        anchors=config.MEAL_REWARD_POPUP_HINTS,
        anchor_mode="xml",
        close=("center_x",),
        close_classes=(),
        close_min_px=30,
        close_max_px=240,
        center_x_max_offset_ratio=0.12,
        center_x_min_y_ratio=0.50,
    ),
)

MEAL_POPUP_RULES = MEAL_REWARD_POPUP_RULES + (
    PopupRule(
        key="meal_confirm",
        confirm_texts=config.MEAL_POPUP_OK_TEXTS,
        confirm_clickable=True,
        close=("confirm",),
    ),
)

# ---- 走路奖励确认弹窗 ----
WALK_POPUP_SCOPE = _scope("walk", "走路弹窗", PopupTimings(
    settle=0.0, click_wait=0.8,
    verify_timeout=1.0, poll_interval=0.2,
    clear_timeout=3.0, max_rounds=2))

WALK_POPUP_RULES = (
    PopupRule(
        key="walk_confirm",
        confirm_texts=config.WALK_POPUP_OK_TEXTS,
        confirm_clickable=True,
        close=("confirm",),
    ),
)

# ---- 抽奖结果弹窗 ----
LUCKY_DRAW_POPUP_SCOPE = _scope("lucky_draw", "抽奖弹窗", PopupTimings(
    settle=0.0, click_wait=0.5,
    verify_timeout=config.LUCKY_DRAW_ACTION_TIMEOUT,
    poll_interval=config.LUCKY_DRAW_POLL_INTERVAL,
    clear_timeout=config.LUCKY_DRAW_ACTION_TIMEOUT + 2.0,
    max_rounds=1))

LUCKY_DRAW_POPUP_RULES = (
    PopupRule(
        key="draw_result",
        anchors=(*config.LUCKY_DRAW_DRAW_POPUP_HINTS,
                 config.LUCKY_DRAW_DRAW_CLAIM_TEXT),
        anchor_mode="xml",
        close=("draw_close",),
    ),
)


class PagePopupGuard(PopupGuard):
    """页面级弹窗守卫基类：子类只需声明 scope / default_rules。"""

    key = "page_popups"
    scope: PopupScope | None = None
    default_rules: tuple[PopupRule, ...] = ()

    def __init__(self, device, rules=None, close_button=None, incident=None,
                 vision=None):
        if close_button is None:
            close_button = CloseButtonOverlay(device)
        super().__init__(
            device, self.scope,
            self.default_rules if rules is None else rules,
            close_button=close_button, vision=vision, incident=incident)


class AdPopupGuard(PagePopupGuard):
    key = "ad_popups"
    scope = AD_POPUP_SCOPE
    default_rules = AD_POPUP_RULES


class LivePopupGuard(PagePopupGuard):
    key = "live_popups"
    scope = LIVE_POPUP_SCOPE
    default_rules = LIVE_POPUP_RULES


class MealPopupGuard(PagePopupGuard):
    key = "meal_popups"
    scope = MEAL_POPUP_SCOPE
    default_rules = MEAL_POPUP_RULES


class WalkPopupGuard(PagePopupGuard):
    key = "walk_popups"
    scope = WALK_POPUP_SCOPE
    default_rules = WALK_POPUP_RULES


class LuckyDrawPopupGuard(PagePopupGuard):
    key = "lucky_draw_popups"
    scope = LUCKY_DRAW_POPUP_SCOPE
    default_rules = LUCKY_DRAW_POPUP_RULES

    def _build_strategies(self):
        strategies = dict(super()._build_strategies())
        strategies["draw_close"] = self._strategy_draw_close
        return strategies

    def _strategy_draw_close(self, match, screen) -> bool:
        """抽奖结果弹窗：「开心收下」（或外层可点击容器）→ 右上角关闭 X。"""
        if screen is None:
            return False
        from ..modules.lucky_draw import find_draw_popup_claim
        node = find_draw_popup_claim(screen)
        if node is None or not node.bounds:
            return False
        log.info("  点击抽奖结果弹窗关闭控件 @ %s", node.bounds)
        self.device.click_bounds(node.bounds)
        return True


def close_ad_retention(device, close_button=None, screen: Screen = None,
                       timeout: float = 0.0) -> bool:
    """关闭广告挽留框（close_view）。

    ``timeout > 0``：轮询等待弹窗出现（返回键后挽留框有 1~2 秒动画）；
    ``timeout <= 0``：只检查当前快照，出现即关闭。
    """
    guard = AdPopupGuard(device, close_button=close_button)
    if timeout and timeout > 0:
        def step():
            if guard.detect() is None:
                return None
            return True if guard.clear(settle=0.0) else None

        return bool(timing.poll(step, timeout, interval=0.5,
                                desc="等待广告挽留弹窗"))
    if guard.clear(screen=screen, settle=0.0):
        return guard.last_cleared_count > 0
    return False
