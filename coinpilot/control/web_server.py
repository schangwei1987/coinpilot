# -*- coding: utf-8 -*-
"""控制面 HTTP 服务：登录、接口、日志读取和静态网页托管。

只使用标准库 ThreadingHTTPServer，避免给运行环境增加 Web 框架依赖。
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import logging
import queue
import re
import threading
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from ..apps.registry import UnknownAppError, get_app
from ..plan import PlanError, plan_from_dict, resolve_value
from ..plan_export import dump_plan_toml
from ..version import API_VERSION, APP_VERSION, BUILD_ID, version_payload
from ..changelog import load_changelog
from ..tasks.catalog import (build_catalog, get_declaration,
                             validate_task_params)
from ..tasks.declaration import TaskCatalogError
from ..tasks.registry import resolve_task_key
from ..contracts import agent as agent_proto
from .agent_server import AgentOffline, AgentRemoteError
from .compat import agent_compatibility_detail
from .db import LATEST_SCHEMA_VERSION, backup_database
from .income import enqueue_balance_jobs
from .templates import plan_definition_from_text
from .scheduling import (ScheduleRuleError, create_schedule as create_rule,
                         preview_rule, serialize_cron_entries,
                         update_schedule as update_rule,
                         validate_cron_entries)
from .screen_hub import ScreenUnavailable
from .store import (FAILED_STEP_OUTCOMES, INTERNAL_TASK_KEYS, ControlError,
                    ControlStore, IdempotencyConflict, InvalidTransition,
                    LeaseMismatch, NotFoundError)

log = logging.getLogger(__name__)

_SESSION_COOKIE = "coinpilot_session"
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/plan.js": ("plan.js", "application/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
_SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy",
     "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
     "style-src 'self'; script-src 'self'; base-uri 'none'; "
     "form-action 'self'; frame-ancestors 'none'"),
)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message


class WebApp:
    def __init__(self, store: ControlStore, *, dispatcher=None, log_store=None,
                 web_root: str | Path | None = None,
                 session_ttl: float = 43200,
                 secure_cookies: bool = False,
                 stop_event: threading.Event | None = None,
                 screenshot_provider=None, screen_hub=None,
                 agent_server=None, backup_dir=None,
                 retention_config=None, attachment_store=None):
        self.store = store
        self.dispatcher = dispatcher
        self.log_store = log_store
        self.screenshot_provider = screenshot_provider
        self.screen_hub = screen_hub
        self.agent_server = agent_server
        self.attachment_store = attachment_store
        self.backup_dir = backup_dir
        self.retention_config = dict(retention_config or {})
        self._screenshot_cache: dict[str, dict] = {}
        self._screenshot_lock = threading.Lock()
        self._apps_cache: dict[str, dict] = {}
        self._apps_lock = threading.Lock()
        self.web_root = (Path(web_root) if web_root is not None
                         else Path(__file__).resolve().parents[2] / "web")
        self.session_ttl = float(session_ttl)
        self.secure_cookies = bool(secure_cookies)
        self.stop_event = stop_event or threading.Event()


class CoinpilotHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app: WebApp):
        self.app = app
        super().__init__(address, CoinpilotRequestHandler)


def create_http_server(app: WebApp, host: str = "127.0.0.1",
                       port: int = 8080) -> CoinpilotHTTPServer:
    return CoinpilotHTTPServer((host, int(port)), app)


_JOB_TITLE_MAX = 40

# 应用版本查询走 adb，面板重绘频繁；控制面做短 TTL 缓存，避免重复 dumpsys。
_APPS_CACHE_TTL = 60.0


def _cron_text_from_body(body: dict, *, default=None) -> str:
    """把请求体里的定时时间点统一成多行 cron 文本。

    前端传 ``crons: [{cron, enabled}]``，旧调用方传单行 ``cron`` 字符串；
    两者最终都落到 ``schedules.cron`` 同一列（停用行用 ``#`` 前缀）。
    """
    if "crons" in body:
        value = body["crons"]
        if not isinstance(value, list):
            raise ApiError(400, "bad_request", "crons 必须是数组")
        entries = []
        for item in value:
            if isinstance(item, str):
                entries.append((item, True))
                continue
            if not isinstance(item, dict):
                raise ApiError(400, "bad_request",
                               "crons 的每一项必须是字符串或对象")
            enabled = item.get("enabled", True)
            if not isinstance(enabled, bool):
                raise ApiError(400, "bad_request", "enabled 必须是布尔值")
            entries.append((item.get("cron"), enabled))
        text = serialize_cron_entries(entries)
        if not text:
            raise ApiError(400, "bad_request", "cron 不能为空")
        return text
    if "cron" in body:
        value = body["cron"]
        if not isinstance(value, str) or not value.strip():
            raise ApiError(400, "bad_request", "cron 必须是非空字符串")
        return value.strip()
    return default


def _job_title_from_snapshot(plan_snapshot, *, fallback: str = "") -> str:
    """由作业计划快照生成列表标题（模板/定时优先用其名称，见调用方）。"""
    if not isinstance(plan_snapshot, dict):
        return fallback
    plan = plan_snapshot.get("plan")
    items = None
    if isinstance(plan, dict):
        items = plan.get("tasks")
    if not isinstance(items, list):
        items = plan_snapshot.get("tasks")
    if not isinstance(items, list) or not items:
        return fallback
    labels = []
    for item in items:
        if not isinstance(item, dict):
            continue
        app_name = item.get("app")
        task_name = item.get("task")
        try:
            profile = get_app(app_name) if app_name else None
        except UnknownAppError:
            profile = None
        if profile is None or not isinstance(task_name, str):
            continue
        key_name = resolve_task_key(task_name, profile.tasks)
        spec = profile.tasks.get(key_name) if key_name else None
        if spec is not None:
            labels.append(f"{profile.label} · {spec.label}")
        else:
            labels.append(f"{profile.label} · {task_name}")
    if not labels:
        return fallback
    if len(labels) == 1:
        return labels[0][:_JOB_TITLE_MAX]
    text = " → ".join(labels)
    if len(text) > _JOB_TITLE_MAX:
        text = text[: _JOB_TITLE_MAX - 1] + "…"
    return text


_SOURCE_LABELS = {"manual": "手动", "schedule": "定时", "retry": "重试"}


def _job_tasks_from_snapshot(plan_snapshot) -> list[dict]:
    """把计划快照里的任务解析成列表（含中英文名与启用状态）。"""
    if not isinstance(plan_snapshot, dict):
        return []
    plan = plan_snapshot.get("plan")
    items = plan.get("tasks") if isinstance(plan, dict) else None
    if not isinstance(items, list):
        items = plan_snapshot.get("tasks")
    if not isinstance(items, list):
        return []
    tasks: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        app_name = item.get("app")
        task_name = item.get("task")
        if not isinstance(app_name, str) or not isinstance(task_name, str):
            continue
        try:
            profile = get_app(app_name) if app_name else None
        except UnknownAppError:
            profile = None
        app_label = profile.label if profile is not None else app_name
        task_label = task_name
        key_name = None
        if profile is not None:
            key_name = resolve_task_key(task_name, profile.tasks)
            spec = profile.tasks.get(key_name) if key_name else None
            if spec is not None:
                task_label = spec.label
                task_name = key_name
        item_id = item.get("id")
        tasks.append({
            "id": item_id if isinstance(item_id, str) else "",
            "app": app_name,
            "app_label": app_label,
            "task": task_name,
            "task_label": task_label,
            "enabled": item.get("enabled") is not False,
        })
    return tasks


def _job_result_steps(job: dict) -> list[dict]:
    """取出作业结果里的步骤列表（兼容包装层与裸结果）。"""
    result = job.get("result")
    if not isinstance(result, dict):
        return []
    inner = result.get("result")
    if not isinstance(inner, dict):
        inner = result
    steps = inner.get("steps")
    if not isinstance(steps, list):
        return []
    return [step for step in steps if isinstance(step, dict)]


def _step_display_label(step: dict) -> str:
    app_name = step.get("app") if isinstance(step.get("app"), str) else ""
    profile = None
    try:
        profile = get_app(app_name) if app_name else None
    except UnknownAppError:
        profile = None
    app_label = profile.label if profile is not None else app_name
    name = step.get("name")
    if not isinstance(name, str) or not name.strip():
        task_name = step.get("task")
        name = ""
        if isinstance(task_name, str) and task_name:
            name = task_name
            if profile is not None:
                key_name = resolve_task_key(task_name, profile.tasks)
                spec = profile.tasks.get(key_name) if key_name else None
                if spec is not None:
                    name = spec.label
    name = name.strip() if isinstance(name, str) else ""
    if app_label and name:
        return f"{app_label} · {name}"
    return app_label or name or ""


def _job_progress(job: dict, tasks: list[dict],
                  live: dict | None = None) -> dict:
    """列表「进度 / 当前任务」两列的数据：已完成或当前步骤 / 总步骤。"""
    status = job.get("status") or "queued"
    enabled = [task for task in tasks if task.get("enabled", True)]
    if not enabled:
        enabled = list(tasks)
    total = len(enabled)
    if status in ("queued", "leased"):
        return {"state": "queued", "index": 0, "total": total,
                "current": ""}
    if status == "running":
        index = 0
        current = ""
        if isinstance(live, dict):
            step = live.get("current_step")
            if isinstance(step, dict) and step:
                current = _step_display_label(step)
                item_id = step.get("item_id")
                if isinstance(item_id, str) and item_id:
                    for position, task in enumerate(enabled, start=1):
                        if task.get("id") == item_id:
                            index = position
                            break
            if index == 0:
                finished = live.get("finished")
                if isinstance(finished, int) and not isinstance(finished, bool):
                    index = min(total, finished + 1) if total else finished + 1
        return {"state": "running", "index": index, "total": total,
                "current": current}
    steps = _job_result_steps(job)
    if steps:
        index = min(total, len(steps)) if total else len(steps)
    else:
        index = total if status == "succeeded" else 0
    state = "unknown" if status == "unknown" else "done"
    current = _step_display_label(steps[-1]) if (
        status == "unknown" and steps) else ""
    return {"state": state, "index": index, "total": total,
            "current": current}


def _stats_active_job(job: dict | None, live: dict | None) -> dict | None:
    """统计页设备列需要的轻量活动作业信息（当前步骤与进度）。"""
    if not job:
        return None
    tasks = _job_tasks_from_snapshot(job.get("plan_snapshot"))
    progress = _job_progress(job, tasks, live)
    current = None
    if isinstance(live, dict):
        step = live.get("current_step")
        if isinstance(step, dict) and step.get("app") and step.get("task"):
            round_no = step.get("round_no")
            if isinstance(round_no, bool) or not isinstance(round_no, int):
                round_no = None
            current = {
                "app": str(step.get("app") or ""),
                "task": str(step.get("task") or ""),
                "item_id": str(step.get("item_id") or ""),
                "round_no": round_no,
                "label": _step_display_label(step),
            }
    return {
        "id": job.get("id") or "",
        "status": job.get("status") or "",
        "title": (job.get("title")
                  or _job_title_from_snapshot(job.get("plan_snapshot"))),
        "started_at": job.get("started_at"),
        "progress": {
            "state": progress.get("state") or "",
            "index": progress.get("index") or 0,
            "total": progress.get("total") or 0,
            "current": progress.get("current") or "",
        },
        "current": current,
    }


def _job_summary(job: dict, device_name: str | None = None,
                 schedule_names: dict | None = None,
                 live_progress: dict | None = None) -> dict:
    keys = ("id", "device_id", "title", "template_id", "resume", "source",
            "schedule_id", "scheduled_for", "priority", "status",
            "cancel_requested_at", "error", "created_by", "created_at",
            "updated_at", "started_at", "finished_at", "result")
    data = {key: job.get(key) for key in keys}
    source = job.get("source") or "manual"
    label = _SOURCE_LABELS.get(source, source)
    if source == "schedule":
        schedule_name = (schedule_names or {}).get(job.get("schedule_id"))
        if schedule_name:
            label = f"定时·{schedule_name}"
    data["source_label"] = label
    data["title"] = job.get("title") or _job_title_from_snapshot(
        job.get("plan_snapshot"))
    data["device_name"] = device_name or ""
    tasks = _job_tasks_from_snapshot(job.get("plan_snapshot"))
    data["tasks"] = tasks
    data["task_count"] = len(tasks)
    data["progress"] = _job_progress(job, tasks, live_progress)
    return data


def _device_name_map(store: ControlStore) -> dict[str, str]:
    # 历史作业仍需显示已归档设备的名称。
    return {device["id"]: device.get("name") or ""
            for device in store.list_devices(include_archived=True)}


def _schedule_name_map(store: ControlStore) -> dict[str, str]:
    # 已删除规则的历史作业仍显示原规则名。
    return {schedule["id"]: schedule.get("name") or ""
            for schedule in store.list_schedules(include_deleted=True)}


def _backup_directory(app: "WebApp") -> Path:
    return (Path(app.backup_dir).expanduser()
            if app.backup_dir is not None
            else Path(app.store.path).parent / "backups")


_INCIDENT_TEXT_FIELDS = ("reason", "suffix", "phase", "status", "task",
                         "task_key", "item_id", "app", "ts")


def _incident_json_summary(attachment_store, attachment: dict) -> dict:
    """从事故现场目录里的 incident.json 提取摘要，读取失败时返回空摘要。"""
    if attachment_store is None:
        return {}
    try:
        raw = attachment_store.read_content(attachment)
        data = json.loads(raw.decode("utf-8"))
    except (ControlError, OSError, UnicodeDecodeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    summary: dict = {}
    for key in _INCIDENT_TEXT_FIELDS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            summary[key] = value.strip()[:300]
    for key in ("recoveries", "attempt"):
        value = data.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            summary[key] = value
    module = data.get("module")
    if isinstance(module, dict):
        name = module.get("module")
        if isinstance(name, str) and name.strip():
            summary["module"] = name.strip()[:100]
    return summary


def _attempt_incident_summaries(attachments: list[dict],
                                attachment_store) -> list[dict]:
    """按 incident_id 汇总每次尝试的事故现场：文件数、总大小和摘要。"""
    entries: dict[str, dict] = {}
    sources: dict[str, dict] = {}
    for attachment in attachments:
        incident_id = attachment.get("incident_id") or "_incident"
        entry = entries.get(incident_id)
        if entry is None:
            entry = {"incident_id": incident_id, "file_count": 0,
                     "size_bytes": 0}
            entries[incident_id] = entry
        entry["file_count"] += 1
        entry["size_bytes"] += int(attachment.get("size_bytes") or 0)
        name = str(attachment.get("relative_path") or "").rsplit("/", 1)[-1]
        if name == "incident.json" and incident_id not in sources:
            sources[incident_id] = attachment
    summaries = []
    for incident_id, entry in entries.items():
        source = sources.get(incident_id)
        if source is not None:
            entry.update(_incident_json_summary(attachment_store, source))
        summaries.append(entry)
    return summaries


_ZIP_BAD_CHARS = set('\\/:*?"<>|\r\n\t')
_ATTACHMENT_LABELS = {
    "screen_before.png": "失败前截图",
    "screen_after.png": "失败后截图",
    "screen_start.png": "开始时截图",
    "screen_end.png": "结束时截图",
    "ui_before.xml": "失败前界面结构",
    "ui_after.xml": "失败后界面结构",
    "incident.json": "事故信息（原因、证据、参数）",
    "log_tail.txt": "日志尾部",
}
_JOB_STATUS_LABELS = {
    "queued": "排队中", "leased": "已分配", "running": "运行中",
    "succeeded": "成功", "failed": "失败", "cancelled": "已取消",
    "unknown": "结果未知",
}


def _safe_zip_part(value, *, fallback: str = "未命名",
                   limit: int = 60) -> str:
    text = "".join(
        "_" if ch in _ZIP_BAD_CHARS or ord(ch) < 32 else ch
        for ch in str(value or ""))
    text = text.strip().strip(".").strip()
    if not text:
        text = fallback
    return text[:limit]


def _incident_meta(incident_id: str) -> tuple[str, str]:
    match = re.match(
        r"^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})_", incident_id or "")
    if not match:
        return "", ""
    year, month, day, hour, minute, second = match.groups()
    return f"{year}-{month}-{day}", f"{hour}:{minute}:{second}"


def _incident_dir_name(attempt_number: int, incident_id: str,
                       summary: dict, used: set[str]) -> str:
    date_text, time_text = _incident_meta(incident_id)
    task_label = summary.get("task") if isinstance(summary, dict) else ""
    if not task_label:
        parts = (incident_id or "").split("_")
        task_label = parts[4] if len(parts) > 4 else "事故现场"
    label = _safe_zip_part(task_label, fallback="事故现场", limit=40)
    stamp = f"{date_text}_{time_text.replace(':', '')}" if date_text else "事故"
    base = f"第{attempt_number}次尝试_{stamp}_{label}"
    name = base
    suffix = 2
    while name in used:
        name = f"{base}_{suffix}"
        suffix += 1
    used.add(name)
    return name


def _build_job_attachments_zip(app, job: dict) -> tuple[bytes, str]:
    """打包作业的全部失败附件与每次尝试的任务日志，返回 (zip 字节, 文件名)。"""
    store = app.store
    attachment_store = app.attachment_store
    attempts = store.list_attempts(job["id"])
    entries: list[tuple[str, bytes]] = []
    used_dirs: set[str] = set()
    skipped: list[str] = []
    incident_lines: list[str] = []
    readme_attempts: list[str] = []
    attempts_with_attachments: list[int] = []
    for attempt in attempts:
        number = attempt.get("number") or 0
        attachments = store.list_attachments(attempt["id"])
        summaries: dict[str, dict] = {}
        if attachments:
            attempts_with_attachments.append(number)
            for item in _attempt_incident_summaries(attachments,
                                                    attachment_store):
                summaries[item["incident_id"]] = item
        grouped: dict[str, list[dict]] = {}
        for attachment in attachments:
            incident_id = attachment.get("incident_id") or "_incident"
            grouped.setdefault(incident_id, []).append(attachment)
        for incident_id, files in grouped.items():
            summary = summaries.get(incident_id) or {}
            dir_name = _incident_dir_name(number, incident_id, summary,
                                          used_dirs)
            incident_lines.append(f"  {dir_name}/")
            reason = summary.get("reason")
            if reason:
                incident_lines.append(f"    原因：{reason}")
            phase = summary.get("phase") or summary.get("suffix")
            if phase:
                incident_lines.append(f"    阶段：{phase}")
            for attachment in files:
                try:
                    content = attachment_store.read_content(attachment)
                except (ControlError, OSError) as e:
                    skipped.append(
                        f"{attachment.get('relative_path')}: {e}")
                    continue
                file_name = _safe_zip_part(
                    attachment.get("file_name")
                    or attachment.get("relative_path") or "附件",
                    fallback="附件")
                entries.append((f"{dir_name}/{file_name}", content))
                label = _ATTACHMENT_LABELS.get(file_name, "")
                incident_lines.append(
                    f"    {file_name}" + (f" → {label}" if label else ""))
        readme_attempts.append(
            f"  第 {number} 次：{attempt.get('status')} · "
            f"{attempt.get('started_at') or '-'} – "
            f"{attempt.get('finished_at') or '-'} · "
            f"租约 #{attempt.get('lease_token')}"
            + (f" · {attempt.get('error')}" if attempt.get("error") else ""))
        if app.log_store is not None:
            log_entries = app.log_store.read_log(
                attempt["agent_id"], attempt["id"])
            if log_entries:
                lines = [
                    f"作业：{job.get('title') or ''}（{job['id']}）",
                    f"尝试：第 {number} 次 / 状态：{attempt.get('status')} / "
                    f"{attempt.get('started_at') or '-'} → "
                    f"{attempt.get('finished_at') or '-'}",
                    f"尝试编号：{attempt['id']}",
                    "---- 日志 ----",
                ]
                for entry in log_entries:
                    lines.append(f"#{entry.get('seq')} {entry.get('text', '')}")
                entries.append((f"第{number}次尝试_任务日志.log",
                                ("\n".join(lines) + "\n").encode("utf-8")))
    if not attempts_with_attachments:
        return b"", ""
    status = job.get("status") or ""
    lines = [
        "Coinpilot 失败附件说明",
        "========================================",
        f"作业：{job.get('title') or ''}（{job['id']}）",
        f"设备：{job.get('device_id') or '-'}",
        f"提交人：{job.get('created_by') or '-'}",
        f"创建时间：{job.get('created_at') or '-'}",
        f"起止时间：{job.get('started_at') or '-'} → "
        f"{job.get('finished_at') or '-'}",
        f"最终状态：{_JOB_STATUS_LABELS.get(status, status)}"
        f"（{job.get('error') or '-'}）",
        "",
        "尝试记录：",
        *readme_attempts,
        "",
        "失败现场：",
        *incident_lines,
    ]
    if skipped:
        lines += ["", "跳过（读取失败）：", *[f"  {item}" for item in skipped]]
    readme = "\n".join(lines) + "\n"
    numbers = sorted(set(attempts_with_attachments))
    span = (f"第{numbers[0]}次尝试" if len(numbers) == 1
            else f"第{numbers[0]}-{numbers[-1]}次尝试")
    title = _safe_zip_part(job.get("title") or "作业", fallback="作业",
                           limit=30)
    date_text = str(job.get("created_at") or "")[:10] or "未知日期"
    filename = (f"coinpilot_{title}_{date_text}_{job['id'][:8]}_{span}"
                f"_失败附件.zip")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("00_说明.txt", readme.encode("utf-8"))
        for arcname, content in entries:
            archive.writestr(arcname, content)
    return buffer.getvalue(), filename


def _job_detail(store: ControlStore, job: dict,
                attachment_store=None) -> dict:
    device = store.get_device(job["device_id"])
    live = (store.latest_step_progress(job["id"])
            if job.get("status") == "running" else None)
    detail = _job_summary(job, device.get("name") or "",
                          _schedule_name_map(store), live)
    detail["plan_snapshot"] = job.get("plan_snapshot")
    attempts = store.list_attempts(job["id"])
    for attempt in attempts:
        attachments = store.list_attachments(attempt["id"])
        attempt["attachments"] = attachments
        attempt["incidents"] = _attempt_incident_summaries(
            attachments, attachment_store)
    detail["attempts"] = attempts
    detail["events"] = store.list_events(job_id=job["id"], limit=500)
    return detail


def _is_plan_expression(value) -> bool:
    if isinstance(value, dict):
        return True
    if isinstance(value, str):
        text = value.strip().lower()
        return text.startswith(("random(", "randint(", "uniform(",
                                "choice("))
    if isinstance(value, list):
        return any(_is_plan_expression(item) for item in value)
    return False


_MANAGED_PLAN_BODY_KEYS = ("tasks", "rounds", "task_interval",
                           "round_interval", "app_grouping",
                           "app_switch_interval", "state_key",
                           "day_reset_hour", "resume")


def _build_template_snapshot(body: dict, name: str,
                             base_plan: dict | None = None) -> dict:
    raw_tasks = body.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ApiError(400, "bad_request", "模板至少需要一个任务")
    rounds = body.get("rounds", 1)
    if not _is_plan_expression(rounds) and (
            isinstance(rounds, bool) or not isinstance(rounds, int)
            or not (1 <= rounds <= 100)):
        raise ApiError(400, "bad_request",
                       "rounds 必须是 1~100 的整数或随机表达式")
    interval = body.get("task_interval", 0)
    if not _is_plan_expression(interval) and (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float)) or interval < 0):
        raise ApiError(400, "bad_request",
                       "task_interval 必须是非负数字或随机表达式")
    tasks = []
    apps = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ApiError(400, "bad_request", f"tasks[{index}] 必须是对象")
        app_name = item.get("app")
        task_name = item.get("task")
        params = item.get("params", {})
        if not isinstance(app_name, str) or not app_name:
            raise ApiError(400, "bad_request", "任务缺少应用")
        if not isinstance(task_name, str) or not task_name:
            raise ApiError(400, "bad_request", "任务缺少任务键")
        if not isinstance(params, dict):
            raise ApiError(400, "bad_request", "参数必须是对象")
        item_id = item.get("id", "")
        if item_id is None:
            item_id = ""
        if not isinstance(item_id, str):
            raise ApiError(400, "bad_request",
                           f"tasks[{index}].id 必须是字符串")
        item_id = item_id.strip()
        if len(item_id) > 64:
            raise ApiError(400, "bad_request",
                           f"tasks[{index}].id 过长（最多 64 字符）")
        if item_id:
            if item_id in seen_ids:
                raise ApiError(400, "invalid_params",
                               f"tasks 中 id 重复: {item_id}")
            seen_ids.add(item_id)
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ApiError(400, "bad_request",
                           f"tasks[{index}].enabled 必须是 true/false")
        try:
            profile = get_app(app_name)
        except UnknownAppError as e:
            raise ApiError(400, "invalid_params", str(e))
        key_name = resolve_task_key(task_name, profile.tasks)
        if key_name is None:
            raise ApiError(
                400, "invalid_params",
                f"应用 {profile.key} 未知任务 {task_name!r}")
        declaration = get_declaration(profile, key_name)
        unknown = sorted(set(params) - set(declaration.param_names))
        if unknown:
            raise ApiError(
                400, "invalid_params",
                f"任务 {key_name} 不支持参数 {', '.join(unknown)}")
        for param_name, value in params.items():
            if _is_plan_expression(value):
                continue
            declaration.param(param_name).validate(value)
        apps.append(profile.key)
        entry = {"app": profile.key, "task": key_name,
                 "params": dict(params)}
        if item_id:
            entry["id"] = item_id
        if not enabled:
            entry["enabled"] = False
        tasks.append(entry)
    plan = {
        "version": 2,
        "name": name,
        "default_app": apps[0],
        "rounds": rounds,
        "task_interval": interval,
        "tasks": tasks,
    }
    for key in ("round_interval", "app_grouping", "app_switch_interval",
                "state_key", "day_reset_hour", "resume"):
        if key in body:
            plan[key] = body[key]
    # 编辑已有模板时保留表单不管理的计划字段（logging/recovery/description 等），
    # 避免普通保存把内置模板的 resume.enabled=false 等设置重置掉。
    if isinstance(base_plan, dict):
        managed = {"version", "name", "default_app", *_MANAGED_PLAN_BODY_KEYS}
        for key, value in base_plan.items():
            if key not in managed:
                plan[key] = value
    # 固定断点状态键：创建时写入当前模板名，之后改名不再改变断点身份。
    state_key = plan.get("state_key")
    if not isinstance(state_key, str) or not state_key.strip():
        plan["state_key"] = name
    else:
        plan["state_key"] = state_key.strip()
    try:
        plan_from_dict(plan, source=f"<template:{name}>")
    except PlanError as e:
        raise ApiError(400, "invalid_params", str(e))
    return {"plan": plan}


def _decode_reconnect_info(value) -> dict:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _device_dto(device: dict, active_job: dict | None, queued: int,
                *, device_name: str | None = None) -> dict:
    keys = ("id", "agent_id", "name", "transport", "address", "port",
            "model", "android_version", "connection_status",
            "dispatch_paused", "paused_reason", "blocked_by_job_id",
            "blocked_reason", "last_seen_at", "archived_at",
            "disabled_at", "disabled_reason")
    data = {key: device.get(key) for key in keys}
    data["reconnect"] = _decode_reconnect_info(device.get("reconnect_info"))
    name = device.get("name") or (device_name or "")
    data["active_job"] = (_job_summary(active_job, name)
                          if active_job else None)
    data["queued_jobs"] = queued
    return data


def _parse_iso_dt(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_task_params(job, app: str, task: str,
                         item_id: str = "") -> dict:
    if not isinstance(job, dict):
        return {}
    snapshot = job.get("plan_snapshot")
    if not isinstance(snapshot, dict):
        return {}
    plan = snapshot.get("plan")
    items = plan.get("tasks") if isinstance(plan, dict) else None
    if not isinstance(items, list):
        items = snapshot.get("tasks")
    if not isinstance(items, list):
        return {}
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("app") != app or item.get("task") != task:
            continue
        item_key = str(item.get("id") or item.get("item_id") or "")
        if item_id and item_key and item_key != item_id:
            continue
        params = item.get("params")
        return dict(params) if isinstance(params, dict) else {}
    return {}


def _decode_evidence(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


class CoinpilotRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "coinpilot"

    @property
    def app(self) -> WebApp:
        return self.server.app

    def log_message(self, fmt, *args):
        log.debug("http: " + fmt, *args)

    # ------------------------------------------------------------ 基础响应
    def _send_bytes(self, status: int, body: bytes, content_type: str,
                    headers: list[tuple[str, str]] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Coinpilot-Build", BUILD_ID)
        self.send_header("X-Coinpilot-API", str(API_VERSION))
        for key, value in _SECURITY_HEADERS:
            self.send_header(key, value)
        for key, value in headers or []:
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionError):
            pass

    def _send_json(self, status: int, data, headers=None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8",
                         headers)

    def _error(self, status: int, code: str, message: str) -> None:
        self._send_json(status, {"error": {"code": code,
                                           "message": message}})

    def _cookie_token(self) -> str:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except Exception:
            return ""
        morsel = cookie.get(_SESSION_COOKIE)
        return morsel.value if morsel is not None else ""

    def _session_cookie(self, token: str, *, clear: bool = False) -> tuple[str, str]:
        parts = [f"{_SESSION_COOKIE}={'' if clear else token}",
                 "Path=/", "HttpOnly", "SameSite=Strict"]
        if clear:
            parts.append("Max-Age=0")
        else:
            parts.append(f"Max-Age={int(self.app.session_ttl)}")
        if self.app.secure_cookies:
            parts.append("Secure")
        return "Set-Cookie", "; ".join(parts)

    def _session(self, *, required: bool = True) -> tuple[dict | None, str]:
        token = self._cookie_token()
        session = self.app.store.get_session(token) if token else None
        if session is None and required:
            raise ApiError(401, "unauthorized", "请先登录")
        return session, token

    def _require_writer(self) -> tuple[dict, str]:
        session, token = self._session(required=True)
        supplied = self.headers.get("X-CSRF-Token", "")
        if not self.app.store.session_csrf_valid(token, supplied):
            raise ApiError(403, "csrf_invalid", "请求校验失败，请刷新页面")
        return session, token

    def _read_body(self) -> bytes:
        """POST 请求体在分发前一次性读完，避免 keep-alive 连接残留字节。"""
        length_header = self.headers.get("Content-Length", "0")
        try:
            length = int(length_header)
        except ValueError:
            raise ApiError(400, "bad_request", "Content-Length 无效")
        if length <= 0:
            return b""
        if length > 1024 * 1024:
            raise ApiError(413, "payload_too_large", "请求体过大")
        return self.rfile.read(length)

    def _json_body(self) -> dict:
        raw = getattr(self, "_raw_body", b"")
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "bad_json", "请求体不是合法 JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "bad_json", "请求体必须是 JSON 对象")
        return data

    def _query(self) -> dict[str, list[str]]:
        return parse_qs(urlsplit(self.path).query)

    @staticmethod
    def _query_one(query: dict, name: str, default: str = "") -> str:
        values = query.get(name)
        return values[0] if values else default

    # ------------------------------------------------------------ 路由
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        try:
            if method == "POST":
                self._raw_body = self._read_body()
            self._route(method)
        except ApiError as e:
            self._error(e.status, e.code, e.message)
        except NotFoundError as e:
            self._error(404, "not_found", str(e))
        except IdempotencyConflict as e:
            self._error(409, "idempotency_conflict", str(e))
        except (InvalidTransition, LeaseMismatch) as e:
            self._error(409, "conflict", str(e))
        except TaskCatalogError as e:
            self._error(400, "invalid_params", str(e))
        except ControlError as e:
            self._error(400, "bad_request", str(e))
        except Exception:
            log.exception("HTTP 请求处理失败: %s %s", method, self.path)
            self._error(500, "internal_error", "服务器内部错误")

    def _route(self, method: str) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        if method == "GET" and path in _STATIC:
            self._static(path)
            return
        if path == "/api/session" and method == "GET":
            self._api_session()
            return
        if path == "/api/login" and method == "POST":
            self._api_login()
            return
        if path.startswith("/api/"):
            if method == "GET":
                self._route_get_api(path)
            elif method == "POST":
                self._route_post_api(path)
            else:
                raise ApiError(405, "method_not_allowed", "不支持的请求方法")
            return
        raise ApiError(404, "not_found", "页面不存在")

    def _static(self, path: str) -> None:
        filename, content_type = _STATIC[path]
        file_path = self.app.web_root / filename
        try:
            body = file_path.read_bytes()
        except OSError:
            raise ApiError(404, "not_found", "静态文件不存在")
        if filename == "index.html":
            body = body.replace(b"__BUILD_ID__", BUILD_ID.encode("utf-8"))
        self._send_bytes(200, body, content_type)

    # ------------------------------------------------------------ 登录
    def _api_session(self):
        session, _ = self._session(required=False)
        if session is None:
            self._send_json(200, {
                "authenticated": False,
                "build_id": BUILD_ID,
                "server_version": APP_VERSION,
            })
            return
        self._send_json(200, {
            "authenticated": True,
            "user": {"id": session["user_id"],
                     "username": session["username"]},
            "csrf_token": session["csrf_token"],
            "expires_at": session["expires_at"],
            "build_id": BUILD_ID,
            "server_version": APP_VERSION,
        })

    def _api_login(self):
        body = self._json_body()
        username = body.get("username")
        password = body.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise ApiError(400, "bad_request", "请输入用户名和密码")
        user = self.app.store.verify_user(username, password)
        if user is None:
            self.app.store.record_event(
                "web_login_failed", actor=username[:80])
            raise ApiError(401, "invalid_credentials", "用户名或密码错误")
        session = self.app.store.create_session(
            user["id"], ttl_seconds=self.app.session_ttl)
        self.app.store.record_event(
            "web_login", actor=user["username"])
        header = self._session_cookie(session["token"])
        self._send_json(200, {
            "authenticated": True,
            "user": {"id": user["id"], "username": user["username"]},
            "csrf_token": session["csrf_token"],
            "expires_at": session["expires_at"],
            "build_id": BUILD_ID,
            "server_version": APP_VERSION,
        }, headers=[header])

    def _api_logout(self):
        session, token = self._require_writer()
        self.app.store.delete_session(token)
        self.app.store.record_event(
            "web_logout", actor=session["username"])
        self._send_json(200, {"ok": True},
                        headers=[self._session_cookie("", clear=True)])

    # ------------------------------------------------------------ GET
    def _route_get_api(self, path: str) -> None:
        query = self._query()
        if path == "/api/catalog":
            self._session(required=True)
            self._send_json(200, build_catalog())
            return
        if path == "/api/system":
            self._session(required=True)
            self._api_system()
            return
        if path == "/api/about":
            self._session(required=True)
            self._api_about()
            return
        if path == "/api/agents":
            self._session(required=True)
            agents = []
            for agent in self.app.store.list_agents():
                detail = agent_compatibility_detail(agent)
                agents.append({
                    "id": agent["id"], "name": agent["name"],
                    "version": agent["version"],
                    "protocol_version": agent["protocol_version"],
                    "status": agent["status"],
                    "last_seen_at": agent["last_seen_at"],
                    "token_revoked_at": agent.get("token_revoked_at"),
                    "capabilities": agent.get("capabilities") or {},
                    "compatible": detail["compatible"],
                    "upgrade_reasons": detail["reasons"],
                })
            self._send_json(200, {"agents": agents})
            return
        if path == "/api/devices":
            self._session(required=True)
            self._api_devices(query)
            return
        if path == "/api/users":
            self._session(required=True)
            self._send_json(200, {"users": self.app.store.list_users()})
            return
        if path.startswith("/api/devices/") and path.endswith("/screenshot"):
            device_id = path[len("/api/devices/"):-len("/screenshot")]
            if not device_id or "/" in device_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_device_screenshot(device_id)
            return
        if path.startswith("/api/devices/") and path.endswith("/status"):
            device_id = path[len("/api/devices/"):-len("/status")]
            if not device_id or "/" in device_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_device_status(device_id)
            return
        if path.startswith("/api/devices/") and path.endswith("/apps"):
            device_id = path[len("/api/devices/"):-len("/apps")]
            if not device_id or "/" in device_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_device_apps(device_id, query)
            return
        if (path.startswith("/api/devices/")
                and path.endswith("/screen/stream")):
            device_id = path[len("/api/devices/"):-len("/screen/stream")]
            if not device_id or "/" in device_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_screen_stream(device_id)
            return
        if path == "/api/templates":
            self._session(required=True)
            self._send_json(200, {"templates": self.app.store.list_templates()})
            return
        if path.startswith("/api/templates/") and path.endswith("/export"):
            template_id = path[len("/api/templates/"):-len("/export")]
            if not template_id or "/" in template_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_template_export(template_id, query)
            return
        if path.startswith("/api/templates/"):
            template_id = path[len("/api/templates/"):]
            if not template_id or "/" in template_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._send_json(200, {
                "template": self.app.store.get_template(template_id)})
            return
        if path == "/api/groups":
            self._session(required=True)
            self._send_json(200, {
                "groups": self.app.store.list_device_groups()})
            return
        if path.startswith("/api/groups/"):
            group_id = path[len("/api/groups/"):]
            if not group_id or "/" in group_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._send_json(200, {
                "group": self.app.store.get_device_group(group_id)})
            return
        if path == "/api/schedules":
            self._session(required=True)
            self._send_json(200, {
                "schedules": self.app.store.list_schedules()})
            return
        if path == "/api/schedules/preview":
            self._session(required=True)
            self._api_schedule_preview(query)
            return
        if path.startswith("/api/schedules/") and path.endswith("/preview"):
            schedule_id = path[len("/api/schedules/"):-len("/preview")]
            self._session(required=True)
            schedule = self.app.store.get_schedule(schedule_id)
            count = self._preview_count(query)
            try:
                times = preview_rule(
                    schedule["cron"], schedule["timezone"], count)
            except ScheduleRuleError as e:
                raise ApiError(400, "invalid_schedule", str(e))
            self._send_json(200, {"times": times})
            return
        if path.startswith("/api/schedules/") and path.endswith("/occurrences"):
            schedule_id = path[len("/api/schedules/"):-len("/occurrences")]
            self._session(required=True)
            self.app.store.get_schedule(schedule_id, include_deleted=True)
            limit_text = self._query_one(query, "limit", "200")
            try:
                limit = max(1, min(1000, int(limit_text)))
            except ValueError:
                raise ApiError(400, "bad_request", "limit 必须是整数")
            names = _device_name_map(self.app.store)
            occurrences = self.app.store.list_schedule_occurrences(
                schedule_id, limit=limit)
            for item in occurrences:
                item["device_name"] = names.get(item.get("device_id"), "")
            self._send_json(200, {"occurrences": occurrences})
            return
        if path.startswith("/api/schedules/"):
            schedule_id = path[len("/api/schedules/"):]
            if not schedule_id or "/" in schedule_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._send_json(200, {
                "schedule": self.app.store.get_schedule(schedule_id)})
            return
        if path == "/api/jobs":
            self._session(required=True)
            self._api_jobs(query)
            return
        if path.startswith("/api/jobs/") and path.endswith("/attachments/zip"):
            job_id = path[len("/api/jobs/"):-len("/attachments/zip")]
            if not job_id or "/" in job_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_job_attachments_zip(job_id)
            return
        if path.startswith("/api/jobs/"):
            job_id = path[len("/api/jobs/"):]
            if "/" in job_id or not job_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            job = self.app.store.get_job(job_id)
            self._send_json(200, {"job": _job_detail(
                self.app.store, job, self.app.attachment_store)})
            return
        if path.startswith("/api/attempts/") and path.endswith("/log"):
            attempt_id = path[len("/api/attempts/"):-len("/log")]
            if not attempt_id or "/" in attempt_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_attempt_log(attempt_id, query)
            return
        if (path.startswith("/api/attempts/")
                and path.endswith("/attachments")):
            attempt_id = path[len("/api/attempts/"):-len("/attachments")]
            if not attempt_id or "/" in attempt_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self.app.store.get_attempt(attempt_id)
            attachments = self.app.store.list_attachments(attempt_id)
            self._send_json(200, {
                "attempt_id": attempt_id,
                "attachments": attachments,
                "incidents": _attempt_incident_summaries(
                    attachments, self.app.attachment_store),
            })
            return
        if path.startswith("/api/attachments/") and path.endswith("/content"):
            attachment_id = path[len("/api/attachments/"):-len("/content")]
            if not attachment_id or "/" in attachment_id:
                raise ApiError(404, "not_found", "接口不存在")
            self._session(required=True)
            self._api_attachment_content(attachment_id)
            return
        if path == "/api/task-status":
            self._session(required=True)
            self._api_task_status(query)
            return
        if path == "/api/task-records":
            self._session(required=True)
            self._api_task_records(query)
            return
        if path == "/api/income":
            self._session(required=True)
            self._api_income(query)
            return
        if path == "/api/events":
            self._session(required=True)
            self._api_events(query)
            return
        if path == "/api/stream":
            self._session(required=True)
            self._api_stream(query)
            return
        raise ApiError(404, "not_found", "接口不存在")

    def _require_agent_channel(self):
        server = self.app.agent_server
        if server is None:
            raise ApiError(503, "agent_channel_unavailable",
                           "未配置代理连接服务")
        return server

    @staticmethod
    def _agent_call(fn):
        try:
            return fn()
        except AgentOffline as e:
            raise ApiError(503, "agent_offline", str(e))
        except AgentRemoteError as e:
            raise ApiError(502, "agent_error",
                           f"代理返回错误 {e.code}: {e}")
        except (TimeoutError, ConnectionError, OSError) as e:
            raise ApiError(504, "agent_timeout", f"代理通信失败: {e}")

    @staticmethod
    def _device_address_value(value) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ApiError(400, "bad_request", "设备地址不能为空")
        address = value.strip()
        if len(address) > 255 or any(ch.isspace() for ch in address):
            raise ApiError(400, "bad_request", "设备地址格式无效")
        return address

    def _api_device_register(self):
        session, _ = self._require_writer()
        body = self._json_body()
        agent_id = body.get("agent_id")
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ApiError(400, "bad_request", "请选择所属代理")
        agent_id = agent_id.strip()
        address = self._device_address_value(body.get("address"))
        name = body.get("name", "")
        if not isinstance(name, str) or len(name.strip()) > 100:
            raise ApiError(400, "bad_request", "设备名称必须是 100 字以内字符串")
        name = name.strip()
        self.app.store.get_agent(agent_id)
        for existing in self.app.store.list_devices(include_archived=True):
            if (existing.get("agent_id") == agent_id
                    and existing.get("address") == address
                    and existing.get("disabled_at")):
                raise ApiError(400, "device_disabled",
                               "该地址的设备已下线，请先在设备列表恢复上线")
        server = self._require_agent_channel()
        result = self._agent_call(
            lambda: server.add_device(agent_id, address, name=name))
        self.app.store.record_event(
            "device_registration_requested", actor=session["username"],
            agent_id=agent_id,
            detail={"address": address, "name": name,
                    "connected": bool(result.get("connected"))})
        self._send_json(201, {
            "ok": True, "agent_id": agent_id, "address": address,
            "name": name, "result": result,
        })

    def _api_device_pair(self):
        session, _ = self._require_writer()
        body = self._json_body()
        agent_id = body.get("agent_id")
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ApiError(400, "bad_request", "请选择所属代理")
        agent_id = agent_id.strip()
        address = self._device_address_value(body.get("address"))
        port = body.get("pairing_port")
        if isinstance(port, str) and port.strip().isdigit():
            port = int(port.strip())
        if (isinstance(port, bool) or not isinstance(port, int)
                or not (1 <= port <= 65535)):
            raise ApiError(400, "bad_request",
                           "配对端口必须是 1~65535 的整数")
        code = body.get("pairing_code")
        if not isinstance(code, str) or not code.strip():
            raise ApiError(400, "bad_request", "配对码不能为空")
        self.app.store.get_agent(agent_id)
        server = self._require_agent_channel()
        result = self._agent_call(lambda: server.request_pair(
            agent_id, address, port, code.strip()))
        ok = bool(result.get("ok"))
        self.app.store.record_event(
            "device_paired" if ok else "device_pairing_failed",
            actor=session["username"], agent_id=agent_id,
            detail={"address": address, "pairing_port": port,
                    "code": result.get("code")})
        self._send_json(200, {"pairing": result})

    def _api_device_address(self, device_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        new_address = self._device_address_value(body.get("address"))
        device = self.app.store.get_device(device_id)
        if device.get("disabled_at"):
            raise ApiError(400, "device_disabled",
                           "设备已下线，请先恢复上线再修改地址")
        server = self._require_agent_channel()
        old_address = device.get("address") or ""
        result = self._agent_call(lambda: server.add_device(
            device["agent_id"], new_address,
            name=device.get("name") or "",
            replace_address=old_address))
        self.app.store.record_event(
            "device_address_update_requested", actor=session["username"],
            device_id=device_id, agent_id=device["agent_id"],
            detail={"old_address": old_address,
                    "new_address": new_address,
                    "connected": bool(result.get("connected"))})
        self._send_json(200, {
            "ok": True, "device_id": device_id,
            "address": new_address, "result": result,
        })

    def _api_device_reconnect(self, device_id: str):
        session, _ = self._require_writer()
        device = self.app.store.get_device(device_id)
        address = device.get("address") or ""
        if not address:
            raise ApiError(400, "bad_request", "设备没有登记的连接地址")
        if device.get("archived_at"):
            raise ApiError(400, "bad_request", "设备已删除")
        if device.get("disabled_at"):
            raise ApiError(400, "bad_request", "设备已下线，请先恢复上线")
        server = self._require_agent_channel()
        result = self._agent_call(
            lambda: server.reconnect_device(device["agent_id"], address))
        ok = bool(result.get("ok"))
        if ok:
            # 重连成功后清掉派发器对该设备的失败退避并恢复在线，
            # 让排队作业立即重新尝试（失败会重新进入退避）。
            if self.app.dispatcher is not None:
                self.app.dispatcher.reset_device_retry(device_id)
            try:
                self.app.store.set_device_connection(
                    device_id, "online")
            except ControlError:
                pass
        else:
            # 重连失败要立刻反映到列表，不能让界面继续显示在线。
            state = str(result.get("state") or "")
            status = ("identity_conflict" if state == "identity_conflict"
                      else "offline")
            try:
                self.app.store.set_device_connection(device_id, status)
            except ControlError:
                pass
        self.app.store.record_event(
            "device_reconnect_requested", actor=session["username"],
            device_id=device_id, agent_id=device["agent_id"],
            detail={"address": address, "ok": ok,
                    "state": result.get("state", ""),
                    "message": result.get("message", "")})
        self._send_json(200, {
            "ok": ok, "device_id": device_id, "result": result,
            "message": result.get("message", ""),
        })

    def _device_control_call(self, device_id: str, action: str,
                             params: dict | None = None) -> dict:
        device = self.app.store.get_device(device_id)
        address = device.get("address") or ""
        if not address:
            raise ApiError(400, "bad_request", "设备没有登记的连接地址")
        if device.get("archived_at"):
            raise ApiError(400, "bad_request", "设备已删除")
        if device.get("disabled_at"):
            raise ApiError(400, "bad_request", "设备已下线")
        server = self._require_agent_channel()
        payload = {"device_id": device_id, "address": address,
                   "action": action}
        if params:
            payload["params"] = params
        return self._agent_call(
            lambda: server.control_device(device["agent_id"], payload))

    def _api_device_status(self, device_id: str):
        self._session(required=True)
        result = self._device_control_call(device_id, "status")
        self._send_json(200, {
            "ok": True, "device_id": device_id,
            "state": result.get("state") or {},
        })

    def _agent_capabilities(self, device: dict) -> dict:
        agent_id = device.get("agent_id") or ""
        if not agent_id:
            return {}
        try:
            agent = self.app.store.get_agent(agent_id)
        except NotFoundError:
            return {}
        capabilities = agent.get("capabilities") if agent else None
        return capabilities if isinstance(capabilities, dict) else {}

    def _api_device_apps(self, device_id: str, query=None):
        """读取已支持应用在设备上的安装状态与版本（60 秒缓存）。"""
        self._session(required=True)
        device = self.app.store.get_device(device_id)
        refresh = self._query_one(query or {}, "refresh") in (
            "1", "true", "yes")
        now = time.monotonic()
        if not refresh:
            with self.app._apps_lock:
                cached = self.app._apps_cache.get(device_id)
            if cached and now - cached["at"] < _APPS_CACHE_TTL:
                self._send_json(200, dict(cached["payload"], cached=True))
                return
        if not self._agent_capabilities(device).get("device_apps"):
            raise ApiError(409, "agent_upgrade_required",
                           "当前代理版本不支持读取应用版本，请升级代理后再试")
        result = self._device_control_call(device_id, "apps")
        if not result.get("ok"):
            raise ApiError(502, "agent_error",
                           str(result.get("message") or "读取应用版本失败"))
        payload = {
            "ok": True,
            "device_id": device_id,
            "captured_at": datetime.now(timezone.utc).isoformat(
                timespec="milliseconds"),
            "apps": result.get("apps") or [],
        }
        with self.app._apps_lock:
            self.app._apps_cache[device_id] = {"at": now, "payload": payload}
        self._send_json(200, dict(payload, cached=False))

    def _api_device_control(self, device_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        action = body.get("action")
        if (not isinstance(action, str)
                or action not in agent_proto.DEVICE_CONTROL_ACTIONS):
            raise ApiError(400, "bad_request", "不支持的设备控制动作")
        if action == "status":
            raise ApiError(400, "bad_request", "状态读取请使用 GET 接口")
        if action == "apps":
            raise ApiError(400, "bad_request", "应用版本读取请使用 GET 接口")
        params = body.get("params")
        if params is not None and not isinstance(params, dict):
            raise ApiError(400, "bad_request", "params 必须是对象")
        result = self._device_control_call(device_id, action, params)
        ok = bool(result.get("ok"))
        device = self.app.store.get_device(device_id)
        self.app.store.record_event(
            "device_control_requested", actor=session["username"],
            device_id=device_id, agent_id=device["agent_id"],
            detail={"action": action, "ok": ok,
                    "message": str(result.get("message") or "")[:200]})
        self._send_json(200, {
            "ok": ok, "device_id": device_id, "action": action,
            "message": result.get("message", ""),
            "state": result.get("state") or {},
        })

    def _api_device_name(self, device_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        name = body.get("name")
        if not isinstance(name, str):
            raise ApiError(400, "bad_request", "设备名称必须是字符串")
        if len(name.strip()) > 100:
            raise ApiError(400, "bad_request", "设备名称不能超过 100 字")
        device = self.app.store.set_device_name(
            device_id, name, actor=session["username"])
        self._send_json(200, {"device": _device_dto(device, None, 0)})

    def _sync_agent_disabled_devices(self, agent_id: str) -> None:
        """把下线/归档状态同步给代理；代理离线时忽略，重连后自动补发。"""
        server = getattr(self.app, "agent_server", None)
        if server is None or not agent_id:
            return
        try:
            server.sync_disabled_devices(agent_id)
        except Exception:
            pass

    def _api_device_delete(self, device_id: str):
        session, _ = self._require_writer()
        device = self.app.store.archive_device(
            device_id, actor=session["username"])
        self._sync_agent_disabled_devices(device.get("agent_id"))
        self._send_json(200, {"ok": True, "device": _device_dto(device, None, 0)})

    def _api_device_restore(self, device_id: str):
        session, _ = self._require_writer()
        device = self.app.store.restore_device(
            device_id, actor=session["username"])
        self._sync_agent_disabled_devices(device.get("agent_id"))
        self._send_json(200, {"ok": True, "device": _device_dto(device, None, 0)})

    def _api_device_disable(self, device_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        reason = body.get("reason", "")
        if not isinstance(reason, str):
            raise ApiError(400, "bad_request", "reason 必须是字符串")
        device = self.app.store.set_device_disabled(
            device_id, True, reason=reason, actor=session["username"])
        self._sync_agent_disabled_devices(device.get("agent_id"))
        self._send_json(200, {"device": _device_dto(device, None, 0)})

    def _api_device_enable(self, device_id: str):
        session, _ = self._require_writer()
        device = self.app.store.set_device_disabled(
            device_id, False, actor=session["username"])
        self._sync_agent_disabled_devices(device.get("agent_id"))
        self._send_json(200, {"device": _device_dto(device, None, 0)})

    def _api_device_pause(self, device_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        paused = body.get("paused")
        if not isinstance(paused, bool):
            raise ApiError(400, "bad_request", "paused 必须是布尔值")
        reason = body.get("reason", "")
        if not isinstance(reason, str):
            raise ApiError(400, "bad_request", "reason 必须是字符串")
        reason = reason.strip()[:200]
        if paused and not reason:
            reason = "人工暂停派发"
        device = self.app.store.set_device_paused(
            device_id, paused, reason=reason, actor=session["username"])
        self._send_json(200, {"device": _device_dto(device, None, 0)})

    def _version_info(self) -> dict:
        info = version_payload()
        info.update({
            "app_version": APP_VERSION,
            "build_id": BUILD_ID,
            "api_version": API_VERSION,
            "protocol_version": agent_proto.PROTOCOL_VERSION,
        })
        return info

    def _api_about(self):
        self._send_json(200, {
            "name": "CoinPilot",
            "version": self._version_info(),
            "changelog": load_changelog(),
        })

    def _api_system(self):
        migrations = self.app.store.list_migrations()
        schema_version = migrations[-1]["version"] if migrations else 0
        agents = []
        for agent in self.app.store.list_agents():
            detail = agent_compatibility_detail(agent)
            agents.append({
                "id": agent["id"], "name": agent["name"],
                "version": agent["version"],
                "protocol_version": agent["protocol_version"],
                "status": agent["status"],
                "last_seen_at": agent["last_seen_at"],
                "token_revoked_at": agent.get("token_revoked_at"),
                "compatible": detail["compatible"],
                "upgrade_reasons": detail["reasons"],
            })
        backup_dir = _backup_directory(self.app)
        backups = []
        if backup_dir.is_dir():
            files = []
            for child in backup_dir.iterdir():
                try:
                    if child.is_file() and child.suffix == ".db":
                        stat = child.stat()
                        files.append((stat.st_mtime, child, stat))
                except OSError:
                    continue
            files.sort(key=lambda item: item[0], reverse=True)
            for mtime, child, stat in files[:10]:
                backups.append({
                    "name": child.name,
                    "bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(
                        mtime, tz=timezone.utc).isoformat(
                            timespec="milliseconds"),
                })
        db_path = Path(self.app.store.path)
        db_sizes = {}
        for suffix, key in (("", "database"),
                            ("-wal", "wal"), ("-shm", "shm")):
            try:
                file_path = Path(str(db_path) + suffix)
                db_sizes[key] = (file_path.stat().st_size
                                 if file_path.exists() else 0)
            except OSError:
                db_sizes[key] = 0
        log_stats = (self.app.log_store.stats()
                     if self.app.log_store is not None else None)
        retention = self.app.retention_config
        self._send_json(200, {
            "version": {
                **self._version_info(),
                "schema_version": schema_version,
                "schema_latest": LATEST_SCHEMA_VERSION,
            },
            "migrations": migrations,
            "agents": agents,
            "backups": backups,
            "retention": retention,
            "storage": {
                "database_bytes": db_sizes["database"],
                "wal_bytes": db_sizes["wal"],
                "shm_bytes": db_sizes["shm"],
                "logs": log_stats,
            },
        })

    def _api_system_backup(self):
        session, _ = self._require_writer()
        backup_dir = _backup_directory(self.app)
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        source = Path(self.app.store.path)
        destination = backup_dir / f"{source.stem}-manual-{stamp}.db"
        suffix = 2
        while destination.exists():
            destination = backup_dir / f"{source.stem}-manual-{stamp}-{suffix}.db"
            suffix += 1
        try:
            self.app.store.checkpoint()
            path = backup_database(source, destination)
        except Exception as e:
            raise ApiError(500, "backup_failed", f"备份失败: {e}")
        stat = path.stat()
        backup = {
            "name": path.name,
            "bytes": stat.st_size,
            "modified_at": datetime.fromtimestamp(
                stat.st_mtime, tz=timezone.utc).isoformat(
                    timespec="milliseconds"),
        }
        self.app.store.record_event(
            "system_backup_created", actor=session["username"],
            detail={"name": backup["name"], "bytes": backup["bytes"]})
        self._send_json(201, {"backup": backup})

    def _api_devices(self, query=None):
        include_archived = bool(
            self._query_one(query or {}, "include_archived") in
            ("1", "true", "yes"))
        active = self.app.store.active_jobs_by_device()
        counts = self.app.store.job_status_counts()
        agents = {agent["id"]: agent
                  for agent in self.app.store.list_agents()}
        devices = []
        for device in self.app.store.list_devices(
                include_archived=include_archived):
            device_counts = counts.get(device["id"], {})
            active_job = active.get(device["id"])
            active_name = device.get("name") or ""
            dto = _device_dto(device, active_job,
                              device_counts.get("queued", 0),
                              device_name=active_name)
            agent = agents.get(device["agent_id"])
            dto["agent_version"] = agent["version"] if agent else ""
            capabilities = (agent.get("capabilities") or {}) if agent else {}
            dto["control_supported"] = bool(
                isinstance(capabilities, dict)
                and capabilities.get("device_control"))
            dto["apps_supported"] = bool(
                isinstance(capabilities, dict)
                and capabilities.get("device_apps"))
            dto["agent_upgrade_required"] = bool(
                agent and not agent_compatibility_detail(agent)["compatible"])
            devices.append(dto)
        pending = []
        for item in self.app.store.list_pending_devices():
            pending.append({
                "agent_id": item["agent_id"],
                "address": item["address"],
                "name": item.get("name", ""),
                "transport": item.get("transport", ""),
                "connection_status": item.get("connection_status", ""),
                "error": item.get("error", ""),
                "reconnect": _decode_reconnect_info(
                    item.get("reconnect_info")),
                "first_seen_at": item.get("first_seen_at"),
                "last_seen_at": item.get("last_seen_at"),
            })
        self._send_json(200, {
            "devices": devices, "pending_devices": pending})

    def _api_device_screenshot(self, device_id: str):
        self.app.store.get_device(device_id)
        provider = self.app.screenshot_provider
        error_message = "未配置设备截图通道"
        if provider is not None:
            try:
                payload = provider(device_id)
                image = base64.b64decode(
                    payload["image_base64"], validate=True)
                if not image:
                    raise ValueError("截图内容为空")
                mime = str(payload.get("mime_type") or "image/jpeg")
                captured_at = str(payload.get("captured_at") or "")
                record = {"image": image, "mime": mime,
                          "captured_at": captured_at}
                with self.app._screenshot_lock:
                    self.app._screenshot_cache[device_id] = record
                self._send_bytes(
                    200, image, mime, headers=[
                        ("X-Screenshot-Captured-At", captured_at),
                        ("X-Screenshot-Cached", "0"),
                    ])
                return
            except (KeyError, ValueError, binascii.Error, TypeError) as e:
                error_message = f"截图数据无效: {e}"
            except Exception as e:
                error_message = str(e) or type(e).__name__
        with self.app._screenshot_lock:
            cached = self.app._screenshot_cache.get(device_id)
            if cached is not None:
                cached = dict(cached)
        if cached is not None:
            self._send_bytes(
                200, cached["image"], cached["mime"], headers=[
                    ("X-Screenshot-Captured-At", cached["captured_at"]),
                    ("X-Screenshot-Cached", "1"),
                ])
            return
        raise ApiError(503, "screenshot_unavailable",
                       f"暂时无法获取设备画面: {error_message}")

    def _api_screen_stream(self, device_id: str):
        self.app.store.get_device(device_id)
        hub = self.app.screen_hub
        if hub is None:
            raise ApiError(503, "screen_unavailable", "未配置实时屏幕服务")
        try:
            meta, subscriber = hub.subscribe(device_id)
        except ScreenUnavailable as e:
            raise ApiError(503, "screen_unavailable", str(e))
        except NotFoundError:
            raise
        except Exception as e:
            raise ApiError(503, "screen_unavailable",
                           str(e) or type(e).__name__)

        def encode(item: dict) -> bytes:
            return (json.dumps(item, ensure_ascii=False,
                               separators=(",", ":")) + "\n").encode("utf-8")

        try:
            self.send_response(200)
            self.send_header("Content-Type",
                             "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            for key, value in _SECURITY_HEADERS:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(encode({"type": "meta", **meta}))
            self.wfile.flush()
            while not self.app.stop_event.is_set():
                hub.touch(subscriber)
                try:
                    item = subscriber.queue.get(timeout=1.0)
                except queue.Empty:
                    self.wfile.write(b'{"type":"ping"}\n')
                    self.wfile.flush()
                    continue
                hub.touch(subscriber)
                self.wfile.write(encode(item))
                self.wfile.flush()
                if item.get("type") == "end":
                    break
        except (BrokenPipeError, ConnectionError, OSError):
            pass
        finally:
            hub.unsubscribe(device_id, subscriber)

    def _parse_day(self, query) -> str:
        raw = (self._query_one(query, "day") or "").strip()
        if not raw:
            return self.app.store.day_for(None)
        try:
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            raise ApiError(400, "bad_request", "day 必须是 YYYY-MM-DD")

    def _api_task_status(self, query):
        day = self._parse_day(query)
        catalog = build_catalog()
        apps = []
        for app in catalog.get("apps", []):
            tasks = [
                {"key": task["key"], "label": task["label"]}
                for task in app.get("tasks", [])
                if task.get("key") not in INTERNAL_TASK_KEYS
            ]
            apps.append({
                "key": app["key"], "label": app["label"],
                "tasks": tasks,
            })
        devices = self.app.store.list_devices()
        active_jobs = self.app.store.active_jobs_by_device()
        agents = {agent["id"]: agent
                  for agent in self.app.store.list_agents()}
        records = self.app.store.list_task_records(day=day)
        by_cell: dict[tuple, list[dict]] = {}
        for record in records:
            key = (record["device_id"], record["app"], record["task"])
            by_cell.setdefault(key, []).append(record)

        device_rows = []
        for device in devices:
            cells = {}
            executed = valid = success = 0
            for app in apps:
                for task in app["tasks"]:
                    cell_records = by_cell.get(
                        (device["id"], app["key"], task["key"]), [])
                    if not cell_records:
                        state = "notrun"
                        last = None
                    else:
                        outcomes = [item["outcome"]
                                    for item in cell_records]
                        if "done" in outcomes:
                            state = "done"
                        elif any(outcome in FAILED_STEP_OUTCOMES
                                 for outcome in outcomes):
                            state = "failed"
                        else:
                            state = "invalid"
                        last = cell_records[0]
                        executed += 1
                        if state in ("done", "failed"):
                            valid += 1
                        if state == "done":
                            success += 1
                    cells[f"{app['key']}:{task['key']}"] = {
                        "state": state,
                        "record_count": len(cell_records),
                        "last_outcome": last["outcome"] if last else None,
                        "last_finished_at": (last["finished_at"]
                                             if last else None),
                    }
            active_job = active_jobs.get(device["id"])
            live = (self.app.store.latest_step_progress(active_job["id"])
                    if active_job
                    and active_job.get("status") == "running" else None)
            agent = agents.get(device.get("agent_id"))
            device_rows.append({
                "id": device["id"],
                "name": device.get("name") or device.get("id"),
                "connection_status": device.get("connection_status"),
                "blocked": bool(device.get("blocked_by_job_id")),
                "archived_at": device.get("archived_at"),
                "disabled_at": device.get("disabled_at"),
                "dispatch_paused": bool(device.get("dispatch_paused")),
                "paused_reason": device.get("paused_reason") or "",
                "blocked_by_job_id": device.get("blocked_by_job_id"),
                "blocked_reason": device.get("blocked_reason") or "",
                "reconnect": _decode_reconnect_info(
                    device.get("reconnect_info")),
                "agent_upgrade_required": bool(
                    agent and not agent_compatibility_detail(agent)[
                        "compatible"]),
                "active_job": _stats_active_job(active_job, live),
                "stats": {
                    "executed": executed,
                    "valid": valid,
                    "success": success,
                    "success_rate": (success / valid) if valid else None,
                },
                "cells": cells,
            })
        self._send_json(200, {
            "day": day,
            "today": self.app.store.day_for(None),
            "timezone": self.app.store.day_timezone,
            "apps": apps,
            "devices": device_rows,
        })

    def _api_task_records(self, query):
        day = self._parse_day(query)
        device_id = (self._query_one(query, "device_id") or "").strip()
        app = (self._query_one(query, "app") or "").strip()
        task = (self._query_one(query, "task") or "").strip()
        if not device_id or not app or not task:
            raise ApiError(400, "bad_request",
                           "device_id、app、task 不能为空")
        self.app.store.get_device(device_id)
        records = self.app.store.list_task_records(
            day=day, device_id=device_id, app=app, task=task)
        jobs: dict[str, dict | None] = {}
        for record in records:
            job_id = record["job_id"]
            if job_id not in jobs:
                try:
                    jobs[job_id] = self.app.store.get_job(job_id)
                except ControlError:
                    jobs[job_id] = None
            record["evidence"] = _decode_evidence(record.get("evidence"))
            record["params"] = _extract_task_params(
                jobs[job_id], record["app"], record["task"],
                record.get("item_id") or "")
        self._send_json(200, {"day": day, "records": records})

    def _api_income(self, query):
        day = self._parse_day(query)
        store = self.app.store
        apps = []
        for app in build_catalog().get("apps", []):
            try:
                profile = get_app(app["key"])
            except UnknownAppError:
                continue
            rate = getattr(profile, "coins_per_yuan", None)
            if isinstance(rate, int) and not isinstance(rate, bool) and rate > 0:
                apps.append({
                    "key": app["key"], "label": app["label"],
                    "coins_per_yuan": rate,
                })
        snapshots = store.list_coin_snapshots(day=day)
        latest: dict[tuple, dict] = {}
        latest_dt = None
        latest_at = None
        for snap in snapshots:
            latest[(snap["device_id"], snap["app"])] = snap
            parsed = _parse_iso_dt(snap.get("captured_at"))
            if parsed is not None and (latest_dt is None or parsed > latest_dt):
                latest_dt = parsed
                latest_at = snap.get("captured_at")

        total = Decimal("0")
        by_app = {app["key"]: Decimal("0") for app in apps}
        devices = []
        for device in store.list_devices():
            device_apps = []
            for app in apps:
                snap = latest.get((device["id"], app["key"]))
                if snap is None:
                    device_apps.append({
                        "app": app["key"], "label": app["label"],
                        "coins": None, "amount_yuan": None,
                        "captured_at": None, "stale": False,
                    })
                    continue
                amount = Decimal(snap["amount_yuan"])
                total += amount
                by_app[app["key"]] = by_app.get(app["key"], Decimal("0")) + amount
                snap_dt = _parse_iso_dt(snap.get("captured_at"))
                stale = bool(
                    latest_dt is not None and snap_dt is not None
                    and latest_dt - snap_dt > timedelta(minutes=30))
                device_apps.append({
                    "app": app["key"], "label": app["label"],
                    "coins": snap["coins"],
                    "amount_yuan": snap["amount_yuan"],
                    "captured_at": snap["captured_at"],
                    "stale": stale,
                })
            devices.append({
                "id": device["id"],
                "name": device.get("name") or device.get("id"),
                "apps": device_apps,
            })
        self._send_json(200, {
            "day": day,
            "rates": {app["key"]: app["coins_per_yuan"] for app in apps},
            "apps": apps,
            "devices": devices,
            "summary": {
                "total_yuan": format(total.quantize(Decimal("0.0001")), "f"),
                "by_app": {key: format(value.quantize(Decimal("0.0001")), "f")
                           for key, value in by_app.items()},
                "latest_captured_at": latest_at,
            },
        })

    def _api_income_collect(self):
        session, _ = self._require_writer()
        body = self._json_body()
        device_ids = None
        if "device_ids" in body:
            device_ids = self._validate_devices(body.get("device_ids"))
        elif "device_id" in body:
            device_id = body.get("device_id")
            if not isinstance(device_id, str) or not device_id.strip():
                raise ApiError(400, "bad_request", "device_id 无效")
            device_ids = self._validate_devices([device_id])
        skipped: list[dict] = []
        jobs = enqueue_balance_jobs(
            self.app.store, device_ids, apps=None,
            created_by=session["username"], source="manual",
            skipped=skipped)
        names = _device_name_map(self.app.store)
        schedules = _schedule_name_map(self.app.store)
        self._send_json(200, {
            "jobs": [_job_summary(job, names.get(job["device_id"], ""),
                                  schedules) for job in jobs],
            "count": len(jobs),
            "skipped": skipped,
        })

    def _api_jobs(self, query):
        try:
            limit = max(1, min(1000, int(self._query_one(query, "limit",
                                                          "200"))))
        except ValueError:
            raise ApiError(400, "bad_request", "limit 必须是整数")
        statuses = self._query_one(query, "status")
        device_id = self._query_one(query, "device_id") or None
        before_created_at = self._query_one(query, "before_created_at") or None
        before_id = self._query_one(query, "before_id") or None
        if (before_created_at is None) != (before_id is None):
            raise ApiError(400, "bad_request",
                           "before_created_at 与 before_id 必须成对出现")
        jobs = self.app.store.list_jobs(
            device_id=device_id, status=statuses, limit=limit, order="desc",
            before_created_at=before_created_at, before_id=before_id)
        names = _device_name_map(self.app.store)
        schedules = _schedule_name_map(self.app.store)
        next_cursor = None
        if len(jobs) >= limit:
            last = jobs[-1]
            next_cursor = {"created_at": last["created_at"],
                           "id": last["id"]}
        summaries = []
        for job in jobs:
            live = None
            if job.get("status") == "running":
                live = self.app.store.latest_step_progress(job["id"])
            summaries.append(_job_summary(
                job, names.get(job["device_id"], ""), schedules, live))
        self._send_json(200, {
            "jobs": summaries,
            "next_cursor": next_cursor,
        })

    def _api_attachment_content(self, attachment_id: str):
        attachment = self.app.store.get_attachment(attachment_id)
        if self.app.attachment_store is None:
            raise ApiError(503, "attachment_store_unavailable",
                           "未配置附件存储")
        try:
            content = self.app.attachment_store.read_content(attachment)
        except ControlError as e:
            raise ApiError(404, "attachment_unavailable", str(e))
        name = attachment.get("file_name") or "attachment.bin"
        ascii_name = "".join(
            ch if ch.isalnum() or ch in "._-" else "_" for ch in name)[:100]
        if not ascii_name:
            ascii_name = "attachment.bin"
        disposition = (
            f"inline; filename=\"{ascii_name}\"; "
            f"filename*=UTF-8''{quote(name, safe='')}")
        self._send_bytes(
            200, content,
            attachment.get("content_type") or "application/octet-stream",
            headers=[("Content-Disposition", disposition)])

    def _api_job_attachments_zip(self, job_id: str):
        if self.app.attachment_store is None:
            raise ApiError(503, "attachment_store_unavailable",
                           "未配置附件存储")
        job = self.app.store.get_job(job_id)
        data, filename = _build_job_attachments_zip(self.app, job)
        if not data:
            raise ApiError(404, "no_attachments", "该作业没有失败附件")
        ascii_name = "".join(
            ch if (ch.isascii() and (ch.isalnum() or ch in "._-")) else "_"
            for ch in filename)[:120] or "attachments.zip"
        disposition = (
            f"attachment; filename=\"{ascii_name}\"; "
            f"filename*=UTF-8''{quote(filename, safe='')}")
        self._send_bytes(200, data, "application/zip",
                         headers=[("Content-Disposition", disposition)])

    def _api_attempt_log(self, attempt_id: str, query):
        attempt = self.app.store.get_attempt(attempt_id)
        if self.app.log_store is None:
            raise ApiError(503, "log_store_unavailable", "未配置日志存储")
        try:
            after = max(0, int(self._query_one(query, "after_seq", "0")))
        except ValueError:
            raise ApiError(400, "bad_request", "after_seq 必须是整数")
        meta = self.app.log_store.get_meta(
            attempt["agent_id"], attempt_id)
        entries = self.app.log_store.read_log(
            attempt["agent_id"], attempt_id)
        entries = [item for item in entries
                   if int(item.get("seq", 0)) > after]
        self._send_json(200, {
            "attempt_id": attempt_id,
            "attempt_status": attempt["status"],
            "acked_seq": meta.get("acked_seq", 0),
            "gaps": meta.get("gaps", []),
            "entries": entries,
        })

    def _api_events(self, query):
        try:
            after_id = max(0, int(self._query_one(query, "after_id", "0")))
            limit = max(1, min(500, int(self._query_one(query, "limit",
                                                       "100"))))
        except ValueError:
            raise ApiError(400, "bad_request", "分页参数必须是整数")
        events = self.app.store.list_events(
            job_id=self._query_one(query, "job_id") or None,
            device_id=self._query_one(query, "device_id") or None,
            after_id=after_id, limit=limit)
        self._send_json(200, {
            "events": events,
            "last_id": events[-1]["id"] if events else after_id,
        })

    def _api_stream(self, query):
        try:
            last = max(0, int(self._query_one(query, "after_event", "0")))
        except ValueError:
            raise ApiError(400, "bad_request", "after_event 必须是整数")
        job_id = self._query_one(query, "job_id") or None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        for key, value in _SECURITY_HEADERS:
            self.send_header(key, value)
        self.end_headers()
        try:
            while not self.app.stop_event.is_set():
                events = self.app.store.list_events(
                    job_id=job_id, after_id=last, limit=100)
                for event in events:
                    last = event["id"]
                    payload = json.dumps(event, ensure_ascii=False)
                    chunk = (f"id: {last}\nevent: update\ndata: {payload}\n\n")
                    self.wfile.write(chunk.encode("utf-8"))
                if events:
                    self.wfile.flush()
                else:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    self.app.stop_event.wait(0.5)
        except (BrokenPipeError, ConnectionError, OSError):
            return

    # ------------------------------------------------------------ POST
    def _route_post_api(self, path: str) -> None:
        if path == "/api/logout":
            self._api_logout()
            return
        if path == "/api/devices/register":
            self._api_device_register()
            return
        if path == "/api/devices/pair":
            self._api_device_pair()
            return
        if path.startswith("/api/devices/"):
            parts = [part for part in path[len("/api/devices/"):].split("/")
                     if part]
            if len(parts) == 2:
                device_id, action = parts
                if action == "address":
                    self._api_device_address(device_id)
                    return
                if action == "reconnect":
                    self._api_device_reconnect(device_id)
                    return
                if action == "control":
                    self._api_device_control(device_id)
                    return
                if action == "pause":
                    self._api_device_pause(device_id)
                    return
                if action == "name":
                    self._api_device_name(device_id)
                    return
                if action == "delete":
                    self._api_device_delete(device_id)
                    return
                if action == "restore":
                    self._api_device_restore(device_id)
                    return
                if action == "disable":
                    self._api_device_disable(device_id)
                    return
                if action == "enable":
                    self._api_device_enable(device_id)
                    return
        if path == "/api/templates":
            self._api_template_create()
            return
        if path == "/api/templates/import":
            self._api_template_import()
            return
        if path.startswith("/api/templates/"):
            parts = [part for part in path[len("/api/templates/"):].split("/")
                     if part]
            if len(parts) == 2:
                template_id, action = parts
                if action == "delete":
                    self._api_template_delete(template_id)
                    return
                if action == "copy":
                    self._api_template_copy(template_id)
                    return
            if len(parts) != 1:
                raise ApiError(404, "not_found", "接口不存在")
            self._api_template_update(parts[0])
            return
        if path == "/api/groups":
            self._api_group_create()
            return
        if path.startswith("/api/groups/"):
            parts = [part for part in path[len("/api/groups/"):].split("/")
                     if part]
            if len(parts) == 2:
                group_id, action = parts
                if action == "delete":
                    self._api_group_delete(group_id)
                    return
            if len(parts) != 1:
                raise ApiError(404, "not_found", "接口不存在")
            self._api_group_update(parts[0])
            return
        if path == "/api/schedules/preview":
            self._api_schedule_preview_post()
            return
        if path == "/api/schedules":
            self._api_schedule_create()
            return
        if path.startswith("/api/schedules/"):
            parts = [part for part in path[len("/api/schedules/"):].split("/")
                     if part]
            if len(parts) == 2:
                schedule_id, action = parts
                if action == "delete":
                    self._api_schedule_delete(schedule_id)
                    return
            if len(parts) != 1:
                raise ApiError(404, "not_found", "接口不存在")
            self._api_schedule_update(parts[0])
            return
        if path == "/api/users":
            self._api_user_create()
            return
        if path.startswith("/api/users/"):
            parts = [part for part in path[len("/api/users/"):].split("/")
                     if part]
            if len(parts) == 2:
                username, action = parts
                if action == "password":
                    self._api_user_password(username)
                    return
                if action == "kick":
                    self._api_user_kick(username)
                    return
        if path == "/api/system/backup":
            self._api_system_backup()
            return
        if path == "/api/income/collect":
            self._api_income_collect()
            return
        if path == "/api/jobs":
            self._api_submit_job()
            return
        if path.startswith("/api/jobs/"):
            parts = [part for part in path[len("/api/jobs/"):].split("/")
                     if part]
            if len(parts) == 2:
                job_id, action = parts
                if action == "cancel":
                    self._api_cancel_job(job_id)
                    return
                if action == "retry":
                    self._api_retry_job(job_id)
                    return
                if action == "resolve":
                    self._api_resolve_job(job_id)
                    return
        raise ApiError(404, "not_found", "接口不存在")

    # ------------------------------------------------------------ 模板/设备组/定时
    def _api_template_create(self):
        session, _ = self._require_writer()
        body = self._json_body()
        name = body.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ApiError(400, "bad_request", "模板名称不能为空")
        name = name.strip()
        snapshot = _build_template_snapshot(body, name)
        template = self.app.store.create_template(name, snapshot)
        self.app.store.record_event(
            "template_created", actor=session["username"],
            detail={"template_id": template["id"],
                    "revision": template["revision"]})
        self._send_json(201, {"template": template})

    def _api_template_update(self, template_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        existing = self.app.store.get_template(template_id)
        name = body.get("name", existing["name"])
        if not isinstance(name, str) or not name.strip():
            raise ApiError(400, "bad_request", "模板名称不能为空")
        name = name.strip()
        snapshot = None
        if any(key in body for key in _MANAGED_PLAN_BODY_KEYS):
            definition = existing.get("definition")
            base_plan = (definition.get("plan")
                         if isinstance(definition, dict) else None)
            merged = dict(body)
            if isinstance(base_plan, dict):
                for key in _MANAGED_PLAN_BODY_KEYS:
                    if key not in merged and key in base_plan:
                        merged[key] = base_plan[key]
            snapshot = _build_template_snapshot(merged, name, base_plan)
        template = self.app.store.update_template(
            template_id, name=name, definition=snapshot)
        self.app.store.record_event(
            "template_updated", actor=session["username"],
            detail={"template_id": template_id,
                    "revision": template["revision"]})
        self._send_json(200, {"template": template})

    def _api_template_delete(self, template_id: str):
        session, _ = self._require_writer()
        deleted = self.app.store.delete_template(
            template_id, actor=session["username"])
        self._send_json(200, {"ok": True, "template": deleted})

    def _api_template_copy(self, template_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        name = body.get("name")
        if name is not None and (not isinstance(name, str)
                                 or len(name.strip()) > 100):
            raise ApiError(400, "bad_request", "模板名称必须是 100 字以内字符串")
        template = self.app.store.copy_template(
            template_id, name=name, actor=session["username"])
        self._send_json(201, {"template": template})

    def _api_template_export(self, template_id: str, query):
        fmt = (self._query_one(query, "format", "toml") or "toml").strip().lower()
        if fmt not in ("toml", "json"):
            raise ApiError(400, "bad_request", "format 只能是 toml 或 json")
        template = self.app.store.get_template(template_id)
        definition = template.get("definition")
        plan = definition.get("plan") if isinstance(definition, dict) else None
        if not isinstance(plan, dict):
            raise ApiError(400, "bad_request", "模板定义无效")
        export_plan = dict(plan)
        export_plan["name"] = template["name"]
        try:
            if fmt == "json":
                content = json.dumps(export_plan, ensure_ascii=False,
                                     indent=2) + "\n"
                content_type = "application/json; charset=utf-8"
            else:
                content = dump_plan_toml(export_plan)
                content_type = "text/plain; charset=utf-8"
        except ValueError as e:
            raise ApiError(400, "bad_request", str(e))
        filename = f"{template['name']}.{fmt}"
        ascii_name = "".join(
            ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "_"
            for ch in filename)[:100]
        if not ascii_name:
            ascii_name = f"template.{fmt}"
        disposition = (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{quote(filename, safe='')}")
        self._send_bytes(200, content.encode("utf-8"), content_type,
                         headers=[("Content-Disposition", disposition)])

    def _api_template_import(self):
        session, _ = self._require_writer()
        body = self._json_body()
        content = body.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ApiError(400, "bad_request", "请提供配置文件内容")
        if len(content.encode("utf-8")) > 256 * 1024:
            raise ApiError(413, "payload_too_large",
                           "配置文件过大（最多 256 KiB）")
        fmt = body.get("format", "auto")
        if not isinstance(fmt, str):
            raise ApiError(400, "bad_request",
                           "format 只能是 toml、json 或 auto")
        filename = body.get("filename", "")
        if not isinstance(filename, str):
            filename = ""
        source = filename.strip() or "<import>"
        try:
            default_name, snapshot = plan_definition_from_text(
                content, fmt, source=source)
        except ControlError as e:
            raise ApiError(400, "invalid_params", str(e))
        raw_name = body.get("name")
        if raw_name is not None and (not isinstance(raw_name, str)
                                     or len(raw_name.strip()) > 100):
            raise ApiError(400, "bad_request",
                           "模板名称必须是 100 字以内字符串")
        name = (raw_name.strip()
                if isinstance(raw_name, str) and raw_name.strip()
                else (default_name.strip()[:100] or "导入模板"))
        plan = snapshot["plan"]
        # 既没有 name 也没有 state_key 的配置写入模板名，避免作业运行时
        # 落到默认状态键导致不同模板共用断点。
        if (not str(plan.get("state_key") or "").strip()
                and not str(plan.get("name") or "").strip()):
            plan["name"] = name
        dry_run = body.get("dry_run", False)
        if not isinstance(dry_run, bool):
            raise ApiError(400, "bad_request", "dry_run 必须是 true/false")
        if dry_run:
            self._send_json(200, {"preview": {"name": name, "plan": plan}})
            return
        overwrite = body.get("overwrite", False)
        if not isinstance(overwrite, bool):
            raise ApiError(400, "bad_request", "overwrite 必须是 true/false")
        if overwrite:
            template_id = body.get("template_id")
            if not isinstance(template_id, str) or not template_id.strip():
                raise ApiError(400, "bad_request", "覆盖导入需要 template_id")
            template_id = template_id.strip()
            self.app.store.get_template(template_id)
            for item in self.app.store.list_templates():
                if item["id"] != template_id and item["name"] == name:
                    raise ApiError(409, "template_exists",
                                   f"模板名称已存在: {name}")
            template = self.app.store.update_template(
                template_id, name=name, definition=snapshot)
            self.app.store.record_event(
                "template_imported", actor=session["username"],
                detail={"template_id": template["id"],
                        "revision": template["revision"],
                        "overwrite": True})
            self._send_json(200, {"template": template})
            return
        try:
            template = self.app.store.create_template(name, snapshot)
        except ControlError as e:
            raise ApiError(409, "template_exists", str(e))
        self.app.store.record_event(
            "template_imported", actor=session["username"],
            detail={"template_id": template["id"],
                    "revision": template["revision"]})
        self._send_json(201, {"template": template})

    def _validate_devices(self, device_ids) -> list[str]:
        if not isinstance(device_ids, list):
            raise ApiError(400, "bad_request", "device_ids 必须是数组")
        clean = []
        for item in device_ids:
            if not isinstance(item, str) or not item.strip():
                raise ApiError(400, "bad_request", "device_ids 包含无效值")
            self.app.store.get_device(item.strip())
            clean.append(item.strip())
        return list(dict.fromkeys(clean))

    def _api_group_create(self):
        session, _ = self._require_writer()
        body = self._json_body()
        name = body.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ApiError(400, "bad_request", "设备组名称不能为空")
        device_ids = self._validate_devices(body.get("device_ids", []))
        group = self.app.store.create_device_group(name.strip())
        if device_ids:
            group = self.app.store.update_device_group(
                group["id"], device_ids=device_ids)
        self.app.store.record_event(
            "group_created", actor=session["username"],
            detail={"group_id": group["id"]})
        self._send_json(201, {"group": group})

    def _api_group_update(self, group_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        name = body.get("name")
        if name is not None and (not isinstance(name, str)
                                 or not name.strip()):
            raise ApiError(400, "bad_request", "设备组名称不能为空")
        device_ids = None
        if "device_ids" in body:
            device_ids = self._validate_devices(body["device_ids"])
        group = self.app.store.update_device_group(
            group_id, name=(name.strip() if isinstance(name, str) else None),
            device_ids=device_ids)
        self.app.store.record_event(
            "group_updated", actor=session["username"],
            detail={"group_id": group_id})
        self._send_json(200, {"group": group})

    def _api_group_delete(self, group_id: str):
        session, _ = self._require_writer()
        deleted = self.app.store.delete_device_group(
            group_id, actor=session["username"])
        self._send_json(200, {"ok": True, "group": deleted})

    def _preview_count(self, query) -> int:
        try:
            return max(1, min(20, int(self._query_one(query, "count", "5"))))
        except ValueError:
            raise ApiError(400, "bad_request", "count 必须是整数")

    def _preview_response(self, cron, timezone_name, count, after=None):
        if not isinstance(cron, str) or not cron.strip():
            raise ApiError(400, "bad_request", "cron 不能为空")
        if not isinstance(timezone_name, str) or not timezone_name.strip():
            raise ApiError(400, "bad_request", "timezone 不能为空")
        try:
            times = preview_rule(cron.strip(), timezone_name.strip(),
                                 count, after)
        except ScheduleRuleError as e:
            raise ApiError(400, "invalid_schedule", str(e))
        return {"times": times}

    def _api_schedule_preview(self, query):
        cron = self._query_one(query, "cron")
        timezone_name = self._query_one(query, "timezone", "Asia/Shanghai")
        after = self._query_one(query, "after") or None
        self._send_json(200, self._preview_response(
            cron, timezone_name, self._preview_count(query), after))

    def _api_schedule_preview_post(self):
        self._require_writer()
        body = self._json_body()
        count = body.get("count", 5)
        if isinstance(count, bool) or not isinstance(count, int):
            raise ApiError(400, "bad_request", "count 必须是整数")
        cron = _cron_text_from_body(body)
        self._send_json(200, self._preview_response(
            cron, body.get("timezone", "Asia/Shanghai"),
            max(1, min(20, count)), body.get("after")))

    def _schedule_common_fields(self, body: dict, *, defaults: bool) -> dict:
        fields: dict = {}

        def take_text(name, default=None):
            if name not in body:
                if default is not None:
                    fields[name] = default
                return
            value = body[name]
            if not isinstance(value, str) or not value.strip():
                raise ApiError(400, "bad_request", f"{name} 必须是非空字符串")
            fields[name] = value.strip()

        take_text("name")
        if "crons" in body or "cron" in body:
            cron_text = _cron_text_from_body(body)
            try:
                entries = validate_cron_entries(cron_text)
            except ControlError as e:
                raise ApiError(400, "invalid_schedule", str(e))
            fields["cron"] = serialize_cron_entries(entries)
        if "timezone" in body or defaults:
            take_text("timezone", "Asia/Shanghai")
        take_text("target_type")
        if "target_id" in body:
            target_id = body.get("target_id")
            # 允许空目标：默认规则可先建为停用、由用户之后选择设备/设备组。
            if not isinstance(target_id, str):
                raise ApiError(400, "bad_request", "target_id 必须是字符串")
            fields["target_id"] = target_id.strip()
        if "target_type" in fields and fields["target_type"] not in (
                "device", "group"):
            raise ApiError(400, "bad_request",
                           "target_type 只能是 device 或 group")
        if "resume" in body or defaults:
            resume = body.get("resume", "continue")
            if resume not in ("continue", "fresh"):
                raise ApiError(400, "bad_request", "resume 参数无效")
            fields["resume"] = resume
        if "busy_policy" in body or defaults:
            policy = body.get("busy_policy", "skip")
            if policy not in ("skip", "queue"):
                raise ApiError(400, "bad_request",
                               "busy_policy 只能是 skip 或 queue")
            fields["busy_policy"] = policy
        if "misfire_policy" in body or defaults:
            policy = body.get("misfire_policy", "skip")
            if policy not in ("skip", "latest"):
                raise ApiError(400, "bad_request",
                               "misfire_policy 只能是 skip 或 latest")
            fields["misfire_policy"] = policy
        for name, default, minimum in (("grace_seconds", 300, 0),
                                       ("priority", 0, -1000000)):
            if name in body or defaults:
                value = body.get(name, default)
                if (isinstance(value, bool) or not isinstance(value, int)
                        or value < minimum):
                    raise ApiError(400, "bad_request",
                                   f"{name} 参数无效")
                fields[name] = value
        if "enabled" in body or defaults:
            value = body.get("enabled", True)
            if not isinstance(value, bool):
                raise ApiError(400, "bad_request", "enabled 必须是布尔值")
            fields["enabled"] = value
        if "template_id" in body:
            template_id = body.get("template_id")
            if not isinstance(template_id, str) or not template_id:
                raise ApiError(400, "bad_request", "template_id 无效")
            template = self.app.store.get_template(template_id)
            fields["plan_snapshot"] = template["definition"]
            fields["template_id"] = template_id
        return fields

    def _api_schedule_create(self):
        session, _ = self._require_writer()
        body = self._json_body()
        fields = self._schedule_common_fields(body, defaults=True)
        for required in ("name", "cron", "target_type", "target_id"):
            if required not in fields:
                raise ApiError(400, "bad_request", f"缺少 {required}")
        if "plan_snapshot" not in fields:
            raise ApiError(400, "bad_request", "请选择模板")
        try:
            schedule = create_rule(
                self.app.store, fields["name"], fields["cron"],
                fields["timezone"], fields["target_type"],
                fields["target_id"], fields["plan_snapshot"],
                resume=fields["resume"], busy_policy=fields["busy_policy"],
                misfire_policy=fields["misfire_policy"],
                grace_seconds=fields["grace_seconds"],
                priority=fields["priority"], enabled=fields["enabled"],
                template_id=fields.get("template_id"),
                created_by=session["username"])
        except ScheduleRuleError as e:
            raise ApiError(400, "invalid_schedule", str(e))
        self.app.store.record_event(
            "schedule_created", actor=session["username"],
            detail={"schedule_id": schedule["id"]})
        self._send_json(201, {"schedule": schedule})

    def _api_schedule_update(self, schedule_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        changes = self._schedule_common_fields(body, defaults=False)
        if "timezone" in changes:
            changes["timezone_name"] = changes.pop("timezone")
        if "template_id" in body and "plan_snapshot" in changes:
            pass
        try:
            schedule = update_rule(self.app.store, schedule_id, **changes)
        except ScheduleRuleError as e:
            raise ApiError(400, "invalid_schedule", str(e))
        self.app.store.record_event(
            "schedule_updated", actor=session["username"],
            detail={"schedule_id": schedule_id})
        self._send_json(200, {"schedule": schedule})

    def _api_schedule_delete(self, schedule_id: str):
        session, _ = self._require_writer()
        deleted = self.app.store.delete_schedule(
            schedule_id, actor=session["username"])
        self._send_json(200, {"ok": True, "schedule": deleted})

    def _api_user_create(self):
        self._require_writer()
        body = self._json_body()
        username = body.get("username")
        password = body.get("password")
        if not isinstance(username, str) or not username.strip():
            raise ApiError(400, "bad_request", "用户名不能为空")
        if not isinstance(password, str) or not password:
            raise ApiError(400, "bad_request", "密码不能为空")
        user = self.app.store.create_user(username.strip(), password)
        self._send_json(201, {"user": user})

    def _api_user_password(self, username: str):
        self._require_writer()
        body = self._json_body()
        password = body.get("password")
        if not isinstance(password, str) or not password:
            raise ApiError(400, "bad_request", "密码不能为空")
        user = self.app.store.set_user_password(username, password)
        self._send_json(200, {"ok": True, "user": user})

    def _api_user_kick(self, username: str):
        session, _ = self._require_writer()
        result = self.app.store.kick_user_sessions(
            username, actor=session["username"])
        self._send_json(200, {"ok": True, "result": result})

    def _api_submit_job(self):
        session, _ = self._require_writer()
        body = self._json_body()
        selector_count = sum(
            1 for name in ("device_id", "device_ids", "group_id")
            if name in body)
        if selector_count != 1:
            raise ApiError(400, "bad_request",
                           "device_id、device_ids、group_id 只能选择一个")
        targets: list[str] = []
        if "group_id" in body:
            group_id = body.get("group_id")
            if not isinstance(group_id, str) or not group_id.strip():
                raise ApiError(400, "bad_request", "group_id 无效")
            group = self.app.store.get_device_group(group_id.strip())
            targets = list(group["device_ids"])
            if not targets:
                raise ApiError(400, "bad_request", "设备组没有成员")
        elif "device_ids" in body:
            targets = self._validate_devices(body.get("device_ids"))
            if not targets:
                raise ApiError(400, "bad_request", "请选择至少一台设备")
        else:
            device_id = body.get("device_id")
            if not isinstance(device_id, str) or not device_id.strip():
                raise ApiError(400, "bad_request", "请选择设备")
            targets = [device_id.strip()]
        for device_id in targets:
            self.app.store.get_device(device_id)
        key = self.headers.get("Idempotency-Key")
        if not key:
            key = body.get("idempotency_key")
        if not isinstance(key, str) or not key.strip():
            raise ApiError(400, "idempotency_key_required",
                           "提交请求缺少 Idempotency-Key")
        key = key.strip()
        if len(key) > 200:
            raise ApiError(400, "bad_request", "Idempotency-Key 过长")
        resume = body.get("resume", "continue")
        if resume not in ("continue", "fresh"):
            raise ApiError(400, "bad_request", "resume 参数无效")
        priority = body.get("priority", 0)
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise ApiError(400, "bad_request", "priority 必须是整数")

        template_id = None
        plan_name = ""
        if "template_id" in body:
            if "tasks" in body or "plan" in body:
                raise ApiError(400, "bad_request",
                               "template_id 与 tasks/plan 只能二选一")
            template_id = body.get("template_id")
            if not isinstance(template_id, str) or not template_id:
                raise ApiError(400, "bad_request", "template_id 无效")
            template = self.app.store.get_template(template_id)
            snapshot = template["definition"]
            if not isinstance(snapshot, dict) or not (
                    "tasks" in snapshot or "plan" in snapshot):
                raise ApiError(400, "bad_request", "模板定义无效")
            source = "manual"
        elif "plan" in body:
            if "tasks" in body:
                raise ApiError(400, "bad_request",
                               "tasks 与 plan 只能二选一")
            raw_plan = body.get("plan")
            if not isinstance(raw_plan, dict):
                raise ApiError(400, "bad_request", "plan 必须是对象")
            if (not str(raw_plan.get("state_key") or "").strip()
                    and not str(raw_plan.get("name") or "").strip()):
                raise ApiError(400, "bad_request",
                               "计划必须提供 name 或 state_key")
            try:
                plan_from_dict(raw_plan, source="<manual>")
            except PlanError as e:
                raise ApiError(400, "invalid_params", str(e))
            snapshot = {"plan": raw_plan}
            plan_name = str(raw_plan.get("name") or "").strip()
            source = "manual"
        else:
            raw_tasks = body.get("tasks")
            if not isinstance(raw_tasks, list) or not raw_tasks:
                raise ApiError(400, "bad_request", "请选择至少一个任务")
            if resume == "fresh":
                raise ApiError(400, "bad_request",
                               "任务模式没有断点，不能选择 fresh")
            tasks = []
            apps = set()
            for index, item in enumerate(raw_tasks):
                if not isinstance(item, dict):
                    raise ApiError(400, "bad_request",
                                   f"tasks[{index}] 必须是对象")
                app_name = item.get("app")
                task_name = item.get("task")
                params = item.get("params", {})
                if not isinstance(app_name, str) or not app_name:
                    raise ApiError(400, "bad_request", "任务缺少应用")
                if not isinstance(task_name, str) or not task_name:
                    raise ApiError(400, "bad_request", "任务缺少任务键")
                if not isinstance(params, dict):
                    raise ApiError(400, "bad_request", "参数必须是对象")
                try:
                    profile = get_app(app_name)
                except UnknownAppError as e:
                    raise ApiError(400, "invalid_params", str(e))
                key_name = resolve_task_key(task_name, profile.tasks)
                if key_name is None:
                    raise ApiError(
                        400, "invalid_params",
                        f"应用 {profile.key} 未知任务 {task_name!r}")
                # 单任务作业只执行一次：随机表达式在提交时抽样一次并写入快照。
                resolved = {}
                for param_name, value in params.items():
                    if _is_plan_expression(value):
                        try:
                            value = resolve_value(value)
                        except PlanError as e:
                            raise ApiError(
                                400, "invalid_params",
                                f"tasks[{index}] 参数 {param_name} 错误: {e}")
                    resolved[param_name] = value
                clean_params = validate_task_params(
                    profile, key_name, resolved)
                apps.add(profile.key)
                tasks.append({"app": profile.key, "task": key_name,
                              "params": clean_params})
            if len(apps) != 1:
                raise ApiError(400, "bad_request",
                               "单任务作业只能使用一个应用")
            snapshot = {"tasks": tasks}
            source = "manual"

        title = ""
        if template_id is not None:
            title = self.app.store.get_template(template_id)["name"]
        elif plan_name:
            title = plan_name[:_JOB_TITLE_MAX]
        else:
            title = _job_title_from_snapshot(snapshot)
        jobs = []
        names = _device_name_map(self.app.store)
        schedules = _schedule_name_map(self.app.store)
        for device_id in targets:
            job_key = key if len(targets) == 1 else f"{key}:{device_id}"
            jobs.append(self.app.store.create_job(
                device_id, snapshot, template_id=template_id, resume=resume,
                idempotency_key=job_key, priority=priority, source=source,
                created_by=session["username"], title=title))
        self._send_json(201, {
            "job": (_job_detail(self.app.store, jobs[0],
                                self.app.attachment_store)
                    if len(jobs) == 1 else None),
            "jobs": [_job_summary(job, names.get(job["device_id"], ""),
                                  schedules)
                     for job in jobs],
        })

    def _cancel_store_call(self, job_id: str, actor: str) -> dict:
        if self.app.dispatcher is not None:
            return self.app.dispatcher.cancel_job(job_id, actor=actor)
        return self.app.store.cancel_job(job_id, actor=actor)

    def _api_cancel_job(self, job_id: str):
        session, _ = self._require_writer()
        job = self._cancel_store_call(job_id, session["username"])
        self._send_json(200, {"job": _job_summary(job)})

    def _api_retry_job(self, job_id: str):
        session, _ = self._require_writer()
        job = self.app.store.retry_job(job_id, actor=session["username"])
        self._send_json(200, {"job": _job_summary(job)})

    def _api_resolve_job(self, job_id: str):
        session, _ = self._require_writer()
        body = self._json_body()
        decision = body.get("decision")
        note = body.get("note", "")
        if decision not in ("complete", "requeue", "abandon"):
            raise ApiError(400, "bad_request", "decision 参数无效")
        if not isinstance(note, str):
            raise ApiError(400, "bad_request", "note 必须是字符串")
        job = self.app.store.resolve_unknown_job(
            job_id, decision, note=note[:1000], actor=session["username"])
        self._send_json(200, {"job": _job_summary(job)})
