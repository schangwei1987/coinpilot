# -*- coding: utf-8 -*-
"""作业文件模式：读取作业描述，在独立运行目录里执行并写出结果。

作业文件是机器生成的 JSON，位于本次执行目录中。运行目录同时保存：

- ``job.json``（调用方提供的输入，本模块只读）
- ``plan.json``（作业包含计划时的计划快照）
- ``run.log``、``events.jsonl``（人类日志和原有日志记录）
- ``run-events.jsonl``（任务/轮次结构化事件）
- ``result.json``（执行结束后原子写入的最终结果）

结果文件缺失或损坏时，调用方必须按“结果未知”处理，不能当作成功或失败。
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import traceback
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from .apps.registry import UnknownAppError, get_app
from .contracts.job import (JOB_FILE_SCHEMA_VERSION, RESULT_CANCELLED,
                            RESULT_FAILED, RESULT_SCHEMA_VERSION,
                            RESULT_SUCCEEDED)
from .execution import (DeviceTarget, ExecutionOutcome, ExecutionRequest,
                        LogOptions, ResumeMode, RunPaths, TaskRequest,
                        run_execution_outcome)
from .plan import PlanError, TaskPlan, load_plan, plan_from_dict
from .runtime.job_output import JobEventWriter, write_json_atomic
from .tasks.catalog import validate_task_params
from .tasks.declaration import TaskCatalogError
from .tasks.registry import resolve_task_key

_TOP_KEYS = {"schema", "job_id", "attempt_id", "device", "tasks", "plan",
             "resume", "runtime"}
_DEVICE_KEYS = {"address", "identity"}
_TASK_KEYS = {"app", "task", "params"}
_RUNTIME_KEYS = {"state_dir", "incident_dir"}
_OUTPUT_FILES = ("result.json", "run-events.jsonl", "run.log",
                 "events.jsonl", "summary.json", "plan.json")
# unavailable 表示今日已完成/入口不存在，不算作业失败。
_STEP_OK = {"done", "skipped", "limit", "unavailable"}


class JobFileError(ValueError):
    """作业文件无法读取、格式不符或参数在当前版本无效。"""


@dataclass(frozen=True)
class JobDefinition:
    job_path: Path
    run_dir: Path
    job_id: str
    attempt_id: str
    address: str
    identity: str
    resume: ResumeMode
    tasks: tuple[TaskRequest, ...]
    app: str | None
    plan: TaskPlan | None
    plan_raw: dict[str, Any] | None
    runtime: dict[str, str]


@dataclass(frozen=True)
class PreparedJob:
    request: ExecutionRequest
    plan: TaskPlan | None
    run_dir: Path
    event_path: Path


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise JobFileError(f"{where} 必须是非空字符串")
    return value.strip()


def _mapping(value: Any, where: str, allowed: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise JobFileError(f"{where} 必须是对象")
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise JobFileError(
            f"{where} 包含未知字段 {', '.join(unknown)}；"
            f"可用字段: {', '.join(sorted(allowed))}")
    return value


def _parse_tasks(raw_items: Any, resume: ResumeMode) -> tuple[
        tuple[TaskRequest, ...], str]:
    if not isinstance(raw_items, list) or not raw_items:
        raise JobFileError("tasks 必须是非空数组")
    requests: list[TaskRequest] = []
    app_keys: set[str] = set()
    for index, raw_item in enumerate(raw_items):
        where = f"tasks[{index}]"
        item = _mapping(raw_item, where, _TASK_KEYS)
        app_name = _text(item.get("app"), f"{where}.app")
        task_name = _text(item.get("task"), f"{where}.task")
        params = item.get("params", {})
        if not isinstance(params, dict):
            raise JobFileError(f"{where}.params 必须是对象")
        try:
            profile = get_app(app_name)
        except UnknownAppError as e:
            raise JobFileError(f"{where}.app: {e}") from e
        key = resolve_task_key(task_name, profile.tasks)
        if key is None:
            raise JobFileError(
                f"{where}.task 未知任务 {task_name!r}；"
                f"应用 {profile.key} 可用任务: {', '.join(profile.tasks)}")
        spec = profile.tasks[key]
        try:
            validate_task_params(profile, key, params)
        except TaskCatalogError as e:
            raise JobFileError(f"{where}.params: {e}") from e
        try:
            spec.build(dict(params))
        except Exception as e:
            raise JobFileError(f"{where} 参数无法构造任务: {e}") from e
        app_keys.add(profile.key)
        requests.append(TaskRequest(app=profile.key, key=key,
                                    params=dict(params)))

    if len(app_keys) != 1:
        raise JobFileError("单任务作业只能使用一个应用；多应用请使用 plan")
    if resume is ResumeMode.FRESH:
        raise JobFileError("tasks 模式没有断点，resume 只能是 continue")
    return tuple(requests), next(iter(app_keys))


def read_job_file(path: str | Path) -> JobDefinition:
    """读取并完整校验作业文件；此阶段不创建运行产物、不连接设备。"""
    job_path = Path(path).expanduser().resolve()
    try:
        text = job_path.read_text(encoding="utf-8-sig")
    except OSError as e:
        raise JobFileError(f"无法读取作业文件 {job_path}: {e}") from e
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise JobFileError(f"作业文件解析失败: {e}") from e
    if not isinstance(raw, dict):
        raise JobFileError("作业文件顶层必须是对象")
    _mapping(raw, "作业文件", _TOP_KEYS)

    schema = raw.get("schema")
    if (isinstance(schema, bool) or not isinstance(schema, int)
            or schema != JOB_FILE_SCHEMA_VERSION):
        raise JobFileError(
            f"不支持的作业文件版本 {schema!r}"
            f"（当前支持 {JOB_FILE_SCHEMA_VERSION}）")

    job_id = _text(raw.get("job_id"), "job_id")
    attempt_id = _text(raw.get("attempt_id"), "attempt_id")

    device = _mapping(raw.get("device"), "device", _DEVICE_KEYS)
    address = _text(device.get("address"), "device.address")
    identity = _text(device.get("identity"), "device.identity")

    resume_raw = raw.get("resume", ResumeMode.CONTINUE.value)
    if resume_raw not in (ResumeMode.CONTINUE.value, ResumeMode.FRESH.value):
        raise JobFileError("resume 只能是 continue 或 fresh")
    resume = ResumeMode(resume_raw)

    runtime_raw = _mapping(raw.get("runtime", {}), "runtime", _RUNTIME_KEYS)
    runtime: dict[str, str] = {}
    for key, value in runtime_raw.items():
        runtime[key] = _text(value, f"runtime.{key}")

    has_tasks = "tasks" in raw
    has_plan = "plan" in raw
    if has_tasks == has_plan:
        raise JobFileError("必须且只能提供 tasks 或 plan 之一")

    run_dir = job_path.parent
    tasks: tuple[TaskRequest, ...] = ()
    app: str | None = None
    plan: TaskPlan | None = None
    plan_raw: dict[str, Any] | None = None
    if has_tasks:
        tasks, app = _parse_tasks(raw["tasks"], resume)
    else:
        raw_plan = raw["plan"]
        if not isinstance(raw_plan, dict):
            raise JobFileError("plan 必须是对象")
        snapshot = run_dir / "plan.json"
        try:
            plan = plan_from_dict(raw_plan, source=str(snapshot))
        except PlanError as e:
            raise JobFileError(f"plan 配置错误: {e}") from e
        plan_raw = dict(raw_plan)

    return JobDefinition(
        job_path=job_path,
        run_dir=run_dir,
        job_id=job_id,
        attempt_id=attempt_id,
        address=address,
        identity=identity,
        resume=resume,
        tasks=tasks,
        app=app,
        plan=plan,
        plan_raw=plan_raw,
        runtime=runtime,
    )


def _runtime_path(run_dir: Path, runtime: dict[str, str], key: str,
                  default: str) -> Path:
    value = runtime.get(key, default)
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = run_dir / path
    return path


def prepare_job(definition: JobDefinition) -> PreparedJob:
    """检查运行目录并生成执行请求；不连接设备。"""
    run_dir = definition.run_dir
    existing = [name for name in _OUTPUT_FILES if (run_dir / name).exists()]
    if existing:
        raise JobFileError(
            f"运行目录已有执行产物（{', '.join(existing)}），"
            "每次执行必须使用新的目录")

    plan = definition.plan
    if definition.plan_raw is not None:
        snapshot = run_dir / "plan.json"
        try:
            with open(snapshot, "x", encoding="utf-8") as stream:
                json.dump(definition.plan_raw, stream, ensure_ascii=False,
                          indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as e:
            raise JobFileError(f"无法写入计划快照 {snapshot}: {e}") from e
        try:
            plan = load_plan(snapshot)
        except PlanError as e:
            raise JobFileError(f"计划快照无法加载: {e}") from e

    state_root = _runtime_path(
        run_dir, definition.runtime, "state_dir", "state")
    incident_root = _runtime_path(
        run_dir, definition.runtime, "incident_dir", "incidents")
    paths = RunPaths(
        log_root=run_dir,
        state_root=state_root,
        incident_root=incident_root,
        run_dir=run_dir,
    )

    if plan is not None:
        level = getattr(logging, plan.logging.level.upper(), logging.INFO)
        log_options = LogOptions(
            level=level, console=True, file=True, jsonl=True,
            ring_size=plan.logging.log_tail_lines,
            max_bytes=plan.logging.max_bytes,
            backup_count=plan.logging.backup_count,
            run_id=definition.attempt_id,
        )
    else:
        log_options = LogOptions(run_id=definition.attempt_id)

    request = ExecutionRequest(
        device=DeviceTarget(address=definition.address,
                            identity=definition.identity),
        paths=paths,
        log=log_options,
        app=definition.app,
        plan=plan,
        tasks=definition.tasks,
        resume=definition.resume,
    )
    return PreparedJob(
        request=request,
        plan=plan,
        run_dir=run_dir,
        event_path=run_dir / "run-events.jsonl",
    )


class _CancelGuard:
    """把 SIGTERM 和 Windows SIGBREAK 转成与 Ctrl+C 相同的收尾中断。"""

    def __init__(self):
        self.requested = False
        self._previous: dict[int, Any] = {}

    def install(self) -> None:
        names = ["SIGTERM"]
        if hasattr(signal, "SIGBREAK"):
            names.append("SIGBREAK")
        for name in names:
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            try:
                previous = signal.getsignal(sig)
                signal.signal(sig, self._handle)
            except (ValueError, OSError):
                continue
            self._previous[sig] = previous

    def _handle(self, signum, frame):
        self.requested = True
        raise KeyboardInterrupt

    def restore(self) -> None:
        for sig, previous in self._previous.items():
            try:
                signal.signal(sig, previous)
            except (ValueError, OSError):
                pass
        self._previous.clear()


def _derive_status(outcome: ExecutionOutcome | None, cancelled: bool,
                   internal_error: Exception | None,
                   steps: list[dict[str, Any]]) -> str:
    if cancelled:
        return RESULT_CANCELLED
    if internal_error is not None or outcome is None:
        return RESULT_FAILED
    if outcome.exit_code != 0:
        return RESULT_FAILED
    if any(step.get("outcome") not in _STEP_OK for step in steps):
        return RESULT_FAILED
    return RESULT_SUCCEEDED


def run_job_file(path: str | Path) -> int:
    """执行作业文件并返回进程退出码。

    0   进程完成了执行并写出结果（任务失败也看 result.json）
    1   进程内部失败或结果无法写出
    2   作业文件或运行目录无效，未开始执行
    130 被取消
    """
    definition = read_job_file(path)
    prepared = prepare_job(definition)
    try:
        writer = JobEventWriter(
            prepared.event_path, definition.job_id, definition.attempt_id,
            resumable=bool(prepared.plan and prepared.plan.resume.enabled))
    except OSError as e:
        raise JobFileError(f"无法创建执行事件文件: {e}") from e

    request = replace(prepared.request, observer=writer)
    started_at = _now_iso()
    guard = _CancelGuard()
    outcome: ExecutionOutcome | None = None
    internal_error: Exception | None = None
    cancelled = False
    error = ""
    try:
        writer.job_started(request.resume.value)
        guard.install()
        try:
            outcome = run_execution_outcome(request)
        except KeyboardInterrupt:
            cancelled = True
            error = "用户中断"
        except Exception as e:
            internal_error = e
            error = f"{type(e).__name__}: {e}"
            traceback.print_exc(file=sys.stderr)
        finally:
            guard.restore()
            if guard.requested:
                cancelled = True
                if not error:
                    error = "用户中断"

        if outcome is not None:
            if outcome.cancelled or outcome.exit_code == 130:
                cancelled = True
            if outcome.error:
                error = outcome.error
        status = _derive_status(
            outcome, cancelled, internal_error, writer.steps)
        if status == RESULT_FAILED and not error:
            error = "部分步骤未完成"
        result = {
            "schema": RESULT_SCHEMA_VERSION,
            "job_id": definition.job_id,
            "attempt_id": definition.attempt_id,
            "status": status,
            "resume": request.resume.value,
            "started_at": started_at,
            "finished_at": _now_iso(),
            "error": error,
            "steps": writer.steps,
        }
        try:
            write_json_atomic(prepared.run_dir / "result.json", result)
        except Exception as e:
            print(f"无法写入执行结果: {e}", file=sys.stderr)
            return 1
        try:
            writer.job_finished(status, error)
        except Exception as e:
            print(f"无法写入执行事件: {e}", file=sys.stderr)
            return 1
    finally:
        writer.close()

    if cancelled:
        return 130
    if internal_error is not None:
        return 1
    return 0
