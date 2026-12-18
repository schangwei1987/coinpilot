# -*- coding: utf-8 -*-
"""金币余额快照作业：构造内部 coin-balance 计划、按需入队与周期兜底。"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any, Iterable

from .scheduling import ScheduleRuleError, next_fire
from .store import ControlError, _plan_tasks

log = logging.getLogger(__name__)

BALANCE_TASK_KEY = "coin-balance"
BALANCE_JOB_TITLE = "余额快照"
# 默认每小时第 50 分钟采集一次（本地时区由 --day-timezone 决定）。
DEFAULT_INCOME_CRON = "50 * * * *"
DISABLED_CRON_VALUES = ("", "0", "off", "none")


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
                         created_by: str = "system", now=None
                         ) -> list[dict[str, Any]]:
    """给指定（或全部未归档）设备投递余额快照作业。"""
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
            continue
        if device.get("archived_at") or device.get("dispatch_paused"):
            continue
        if store.has_pending_balance_job(device_id):
            continue
        if store.has_active_job(device_id, include_queued=False):
            continue
        try:
            job = store.create_job(
                device_id, snapshot, source="schedule", priority=-1,
                created_by=created_by, title=BALANCE_JOB_TITLE, now=now)
        except ControlError as e:
            log.warning("投递余额快照作业失败（%s）: %s", device_id, e)
            continue
        jobs.append(job)
    return jobs


class IncomeCollector:
    """定时兜底：按 cron 规则为空闲设备投递余额快照作业。

    默认 ``50 * * * *``：每小时第 50 分钟执行一次；``cron`` 为空或
    ``0/off/none`` 时关闭。设备忙（有活动作业或待执行快照）时跳过，
    不抢占正常任务。
    """

    def __init__(self, store, *, cron: str = DEFAULT_INCOME_CRON,
                 timezone_name: str = "Asia/Shanghai", clock=None):
        self.store = store
        self.cron = (cron or "").strip()
        self.timezone_name = timezone_name
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_fire: datetime | None = None

    @property
    def enabled(self) -> bool:
        return self.cron.lower() not in DISABLED_CRON_VALUES

    def next_run(self, after=None) -> datetime | None:
        """返回严格晚于 ``after`` 的下一次触发时间（本地时区）。"""
        if not self.enabled:
            return None
        return next_fire(self.cron, self.timezone_name,
                         after if after is not None else self._clock())

    def start(self) -> "IncomeCollector":
        if not self.enabled:
            return self
        if self._thread is not None and self._thread.is_alive():
            return self
        try:
            self._next_fire = self.next_run()
        except ScheduleRuleError as e:
            log.error("余额快照定时规则无效（%s）: %s", self.cron, e)
            return self
        log.info("余额快照定时采集已启用：%s（%s），下次 %s",
                 self.cron, self.timezone_name,
                 self._next_fire.isoformat(timespec="seconds"))
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="income-collector", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def run_once(self, now=None) -> list[dict[str, Any]]:
        return enqueue_balance_jobs(
            self.store, apps=None, created_by="system", now=now)

    def _loop(self) -> None:
        while not self._stop.is_set():
            now = self._clock()
            if self._next_fire is None:
                try:
                    self._next_fire = self.next_run(now)
                except ScheduleRuleError as e:
                    log.error("余额快照定时规则无效（%s）: %s", self.cron, e)
                    return
            wait = (self._next_fire - now).total_seconds()
            if wait > 0:
                if self._stop.wait(wait):
                    return
                continue
            try:
                self.run_once()
            except Exception:
                log.exception("余额快照采集失败")
            try:
                self._next_fire = self.next_run(now)
            except ScheduleRuleError as e:
                log.error("余额快照定时规则无效（%s）: %s", self.cron, e)
                return
