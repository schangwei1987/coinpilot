# -*- coding: utf-8 -*-
"""控制面状态变化：设备占用、尝试租约、结果未知和定时触发去重。"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Mapping, Sequence

from .auth import generate_token, hash_token
from .db import apply_migrations, connect
from .web_auth import (csrf_matches, hash_password, new_csrf_token,
                       new_session_token, session_token_hash,
                       verify_password)

JOB_QUEUED = "queued"
JOB_LEASED = "leased"
JOB_RUNNING = "running"
JOB_SUCCEEDED = "succeeded"
JOB_FAILED = "failed"
JOB_CANCELLED = "cancelled"
JOB_UNKNOWN = "unknown"
ACTIVE_JOB_STATUSES = (JOB_LEASED, JOB_RUNNING, JOB_UNKNOWN)

ATTEMPT_OFFERED = "offered"
ATTEMPT_ACCEPTED = "accepted"
ATTEMPT_RUNNING = "running"
ATTEMPT_SUCCEEDED = "succeeded"
ATTEMPT_FAILED = "failed"
ATTEMPT_CANCELLED = "cancelled"
ATTEMPT_UNKNOWN = "unknown"
ATTEMPT_REJECTED = "rejected"
ATTEMPT_EXPIRED = "expired"
ACTIVE_ATTEMPT_STATUSES = (ATTEMPT_OFFERED, ATTEMPT_ACCEPTED,
                           ATTEMPT_RUNNING)
FINAL_ATTEMPT_STATUSES = (ATTEMPT_SUCCEEDED, ATTEMPT_FAILED,
                          ATTEMPT_CANCELLED, ATTEMPT_UNKNOWN)
FINISH_OUTCOMES = (ATTEMPT_SUCCEEDED, ATTEMPT_FAILED, ATTEMPT_CANCELLED,
                   ATTEMPT_UNKNOWN)
UNKNOWN_DECISIONS = ("complete", "requeue", "abandon")
# 内部任务：写入 task_records 供审计，但不出现在统计矩阵/任务记录查询中。
INTERNAL_TASK_KEYS = ("coin-balance",)
# 内置余额快照模板与默认定时规则（默认停用；规则不可删除，只能修改/停用）。
BALANCE_TEMPLATE_ID = "system-balance-snapshot"
BALANCE_SCHEDULE_ID = "system-balance-snapshot"
DEFAULT_COINS_PER_YUAN = {"kuaishou": 10000, "hema": 33000, "douyin": 10000}
FAILED_STEP_OUTCOMES = ("failed", "blocked", "interrupted", "unknown")


class ControlError(RuntimeError):
    """控制面状态操作失败。"""


class NotFoundError(ControlError):
    """对象不存在。"""


class InvalidTransition(ControlError):
    """当前状态不允许该操作。"""


class LeaseMismatch(ControlError):
    """执行尝试租约编号不匹配。"""


class IdempotencyConflict(ControlError):
    """相同幂等键对应的请求内容不同。"""


class ServerIdentityMismatch(ControlError):
    """代理已经绑定到另一个控制面实例。"""


def _as_dt(value=None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as e:
            raise ControlError(f"时间格式错误: {value!r}") from e
    else:
        raise ControlError(f"不支持的时间值: {value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _stamp(value=None) -> str:
    return _iso(_as_dt(value))


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    except (TypeError, ValueError) as e:
        raise ControlError(f"无法保存为 JSON: {e}") from e


def _loads(value):
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _decode_agent(row) -> dict[str, Any]:
    data = dict(row)
    data["capabilities"] = _loads(data.get("capabilities")) or {}
    return data


def _decode_template(row) -> dict[str, Any]:
    data = dict(row)
    data["definition"] = _loads(data["definition"])
    return data


def _decode_job(row) -> dict[str, Any]:
    data = dict(row)
    data["plan_snapshot"] = _loads(data["plan_snapshot"])
    data["result"] = _loads(data.get("result"))
    return data


def _decode_attempt(row) -> dict[str, Any]:
    data = dict(row)
    data["result"] = _loads(data.get("result"))
    return data


def _decode_schedule(row) -> dict[str, Any]:
    data = dict(row)
    data["plan_snapshot"] = _loads(data["plan_snapshot"])
    return data


def _decode_event(row) -> dict[str, Any]:
    data = dict(row)
    data["detail"] = _loads(data["detail"]) or {}
    return data


def _safe_json(value: Any) -> str:
    if not isinstance(value, (dict, list)):
        value = {}
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return "{}"


def _unwrap_job_result(result: Any):
    """兼容代理结果包装和裸 result.json，返回 (内层结果, events, 缺失标记)。"""
    if not isinstance(result, dict):
        return None, [], False
    if "result" in result and any(
            key in result for key in ("result_missing", "events", "exit_code")):
        inner = result.get("result")
        events = result.get("events")
        return (inner if isinstance(inner, dict) else None,
                events if isinstance(events, list) else [],
                bool(result.get("result_missing")))
    events = result.get("events")
    return result, (events if isinstance(events, list) else []), False


def _event_time_maps(events):
    started: dict[tuple, list[str]] = {}
    finished: dict[tuple, list[str]] = {}
    for event in events or []:
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind not in ("step_started", "step_finished"):
            continue
        stamp = event.get("ts")
        if not isinstance(stamp, str) or not stamp:
            continue
        key = (event.get("app") or "", event.get("task") or "",
               event.get("item_id") or "", event.get("round_no"))
        bucket = started if kind == "step_started" else finished
        bucket.setdefault(key, []).append(stamp)
    return started, finished


def _pop_event_time(mapping, key):
    values = mapping.get(key)
    if values:
        return values.pop(0)
    return None


def _event_step_states(events):
    """按 (app, task, item_id) 汇总 step_started / step_finished 事件。"""
    states: dict[tuple, dict[str, Any]] = {}
    for event in events or []:
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind not in ("step_started", "step_finished"):
            continue
        app = str(event.get("app") or "").strip()
        task = str(event.get("task") or "").strip()
        if not app or not task:
            continue
        item_id = str(event.get("item_id") or "")
        state = states.setdefault((app, task, item_id), {
            "started": False,
            "finished": False,
            "started_at": "",
            "finished_at": "",
            "fields": {},
        })
        stamp = event.get("ts")
        if kind == "step_started":
            state["started"] = True
            if isinstance(stamp, str) and stamp and not state["started_at"]:
                state["started_at"] = stamp
        else:
            state["finished"] = True
            state["fields"] = event
            if isinstance(stamp, str) and stamp:
                state["finished_at"] = stamp
    return states


def _plan_tasks(snapshot: Any) -> list[dict[str, Any]]:
    if not isinstance(snapshot, dict):
        return []
    plan = snapshot.get("plan")
    items = plan.get("tasks") if isinstance(plan, dict) else None
    if not isinstance(items, list):
        items = snapshot.get("tasks")
    if not isinstance(items, list):
        return []
    return [item for item in items
            if isinstance(item, dict) and item.get("app") and item.get("task")]


class ControlStore:
    """线程内串行、跨连接用事务隔离的 SQLite 控制面存储。"""

    def __init__(self, path: str | Path, *, migrate: bool = True,
                 timeout: float = 5.0,
                 day_timezone: str = "Asia/Shanghai",
                 day_reset_hour: int = 0):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._conn = connect(self.path, timeout=timeout)
        self.day_timezone = day_timezone or "Asia/Shanghai"
        try:
            self.day_reset_hour = max(0, min(23, int(day_reset_hour or 0)))
        except (TypeError, ValueError):
            self.day_reset_hour = 0
        if migrate:
            with self._lock:
                apply_migrations(self._conn)

    def day_for(self, value=None) -> str:
        """按配置时区和重置小时把时间归属到自然日 YYYY-MM-DD。"""
        dt = _as_dt(value)
        try:
            from .tz import get_timezone
            local = dt.astimezone(get_timezone(self.day_timezone))
        except Exception:
            local = dt
        day = local.date()
        if self.day_reset_hour and local.hour < self.day_reset_hour:
            day = day - timedelta(days=1)
        return day.isoformat()

    @staticmethod
    def _coins_per_yuan(app_key: str) -> int:
        try:
            from ..apps.registry import get_app
            rate = getattr(get_app(app_key), "coins_per_yuan", None)
            if isinstance(rate, int) and not isinstance(rate, bool) and rate > 0:
                return rate
        except Exception:
            pass
        rate = DEFAULT_COINS_PER_YUAN.get(app_key)
        return int(rate) if rate else 0

    @staticmethod
    def _task_label(app_key: str, task_key: str) -> str:
        try:
            from ..apps.registry import get_app
            from ..tasks.registry import resolve_task_key
            profile = get_app(app_key)
            key = resolve_task_key(task_key, profile.tasks) or task_key
            spec = profile.tasks.get(key)
            if spec is not None:
                return spec.label
        except Exception:
            pass
        return task_key

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def checkpoint(self) -> None:
        """把 WAL 内容合并回主数据库文件，便于独立运维命令的改动立即可见。"""
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.OperationalError:
                pass

    def list_migrations(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT version, name, applied_at FROM schema_migrations "
                "ORDER BY version").fetchall()
            return [dict(row) for row in rows]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    @contextmanager
    def _write(self):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def _event(self, conn, kind: str, ts: str, *, job_id=None,
               device_id=None, agent_id=None, actor: str = "",
               detail: Mapping[str, Any] | None = None) -> None:
        conn.execute(
            "INSERT INTO events(ts, kind, job_id, device_id, agent_id, "
            "actor, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ts, kind, job_id, device_id, agent_id, actor,
             _json(detail or {})))

    # ------------------------------------------------------------ Web 用户
    def create_user(self, username: str, password: str, *,
                    user_id: str | None = None, now=None) -> dict[str, Any]:
        name = str(username or "").strip()
        if not name:
            raise ControlError("用户名不能为空")
        try:
            password_hash = hash_password(password)
        except ValueError as e:
            raise ControlError(str(e)) from e
        identifier = user_id or uuid.uuid4().hex
        ts = _stamp(now)
        try:
            with self._write() as conn:
                conn.execute(
                    "INSERT INTO users(id, username, password_hash, "
                    "created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (identifier, name, password_hash, ts, ts))
                self._event(conn, "web_user_created", ts, actor=name)
        except sqlite3.IntegrityError as e:
            raise ControlError(f"用户名已存在: {name}") from e
        return {"id": identifier, "username": name, "created_at": ts}

    def user_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM users").fetchone()
            return int(row["n"])

    def list_users(self, *, now=None) -> list[dict[str, Any]]:
        ts = _stamp(now)
        with self._lock:
            rows = self._conn.execute(
                "SELECT u.id, u.username, u.created_at, u.updated_at, "
                "(SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id "
                " AND s.expires_at > ?) AS active_sessions "
                "FROM users u ORDER BY u.username, u.id", (ts,)).fetchall()
            return [dict(row) for row in rows]

    def kick_user_sessions(self, username: str, *, actor: str = "",
                           now=None) -> dict[str, Any]:
        """让指定用户的全部登录会话失效。"""
        name = str(username or "").strip()
        ts = _stamp(now)
        with self._write() as conn:
            row = conn.execute(
                "SELECT id, username FROM users WHERE username = ?",
                (name,)).fetchone()
            if row is None:
                raise NotFoundError(f"用户不存在: {name}")
            cursor = conn.execute(
                "DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            revoked = cursor.rowcount if cursor.rowcount is not None else 0
            self._event(conn, "web_user_sessions_revoked", ts, actor=actor,
                        detail={"username": row["username"],
                                "revoked": revoked})
            return {"id": row["id"], "username": row["username"],
                    "revoked": revoked}

    def set_user_password(self, username: str, password: str, *,
                          now=None) -> dict[str, Any]:
        """重置登录密码并让该用户的旧会话全部失效。"""
        name = str(username or "").strip()
        try:
            password_hash = hash_password(password)
        except ValueError as e:
            raise ControlError(str(e)) from e
        ts = _stamp(now)
        with self._write() as conn:
            row = conn.execute(
                "SELECT id, username FROM users WHERE username = ?",
                (name,)).fetchone()
            if row is None:
                raise NotFoundError(f"用户不存在: {name}")
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? "
                "WHERE id = ?", (password_hash, ts, row["id"]))
            conn.execute(
                "DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            self._event(conn, "web_user_password_reset", ts, actor=name)
        return {"id": row["id"], "username": row["username"],
                "updated_at": ts}

    def verify_user(self, username: str, password: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM users WHERE username = ?",
                (str(username or "").strip(),)).fetchone()
        if row is None:
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return {"id": row["id"], "username": row["username"]}

    def create_session(self, user_id: str, *, ttl_seconds: float = 43200,
                       now=None) -> dict[str, Any]:
        now_dt = _as_dt(now)
        ts = _iso(now_dt)
        expires = _iso(now_dt + timedelta(seconds=float(ttl_seconds)))
        token = new_session_token()
        csrf = new_csrf_token()
        with self._write() as conn:
            user = conn.execute(
                "SELECT id, username FROM users WHERE id = ?",
                (user_id,)).fetchone()
            if user is None:
                raise NotFoundError(f"用户不存在: {user_id}")
            conn.execute(
                "DELETE FROM sessions WHERE expires_at <= ?", (ts,))
            conn.execute(
                "INSERT INTO sessions(token_hash, user_id, csrf_token, "
                "created_at, expires_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_token_hash(token), user_id, csrf, ts, expires, ts))
        return {"token": token, "csrf_token": csrf,
                "user_id": user_id, "username": user["username"],
                "expires_at": expires}

    def get_session(self, token: str, *, now=None) -> dict[str, Any] | None:
        if not token:
            return None
        ts = _stamp(now)
        with self._lock:
            row = self._conn.execute(
                "SELECT s.*, u.username FROM sessions s "
                "JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = ?",
                (session_token_hash(token),)).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= ts:
            try:
                self.delete_session(token)
            except ControlError:
                pass
            return None
        return {"user_id": row["user_id"], "username": row["username"],
                "csrf_token": row["csrf_token"],
                "expires_at": row["expires_at"]}

    def session_csrf_valid(self, token: str, supplied: str, *,
                           now=None) -> bool:
        session = self.get_session(token, now=now)
        if session is None:
            return False
        return csrf_matches(session["csrf_token"], supplied)

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with self._write() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (session_token_hash(token),))

    def record_event(self, kind: str, *, actor: str = "",
                     job_id: str | None = None, device_id: str | None = None,
                     agent_id: str | None = None,
                     detail: Mapping[str, Any] | None = None,
                     now=None) -> None:
        ts = _stamp(now)
        with self._write() as conn:
            self._event(conn, kind, ts, job_id=job_id, device_id=device_id,
                        agent_id=agent_id, actor=actor, detail=detail)

    # ------------------------------------------------------------ 代理与设备
    def create_agent(self, name: str, *, agent_id: str | None = None,
                     token_hash: str = "", version: str = "",
                     protocol_version: int = 0,
                     capabilities: Mapping[str, Any] | None = None,
                     status: str = "offline",
                     now=None) -> dict[str, Any]:
        identifier = agent_id or uuid.uuid4().hex
        ts = _stamp(now)
        capabilities_json = _json(capabilities or {})
        with self._write() as conn:
            conn.execute(
                "INSERT INTO agents(id, name, token_hash, version, "
                "protocol_version, capabilities, status, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (identifier, name, token_hash, version, int(protocol_version),
                 capabilities_json, status, ts, ts))
            return _decode_agent(self._agent_row(conn, identifier))

    def get_agent(self, agent_id: str) -> dict[str, Any]:
        with self._lock:
            return _decode_agent(self._agent_row(self._conn, agent_id))

    def list_agents(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM agents ORDER BY name, id").fetchall()
            return [_decode_agent(row) for row in rows]

    def _agent_row(self, conn, agent_id: str):
        row = conn.execute(
            "SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"代理不存在: {agent_id}")
        return row

    def create_agent_with_token(self, name: str, *,
                                agent_id: str | None = None,
                                version: str = "",
                                protocol_version: int = 0,
                                capabilities: Mapping[str, Any] | None = None,
                                now=None) -> tuple[dict[str, Any], str]:
        """创建代理并返回只显示一次的明文令牌。"""
        token = generate_token()
        agent = self.create_agent(
            name, agent_id=agent_id, token_hash=hash_token(token),
            version=version, protocol_version=protocol_version,
            capabilities=capabilities, now=now)
        return agent, token

    def revoke_agent_token(self, agent_id: str, *, now=None
                           ) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            self._agent_row(conn, agent_id)
            conn.execute(
                "UPDATE agents SET token_revoked_at = ?, status = 'revoked', "
                "updated_at = ? WHERE id = ?", (ts, ts, agent_id))
            self._event(conn, "agent_token_revoked", ts, agent_id=agent_id)
            return _decode_agent(self._agent_row(conn, agent_id))

    def rotate_agent_token(self, agent_id: str, *, now=None
                           ) -> tuple[dict[str, Any], str]:
        """重新签发代理令牌并返回只显示一次的明文令牌。

        用于本机开发：代理令牌只保存摘要，明文无法找回，只能轮换。
        轮换同时清除撤销标记并恢复为离线，代理重连后重新上线。
        """
        token = generate_token()
        ts = _stamp(now)
        with self._write() as conn:
            self._agent_row(conn, agent_id)
            conn.execute(
                "UPDATE agents SET token_hash = ?, token_revoked_at = NULL, "
                "status = 'offline', updated_at = ? WHERE id = ?",
                (hash_token(token), ts, agent_id))
            self._event(conn, "agent_token_rotated", ts, agent_id=agent_id)
            return _decode_agent(self._agent_row(conn, agent_id)), token

    def get_or_create_server_id(self) -> str:
        with self._write() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'server_id'").fetchone()
            if row is not None:
                return row["value"]
            value = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('server_id', ?)",
                (value,))
            return value

    def bind_agent_server(self, agent_id: str, server_id: str, *,
                          now=None) -> dict[str, Any]:
        """首次绑定控制面标识；已经绑定到其他实例时拒绝。"""
        if not server_id:
            raise ControlError("server_id 不能为空")
        ts = _stamp(now)
        with self._write() as conn:
            row = self._agent_row(conn, agent_id)
            current = row["server_id"] or ""
            if current and current != server_id:
                raise ServerIdentityMismatch(
                    "代理已绑定到其他控制面实例")
            if not current:
                conn.execute(
                    "UPDATE agents SET server_id = ?, updated_at = ? "
                    "WHERE id = ?", (server_id, ts, agent_id))
            return _decode_agent(self._agent_row(conn, agent_id))

    def mark_agent_offline(self, agent_id: str, *, now=None
                           ) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            row = self._agent_row(conn, agent_id)
            status = "revoked" if row["token_revoked_at"] else "offline"
            conn.execute(
                "UPDATE agents SET status = ?, updated_at = ? WHERE id = ?",
                (status, ts, agent_id))
            return _decode_agent(self._agent_row(conn, agent_id))

    def update_agent_heartbeat(self, agent_id: str, *, version: str | None = None,
                               protocol_version: int | None = None,
                               capabilities: Mapping[str, Any] | None = None,
                               status: str = "online", now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            row = self._agent_row(conn, agent_id)
            conn.execute(
                "UPDATE agents SET version = ?, protocol_version = ?, "
                "capabilities = ?, status = ?, last_seen_at = ?, updated_at = ? "
                "WHERE id = ?",
                (row["version"] if version is None else version,
                 row["protocol_version"] if protocol_version is None
                 else int(protocol_version),
                 row["capabilities"] if capabilities is None
                 else _json(capabilities),
                 status, ts, ts, agent_id))
            return _decode_agent(self._agent_row(conn, agent_id))

    def add_device(self, device_id: str, agent_id: str, *, name: str = "",
                   transport: str = "wireless", address: str = "",
                   port: int | None = None, model: str = "",
                   android_version: str = "",
                   connection_status: str = "offline",
                   now=None) -> dict[str, Any]:
        if transport not in ("wireless", "usb"):
            raise ControlError("transport 只能是 wireless 或 usb")
        ts = _stamp(now)
        with self._write() as conn:
            self._agent_row(conn, agent_id)
            conn.execute(
                "INSERT INTO devices(id, agent_id, name, transport, address, "
                "port, model, android_version, connection_status, "
                "created_at, updated_at) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (device_id, agent_id, name, transport, address, port, model,
                 android_version, connection_status, ts, ts))
            return dict(self._device_row(conn, device_id))

    def _device_row(self, conn, device_id: str):
        row = conn.execute(
            "SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"设备不存在: {device_id}")
        return row

    def get_device(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._device_row(self._conn, device_id))

    def list_devices(self, *, include_archived: bool = False
                     ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM devices"
        if not include_archived:
            sql += " WHERE archived_at IS NULL"
        sql += " ORDER BY name, id"
        with self._lock:
            rows = self._conn.execute(sql).fetchall()
            return [dict(row) for row in rows]

    def archive_device(self, device_id: str, *, actor: str = "",
                       now=None) -> dict[str, Any]:
        """软删除设备：保留历史作业引用，停止派发并从设备列表隐藏。"""
        ts = _stamp(now)
        with self._write() as conn:
            device = self._device_row(conn, device_id)
            if device["archived_at"]:
                return dict(device)
            busy = conn.execute(
                "SELECT 1 FROM jobs WHERE device_id = ? AND status IN "
                "(?, ?, ?, ?) LIMIT 1",
                (device_id, JOB_QUEUED, JOB_LEASED, JOB_RUNNING,
                 JOB_UNKNOWN)).fetchone()
            if busy is not None:
                raise ControlError("设备还有未完成的作业，不能删除")
            conn.execute(
                "UPDATE devices SET archived_at = ?, updated_at = ? "
                "WHERE id = ?", (ts, ts, device_id))
            conn.execute(
                "DELETE FROM device_group_members WHERE device_id = ?",
                (device_id,))
            conn.execute(
                "DELETE FROM pending_devices WHERE agent_id = ? AND address = ?",
                (device["agent_id"], device["address"]))
            self._event(conn, "device_archived", ts, device_id=device_id,
                        agent_id=device["agent_id"], actor=actor,
                        detail={"name": device["name"]})
            return dict(self._device_row(conn, device_id))

    def restore_device(self, device_id: str, *, actor: str = "",
                       now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            device = self._device_row(conn, device_id)
            if not device["archived_at"]:
                return dict(device)
            conn.execute(
                "UPDATE devices SET archived_at = NULL, updated_at = ? "
                "WHERE id = ?", (ts, device_id))
            self._event(conn, "device_restored", ts, device_id=device_id,
                        agent_id=device["agent_id"], actor=actor,
                        detail={"name": device["name"]})
            return dict(self._device_row(conn, device_id))

    def set_device_name(self, device_id: str, name: str, *,
                        actor: str = "", now=None) -> dict[str, Any]:
        """人工修改设备显示名；空字符串表示清除，回落到代理上报的名字。"""
        if not isinstance(name, str):
            raise ControlError("设备名称必须是字符串")
        clean = name.strip()
        if len(clean) > 100:
            raise ControlError("设备名称不能超过 100 字")
        ts = _stamp(now)
        with self._write() as conn:
            row = self._device_row(conn, device_id)
            conn.execute(
                "UPDATE devices SET name = ?, updated_at = ? WHERE id = ?",
                (clean, ts, device_id))
            self._event(conn, "device_renamed", ts, device_id=device_id,
                        actor=actor,
                        detail={"old_name": row["name"], "new_name": clean})
            return dict(self._device_row(conn, device_id))

    def job_status_counts(self) -> dict[str, dict[str, int]]:
        """按设备聚合作业状态数量（供 /api/devices 计算活动/排队作业）。

        只统计活动、排队和结果未知三种状态，避免全表扫描。
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT device_id, status, COUNT(*) AS count FROM jobs "
                "WHERE status IN (?, ?, ?, ?) "
                "GROUP BY device_id, status",
                (JOB_QUEUED, JOB_LEASED, JOB_RUNNING, JOB_UNKNOWN)
            ).fetchall()
        counts: dict[str, dict[str, int]] = {}
        for row in rows:
            counts.setdefault(row["device_id"], {})[row["status"]] = int(
                row["count"])
        return counts

    def active_jobs_by_device(self) -> dict[str, dict[str, Any]]:
        """每台设备最近的一个活动作业（leased/running/unknown）。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs WHERE status IN (?, ?, ?) "
                "ORDER BY created_at DESC, id DESC",
                (JOB_LEASED, JOB_RUNNING, JOB_UNKNOWN)).fetchall()
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            job = _decode_job(row)
            result.setdefault(job["device_id"], job)
        return result

    def set_device_connection(self, device_id: str, status: str, *,
                              now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            self._device_row(conn, device_id)
            conn.execute(
                "UPDATE devices SET connection_status = ?, last_seen_at = ?, "
                "updated_at = ? WHERE id = ?", (status, ts, ts, device_id))
            self._event(conn, "device_connection", ts, device_id=device_id,
                        detail={"status": status})
            return dict(self._device_row(conn, device_id))

    def set_device_paused(self, device_id: str, paused: bool, *,
                          reason: str = "", actor: str = "",
                          now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            self._device_row(conn, device_id)
            conn.execute(
                "UPDATE devices SET dispatch_paused = ?, paused_reason = ?, "
                "updated_at = ? WHERE id = ?",
                (1 if paused else 0, reason or None, ts, device_id))
            self._event(conn, "device_paused" if paused else "device_resumed",
                        ts, device_id=device_id, actor=actor,
                        detail={"reason": reason})
            return dict(self._device_row(conn, device_id))

    def set_device_disabled(self, device_id: str, disabled: bool, *,
                            reason: str = "", actor: str = "",
                            now=None) -> dict[str, Any]:
        """人工下线 / 恢复上线。

        下线后不参与派发、定时触发与余额采集，并由代理停止重连；已有排队作业
        保留但不下发。运行中、已分配或结果未知的作业存在时不允许下线。
        """
        ts = _stamp(now)
        clean_reason = (reason or "").strip()[:200]
        with self._write() as conn:
            device = self._device_row(conn, device_id)
            if device["archived_at"]:
                raise ControlError("设备已删除，不能变更上线状态")
            if disabled:
                if device["disabled_at"]:
                    return dict(device)
                busy = conn.execute(
                    "SELECT 1 FROM jobs WHERE device_id = ? AND status IN "
                    "(?, ?, ?) LIMIT 1",
                    (device_id, JOB_LEASED, JOB_RUNNING,
                     JOB_UNKNOWN)).fetchone()
                if busy is not None:
                    raise ControlError("设备还有进行中或结果未知的作业，不能下线")
                reason_text = clean_reason or "人工下线"
                conn.execute(
                    "UPDATE devices SET disabled_at = ?, disabled_reason = ?, "
                    "connection_status = 'offline', reconnect_info = '{}', "
                    "updated_at = ? WHERE id = ?",
                    (ts, reason_text, ts, device_id))
                self._event(conn, "device_disabled", ts, device_id=device_id,
                            agent_id=device["agent_id"], actor=actor,
                            detail={"name": device["name"],
                                    "reason": reason_text})
            else:
                if not device["disabled_at"]:
                    return dict(device)
                conn.execute(
                    "UPDATE devices SET disabled_at = NULL, "
                    "disabled_reason = NULL, updated_at = ? WHERE id = ?",
                    (ts, device_id))
                self._event(conn, "device_enabled", ts, device_id=device_id,
                            agent_id=device["agent_id"], actor=actor,
                            detail={"name": device["name"]})
            return dict(self._device_row(conn, device_id))

    def apply_inventory(self, agent_id: str, entries: list[dict[str, Any]],
                        *, now=None) -> list[dict[str, Any]]:
        """应用代理上报的设备清单，返回逐项处理结果。"""
        if not isinstance(entries, list):
            raise ControlError("设备清单必须是数组")
        ts = _stamp(now)
        results: list[dict[str, Any]] = []
        with self._write() as conn:
            self._agent_row(conn, agent_id)
            for index, entry in enumerate(entries):
                try:
                    if not isinstance(entry, dict):
                        raise ControlError("清单项必须是对象")
                    result = self._apply_inventory_entry(
                        conn, agent_id, entry, ts)
                except ControlError as e:
                    result = {"outcome": "invalid", "message": str(e)}
                result["index"] = index
                results.append(result)
        return results

    @staticmethod
    def _entry_text(entry: Mapping[str, Any], key: str,
                    default: str = "") -> str:
        value = entry.get(key, default)
        if value is None:
            return default
        if not isinstance(value, str):
            raise ControlError(f"{key} 必须是字符串")
        return value.strip()

    @staticmethod
    def _entry_reconnect(entry: Mapping[str, Any]) -> dict[str, Any]:
        value = entry.get("reconnect")
        if not isinstance(value, Mapping):
            return {}
        result: dict[str, Any] = {}
        state = value.get("state")
        if isinstance(state, str):
            result["state"] = state[:32]
        result["active"] = bool(value.get("active"))
        attempt = value.get("attempt")
        if isinstance(attempt, int) and not isinstance(attempt, bool):
            result["attempt"] = max(0, attempt)
        next_retry = value.get("next_retry_at")
        if isinstance(next_retry, (int, float)) and not isinstance(
                next_retry, bool):
            result["next_retry_at"] = float(next_retry)
        last_error = value.get("last_error")
        if isinstance(last_error, str) and last_error.strip():
            result["last_error"] = last_error.strip()[:300]
        return result

    def _apply_inventory_entry(self, conn, agent_id: str,
                               entry: Mapping[str, Any], ts: str
                               ) -> dict[str, Any]:
        kind = entry.get("kind", "device")
        address = self._entry_text(entry, "address")
        if not address:
            raise ControlError("address 不能为空")
        if kind == "pending":
            transport = self._entry_text(
                entry, "transport",
                "wireless" if ":" in address else "usb")
            if transport not in ("wireless", "usb"):
                raise ControlError("transport 只能是 wireless 或 usb")
            status = self._entry_text(entry, "connection_status", "unknown")
            error = self._entry_text(entry, "error")
            reconnect = self._entry_reconnect(entry)
            reconnect_json = _json(reconnect)
            existing = conn.execute(
                "SELECT * FROM devices WHERE agent_id = ? AND address = ?",
                (agent_id, address)).fetchone()
            if existing is not None:
                new_status = (existing["connection_status"]
                              if existing["connection_status"]
                              == "identity_conflict" else status)
                conn.execute(
                    "UPDATE devices SET connection_status = ?, "
                    "reconnect_info = ?, last_seen_at = ?, updated_at = ? "
                    "WHERE id = ?",
                    (new_status, reconnect_json, ts, ts, existing["id"]))
                return {"outcome": "pending", "pending": False,
                        "device_id": existing["id"], "status": new_status}
            name = self._entry_text(entry, "name")
            pending = conn.execute(
                "SELECT * FROM pending_devices WHERE agent_id = ? AND address = ?",
                (agent_id, address)).fetchone()
            if pending is None:
                conn.execute(
                    "INSERT INTO pending_devices(agent_id, address, name, "
                    "transport, connection_status, error, reconnect_info, "
                    "first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (agent_id, address, name, transport, status, error,
                     reconnect_json, ts, ts))
            else:
                conn.execute(
                    "UPDATE pending_devices SET name = ?, transport = ?, "
                    "connection_status = ?, error = ?, reconnect_info = ?, "
                    "last_seen_at = ? WHERE agent_id = ? AND address = ?",
                    (pending["name"] or name, transport, status, error,
                     reconnect_json, ts, agent_id, address))
            return {"outcome": "pending", "pending": True,
                    "address": address, "status": status}
        if kind != "device":
            raise ControlError("kind 只能是 device 或 pending")

        identity = self._entry_text(entry, "identity")
        if not identity:
            raise ControlError("confirmed 设备缺少稳定身份")
        transport = self._entry_text(
            entry, "transport", "wireless" if ":" in address else "usb")
        if transport not in ("wireless", "usb"):
            raise ControlError("transport 只能是 wireless 或 usb")
        status = self._entry_text(entry, "connection_status", "online")
        if status not in ("online", "offline", "unreachable", "unauthorized",
                          "identity_conflict", "unknown"):
            raise ControlError(f"connection_status 非法: {status}")
        model = self._entry_text(entry, "model")
        android_version = self._entry_text(entry, "android_version")
        reported_name = self._entry_text(entry, "name")

        device = conn.execute(
            "SELECT * FROM devices WHERE id = ?", (identity,)).fetchone()
        if device is not None and device["disabled_at"]:
            return {"outcome": "ignored", "device_id": identity,
                    "address": address, "reason": "device_disabled"}
        other = conn.execute(
            "SELECT * FROM devices WHERE address = ? AND id <> ? "
            "AND address <> '' LIMIT 1", (address, identity)).fetchone()

        if device is not None and device["agent_id"] != agent_id:
            self._event(conn, "device_ownership_conflict", ts,
                        device_id=identity, agent_id=agent_id,
                        detail={"address": address})
            return {"outcome": "ownership_conflict",
                    "device_id": identity,
                    "message": "设备身份已属于另一个代理"}

        if other is not None:
            if other["agent_id"] == agent_id:
                conn.execute(
                    "UPDATE devices SET connection_status = 'identity_conflict', "
                    "updated_at = ? WHERE id = ?", (ts, other["id"]))
            if device is not None:
                conn.execute(
                    "UPDATE devices SET connection_status = 'identity_conflict', "
                    "updated_at = ? WHERE id = ?", (ts, identity))
            self._event(
                conn, "device_identity_conflict", ts,
                device_id=other["id"] if other["agent_id"] == agent_id
                else identity,
                agent_id=agent_id,
                detail={"address": address,
                        "expected_identity": other["id"],
                        "actual_identity": identity})
            return {"outcome": "address_conflict",
                    "device_id": identity,
                    "conflict_device_id": other["id"],
                    "expected_identity": other["id"],
                    "actual_identity": identity,
                    "message": "地址上的设备身份与登记不一致"}

        port = None
        _, sep, tail = address.rpartition(":")
        if sep and tail.isdigit():
            port = int(tail)
        conn.execute(
            "DELETE FROM pending_devices WHERE agent_id = ? AND address = ?",
            (agent_id, address))
        if device is None:
            conn.execute(
                "INSERT INTO devices(id, agent_id, name, transport, address, "
                "port, model, android_version, connection_status, "
                "reconnect_info, last_seen_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?, ?)",
                (identity, agent_id, reported_name, transport, address, port,
                 model, android_version, status, ts, ts, ts))
            self._event(conn, "device_registered", ts, device_id=identity,
                        agent_id=agent_id, detail={"address": address})
            return {"outcome": "accepted", "device_id": identity,
                    "new_device": True, "address": address}
        old_address = device["address"]
        name = device["name"] or reported_name
        conn.execute(
            "UPDATE devices SET name = ?, transport = ?, address = ?, port = ?, "
            "model = ?, android_version = ?, connection_status = ?, "
            "reconnect_info = '{}', last_seen_at = ?, updated_at = ? "
            "WHERE id = ?",
            (name, transport, address, port,
             model or device["model"], android_version or device["android_version"],
             status, ts, ts, identity))
        if old_address and old_address != address:
            conn.execute(
                "DELETE FROM pending_devices WHERE agent_id = ? AND address = ?",
                (agent_id, old_address))
            self._event(conn, "device_address_changed", ts, device_id=identity,
                        agent_id=agent_id,
                        detail={"old_address": old_address,
                                "new_address": address})
            return {"outcome": "address_changed", "device_id": identity,
                    "address": address}
        return {"outcome": "accepted", "device_id": identity,
                "address": address}

    def list_pending_devices(self, *, agent_id: str | None = None
                             ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM pending_devices"
        params: list[Any] = []
        if agent_id is not None:
            sql += " WHERE agent_id = ?"
            params.append(agent_id)
        sql += " ORDER BY agent_id, address"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    def create_device_group(self, name: str, *,
                            group_id: str | None = None,
                            now=None) -> dict[str, Any]:
        identifier = group_id or uuid.uuid4().hex
        ts = _stamp(now)
        try:
            with self._write() as conn:
                conn.execute(
                    "INSERT INTO device_groups(id, name, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?)", (identifier, name, ts, ts))
                row = conn.execute(
                    "SELECT * FROM device_groups WHERE id = ?",
                    (identifier,)).fetchone()
                return dict(row)
        except sqlite3.IntegrityError as e:
            raise ControlError(f"设备组名称已存在: {name}") from e

    def set_group_members(self, group_id: str, device_ids: list[str], *,
                          now=None) -> list[str]:
        ts = _stamp(now)
        with self._write() as conn:
            group = conn.execute(
                "SELECT 1 FROM device_groups WHERE id = ?",
                (group_id,)).fetchone()
            if group is None:
                raise NotFoundError(f"设备组不存在: {group_id}")
            conn.execute(
                "DELETE FROM device_group_members WHERE group_id = ?",
                (group_id,))
            for device_id in dict.fromkeys(device_ids):
                self._device_row(conn, device_id)
                conn.execute(
                    "INSERT INTO device_group_members(group_id, device_id, "
                    "added_at) VALUES (?, ?, ?)",
                    (group_id, device_id, ts))
            conn.execute(
                "UPDATE device_groups SET updated_at = ? WHERE id = ?",
                (ts, group_id))
            rows = conn.execute(
                "SELECT device_id FROM device_group_members WHERE group_id = ? "
                "ORDER BY device_id", (group_id,)).fetchall()
            return [row["device_id"] for row in rows]

    def list_group_devices(self, group_id: str) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT m.device_id FROM device_group_members m "
                "JOIN devices d ON d.id = m.device_id "
                "WHERE m.group_id = ? AND d.archived_at IS NULL "
                "ORDER BY m.device_id", (group_id,)).fetchall()
            return [row["device_id"] for row in rows]

    def get_device_group(self, group_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM device_groups WHERE id = ?",
                (group_id,)).fetchone()
            if row is None:
                raise NotFoundError(f"设备组不存在: {group_id}")
            data = dict(row)
            data["device_ids"] = self.list_group_devices(group_id)
            return data

    def list_device_groups(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM device_groups ORDER BY name, id").fetchall()
            groups = []
            for row in rows:
                data = dict(row)
                data["device_ids"] = self.list_group_devices(row["id"])
                groups.append(data)
            return groups

    def update_device_group(self, group_id: str, *, name: str | None = None,
                            device_ids: list[str] | None = None,
                            now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            group = conn.execute(
                "SELECT * FROM device_groups WHERE id = ?",
                (group_id,)).fetchone()
            if group is None:
                raise NotFoundError(f"设备组不存在: {group_id}")
            if name is not None:
                if not str(name).strip():
                    raise ControlError("设备组名称不能为空")
                conn.execute(
                    "UPDATE device_groups SET name = ?, updated_at = ? "
                    "WHERE id = ?", (str(name).strip(), ts, group_id))
            if device_ids is not None:
                conn.execute(
                    "DELETE FROM device_group_members WHERE group_id = ?",
                    (group_id,))
                for device_id in dict.fromkeys(device_ids):
                    self._device_row(conn, device_id)
                    conn.execute(
                        "INSERT INTO device_group_members(group_id, device_id, "
                        "added_at) VALUES (?, ?, ?)",
                        (group_id, device_id, ts))
            conn.execute(
                "UPDATE device_groups SET updated_at = ? WHERE id = ?",
                (ts, group_id))
        return self.get_device_group(group_id)

    def delete_device_group(self, group_id: str, *, actor: str = "",
                            now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            group = conn.execute(
                "SELECT * FROM device_groups WHERE id = ?",
                (group_id,)).fetchone()
            if group is None:
                raise NotFoundError(f"设备组不存在: {group_id}")
            refs = conn.execute(
                "SELECT COUNT(*) AS n FROM schedules WHERE target_type = 'group' "
                "AND target_id = ? AND deleted_at IS NULL",
                (group_id,)).fetchone()["n"]
            if refs:
                raise ControlError(
                    f"设备组被 {refs} 条定时规则使用，请先删除或修改这些规则")
            conn.execute("DELETE FROM device_groups WHERE id = ?", (group_id,))
            self._event(conn, "group_deleted", ts, actor=actor,
                        detail={"group_id": group_id, "name": group["name"]})
        return {"id": group_id, "name": group["name"]}

    # ------------------------------------------------------------ 作业模板
    def create_template(self, name: str, definition: Mapping[str, Any], *,
                        template_id: str | None = None,
                        now=None) -> dict[str, Any]:
        identifier = template_id or uuid.uuid4().hex
        ts = _stamp(now)
        definition_json = _json(definition)
        try:
            with self._write() as conn:
                conn.execute(
                    "INSERT INTO job_templates(id, name, definition, revision, "
                    "created_at, updated_at) VALUES (?, ?, ?, 1, ?, ?)",
                    (identifier, name, definition_json, ts, ts))
                return _decode_template(self._template_row(conn, identifier))
        except sqlite3.IntegrityError as e:
            raise ControlError(f"模板名称已存在: {name}") from e

    def _template_row(self, conn, template_id: str):
        row = conn.execute(
            "SELECT * FROM job_templates WHERE id = ?",
            (template_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"作业模板不存在: {template_id}")
        return row

    def get_template(self, template_id: str) -> dict[str, Any]:
        with self._lock:
            return _decode_template(self._template_row(self._conn, template_id))

    def list_templates(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM job_templates ORDER BY name, id").fetchall()
            return [_decode_template(row) for row in rows]

    def update_template(self, template_id: str, *, name: str | None = None,
                        definition: Mapping[str, Any] | None = None,
                        now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            row = self._template_row(conn, template_id)
            new_definition = (row["definition"] if definition is None
                              else _json(definition))
            revision = row["revision"]
            if new_definition != row["definition"]:
                revision += 1
            conn.execute(
                "UPDATE job_templates SET name = ?, definition = ?, "
                "revision = ?, updated_at = ? WHERE id = ?",
                (row["name"] if name is None else name, new_definition,
                 revision, ts, template_id))
            return _decode_template(self._template_row(conn, template_id))

    def delete_template(self, template_id: str, *, actor: str = "",
                        now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            row = self._template_row(conn, template_id)
            refs = conn.execute(
                "SELECT COUNT(*) AS n FROM schedules WHERE template_id = ? "
                "AND deleted_at IS NULL", (template_id,)).fetchone()["n"]
            if refs:
                raise ControlError(
                    f"模板被 {refs} 条定时规则使用，请先删除或修改这些规则")
            # 历史作业保留 plan_snapshot/title，只解除模板外键引用。
            conn.execute(
                "UPDATE jobs SET template_id = NULL WHERE template_id = ?",
                (template_id,))
            conn.execute(
                "DELETE FROM job_templates WHERE id = ?", (template_id,))
            self._event(conn, "template_deleted", ts, actor=actor,
                        detail={"template_id": template_id,
                                "name": row["name"]})
        return {"id": template_id, "name": row["name"]}

    def copy_template(self, template_id: str, *, name: str | None = None,
                      actor: str = "", now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            row = self._template_row(conn, template_id)
            base = (str(name).strip() if name and str(name).strip()
                    else f"{row['name']} 副本")
            candidate = base[:100]
            suffix = 2
            while conn.execute(
                    "SELECT 1 FROM job_templates WHERE name = ?",
                    (candidate,)).fetchone() is not None:
                tail = f" {suffix}"
                candidate = base[:100 - len(tail)] + tail
                suffix += 1
            identifier = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO job_templates(id, name, definition, revision, "
                "created_at, updated_at) VALUES (?, ?, ?, 1, ?, ?)",
                (identifier, candidate, row["definition"], ts, ts))
            self._event(conn, "template_copied", ts, actor=actor,
                        detail={"source_template_id": template_id,
                                "template_id": identifier,
                                "name": candidate})
            return _decode_template(self._template_row(conn, identifier))

    # ------------------------------------------------------------ 作业
    def _insert_job(self, conn, *, device_id: str, snapshot_json: str,
                    resume: str, catalog_version: str, source: str,
                    schedule_id: str | None, scheduled_for: str | None,
                    parent_job_id: str | None, idempotency_key: str | None,
                    priority: int, created_by: str, template_id: str | None,
                    ts: str, title: str = "", job_id: str | None = None,
                    event_kind: str = "job_created") -> str:
        identifier = job_id or uuid.uuid4().hex
        conn.execute(
            "INSERT INTO jobs(id, device_id, template_id, plan_snapshot, "
            "resume, catalog_version, source, schedule_id, scheduled_for, "
            "parent_job_id, idempotency_key, priority, status, created_by, "
            "created_at, updated_at, title) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (identifier, device_id, template_id, snapshot_json, resume,
             catalog_version, source, schedule_id, scheduled_for,
             parent_job_id, idempotency_key, int(priority), JOB_QUEUED,
             created_by, ts, ts, title))
        self._event(conn, event_kind, ts, job_id=identifier,
                    device_id=device_id, actor=created_by,
                    detail={"source": source, "schedule_id": schedule_id})
        return identifier

    def create_job(self, device_id: str, plan_snapshot: Mapping[str, Any], *,
                   job_id: str | None = None, template_id: str | None = None,
                   resume: str = "continue", catalog_version: str = "",
                   source: str = "manual", schedule_id: str | None = None,
                   scheduled_for: str | None = None,
                   parent_job_id: str | None = None,
                   idempotency_key: str | None = None, priority: int = 0,
                   created_by: str = "", title: str = "",
                   now=None) -> dict[str, Any]:
        if resume not in ("continue", "fresh"):
            raise ControlError("resume 只能是 continue 或 fresh")
        if source not in ("manual", "schedule", "retry"):
            raise ControlError("source 只能是 manual / schedule / retry")
        snapshot_json = _json(plan_snapshot)
        if idempotency_key == "":
            idempotency_key = None
        ts = _stamp(now)
        with self._write() as conn:
            device = self._device_row(conn, device_id)
            if idempotency_key is not None:
                existing = conn.execute(
                    "SELECT * FROM jobs WHERE idempotency_key = ?",
                    (idempotency_key,)).fetchone()
                if existing is not None:
                    job = _decode_job(existing)
                    if (job["device_id"] != device_id
                            or job["resume"] != resume
                            or _json(job["plan_snapshot"]) != snapshot_json):
                        raise IdempotencyConflict(
                            f"幂等键 {idempotency_key} 对应了不同的作业请求")
                    return job
            if device["disabled_at"]:
                raise ControlError("设备已下线，不能提交作业")
            identifier = self._insert_job(
                conn, device_id=device_id, snapshot_json=snapshot_json,
                resume=resume, catalog_version=catalog_version, source=source,
                schedule_id=schedule_id, scheduled_for=scheduled_for,
                parent_job_id=parent_job_id,
                idempotency_key=idempotency_key, priority=priority,
                created_by=created_by, template_id=template_id, ts=ts,
                title=title, job_id=job_id)
            return self._job_row(conn, identifier)

    def _job_row(self, conn, job_id: str) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"作业不存在: {job_id}")
        return _decode_job(row)

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            return self._job_row(self._conn, job_id)

    def list_jobs(self, *, device_id: str | None = None,
                  status: str | Sequence[str] | None = None,
                  limit: int = 100, order: str = "asc",
                  before_created_at: str | None = None,
                  before_id: str | None = None
                  ) -> list[dict[str, Any]]:
        """列出作业。

        ``order`` 默认保持旧行为（按创建时间升序，测试与内部调用依赖）；
        运行列表使用 ``order="desc"`` 取最新作业。``status`` 支持逗号分隔
        字符串或状态序列，过滤下推到 SQL，避免先 LIMIT 再过滤。
        ``before_created_at`` + ``before_id`` 是降序 keyset 游标，用于
        「加载更多」。
        """
        if order not in ("asc", "desc"):
            raise ControlError("order 只能是 asc 或 desc")
        sql = "SELECT * FROM jobs"
        clauses = []
        params: list[Any] = []
        if device_id is not None:
            clauses.append("device_id = ?")
            params.append(device_id)
        statuses: list[str] = []
        if isinstance(status, str):
            statuses = [item.strip() for item in status.split(",")
                        if item.strip()]
        elif status is not None:
            statuses = [str(item) for item in status]
        if statuses:
            clauses.append(
                "status IN (" + ",".join("?" for _ in statuses) + ")")
            params.extend(statuses)
        if before_created_at is not None and before_id is not None:
            comparator = "<" if order == "desc" else ">"
            clauses.append(f"(created_at, id) {comparator} (?, ?)")
            params.extend([before_created_at, before_id])
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        direction = "DESC" if order == "desc" else "ASC"
        sql += f" ORDER BY created_at {direction}, id {direction} LIMIT ?"
        params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [_decode_job(row) for row in rows]

    # ------------------------------------------------------------ 任务状态与收益快照
    def _insert_task_record(self, conn, *, device_id: str, app: str,
                            task: str, task_name: str, job_id: str,
                            attempt_id: str, item_id: str,
                            round_no: int | None, outcome: str,
                            entered: bool, may_have_side_effects: bool,
                            reason: str, error: str, evidence: Any,
                            recoveries: int, source: str,
                            started_at: str, finished_at: str,
                            ts: str, reason_code: str = "") -> None:
        conn.execute(
            "INSERT OR IGNORE INTO task_records("
            "device_id, app, task, task_name, job_id, attempt_id, item_id, "
            "round_no, outcome, entered, may_have_side_effects, reason, "
            "reason_code, error, evidence, recoveries, source, started_at, "
            "finished_at, day, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (device_id, app, task, task_name or task, job_id, attempt_id,
             item_id or "", round_no, outcome,
             1 if entered else 0, 1 if may_have_side_effects else 0,
             reason or "", reason_code or "", error or "", _safe_json(evidence),
             int(recoveries or 0), source or "manual",
             started_at, finished_at, self.day_for(started_at), ts))

    def _record_coin_snapshot(self, conn, *, device_id: str, app: str,
                              evidence: Any, captured_at: str,
                              job_id: str, attempt_id: str, source: str,
                              ts: str) -> None:
        if not isinstance(evidence, dict):
            return
        if attempt_id and job_id and captured_at:
            existing = conn.execute(
                "SELECT 1 FROM coin_snapshots WHERE attempt_id = ? "
                "AND app = ? AND job_id = ? AND captured_at = ? LIMIT 1",
                (attempt_id, app, job_id, captured_at)).fetchone()
            if existing is not None:
                return
        rate = self._coins_per_yuan(app)
        if not rate:
            return
        raw = evidence.get("coins")
        raw_yuan = evidence.get("yuan")
        coins = None
        amount = None
        if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
            coins = raw
            amount = (Decimal(coins) / Decimal(rate)).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP)
        elif isinstance(raw, str):
            text = raw.strip().replace(",", "")
            if text.isdigit():
                coins = int(text)
                amount = (Decimal(coins) / Decimal(rate)).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if coins is None and raw_yuan is not None and not isinstance(
                raw_yuan, bool):
            try:
                yuan = Decimal(str(raw_yuan).strip().replace(",", ""))
            except (InvalidOperation, ValueError):
                yuan = None
            if yuan is not None and yuan >= 0:
                amount = yuan.quantize(Decimal("0.0001"),
                                       rounding=ROUND_HALF_UP)
                coins = int((amount * Decimal(rate)).to_integral_value(
                    rounding=ROUND_HALF_UP))
        if coins is None or amount is None or coins < 0:
            return
        snapshot_source = "manual" if source == "manual" else "auto"
        conn.execute(
            "INSERT INTO coin_snapshots("
            "device_id, app, coins, coins_per_yuan, amount_yuan, captured_at, "
            "day, job_id, attempt_id, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (device_id, app, coins, rate, format(amount, "f"),
             captured_at, self.day_for(captured_at), job_id, attempt_id,
             snapshot_source, ts))

    def _record_attempt_task_records(self, conn, job: dict, attempt: dict,
                                     outcome: str, result: Any, error: str,
                                     ts: str) -> None:
        """把一次尝试的结果拆成单任务记录，并提取金币余额快照。"""
        inner, events, missing = _unwrap_job_result(result)
        if not events:
            # 结果文件缺失/被强杀时，用运行中已上报到 events 表的步骤事件
            # 还原每个任务的真实状态，避免整批被合成同一种失败。
            events = self._stored_step_events(conn, job["id"], attempt["id"])
        steps = inner.get("steps") if isinstance(inner, dict) else None
        plan_tasks = _plan_tasks(job.get("plan_snapshot"))
        device_id = job["device_id"]
        source = job.get("source") or "manual"
        default_start = (attempt.get("started_at")
                         or job.get("started_at") or ts)
        default_finish = (ts or attempt.get("finished_at")
                          or job.get("finished_at") or ts)

        if isinstance(steps, list) and steps:
            started, finished = _event_time_maps(events)
            for step in steps:
                if not isinstance(step, dict):
                    continue
                app = str(step.get("app") or "").strip()
                task = str(step.get("task") or "").strip()
                step_outcome = str(step.get("outcome") or "").strip()
                if not app or not task or not step_outcome:
                    continue
                item_id = str(step.get("item_id") or "")
                round_no = step.get("round_no")
                if isinstance(round_no, bool) or not isinstance(round_no, int):
                    round_no = None
                key = (app, task, item_id, round_no)
                started_at = (_pop_event_time(started, key)
                              or default_start)
                finished_at = (_pop_event_time(finished, key)
                               or default_finish)
                self._insert_task_record(
                    conn, device_id=device_id, app=app, task=task,
                    task_name=(str(step.get("name") or "")
                               or self._task_label(app, task)),
                    job_id=job["id"], attempt_id=attempt["id"],
                    item_id=item_id, round_no=round_no,
                    outcome=step_outcome,
                    entered=bool(step.get("entered",
                                         step.get("attempted", False))),
                    may_have_side_effects=bool(
                        step.get("may_have_side_effects", False)),
                    reason=str(step.get("reason") or ""),
                    reason_code=str(step.get("reason_code") or ""),
                    error=str(step.get("error") or ""),
                    evidence=step.get("evidence") or {},
                    recoveries=int(step.get("recoveries") or 0),
                    source=source, started_at=started_at,
                    finished_at=finished_at, ts=ts)
                if task == "coin-balance" and step_outcome == "done":
                    self._record_coin_snapshot(
                        conn, device_id=device_id, app=app,
                        evidence=step.get("evidence") or {},
                        captured_at=finished_at, job_id=job["id"],
                        attempt_id=attempt["id"], source=source, ts=ts)
            return

        # 没有 steps：结果未知/结果缺失按计划快照合成记录；
        # 其他终态没有步骤时按作业状态合成对应结果，避免统计漏项。
        if not plan_tasks:
            return
        # 结果缺失且不是「取消」才按未知处理；取消后进程被强杀来不及写
        # result.json 时仍按中断记录，不记成结果未知。
        unknown_or_missing = (outcome == ATTEMPT_UNKNOWN
                              or (missing and outcome != ATTEMPT_CANCELLED))
        if unknown_or_missing:
            synth_outcome = "failed"
            synth_code = "failed.unknown"
            entered = False
        else:
            synth_outcome = {
                ATTEMPT_SUCCEEDED: "done",
                ATTEMPT_FAILED: "failed",
                ATTEMPT_CANCELLED: "failed",
            }.get(outcome, "failed")
            synth_code = {
                ATTEMPT_SUCCEEDED: "done.completed",
                ATTEMPT_FAILED: "failed.generic",
                ATTEMPT_CANCELLED: "failed.interrupted",
            }.get(outcome, "failed.unknown")
            entered = True
        event_states = _event_step_states(events) if events else {}
        reason = error or ("结果未知" if unknown_or_missing else "")
        for item in plan_tasks:
            app = str(item.get("app") or "").strip()
            task = str(item.get("task") or "").strip()
            if not app or not task:
                continue
            item_id = str(item.get("id") or item.get("item_id") or "")
            record = {
                "outcome": synth_outcome,
                "entered": entered,
                "may_have_side_effects": False,
                "reason": reason,
                "reason_code": synth_code,
                "error": error or "",
                "evidence": {},
                "recoveries": 0,
                "started_at": default_start,
                "finished_at": default_finish,
            }
            if event_states:
                # 有执行事件时按事件还原每个计划任务的真实状态：已完成步骤用
                # 事件里的结果，已开始未结束的才是 unknown/中断，从未开始的
                # 任务不写入记录（保持「未执行」），避免整批同色。
                record = self._event_plan_record(
                    event_states, app, task, item_id, record, error)
                if record is None:
                    continue
            self._insert_task_record(
                conn, device_id=device_id, app=app, task=task,
                task_name=self._task_label(app, task),
                job_id=job["id"], attempt_id=attempt["id"],
                item_id=item_id, round_no=None,
                outcome=record["outcome"], entered=record["entered"],
                may_have_side_effects=record["may_have_side_effects"],
                reason=record["reason"],
                reason_code=record.get("reason_code") or "",
                error=record["error"],
                evidence=record["evidence"],
                recoveries=record["recoveries"],
                source=source, started_at=record["started_at"],
                finished_at=record["finished_at"], ts=ts)

    def _stored_step_events(self, conn, job_id: str,
                            attempt_id: str) -> list[dict[str, Any]]:
        """读取运行中已上报的 step 事件，按 attempt 过滤。"""
        rows = conn.execute(
            "SELECT kind, detail, ts FROM events WHERE job_id = ? "
            "AND kind IN ('step_started', 'step_finished') ORDER BY id ASC",
            (job_id,)).fetchall()
        events: list[dict[str, Any]] = []
        for row in rows:
            detail = _loads(row["detail"]) or {}
            if not isinstance(detail, dict):
                continue
            if str(detail.get("attempt_id") or "") != attempt_id:
                continue
            event = dict(detail)
            event["event"] = row["kind"]
            if not event.get("ts"):
                event["ts"] = row["ts"]
            events.append(event)
        return events

    @staticmethod
    def _step_event_key(data: Mapping[str, Any]):
        app = str(data.get("app") or "").strip()
        task = str(data.get("task") or "").strip()
        if not app or not task:
            return None
        round_no = data.get("round_no")
        if isinstance(round_no, bool) or not isinstance(round_no, int):
            round_no = None
        return (app, task, str(data.get("item_id") or ""), round_no)

    @staticmethod
    def _pop_step_event_time(mapping, key):
        if key is None:
            return None
        values = mapping.get(key)
        if values:
            return values.pop(0)
        return None

    def _record_progress_step(self, conn, job: dict, attempt: dict,
                              detail: Mapping[str, Any], source: str,
                              started_at: str, finished_at: str,
                              ts: str) -> None:
        """运行中收到 step_finished 时立即写入单任务记录（幂等）。"""
        app = str(detail.get("app") or "").strip()
        task = str(detail.get("task") or "").strip()
        step_outcome = str(detail.get("outcome") or "").strip()
        if not app or not task or not step_outcome:
            return
        item_id = str(detail.get("item_id") or "")
        round_no = detail.get("round_no")
        if isinstance(round_no, bool) or not isinstance(round_no, int):
            round_no = None
        self._insert_task_record(
            conn, device_id=job["device_id"], app=app, task=task,
            task_name=(str(detail.get("name") or "")
                       or self._task_label(app, task)),
            job_id=job["id"], attempt_id=attempt["id"],
            item_id=item_id, round_no=round_no,
            outcome=step_outcome,
            entered=bool(detail.get("entered",
                                    detail.get("attempted", False))),
            may_have_side_effects=bool(
                detail.get("may_have_side_effects", False)),
            reason=str(detail.get("reason") or ""),
            reason_code=str(detail.get("reason_code") or ""),
            error=str(detail.get("error") or ""),
            evidence=detail.get("evidence") or {},
            recoveries=int(detail.get("recoveries") or 0),
            source=source, started_at=started_at,
            finished_at=finished_at, ts=ts)
        if task == "coin-balance" and step_outcome == "done":
            self._record_coin_snapshot(
                conn, device_id=job["device_id"], app=app,
                evidence=detail.get("evidence") or {},
                captured_at=finished_at, job_id=job["id"],
                attempt_id=attempt["id"], source=source, ts=ts)

    @staticmethod
    def _event_plan_record(event_states, app, task, item_id, default,
                           job_error):
        """把计划任务映射到执行事件；无事件时沿用默认合成结果。"""
        state = event_states.get((app, task, item_id))
        if state is None:
            matches = [value for (a, t, _), value in event_states.items()
                       if a == app and t == task]
            if len(matches) == 1:
                state = matches[0]
        if state is None:
            # 有事件但该任务从未开始：不合成失败记录，保持矩阵「未执行」。
            return None
        if state["finished"]:
            fields = state["fields"]
            outcome = str(fields.get("outcome") or "").strip() or "unknown"
            return {
                "outcome": outcome,
                "entered": bool(fields.get("entered",
                                           fields.get("attempted", False))),
                "may_have_side_effects": bool(
                    fields.get("may_have_side_effects", False)),
                "reason": str(fields.get("reason") or ""),
                "reason_code": str(fields.get("reason_code") or ""),
                "error": str(fields.get("error") or ""),
                "evidence": fields.get("evidence") or {},
                "recoveries": int(fields.get("recoveries") or 0),
                "started_at": (state["started_at"]
                               or default["started_at"]),
                "finished_at": (state["finished_at"]
                                or default["finished_at"]),
            }
        if default.get("reason_code") == "failed.interrupted":
            # 取消场景：已开始但未结束的步骤按中断记录。
            return {
                **default,
                "entered": True,
                "may_have_side_effects": True,
                "reason": default["reason"] or "用户中断",
                "reason_code": "failed.interrupted",
                "error": job_error or "",
                "started_at": state["started_at"] or default["started_at"],
            }
        # 已开始但未结束：真正的中断点，按结果未知记录。
        return {
            **default,
            "outcome": "unknown",
            "entered": True,
            "may_have_side_effects": True,
            "reason": default["reason"] or "结果未知",
            "reason_code": "failed.unknown",
            "error": job_error or "",
            "started_at": state["started_at"] or default["started_at"],
        }

    def list_task_records(self, *, day: str | None = None,
                          device_id: str | None = None,
                          app: str | None = None,
                          task: str | None = None,
                          include_internal: bool = False,
                          limit: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM task_records"
        clauses: list[str] = []
        params: list[Any] = []
        if day is not None:
            clauses.append("day = ?")
            params.append(day)
        if device_id is not None:
            clauses.append("device_id = ?")
            params.append(device_id)
        if app is not None:
            clauses.append("app = ?")
            params.append(app)
        if task is not None:
            clauses.append("task = ?")
            params.append(task)
        if not include_internal and INTERNAL_TASK_KEYS:
            clauses.append(
                "task NOT IN (" + ",".join("?" for _ in INTERNAL_TASK_KEYS)
                + ")")
            params.extend(INTERNAL_TASK_KEYS)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY finished_at DESC, id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        records = []
        for row in rows:
            data = dict(row)
            try:
                data["evidence"] = json.loads(data.get("evidence") or "{}")
            except (TypeError, ValueError):
                data["evidence"] = {}
            records.append(data)
        return records

    def list_coin_snapshots(self, *, day: str | None = None,
                            device_id: str | None = None,
                            app: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM coin_snapshots"
        clauses: list[str] = []
        params: list[Any] = []
        if day is not None:
            clauses.append("day = ?")
            params.append(day)
        if device_id is not None:
            clauses.append("device_id = ?")
            params.append(device_id)
        if app is not None:
            clauses.append("app = ?")
            params.append(app)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY captured_at ASC, id ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def prune_task_records(self, before_iso: str) -> int:
        with self._write() as conn:
            cursor = conn.execute(
                "DELETE FROM task_records WHERE finished_at < ?",
                (before_iso,))
            return cursor.rowcount

    def prune_coin_snapshots(self, before_iso: str) -> int:
        with self._write() as conn:
            cursor = conn.execute(
                "DELETE FROM coin_snapshots WHERE captured_at < ?",
                (before_iso,))
            return cursor.rowcount

    def has_active_job(self, device_id: str, *,
                       include_queued: bool = True) -> bool:
        statuses = ((JOB_QUEUED, JOB_LEASED, JOB_RUNNING, JOB_UNKNOWN)
                    if include_queued else ACTIVE_JOB_STATUSES)
        sql = ("SELECT 1 FROM jobs WHERE device_id = ? AND status IN ("
               + ",".join("?" for _ in statuses) + ") LIMIT 1")
        with self._lock:
            row = self._conn.execute(
                sql, (device_id, *statuses)).fetchone()
        return row is not None

    def has_pending_balance_job(self, device_id: str) -> bool:
        statuses = (JOB_QUEUED, JOB_LEASED, JOB_RUNNING, JOB_UNKNOWN)
        sql = ("SELECT 1 FROM jobs WHERE device_id = ? AND status IN ("
               + ",".join("?" for _ in statuses)
               + ") AND plan_snapshot LIKE ? LIMIT 1")
        with self._lock:
            row = self._conn.execute(
                sql, (device_id, *statuses, '%"coin-balance"%')).fetchone()
        return row is not None

    def cancel_job(self, job_id: str, *, now=None, actor: str = ""
                   ) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            job = self._job_row(conn, job_id)
            status = job["status"]
            if status == JOB_CANCELLED:
                return job
            if status == JOB_QUEUED:
                conn.execute(
                    "UPDATE jobs SET status = ?, cancel_requested_at = ?, "
                    "finished_at = ?, updated_at = ?, error = ? WHERE id = ?",
                    (JOB_CANCELLED, ts, ts, ts, "已取消", job_id))
                self._event(conn, "job_cancelled", ts, job_id=job_id,
                            device_id=job["device_id"], actor=actor)
            elif status in (JOB_LEASED, JOB_RUNNING):
                if job["cancel_requested_at"] is None:
                    conn.execute(
                        "UPDATE jobs SET cancel_requested_at = ?, updated_at = ? "
                        "WHERE id = ?", (ts, ts, job_id))
                    self._event(conn, "job_cancel_requested", ts, job_id=job_id,
                                device_id=job["device_id"], actor=actor)
            elif status == JOB_UNKNOWN:
                raise InvalidTransition("结果未知的作业必须先处理未知结果")
            else:
                raise InvalidTransition(
                    f"作业状态 {status} 不能取消")
            return self._job_row(conn, job_id)

    def retry_job(self, job_id: str, *, now=None,
                  actor: str = "") -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            job = self._job_row(conn, job_id)
            if job["status"] not in (JOB_FAILED, JOB_CANCELLED):
                raise InvalidTransition(
                    f"只有失败或已取消的作业可以人工重试，当前 {job['status']}")
            device = self._device_row(conn, job["device_id"])
            if device["disabled_at"]:
                raise ControlError("设备已下线，不能重新执行")
            conn.execute(
                "UPDATE jobs SET status = ?, result = NULL, error = NULL, "
                "started_at = NULL, finished_at = NULL, "
                "cancel_requested_at = NULL, updated_at = ? WHERE id = ?",
                (JOB_QUEUED, ts, job_id))
            self._event(conn, "job_requeued", ts, job_id=job_id,
                        device_id=job["device_id"], actor=actor,
                        detail={"reason": "manual_retry"})
            return self._job_row(conn, job_id)

    def resolve_unknown_job(self, job_id: str, decision: str, *,
                            note: str = "", now=None,
                            actor: str = "") -> dict[str, Any]:
        if decision not in UNKNOWN_DECISIONS:
            raise ControlError(
                "decision 只能是 complete / requeue / abandon")
        ts = _stamp(now)
        with self._write() as conn:
            job = self._job_row(conn, job_id)
            if job["status"] != JOB_UNKNOWN:
                raise InvalidTransition(
                    f"作业不是结果未知状态: {job['status']}")
            attempt = conn.execute(
                "SELECT * FROM attempts WHERE job_id = ? AND status = ? "
                "ORDER BY number DESC LIMIT 1", (job_id, ATTEMPT_UNKNOWN)
            ).fetchone()
            if decision == "complete":
                new_status = JOB_SUCCEEDED
                resolution = "marked_completed"
                conn.execute(
                    "UPDATE jobs SET status = ?, finished_at = ?, "
                    "error = COALESCE(?, error), updated_at = ? WHERE id = ?",
                    (new_status, ts, note or None, ts, job_id))
            elif decision == "requeue":
                new_status = JOB_QUEUED
                resolution = "confirmed_not_executed"
                conn.execute(
                    "UPDATE jobs SET status = ?, result = NULL, error = NULL, "
                    "started_at = NULL, finished_at = NULL, "
                    "cancel_requested_at = NULL, updated_at = ? WHERE id = ?",
                    (new_status, ts, job_id))
            else:
                new_status = JOB_FAILED
                resolution = "abandoned"
                conn.execute(
                    "UPDATE jobs SET status = ?, finished_at = ?, "
                    "error = ?, updated_at = ? WHERE id = ?",
                    (new_status, ts, note or "已放弃结果未知的作业", ts,
                     job_id))
            if attempt is not None:
                conn.execute(
                    "UPDATE attempts SET resolution = ?, resolved_at = ?, "
                    "updated_at = ? WHERE id = ?",
                    (resolution, ts, ts, attempt["id"]))
            conn.execute(
                "UPDATE devices SET blocked_by_job_id = NULL, "
                "blocked_reason = NULL, updated_at = ? "
                "WHERE id = ? AND blocked_by_job_id = ?",
                (ts, job["device_id"], job_id))
            self._event(conn, "job_unknown_resolved", ts, job_id=job_id,
                        device_id=job["device_id"], actor=actor,
                        detail={"decision": decision, "note": note})
            return self._job_row(conn, job_id)

    # ------------------------------------------------------------ 派发与租约
    def _attempt_row(self, conn, attempt_id: str,
                     decode: bool = True):
        row = conn.execute(
            "SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"执行尝试不存在: {attempt_id}")
        return _decode_attempt(row) if decode else row

    def get_attempt(self, attempt_id: str) -> dict[str, Any]:
        with self._lock:
            return self._attempt_row(self._conn, attempt_id)

    def list_attempts_for_retention(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT a.id, a.agent_id, a.status, a.finished_at, "
                "a.updated_at, j.status AS job_status, "
                "j.finished_at AS job_finished_at, "
                "j.updated_at AS job_updated_at "
                "FROM attempts a JOIN jobs j ON j.id = a.job_id "
                "ORDER BY a.created_at").fetchall()
            return [dict(row) for row in rows]

    def list_attempts(self, job_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM attempts WHERE job_id = ? ORDER BY number",
                (job_id,)).fetchall()
            return [_decode_attempt(row) for row in rows]

    def dispatch_next(self, agent_id: str, *, device_id: str | None = None,
                      now=None, lease_seconds: float = 60.0,
                      require_online: bool = False,
                      exclude_device_ids: Sequence[str] | None = None
                      ) -> dict[str, Any] | None:
        """为一个代理占用空闲设备并创建执行尝试；没有可派发作业返回 None。"""
        now_dt = _as_dt(now)
        ts = _iso(now_dt)
        expires = _iso(now_dt + timedelta(seconds=float(lease_seconds)))
        with self._write() as conn:
            self._agent_row(conn, agent_id)
            sql = (
                "SELECT j.* FROM jobs j "
                "JOIN devices d ON d.id = j.device_id "
                "WHERE j.status = ? AND d.agent_id = ? "
                "AND d.archived_at IS NULL AND d.disabled_at IS NULL "
                "AND d.dispatch_paused = 0 AND d.blocked_by_job_id IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM jobs a "
                "WHERE a.device_id = j.device_id AND a.status IN (?, ?, ?)) "
            )
            if require_online:
                sql += "AND d.connection_status = 'online' "
            params: list[Any] = [JOB_QUEUED, agent_id,
                                 JOB_LEASED, JOB_RUNNING, JOB_UNKNOWN]
            if device_id is not None:
                sql += "AND j.device_id = ? "
                params.append(device_id)
            excluded = [str(item) for item in (exclude_device_ids or ())
                        if item]
            if excluded:
                sql += ("AND j.device_id NOT IN ("
                        + ",".join("?" for _ in excluded) + ") ")
                params.extend(excluded)
            sql += ("ORDER BY j.priority DESC, j.created_at ASC, j.id ASC "
                    "LIMIT 1")
            row = conn.execute(sql, params).fetchone()
            if row is None:
                return None
            job = _decode_job(row)
            token = int(conn.execute(
                "SELECT COALESCE(MAX(lease_token), 0) + 1 FROM attempts"
            ).fetchone()[0])
            number = int(conn.execute(
                "SELECT COALESCE(MAX(number), 0) + 1 FROM attempts "
                "WHERE job_id = ?", (job["id"],)).fetchone()[0])
            attempt_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO attempts(id, job_id, number, agent_id, "
                "lease_token, status, lease_expires_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (attempt_id, job["id"], number, agent_id, token,
                 ATTEMPT_OFFERED, expires, ts, ts))
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
                (JOB_LEASED, ts, job["id"]))
            self._event(conn, "job_dispatched", ts, job_id=job["id"],
                        device_id=job["device_id"], agent_id=agent_id,
                        detail={"attempt_id": attempt_id,
                                "lease_token": token})
            return {
                "job": self._job_row(conn, job["id"]),
                "attempt": self._attempt_row(conn, attempt_id),
            }

    def mark_attempt_delivered(self, attempt_id: str, lease_token: int, *,
                               now=None) -> dict[str, Any]:
        """标记尝试已开始投递；之后失联不能当作“未开始”安全重排。"""
        ts = _stamp(now)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["lease_token"] != int(lease_token):
                raise LeaseMismatch("租约编号不匹配")
            if attempt["status"] == ATTEMPT_OFFERED:
                if attempt.get("delivered_at") is None:
                    conn.execute(
                        "UPDATE attempts SET delivered_at = ?, updated_at = ? "
                        "WHERE id = ?", (ts, ts, attempt_id))
                    return self._attempt_row(conn, attempt_id)
                return attempt
            if attempt["status"] in ACTIVE_ATTEMPT_STATUSES:
                return attempt
            raise InvalidTransition(
                f"执行尝试状态 {attempt['status']} 不能标记投递")

    def accept_attempt(self, attempt_id: str, lease_token: int, *,
                       now=None) -> dict[str, Any]:
        now_dt = _as_dt(now)
        ts = _iso(now_dt)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["lease_token"] != int(lease_token):
                raise LeaseMismatch("租约编号不匹配")
            if attempt["status"] != ATTEMPT_OFFERED:
                raise InvalidTransition(
                    f"执行尝试状态 {attempt['status']} 不能接受")
            if now_dt >= _as_dt(attempt["lease_expires_at"]):
                raise InvalidTransition("租约已过期，不能接受")
            job = self._job_row(conn, attempt["job_id"])
            if job["status"] != JOB_LEASED:
                raise InvalidTransition(
                    f"作业状态 {job['status']} 不能接受执行尝试")
            conn.execute(
                "UPDATE attempts SET status = ?, accepted_at = ?, "
                "updated_at = ? WHERE id = ?",
                (ATTEMPT_ACCEPTED, ts, ts, attempt_id))
            self._event(conn, "attempt_accepted", ts, job_id=job["id"],
                        device_id=job["device_id"],
                        agent_id=attempt["agent_id"],
                        detail={"attempt_id": attempt_id})
            return self._attempt_row(conn, attempt_id)

    def start_attempt(self, attempt_id: str, lease_token: int, *,
                      now=None) -> dict[str, Any]:
        now_dt = _as_dt(now)
        ts = _iso(now_dt)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["lease_token"] != int(lease_token):
                raise LeaseMismatch("租约编号不匹配")
            if attempt["status"] != ATTEMPT_ACCEPTED:
                raise InvalidTransition(
                    f"执行尝试状态 {attempt['status']} 不能开始")
            if now_dt >= _as_dt(attempt["lease_expires_at"]):
                raise InvalidTransition("租约已过期，不能开始")
            job = self._job_row(conn, attempt["job_id"])
            if job["status"] != JOB_LEASED:
                raise InvalidTransition(
                    f"作业状态 {job['status']} 不能开始")
            conn.execute(
                "UPDATE attempts SET status = ?, started_at = ?, "
                "updated_at = ? WHERE id = ?",
                (ATTEMPT_RUNNING, ts, ts, attempt_id))
            conn.execute(
                "UPDATE jobs SET status = ?, started_at = COALESCE(started_at, ?), "
                "updated_at = ? WHERE id = ?",
                (JOB_RUNNING, ts, ts, job["id"]))
            self._event(conn, "attempt_started", ts, job_id=job["id"],
                        device_id=job["device_id"],
                        agent_id=attempt["agent_id"],
                        detail={"attempt_id": attempt_id})
            return self._attempt_row(conn, attempt_id)

    def renew_attempt(self, attempt_id: str, lease_token: int, *,
                      now=None, lease_seconds: float = 60.0
                      ) -> dict[str, Any]:
        now_dt = _as_dt(now)
        ts = _iso(now_dt)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["lease_token"] != int(lease_token):
                raise LeaseMismatch("租约编号不匹配")
            if attempt["status"] not in ACTIVE_ATTEMPT_STATUSES:
                raise InvalidTransition(
                    f"执行尝试状态 {attempt['status']} 不能续租")
            if now_dt >= _as_dt(attempt["lease_expires_at"]):
                raise InvalidTransition("租约已过期，不能续租")
            expires = _iso(now_dt + timedelta(seconds=float(lease_seconds)))
            conn.execute(
                "UPDATE attempts SET lease_expires_at = ?, updated_at = ? "
                "WHERE id = ?", (expires, ts, attempt_id))
            return self._attempt_row(conn, attempt_id)

    def reject_attempt(self, attempt_id: str, lease_token: int, *,
                       reason: str = "", now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["lease_token"] != int(lease_token):
                raise LeaseMismatch("租约编号不匹配")
            if attempt["status"] != ATTEMPT_OFFERED:
                raise InvalidTransition(
                    f"执行尝试状态 {attempt['status']} 不能拒绝")
            job = self._job_row(conn, attempt["job_id"])
            conn.execute(
                "UPDATE attempts SET status = ?, finished_at = ?, error = ?, "
                "updated_at = ? WHERE id = ?",
                (ATTEMPT_REJECTED, ts, reason or "代理拒绝执行", ts, attempt_id))
            if job["status"] == JOB_LEASED:
                conn.execute(
                    "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
                    (JOB_QUEUED, ts, job["id"]))
            self._event(conn, "attempt_rejected", ts, job_id=job["id"],
                        device_id=job["device_id"],
                        agent_id=attempt["agent_id"],
                        detail={"attempt_id": attempt_id, "reason": reason})
            return self._attempt_row(conn, attempt_id)

    def finish_attempt(self, attempt_id: str, lease_token: int, outcome: str,
                       *, result: Any = None, error: str = "",
                       now=None) -> dict[str, Any]:
        if outcome not in FINISH_OUTCOMES:
            raise ControlError(
                "outcome 只能是 succeeded / failed / cancelled / unknown")
        ts = _stamp(now)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["lease_token"] != int(lease_token):
                raise LeaseMismatch("租约编号不匹配")
            if attempt["status"] == outcome:
                return attempt
            if attempt["status"] not in ACTIVE_ATTEMPT_STATUSES:
                raise InvalidTransition(
                    f"执行尝试状态 {attempt['status']} 不能结束")
            job = self._job_row(conn, attempt["job_id"])
            result_json = None if result is None else _json(result)
            conn.execute(
                "UPDATE attempts SET status = ?, finished_at = ?, result = ?, "
                "error = ?, updated_at = ? WHERE id = ?",
                (outcome, ts, result_json, error or None, ts, attempt_id))
            if outcome == ATTEMPT_UNKNOWN:
                conn.execute(
                    "UPDATE jobs SET status = ?, result = ?, error = ?, "
                    "finished_at = NULL, updated_at = ? WHERE id = ?",
                    (JOB_UNKNOWN, result_json, error or None, ts, job["id"]))
                conn.execute(
                    "UPDATE devices SET blocked_by_job_id = ?, "
                    "blocked_reason = ?, updated_at = ? WHERE id = ?",
                    (job["id"], "unknown_result", ts, job["device_id"]))
                self._event(conn, "job_unknown", ts, job_id=job["id"],
                            device_id=job["device_id"],
                            agent_id=attempt["agent_id"],
                            detail={"attempt_id": attempt_id,
                                    "error": error})
            else:
                job_status = {
                    ATTEMPT_SUCCEEDED: JOB_SUCCEEDED,
                    ATTEMPT_FAILED: JOB_FAILED,
                    ATTEMPT_CANCELLED: JOB_CANCELLED,
                }[outcome]
                conn.execute(
                    "UPDATE jobs SET status = ?, result = ?, error = ?, "
                    "finished_at = ?, updated_at = ? WHERE id = ?",
                    (job_status, result_json, error or None, ts, ts, job["id"]))
                self._event(conn, "job_finished", ts, job_id=job["id"],
                            device_id=job["device_id"],
                            agent_id=attempt["agent_id"],
                            detail={"attempt_id": attempt_id,
                                    "outcome": outcome})
            self._record_attempt_task_records(
                conn, job, attempt, outcome, result, error or "", ts)
            return self._attempt_row(conn, attempt_id)

    def expire_attempt(self, attempt_id: str, *, now=None,
                       force: bool = False) -> dict[str, Any]:
        """租约到期处理：未接受的尝试安全释放，接受后的失联进入结果未知。"""
        now_dt = _as_dt(now)
        ts = _iso(now_dt)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["status"] not in ACTIVE_ATTEMPT_STATUSES:
                return attempt
            if not force and now_dt < _as_dt(attempt["lease_expires_at"]):
                raise InvalidTransition("租约尚未到期")
            job = self._job_row(conn, attempt["job_id"])
            delivered = attempt.get("delivered_at") is not None
            if attempt["status"] == ATTEMPT_OFFERED and not delivered:
                conn.execute(
                    "UPDATE attempts SET status = ?, finished_at = ?, "
                    "error = ?, updated_at = ? WHERE id = ?",
                    (ATTEMPT_EXPIRED, ts, "租约到期，代理未接受", ts,
                     attempt_id))
                if job["status"] == JOB_LEASED:
                    conn.execute(
                        "UPDATE jobs SET status = ?, updated_at = ? "
                        "WHERE id = ?", (JOB_QUEUED, ts, job["id"]))
                self._event(conn, "job_requeued", ts, job_id=job["id"],
                            device_id=job["device_id"],
                            agent_id=attempt["agent_id"],
                            detail={"reason": "lease_expired_unaccepted",
                                    "attempt_id": attempt_id})
            else:
                reason = ("已投递但未确认，结果未知" if attempt["status"]
                          == ATTEMPT_OFFERED else "代理接受后失联")
                conn.execute(
                    "UPDATE attempts SET status = ?, finished_at = ?, "
                    "error = ?, updated_at = ? WHERE id = ?",
                    (ATTEMPT_UNKNOWN, ts, reason, ts, attempt_id))
                conn.execute(
                    "UPDATE jobs SET status = ?, error = ?, "
                    "finished_at = NULL, updated_at = ? WHERE id = ?",
                    (JOB_UNKNOWN, reason, ts, job["id"]))
                conn.execute(
                    "UPDATE devices SET blocked_by_job_id = ?, "
                    "blocked_reason = ?, updated_at = ? WHERE id = ?",
                    (job["id"], "lease_expired", ts, job["device_id"]))
                self._event(conn, "job_unknown", ts, job_id=job["id"],
                            device_id=job["device_id"],
                            agent_id=attempt["agent_id"],
                            detail={"reason": "lease_expired",
                                    "attempt_id": attempt_id})
                self._record_attempt_task_records(
                    conn, job, attempt, ATTEMPT_UNKNOWN, None, reason, ts)
            return self._attempt_row(conn, attempt_id)

    def list_active_attempts(self, *,
                             agent_id: str | None = None
                             ) -> list[dict[str, Any]]:
        """只读查询活动尝试，供控制面重启后先与代理核对。"""
        sql = ("SELECT * FROM attempts WHERE status IN (?, ?, ?)")
        params: list[Any] = list(ACTIVE_ATTEMPT_STATUSES)
        if agent_id is not None:
            sql += " AND agent_id = ?"
            params.append(agent_id)
        sql += " ORDER BY created_at, id"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [_decode_attempt(row) for row in rows]

    # ------------------------------------------------------------ 定时触发
    def create_schedule(self, name: str, cron: str, timezone_name: str,
                        target_type: str, target_id: str,
                        plan_snapshot: Mapping[str, Any], *,
                        schedule_id: str | None = None,
                        resume: str = "continue",
                        busy_policy: str = "skip",
                        misfire_policy: str = "skip",
                        grace_seconds: int = 0, priority: int = 0,
                        enabled: bool = True, created_by: str = "",
                        template_id: str | None = None,
                        next_fire_at: str | None = None,
                        now=None) -> dict[str, Any]:
        if target_type not in ("device", "group"):
            raise ControlError("target_type 只能是 device 或 group")
        if resume not in ("continue", "fresh"):
            raise ControlError("resume 只能是 continue 或 fresh")
        if busy_policy not in ("skip", "queue"):
            raise ControlError("busy_policy 只能是 skip 或 queue")
        if misfire_policy not in ("skip", "latest"):
            raise ControlError("misfire_policy 只能是 skip 或 latest")
        identifier = schedule_id or uuid.uuid4().hex
        ts = _stamp(now)
        snapshot_json = _json(plan_snapshot)
        with self._write() as conn:
            conn.execute(
                "INSERT INTO schedules(id, name, cron, timezone, enabled, "
                "target_type, target_id, plan_snapshot, resume, busy_policy, "
                "misfire_policy, grace_seconds, priority, created_by, "
                "template_id, next_fire_at, created_at, updated_at) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (identifier, name, cron, timezone_name, 1 if enabled else 0,
                 target_type, target_id, snapshot_json, resume, busy_policy,
                 misfire_policy, int(grace_seconds), int(priority),
                 created_by, template_id, next_fire_at, ts, ts))
            row = conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (identifier,)).fetchone()
            return _decode_schedule(row)

    def get_schedule(self, schedule_id: str, *,
                     include_deleted: bool = False) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (schedule_id,)).fetchone()
            if row is None or (row["deleted_at"] and not include_deleted):
                raise NotFoundError(f"定时规则不存在: {schedule_id}")
            return _decode_schedule(row)

    def list_schedules(self, *, enabled_only: bool = False,
                       include_deleted: bool = False
                       ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM schedules"
        clauses = []
        if enabled_only:
            clauses.append("enabled = 1")
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at, id"
        with self._lock:
            rows = self._conn.execute(sql).fetchall()
            return [_decode_schedule(row) for row in rows]

    def delete_schedule(self, schedule_id: str, *, actor: str = "",
                        now=None) -> dict[str, Any]:
        """软删除定时规则：停用并保留历史触发记录。"""
        if schedule_id == BALANCE_SCHEDULE_ID:
            raise ControlError("内置余额快照定时规则不可删除，只能修改或停用")
        ts = _stamp(now)
        with self._write() as conn:
            row = conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (schedule_id,)).fetchone()
            if row is None or row["deleted_at"]:
                raise NotFoundError(f"定时规则不存在: {schedule_id}")
            conn.execute(
                "UPDATE schedules SET deleted_at = ?, enabled = 0, "
                "updated_at = ? WHERE id = ?", (ts, ts, schedule_id))
            self._event(conn, "schedule_deleted", ts, actor=actor,
                        detail={"schedule_id": schedule_id,
                                "name": row["name"]})
        return {"id": schedule_id, "name": row["name"]}

    def update_schedule(self, schedule_id: str, *, name: str | None = None,
                        cron: str | None = None,
                        timezone_name: str | None = None,
                        target_type: str | None = None,
                        target_id: str | None = None,
                        plan_snapshot: Mapping[str, Any] | None = None,
                        resume: str | None = None,
                        busy_policy: str | None = None,
                        misfire_policy: str | None = None,
                        grace_seconds: int | None = None,
                        priority: int | None = None,
                        enabled: bool | None = None,
                        template_id: str | None = None,
                        next_fire_at: str | None = None,
                        update_next_fire: bool = False,
                        now=None) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            row = conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (schedule_id,)).fetchone()
            if row is None or row["deleted_at"]:
                raise NotFoundError(f"定时规则不存在: {schedule_id}")
            current = _decode_schedule(row)
            merged = {
                "name": current["name"] if name is None else name,
                "cron": current["cron"] if cron is None else cron,
                "timezone": current["timezone"] if timezone_name is None
                else timezone_name,
                "target_type": current["target_type"] if target_type is None
                else target_type,
                "target_id": current["target_id"] if target_id is None
                else target_id,
                "plan_snapshot": current["plan_snapshot"] if plan_snapshot is None
                else plan_snapshot,
                "resume": current["resume"] if resume is None else resume,
                "busy_policy": current["busy_policy"] if busy_policy is None
                else busy_policy,
                "misfire_policy": current["misfire_policy"]
                if misfire_policy is None else misfire_policy,
                "grace_seconds": current["grace_seconds"]
                if grace_seconds is None else int(grace_seconds),
                "priority": current["priority"] if priority is None
                else int(priority),
                "enabled": current["enabled"] if enabled is None
                else (1 if enabled else 0),
                "template_id": current.get("template_id")
                if template_id is None else template_id,
                "next_fire_at": current.get("next_fire_at")
                if not update_next_fire else next_fire_at,
            }
            if merged["target_type"] not in ("device", "group"):
                raise ControlError("target_type 只能是 device 或 group")
            if merged["resume"] not in ("continue", "fresh"):
                raise ControlError("resume 只能是 continue 或 fresh")
            if merged["busy_policy"] not in ("skip", "queue"):
                raise ControlError("busy_policy 只能是 skip 或 queue")
            if merged["misfire_policy"] not in ("skip", "latest"):
                raise ControlError("misfire_policy 只能是 skip 或 latest")
            conn.execute(
                "UPDATE schedules SET name = ?, cron = ?, timezone = ?, "
                "enabled = ?, target_type = ?, target_id = ?, "
                "plan_snapshot = ?, resume = ?, busy_policy = ?, "
                "misfire_policy = ?, grace_seconds = ?, priority = ?, "
                "template_id = ?, next_fire_at = ?, updated_at = ? "
                "WHERE id = ?",
                (merged["name"], merged["cron"], merged["timezone"],
                 merged["enabled"], merged["target_type"],
                 merged["target_id"], _json(merged["plan_snapshot"]),
                 merged["resume"], merged["busy_policy"],
                 merged["misfire_policy"], int(merged["grace_seconds"]),
                 int(merged["priority"]), merged["template_id"],
                 merged["next_fire_at"], ts, schedule_id))
            updated = conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (schedule_id,)).fetchone()
            return _decode_schedule(updated)

    def set_schedule_next_fire(self, schedule_id: str,
                               next_fire_at: str | None, *,
                               expected_updated_at: str | None = None
                               ) -> bool:
        with self._write() as conn:
            if expected_updated_at is None:
                cursor = conn.execute(
                    "UPDATE schedules SET next_fire_at = ? WHERE id = ?",
                    (next_fire_at, schedule_id))
            else:
                cursor = conn.execute(
                    "UPDATE schedules SET next_fire_at = ? "
                    "WHERE id = ? AND updated_at = ?",
                    (next_fire_at, schedule_id, expected_updated_at))
            return cursor.rowcount > 0

    def list_schedule_occurrences(self, schedule_id: str, *,
                                  limit: int = 200
                                  ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM schedule_occurrences WHERE schedule_id = ? "
                "ORDER BY scheduled_for DESC, id DESC LIMIT ?",
                (schedule_id, int(limit))).fetchall()
            return [dict(row) for row in rows]

    def _trigger_occurrence(self, conn, schedule: dict, scheduled: str,
                            device_id: str, ts: str,
                            skip_reason: str | None = None) -> dict[str, Any]:
        schedule_id = schedule["id"]
        existing = conn.execute(
            "SELECT * FROM schedule_occurrences WHERE schedule_id = ? "
            "AND scheduled_for = ? AND device_id = ?",
            (schedule_id, scheduled, device_id)).fetchone()
        if existing is not None:
            occurrence = dict(existing)
            job = (self._job_row(conn, occurrence["job_id"])
                   if occurrence["job_id"] else None)
            return {"created": False, "occurrence": occurrence, "job": job}

        effective_skip = skip_reason
        if effective_skip is None:
            device_row = conn.execute(
                "SELECT archived_at, disabled_at FROM devices WHERE id = ?",
                (device_id,)).fetchone()
            if device_row is not None:
                if device_row["archived_at"]:
                    effective_skip = "device_archived"
                elif device_row["disabled_at"]:
                    effective_skip = "device_disabled"
        if effective_skip is not None:
            cursor = conn.execute(
                "INSERT INTO schedule_occurrences(schedule_id, "
                "scheduled_for, device_id, outcome, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (schedule_id, scheduled, device_id, "skipped",
                 effective_skip, ts))
            occurrence = dict(conn.execute(
                "SELECT * FROM schedule_occurrences WHERE id = ?",
                (cursor.lastrowid,)).fetchone())
            return {"created": True, "occurrence": occurrence, "job": None}

        busy = conn.execute(
            "SELECT 1 FROM jobs WHERE device_id = ? AND status IN "
            "(?, ?, ?, ?) LIMIT 1",
            (device_id, JOB_QUEUED, JOB_LEASED, JOB_RUNNING,
             JOB_UNKNOWN)).fetchone() is not None
        if schedule["busy_policy"] == "skip" and busy:
            cursor = conn.execute(
                "INSERT INTO schedule_occurrences(schedule_id, "
                "scheduled_for, device_id, outcome, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (schedule_id, scheduled, device_id, "skipped",
                 "device_busy", ts))
            occurrence = dict(conn.execute(
                "SELECT * FROM schedule_occurrences WHERE id = ?",
                (cursor.lastrowid,)).fetchone())
            return {"created": True, "occurrence": occurrence, "job": None}

        job_id = self._insert_job(
            conn, device_id=device_id,
            snapshot_json=_json(schedule["plan_snapshot"]),
            resume=schedule["resume"],
            catalog_version=schedule["plan_snapshot"].get(
                "catalog_version", "")
            if isinstance(schedule["plan_snapshot"], dict) else "",
            source="schedule", schedule_id=schedule_id,
            scheduled_for=scheduled, parent_job_id=None,
            idempotency_key=None, priority=schedule["priority"],
            created_by=schedule["created_by"], template_id=None, ts=ts,
            title=schedule["name"])
        cursor = conn.execute(
            "INSERT INTO schedule_occurrences(schedule_id, scheduled_for, "
            "device_id, outcome, job_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (schedule_id, scheduled, device_id, "queued", job_id, ts))
        occurrence = dict(conn.execute(
            "SELECT * FROM schedule_occurrences WHERE id = ?",
            (cursor.lastrowid,)).fetchone())
        return {"created": True, "occurrence": occurrence,
                "job": self._job_row(conn, job_id)}

    def trigger_schedule_for_devices(self, schedule_id: str, scheduled_for,
                                     device_ids: list[str], *, now=None,
                                     skip_reason: str | None = None
                                     ) -> list[dict[str, Any]]:
        scheduled = _iso(_as_dt(scheduled_for))
        ts = _stamp(now)
        results: list[dict[str, Any]] = []
        with self._write() as conn:
            row = conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (schedule_id,)).fetchone()
            if row is None or row["deleted_at"]:
                raise NotFoundError(f"定时规则不存在: {schedule_id}")
            schedule = _decode_schedule(row)
            for device_id in dict.fromkeys(device_ids):
                self._device_row(conn, device_id)
                results.append(self._trigger_occurrence(
                    conn, schedule, scheduled, device_id, ts,
                    skip_reason=skip_reason))
        return results

    def trigger_schedule_occurrence(self, schedule_id: str,
                                    scheduled_for, device_id: str, *,
                                    now=None) -> dict[str, Any]:
        """按规则和设备记录一次触发；重复触发不会创建第二个作业。"""
        scheduled = _iso(_as_dt(scheduled_for))
        ts = _stamp(now)
        with self._write() as conn:
            row = conn.execute(
                "SELECT * FROM schedules WHERE id = ?",
                (schedule_id,)).fetchone()
            if row is None or row["deleted_at"]:
                raise NotFoundError(f"定时规则不存在: {schedule_id}")
            schedule = _decode_schedule(row)
            self._device_row(conn, device_id)
            if (schedule["target_type"] == "device"
                    and schedule["target_id"] != device_id):
                raise ControlError("设备不在该定时规则的目标中")
            if schedule["target_type"] == "group":
                member = conn.execute(
                    "SELECT 1 FROM device_group_members "
                    "WHERE group_id = ? AND device_id = ?",
                    (schedule["target_id"], device_id)).fetchone()
                if member is None:
                    raise ControlError("设备不在该定时规则的设备组中")
            return self._trigger_occurrence(
                conn, schedule, scheduled, device_id, ts)

    # ------------------------------------------------------------ 事件
    # ------------------------------------------------------------ 失败附件
    def add_attachment(self, *, attempt_id: str, agent_id: str,
                       incident_id: str, relative_path: str,
                       file_name: str, content_type: str,
                       size_bytes: int, sha256: str, now=None
                       ) -> dict[str, Any]:
        ts = _stamp(now)
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["agent_id"] != agent_id:
                raise ControlError("执行尝试不属于该代理")
            existing = conn.execute(
                "SELECT * FROM attachments WHERE attempt_id = ? "
                "AND incident_id = ? AND relative_path = ?",
                (attempt_id, incident_id, relative_path)).fetchone()
            if existing is not None:
                if existing["sha256"] != sha256:
                    raise ControlError("同名附件内容不一致")
                return dict(existing)
            identifier = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO attachments(id, attempt_id, job_id, agent_id, "
                "incident_id, relative_path, file_name, content_type, "
                "size_bytes, sha256, received_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (identifier, attempt_id, attempt["job_id"], agent_id,
                 incident_id, relative_path, file_name, content_type,
                 int(size_bytes), sha256, ts))
            self._event(
                conn, "attachment_received", ts, job_id=attempt["job_id"],
                agent_id=agent_id,
                detail={"attempt_id": attempt_id, "incident_id": incident_id,
                        "relative_path": relative_path,
                        "size_bytes": int(size_bytes)})
            row = conn.execute(
                "SELECT * FROM attachments WHERE id = ?",
                (identifier,)).fetchone()
            return dict(row)

    def list_attachments(self, attempt_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM attachments WHERE attempt_id = ? "
                "ORDER BY received_at, incident_id, relative_path",
                (attempt_id,)).fetchall()
            return [dict(row) for row in rows]

    def get_attachment(self, attachment_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM attachments WHERE id = ?",
                (attachment_id,)).fetchone()
            if row is None:
                raise NotFoundError(f"附件不存在: {attachment_id}")
            return dict(row)

    def delete_attachments_for_attempt(self, attempt_id: str) -> int:
        with self._write() as conn:
            cursor = conn.execute(
                "DELETE FROM attachments WHERE attempt_id = ?",
                (attempt_id,))
            return int(cursor.rowcount or 0)

    def latest_step_progress(self, job_id: str) -> dict[str, Any] | None:
        """从已上报的 step 事件推断活动作业的当前步骤与已完成步数。

        事件由代理在运行中通过 job_progress 消息写入 events 表；没有上报时
        返回 None，调用方退化为「未知当前步骤」。
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT kind, detail FROM events WHERE job_id = ? "
                "AND kind IN ('step_started', 'step_finished') "
                "ORDER BY id ASC", (job_id,)).fetchall()
        if not rows:
            return None
        open_step: dict[str, Any] | None = None
        current_step: dict[str, Any] | None = None
        finished = 0
        seen_finished: set[tuple] = set()
        for row in rows:
            detail = _loads(row["detail"]) or {}
            if row["kind"] == "step_started":
                open_step = detail
                current_step = detail
            elif row["kind"] == "step_finished":
                key = (detail.get("attempt_id"), detail.get("seq"))
                if key in seen_finished:
                    continue
                seen_finished.add(key)
                finished += 1
                if open_step is not None:
                    open_step = None
                    current_step = None
        if current_step is None and finished == 0:
            return None
        return {"current_step": current_step or {}, "finished": finished}

    def record_attempt_progress(self, agent_id: str,
                                payload: Mapping[str, Any]) -> None:
        """记录代理边跑边上报的 step 事件（写入 events 表，按 seq 幂等）。"""
        attempt_id = payload.get("attempt_id")
        lease_token = payload.get("lease_token")
        events = payload.get("events")
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise ControlError("attempt_id 不能为空")
        if isinstance(lease_token, bool) or not isinstance(lease_token, int):
            raise ControlError("lease_token 必须是整数")
        if not isinstance(events, list):
            raise ControlError("events 必须是数组")
        with self._write() as conn:
            attempt = self._attempt_row(conn, attempt_id)
            if attempt["agent_id"] != agent_id:
                raise ControlError("执行尝试不属于该代理")
            if attempt["lease_token"] != lease_token:
                raise LeaseMismatch("租约编号不一致")
            if attempt["status"] not in ("offered", "accepted", "running"):
                return
            job = self._job_row(conn, attempt["job_id"])
            existing = conn.execute(
                "SELECT kind, detail FROM events WHERE job_id = ? AND kind IN "
                "('step_started', 'step_finished') ORDER BY id ASC",
                (attempt["job_id"],)).fetchall()
            seen: set[tuple] = set()
            started: dict[tuple, list[str]] = {}
            for row in existing:
                data = _loads(row["detail"]) or {}
                if not isinstance(data, dict):
                    continue
                seen.add((data.get("attempt_id"), data.get("seq")))
                if row["kind"] != "step_started":
                    continue
                if str(data.get("attempt_id") or "") != attempt_id:
                    continue
                step_key = self._step_event_key(data)
                stamp = data.get("ts") or row.get("ts")
                if step_key is not None and isinstance(stamp, str) and stamp:
                    started.setdefault(step_key, []).append(stamp)
            ts = _stamp()
            source = job.get("source") or "manual"
            default_start = (attempt.get("started_at")
                             or job.get("started_at") or ts)
            for event in events:
                if not isinstance(event, dict):
                    continue
                name = event.get("event")
                if name not in ("step_started", "step_finished"):
                    continue
                seq = event.get("seq")
                key = (attempt_id, seq)
                if key in seen:
                    continue
                seen.add(key)
                detail = {k: v for k, v in event.items() if k != "schema"}
                detail["attempt_id"] = attempt_id
                stamp = str(event.get("ts") or ts)
                self._event(conn, name, stamp,
                            job_id=attempt["job_id"],
                            device_id=job["device_id"],
                            agent_id=agent_id, detail=detail)
                step_key = self._step_event_key(detail)
                if name == "step_started":
                    if step_key is not None:
                        started.setdefault(step_key, []).append(stamp)
                    continue
                started_at = (self._pop_step_event_time(started, step_key)
                              or default_start)
                self._record_progress_step(
                    conn, job, attempt, detail, source,
                    started_at, stamp, ts)

    def prune_events(self, before_iso: str) -> int:
        """清理过期事件，但保留排队、运行和结果未知作业关联的事件。"""
        with self._write() as conn:
            cursor = conn.execute(
                "DELETE FROM events WHERE ts < ? "
                "AND (job_id IS NULL OR job_id NOT IN ("
                "SELECT id FROM jobs WHERE status IN "
                "('queued', 'leased', 'running', 'unknown'))) "
                "AND (device_id IS NULL OR device_id NOT IN ("
                "SELECT DISTINCT device_id FROM jobs WHERE status IN "
                "('queued', 'leased', 'running', 'unknown')))",
                (before_iso,))
            return int(cursor.rowcount or 0)

    def list_events(self, *, job_id: str | None = None,
                    device_id: str | None = None,
                    after_id: int = 0, limit: int = 200
                    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM events WHERE id > ?"
        params: list[Any] = [int(after_id)]
        if job_id is not None:
            sql += " AND job_id = ?"
            params.append(job_id)
        if device_id is not None:
            sql += " AND device_id = ?"
            params.append(device_id)
        sql += " ORDER BY id ASC LIMIT ?"
        params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [_decode_event(row) for row in rows]
