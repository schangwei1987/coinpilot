# -*- coding: utf-8 -*-
"""代理出站连接：握手、心跳、设备清单和配对响应。"""
from __future__ import annotations

import base64
import json
import logging
import os
import socket
import ssl
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..contracts import agent as proto
from ..contracts.wire import JsonLineSocket, make_message
from . import AGENT_VERSION
from .adb import AdbutilsBackend, InventoryCollector, PairResult
from .config import AgentConfig
from .device_control import DeviceController
from .device_link import DeviceLinkSupervisor
from .jobs import AgentJobManager, JobStartError
from .screen import AgentScreenManager, ScreenError

log = logging.getLogger(__name__)


class AgentClientError(RuntimeError):
    pass


class AgentAuthError(AgentClientError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class AgentRemoteError(AgentClientError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class AgentServerMismatch(AgentClientError):
    """服务端标识变化，代理必须停止而不是连接另一个控制面。"""


@dataclass
class _Pending:
    event: threading.Event
    message: dict | None = None
    error: Exception | None = None


class AgentClient:
    def __init__(self, config: AgentConfig, backend=None, *,
                 socket_factory=None, ssl_context=None,
                 monotonic=time.monotonic):
        self.config = config
        self.backend = backend or AdbutilsBackend(config.adb_path)
        self.jobs = AgentJobManager(self, config, self.backend)
        self.screens = AgentScreenManager(self, config, self.backend)
        self.device_controls = DeviceController(self.backend)
        self.device_links = DeviceLinkSupervisor(self, self.backend, config)
        self._capabilities_cache: dict | None = None
        self._socket_factory = socket_factory or socket.create_connection
        self._ssl_context = ssl_context
        self._monotonic = monotonic
        self._wire: JsonLineSocket | None = None
        self._reader: threading.Thread | None = None
        self._lock = threading.Lock()
        self._pending: dict[str, _Pending] = {}
        self._closing = False
        self.bound_server_id: str | None = config.server_id
        self.heartbeat_interval = float(config.heartbeat_interval)
        self.inventory_interval = float(config.inventory_interval)
        self.last_inventory_results: list[dict] = []
        self._last_inventory = float("-inf")
        self._last_heartbeat = float("-inf")
        self._last_inbound = float("-inf")
        self._device_registry_lock = threading.Lock()
        (self._registered_devices, self._disabled_devices,
         self._control_disabled) = self._load_device_registry()

    def capabilities(self) -> dict:
        if self._capabilities_cache is None:
            try:
                from ..tasks.catalog import build_catalog
                catalog_version = str(build_catalog()["version"])
            except Exception:
                catalog_version = ""
            self._capabilities_cache = {
                "inventory": True,
                "pair": True,
                "jobs": True,
                "logs": True,
                "screenshot": True,
                "screen": True,
                "device_management": True,
                "device_control": True,
                "device_apps": True,
                "device_disable": True,
                "attachments": True,
                "catalog_version": catalog_version,
            }
        return dict(self._capabilities_cache)

    # ------------------------------------------------------------ 连接
    @property
    def connected(self) -> bool:
        with self._lock:
            return self._wire is not None

    def _open_wire(self) -> JsonLineSocket:
        host = self.config.server_host
        loopback = host in ("127.0.0.1", "localhost", "::1")
        if self.config.tls_ca_file:
            context = self._ssl_context
            if context is None:
                context = ssl.create_default_context(
                    cafile=self.config.tls_ca_file)
            sock = self._socket_factory(
                (host, self.config.server_port),
                timeout=self.config.connect_timeout)
            sock = context.wrap_socket(sock, server_hostname=host)
        else:
            if not loopback and not self.config.allow_insecure:
                raise AgentClientError(
                    "非本机连接必须启用 TLS；如需明文请显式配置 allow_insecure")
            sock = self._socket_factory(
                (host, self.config.server_port),
                timeout=self.config.connect_timeout)
        return JsonLineSocket(sock)

    def connect(self) -> dict:
        """完成认证握手并启动读线程；返回 hello_ok 负载。"""
        with self._lock:
            if self._wire is not None:
                raise AgentClientError("代理已经连接")
            self._closing = False
        wire = self._open_wire()
        wire.settimeout(self.config.request_timeout)
        request_id = uuid.uuid4().hex
        try:
            wire.send(make_message("hello", {
                "agent_id": self.config.agent_id,
                "token": self.config.token,
                "agent_version": AGENT_VERSION,
                "protocol_version": proto.PROTOCOL_VERSION,
                "capabilities": self.capabilities(),
                "server_id": self.bound_server_id,
            }, request_id=request_id))
            response = self._read_handshake_reply(wire, request_id)
        except Exception:
            wire.close()
            raise
        if response.get("type") == "error":
            payload = response.get("payload") or {}
            wire.close()
            code = str(payload.get("code") or proto.ERR_BAD_MESSAGE)
            raise AgentAuthError(code, str(payload.get("message") or ""))
        if response.get("type") != "hello_ok":
            wire.close()
            raise AgentClientError("握手响应类型错误")
        payload = response.get("payload") or {}
        server_id = payload.get("server_id")
        if not isinstance(server_id, str) or not server_id:
            wire.close()
            raise AgentClientError("服务端缺少 server_id")
        if self.bound_server_id and self.bound_server_id != server_id:
            wire.close()
            raise AgentServerMismatch(
                f"控制面标识变化: {self.bound_server_id} -> {server_id}")
        self.bound_server_id = server_id
        for key in ("heartbeat_interval", "inventory_interval"):
            value = payload.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) \
                    and value > 0:
                setattr(self, key, float(value))
        wire.settimeout(None)
        with self._lock:
            self._wire = wire
        self._reader = threading.Thread(
            target=self._reader_loop, args=(wire,),
            name="agent-reader", daemon=True)
        self._reader.start()
        self._last_inventory = float("-inf")
        self._last_heartbeat = float("-inf")
        self._last_inbound = self._monotonic()
        log.info("已连接控制面 %s:%d（代理 %s）", self.config.server_host,
                 self.config.server_port, self.config.agent_id)
        return payload

    @staticmethod
    def _read_handshake_reply(wire: JsonLineSocket,
                              request_id: str) -> dict:
        while True:
            message = wire.recv()
            if message is None:
                raise ConnectionError("控制面在握手期间关闭连接")
            if message.get("reply_to") == request_id:
                return message

    def _reader_loop(self, wire: JsonLineSocket) -> None:
        error: Exception | None = None
        try:
            while True:
                message = wire.recv()
                if message is None:
                    break
                self._last_inbound = self._monotonic()
                kind = message.get("type")
                if kind == "pair_request":
                    threading.Thread(
                        target=self._handle_pair_request,
                        args=(wire, message), daemon=True).start()
                elif kind == "device_add":
                    threading.Thread(
                        target=self._handle_device_add,
                        args=(wire, message), daemon=True).start()
                elif kind == "device_reconnect":
                    threading.Thread(
                        target=self._handle_device_reconnect,
                        args=(wire, message), daemon=True).start()
                elif kind == "device_control":
                    threading.Thread(
                        target=self._handle_device_control,
                        args=(wire, message), daemon=True).start()
                elif kind == "device_registry_sync":
                    threading.Thread(
                        target=self._handle_device_registry_sync,
                        args=(message,), daemon=True).start()
                elif kind == "job_start":
                    threading.Thread(
                        target=self._handle_job_start,
                        args=(wire, message), daemon=True).start()
                elif kind == "job_cancel":
                    threading.Thread(
                        target=self._handle_job_cancel,
                        args=(wire, message), daemon=True).start()
                elif kind == "screenshot_request":
                    threading.Thread(
                        target=self._handle_screenshot_request,
                        args=(wire, message), daemon=True).start()
                elif kind == "screen_start":
                    threading.Thread(
                        target=self._handle_screen_start,
                        args=(wire, message), daemon=True).start()
                elif kind == "screen_stop":
                    threading.Thread(
                        target=self._handle_screen_stop,
                        args=(wire, message), daemon=True).start()
                elif message.get("reply_to"):
                    self._resolve_reply(message)
        except Exception as e:
            error = e
        finally:
            self._on_disconnected(wire, error)

    def _resolve_reply(self, message: dict) -> None:
        reply_to = message.get("reply_to")
        with self._lock:
            pending = self._pending.pop(reply_to, None)
        if pending is None:
            return
        pending.message = message
        pending.event.set()

    def _fail_pending(self, error: Exception) -> None:
        with self._lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for item in pending:
            item.error = error
            item.event.set()

    def _on_disconnected(self, wire: JsonLineSocket,
                         error: Exception | None) -> None:
        with self._lock:
            current = self._wire is wire
            if current:
                self._wire = None
        wire.close()
        if not current:
            return
        self._fail_pending(error or ConnectionError("与未连接控制面的连接已断开"))

    def close(self) -> None:
        with self._lock:
            self._closing = True
            wire = self._wire
            self._wire = None
        self._fail_pending(ConnectionError("代理连接已关闭"))
        if wire is not None:
            wire.close()
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=2.0)
        self._reader = None

    # ------------------------------------------------------------ 请求
    def _request(self, kind: str, payload: dict, *,
                 timeout: float | None = None) -> dict:
        with self._lock:
            wire = self._wire
            if wire is None:
                raise ConnectionError("代理未连接控制面")
        request_id = uuid.uuid4().hex
        pending = _Pending(threading.Event())
        with self._lock:
            self._pending[request_id] = pending
        try:
            wire.send(make_message(kind, payload, request_id=request_id))
        except Exception:
            with self._lock:
                self._pending.pop(request_id, None)
            raise
        if not pending.event.wait(
                self.config.request_timeout if timeout is None else timeout):
            with self._lock:
                self._pending.pop(request_id, None)
            raise TimeoutError(f"等待控制面响应超时: {kind}")
        if pending.error is not None:
            raise pending.error
        message = pending.message or {}
        if message.get("type") == "error":
            body = message.get("payload") or {}
            raise AgentRemoteError(str(body.get("code") or "error"),
                                   str(body.get("message") or ""))
        return message.get("payload") or {}

    def send_heartbeat(self) -> None:
        with self._lock:
            wire = self._wire
        if wire is None:
            raise ConnectionError("代理未连接控制面")
        wire.send(make_message("heartbeat", {
            "agent_version": AGENT_VERSION,
            "capabilities": self.capabilities(),
        }))

    # ------------------------------------------------------------ 控制面登记设备
    def _device_registry_path(self) -> Path:
        return (Path(self.config.state_root).expanduser().resolve()
                / "control-devices.json")

    def _load_device_registry(
            self) -> tuple[dict[str, str], set[str], set[str]]:
        path = self._device_registry_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, set(), set()
        if not isinstance(data, dict):
            return {}, set(), set()
        items = data.get("devices")
        if not isinstance(items, list):
            items = []
        result: dict[str, str] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            address = item.get("address")
            if not isinstance(address, str) or not address.strip():
                continue
            name = item.get("name")
            result[address.strip()] = name.strip() if isinstance(name, str) else ""
        disabled = self._address_set(data.get("disabled"))
        control_disabled = self._address_set(data.get("control_disabled"))
        return result, disabled, control_disabled

    @staticmethod
    def _address_set(raw) -> set[str]:
        result = set()
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, str) and item.strip():
                    result.add(item.strip())
        return result

    def _save_device_registry(self) -> None:
        path = self._device_registry_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._device_registry_lock:
            payload = {
                "devices": [
                    {"address": address, "name": name}
                    for address, name in sorted(self._registered_devices.items())
                ],
                "disabled": sorted(self._disabled_devices),
                "control_disabled": sorted(self._control_disabled),
            }
        temp = path.with_name(
            f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
        with open(temp, "x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)

    def device_addresses(self) -> list[str]:
        with self._device_registry_lock:
            disabled = (set(self._disabled_devices)
                        | set(self._control_disabled))
            registered = [address for address in self._registered_devices
                          if address not in disabled]
        configured = [address for address in self.config.devices
                      if address not in disabled]
        return list(dict.fromkeys(configured + registered))

    def device_names(self) -> dict[str, str]:
        with self._device_registry_lock:
            return {address: name for address, name in
                    self._registered_devices.items() if name}

    def _connect_address(self, address: str) -> dict:
        """同步尝试连接并核对身份，返回结构化结果。"""
        result = self.device_links.reconnect_now(address)
        self._last_inventory = float("-inf")
        return result

    def _handle_device_add(self, wire: JsonLineSocket,
                           message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        address = payload.get("address")
        name = payload.get("name", "")
        old_address = payload.get("replace_address", "")
        if not isinstance(address, str) or not address.strip():
            self._send_reply(wire, "error", {
                "code": "invalid_request", "message": "address 不能为空",
            }, request_id)
            return
        if not isinstance(name, str):
            name = ""
        if not isinstance(old_address, str):
            old_address = ""
        address = address.strip()
        name = name.strip()
        old_address = old_address.strip()
        with self._device_registry_lock:
            self._disabled_devices.discard(address)
            self._control_disabled.discard(address)
            if old_address and old_address != address:
                self._registered_devices.pop(old_address, None)
                if old_address in self.config.devices:
                    self._disabled_devices.add(old_address)
            previous_name = self._registered_devices.get(address)
            self._registered_devices[address] = name or (previous_name or "")
        try:
            self._save_device_registry()
        except OSError as e:
            self._send_reply(wire, "error", {
                "code": "device_registry_error",
                "message": f"无法保存设备登记: {e}",
            }, request_id)
            return
        self.device_links.reset(address)
        result = self._connect_address(address)
        self._send_reply(wire, "device_added", {
            "ok": True, "address": address, "name": name,
            "connected": bool(result.get("ok")),
            "state": result.get("state", ""),
            "message": result.get("message", ""),
        }, request_id)

    def _handle_device_registry_sync(self, message: dict) -> None:
        """控制面下发已下线/已归档设备地址：停止重连并断开连接。"""
        payload = message.get("payload") or {}
        if not isinstance(payload, dict):
            return
        raw = payload.get("disabled")
        if not isinstance(raw, list):
            return
        addresses = {item.strip() for item in raw
                     if isinstance(item, str) and item.strip()}
        with self._device_registry_lock:
            before = set(self._control_disabled)
            self._control_disabled = addresses
        try:
            self._save_device_registry()
        except OSError as e:
            log.warning("保存下线设备清单失败: %s", e)
        for address in sorted(addresses - before):
            self.device_links.reset(address)
            disconnect = getattr(self.backend, "disconnect", None)
            if callable(disconnect):
                try:
                    disconnect(address)
                except Exception:
                    pass
        for address in sorted(before - addresses):
            self.device_links.reset(address)
            self.device_links.trigger(address)

    def _handle_device_reconnect(self, wire: JsonLineSocket,
                                 message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        address = payload.get("address")
        if not isinstance(address, str) or not address.strip():
            self._send_reply(wire, "error", {
                "code": "invalid_request", "message": "address 不能为空",
            }, request_id)
            return
        address = address.strip()
        result = self._connect_address(address)
        self._send_reply(wire, "device_reconnected", {
            "ok": bool(result.get("ok")),
            "address": address,
            "state": result.get("state", ""),
            "identity": result.get("identity", ""),
            "message": result.get("message", ""),
        }, request_id)

    def _handle_device_control(self, wire: JsonLineSocket,
                               message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        device_id = payload.get("device_id")
        address = payload.get("address")
        action = payload.get("action")
        params = payload.get("params")
        if (not isinstance(device_id, str) or not device_id
                or not isinstance(address, str) or not address
                or not isinstance(action, str) or not action):
            self._send_reply(wire, "error", {
                "code": "invalid_request",
                "message": "控制请求缺少 device_id、address 或 action",
            }, request_id)
            return
        if params is not None and not isinstance(params, dict):
            self._send_reply(wire, "error", {
                "code": "invalid_request", "message": "params 必须是对象",
            }, request_id)
            return
        try:
            states = self.backend.list_devices()
            if states.get(address) != "device":
                self._send_reply(wire, "error", {
                    "code": "device_unavailable", "message": "设备当前不可达",
                }, request_id)
                return
            identity = self.backend.read_identity(address)
            if identity != device_id:
                self._send_reply(wire, "error", {
                    "code": "device_identity_mismatch",
                    "message": "地址上的设备身份与请求不一致",
                }, request_id)
                return
            result = self.device_controls.control(address, action, params or {})
        except Exception as e:
            log.exception("执行设备控制失败")
            self._send_reply(wire, "error", {
                "code": "device_control_failed",
                "message": f"{type(e).__name__}: {e}",
            }, request_id)
        else:
            self._send_reply(wire, "device_control_result", result,
                             request_id)

    def sync_inventory(self) -> list[dict]:
        collector = InventoryCollector(
            self.backend, self.device_addresses(),
            self.config.discover_usb, self.config.connect_timeout,
            names=self.device_names(),
            reconnect_snapshot=self.device_links.snapshot())
        entries = collector.collect()
        self.device_links.note_entries(entries)
        payload = self._request("inventory", {"devices": entries})
        results = payload.get("results")
        if not isinstance(results, list):
            raise AgentClientError("设备清单响应格式错误")
        self.last_inventory_results = results
        for result in results:
            if result.get("outcome") in (
                    proto.INVENTORY_ADDRESS_CONFLICT,
                    proto.INVENTORY_OWNERSHIP_CONFLICT,
                    proto.INVENTORY_INVALID):
                log.warning("设备清单被控制面拒绝: %s", result)
            elif result.get("new_device"):
                log.info("登记新设备 %s（%s）", result.get("device_id"),
                         result.get("address", ""))
        return results

    def _handle_pair_request(self, wire: JsonLineSocket,
                             message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        address = payload.get("address")
        port = payload.get("pairing_port")
        code = payload.get("pairing_code")
        if (not isinstance(address, str) or not address.strip()
                or isinstance(port, bool) or not isinstance(port, int)
                or not isinstance(code, str) or not code.strip()):
            result = PairResult(False, proto.PAIR_FAILED, "配对请求字段无效")
            address = address if isinstance(address, str) else ""
            port = port if isinstance(port, int) else 0
        else:
            try:
                result = self.backend.pair(
                    address.strip(), port, code.strip(),
                    timeout=self.config.request_timeout)
            except Exception as e:
                result = PairResult(False, proto.PAIR_FAILED,
                                    f"{type(e).__name__}: {e}")
        try:
            wire.send(make_message("pair_result", {
                "ok": result.ok,
                "code": result.code,
                "message": result.message,
                "address": address,
                "pairing_port": port,
            }, reply_to=request_id))
        except Exception:
            pass

    def _handle_screenshot_request(self, wire: JsonLineSocket,
                                   message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        device_id = payload.get("device_id")
        address = payload.get("address")
        if (not isinstance(device_id, str) or not device_id
                or not isinstance(address, str) or not address):
            self._send_reply(wire, "error", {
                "code": "invalid_request",
                "message": "截图请求缺少 device_id 或 address",
            }, request_id)
            return
        try:
            states = self.backend.list_devices()
            if states.get(address) != "device":
                self._send_reply(wire, "error", {
                    "code": "device_unavailable",
                    "message": "设备当前不可达",
                }, request_id)
                return
            identity = self.backend.read_identity(address)
            if identity != device_id:
                self._send_reply(wire, "error", {
                    "code": "device_identity_mismatch",
                    "message": "地址上的设备身份与请求不一致",
                }, request_id)
                return
            image, mime_type = self.backend.capture_screenshot(address)
            data = {
                "device_id": device_id,
                "image_base64": base64.b64encode(image).decode("ascii"),
                "mime_type": mime_type,
                "captured_at": datetime.now().astimezone().isoformat(
                    timespec="milliseconds"),
            }
        except Exception as e:
            self._send_reply(wire, "error", {
                "code": "screenshot_failed",
                "message": f"{type(e).__name__}: {e}",
            }, request_id)
        else:
            self._send_reply(wire, "screenshot_result", data, request_id)

    def send_notification(self, kind: str, payload: dict) -> None:
        with self._lock:
            wire = self._wire
        if wire is None:
            raise ConnectionError("代理未连接控制面")
        wire.send(make_message(kind, payload))

    def _handle_screen_start(self, wire: JsonLineSocket,
                             message: dict) -> None:
        request_id = message.get("request_id")
        try:
            result = self.screens.start(message.get("payload") or {})
        except ScreenError as e:
            self._send_reply(wire, "error",
                             {"code": e.code, "message": str(e)}, request_id)
        except Exception as e:
            log.exception("启动实时屏幕失败")
            self._send_reply(wire, "error", {
                "code": "screen_failed",
                "message": f"{type(e).__name__}: {e}",
            }, request_id)
        else:
            self._send_reply(wire, "screen_started", result, request_id)

    def _handle_screen_stop(self, wire: JsonLineSocket,
                            message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        device_id = payload.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            self._send_reply(wire, "error", {
                "code": "invalid_request", "message": "缺少 device_id",
            }, request_id)
            return
        try:
            result = self.screens.stop(device_id)
        except Exception as e:
            self._send_reply(wire, "error", {
                "code": "screen_stop_failed",
                "message": f"{type(e).__name__}: {e}",
            }, request_id)
        else:
            self._send_reply(wire, "screen_stopped", result, request_id)

    def send_log_chunk(self, payload: dict, *,
                       timeout: float | None = None) -> dict:
        return self._request("log_chunk", payload, timeout=timeout)

    def send_job_progress(self, payload: dict, *,
                          timeout: float | None = None) -> dict:
        return self._request("job_progress", payload, timeout=timeout)

    def send_job_result(self, payload: dict, *,
                        timeout: float | None = None) -> dict:
        return self._request("job_result", payload, timeout=timeout)

    def send_attachment(self, payload: dict, *,
                        timeout: float | None = None) -> dict:
        return self._request("attachment_upload", payload, timeout=timeout)

    def renew_attempt(self, attempt_id: str, lease_token: int, *,
                      timeout: float | None = None) -> dict:
        return self._request("attempt_renew", {
            "attempt_id": attempt_id,
            "lease_token": lease_token,
        }, timeout=timeout)

    def _send_reply(self, wire: JsonLineSocket, kind: str, payload: dict,
                    request_id: str | None) -> None:
        try:
            wire.send(make_message(kind, payload, reply_to=request_id))
        except Exception as e:
            log.debug("发送代理响应失败: %s", e)

    def _handle_job_start(self, wire: JsonLineSocket,
                          message: dict) -> None:
        request_id = message.get("request_id")
        try:
            result = self.jobs.start(message.get("payload") or {})
        except JobStartError as e:
            self._send_reply(wire, "error",
                             {"code": e.code, "message": str(e)}, request_id)
        except Exception as e:
            log.exception("启动作业失败")
            self._send_reply(wire, "error", {
                "code": "internal_error",
                "message": f"{type(e).__name__}: {e}",
            }, request_id)
        else:
            self._send_reply(wire, "job_started", result, request_id)

    def _handle_job_cancel(self, wire: JsonLineSocket,
                           message: dict) -> None:
        request_id = message.get("request_id")
        payload = message.get("payload") or {}
        try:
            result = self.jobs.cancel(
                payload.get("attempt_id"), payload.get("reason", ""))
        except JobStartError as e:
            self._send_reply(wire, "error",
                             {"code": e.code, "message": str(e)}, request_id)
        except Exception as e:
            self._send_reply(wire, "error", {
                "code": "internal_error",
                "message": f"{type(e).__name__}: {e}",
            }, request_id)
        else:
            self._send_reply(wire, "job_cancel_ack", result, request_id)

    def _force_disconnect(self, error: Exception) -> None:
        with self._lock:
            wire = self._wire
            self._wire = None
        self._fail_pending(error)
        if wire is not None:
            try:
                wire.close()
            except Exception:
                pass

    def shutdown(self) -> None:
        self.device_links.stop()

    # ------------------------------------------------------------ 周期
    def poll_once(self) -> list[dict]:
        if not self.connected:
            self.connect()
        now = self._monotonic()
        heartbeat_timeout = max(self.heartbeat_interval * 2.5, 5.0)
        if self.connected and now - self._last_inbound > heartbeat_timeout:
            log.warning("超过 %.0f 秒未收到控制面消息，重新建立连接",
                        heartbeat_timeout)
            self._force_disconnect(ConnectionError("控制面心跳超时"))
            raise ConnectionError("控制面心跳超时")
        if now - self._last_inventory >= self.inventory_interval:
            results = self.sync_inventory()
            self._last_inventory = now
        else:
            results = self.last_inventory_results
        if now - self._last_heartbeat >= self.heartbeat_interval:
            self.send_heartbeat()
            self._last_heartbeat = now
        return results

    def run(self, stop_event: threading.Event | None = None,
            reconnect_interval: float = 1.0) -> None:
        stop = stop_event or threading.Event()
        self.device_links.start()
        failures = 0
        while not stop.is_set():
            try:
                self.poll_once()
                failures = 0
            except (AgentServerMismatch, AgentAuthError):
                self.close()
                raise
            except (OSError, ConnectionError, TimeoutError,
                    AgentClientError) as e:
                log.warning("代理连接暂时不可用: %s", e)
                self.close()
                failures += 1
                delay = min(reconnect_interval * (2 ** (failures - 1)), 10.0)
                if stop.wait(delay):
                    break
                continue
            stop.wait(min(0.2, self.inventory_interval))
