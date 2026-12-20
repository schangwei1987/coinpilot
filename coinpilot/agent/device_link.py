# -*- coding: utf-8 -*-
"""设备连接监督器：异步自动重连、退避、身份校验和状态快照。

- 无线设备：先 ``adb disconnect`` 再 ``adb connect``，等待回到 ``device`` 状态；
- USB 设备：不做 ``adb connect``，只在 adb 报告 offline 时尝试
  ``adb reconnect offline``，并给出明确失败原因；
- 所有尝试都在后台线程执行，不阻塞设备清单上报和代理连接；
- 重连成功后核对设备身份，地址换机时标记身份冲突并停止自动重试。
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

_BACKOFF_BASE = 5.0
_BACKOFF_MAX = 120.0


class DeviceLinkSupervisor:
    def __init__(self, client, backend, config, *,
                 clock=time.monotonic, wall=time.time, sleep=time.sleep):
        self.client = client
        self.backend = backend
        self.config = config
        self._clock = clock
        self._wall = wall
        self._sleep = sleep
        self._lock = threading.RLock()
        self._records: dict[str, dict] = {}
        self._known_identity: dict[str, str] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ 生命周期
    def start(self) -> "DeviceLinkSupervisor":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="device-link", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self._tick()
            except Exception:
                log.exception("设备重连监督器异常")

    # ------------------------------------------------------------ 身份与记录
    def note_online(self, address: str, identity: str) -> None:
        if not address or not identity:
            return
        with self._lock:
            self._known_identity[address] = identity
            record = self._records.get(address)
            if record is not None:
                self._records.pop(address, None)

    def note_entries(self, entries) -> None:
        """用一次清单上报结果更新已知身份和冲突状态。"""
        for entry in entries or ():
            if not isinstance(entry, dict):
                continue
            address = entry.get("address")
            if entry.get("kind") == "device" and entry.get("identity"):
                self.note_online(str(address or ""), str(entry["identity"]))

    def known_identity(self, address: str) -> str:
        with self._lock:
            return self._known_identity.get(address, "")

    def reset(self, address: str) -> None:
        """清除某地址的重连记录与冲突标记（人工修改/重新登记地址后）。"""
        with self._lock:
            self._records.pop(address, None)

    def _record_failure(self, address: str, message: str, *,
                        conflict: bool = False) -> None:
        with self._lock:
            record = self._records.setdefault(address, {
                "active": False, "attempt": 0, "next_retry_at": None,
                "last_error": "", "conflict": False,
            })
            record["active"] = False
            record["last_error"] = message
            if conflict:
                record["conflict"] = True
                record["next_retry_at"] = None
                return
            record["attempt"] = int(record.get("attempt") or 0) + 1
            delay = min(_BACKOFF_BASE * (2 ** (record["attempt"] - 1)),
                        _BACKOFF_MAX)
            record["next_retry_at"] = self._wall() + delay

    def _record_success(self, address: str, identity: str) -> None:
        with self._lock:
            if identity:
                self._known_identity[address] = identity
            self._records.pop(address, None)

    # ------------------------------------------------------------ 重连
    def _wait_state(self, address: str, timeout: float) -> str | None:
        deadline = self._clock() + max(0.0, timeout)
        while True:
            try:
                states = self.backend.list_devices()
            except Exception:
                states = {}
            state = states.get(address)
            if state == "device":
                return state
            if self._clock() >= deadline:
                return state
            self._sleep(0.3)

    def reconnect_now(self, address: str, *, timeout: float | None = None
                      ) -> dict:
        """同步执行一次重连并返回结构化结果；用于手动重连和后台任务。"""
        address = (address or "").strip()
        timeout = (float(self.config.connect_timeout)
                   if timeout is None else float(timeout))
        wireless = ":" in address
        detail = ""
        if wireless:
            disconnect = getattr(self.backend, "disconnect", None)
            if callable(disconnect):
                try:
                    disconnect(address)
                    self._sleep(0.2)
                except Exception:
                    pass
            try:
                detail = str(self.backend.connect(
                    address, timeout=timeout) or "")
            except Exception as e:
                detail = f"{type(e).__name__}: {e}"
            state = self._wait_state(address, timeout)
        else:
            try:
                states = self.backend.list_devices()
            except Exception:
                states = {}
            state = states.get(address)
            if state != "device" and state is not None:
                reconnect = getattr(self.backend, "reconnect", None)
                if callable(reconnect):
                    try:
                        detail = str(reconnect("offline") or "")
                    except Exception as e:
                        detail = str(e)
                state = self._wait_state(address, min(3.0, timeout))

        if state != "device":
            if wireless:
                message = detail or f"adb 状态: {state or '未连接'}"
            elif state is None:
                message = "USB 设备不在 adb 列表中，请检查数据线或调试授权"
            else:
                message = (f"USB 设备未就绪（adb 状态: {state}），"
                           "请检查数据线或调试授权")
            self._record_failure(address, message)
            return {"ok": False, "address": address,
                    "state": state or "offline", "identity": "",
                    "message": message}

        try:
            identity = self.backend.read_identity(address) or ""
        except Exception as e:
            message = f"无法读取设备身份: {e}"
            self._record_failure(address, message)
            return {"ok": False, "address": address, "state": "unknown",
                    "identity": "", "message": message}
        expected = self.known_identity(address)
        if expected and identity and identity != expected:
            message = f"地址上的设备身份 {identity} 与登记身份 {expected} 不一致"
            self._record_failure(address, message, conflict=True)
            return {"ok": False, "address": address,
                    "state": "identity_conflict", "identity": identity,
                    "message": message}
        self._record_success(address, identity)
        return {"ok": True, "address": address, "state": "online",
                "identity": identity, "message": "已重新连接"}

    def trigger(self, address: str) -> None:
        """立即安排一次后台重连（手动登记/修改地址后调用）。"""
        address = (address or "").strip()
        if not address:
            return
        with self._lock:
            record = self._records.get(address)
            if record is not None:
                record["next_retry_at"] = 0
                record["conflict"] = False
        self._tick()

    # ------------------------------------------------------------ 后台周期
    def _tick(self) -> None:
        addresses = list(self.client.device_addresses())
        if not addresses:
            return
        try:
            states = dict(self.backend.list_devices())
        except Exception:
            return
        now_wall = self._wall()
        for address in addresses:
            state = states.get(address)
            with self._lock:
                record = self._records.get(address)
                if state == "device":
                    if record is not None and not record.get("conflict"):
                        self._records.pop(address, None)
                    continue
                if record is not None and record.get("conflict"):
                    continue
                if record is not None and record.get("active"):
                    continue
                if ":" not in address and state is None:
                    record = self._records.setdefault(address, {
                        "active": False, "attempt": 0, "next_retry_at": None,
                        "last_error": "", "conflict": False,
                    })
                    record["last_error"] = "USB 设备不在 adb 列表中"
                    continue
                next_retry = record.get("next_retry_at") if record else None
                if next_retry is not None and now_wall < next_retry:
                    continue
                if record is None:
                    record = {
                        "active": False, "attempt": 0, "next_retry_at": None,
                        "last_error": "", "conflict": False,
                    }
                    self._records[address] = record
                record["active"] = True
            threading.Thread(
                target=self._background_attempt, args=(address,),
                name=f"device-link-{address}", daemon=True).start()

    def _background_attempt(self, address: str) -> None:
        try:
            result = self.reconnect_now(address)
        except Exception as e:
            message = f"{type(e).__name__}: {e}"
            self._record_failure(address, message)
            result = {"ok": False, "message": message}
        finally:
            with self._lock:
                record = self._records.get(address)
                if record is not None:
                    record["active"] = False
            try:
                self.client._last_inventory = float("-inf")
            except Exception:
                pass
        if result.get("ok"):
            log.info("设备 %s 自动重连成功（%s）", address,
                     result.get("identity") or "身份未登记")
        else:
            log.warning("设备 %s 自动重连失败: %s", address,
                        result.get("message") or "")

    # ------------------------------------------------------------ 快照
    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            result = {}
            for address, record in self._records.items():
                active = bool(record.get("active"))
                conflict = bool(record.get("conflict"))
                state = ("identity_conflict" if conflict
                         else ("reconnecting" if active else "offline"))
                result[address] = {
                    "state": state,
                    "active": active,
                    "attempt": int(record.get("attempt") or 0),
                    "next_retry_at": record.get("next_retry_at"),
                    "last_error": record.get("last_error") or "",
                }
            return result
