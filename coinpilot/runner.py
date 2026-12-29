# -*- coding: utf-8 -*-
"""任务调度器。

职责很薄：确保在起点页 → 依次执行任务；每个任务开始前检查开始条件，
结束后无论成功失败都回到起点页。
"""
import logging

from .runtime.context import bind_context, reset_context
from .runtime.observer import (STEP_BLOCKED, STEP_DONE, STEP_FAILED,
                               STEP_INTERRUPTED, STEP_LIMIT, STEP_UNAVAILABLE,
                               StepRef, notify)
from .runtime.recovery import TaskExecutor, TaskOutcome
from .tasks.base import (TaskError, TaskStatus, normalize_task_result,
                         resolve_home_module)

log = logging.getLogger(__name__)


class TaskRunner:
    def __init__(self, ctx, tasks, between_tasks=None, recovery=None,
                 incident=None, observer=None, step_refs=None, specs=None):
        """
        between_tasks: 可选回调，在相邻两项任务之间调用（用于编排配置里的
        随机任务间隔）。第一项任务前不调用；被跳过的任务同样计入间隔。
        recovery: 可选 RecoverySettings；传入后启用 Watchdog + 恢复阶梯。
        incident: 可选 IncidentRecorder；卡死/异常时采集现场。
        observer: 可选只读观察者，接收步骤开始/结束通知。
        step_refs: 与 tasks 对齐的 StepRef；缺省时只带任务名称。
        specs: 与 tasks 对齐的 TaskSpec（恢复/采证策略）；可为 None。
        """
        self.ctx = ctx
        self.tasks = list(tasks)
        self.between_tasks = between_tasks
        self.recovery = recovery
        self.incident = incident
        self.observer = observer
        self.step_refs = list(step_refs) if step_refs is not None else None
        self.specs = list(specs) if specs is not None else None

    def _spec_for(self, index: int):
        if self.specs is None or index >= len(self.specs):
            return None
        return self.specs[index]

    def _step_ref(self, index: int, task) -> StepRef:
        app = getattr(getattr(self.ctx, "app", None), "key", "")
        base = StepRef(app=app or "", name=getattr(task, "name", ""))
        if self.step_refs is None or index >= len(self.step_refs):
            return base
        ref = self.step_refs[index]
        return StepRef(
            app=ref.app or base.app,
            task=ref.task,
            name=ref.name or base.name,
            item_id=ref.item_id,
            round_no=ref.round_no,
        )

    def _ensure_device_awake(self) -> bool:
        """执行任务前确保设备亮屏且未锁屏；缺少该能力的假设备按可用处理。"""
        device = getattr(self.ctx, "device", None)
        fn = getattr(device, "wake_and_unlock", None)
        if not callable(fn):
            return True
        try:
            if fn():
                return True
        except Exception as e:
            log.warning("唤醒/解锁设备失败: %s", e)
        log.error("设备处于锁屏状态，无法继续执行任务")
        return False

    def _ensure_start(self) -> bool:
        if self.ctx.nav is not None:
            incident = getattr(self.ctx, "incident", None)
            if incident is not None:
                self.ctx.nav.incident = incident
            return self.ctx.nav.ensure(resolve_home_module(self.ctx))
        return self.ctx.center.ensure()

    @staticmethod
    def _step_outcome(result) -> tuple[str, str, str]:
        """TaskResult → (step outcome, error, code)。"""
        status = result.status
        if status is TaskStatus.DONE:
            return STEP_DONE, "", result.code
        if status is TaskStatus.UNAVAILABLE:
            return STEP_UNAVAILABLE, "", result.code
        if status is TaskStatus.LIMIT:
            return STEP_LIMIT, "", result.code
        if status is TaskStatus.BLOCKED:
            # 未启用恢复时瞬态 B 无法恢复，最终记 F
            return STEP_FAILED, "", "failed.recovery_exhausted"
        return STEP_FAILED, result.reason or result.code, result.code

    def run(self) -> bool:
        if not self._ensure_start():
            log.error("无法回到起点页，任务终止")
            return False

        executor = (TaskExecutor(self.ctx, self.recovery, self.incident)
                    if self.recovery is not None else None)

        for index, task in enumerate(self.tasks):
            if index and self.between_tasks is not None:
                self.between_tasks()
            ref = self._step_ref(index, task)
            notify(self.observer, "on_step_begin", ref)
            # 与控制面日志标签对齐：任务执行期间绑定 [app/task] 上下文，
            # 否则非断点续跑路径（如余额快照）整段日志只有初始应用前缀。
            device = getattr(self.ctx, "device", None)
            token = bind_context(
                device=getattr(device, "serial", "-") or "-",
                app=ref.app or "-",
                round=(ref.round_no if ref.round_no is not None else "-"),
                item_id=ref.item_id or "-",
                task=ref.task or "-",
            )
            outcome = STEP_FAILED
            entered = False
            reason = ""
            error = ""
            evidence: dict = {}
            recoveries = 0
            incidents: list[str] = []
            code = ""
            try:
                self.ctx.task_entry = None
                log.info("=" * 56)
                log.info("检查任务：%s", task.name)
                if not self._ensure_device_awake():
                    outcome = STEP_FAILED
                    reason = "设备锁屏，无法继续"
                    code = "failed.generic"
                    log.warning("设备锁屏，跳过：%s", task.name)
                    continue
                can_start = task.can_start(self.ctx)
                if not isinstance(can_start, bool):
                    early = normalize_task_result(can_start)
                    outcome, error, code = self._step_outcome(early)
                    reason = early.reason
                    evidence = dict(early.evidence)
                    log.info("开始检查直接给出结果：%s -> %s", task.name,
                             outcome)
                    continue
                if not can_start:
                    outcome = STEP_UNAVAILABLE
                    reason = "开始条件不满足"
                    code = "unavailable.cannot_enter"
                    log.info("开始条件不满足，跳过：%s", task.name)
                    continue

                log.info("开始条件满足，执行：%s", task.name)
                if executor is not None:
                    try:
                        result = executor.execute(task,
                                                  spec=self._spec_for(index))
                    except KeyboardInterrupt:
                        outcome = STEP_FAILED
                        reason = "用户中断"
                        error = "KeyboardInterrupt"
                        code = "failed.interrupted"
                        entered = bool(getattr(executor, "entered", False))
                        log.info("用户中断")
                        raise
                    entered = bool(result.entered)
                    recoveries = int(result.recoveries or 0)
                    evidence = dict(result.evidence or {})
                    incidents = list(result.incidents)
                    outcome = {
                        TaskOutcome.DONE: STEP_DONE,
                        TaskOutcome.UNAVAILABLE: STEP_UNAVAILABLE,
                        TaskOutcome.LIMIT: STEP_LIMIT,
                    }.get(result.outcome, STEP_FAILED)
                    reason = result.reason or ""
                    error = result.error or ""
                    code = result.code or ""
                    log.info("任务结果：%s -> %s", task.name, outcome)
                    if result.reason:
                        log.info("  原因：%s", result.reason)
                    if result.recoveries:
                        log.info("  恢复次数：%d", result.recoveries)
                    if result.incidents:
                        log.info("  事故现场：%s", "、".join(result.incidents))
                    if outcome == STEP_FAILED:
                        log.warning("任务失败，继续后续任务：%s", task.name)
                    continue

                # 未启用恢复时的原路径
                try:
                    started = task.start(self.ctx)
                except TaskError as e:
                    reason = e.reason or str(e)
                    evidence = dict(e.evidence or {})
                    if e.status is TaskStatus.UNAVAILABLE:
                        outcome = STEP_UNAVAILABLE
                    elif e.status is TaskStatus.LIMIT:
                        outcome = STEP_LIMIT
                    elif e.status is TaskStatus.BLOCKED:
                        outcome = STEP_FAILED
                        code = "failed.recovery_exhausted"
                    else:
                        outcome = STEP_FAILED
                    if e.status is not TaskStatus.BLOCKED:
                        code = e.code
                    error = reason if outcome == STEP_FAILED else ""
                    log.warning("任务启动失败：%s | %s", task.name, reason)
                    self._ensure_start()
                    continue
                if not isinstance(started, bool):
                    early = normalize_task_result(started)
                    outcome, error, code = self._step_outcome(early)
                    reason = early.reason
                    evidence = dict(early.evidence)
                    log.info("任务启动直接给出结果：%s -> %s", task.name,
                             outcome)
                    continue
                if not started:
                    outcome = STEP_FAILED
                    reason = "任务启动失败"
                    code = "failed.recovery_exhausted"
                    log.warning("任务启动失败：%s", task.name)
                    self._ensure_start()
                    continue

                entered = True
                try:
                    value = task.run(self.ctx)
                    result = normalize_task_result(value)
                except KeyboardInterrupt:
                    outcome = STEP_FAILED
                    reason = "用户中断"
                    error = "KeyboardInterrupt"
                    code = "failed.interrupted"
                    log.info("用户中断")
                    raise
                except TaskError as e:
                    reason = e.reason or str(e)
                    evidence = dict(e.evidence or {})
                    if e.status is TaskStatus.UNAVAILABLE:
                        outcome = STEP_UNAVAILABLE
                        code = e.code
                    elif e.status is TaskStatus.LIMIT:
                        outcome = STEP_LIMIT
                        code = e.code
                    elif e.status is TaskStatus.BLOCKED:
                        outcome = STEP_FAILED
                        code = "failed.recovery_exhausted"
                    else:
                        outcome = STEP_FAILED
                        code = e.code
                    error = reason if outcome == STEP_FAILED else ""
                    log.warning("任务执行未完成：%s | %s", task.name, reason)
                except Exception as e:
                    outcome = STEP_FAILED
                    reason = f"{type(e).__name__}: {e}"
                    error = reason
                    code = "failed.generic"
                    log.exception("任务执行异常：%s", task.name)
                else:
                    reason = result.reason or ""
                    evidence = dict(result.evidence or {})
                    outcome, error, code = self._step_outcome(result)
                    if outcome == STEP_FAILED and not error:
                        error = reason or result.code
                finally:
                    if outcome == STEP_FAILED and code == "failed.interrupted":
                        # 取消/中断时不做收尾导航：收尾可能耗时超过代理的
                        # 取消宽限，进程被强杀会导致 result.json 缺失、
                        # 作业变成结果未知。下次作业启动会自己回起点页。
                        log.info("用户中断，跳过收尾")
                    else:
                        log.info("收尾：回到起点页")
                        task.finish(self.ctx)
                        log.info("任务结束：%s", task.name)
            finally:
                reset_context(token)
                notify(self.observer, "on_step_end", ref, outcome,
                       attempted=entered, entered=entered, reason=reason,
                       error=error, evidence=evidence,
                       recoveries=recoveries, incidents=incidents,
                       code=code)
                self.ctx.task_entry = None

        log.info("=" * 56)
        log.info("全部任务执行完毕")
        return True
