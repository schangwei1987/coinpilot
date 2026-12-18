# -*- coding: utf-8 -*-
"""控制面派发循环：队列、租约、投递、结果和恢复。"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from .agent_server import AgentOffline, AgentRemoteError
from .compat import agent_compatible
from .income import enqueue_balance_jobs, job_plan_apps
from .store import (ATTEMPT_ACCEPTED, ATTEMPT_OFFERED, ATTEMPT_RUNNING,
                    ControlError, ControlStore, InvalidTransition,
                    LeaseMismatch, NotFoundError)

log = logging.getLogger(__name__)

_RETRY_SAME_ATTEMPT = {"device_busy", "device_locked"}
_DEVICE_SAFE_REJECT = {"device_unavailable", "device_identity_mismatch"}
_SAFE_REJECT = _DEVICE_SAFE_REJECT | {
    "invalid_job", "spawn_failed", "run_dir_error", "agent_stopping",
}
_REJECT_BACKOFF_SECONDS = 2.0
_REJECT_BACKOFF_MAX_SECONDS = 300.0
# 连续设备不可用达到该次数后把设备标记为离线，停止继续派发，等待代理
# 设备清单或人工重连把它恢复为在线。
_DEVICE_OFFLINE_AFTER_FAILURES = 3


class ControlDispatcher:
    def __init__(self, store: ControlStore, server, *,
                 lease_seconds: float = 30.0,
                 tick_interval: float = 0.05,
                 startup_grace: float = 2.0,
                 start_timeout: float = 5.0,
                 max_workers: int = 16):
        self.store = store
        self.server = server
        self.lease_seconds = float(lease_seconds)
        self.tick_interval = float(tick_interval)
        self.startup_grace = float(startup_grace)
        self.start_timeout = float(start_timeout)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="deliver")
        self._lock = threading.RLock()
        self._inflight: set[str] = set()
        self._retry_after: dict[str, float] = {}
        # 安全拒绝后的代理冷却，避免设备短暂掉线/重连时持续生成新尝试。
        self._agent_retry_after: dict[str, float] = {}
        # 设备级退避（agent_id, device_id）：单台设备不可用不应拖慢同代理的
        # 其它设备，也不能每 2 秒无限生成新的拒绝尝试。
        self._device_retry_after: dict[tuple[str, str], float] = {}
        self._device_failures: dict[tuple[str, str], int] = {}
        # 正在排空的代理：不再向它派发新作业，直到它断开并由新连接替换。
        self._draining_agents: set[str] = set()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._started: float | None = None
        server.job_result_handler = self._handle_job_result
        server.attempt_renew_handler = self._handle_attempt_renew
        server.agent_connected_handler = self._handle_agent_connected
        server.inventory_handler = self._handle_inventory

    # ------------------------------------------------------------ 生命周期
    def start(self) -> "ControlDispatcher":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._started = time.monotonic()
        self._thread = threading.Thread(
            target=self._loop, name="control-dispatcher", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._executor.shutdown(wait=True, cancel_futures=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("派发循环异常")
            self._wake.wait(self.tick_interval)
            self._wake.clear()

    # ------------------------------------------------------------ 派发
    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def tick(self, now: datetime | None = None) -> None:
        now_dt = now or self._now()
        if self._started is None:
            self._started = time.monotonic()
        if (self.startup_grace > 0
                and time.monotonic() - self._started < self.startup_grace):
            return
        self.reap_expired(now_dt)
        self.retry_offered(now_dt)
        self.dispatch_available(now_dt)

    def _handle_agent_connected(self, agent_id: str) -> None:
        with self._lock:
            self._draining_agents.discard(agent_id)
            self._agent_retry_after.pop(agent_id, None)
            for key in [key for key in self._device_failures
                        if key[0] == agent_id]:
                self._device_failures.pop(key, None)
                self._device_retry_after.pop(key, None)

    def _handle_inventory(self, agent_id: str,
                          results: list[dict[str, Any]]) -> None:
        """代理上报设备在线时清除该设备的失败退避。"""
        online = {str(item.get("device_id"))
                  for item in results or ()
                  if item.get("outcome") in ("accepted", "address_changed")
                  and item.get("device_id")}
        if not online:
            return
        cleared = False
        with self._lock:
            for key in [key for key in self._device_failures
                        if key[0] == agent_id and key[1] in online]:
                self._device_failures.pop(key, None)
                self._device_retry_after.pop(key, None)
                cleared = True
        if cleared:
            self._wake.set()

    def reset_device_retry(self, device_id: str) -> None:
        """人工重连成功后立即清除该设备的失败退避。"""
        with self._lock:
            for key in [key for key in self._device_failures
                        if key[1] == device_id]:
                self._device_failures.pop(key, None)
                self._device_retry_after.pop(key, None)
        self._wake.set()

    def dispatch_available(self, now: datetime | None = None) -> int:
        now_dt = now or self._now()
        created = 0
        connected = self.server.connected_agent_ids()
        now_mono = time.monotonic()
        with self._lock:
            # 排空代理退出断开后清除标记；重连由连接回调清除。
            self._draining_agents.intersection_update(connected)
            draining = set(self._draining_agents)
            self._agent_retry_after = {
                key: until for key, until in self._agent_retry_after.items()
                if until > now_mono and key in connected}
            cooling = set(self._agent_retry_after)
            self._device_retry_after = {
                key: until for key, until in self._device_retry_after.items()
                if until > now_mono}
            cooling_devices: dict[str, list[str]] = {}
            for (aid, dev_id) in self._device_retry_after:
                cooling_devices.setdefault(aid, []).append(dev_id)
        for agent_id in connected:
            if agent_id in draining or agent_id in cooling:
                continue
            try:
                agent = self.store.get_agent(agent_id)
            except ControlError:
                continue
            if not agent_compatible(agent):
                continue
            excluded = tuple(cooling_devices.get(agent_id, ()))
            while True:
                dispatched = self.store.dispatch_next(
                    agent_id, now=now_dt, lease_seconds=self.lease_seconds,
                    require_online=True, exclude_device_ids=excluded)
                if dispatched is None:
                    break
                attempt = dispatched["attempt"]
                try:
                    self.store.mark_attempt_delivered(
                        attempt["id"], attempt["lease_token"], now=now_dt)
                except ControlError:
                    pass
                self._schedule_delivery(
                    agent_id, attempt["id"], attempt["lease_token"])
                created += 1
        return created

    def retry_offered(self, now: datetime | None = None) -> None:
        now_dt = now or self._now()
        now_mono = time.monotonic()
        for attempt in self.store.list_active_attempts():
            if attempt["status"] != ATTEMPT_OFFERED:
                continue
            agent_id = attempt["agent_id"]
            if not self.server.is_connected(agent_id):
                continue
            try:
                agent = self.store.get_agent(agent_id)
            except ControlError:
                continue
            if not agent_compatible(agent):
                continue
            with self._lock:
                if attempt["id"] in self._inflight:
                    continue
                if self._retry_after.get(attempt["id"], 0) > now_mono:
                    continue
            if attempt.get("delivered_at") is None:
                try:
                    self.store.mark_attempt_delivered(
                        attempt["id"], attempt["lease_token"], now=now_dt)
                except ControlError:
                    continue
            self._schedule_delivery(
                agent_id, attempt["id"], attempt["lease_token"])

    def _schedule_delivery(self, agent_id: str, attempt_id: str,
                           lease_token: int) -> None:
        with self._lock:
            if self._stop.is_set() or attempt_id in self._inflight:
                return
            self._inflight.add(attempt_id)
        try:
            future = self._executor.submit(
                self._deliver, agent_id, attempt_id, lease_token)
        except RuntimeError:
            with self._lock:
                self._inflight.discard(attempt_id)
            return

        def _done(_future):
            with self._lock:
                self._inflight.discard(attempt_id)
            self._wake.set()

        future.add_done_callback(_done)

    @staticmethod
    def _start_payload(job: dict, attempt: dict,
                       device: dict) -> dict[str, Any]:
        snapshot = job.get("plan_snapshot")
        if not isinstance(snapshot, dict):
            raise ControlError("作业计划快照无效")
        payload: dict[str, Any] = {
            "job_id": job["id"],
            "attempt_id": attempt["id"],
            "lease_token": attempt["lease_token"],
            "device": {"id": job["device_id"], "address": device["address"]},
            "resume": job["resume"],
        }
        has_plan = "plan" in snapshot
        has_tasks = "tasks" in snapshot
        if has_plan and not has_tasks and isinstance(snapshot["plan"], dict):
            payload["plan"] = snapshot["plan"]
        elif has_tasks and not has_plan and "version" not in snapshot \
                and "rounds" not in snapshot:
            payload["tasks"] = snapshot["tasks"]
        elif has_tasks and not has_plan:
            payload["plan"] = snapshot
        else:
            raise ControlError("作业计划快照必须包含 tasks 或 plan")
        return payload

    def _deliver(self, agent_id: str, attempt_id: str,
                 lease_token: int) -> None:
        try:
            attempt = self.store.get_attempt(attempt_id)
            if attempt["status"] != ATTEMPT_OFFERED:
                return
            job = self.store.get_job(attempt["job_id"])
            device = self.store.get_device(job["device_id"])
            try:
                payload = self._start_payload(job, attempt, device)
            except ControlError as e:
                self.store.finish_attempt(
                    attempt_id, lease_token, "failed",
                    error=f"作业配置无效: {e}")
                return
            try:
                self.server.start_job(agent_id, payload,
                                      timeout=self.start_timeout)
            except AgentOffline:
                return
            except AgentRemoteError as e:
                self._handle_start_error(
                    agent_id, attempt_id, lease_token, e.code, str(e))
                return
            except (TimeoutError, ConnectionError, OSError) as e:
                log.debug("作业投递暂未确认，稍后重试同一尝试: %s", e)
                return
            with self._lock:
                key = (agent_id, job["device_id"])
                self._device_failures.pop(key, None)
                self._device_retry_after.pop(key, None)
            now = self._now()
            try:
                current = self.store.get_attempt(attempt_id)
                if current["status"] == ATTEMPT_OFFERED:
                    self.store.accept_attempt(
                        attempt_id, lease_token, now=now)
                    self.store.start_attempt(
                        attempt_id, lease_token, now=now)
                elif current["status"] == ATTEMPT_ACCEPTED:
                    self.store.start_attempt(
                        attempt_id, lease_token, now=now)
            except (InvalidTransition, LeaseMismatch) as e:
                log.warning("作业确认时租约状态已变化: %s", e)
                current = self.store.get_attempt(attempt_id)
                if current["status"] not in ("succeeded", "failed",
                                             "cancelled"):
                    try:
                        self.server.cancel_job(
                            agent_id, attempt_id, reason="租约状态冲突",
                            timeout=self.start_timeout)
                    except Exception:
                        pass
        except Exception:
            log.exception("投递作业失败")
        finally:
            self._wake.set()

    def _handle_start_error(self, agent_id: str, attempt_id: str,
                            lease_token: int, code: str, message: str) -> None:
        now = self._now()
        if code == "agent_draining":
            # 代理正在排空，作业尚未开始执行：保持排队，停止向该代理派发，
            # 等它退出并由新代理连接接管。
            with self._lock:
                self._draining_agents.add(agent_id)
            try:
                self.store.reject_attempt(
                    attempt_id, lease_token,
                    reason=f"{code}: {message}", now=now)
            except ControlError:
                pass
            return
        if code in _RETRY_SAME_ATTEMPT:
            with self._lock:
                self._retry_after[attempt_id] = (
                    time.monotonic() + max(0.05, self.tick_interval))
            return
        if code in _DEVICE_SAFE_REJECT:
            device_id = None
            try:
                attempt = self.store.get_attempt(attempt_id)
                device_id = self.store.get_job(attempt["job_id"])["device_id"]
            except ControlError:
                pass
            if device_id is not None:
                self._note_device_failure(agent_id, device_id, now=now)
            else:
                with self._lock:
                    self._agent_retry_after[agent_id] = (
                        time.monotonic() + _REJECT_BACKOFF_SECONDS)
            try:
                self.store.reject_attempt(
                    attempt_id, lease_token,
                    reason=f"{code}: {message}", now=now)
            except ControlError:
                pass
            return
        if code in _SAFE_REJECT:
            with self._lock:
                self._agent_retry_after[agent_id] = (
                    time.monotonic() + _REJECT_BACKOFF_SECONDS)
            try:
                self.store.reject_attempt(
                    attempt_id, lease_token,
                    reason=f"{code}: {message}", now=now)
            except ControlError:
                pass
            return
        # attempt_exists 或未知错误：可能已有进程执行过，暂停设备等待人工处理。
        try:
            self.store.finish_attempt(
                attempt_id, lease_token, "unknown",
                error=f"{code}: {message}", now=now)
        except ControlError:
            pass

    @staticmethod
    def _device_backoff_seconds(failures: int) -> float:
        exponent = max(0, int(failures) - 1)
        return min(_REJECT_BACKOFF_SECONDS * (2 ** exponent),
                   _REJECT_BACKOFF_MAX_SECONDS)

    def _note_device_failure(self, agent_id: str, device_id: str, *,
                             now: datetime | None = None) -> None:
        key = (agent_id, device_id)
        with self._lock:
            failures = self._device_failures.get(key, 0) + 1
            self._device_failures[key] = failures
            delay = self._device_backoff_seconds(failures)
            self._device_retry_after[key] = time.monotonic() + delay
        log.info("设备 %s 暂不可用，%.0f 秒后重试（连续失败 %d 次）",
                 device_id, delay, failures)
        if failures >= _DEVICE_OFFLINE_AFTER_FAILURES:
            try:
                device = self.store.get_device(device_id)
                if device.get("connection_status") == "online":
                    self.store.set_device_connection(
                        device_id, "offline", now=now)
            except ControlError:
                pass

    # ------------------------------------------------------------ 恢复和超时
    def reap_expired(self, now: datetime | None = None) -> int:
        now_dt = now or self._now()
        expired = 0
        for attempt in self.store.list_active_attempts():
            if attempt["lease_expires_at"] > now_dt.isoformat(
                    timespec="milliseconds"):
                continue
            try:
                self.store.expire_attempt(
                    attempt["id"], now=now_dt, force=True)
                expired += 1
            except ControlError:
                pass
        return expired

    # ------------------------------------------------------------ 代理回报
    def _handle_attempt_renew(self, agent_id: str,
                              payload: dict) -> dict[str, Any]:
        attempt_id = payload.get("attempt_id")
        lease_token = payload.get("lease_token")
        if (not isinstance(attempt_id, str)
                or isinstance(lease_token, bool)
                or not isinstance(lease_token, int)):
            raise ControlError("attempt_renew 参数无效")
        attempt = self.store.get_attempt(attempt_id)
        if attempt["agent_id"] != agent_id:
            raise LeaseMismatch("执行尝试不属于该代理")
        now = self._now()
        status = attempt["status"]
        if status == ATTEMPT_OFFERED:
            self.store.accept_attempt(attempt_id, lease_token, now=now)
            self.store.start_attempt(attempt_id, lease_token, now=now)
        elif status == ATTEMPT_ACCEPTED:
            self.store.start_attempt(attempt_id, lease_token, now=now)
        elif status != ATTEMPT_RUNNING:
            raise InvalidTransition(f"执行尝试状态 {status} 不能续租")
        renewed = self.store.renew_attempt(
            attempt_id, lease_token, now=now,
            lease_seconds=self.lease_seconds)
        return {
            "attempt_id": attempt_id,
            "lease_expires_at": renewed["lease_expires_at"],
        }

    def _handle_job_result(self, agent_id: str, payload: dict) -> None:
        attempt_id = payload.get("attempt_id")
        lease_token = payload.get("lease_token")
        outcome = payload.get("outcome")
        if not isinstance(attempt_id, str):
            raise ControlError("job_result 缺少 attempt_id")
        if (isinstance(lease_token, bool)
                or not isinstance(lease_token, int)):
            raise LeaseMismatch("job_result 缺少有效租约编号")
        if outcome not in ("succeeded", "failed", "cancelled", "unknown"):
            raise ControlError(f"job_result outcome 非法: {outcome!r}")
        attempt = self.store.get_attempt(attempt_id)
        if attempt["agent_id"] != agent_id:
            raise LeaseMismatch("执行尝试不属于该代理")
        result = {
            "result": payload.get("result"),
            "result_missing": bool(payload.get("result_missing")),
            "events": payload.get("events") or [],
            "exit_code": payload.get("exit_code"),
            "device_id": payload.get("device_id"),
        }
        self.store.finish_attempt(
            attempt_id, lease_token, outcome, result=result,
            error=str(payload.get("error") or ""), now=self._now())
        self._maybe_enqueue_balance_refresh(attempt["job_id"])
        self._wake.set()

    def _maybe_enqueue_balance_refresh(self, job_id: str) -> None:
        """普通作业终态后，为该设备涉及的应用补一次余额快照作业。"""
        try:
            job = self.store.get_job(job_id)
            if job.get("status") not in ("succeeded", "failed", "cancelled"):
                return
            apps = job_plan_apps(job.get("plan_snapshot"))
            if not apps:
                return
            enqueue_balance_jobs(
                self.store, [job["device_id"]], apps=apps,
                created_by="system", now=self._now())
        except Exception:
            log.warning("触发余额快照作业失败: %s", job_id, exc_info=True)

    # ------------------------------------------------------------ 设备截图
    def capture_screenshot(self, device_id: str, *,
                           timeout: float = 10.0) -> dict[str, Any]:
        device = self.store.get_device(device_id)
        return self.server.capture_screenshot(
            device["agent_id"], device_id, device["address"],
            timeout=timeout)

    # ------------------------------------------------------------ 人工取消
    def cancel_job(self, job_id: str, *, actor: str = "") -> dict[str, Any]:
        job = self.store.cancel_job(job_id, actor=actor)
        if job["status"] == "cancelled":
            return job
        attempts = self.store.list_attempts(job_id)
        active = [item for item in attempts
                  if item["status"] in (ATTEMPT_OFFERED, ATTEMPT_ACCEPTED,
                                        ATTEMPT_RUNNING)]
        if active:
            attempt = active[-1]
            if self.server.is_connected(attempt["agent_id"]):
                try:
                    self.server.cancel_job(
                        attempt["agent_id"], attempt["id"],
                        reason="控制面取消", timeout=self.start_timeout)
                except Exception as e:
                    log.warning("发送取消指令失败，等待租约处理: %s", e)
        self._wake.set()
        return job
