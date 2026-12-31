# -*- coding: utf-8 -*-
"""任务执行器：Watchdog + 恢复阶梯 + 事故现场。

``TaskExecutor`` 负责一个任务从 ``start`` 到 ``finish`` 的执行：

- 每次执行挂一个 Watchdog；Device 操作/任务推进点刷新时钟；
- 任务返回 ``BLOCKED`` / 抛可恢复异常 / Watchdog 超时 → 采集现场 →
  恢复 → 从头重试该任务；
- 恢复阶梯（默认 ``restart_first=True``）：任务自愈 → 重启应用 →
  停用并重新进入 → 回起点页；
- 超过最大恢复次数后返回 ``FAILED``，由上层决定是否继续后续任务；
- ``BLOCKED`` / 失败 / 恢复前后统一采证，证据路径随结果返回。

任务级断点（跳过已完成任务）由 ``runtime.checkpoint.StatefulTaskRunner``
负责，本模块只处理「当前这次任务执行不下去」的情况。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum

from .incident import IncidentRecorder
from .watchdog import RecoveryRequested, Watchdog
from ..tasks.base import (TaskError, TaskResult, TaskStatus,
                           normalize_task_result, resolve_home_module)

log = logging.getLogger(__name__)

MAX_CAPTURES_PER_EXECUTION = 6


class TaskOutcome(str, Enum):
    """归一化最终结果：只有 done / unavailable / limit / failed。

    ``blocked`` / ``interrupted`` 仅作为历史兼容值保留，执行器不再产出。
    """

    DONE = "done"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"
    LIMIT = "limit"
    BLOCKED = "blocked"          # 兼容旧状态，不再作为最终结果
    INTERRUPTED = "interrupted"  # 兼容旧状态，不再作为最终结果


_OUTCOME_DEFAULT_CODES = {
    TaskOutcome.DONE: "done.completed",
    TaskOutcome.UNAVAILABLE: "unavailable.generic",
    TaskOutcome.LIMIT: "limit.incomplete",
    TaskOutcome.FAILED: "failed.generic",
}


@dataclass(frozen=True)
class RecoverySettings:
    io_timeout: float = 120.0
    progress_timeout: float = 600.0
    max_recoveries: int = 3
    incident_dir: str = "debug/incidents"
    capture_on_start_end: bool = False
    screenshot_on_error: bool = True
    keep_days: int = 14
    restart_first: bool = True


@dataclass
class TaskRunResult:
    outcome: TaskOutcome
    error: str = ""            # 异常/框架错误文本；结构化业务原因见 reason
    recoveries: int = 0
    incident: str | None = None
    incidents: list[str] = field(default_factory=list)
    reason: str = ""           # 业务/状态原因（done 也可能有）
    evidence: dict = field(default_factory=dict)
    entered: bool = False      # start() 成功、进入过 run()
    code: str = ""             # 稳定原因码（如 done.completed）

    def __post_init__(self):
        if not self.code:
            self.code = _OUTCOME_DEFAULT_CODES.get(
                self.outcome, "failed.generic")


def _outcome_for(status: TaskStatus) -> TaskOutcome:
    mapping = {
        TaskStatus.DONE: TaskOutcome.DONE,
        TaskStatus.UNAVAILABLE: TaskOutcome.UNAVAILABLE,
        TaskStatus.LIMIT: TaskOutcome.LIMIT,
        # blocked 是瞬态，恢复耗尽或未启用恢复时落最终失败
        TaskStatus.BLOCKED: TaskOutcome.FAILED,
        TaskStatus.FAILED: TaskOutcome.FAILED,
    }
    return mapping.get(status, TaskOutcome.FAILED)


class TaskExecutor:
    """执行单个任务，并在卡死/异常时恢复重试。"""

    def __init__(self, ctx, settings: RecoverySettings,
                 incident: IncidentRecorder | None = None):
        self.ctx = ctx
        self.settings = settings
        self.incident = incident
        self._captures = 0
        self._extra: dict = {}
        self._incidents: list[str] = []
        self._last_incident: str | None = None
        self._capture_policy = "on_blocked"
        self.entered = False

    # ---------- 对外 ----------
    def execute(self, task, item_id: str = "",
                extra: dict | None = None, spec=None) -> TaskRunResult:
        self._extra = dict(extra or {})
        self._incidents = []
        self._last_incident = None
        self._captures = 0
        self.entered = False
        self._capture_policy = getattr(spec, "capture_policy", "on_blocked")
        if spec is not None and getattr(spec, "key", None):
            self._extra.setdefault("task_key", spec.key)
        max_recoveries = (
            spec.max_recoveries
            if spec is not None and spec.max_recoveries is not None
            else self.settings.max_recoveries)
        restart_first = (
            spec.restart_first if spec is not None
            else self.settings.restart_first)
        recover_on_failure = bool(
            getattr(spec, "recover_on_failure", False))
        start_failure_policy = (
            spec.start_failure_policy if spec is not None else "blocked")

        recoveries = 0
        self._capture("task_start", task, item_id, suffix="start",
                      status=TaskStatus.DONE.value)

        while True:
            watchdog = Watchdog(self.settings.io_timeout,
                                self.settings.progress_timeout)
            self._attach(watchdog)
            started = False
            try:
                watchdog.touch_progress("任务开始")
                start_value = task.start(self.ctx)
                start_block_reason = None
                start_block_evidence: dict = {}
                if not isinstance(start_value, bool):
                    early = normalize_task_result(start_value)
                    if early.status is not TaskStatus.BLOCKED:
                        return self._early_result(
                            early, task, item_id, recoveries)
                    start_value = False
                    start_block_reason = early.reason or "暂态阻塞"
                    start_block_evidence = dict(early.evidence)
                if not start_value:
                    reason = start_block_reason or "start returned False"
                    evidence = dict(start_block_evidence)
                    is_locked = getattr(self.ctx.device, "is_locked", None)
                    if not start_block_reason and callable(is_locked):
                        try:
                            if is_locked():
                                reason = "设备锁屏，无法进入任务页面"
                                evidence = {"locked": True}
                        except Exception:
                            pass
                    if start_failure_policy == "unavailable":
                        self._capture(
                            reason, task, item_id, suffix="before",
                            status=TaskStatus.UNAVAILABLE.value,
                            attempt=recoveries + 1,
                            recoveries=recoveries)
                        log.warning("「%s」开始条件不满足（入口不存在/今日"
                                    "已完成），记为 unavailable", task.name)
                        return self._result(
                            TaskOutcome.UNAVAILABLE, reason, recoveries,
                            entered=False, code="unavailable.cannot_enter")
                    self._capture(
                        reason, task, item_id, suffix="before",
                        status=TaskStatus.BLOCKED.value,
                        attempt=recoveries + 1, recoveries=recoveries,
                        evidence=evidence,
                        extra={"recoveries": recoveries})
                    if recoveries >= max_recoveries:
                        log.error("「%s」开始失败且恢复 %d 次仍失败，放弃",
                                  task.name, recoveries)
                        # 开始阶段失败可能把设备留在子页面（例如小说频道），
                        # 不回到起点页会让后续任务的 can_start 全部误判为
                        # 不可用；这里收尾回起点页后再返回失败。
                        try:
                            home_ok = self._ensure_home()
                        except (RecoveryRequested, Exception) as e:
                            log.warning("开始失败后回起点页异常: %s", e)
                            home_ok = False
                        log.info("开始失败后回起点页：%s",
                                 "成功" if home_ok else "失败")
                        return self._result(
                            TaskOutcome.FAILED, reason, recoveries,
                            evidence=evidence, entered=False,
                            code="failed.recovery_exhausted")
                    recoveries += 1
                    log.warning("「%s」开始动作失败：%s；开始第 %d/%d 次恢复",
                                task.name, reason, recoveries,
                                max_recoveries)
                    self._recover(task, recoveries, reason, item_id,
                                  restart_first=restart_first)
                    continue

                started = True
                self.entered = True
                value = task.run(self.ctx)
                result = normalize_task_result(value)
                if result.status is TaskStatus.DONE:
                    self._capture(
                        result.reason or "task_end", task, item_id,
                        suffix="end", status=result.status.value,
                        evidence=result.evidence)
                    if result.reason:
                        log.info("「%s」结束：%s", task.name, result.reason)
                    self._finish(task)
                    return self._result(
                        TaskOutcome.DONE, result.reason, recoveries,
                        evidence=result.evidence, entered=True,
                        code=result.code)
                if result.status is TaskStatus.LIMIT:
                    self._finish(task)
                    return self._result(
                        TaskOutcome.LIMIT, result.reason, recoveries,
                        evidence=result.evidence, entered=True,
                        code=result.code)
                if result.status is TaskStatus.UNAVAILABLE:
                    if self._capture_policy == "always":
                        self._capture(
                            result.reason or "unavailable", task, item_id,
                            suffix="before", status=result.status.value,
                            evidence=result.evidence)
                    self._finish(task)
                    return self._result(
                        TaskOutcome.UNAVAILABLE, result.reason, recoveries,
                        evidence=result.evidence, entered=True,
                        code=result.code)
                if (result.status is TaskStatus.FAILED
                        and not recover_on_failure):
                    self._capture(
                        result.reason or "task failed", task, item_id,
                        suffix="before", status=result.status.value,
                        evidence=result.evidence, attempt=recoveries + 1,
                        recoveries=recoveries)
                    self._finish(task)
                    return self._result(
                        TaskOutcome.FAILED,
                        result.reason or "task failed", recoveries,
                        evidence=result.evidence, entered=True,
                        code=result.code)

                # 瞬态 blocked（或允许恢复的 failed）：恢复阶梯重试
                reason = result.reason or result.status.value
                self._capture(
                    reason, task, item_id, suffix="before",
                    status=result.status.value, evidence=result.evidence,
                    attempt=recoveries + 1, recoveries=recoveries,
                    extra={"recoveries": recoveries, "started": started})
                if recoveries >= max_recoveries:
                    log.error("「%s」恢复 %d 次仍失败，放弃：%s",
                              task.name, recoveries, reason)
                    self._finish(task)
                    result_evidence = dict(result.evidence)
                    result_evidence.setdefault("cause_code", result.code)
                    return self._result(
                        TaskOutcome.FAILED, reason, recoveries,
                        evidence=result_evidence, entered=True,
                        code="failed.recovery_exhausted")
                recoveries += 1
                log.warning("「%s」执行未完成：%s；开始第 %d/%d 次恢复",
                            task.name, reason, recoveries,
                            max_recoveries)
                self._finish(task)
                self._recover(task, recoveries, reason, item_id,
                              restart_first=restart_first)
            except KeyboardInterrupt:
                watchdog.reset()
                # 中断时不执行收尾导航：收尾可能耗时超过代理取消宽限，
                # 进程被强杀会导致 result.json 缺失、作业变成结果未知。
                log.info("用户中断，跳过收尾")
                raise
            except TaskError as e:
                watchdog.reset()
                reason = e.reason or str(e)
                evidence = dict(e.evidence)
                if e.status is TaskStatus.UNAVAILABLE:
                    if self._capture_policy == "always":
                        self._capture(
                            reason, task, item_id, suffix="before",
                            status=e.status.value, evidence=evidence)
                    if started:
                        self._finish(task)
                    return self._result(
                        TaskOutcome.UNAVAILABLE, reason, recoveries,
                        evidence=evidence, entered=started, code=e.code)
                if (e.status is TaskStatus.FAILED
                        and not recover_on_failure):
                    self._capture(
                        reason, task, item_id, suffix="before",
                        status=e.status.value, evidence=evidence,
                        attempt=recoveries + 1, recoveries=recoveries)
                    if started:
                        self._finish(task)
                    return self._result(
                        TaskOutcome.FAILED, reason, recoveries,
                        evidence=evidence, entered=started, code=e.code)
                self._capture(
                    reason, task, item_id, suffix="before",
                    status=e.status.value, evidence=evidence,
                    attempt=recoveries + 1, recoveries=recoveries,
                    extra={"recoveries": recoveries, "started": started})
                if recoveries >= max_recoveries:
                    log.error("「%s」恢复 %d 次仍失败，放弃：%s",
                              task.name, recoveries, reason)
                    if started:
                        self._finish(task)
                    result_evidence = dict(evidence)
                    result_evidence.setdefault("cause_code", e.code)
                    return self._result(
                        TaskOutcome.FAILED, reason, recoveries,
                        evidence=result_evidence, entered=started,
                        code="failed.recovery_exhausted")
                recoveries += 1
                log.warning("「%s」执行异常：%s；开始第 %d/%d 次恢复",
                            task.name, reason, recoveries, max_recoveries)
                if started:
                    self._finish(task)
                self._recover(task, recoveries, reason, item_id,
                              restart_first=restart_first)
            except (RecoveryRequested, Exception) as e:
                watchdog.reset()
                reason = (e.reason if isinstance(e, RecoveryRequested)
                          else f"{type(e).__name__}: {e}")
                self._capture(
                    reason, task, item_id, suffix="before",
                    status="exception",
                    extra={"recoveries": recoveries, "started": started})
                if recoveries >= max_recoveries:
                    log.error("「%s」恢复 %d 次仍失败，放弃：%s",
                              task.name, recoveries, reason)
                    if started:
                        self._finish(task)
                    return self._result(
                        TaskOutcome.FAILED, reason, recoveries,
                        error=reason, entered=started,
                        code="failed.recovery_exhausted")
                recoveries += 1
                log.warning("「%s」执行异常：%s；开始第 %d/%d 次恢复",
                            task.name, reason, recoveries,
                            max_recoveries)
                if started:
                    self._finish(task)
                self._recover(task, recoveries, reason, item_id,
                              restart_first=restart_first)
            finally:
                self._detach(watchdog)

    def _early_result(self, result: TaskResult, task, item_id: str,
                      recoveries: int) -> TaskRunResult:
        """start/can_start 直接返回 TaskResult（如已完成 → D）时收尾。"""
        outcome = _outcome_for(result.status)
        if outcome is TaskOutcome.FAILED:
            self._capture(
                result.reason or "task failed", task, item_id,
                suffix="before", status=result.status.value,
                evidence=result.evidence, attempt=recoveries + 1,
                recoveries=recoveries)
        elif (outcome is TaskOutcome.UNAVAILABLE
              and self._capture_policy == "always"):
            self._capture(
                result.reason or "unavailable", task, item_id,
                suffix="before", status=result.status.value,
                evidence=result.evidence)
        return self._result(
            outcome, result.reason, recoveries, evidence=result.evidence,
            entered=False, code=result.code)

    def _result(self, outcome: TaskOutcome, reason: str,
                recoveries: int, *, error: str = "",
                evidence: dict | None = None,
                entered: bool = False,
                code: str = "") -> TaskRunResult:
        return TaskRunResult(
            outcome,
            error or "",
            recoveries,
            self._last_incident,
            list(self._incidents),
            reason or "",
            dict(evidence or {}),
            bool(entered),
            code,
        )

    # ---------- 恢复 ----------
    def _recover(self, task, attempt: int, reason: str,
                 item_id: str = "", *, restart_first: bool = True) -> None:
        wd = getattr(self.ctx, "watchdog", None)
        if wd is not None:
            wd.reset()

        hook = getattr(task, "recover", None)
        if hook is not None:
            try:
                if hook(self.ctx, reason):
                    log.info("「%s」任务级自愈成功", task.name)
                    self._capture("recovered", task, item_id, suffix="after",
                                  status="recovered",
                                  extra={"attempt": attempt, "step": "task"})
                    return
            except (RecoveryRequested, Exception) as e:
                log.warning("「%s」任务级自愈失败（忽略）: %s", task.name, e)

        if restart_first:
            steps = ("restart_app", "reenter_app", "ensure_home")
        else:
            steps = ("ensure_home", "restart_app", "reenter_app")
        step = steps[min(max(attempt - 1, 0), len(steps) - 1)]
        ok = False
        try:
            if step == "restart_app":
                ok = self._restart_app()
            elif step == "ensure_home":
                ok = self._ensure_home()
            else:
                ok = self._reenter_app()
        except (RecoveryRequested, Exception) as e:
            log.warning("恢复步骤 %s 异常: %s", step, e)
            ok = False

        log.info("恢复步骤 %s：%s", step, "成功" if ok else "失败")
        if ok:
            self._capture("recovered", task, item_id, suffix="after",
                          status="recovered",
                          extra={"attempt": attempt, "step": step})

    def _restart_app(self) -> bool:
        nav = getattr(self.ctx, "nav", None)
        session = getattr(self.ctx, "session", None)
        home = resolve_home_module(self.ctx)
        if nav is not None and hasattr(nav, "restart"):
            return bool(nav.restart(home))
        if session is not None:
            return bool(session.restart())
        return False

    def _ensure_home(self) -> bool:
        nav = getattr(self.ctx, "nav", None)
        return bool(nav is not None
                    and nav.ensure(resolve_home_module(self.ctx)))

    def _reenter_app(self) -> bool:
        nav = getattr(self.ctx, "nav", None)
        session = getattr(self.ctx, "session", None)
        ok = False
        if session is not None:
            session.deactivate()
            ok = bool(session.ensure_home())
        if not ok and nav is not None:
            ok = bool(nav.ensure(resolve_home_module(self.ctx)))
        return ok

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
                 extra: dict | None = None, *, status: str | None = None,
                 evidence: dict | None = None, attempt: int | None = None,
                 recoveries: int | None = None) -> str | None:
        policy = self._capture_policy or "on_blocked"
        if policy == "never":
            return None
        if self._captures >= MAX_CAPTURES_PER_EXECUTION:
            return None
        is_edge = suffix in ("start", "end")
        if is_edge:
            if policy != "always" and not self.settings.capture_on_start_end:
                return None
        elif not self.settings.screenshot_on_error and policy != "always":
            return None
        if self.incident is None:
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
                suffix=suffix, extra=payload, status=status,
                attempt=attempt, recoveries=recoveries, evidence=evidence,
                task_key=payload.get("task_key"))
            self._captures += 1
            self._last_incident = str(path)
            self._incidents.append(str(path))
            log.info("已保存事故现场: %s", path)
            return str(path)
        except (RecoveryRequested, Exception) as e:
            log.warning("保存事故现场失败（忽略）: %s", e)
            return None
