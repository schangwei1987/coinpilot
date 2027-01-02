# -*- coding: utf-8 -*-
"""河马剧场任务共用逻辑：统一入口查找、证据与缺失语义。

对齐快手 ``require_task_entry``：

- 导航/进入福利中心失败 → 返回 ``None``（瞬态，调用方按 BLOCKED 处理）；
- 扫描确认到底且所有屏可读仍无入口 → 抛 ``TaskUnavailableError``；
- 扫描未到底 / 存在不可读屏（H5 节点缺失且无 OCR）/ 页面离开 → 返回
  ``None``（瞬态），不得伪装成已完成。
"""
from __future__ import annotations

import logging
from contextlib import nullcontext

from .. import spec as config
from ..modules import welfare
from ..modules.ids import ModuleId
from ....tasks.base import TaskUnavailableError

log = logging.getLogger(__name__)


def adb_dump_mode(device):
    """福利中心 H5 列表定位期间临时切到 adb dump（不支持时为空操作）。"""
    fn = getattr(device, "adb_dump_mode", None)
    return fn() if callable(fn) else nullcontext()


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


def entry_evidence(entry, state: str, **extra) -> dict:
    data = evidence(
        title=entry.title,
        description=entry.description,
        button=entry.button_text,
        state=state,
        source=entry.source,
    )
    if entry.row_bounds is not None:
        data["row_bounds"] = list(entry.row_bounds)
    data.update(extra)
    return data


def report_evidence(report, state: str, row=None, fallback_title: str = "",
                    **extra) -> dict:
    if row is not None:
        data = row_evidence(row, state)
    else:
        data = evidence(title=fallback_title, state=state)
    data.update({
        "pages": report.pages,
        "readable_pages": report.readable_pages,
        "unreadable_pages": report.unreadable_pages,
        "reached_bottom": report.reached_bottom,
        "saw_task_list": report.saw_task_list,
        "stuck": report.stuck,
        "dom_present": report.dom_present,
    })
    data.update(extra)
    return data


def can_start_from_home(ctx) -> bool:
    """河马任务通用开始条件：本应用在前台且停在福利中心或看剧页。"""
    screen = ctx.nav.snapshot()
    if screen.pkg != config.APP_PACKAGE:
        return False
    if welfare.in_welfare_screen(screen):
        return True
    return (ctx.nav.identify_screen(screen).module
            is ModuleId.DRAMA)


def set_task_entry(ctx, entry) -> None:
    """把命中的入口写入 ``ctx.task_entry``（测试假对象无该字段时忽略）。"""
    if entry is None:
        return
    try:
        ctx.task_entry = entry
    except Exception:
        log.debug("写入 ctx.task_entry 失败（忽略）", exc_info=True)


def require_task_entry(view, task_key: str, label: str = "", **kwargs):
    """查找任务入口并统一缺失语义。

    返回 ``TaskEntry`` 或 ``None``；确认不存在时抛 ``TaskUnavailableError``。
    """
    lookup = welfare.locate_task_entry(view, task_key, **kwargs)
    if lookup.found:
        return lookup.entry
    if lookup.state == "not_found":
        evidence_data = {"task": label or task_key, "task_key": task_key}
        evidence_data.update(lookup.evidence())
        raise TaskUnavailableError("未找到任务入口", evidence_data,
                                   code="unavailable.entry_missing")
    log.warning("未能确认任务入口（%s）：state=%s evidence=%s",
                label or task_key, lookup.state, lookup.evidence())
    return None


def welfare_view(ctx, timeout: float | None = None):
    """取得福利中心页面门面并在不可见时尝试进入；失败返回 None。"""
    try:
        view = ctx.nav.view(ModuleId.WELFARE)
    except Exception:
        log.exception("获取福利中心页面门面失败")
        return None
    if view is None:
        return None
    if view.is_visible():
        return view
    if ctx.nav.ensure(ModuleId.WELFARE, timeout=timeout, restarts=0):
        return view
    if view.enter(timeout=timeout):
        return view
    return None
