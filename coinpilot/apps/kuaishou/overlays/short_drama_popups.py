# -*- coding: utf-8 -*-
"""短剧页阻断弹窗守卫（Short Drama Popup Guard）。

与 ``NovelPopupGuard`` 同构，具体实现已收敛到应用内的
``overlays/popup_guard.py`` 的 ``PopupGuard``，本模块只保留短剧页的
规则表与作用域配置：

- ``anchor_mode="contains"``：弹窗标题文案在短文本节点里子串匹配；
- ``confirm_texts`` / ``confirm_rids``：确认按钮文案 / resource-id；
  标题命中但确认按钮不在无障碍树时，只要还有非 confirm 的兜底策略也允许命中；
- ``share_panel``：底部分享浮层（走 ``find_share_panel`` 语义）；
- ``purpose``：
  - ``keep``（默认，正常观看/核对进度前的清场）：挽留弹窗点「继续观看」/
    右上角 X / 返回，目标是**留在当前页继续看**；
  - ``leave``（主动退出短剧页/详情页时）：挽留弹窗直接点
    「狠心离开 / 直接退出 / 坚持离开」，目标是**真正退出播放页**；
- 关闭后只校验仍在快手包内（与原有短剧守卫语义一致）。

新增弹窗只需在 ``DEFAULT_SHORT_DRAMA_POPUP_RULES`` 增加一条
``ShortDramaPopupRule``，不需要改流程代码。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .popup_guard import (
    PopupGuard, PopupMatch, PopupRule, PopupScope, PopupTimings,
    find_confirm_node as _engine_find_confirm_node, short_labels)
from ....screen import Screen
from .close_button import CloseButtonOverlay

log = logging.getLogger(__name__)


def _has_share_panel(screen: Screen) -> bool:
    from ..modules.short_drama import find_share_panel
    return find_share_panel(screen) is not None


_SHORT_DRAMA_SCOPE = PopupScope(
    name="short_drama",
    package=config.APP_PACKAGE,
    display_name="短剧弹窗",
    incident_title="短剧弹窗无法关闭",
    incident_task="short_drama_popup",
    timings=PopupTimings(
        settle=0.0,
        click_wait=config.SHORT_DRAMA_POPUP_CLICK_WAIT,
        verify_timeout=config.SHORT_DRAMA_POPUP_VERIFY_TIMEOUT,
        poll_interval=config.SHORT_DRAMA_POPUP_POLL_INTERVAL,
        clear_timeout=config.SHORT_DRAMA_POPUP_CLEAR_TIMEOUT,
        max_rounds=config.SHORT_DRAMA_POPUP_MAX_ROUNDS,
    ),
    share_panel_detector=_has_share_panel,
)


class ShortDramaPopupRule:
    """一个短剧页弹窗的声明式规则（字段命名与 NovelPopupRule 对齐）。"""

    def __init__(self, key: str, title_anchors: tuple[str, ...] = (),
                 confirm_texts: tuple[str, ...] = (),
                 confirm_rids: tuple[str, ...] = (),
                 close: tuple[str, ...] = ("confirm", "label", "back"),
                 leave_confirm_texts: tuple[str, ...] = (),
                 leave_close: tuple[str, ...] | None = None,
                 relative_tap: tuple[float, float] | None = None,
                 template: str | None = None, share_panel: bool = False,
                 back_safe: bool = False, enabled: bool = True,
                 priority: int = 100):
        self.key = key
        self.title_anchors = title_anchors
        self.confirm_texts = confirm_texts
        self.confirm_rids = confirm_rids
        self.close = close
        self.leave_confirm_texts = leave_confirm_texts
        self.leave_close = leave_close
        self.relative_tap = relative_tap
        self.template = template
        self.share_panel = share_panel
        self.back_safe = back_safe
        self.enabled = enabled
        self.priority = priority

    def effective_confirm_texts(self, purpose: str = "keep") -> tuple[str, ...]:
        if purpose == "leave" and self.leave_confirm_texts:
            return self.leave_confirm_texts
        return self.confirm_texts

    def effective_close(self, purpose: str = "keep") -> tuple[str, ...]:
        if purpose == "leave" and self.leave_close is not None:
            return self.leave_close
        return self.close

    def to_rule(self) -> PopupRule:
        return PopupRule(
            key=self.key,
            priority=self.priority,
            enabled=self.enabled,
            anchors=self.title_anchors,
            anchor_mode="contains",
            confirm_texts=self.confirm_texts,
            confirm_rids=self.confirm_rids,
            allow_without_confirm=True,
            share_panel=self.share_panel,
            template=self.template,
            close=self.close,
            purpose_confirm_texts=(
                {"leave": self.leave_confirm_texts}
                if self.leave_confirm_texts else {}),
            purpose_close=(
                {"leave": self.leave_close}
                if self.leave_close is not None else {}),
            relative_tap=self.relative_tap,
            back_safe=self.back_safe,
        )

    def matches_xml(self, screen: Screen, purpose: str = "keep") -> bool:
        """只读判断当前快照是否命中该弹窗规则。"""
        return self.to_rule().matches_xml(
            screen, purpose=purpose, scope=_SHORT_DRAMA_SCOPE)


ShortDramaPopupMatch = PopupMatch


def _to_engine_rule(rule) -> PopupRule:
    if isinstance(rule, PopupRule):
        return rule
    return rule.to_rule()


def _short_labels(screen: Screen) -> set[str]:
    return short_labels(screen)


def find_confirm_node(screen: Screen, rule, purpose: str = "keep"):
    """规则命中的确认按钮节点（优先 resource-id，其次文案；有 bounds 才取）。"""
    return _engine_find_confirm_node(
        screen, _to_engine_rule(rule), purpose=purpose)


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


class ShortDramaPopupGuard(PopupGuard):
    """短剧页阻断弹窗的检测 + 关闭 + 验证（通用引擎适配器）。"""

    key = "short_drama_popups"

    def __init__(self, device, close_button=None, rules=None, incident=None):
        if close_button is None:
            close_button = CloseButtonOverlay(device)
        app_rules = (DEFAULT_SHORT_DRAMA_POPUP_RULES
                     if rules is None else rules)
        super().__init__(
            device, _SHORT_DRAMA_SCOPE,
            tuple(_to_engine_rule(rule) for rule in app_rules),
            close_button=close_button, incident=incident)
