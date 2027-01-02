# -*- coding: utf-8 -*-
"""抖音极速版任务共用逻辑：结构化证据与开始条件。"""
from __future__ import annotations

import logging

from .. import spec as config
from ..modules import home
from ..modules.ids import ModuleId

log = logging.getLogger(__name__)


# ---------- 结构化证据（title/description/button/state 统一口径） ----------
def evidence(title: str = "", description: str = "", button: str = "",
             state: str = "", **extra) -> dict:
    data = {
        "title": title,
        "description": description,
        "button": button,
        "state": state,
    }
    data.update(extra)
    return data


def row_evidence(row, state: str, **extra) -> dict:
    data = evidence(
        title=row.title,
        description=row.description,
        button=row.button_text,
        state=state,
        source=row.source,
    )
    if row.row_bounds is not None:
        data["row_bounds"] = list(row.row_bounds)
    data.update(extra)
    return data


def can_start_from_app(ctx) -> bool:
    """通用开始条件：本应用在前台（首页或赚钱任务面板都算）。"""
    screen = ctx.nav.snapshot()
    if screen.pkg != config.APP_PACKAGE:
        return False
    if home.panel_visible(screen):
        return True
    return home.is_home_screen(screen)


def earn_view(ctx):
    """取赚钱任务面板门面；缺失时返回 None（由任务报 BLOCKED）。"""
    try:
        return ctx.nav.view(ModuleId.EARN)
    except Exception:
        log.debug("获取赚钱任务页面门面失败", exc_info=True)
        return None


def home_view(ctx):
    """取首页信息流页面门面；缺失时返回 None（由任务报 BLOCKED）。"""
    try:
        return ctx.nav.view(ModuleId.HOME)
    except Exception:
        log.debug("获取首页信息流页面门面失败", exc_info=True)
        return None


def reserve_view(ctx):
    """取「天天预约领金币」页门面；缺失时返回 None（由任务报 BLOCKED）。"""
    try:
        return ctx.nav.view(ModuleId.RESERVE)
    except Exception:
        log.debug("获取预约领金币页面门面失败", exc_info=True)
        return None


def ad_view(ctx):
    """取激励广告页门面；缺失时返回 None（由任务报 BLOCKED）。"""
    try:
        return ctx.nav.view(ModuleId.AD)
    except Exception:
        log.debug("获取激励广告页面门面失败", exc_info=True)
        return None
