# -*- coding: utf-8 -*-
"""按编排配置循环执行任务列表。

每轮的流程：

    解析本轮参数（随机表达式重新抽样）→ 构造任务
    → TaskRunner 逐项执行（含随机任务间隔）
    → 轮次间隔 → 下一轮

轮数来自配置 ``rounds``，``0`` 表示无限循环（Ctrl+C 停止）。
每轮都重新构造任务实例，所以 ``max_videos = "random(10, 20)"`` 这类
参数每轮会重新抽取，不是整场固定。
"""
from __future__ import annotations

import logging

from . import timing
from .apps.registry import get_app
from .plan import PlanError, TaskPlan, render_params
from .runner import TaskRunner
from .runtime.checkpoint import (STATUS_BLOCKED, STATUS_DONE,
                                STATUS_FAILED, STATUS_INTERRUPTED,
                                STATUS_LIMIT, STATUS_UNAVAILABLE,
                                StatefulTaskRunner, TaskExecution)
from .runtime.observer import (STEP_DONE, STEP_FAILED,
                              STEP_LIMIT, STEP_UNAVAILABLE,
                              StepRef, notify)
from .tasks.registry import build_task

log = logging.getLogger(__name__)


class PlanRunner:
    def __init__(self, ctx, plan: TaskPlan, runner_cls=None,
                 session_factory=None, state=None, recovery=None,
                 incident=None, observer=None):
        """
        session_factory: 可选，接收 AppProfile 返回 AppSession；
        用于多应用方案切换。单应用/测试时可不传，所有任务共用 ctx。
        state: 可选 RunState；传入后按任务级断点执行。
        recovery / incident: 可选；传入后启用 Watchdog、恢复阶梯与事故现场。
        observer: 可选只读观察者，接收轮次和步骤通知。
        """
        self.ctx = ctx
        self.plan = plan
        self.runner_cls = runner_cls or TaskRunner
        self.session_factory = session_factory
        self.state = state
        self.recovery = recovery
        self.incident = incident
        self.observer = observer
        self._sessions = {}
        self._active_app = getattr(getattr(ctx, "app", None), "key", None)
        self._active_ctx = ctx
        initial_session = getattr(ctx, "session", None)
        if self._active_app and initial_session is not None:
            self._sessions[self._active_app] = initial_session

    def run(self) -> bool:
        round_no = 0
        total = self.plan.rounds

        while True:
            round_no += 1
            log.info("=" * 56)
            if total:
                log.info("编排「%s」第 %d/%d 轮", self._name(), round_no, total)
            else:
                log.info("编排「%s」第 %d 轮（无限循环，Ctrl+C 停止）",
                         self._name(), round_no)

            notify(self.observer, "on_round_start", round_no,
                   total or None)
            try:
                ok = self._run_round(round_no)
            except BaseException:
                notify(self.observer, "on_round_end", round_no, False,
                       reason="异常中断")
                raise
            if not ok:
                notify(self.observer, "on_round_end", round_no, False,
                       reason="本轮执行失败")
                return False
            notify(self.observer, "on_round_end", round_no, True)

            if total and round_no >= total:
                log.info("=" * 56)
                log.info("编排「%s」全部 %d 轮执行完毕", self._name(), total)
                return True

            self._pause_round()

    # ---------- 单轮 ----------
    def _run_round(self, round_no: int) -> bool:
        use_state = self.state is not None and self.state.resumable
        if use_state and self.state.round_done(round_no):
            log.info("第 %d 轮已完成，跳过", round_no)
            for item in self.plan.items:
                if not item.enabled:
                    continue
                spec = get_app(item.app).tasks[item.key]
                ref = StepRef(app=item.app, task=item.key,
                              name=spec.label, item_id=item.item_id,
                              round_no=round_no)
                notify(self.observer, "on_step_begin", ref)
                record = self.state.item(round_no, item.item_id,
                                         create=False)
                status = record.get("status")
                if status == STATUS_DONE:
                    outcome, code = STEP_DONE, "done.already_done"
                elif status == STATUS_LIMIT:
                    outcome, code = STEP_LIMIT, "limit.incomplete"
                elif status == STATUS_UNAVAILABLE:
                    outcome = STEP_UNAVAILABLE
                    code = "unavailable.cannot_enter"
                else:
                    outcome = STEP_FAILED
                    code = "failed.generic"
                notify(
                    self.observer, "on_step_end", ref, outcome,
                    attempted=False, entered=False,
                    reason=str(record.get("reason") or "本轮已完成"),
                    evidence=dict(record.get("evidence") or {}),
                    recoveries=int(record.get("recoveries") or 0),
                    incidents=list(record.get("incidents") or []),
                    code=(code if status == STATUS_DONE
                          else str(record.get("code") or code)))
            return True

        built = {}
        build_failed = False

        for item in self.plan.items:
            app = get_app(item.app)
            spec = app.tasks[item.key]
            if not item.enabled:
                log.info("  %d. [%s/%s] %s（已禁用，跳过）",
                         item.index, item.app, item.key, spec.label)
                continue

            try:
                params = (self.state.params_for(round_no, item)
                          if use_state else item.resolved_params())
                task = build_task(item.key, params, specs=app.tasks)
            except Exception as e:
                log.error("  %d. [%s/%s] %s 构造失败: %s",
                          item.index, item.app, item.key, spec.label, e)
                build_failed = True
                continue

            log.info("  %d. [%s/%s] %s  参数: %s",
                     item.index, item.app, item.key, spec.label,
                     render_params(params) or "（无）")
            built[item.index] = (task, spec, params)

        blocks = []
        for app_key, items in self.plan.app_blocks():
            executions = []
            for item in items:
                entry = built.get(item.index)
                if entry is None:
                    continue
                task, spec, params = entry
                executions.append(TaskExecution(
                    item=item, task=task, spec=spec, params=params))
            if executions:
                blocks.append((app_key, executions))

        if not blocks:
            log.warning("第 %d 轮没有可执行任务", round_no)
            if use_state and not build_failed:
                self.state.finish_round(round_no)
            return not build_failed

        for block_index, (app_key, executions) in enumerate(blocks):
            if block_index:
                self._pause_app_switch()
            ctx = self._context_for(app_key)
            if ctx is None:
                log.error("无法切换到应用 %s，停止本轮", app_key)
                return False
            if use_state:
                ok = StatefulTaskRunner(
                    ctx, executions, self.state, round_no,
                    between_tasks=self._pause_between_tasks,
                    max_attempts=self.plan.resume.max_attempts,
                    verify_done=self.plan.resume.verify_done,
                    recovery=self.recovery,
                    incident=self.incident,
                    observer=self.observer,
                ).run()
            else:
                kwargs = {"between_tasks": self._pause_between_tasks}
                if self.runner_cls is TaskRunner:
                    kwargs.update(
                        observer=self.observer,
                        step_refs=[
                            StepRef(app=entry.item.app,
                                    task=entry.item.key,
                                    name=getattr(entry.task, "name", ""),
                                    item_id=entry.item.item_id,
                                    round_no=round_no)
                            for entry in executions
                        ],
                        specs=[entry.spec for entry in executions],
                    )
                    if self.recovery is not None:
                        kwargs.update(recovery=self.recovery,
                                      incident=self.incident)
                ok = self.runner_cls(
                    ctx, [entry.task for entry in executions],
                    **kwargs).run()
            if not ok:
                log.error("第 %d 轮应用 %s 执行失败，停止后续任务",
                          round_no, app_key)
                return False

        if use_state:
            if self.state.round_complete(round_no,
                                         self.plan.resume.max_attempts):
                self.state.finish_round(round_no)
            else:
                log.info("第 %d 轮仍有未完成任务，保留断点供下次重试",
                         round_no)
        return not build_failed

    def _context_for(self, app_key: str):
        """返回该应用的 TaskContext；切换应用时停旧启新。"""
        if self.session_factory is None:
            return self.ctx
        if self._active_ctx is not None and self._active_app == app_key:
            return self._active_ctx

        if self._active_ctx is not None and self._active_app != app_key:
            session = getattr(self._active_ctx, "session", None)
            if session is not None:
                try:
                    session.deactivate()
                except Exception as e:
                    log.debug("停用旧应用失败（忽略）: %s", e)

        profile = get_app(app_key)
        session = self._sessions.get(app_key)
        if session is None:
            session = self.session_factory(profile)
            self._sessions[app_key] = session
        if not session.ensure_home():
            return None
        self._active_app = app_key
        day_state = None
        root = getattr(self.ctx, "_day_state_root", None)
        if root is not None:
            from .runtime.state import DayState
            day_state = DayState(
                root=root,
                device=getattr(self.ctx, "_day_state_device", "-"),
                app=app_key)
        try:
            self._active_ctx = session.make_context(day_state=day_state)
        except TypeError:
            self._active_ctx = session.make_context()
            self._active_ctx.day_state = day_state
        return self._active_ctx

    # ---------- 间隔 ----------
    def _pause_between_tasks(self) -> None:
        try:
            delay = self.plan.task_pause_seconds()
        except PlanError as e:
            log.error("任务间隔解析失败（忽略本次间隔）: %s", e)
            return
        if delay > 0:
            timing.pause(delay, delay, "  %.1fs 后执行下一个任务")

    def _pause_app_switch(self) -> None:
        try:
            delay = self.plan.app_switch_pause_seconds()
        except PlanError as e:
            log.error("应用切换间隔解析失败（忽略本次间隔）: %s", e)
            return
        if delay > 0:
            timing.pause(delay, delay, "  %.1fs 后切换到下一个应用")

    def _pause_round(self) -> None:
        try:
            delay = self.plan.round_pause_seconds()
        except PlanError as e:
            log.error("轮次间隔解析失败（忽略本次间隔）: %s", e)
            return
        if delay > 0:
            timing.pause(delay, delay, "  %.1fs 后开始下一轮")

    def _name(self) -> str:
        return self.plan.name or self.plan.source
