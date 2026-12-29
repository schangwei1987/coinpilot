# -*- coding: utf-8 -*-
"""小说页阻断弹窗守卫（Novel Popup Guard）。

规则驱动「识别 → 关闭 → 验证」：具体实现已收敛到应用内的
``overlays/popup_guard.py`` 的 ``PopupGuard``，本模块只保留小说页的
规则表与作用域配置：

- ``anchor_mode="exact"``：只在短文案节点里精确匹配标题，并排除小说
  正文 RID（``NOVEL_CONTENT_RIDS``），避免正文里出现同样的词误判；
- 配了 ``confirm_texts`` / ``confirm_rids`` 的规则必须能找到确认按钮；
- 关闭后校验仍在小说页（``is_novel_page``）；
- 关闭策略：``confirm`` / ``positive_rid`` / ``label`` / ``anonymous`` /
  ``relative_tap`` / ``back``（默认禁用，仅 ``back_safe=True`` 且按完仍在
  小说页才允许）。

新增弹窗只需在 ``DEFAULT_NOVEL_POPUP_RULES`` 增加一条 ``NovelPopupRule``，
不需要改流程代码。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .... import timing
from .popup_guard import (
    PopupGuard, PopupMatch, PopupRule, PopupScope, PopupTimings,
    find_confirm_node as _engine_find_confirm_node, short_labels)
from ....screen import Screen
from .close_button import CloseButtonOverlay

log = logging.getLogger(__name__)


def _still_on_novel_page(screen: Screen) -> bool:
    """关闭后校验：包名不变且仍在小说页。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    from ..modules.novel import is_novel_page
    try:
        return is_novel_page(screen)
    except Exception:
        return False


_NOVEL_SCOPE = PopupScope(
    name="novel",
    package=config.APP_PACKAGE,
    display_name="小说弹窗",
    incident_title="小说弹窗无法关闭",
    incident_task="novel_popup",
    timings=PopupTimings(
        settle=0.0,
        click_wait=config.NOVEL_POPUP_CLICK_WAIT,
        verify_timeout=config.NOVEL_POPUP_VERIFY_TIMEOUT,
        poll_interval=config.NOVEL_POPUP_POLL_INTERVAL,
        clear_timeout=config.NOVEL_POPUP_CLEAR_TIMEOUT,
        max_rounds=config.NOVEL_POPUP_MAX_ROUNDS,
    ),
    still_on_page=_still_on_novel_page,
)


class NovelPopupRule:
    """一个小说页弹窗的声明式规则（应用侧字段，转换为通用 PopupRule）。"""

    def __init__(self, key: str, title_anchors: tuple[str, ...] = (),
                 anchor_mode: str = "exact",
                 confirm_texts: tuple[str, ...] = (),
                 confirm_rids: tuple[str, ...] = (),
                 close: tuple[str, ...] = ("confirm",),
                 relative_tap: tuple[float, float] | None = None,
                 template: str | None = None, back_safe: bool = False,
                 enabled: bool = True, priority: int = 100):
        self.key = key
        self.title_anchors = title_anchors
        self.anchor_mode = anchor_mode
        self.confirm_texts = confirm_texts
        self.confirm_rids = confirm_rids
        self.close = close
        self.relative_tap = relative_tap
        self.template = template
        self.back_safe = back_safe
        self.enabled = enabled
        self.priority = priority

    def to_rule(self) -> PopupRule:
        return PopupRule(
            key=self.key,
            priority=self.priority,
            enabled=self.enabled,
            anchors=self.title_anchors,
            anchor_mode=self.anchor_mode,
            exclude_rids=config.NOVEL_CONTENT_RIDS,
            confirm_texts=self.confirm_texts,
            confirm_rids=self.confirm_rids,
            allow_without_confirm=False,
            template=self.template,
            close=self.close,
            relative_tap=self.relative_tap,
            back_safe=self.back_safe,
        )

    def matches_xml(self, screen: Screen) -> bool:
        """只读判断当前快照是否命中该弹窗规则。"""
        return self.to_rule().matches_xml(screen, scope=_NOVEL_SCOPE)


NovelPopupMatch = PopupMatch


def _to_engine_rule(rule) -> PopupRule:
    if isinstance(rule, PopupRule):
        return rule
    return rule.to_rule()


def _short_labels(screen: Screen) -> set[str]:
    """界面短文案集合（排除小说正文/简介，避免正文词误当弹窗锚点）。"""
    return short_labels(screen, config.NOVEL_CONTENT_RIDS)


def find_confirm_node(screen: Screen, rule):
    """规则命中的确认按钮节点（优先 resource-id，其次文案）。"""
    return _engine_find_confirm_node(screen, _to_engine_rule(rule))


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

# 退出阅读页/频道页时的确认弹窗：只在 NovelModule.leave_step 退出场景使用，
# 不放进 DEFAULT_NOVEL_POPUP_RULES，避免观看/选书流程把退出确认当成普通
# 阻断弹窗点掉。标题是原始 XML 子串（「确定要退出阅读吗」等长文案）。
NOVEL_LEAVE_POPUP_RULES = (
    NovelPopupRule(
        key="exit_confirm",
        title_anchors=config.NOVEL_EXIT_CONFIRM_HINTS,
        anchor_mode="xml",
        confirm_texts=config.NOVEL_EXIT_CONFIRM_BUTTONS,
        close=("confirm",),
    ),
)


class NovelPopupGuard(PopupGuard):
    """小说页阻断弹窗的检测 + 关闭 + 验证（通用引擎适配器）。"""

    key = "novel_popups"

    def __init__(self, device, close_button=None, rules=None,
                 incident=None):
        if close_button is None:
            close_button = CloseButtonOverlay(device)
        app_rules = DEFAULT_NOVEL_POPUP_RULES if rules is None else rules
        super().__init__(
            device, _NOVEL_SCOPE,
            tuple(_to_engine_rule(rule) for rule in app_rules),
            close_button=close_button, incident=incident)
