# -*- coding: utf-8 -*-
"""任务级断点状态与状态感知的执行器。

状态文件按「设备 / 方案 / 自然日」保存，条目按 ``PlanItem.item_id`` 记录：

- ``pending``      未开始
- ``running``      上次进程在该任务中途退出 → 下次从头重做
- ``done``         正常完成 → 下次跳过（可选 is_done 复核）
- ``unavailable``  开始条件不满足 → 下次重新检查
- ``failed``       异常/启动失败 → 按 max_attempts 重试
- ``blocked``      卡住/恢复耗尽 → 按 max_attempts 重试
- ``limit``        调试上限到达 → 本次运行视为完成
- ``interrupted``  Ctrl+C → 下次重试

本模块只做任务级断点；任务内部进度不恢复（符合当前规划）。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..runner import TaskRunner
from .context import task_context
from .observer import (STEP_BLOCKED, STEP_DONE, STEP_FAILED,
                       STEP_INTERRUPTED, STEP_LIMIT, STEP_SKIPPED,
                       STEP_UNAVAILABLE, StepRef, notify)
from .recovery import TaskExecutor, TaskOutcome
from .state import StateStore
from ..tasks.base import (TaskError, TaskStatus, normalize_task_result)

log = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_UNAVAILABLE = "unavailable"
STATUS_FAILED = "failed"
STATUS_BLOCKED = "blocked"
STATUS_LIMIT = "limit"
STATUS_INTERRUPTED = "interrupted"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class TaskExecution:
    """一次实际执行所需的全部信息。"""

    item: object                 # PlanItem
    task: object                 # BaseTask
    spec: object                 # TaskSpec
    params: dict = field(default_factory=dict)


class RunState:
    """单设备、单方案、单自然日的任务级断点状态。"""

    SCHEMA = 1

    def __init__(self, store: StateStore, plan, *, device: str = "",
                 run_id: str = "", plan_hash: str = "", resumable: bool = True):
        self.store = store
        self.plan = plan
        self.device = device
        self.run_id = run_id
        self.plan_hash = plan_hash
        self.resumable = resumable
        self.data = store.load()
        previous_hash = (self.data.get("plan") or {}).get("sha256")
        self.plan_changed = bool(previous_hash and plan_hash
                                 and previous_hash != plan_hash)
        self._ensure_root()

    # ---------- 根节点 ----------
    def _ensure_root(self) -> None:
        data = self.data
        if data.get("schema") != self.SCHEMA:
            data["schema"] = self.SCHEMA
        plan_info = data.setdefault("plan", {})
        plan_info["path"] = getattr(self.plan, "source", "")
        plan_info["name"] = getattr(self.plan, "name", "")
        plan_info["state_key"] = self.store.plan_key
        plan_info["sha256"] = self.plan_hash
        data["device"] = self.device or data.get("device", "")
        data["date"] = self.store.date
        data.setdefault("run_id", self.run_id)
        data["last_run_id"] = self.run_id
        data.setdefault("rounds", {})
        self.save()

    def save(self) -> None:
        self.data["updated_at"] = _now()
        self.store.save(self.data)

    # ---------- 轮次 ----------
    def round(self, round_no: int, create: bool = True) -> dict:
        rounds = self.data.setdefault("rounds", {})
        key = str(round_no)
        if key not in rounds and create:
            rounds[key] = {"status": "running", "started_at": _now(),
                           "finished_at": None, "items": {}}
            self.save()
        return rounds.get(key, {})

    def round_done(self, round_no: int) -> bool:
        # 方案内容变化时重开已完成轮次：已完成条目仍会跳过，新条目会执行
        if self.plan_changed:
            return False
        return self.round(round_no, create=False).get("status") == "done"

    def finish_round(self, round_no: int) -> None:
        record = self.round(round_no)
        record["status"] = "done"
        record["finished_at"] = _now()
        self.save()

    def round_complete(self, round_no: int, max_attempts: int = 2) -> bool:
        """所有条目都到达终态时才认为整轮完成。

        ``unavailable`` / ``interrupted`` / ``running`` / ``pending``
        以及还能重试的 ``failed`` 都不算终态，保留断点供下次重试。
        """
        record = self.round(round_no, create=False)
        enabled_ids = {
            item.item_id for item in getattr(self.plan, "items", [])
            if getattr(item, "enabled", True)
        }
        for item_id, item in record.get("items", {}).items():
            if enabled_ids and item_id not in enabled_ids:
                continue
            status = item.get("status")
            if status == STATUS_DONE:
                continue
            if (status in (STATUS_FAILED, STATUS_BLOCKED)
                    and int(item.get("attempts", 0)) >= max_attempts):
                continue
            return False
        return True

    # ---------- 条目 ----------
    def item(self, round_no: int, item_id: str, create: bool = True) -> dict:
        round_record = self.round(round_no)
        items = round_record.setdefault("items", {})
        if item_id not in items and create:
            items[item_id] = {"status": STATUS_PENDING, "attempts": 0,
                              "recoveries": 0}
            self.save()
        return items.get(item_id, {})

    def params_for(self, round_no: int, item) -> dict:
        """已开始过的任务复用上次抽样参数；未开始的任务重新抽样。"""
        record = self.item(round_no, item.item_id)
        stored = record.get("params")
        if stored:
            return dict(stored)
        return item.resolved_params()

    def update_item(self, round_no: int, item_id: str, **fields) -> dict:
        record = self.item(round_no, item_id)
        record.update(fields)
        self.save()
        return record

    def mark_running(self, round_no: int, item_id: str, *, app: str,
                     task: str, index: int, params: dict) -> dict:
        record = self.item(round_no, item_id)
        record.update({
            "app": app,
            "task": task,
            "index": index,
            "status": STATUS_RUNNING,
            "outcome": "",
            "code": "",
            "attempts": int(record.get("attempts", 0)) + 1,
            "params": dict(params),
            "started_at": _now(),
            "finished_at": None,
            "duration_s": 0.0,
            "error": None,
            "reason": "",
            "evidence": {},
            "entered": False,
            "recoveries": 0,
        })
        self.save()
        return record

    def mark_finished(self, round_no: int, item_id: str, status: str,
                      outcome: str = "", error: Any = None,
                      incident: str | None = None,
                      incidents: list[str] | None = None,
                      reason: str = "", evidence: dict | None = None,
                      entered: bool | None = None,
                      recoveries: int | None = None,
                      code: str = "") -> dict:
        record = self.item(round_no, item_id)
        started = record.get("started_at")
        record.update({
            "status": status,
            "outcome": outcome or status,
            "code": code or "",
            "finished_at": _now(),
            "error": error,
            "reason": reason or "",
            "evidence": dict(evidence or {}),
            "incident": incident,
            "incidents": list(incidents or []),
        })
        if entered is not None:
            record["entered"] = bool(entered)
        if recoveries is not None:
            record["recoveries"] = int(recoveries)
        if started:
            try:
                start_ts = datetime.fromisoformat(started)
                end_ts = datetime.fromisoformat(record["finished_at"])
                record["duration_s"] = round(
                    (end_ts - start_ts).total_seconds(), 1)
            except (TypeError, ValueError):
                pass
        self.save()
        return record


class StatefulTaskRunner(TaskRunner):
    """在 TaskRunner 基础上接入 RunState 与任务完成态探测。"""

    def __init__(self, ctx, executions: list[TaskExecution], state: RunState,
                 round_no: int, between_tasks=None, max_attempts: int = 2,
                 verify_done: bool = True, recovery=None, incident=None,
                 observer=None):
        super().__init__(ctx, [item.task for item in executions],
                         between_tasks=between_tasks,
                         recovery=recovery, incident=incident,
                         observer=observer)
        self.executions = list(executions)
        self.state = state
        self.round_no = round_no
        self.max_attempts = max(1, int(max_attempts))
        self.verify_done = bool(verify_done)

    @staticmethod
    def _observed_outcome(record: dict, executed: bool) -> tuple[str, str, str, str]:
        """断点记录 → (step outcome, reason, error, code)。

        最终 outcome 只有 done / limit / unavailable / failed；断点里
        done/limit 跳过分别输出 D/L，重试耗尽输出 F。
        """
        status = record.get("status")
        reason = str(record.get("reason") or "")
        error = str(record.get("error") or "")
        code = str(record.get("code") or "")
        if not reason:
            reason = error
        if executed:
            if status == STATUS_DONE:
                return STEP_DONE, reason, error, code or "done.completed"
            if status == STATUS_LIMIT:
                return STEP_LIMIT, reason, error, code or "limit.incomplete"
            if status == STATUS_UNAVAILABLE:
                return STEP_UNAVAILABLE, reason, error, code or "unavailable.generic"
            if status == STATUS_INTERRUPTED:
                return (STEP_FAILED, reason or "用户中断", error,
                        code or "failed.interrupted")
            return STEP_FAILED, reason, error, code or "failed.generic"
        if status == STATUS_DONE:
            return (STEP_DONE, reason or "检查已完成，无需执行", error,
                    "done.already_done")
        if status == STATUS_LIMIT:
            return (STEP_LIMIT, reason or "未达完成条件", error,
                    code or "limit.incomplete")
        if status == STATUS_UNAVAILABLE:
            return (STEP_UNAVAILABLE, reason or "开始条件不满足", error,
                    code or "unavailable.cannot_enter")
        if status == STATUS_INTERRUPTED:
            return (STEP_FAILED, reason or "用户中断", error,
                    code or "failed.interrupted")
        if status in (STATUS_FAILED, STATUS_BLOCKED):
            return (STEP_FAILED, reason or "重试次数已用尽", error,
                    code or "failed.recovery_exhausted")
        return STEP_FAILED, reason or "未执行", error, code or "failed.generic"

    def run(self) -> bool:
        if not self._ensure_start():
            log.error("无法回到起点页，任务终止")
            return False

        for index, execution in enumerate(self.executions):
            if index and self.between_tasks is not None:
                self.between_tasks()
            item = execution.item
            task = execution.task
            ref = StepRef(app=item.app, task=item.key,
                          name=getattr(task, "name", ""),
                          item_id=item.item_id, round_no=self.round_no)
            notify(self.observer, "on_step_begin", ref)
            before = self.state.item(self.round_no, item.item_id,
                                     create=False)
            attempts_before = int(before.get("attempts", 0))
            outcome = STEP_FAILED
            entered = False
            reason = ""
            error = ""
            evidence: dict = {}
            recoveries = 0
            incidents: list[str] = []
            code = ""
            try:
                with task_context(
                        device=getattr(self.ctx.device, "serial", "-"),
                        app=item.app, round=self.round_no,
                        item_id=item.item_id, task=item.key):
                    self._run_one(execution)
                record = self.state.item(self.round_no, item.item_id,
                                         create=False)
                executed = int(record.get("attempts", 0)) > attempts_before
                entered = executed and bool(record.get("entered", False))
                outcome, reason, error, code = self._observed_outcome(
                    record, executed)
                evidence = dict(record.get("evidence") or {})
                recoveries = int(record.get("recoveries") or 0)
                incidents = list(record.get("incidents") or [])
            except KeyboardInterrupt:
                record = self.state.item(self.round_no, item.item_id,
                                         create=False)
                executed = int(record.get("attempts", 0)) > attempts_before
                entered = executed and bool(record.get("entered", False))
                outcome = STEP_FAILED
                reason = "用户中断"
                error = str(record.get("error") or reason)
                code = "failed.interrupted"
                evidence = dict(record.get("evidence") or {})
                recoveries = int(record.get("recoveries") or 0)
                incidents = list(record.get("incidents") or [])
                raise
            finally:
                notify(self.observer, "on_step_end", ref, outcome,
                       attempted=entered, entered=entered, reason=reason,
                       error=error, evidence=evidence,
                       recoveries=recoveries, incidents=incidents,
                       code=code)

        log.info("=" * 56)
        log.info("全部任务执行完毕")
        return True

    @staticmethod
    def _result_status(result) -> tuple[str, str, str]:
        """TaskResult → (断点 status, outcome 字符串, code)。"""
        if result.status is TaskStatus.DONE:
            return STATUS_DONE, "done", result.code
        if result.status is TaskStatus.LIMIT:
            return STATUS_LIMIT, "limit", result.code
        if result.status is TaskStatus.UNAVAILABLE:
            return STATUS_UNAVAILABLE, "unavailable", result.code
        if result.status is TaskStatus.BLOCKED:
            return STATUS_FAILED, "failed", "failed.recovery_exhausted"
        return STATUS_FAILED, "failed", result.code

    def _run_one(self, execution: TaskExecution) -> None:
        item, task, spec = execution.item, execution.task, execution.spec
        log.info("=" * 56)
        log.info("检查任务：%s", task.name)
        interrupted = False

        record = self.state.item(self.round_no, item.item_id)
        status = record.get("status", STATUS_PENDING)
        attempts = int(record.get("attempts", 0))

        # 1. 断点跳过：已完成（D）或重试次数用尽（F）；L 下次可重检，不跳过
        if status == STATUS_DONE and spec.resume_policy != "always":
            verdict = (self._probe_done(execution)
                       if self.verify_done else None)
            if verdict is False:
                log.info("断点：状态为完成，但探测未通过，重新执行：%s",
                         task.name)
            else:
                log.info("断点：已完成，跳过：%s", task.name)
                return
        elif status in (STATUS_FAILED, STATUS_BLOCKED, STATUS_RUNNING,
                        STATUS_INTERRUPTED):
            if attempts >= self.max_attempts:
                log.warning("断点：已尝试 %d 次仍未完成，跳过：%s",
                            attempts, task.name)
                return

        # 2. 执行前探测：状态文件丢失/人工改动时避免重复做
        if spec.resume_policy == "auto" and self.verify_done:
            verdict = self._probe_done(execution)
            if verdict is True:
                self.state.mark_finished(
                    self.round_no, item.item_id, STATUS_DONE,
                    outcome="done", reason="检查已完成，无需执行",
                    code="done.already_done", entered=False)
                log.info("探测到任务已完成，跳过：%s", task.name)
                return

        # 3. 开始条件：先确保设备亮屏且未锁屏
        if not self._ensure_device_awake():
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_FAILED,
                outcome="failed", reason="设备锁屏，无法继续",
                code="failed.generic", entered=False)
            log.warning("设备锁屏，跳过执行：%s", task.name)
            return
        try:
            can_start = task.can_start(self.ctx)
        except Exception as e:
            log.exception("检查任务开始条件异常：%s", task.name)
            message = f"{type(e).__name__}: {e}"
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_FAILED,
                reason=message, error=message, code="failed.generic",
                entered=False)
            return
        if not isinstance(can_start, bool):
            early = normalize_task_result(can_start)
            early_status, early_outcome, early_code = (
                self._result_status(early))
            self.state.mark_finished(
                self.round_no, item.item_id, early_status,
                outcome=early_outcome, reason=early.reason,
                evidence=early.evidence, code=early_code, entered=False)
            log.info("开始检查直接给出结果：%s -> %s",
                     task.name, early_outcome)
            return
        if not can_start:
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_UNAVAILABLE,
                outcome="unavailable", reason="开始条件不满足",
                code="unavailable.cannot_enter", entered=False)
            log.info("开始条件不满足，跳过：%s", task.name)
            return

        # 4. 记录本次执行并启动
        record = self.state.mark_running(
            self.round_no, item.item_id, app=item.app, task=item.key,
            index=item.index, params=execution.params)
        log.info("开始条件满足，执行：%s（第 %d 次尝试）",
                 task.name, record.get("attempts", 0))

        if self.recovery is not None:
            executor = TaskExecutor(self.ctx, self.recovery, self.incident)
            try:
                result = executor.execute(
                    task, item_id=item.item_id,
                    extra={"params": dict(execution.params),
                           "app": item.app, "task_key": item.key},
                    spec=spec)
            except KeyboardInterrupt:
                interrupted = True
                self.state.mark_finished(
                    self.round_no, item.item_id, STATUS_INTERRUPTED,
                    reason="用户中断", error="KeyboardInterrupt",
                    code="failed.interrupted",
                    entered=bool(executor.entered))
                log.info("用户中断")
                raise
            if result.outcome is TaskOutcome.DONE:
                status, outcome = STATUS_DONE, "done"
            elif result.outcome is TaskOutcome.UNAVAILABLE:
                status, outcome = STATUS_UNAVAILABLE, "unavailable"
            elif result.outcome is TaskOutcome.LIMIT:
                status, outcome = STATUS_LIMIT, "limit"
            else:
                status, outcome = STATUS_FAILED, "failed"
            self.state.mark_finished(
                self.round_no, item.item_id, status,
                outcome=outcome,
                reason=result.reason, error=result.error or None,
                evidence=result.evidence, entered=result.entered,
                recoveries=result.recoveries,
                incident=result.incident,
                incidents=result.incidents, code=result.code)
            log.info("任务结果：%s -> %s", task.name, outcome)
            if result.reason or result.error:
                log.info("  原因：%s", result.reason or result.error)
            if result.incidents:
                log.info("  事故现场：%s", "、".join(result.incidents))
            return

        # 未启用恢复时的原路径
        try:
            started = task.start(self.ctx)
        except KeyboardInterrupt:
            interrupted = True
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_INTERRUPTED,
                reason="用户中断", error="KeyboardInterrupt",
                code="failed.interrupted", entered=False)
            log.info("用户中断")
            raise
        except TaskError as e:
            if e.status is TaskStatus.UNAVAILABLE:
                status, outcome, code = STATUS_UNAVAILABLE, "unavailable", e.code
            elif e.status is TaskStatus.LIMIT:
                status, outcome, code = STATUS_LIMIT, "limit", e.code
            elif e.status is TaskStatus.BLOCKED:
                status, outcome, code = (
                    STATUS_FAILED, "failed", "failed.recovery_exhausted")
            else:
                status, outcome, code = STATUS_FAILED, "failed", e.code
            log.warning("任务启动失败：%s | %s", task.name, e.reason)
            self.state.mark_finished(
                self.round_no, item.item_id, status,
                outcome=outcome, reason=e.reason or "",
                evidence=e.evidence, code=code, entered=False)
            self._ensure_start()
            return
        except Exception as e:
            log.exception("任务启动异常：%s", task.name)
            message = f"{type(e).__name__}: {e}"
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_FAILED,
                outcome="failed", reason=message, error=message,
                code="failed.generic", entered=False)
            self._ensure_start()
            return

        if not isinstance(started, bool):
            early = normalize_task_result(started)
            early_status, early_outcome, early_code = (
                self._result_status(early))
            self.state.mark_finished(
                self.round_no, item.item_id, early_status,
                outcome=early_outcome, reason=early.reason,
                evidence=early.evidence, code=early_code, entered=False)
            log.info("任务启动直接给出结果：%s -> %s",
                     task.name, early_outcome)
            return

        if not started:
            if spec.start_failure_policy == "unavailable":
                self.state.mark_finished(
                    self.round_no, item.item_id, STATUS_UNAVAILABLE,
                    outcome="unavailable", reason="任务启动失败",
                    code="unavailable.cannot_enter", entered=False)
            else:
                self.state.mark_finished(
                    self.round_no, item.item_id, STATUS_FAILED,
                    outcome="failed", reason="任务启动失败",
                    code="failed.recovery_exhausted", entered=False)
            log.warning("任务启动失败：%s", task.name)
            self._ensure_start()
            return

        try:
            value = task.run(self.ctx)
            result = normalize_task_result(value)
        except KeyboardInterrupt:
            interrupted = True
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_INTERRUPTED,
                reason="用户中断", error="KeyboardInterrupt",
                code="failed.interrupted", entered=True)
            log.info("用户中断")
            raise
        except TaskError as e:
            if e.status is TaskStatus.UNAVAILABLE:
                status, outcome, code = STATUS_UNAVAILABLE, "unavailable", e.code
            elif e.status is TaskStatus.LIMIT:
                status, outcome, code = STATUS_LIMIT, "limit", e.code
            elif e.status is TaskStatus.BLOCKED:
                status, outcome, code = (
                    STATUS_FAILED, "failed", "failed.recovery_exhausted")
            else:
                status, outcome, code = STATUS_FAILED, "failed", e.code
            log.warning("任务执行未完成：%s | %s", task.name, e.reason)
            self.state.mark_finished(
                self.round_no, item.item_id, status,
                outcome=outcome, reason=e.reason or "",
                evidence=e.evidence, code=code, entered=True)
        except Exception as e:
            log.exception("任务执行异常：%s", task.name)
            message = f"{type(e).__name__}: {e}"
            self.state.mark_finished(
                self.round_no, item.item_id, STATUS_FAILED,
                outcome="failed", reason=message, error=message,
                code="failed.generic", entered=True)
        else:
            status, outcome, code = self._result_status(result)
            self.state.mark_finished(
                self.round_no, item.item_id, status, outcome=outcome,
                reason=result.reason or "", evidence=result.evidence,
                code=code, entered=True)
        finally:
            if interrupted:
                # 取消/中断时跳过收尾导航，避免进程被强杀导致结果文件缺失
                log.info("用户中断，跳过收尾")
            else:
                log.info("收尾：回到起点页")
                try:
                    task.finish(self.ctx)
                except Exception as e:
                    log.warning("任务收尾失败（忽略）: %s", e)
                log.info("任务结束：%s", task.name)

    def _probe_done(self, execution: TaskExecution) -> bool | None:
        spec = execution.spec
        if spec.resume_policy in ("checkpoint", "always"):
            return None
        fn = getattr(execution.task, "is_done", None)
        if fn is None:
            return None
        try:
            return fn(self.ctx)
        except Exception as e:
            log.debug("is_done 探测失败（忽略）: %s", e)
            return None
