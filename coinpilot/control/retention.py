# -*- coding: utf-8 -*-
"""日志、事件等历史数据保留清理。"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

_ACTIVE_JOB_STATUSES = ("queued", "leased", "running", "unknown")


def _as_dt(value) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class RetentionManager:
    """只清理已终态且超过保留期的尝试日志，不触碰排队、运行和未知作业。"""

    def __init__(self, store, log_store=None, *, retention_days: float = 14,
                 event_retention_days: float = 90,
                 task_record_retention_days: float = 180,
                 coin_snapshot_retention_days: float = 180,
                 interval: float = 3600.0):
        self.store = store
        self.log_store = log_store
        self.retention_days = float(retention_days)
        self.event_retention_days = float(event_retention_days)
        self.task_record_retention_days = float(task_record_retention_days)
        self.coin_snapshot_retention_days = float(
            coin_snapshot_retention_days)
        self.interval = float(interval)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self, now=None) -> dict:
        now_dt = _as_dt(now or datetime.now(timezone.utc))
        log_cutoff = now_dt - timedelta(days=self.retention_days)
        event_cutoff = now_dt - timedelta(days=self.event_retention_days)
        removed_logs = 0
        removed_attachments = 0
        skipped = 0
        for item in self.store.list_attempts_for_retention():
            if item["job_status"] in _ACTIVE_JOB_STATUSES:
                skipped += 1
                continue
            timestamp = (item.get("job_finished_at")
                         or item.get("job_updated_at")
                         or item.get("finished_at")
                         or item.get("updated_at"))
            if not timestamp:
                skipped += 1
                continue
            try:
                finished = _as_dt(timestamp)
            except (TypeError, ValueError):
                skipped += 1
                continue
            if finished >= log_cutoff:
                continue
            if self.log_store is not None and self.log_store.delete_attempt(
                    item["agent_id"], item["id"]):
                removed_logs += 1
            removed_attachments += self.store.delete_attachments_for_attempt(
                item["id"])
        removed_events = self.store.prune_events(
            event_cutoff.isoformat(timespec="milliseconds"))
        record_cutoff = (now_dt - timedelta(
            days=self.task_record_retention_days)).isoformat(
            timespec="milliseconds")
        snapshot_cutoff = (now_dt - timedelta(
            days=self.coin_snapshot_retention_days)).isoformat(
            timespec="milliseconds")
        removed_records = self.store.prune_task_records(record_cutoff)
        removed_snapshots = self.store.prune_coin_snapshots(snapshot_cutoff)
        return {
            "logs_removed": removed_logs,
            "attachments_removed": removed_attachments,
            "events_removed": removed_events,
            "task_records_removed": removed_records,
            "coin_snapshots_removed": removed_snapshots,
            "skipped": skipped,
            "cutoff": log_cutoff.isoformat(timespec="milliseconds"),
        }

    def start(self) -> "RetentionManager":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="retention", daemon=True)
        self._thread.start()
        return self

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                log.exception("保留清理失败")
            self._stop.wait(self.interval)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
