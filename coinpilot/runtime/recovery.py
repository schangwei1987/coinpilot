# -*- coding: utf-8 -*-
"""任务执行器：Watchdog + 恢复阶梯 + 事故现场。

``TaskExecutor`` 负责一个任务从 ``start`` 到 ``finish`` 的执行：

- 每次执行挂一个 Watchdog；Device 操作/任务推进点刷新时钟；
- Watchdog 超时或任务异常 → 采集现场 → 恢复 → 从头重试该任务；
- 恢复阶梯：任务自愈 → 回起点 → 重启应用 → 停用并重新进入；
- 超过 ``max_recoveries`` 后返回 failed，由上层决定是否继续后续任务。

任务级断点（跳过已完成任务）由 ``runtime.checkpoint.StatefulTaskRunner``
负责，本模块只处理「当前这次任务执行不下去」的情况。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum

from .incident import IncidentRecorder
from .watchdog import RecoveryRequested, Watchdog
from ..tasks.base import resolve_home_module

log = logging.getLogger(__name__)


class TaskOutcome(str, Enum):
    DONE = "done"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RecoverySettings:
    io_timeout: float = 120.0
    progress_timeout: float = 600.0
    max_recoveries: int = 3
    incident_dir: str = "debug/incidents"
    capture_on_start_end: bool = False
    screenshot_on_error: bool = True
    keep_days: int = 14


@dataclass
class TaskRunResult:
    outcome: TaskOutcome
    error: str = ""
    recoveries: int = 0
    incident: str | None = None


class TaskExecutor:
    """执行单个任务，并在卡死/异常时恢复重试。"""

    def __init__(self, ctx, settings: RecoverySettings,
                 incident: IncidentRecorder | None = None):
        self.ctx = ctx
        self.settings = settings
        self.incident = incident
        self._captures = 0
        self._extra: dict = {}

    # ---------- 对外 ----------
    def execute(self, task, item_id: str = "",
                extra: dict | None = None) -> TaskRunResult:
        self._extra = dict(extra or {})
        recoveries = 0
        last_incident = None
        self._capture("task_start", task, item_id, suffix="start")

        while True:
            watchdog = Watchdog(self.settings.io_timeout,
                                self.settings.progress_timeout)
            self._attach(watchdog)
            started = False
            try:
                watchdog.touch_progress("任务开始")
                started = bool(task.start(self.ctx))
                if not started:
                    last_incident = self._capture(
                        "start returned False", task, item_id,
                        suffix="before",
                        extra={"recoveries": recoveries})
                    log.warning("「%s」开始动作失败（入口不存在/页面未就绪），"
                                "记为 unavailable", task.name)
                    return TaskRunResult(TaskOutcome.UNAVAILABLE,
                                         "start returned False",
                                         recoveries, last_incident)
                task.run(self.ctx)
                self._capture("task_end", task, item_id, suffix="end")
                self._finish(task)
                return TaskRunResult(TaskOutcome.DONE, "",
                                     recoveries, last_incident)
            except KeyboardInterrupt:
                watchdog.reset()
                if started:
                    self._finish(task)
                raise
            except (RecoveryRequested, Exception) as e:
                watchdog.reset()
                reason = (e.reason if isinstance(e, RecoveryRequested)
                          else f"{type(e).__name__}: {e}")
                last_incident = self._capture(
                    reason, task, item_id, suffix="before",
                    extra={"recoveries": recoveries, "started": started})
                if recoveries >= self.settings.max_recoveries:
                    log.error("「%s」恢复 %d 次仍失败，放弃：%s",
                              task.name, recoveries, reason)
                    if started:
                        self._finish(task)
                    return TaskRunResult(TaskOutcome.FAILED, reason,
                                         recoveries, last_incident)
                recoveries += 1
                log.warning("「%s」执行异常：%s；开始第 %d/%d 次恢复",
                            task.name, reason, recoveries,
                            self.settings.max_recoveries)
                if started:
                    self._finish(task)
                self._recover(task, recoveries, reason, item_id)
            finally:
                self._detach(watchdog)

    # ---------- 恢复 ----------
    def _recover(self, task, attempt: int, reason: str,
                 item_id: str = "") -> None:
        wd = getattr(self.ctx, "watchdog", None)
        if wd is not None:
            wd.reset()

        hook = getattr(task, "recover", None)
        if hook is not None:
            try:
                if hook(self.ctx, reason):
                    log.info("「%s」任务级自愈成功", task.name)
                    self._capture("recovered", task, item_id, suffix="after",
                                  extra={"attempt": attempt, "step": "task"})
                    return
            except (RecoveryRequested, Exception) as e:
                log.warning("「%s」任务级自愈失败（忽略）: %s", task.name, e)

        nav = getattr(self.ctx, "nav", None)
        session = getattr(self.ctx, "session", None)
        step = ""
        ok = False
        try:
            if attempt == 1:
                step = "ensure_home"
                ok = bool(nav is not None
                          and nav.ensure(resolve_home_module(self.ctx)))
            elif attempt == 2:
                step = "restart_app"
                ok = bool(session is not None and session.restart())
            else:
                step = "reenter_app"
                if session is not None:
                    session.deactivate()
                    ok = bool(session.ensure_home())
                if not ok and nav is not None:
                    ok = bool(nav.ensure(resolve_home_module(self.ctx)))
        except (RecoveryRequested, Exception) as e:
            log.warning("恢复步骤 %s 异常: %s", step, e)
            ok = False

        log.info("恢复步骤 %s：%s", step, "成功" if ok else "失败")
        if ok:
            self._capture("recovered", task, item_id, suffix="after",
                          extra={"attempt": attempt, "step": step})

    # ---------- Watchdog 挂载 ----------
    def _attach(self, watchdog: Watchdog) -> None:
        setattr(self.ctx, "watchdog", watchdog)
        device = getattr(self.ctx, "device", None)
        if device is not None:
            setattr(device, "watchdog", watchdog)
        nav = getattr(self.ctx, "nav", None)
        if (nav is not None and self.incident is not None
                and hasattr(nav, "incident")):
            nav.incident = self.incident

    def _detach(self, watchdog: Watchdog) -> None:
        if getattr(self.ctx, "watchdog", None) is watchdog:
            setattr(self.ctx, "watchdog", None)
        device = getattr(self.ctx, "device", None)
        if device is not None and getattr(device, "watchdog", None) is watchdog:
            setattr(device, "watchdog", None)

    # ---------- 收尾 / 证据 ----------
    def _finish(self, task) -> None:
        try:
            task.finish(self.ctx)
        except (RecoveryRequested, Exception) as e:
            log.warning("任务收尾失败（忽略）: %s", e)

    def _capture(self, reason: str, task, item_id: str, suffix: str,
                 extra: dict | None = None) -> str | None:
        is_edge = suffix in ("start", "end")
        if is_edge and not self.settings.capture_on_start_end:
            return None
        if not is_edge and not self.settings.screenshot_on_error:
            return None
        if self.incident is None:
            return None
        if self._captures >= 6:
            return None
        app = getattr(self.ctx, "app", None)
        if app is not None:
            self.incident.app = getattr(app, "key", self.incident.app)
        payload = dict(self._extra)
        if extra:
            payload.update(extra)
        nav = getattr(self.ctx, "nav", None)
        identify = getattr(nav, "identify", None)
        if identify is not None:
            try:
                match = identify()
                payload.setdefault("module", {
                    "module": match.module.value,
                    "score": match.score,
                    "signals": list(match.signals),
                    "overlays": sorted(match.overlays),
                })
            except Exception:
                pass
        try:
            path = self.incident.capture(
                reason, task=getattr(task, "name", ""), item_id=item_id,
                suffix=suffix, extra=payload)
            self._captures += 1
            log.info("已保存事故现场: %s", path)
            return str(path)
        except (RecoveryRequested, Exception) as e:
            log.warning("保存事故现场失败（忽略）: %s", e)
            return None
