# -*- coding: utf-8 -*-
"""河马其它页面散落阻断弹窗的规则表。

当前包含看剧页「青少年模式」引导弹窗：遮罩压暗页面并拦截上滑，只点
「我知道了」，绝不点「开启青少年模式」。规则声明在本模块，关闭动作由
应用内公共弹窗守卫引擎（``popup_guard.py``）执行。
"""
from __future__ import annotations

import logging

from .. import spec as config
from .popup_guard import (
    PopupGuard, PopupRule, PopupScope, PopupTimings, find_confirm_node)

log = logging.getLogger(__name__)


DRAMA_POPUP_SCOPE = PopupScope(
    name="drama",
    package=config.APP_PACKAGE,
    display_name="看剧弹窗",
    incident_title="看剧弹窗无法关闭",
    incident_task="drama_popup",
    timings=PopupTimings(
        settle=0.0,
        click_wait=config.TEEN_MODE_DISMISS_WAIT,
        verify_timeout=0.5,
        poll_interval=0.2,
        clear_timeout=2.0,
        max_rounds=1,
    ),
)

DRAMA_POPUP_RULES = (
    PopupRule(
        key="teen_mode",
        anchors=(config.TEEN_MODE_POPUP_TITLE,),
        anchor_mode="xml",
        confirm_texts=(config.TEEN_MODE_CONFIRM_TEXT,),
        close=("confirm",),
    ),
)


def find_teen_mode_popup(screen):
    """返回看剧页「青少年模式」弹窗的「我知道了」节点；没有返回 None。"""
    if screen is None or not getattr(screen, "nodes", None):
        return None
    rule = DRAMA_POPUP_RULES[0]
    if not rule.matches_xml(screen, scope=DRAMA_POPUP_SCOPE):
        return None
    return find_confirm_node(screen, rule)


class DramaPopupGuard(PopupGuard):
    key = "drama_popups"

    def __init__(self, device, rules=None, close_button=None, incident=None,
                 vision=None):
        super().__init__(
            device, DRAMA_POPUP_SCOPE,
            DRAMA_POPUP_RULES if rules is None else rules,
            close_button=close_button, vision=vision, incident=incident)
