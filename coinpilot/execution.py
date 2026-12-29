# -*- coding: utf-8 -*-
"""一次运行的可调用入口。

命令行参数解析留在 cli.py；这里接收明确的运行描述，负责日志、设备连接、
应用会话、任务或计划执行以及结果退出码。后续作业文件模式直接构造同样的
运行描述，不再经过 argparse。
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from .apps.registry import DEFAULT_APP_KEY, get_app
from .apps.session import AppSession
from .device import Device, DeviceError
from .orchestrator import PlanRunner
from .plan import TaskPlan, plan_fingerprint
from .runner import TaskRunner
from .runtime.checkpoint import RunState
from .runtime.context import bind_context, update_context
from .runtime.incident import IncidentRecorder
from .runtime.logging import setup_logging
from .runtime.observer import StepRef
from .runtime.recovery import RecoverySettings
from .runtime.state import (DayState, DeviceLockError, StateStore,
                            device_lock, state_date)
from .tasks.registry import build_task

log = logging.getLogger(__name__)


class ResumeMode(str, Enum):
    """断点处理方式，由调用方明确指定。"""

    CONTINUE = "continue"
    FRESH = "fresh"


@dataclass(frozen=True)
class DeviceTarget:
    """设备连接地址与稳定身份。

    address 只用于连接；identity 用于锁、断点和日志分组。未指定 identity
    时沿用连接后的 serial，保持交互式命令行原有行为。
    """

    address: str | None = None
    identity: str | None = None

    @property
    def log_label(self) -> str:
        return self.identity or self.address or "auto"

    def state_identity(self, connected_serial: str) -> str:
        return self.identity or connected_serial


@dataclass(frozen=True)
class RunPaths:
    """一次运行使用的目录。构造时转为绝对路径，执行阶段不依赖当前目录。"""

    log_root: Path
    state_root: Path
    incident_root: Path
    run_dir: Path | None = None

    def __post_init__(self):
        for name in ("log_root", "state_root", "incident_root"):
            value = Path(getattr(self, name)).expanduser().resolve()
            object.__setattr__(self, name, value)
        if self.run_dir is not None:
            object.__setattr__(
                self, "run_dir", Path(self.run_dir).expanduser().resolve())


@dataclass(frozen=True)
class LogOptions:
    """日志初始化参数，与命令行参数解耦。"""

    level: int = logging.INFO
    console: bool = True
    file: bool = True
    jsonl: bool = True
    ring_size: int = 500
    max_bytes: int = 10_000_000
    backup_count: int = 10
    run_id: str | None = None


@dataclass(frozen=True)
class TaskRequest:
    """按 --tasks 模式执行的一项任务及其具体参数。"""

    app: str
    key: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExecutionOutcome:
    """执行入口的结构化结果；退出码只说明进程处理结果。"""

    exit_code: int
    error: str = ""
    cancelled: bool = False


@dataclass(frozen=True)
class ExecutionRequest:
    """一次完整运行的描述。"""

    device: DeviceTarget
    paths: RunPaths
    log: LogOptions = field(default_factory=LogOptions)
    app: str | None = None
    plan: TaskPlan | None = None
    tasks: tuple[TaskRequest, ...] = ()
    resume: ResumeMode = ResumeMode.CONTINUE
    open_only: bool = False
    start_at: float | None = None
    skip_empty_plan: bool = False
    inspect: bool = False
    watch: bool = False
    dump_ui: str | Path | None = None
    observer: object | None = None

    def __post_init__(self):
        if self.plan is not None and self.tasks:
            raise ValueError("plan 与 tasks 只能指定一个")
        if not isinstance(self.resume, ResumeMode):
            raise TypeError("resume 必须是 ResumeMode")

    def initial_app_key(self) -> str:
        if self.app:
            return self.app
        if self.plan is not None:
            enabled = self.plan.enabled_items()
            return enabled[0].app if enabled else self.plan.default_app
        if self.tasks:
            return self.tasks[0].app
        return DEFAULT_APP_KEY


def run_execution(request: ExecutionRequest) -> int:
    """执行一次运行并返回退出码；日志句柄在这里创建和关闭。"""
    return run_execution_outcome(request).exit_code


def run_execution_outcome(request: ExecutionRequest) -> ExecutionOutcome:
    """执行一次运行并返回结构化结局；日志句柄在这里创建和关闭。"""
    app = get_app(request.initial_app_key())
    if request.plan is None:
        for call in request.tasks:
            call_app = get_app(call.app)
            if call_app.key != app.key:
                raise ValueError(
                    "单任务模式只能使用一个应用；多应用请使用计划配置")

    plan = request.plan
    plan_key = (plan.name or plan.source) if plan is not None else "tasks"
    opts = request.log
    label = request.device.log_label
    run_log = setup_logging(
        device=label,
        root_dir=request.paths.log_root,
        plan_key=plan_key,
        level=opts.level,
        console=opts.console,
        file=opts.file,
        jsonl=opts.jsonl,
        ring_size=opts.ring_size,
        run_id=opts.run_id,
        max_bytes=opts.max_bytes,
        backup_count=opts.backup_count,
        run_dir=request.paths.run_dir,
    )
    bind_context(device=label, app=app.key)

    exit_code = 1
    try:
        outcome = _execute(request, app, plan, run_log)
        exit_code = outcome.exit_code
        return outcome
    finally:
        run_log.finish(exit_code)


def _execute(request: ExecutionRequest, app, plan,
             run_log) -> ExecutionOutcome:
    try:
        device = Device(request.device.address)
    except DeviceError as e:
        log.error("设备连接失败: %s", e)
        return ExecutionOutcome(2, f"设备连接失败: {e}")
    update_context(device=device.serial, app=app.key)

    session = AppSession(device, app)

    if request.inspect:
        recognizer = session.recognizer
        while True:
            match = recognizer.identify()
            pkg, activity = device.app_current()
            print(f"module={match.module.value} score={match.score} "
                  f"pkg={pkg} activity={activity}")
            print(f"signals={match.signals}")
            print(f"overlays={sorted(match.overlays)}")
            if not request.watch:
                break
            print("-" * 48)
            time.sleep(2.0)
        return ExecutionOutcome(0)

    if request.dump_ui:
        os.makedirs(request.dump_ui, exist_ok=True)
        png = os.path.join(request.dump_ui, "screen.png")
        xml = os.path.join(request.dump_ui, "ui.xml")
        device.screenshot().save(png)
        with open(xml, "w", encoding="utf-8") as f:
            f.write(device.dump())
        print(f"已保存: {png}")
        print(f"已保存: {xml}")
        return ExecutionOutcome(0)

    state_device = request.device.state_identity(device.serial)
    try:
        with device_lock(root=request.paths.state_root,
                         device=state_device, timeout=0):
            return _execute_locked(
                request, app, plan, run_log, device, session, state_device)
    except DeviceLockError as e:
        log.error("设备锁冲突: %s", e)
        return ExecutionOutcome(1, f"设备锁冲突: {e}")


def _execute_locked(request: ExecutionRequest, app, plan, run_log, device,
                    session, state_device: str) -> ExecutionOutcome:
    if plan is not None and request.skip_empty_plan and not plan.enabled_items():
        log.info("应用过滤后没有可执行任务，退出")
        return ExecutionOutcome(0)

    keep_awake = getattr(device, "keep_screen_awake", None)
    if callable(keep_awake):
        try:
            keep_awake()
        except Exception as e:
            log.debug("设置设备常亮失败（忽略）: %s", e)
    wake = getattr(device, "wake_and_unlock", None)
    if callable(wake):
        try:
            if not wake():
                log.error("设备处于锁屏状态且无法自动解锁，停止执行")
                return ExecutionOutcome(1, "设备锁屏，无法自动解锁")
        except Exception as e:
            log.warning("检查/唤醒设备失败（忽略）: %s", e)

    if not session.ensure_home():
        log.error("无法进入「%s」起点页", app.label)
        return ExecutionOutcome(1, f"无法进入「{app.label}」起点页")

    if request.open_only:
        log.info("已打开%s并进入起点页", app.label)
        return ExecutionOutcome(0)

    if request.start_at is not None:
        delay = float(request.start_at) - time.time()
        if delay > 0:
            log.info("同步启动：等待 %.1f 秒", delay)
            time.sleep(delay)

    recovery = plan.recovery if plan is not None else RecoverySettings()
    recovery = replace(recovery,
                       incident_dir=str(request.paths.incident_root))
    incident = IncidentRecorder(
        device, root=request.paths.incident_root,
        device_label=device.serial, app=app.key,
        log_tail=run_log.recent)
    removed = incident.cleanup(recovery.keep_days)
    if removed:
        log.info("已清理 %d 个过期事故目录", removed)

    day_state = DayState(root=request.paths.state_root,
                         device=state_device, app=app.key)
    try:
        ctx = session.make_context(day_state=day_state)
    except TypeError:
        ctx = session.make_context()
        ctx.day_state = day_state
    ctx.recovery = recovery
    ctx.incident = incident
    # 供切换应用时为新 TaskContext 重建 DayState
    ctx._day_state_root = request.paths.state_root
    ctx._day_state_device = state_device

    if plan is not None:
        log.info("按配置文件执行：%s", plan.source)
        try:
            if plan.resume.enabled:
                store = StateStore(
                    root=request.paths.state_root,
                    device=state_device,
                    plan_key=plan.state_key,
                    date=state_date(reset_hour=plan.day_reset_hour),
                )
                plan_hash = plan_fingerprint(plan.source)
                if request.resume is ResumeMode.FRESH:
                    backup = store.reset()
                    if backup is not None:
                        log.info("已归档旧断点状态: %s", backup)
                else:
                    existing = store.load()
                    old_hash = (existing.get("plan") or {}).get("sha256")
                    if old_hash and old_hash != plan_hash:
                        log.warning("配置文件内容已变化；断点仍按 id 续跑，"
                                    "如需重新开始请用 --fresh")
                state = RunState(
                    store, plan, device=state_device,
                    run_id=run_log.run_id,
                    plan_hash=plan_hash,
                    resumable=True,
                )
                ok = PlanRunner(
                    ctx, plan,
                    session_factory=lambda profile: AppSession(device, profile),
                    state=state,
                    recovery=recovery,
                    incident=incident,
                    observer=request.observer,
                ).run()
            else:
                if request.resume is ResumeMode.FRESH:
                    log.info("断点续跑已关闭，--fresh 不生效")
                ok = PlanRunner(
                    ctx, plan,
                    session_factory=lambda profile: AppSession(device, profile),
                    recovery=recovery,
                    incident=incident,
                    observer=request.observer,
                ).run()
        except KeyboardInterrupt:
            log.info("已停止。")
            return ExecutionOutcome(130, "用户中断", cancelled=True)
        return (ExecutionOutcome(0) if ok
                else ExecutionOutcome(1, "计划执行失败"))

    tasks = []
    specs = []
    step_refs = []
    for call in request.tasks:
        profile = get_app(call.app)
        task = build_task(call.key, dict(call.params), specs=profile.tasks)
        tasks.append(task)
        specs.append(profile.tasks.get(call.key))
        step_refs.append(StepRef(
            app=profile.key, task=call.key,
            name=getattr(task, "name", "")))

    log_names = "、".join(t.name for t in tasks)
    log.info("本次执行任务：%s", log_names)

    try:
        ok = TaskRunner(
            ctx, tasks, recovery=recovery, incident=incident,
            observer=request.observer, step_refs=step_refs,
            specs=specs).run()
    except KeyboardInterrupt:
        log.info("已停止。")
        return ExecutionOutcome(130, "用户中断", cancelled=True)
    return ExecutionOutcome(0) if ok else ExecutionOutcome(1, "任务执行失败")
