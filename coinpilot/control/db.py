# -*- coding: utf-8 -*-
"""SQLite 连接、结构迁移和在线备份。"""
from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path


class MigrationError(RuntimeError):
    """数据库结构迁移失败。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# 第一条迁移包含控制面的全部基础表。后续修改只追加新迁移，不改这里。
_INITIAL = (
    """
    CREATE TABLE agents (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        token_hash TEXT NOT NULL DEFAULT '',
        version TEXT NOT NULL DEFAULT '',
        protocol_version INTEGER NOT NULL DEFAULT 0,
        capabilities TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'offline',
        last_seen_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE job_templates (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        definition TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE devices (
        id TEXT PRIMARY KEY,
        agent_id TEXT NOT NULL REFERENCES agents(id),
        name TEXT NOT NULL DEFAULT '',
        transport TEXT NOT NULL DEFAULT 'wireless'
            CHECK (transport IN ('wireless', 'usb')),
        address TEXT NOT NULL DEFAULT '',
        port INTEGER,
        model TEXT NOT NULL DEFAULT '',
        android_version TEXT NOT NULL DEFAULT '',
        connection_status TEXT NOT NULL DEFAULT 'offline',
        dispatch_paused INTEGER NOT NULL DEFAULT 0,
        paused_reason TEXT,
        blocked_by_job_id TEXT,
        blocked_reason TEXT,
        last_seen_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_devices_agent ON devices(agent_id)",
    """
    CREATE TABLE device_groups (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE device_group_members (
        group_id TEXT NOT NULL REFERENCES device_groups(id) ON DELETE CASCADE,
        device_id TEXT NOT NULL REFERENCES devices(id),
        added_at TEXT NOT NULL,
        PRIMARY KEY (group_id, device_id)
    )
    """,
    """
    CREATE TABLE jobs (
        id TEXT PRIMARY KEY,
        device_id TEXT NOT NULL REFERENCES devices(id),
        template_id TEXT REFERENCES job_templates(id),
        plan_snapshot TEXT NOT NULL,
        resume TEXT NOT NULL DEFAULT 'continue'
            CHECK (resume IN ('continue', 'fresh')),
        catalog_version TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'manual'
            CHECK (source IN ('manual', 'schedule', 'retry')),
        schedule_id TEXT,
        scheduled_for TEXT,
        parent_job_id TEXT REFERENCES jobs(id),
        idempotency_key TEXT,
        priority INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL
            CHECK (status IN ('queued', 'leased', 'running',
                              'succeeded', 'failed', 'cancelled', 'unknown')),
        cancel_requested_at TEXT,
        result TEXT,
        error TEXT,
        created_by TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    )
    """,
    """
    CREATE UNIQUE INDEX idx_jobs_active_device ON jobs(device_id)
        WHERE status IN ('leased', 'running', 'unknown')
    """,
    """
    CREATE UNIQUE INDEX idx_jobs_idempotency ON jobs(idempotency_key)
        WHERE idempotency_key IS NOT NULL
    """,
    """
    CREATE INDEX idx_jobs_queue ON jobs(device_id, status, priority,
                                        created_at)
    """,
    """
    CREATE TABLE attempts (
        id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        number INTEGER NOT NULL,
        agent_id TEXT NOT NULL REFERENCES agents(id),
        lease_token INTEGER NOT NULL UNIQUE,
        status TEXT NOT NULL
            CHECK (status IN ('offered', 'accepted', 'running',
                              'succeeded', 'failed', 'cancelled',
                              'unknown', 'rejected', 'expired')),
        lease_expires_at TEXT NOT NULL,
        accepted_at TEXT,
        started_at TEXT,
        finished_at TEXT,
        result TEXT,
        error TEXT,
        resolution TEXT,
        resolved_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (job_id, number)
    )
    """,
    """
    CREATE INDEX idx_attempts_status ON attempts(status, lease_expires_at)
    """,
    """
    CREATE TABLE schedules (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        cron TEXT NOT NULL,
        timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
        enabled INTEGER NOT NULL DEFAULT 1,
        target_type TEXT NOT NULL CHECK (target_type IN ('device', 'group')),
        target_id TEXT NOT NULL,
        plan_snapshot TEXT NOT NULL,
        resume TEXT NOT NULL DEFAULT 'continue'
            CHECK (resume IN ('continue', 'fresh')),
        busy_policy TEXT NOT NULL DEFAULT 'skip'
            CHECK (busy_policy IN ('skip', 'queue')),
        misfire_policy TEXT NOT NULL DEFAULT 'skip'
            CHECK (misfire_policy IN ('skip', 'latest')),
        grace_seconds INTEGER NOT NULL DEFAULT 0,
        priority INTEGER NOT NULL DEFAULT 0,
        created_by TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE schedule_occurrences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        schedule_id TEXT NOT NULL
            REFERENCES schedules(id) ON DELETE CASCADE,
        scheduled_for TEXT NOT NULL,
        device_id TEXT NOT NULL REFERENCES devices(id),
        outcome TEXT NOT NULL CHECK (outcome IN ('queued', 'skipped')),
        reason TEXT NOT NULL DEFAULT '',
        job_id TEXT REFERENCES jobs(id),
        created_at TEXT NOT NULL,
        UNIQUE (schedule_id, scheduled_for, device_id)
    )
    """,
    """
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        job_id TEXT,
        device_id TEXT,
        agent_id TEXT,
        actor TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '{}'
    )
    """,
    "CREATE INDEX idx_events_job ON events(job_id, id)",
    "CREATE INDEX idx_events_device ON events(device_id, id)",
)

_AGENT_CONNECTION = (
    """
    CREATE TABLE meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    "ALTER TABLE agents ADD COLUMN server_id TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE agents ADD COLUMN token_revoked_at TEXT",
    """
    CREATE TABLE pending_devices (
        agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
        address TEXT NOT NULL,
        transport TEXT NOT NULL DEFAULT 'wireless',
        connection_status TEXT NOT NULL DEFAULT 'unknown',
        error TEXT NOT NULL DEFAULT '',
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        PRIMARY KEY (agent_id, address)
    )
    """,
    """
    CREATE UNIQUE INDEX idx_devices_agent_address
        ON devices(agent_id, address) WHERE address <> ''
    """,
)

_ATTEMPT_DELIVERY = (
    "ALTER TABLE attempts ADD COLUMN delivered_at TEXT",
)

_WEB_AUTH = (
    """
    CREATE TABLE users (
        id TEXT PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        csrf_token TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen_at TEXT
    )
    """,
    "CREATE INDEX idx_sessions_expires ON sessions(expires_at)",
)

_SCHEDULE_CURSOR = (
    "ALTER TABLE schedules ADD COLUMN next_fire_at TEXT",
    "ALTER TABLE schedules ADD COLUMN template_id TEXT",
)

_ATTACHMENTS = (
    """
    CREATE TABLE attachments (
        id TEXT PRIMARY KEY,
        attempt_id TEXT NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
        job_id TEXT NOT NULL,
        agent_id TEXT NOT NULL,
        incident_id TEXT NOT NULL,
        relative_path TEXT NOT NULL,
        file_name TEXT NOT NULL,
        content_type TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        received_at TEXT NOT NULL,
        UNIQUE (attempt_id, incident_id, relative_path)
    )
    """,
    "CREATE INDEX idx_attachments_attempt ON attachments(attempt_id)",
    "CREATE INDEX idx_attachments_job ON attachments(job_id)",
)

# 7：作业标题（运行列表显示任务名）+ 待确认设备名称。
_JOB_TITLE = (
    "ALTER TABLE jobs ADD COLUMN title TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE pending_devices ADD COLUMN name TEXT NOT NULL DEFAULT ''",
    "CREATE INDEX idx_jobs_created ON jobs(created_at DESC, id DESC)",
)

# 8：软删除（设备归档、定时规则删除保留历史触发记录）。
_ARCHIVE_SOFT_DELETE = (
    "ALTER TABLE devices ADD COLUMN archived_at TEXT",
    "ALTER TABLE schedules ADD COLUMN deleted_at TEXT",
)

# 9：任务状态记录（每个执行步骤一行）与金币余额快照。
_TASK_STATUS = (
    """
    CREATE TABLE task_records (
        id                    INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id             TEXT NOT NULL,
        app                   TEXT NOT NULL,
        task                  TEXT NOT NULL,
        task_name             TEXT NOT NULL DEFAULT '',
        job_id                TEXT NOT NULL,
        attempt_id            TEXT NOT NULL,
        item_id               TEXT NOT NULL DEFAULT '',
        round_no              INTEGER,
        outcome               TEXT NOT NULL,
        entered               INTEGER NOT NULL DEFAULT 0,
        may_have_side_effects INTEGER NOT NULL DEFAULT 0,
        reason                TEXT NOT NULL DEFAULT '',
        error                 TEXT NOT NULL DEFAULT '',
        evidence              TEXT NOT NULL DEFAULT '{}',
        recoveries            INTEGER NOT NULL DEFAULT 0,
        source                TEXT NOT NULL DEFAULT 'manual',
        started_at            TEXT NOT NULL,
        finished_at           TEXT NOT NULL,
        day                   TEXT NOT NULL,
        created_at            TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX idx_task_records_day
        ON task_records(day, device_id, app, task)
    """,
    """
    CREATE INDEX idx_task_records_cell
        ON task_records(device_id, app, task, finished_at DESC)
    """,
    "CREATE INDEX idx_task_records_job ON task_records(job_id)",
    """
    CREATE UNIQUE INDEX idx_task_records_unique
        ON task_records(attempt_id, app, task, item_id,
                        COALESCE(round_no, -1))
    """,
    """
    CREATE TABLE coin_snapshots (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id       TEXT NOT NULL,
        app             TEXT NOT NULL,
        coins           INTEGER NOT NULL,
        coins_per_yuan  INTEGER NOT NULL,
        amount_yuan     TEXT NOT NULL,
        captured_at     TEXT NOT NULL,
        day             TEXT NOT NULL,
        job_id          TEXT,
        attempt_id      TEXT,
        source          TEXT NOT NULL DEFAULT 'auto',
        created_at      TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX idx_coin_snapshots_day
        ON coin_snapshots(day, device_id, app, captured_at DESC)
    """,
)

# 10：设备自动重连状态（重连中、尝试次数、下次重试时间、最近错误）。
_DEVICE_RECONNECT = (
    "ALTER TABLE devices ADD COLUMN reconnect_info TEXT NOT NULL DEFAULT '{}'",
    "ALTER TABLE pending_devices ADD COLUMN reconnect_info "
    "TEXT NOT NULL DEFAULT '{}'",
)

# 11：设备人工下线（带离/停用），区别于暂停派发与归档。
_DEVICE_DISABLE = (
    "ALTER TABLE devices ADD COLUMN disabled_at TEXT",
    "ALTER TABLE devices ADD COLUMN disabled_reason TEXT",
)

# 12：任务记录增加稳定原因码（done.completed / limit.incomplete 等）。
_TASK_REASON_CODE = (
    "ALTER TABLE task_records ADD COLUMN reason_code TEXT NOT NULL DEFAULT ''",
)

# (版本, 名称, 语句序列)。新增结构只能追加条目。
MIGRATIONS = (
    (1, "initial", _INITIAL),
    (2, "agent_connection", _AGENT_CONNECTION),
    (3, "attempt_delivery", _ATTEMPT_DELIVERY),
    (4, "web_auth", _WEB_AUTH),
    (5, "schedule_cursor", _SCHEDULE_CURSOR),
    (6, "attachments", _ATTACHMENTS),
    (7, "job_title", _JOB_TITLE),
    (8, "archive_soft_delete", _ARCHIVE_SOFT_DELETE),
    (9, "task_status", _TASK_STATUS),
    (10, "device_reconnect", _DEVICE_RECONNECT),
    (11, "device_disable", _DEVICE_DISABLE),
    (12, "task_reason_code", _TASK_REASON_CODE),
)
LATEST_SCHEMA_VERSION = MIGRATIONS[-1][0]


def connect(path: str | Path, *, timeout: float = 5.0) -> sqlite3.Connection:
    """打开数据库并设置 WAL、外键和锁等待时间。"""
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=timeout,
                           isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {int(max(0, timeout) * 1000)}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")
    return conn


def current_schema_version(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
        ).fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row[0]) if row else 0


def apply_migrations(conn: sqlite3.Connection) -> list[int]:
    """按顺序应用尚未执行的迁移，每个迁移在独立事务内完成。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """)
    applied_now: list[int] = []
    for version, name, statements in MIGRATIONS:
        conn.execute("BEGIN IMMEDIATE")
        try:
            exists = conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = ?",
                (version,)).fetchone()
            if exists:
                conn.execute("COMMIT")
                continue
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) "
                "VALUES (?, ?, ?)", (version, name, _now_iso()))
            conn.execute("COMMIT")
            applied_now.append(version)
        except sqlite3.Error as e:
            conn.execute("ROLLBACK")
            raise MigrationError(
                f"数据库迁移 {version}（{name}）失败: {e}") from e
    return applied_now


def _temp_path_near(target: Path) -> Path:
    return target.with_name(
        f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")


def backup_database(source: str | Path, destination: str | Path) -> Path:
    """使用 SQLite 在线备份生成完整快照，并原子替换目标文件。"""
    src = Path(source).expanduser().resolve()
    dest = Path(destination).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"数据库不存在: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = _temp_path_near(dest)
    try:
        source_conn = sqlite3.connect(str(src))
        try:
            target_conn = sqlite3.connect(str(temp))
            try:
                source_conn.backup(target_conn)
            finally:
                target_conn.close()
        finally:
            source_conn.close()
        os.replace(temp, dest)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest


def restore_database(backup: str | Path, target: str | Path) -> Path:
    """从备份恢复到目标位置。恢复前必须停止控制面并关闭数据库连接。"""
    src = Path(backup).expanduser().resolve()
    dest = Path(target).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"备份文件不存在: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = _temp_path_near(dest)
    try:
        source_conn = sqlite3.connect(str(src))
        try:
            # 验证备份可读，再通过 SQLite 接口复制。
            source_conn.execute("SELECT name FROM sqlite_master LIMIT 1")
            target_conn = sqlite3.connect(str(temp))
            try:
                source_conn.backup(target_conn)
            finally:
                target_conn.close()
        finally:
            source_conn.close()
        os.replace(temp, dest)
        for suffix in ("-wal", "-shm"):
            Path(str(dest) + suffix).unlink(missing_ok=True)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest
