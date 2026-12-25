# -*- coding: utf-8 -*-
"""金币余额快照作业：构造内部 coin-balance 计划、默认规则与手动入队。"""
from __future__ import annotations

import logging
import random
from typing import Any, Iterable

from .store import (BALANCE_SCHEDULE_ID, BALANCE_TEMPLATE_ID, ControlError,
                    NotFoundError, _plan_tasks)

log = logging.getLogger(__name__)

BALANCE_TASK_KEY = "coin-balance"
BALANCE_JOB_TITLE = "余额快照"
# 内置「余额快照」模板与默认定时规则（默认停用，由用户在计划页配置/启用）。
BALANCE_TEMPLATE_NAME = "余额快照"
BALANCE_SCHEDULE_NAME = "余额快照"
BALANCE_DEFAULT_CRON = "50 * * * *"
BALANCE_DEFAULT_TIMEZONE = "Asia/Shanghai"


def supported_balance_apps() -> list[str]:
    from ..apps.registry import list_apps
    return [profile.key for profile in list_apps()
            if BALANCE_TASK_KEY in profile.tasks]


def build_balance_snapshot(apps: Iterable[str] | None = None
                           ) -> dict[str, Any] | None:
    """生成只包含 coin-balance 任务的计划快照；没有可用应用时返回 None。"""
    supported = supported_balance_apps()
    if apps is None:
        selected = list(supported)
    else:
        selected = []
        for app in apps:
            if app in supported and app not in selected:
                selected.append(app)
    if not selected:
        return None
    tasks = [{
        "id": f"balance-{app}",
        "app": app,
        "task": BALANCE_TASK_KEY,
        "params": {},
    } for app in selected]
    plan = {
        "version": 2,
        "name": BALANCE_JOB_TITLE,
        "state_key": "coin-balance",
        # 余额快照是一次性只读采集：不能按 state_key 复用当日断点，否则同一天
        # 第二次及之后的快照作业会整轮被跳过（读取不到新余额）。
        "resume": {"enabled": False},
        "default_app": selected[0],
        "rounds": 1,
        "task_interval": 0,
        "tasks": tasks,
    }
    return {"plan": plan}


def ensure_balance_defaults(store, *, now=None) -> dict[str, Any]:
    """补建内置余额快照模板与默认定时规则（幂等）。

    默认规则**停用**、优先级 -1；目标随机放一台现有设备，没有设备时留空，
    由用户在「计划 → 定时」中自行配置目标/频率后启用。用户删除规则后
    （软删除保留记录）不会在下次启动时重新创建。
    """
    snapshot = build_balance_snapshot()
    if snapshot is None:
        return {}
    try:
        template = store.get_template(BALANCE_TEMPLATE_ID)
    except NotFoundError:
        template = None
        for name in (BALANCE_TEMPLATE_NAME, f"{BALANCE_TEMPLATE_NAME}（系统）"):
            try:
                template = store.create_template(
                    name, snapshot, template_id=BALANCE_TEMPLATE_ID, now=now)
                break
            except ControlError:
                continue
        if template is None:
            log.warning("创建内置余额快照模板失败：名称已被占用")
            return {}
    schedules = store.list_schedules(include_deleted=True)
    if any(item.get("template_id") == template["id"]
           or item["id"] == BALANCE_SCHEDULE_ID for item in schedules):
        return {"template": template, "schedule": None,
                "created_schedule": False}
    devices = store.list_devices()
    target_id = random.choice(devices)["id"] if devices else ""
    try:
        schedule = store.create_schedule(
            BALANCE_SCHEDULE_NAME, BALANCE_DEFAULT_CRON,
            BALANCE_DEFAULT_TIMEZONE, "device", target_id, snapshot,
            schedule_id=BALANCE_SCHEDULE_ID,
            busy_policy="skip", misfire_policy="skip", priority=-1,
            enabled=False, created_by="system",
            template_id=template["id"], next_fire_at=None, now=now)
    except ControlError as e:
        log.warning("创建默认余额快照定时规则失败: %s", e)
        return {"template": template, "schedule": None,
                "created_schedule": False}
    return {"template": template, "schedule": schedule,
            "created_schedule": True}


def job_plan_apps(snapshot: Any) -> list[str]:
    """作业计划快照中实际执行的非内部任务所属应用。"""
    apps: list[str] = []
    for item in _plan_tasks(snapshot):
        app = str(item.get("app") or "").strip()
        task = str(item.get("task") or "").strip()
        if not app or task == BALANCE_TASK_KEY:
            continue
        if app not in apps:
            apps.append(app)
    return apps


def enqueue_balance_jobs(store, device_ids: Iterable[str] | None = None,
                         apps: Iterable[str] | None = None, *,
                         created_by: str = "system", now=None,
                         source: str = "manual",
                         skipped: list[dict[str, Any]] | None = None
                         ) -> list[dict[str, Any]]:
    """给指定（或全部未归档）设备投递余额快照作业。

    计划快照优先取内置「余额快照」模板（与定时规则使用同一份计划，保证
    手动与定时行为一致）。``skipped`` 传入列表时记录每台跳过设备及原因
    （archived / device_disabled / dispatch_paused / pending_balance /
    device_busy / not_found / error），供手动触发接口返回。
    """
    snapshot = None
    template_id = None
    if apps is None:
        try:
            template = store.get_template(BALANCE_TEMPLATE_ID)
            definition = template.get("definition")
            if (isinstance(definition, dict)
                    and isinstance(definition.get("plan"), dict)):
                snapshot = definition
                template_id = BALANCE_TEMPLATE_ID
        except (ControlError, KeyError):
            pass
    if snapshot is None:
        snapshot = build_balance_snapshot(apps)
    if snapshot is None:
        return []
    if device_ids is None:
        devices = [device["id"] for device in store.list_devices()]
    else:
        devices = list(dict.fromkeys(device_ids))
    jobs: list[dict[str, Any]] = []
    for device_id in devices:
        try:
            device = store.get_device(device_id)
        except ControlError:
            if skipped is not None:
                skipped.append({"device_id": device_id, "reason": "not_found"})
            continue
        if device.get("archived_at"):
            if skipped is not None:
                skipped.append({"device_id": device_id, "reason": "archived"})
            continue
        if device.get("disabled_at"):
            if skipped is not None:
                skipped.append({"device_id": device_id,
                                "reason": "device_disabled"})
            continue
        if device.get("dispatch_paused"):
            if skipped is not None:
                skipped.append({"device_id": device_id,
                                "reason": "dispatch_paused"})
            continue
        if store.has_pending_balance_job(device_id):
            if skipped is not None:
                skipped.append({"device_id": device_id,
                                "reason": "pending_balance"})
            continue
        if store.has_active_job(device_id, include_queued=False):
            if skipped is not None:
                skipped.append({"device_id": device_id,
                                "reason": "device_busy"})
            continue
        try:
            job = store.create_job(
                device_id, snapshot, source=source, priority=-1,
                template_id=template_id, created_by=created_by,
                title=BALANCE_JOB_TITLE, now=now)
        except ControlError as e:
            log.warning("投递余额快照作业失败（%s）: %s", device_id, e)
            if skipped is not None:
                skipped.append({"device_id": device_id, "reason": "error"})
            continue
        jobs.append(job)
    return jobs
