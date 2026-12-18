# -*- coding: utf-8 -*-
"""河马剧场任务共用逻辑：统一入口查找与缺失语义。

对齐快手 ``require_task_entry``：

- 导航/进入福利中心失败 → 返回 ``None``（瞬态，调用方按 BLOCKED 处理）；
- 扫描确认到底且所有屏可读仍无入口 → 抛 ``TaskUnavailableError``；
- 扫描未到底 / 存在不可读屏（H5 节点缺失且无 OCR）/ 页面离开 → 返回
  ``None``（瞬态），不得伪装成已完成。
"""
from __future__ import annotations

import logging

from ..modules import welfare
from ..modules.ids import ModuleId
from ....tasks.base import TaskUnavailableError

log = logging.getLogger(__name__)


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
        evidence = {"task": label or task_key, "task_key": task_key}
        evidence.update(lookup.evidence())
        raise TaskUnavailableError("未找到任务入口", evidence)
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
