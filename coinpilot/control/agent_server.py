# -*- coding: utf-8 -*-
"""代理连接服务：握手认证、心跳、设备清单和配对请求。"""
from __future__ import annotations

import logging
import socket
import ssl
import threading
import time
import uuid
from dataclasses import dataclass

from ..contracts import agent as proto
from ..contracts.wire import JsonLineSocket, WireError, make_message
from .auth import verify_token
from .db import connect
from .store import (ControlError, InvalidTransition, LeaseMismatch,
                    NotFoundError, ServerIdentityMismatch)

log = logging.getLogger(__name__)


class AgentOffline(ControlError):
    """目标代理当前没有连接。"""


class AgentRemoteError(ControlError):
    """代理返回了错误响应。"""

    def __init__(self, code: str, message: str):
        super().__init__(message or code)
        self.code = code


@dataclass
class _Pending:
    event: threading.Event
    message: dict | None = None
    error: Exception | None = None


class _AgentConnection:
    def __init__(self, wire: JsonLineSocket, agent_id: str):
        self.wire = wire
        self.agent_id = agent_id
        self.last_received = time.monotonic()
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()
        self._closed = False

    def send(self, message: dict) -> None:
        self.wire.send(message)

    def request(self, kind: str, payload: dict, *,
                timeout: float = 20.0) -> dict:
        request_id = uuid.uuid4().hex
        pending = _Pending(threading.Event())
        with self._lock:
            if self._closed:
                raise ConnectionError("代理连接已关闭")
            self._pending[request_id] = pending
        try:
            self.send(make_message(kind, payload, request_id=request_id))
        except Exception:
            with self._lock:
                self._pending.pop(request_id, None)
            raise
        if not pending.event.wait(timeout):
            with self._lock:
                self._pending.pop(request_id, None)
            raise TimeoutError("等待代理响应超时")
        if pending.error is not None:
            raise pending.error
        message = pending.message or {}
        if message.get("type") == "error":
            body = message.get("payload") or {}
            raise AgentRemoteError(str(body.get("code") or "error"),
                                   str(body.get("message") or ""))
        return message.get("payload") or {}

    def resolve_reply(self, message: dict) -> bool:
        reply_to = message.get("reply_to")
        if not reply_to:
            return False
        with self._lock:
            pending = self._pending.pop(reply_to, None)
        if pending is None:
            return False
        pending.message = message
        pending.event.set()
        return True

    def fail_pending(self, error: Exception) -> None:
        with self._lock:
            pending = list(self._pending.values())
            self._pending.clear()
        for item in pending:
            item.error = error
            item.event.set()

    def close(self, error: Exception | None = None) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.fail_pending(error or ConnectionError("代理连接已关闭"))
        self.wire.close()


class AgentServer:
    """监听代理的出站连接，每个连接一个处理线程。"""

    def __init__(self, store, host: str = "127.0.0.1", port: int = 0, *,
                 ssl_context: ssl.SSLContext | None = None,
                 handshake_timeout: float = 10.0,
                 heartbeat_interval: float = proto.DEFAULT_HEARTBEAT_SECONDS,
                 inventory_interval: float = proto.DEFAULT_INVENTORY_SECONDS,
                 log_store=None, job_result_handler=None,
                 attempt_renew_handler=None, screen_handler=None,
                 attachment_store=None, agent_connected_handler=None,
                 inventory_handler=None):
        self.store = store
        self.log_store = log_store
        self.attachment_store = attachment_store
        self.job_result_handler = job_result_handler
        self.attempt_renew_handler = attempt_renew_handler
        self.screen_handler = screen_handler
        self.agent_connected_handler = agent_connected_handler
        self.inventory_handler = inventory_handler
        self._job_results: dict[str, dict] = {}
        self.host = host
        self.port = port
        self.ssl_context = ssl_context
        self.handshake_timeout = float(handshake_timeout)
        self.heartbeat_interval = float(heartbeat_interval)
        self.inventory_interval = float(inventory_interval)
        self._listener: socket.socket | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._connections: dict[str, _AgentConnection] = {}
        self._threads: set[threading.Thread] = set()
        self._accept_thread: threading.Thread | None = None
        self._monitor_thread: threading.Thread | None = None
        self.heartbeat_timeout = max(float(heartbeat_interval) * 3.0, 5.0)
        self.server_id = store.get_or_create_server_id()

    def start(self) -> "AgentServer":
        if self._listener is not None:
            raise ControlError("代理服务已经启动")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((self.host, self.port))
        listener.listen(32)
        listener.settimeout(0.5)
        self._listener = listener
        self.port = listener.getsockname()[1]
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="agent-accept", daemon=True)
        self._accept_thread.start()
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop, name="agent-monitor", daemon=True)
        self._monitor_thread.start()
        return self

    def _monitor_loop(self) -> None:
        while not self._stop.wait(1.0):
            now = time.monotonic()
            with self._lock:
                conns = list(self._connections.values())
            for conn in conns:
                if now - conn.last_received <= self.heartbeat_timeout:
                    continue
                log.warning("代理 %s 心跳超时（%.0f 秒无消息），关闭连接",
                            conn.agent_id, now - conn.last_received)
                conn.close(ConnectionError("代理心跳超时"))

    def stop(self) -> None:
        self._stop.set()
        listener = self._listener
        self._listener = None
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        with self._lock:
            conns = list(self._connections.values())
            self._connections.clear()
        for conn in conns:
            conn.close(ConnectionError("代理服务已停止"))
        if self._accept_thread is not None:
            self._accept_thread.join(timeout=2.0)
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=2.0)
        self._monitor_thread = None
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(timeout=2.0)

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.stop()

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            listener = self._listener
            if listener is None:
                break
            try:
                sock, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                continue
            thread = threading.Thread(
                target=self._handle_socket, args=(sock,),
                name="agent-conn", daemon=True)
            with self._lock:
                self._threads.add(thread)
            thread.start()

    def _send_error(self, wire: JsonLineSocket, code: str, message: str,
                    reply_to: str | None = None) -> None:
        try:
            wire.send(make_message(
                "error", {"code": code, "message": message},
                reply_to=reply_to))
        except Exception:
            pass

    def _handle_socket(self, sock: socket.socket) -> None:
        thread = threading.current_thread()
        agent_id: str | None = None
        conn: _AgentConnection | None = None
        wire: JsonLineSocket | None = None
        try:
            if self.ssl_context is not None:
                sock = self.ssl_context.wrap_socket(sock, server_side=True)
            sock.settimeout(self.handshake_timeout)
            wire = JsonLineSocket(sock)
            first = wire.recv()
            if first is None:
                return
            request_id = first.get("request_id")
            if first.get("type") != "hello":
                self._send_error(wire, proto.ERR_BAD_MESSAGE,
                                 "第一条消息必须是 hello", request_id)
                return
            payload = first.get("payload") or {}
            agent_id = payload.get("agent_id")
            token = payload.get("token")
            if not isinstance(agent_id, str) or not isinstance(token, str):
                self._send_error(wire, proto.ERR_BAD_MESSAGE,
                                 "hello 缺少 agent_id 或 token", request_id)
                return
            protocol_version = payload.get("protocol_version")
            compatible_versions = {
                max(1, proto.PROTOCOL_VERSION - 1), proto.PROTOCOL_VERSION}
            if (protocol_version is not None
                    and protocol_version not in compatible_versions):
                self._send_error(wire, proto.ERR_PROTOCOL_MISMATCH,
                                 "代理协议版本不匹配", request_id)
                return
            try:
                agent = self.store.get_agent(agent_id)
            except NotFoundError:
                self._send_error(wire, proto.ERR_UNKNOWN_AGENT,
                                 "未知代理", request_id)
                return
            if agent.get("token_revoked_at"):
                self._send_error(wire, proto.ERR_TOKEN_REVOKED,
                                 "代理令牌已撤销", request_id)
                return
            if not verify_token(token, agent.get("token_hash") or ""):
                self._send_error(wire, proto.ERR_AUTH_FAILED,
                                 "代理认证失败", request_id)
                return
            expected = payload.get("server_id")
            if expected and expected != self.server_id:
                self._send_error(wire, proto.ERR_SERVER_MISMATCH,
                                 "控制面标识不一致", request_id)
                return
            try:
                self.store.bind_agent_server(agent_id, self.server_id)
            except ServerIdentityMismatch as e:
                self._send_error(wire, proto.ERR_SERVER_MISMATCH,
                                 str(e), request_id)
                return

            version = payload.get("agent_version")
            capabilities = payload.get("capabilities")
            self.store.update_agent_heartbeat(
                agent_id,
                version=version if isinstance(version, str) else None,
                protocol_version=proto.PROTOCOL_VERSION,
                capabilities=(capabilities
                              if isinstance(capabilities, dict) else None),
                status="online")
            wire.send(make_message(
                "hello_ok", {
                    "agent_id": agent_id,
                    "server_id": self.server_id,
                    "protocol_version": proto.PROTOCOL_VERSION,
                    "heartbeat_interval": self.heartbeat_interval,
                    "inventory_interval": self.inventory_interval,
                }, reply_to=request_id))
            wire.settimeout(None)

            conn = _AgentConnection(wire, agent_id)
            with self._lock:
                old = self._connections.get(agent_id)
                self._connections[agent_id] = conn
            if old is not None:
                old.close(ConnectionError("同一代理建立了新连接"))
            if self.agent_connected_handler is not None:
                try:
                    self.agent_connected_handler(agent_id)
                except Exception:
                    log.exception("代理连接回调处理失败")
            try:
                self.sync_disabled_devices(agent_id)
            except Exception:
                log.exception("同步下线设备清单失败")

            while not self._stop.is_set():
                try:
                    message = wire.recv()
                except WireError as e:
                    self._send_error(wire, proto.ERR_BAD_MESSAGE, str(e))
                    break
                if message is None:
                    break
                conn.last_received = time.monotonic()
                kind = message.get("type")
                request_id = message.get("request_id")
                payload = message.get("payload") or {}
                if message.get("reply_to") and conn.resolve_reply(message):
                    continue
                if kind == "heartbeat":
                    agent = self.store.get_agent(agent_id)
                    if agent.get("token_revoked_at"):
                        self._send_error(wire, proto.ERR_TOKEN_REVOKED,
                                         "代理令牌已撤销", request_id)
                        break
                    self.store.update_agent_heartbeat(
                        agent_id,
                        version=(payload.get("agent_version")
                                 if isinstance(payload.get("agent_version"), str)
                                 else None),
                        capabilities=(payload.get("capabilities")
                                      if isinstance(payload.get("capabilities"),
                                                     dict) else None),
                        status="online")
                    wire.send(make_message("heartbeat_ok", {
                        "server_id": self.server_id,
                    }, reply_to=request_id))
                elif kind == "inventory":
                    entries = payload.get("devices")
                    if not isinstance(entries, list):
                        self._send_error(wire, proto.ERR_BAD_MESSAGE,
                                         "devices 必须是数组", request_id)
                        continue
                    results = self.store.apply_inventory(agent_id, entries)
                    if self.inventory_handler is not None:
                        try:
                            self.inventory_handler(agent_id, results)
                        except Exception:
                            log.exception("处理设备清单回调失败")
                    wire.send(make_message("inventory_result", {
                        "server_id": self.server_id,
                        "results": results,
                    }, reply_to=request_id))
                elif kind == "attempt_renew":
                    if self.attempt_renew_handler is None:
                        self._send_error(wire, "lease_unavailable",
                                         "控制面未配置租约处理", request_id)
                        continue
                    try:
                        renewed = self.attempt_renew_handler(
                            agent_id, payload)
                    except LeaseMismatch as e:
                        self._send_error(wire, "lease_mismatch", str(e),
                                         request_id)
                        continue
                    except InvalidTransition as e:
                        self._send_error(wire, "invalid_transition", str(e),
                                         request_id)
                        continue
                    except NotFoundError as e:
                        self._send_error(wire, "not_found", str(e),
                                         request_id)
                        continue
                    except ControlError as e:
                        self._send_error(wire, "renew_failed", str(e),
                                         request_id)
                        continue
                    wire.send(make_message("attempt_renew_ack", renewed,
                                           reply_to=request_id))
                elif kind in ("screen_frame", "screen_end"):
                    if self.screen_handler is not None:
                        try:
                            self.screen_handler(agent_id, kind, payload)
                        except Exception:
                            log.exception("处理实时屏幕事件失败")
                elif kind == "log_chunk":
                    if self.log_store is None:
                        self._send_error(
                            wire, "log_store_unavailable",
                            "控制面未配置日志存储", request_id)
                        continue
                    try:
                        ack = self.log_store.accept_chunk(agent_id, payload)
                    except (ControlError, ValueError) as e:
                        self._send_error(wire, "bad_log_chunk", str(e),
                                         request_id)
                        continue
                    wire.send(make_message("log_ack", {
                        "attempt_id": ack["attempt_id"],
                        "acked_seq": ack["acked_seq"],
                    }, reply_to=request_id))
                elif kind == "job_progress":
                    try:
                        self.store.record_attempt_progress(agent_id, payload)
                    except (ControlError, ValueError) as e:
                        self._send_error(wire, "bad_progress", str(e),
                                         request_id)
                        continue
                    wire.send(make_message("job_progress_ack", {
                        "attempt_id": payload.get("attempt_id"),
                    }, reply_to=request_id))
                elif kind == "attachment_upload":
                    if self.attachment_store is None:
                        self._send_error(
                            wire, "attachment_store_unavailable",
                            "控制面未配置附件存储", request_id)
                        continue
                    attempt_id = payload.get("attempt_id")
                    if not isinstance(attempt_id, str) or not attempt_id.strip():
                        self._send_error(
                            wire, "bad_attachment",
                            "attempt_id 不能为空", request_id)
                        continue
                    try:
                        ack = self.attachment_store.accept(
                            agent_id, payload)
                    except NotFoundError as e:
                        self._send_error(wire, "not_found", str(e),
                                         request_id)
                        continue
                    except ControlError as e:
                        self._send_error(wire, "bad_attachment", str(e),
                                         request_id)
                        continue
                    except ValueError as e:
                        self._send_error(wire, "bad_attachment", str(e),
                                         request_id)
                        continue
                    wire.send(make_message(
                        "attachment_ack", ack, reply_to=request_id))
                elif kind == "job_result":
                    try:
                        if self.job_result_handler is not None:
                            self.job_result_handler(agent_id, payload)
                        attempt_id = payload.get("attempt_id")
                        if isinstance(attempt_id, str):
                            with self._lock:
                                self._job_results[attempt_id] = dict(payload)
                    except LeaseMismatch as e:
                        self._send_error(wire, "lease_mismatch", str(e),
                                         request_id)
                        continue
                    except InvalidTransition as e:
                        self._send_error(wire, "invalid_transition", str(e),
                                         request_id)
                        continue
                    except NotFoundError as e:
                        self._send_error(wire, "not_found", str(e),
                                         request_id)
                        continue
                    except Exception as e:
                        log.exception("处理作业结果失败")
                        self._send_error(wire, "job_result_failed", str(e),
                                         request_id)
                        continue
                    wire.send(make_message("job_result_ack", {
                        "attempt_id": payload.get("attempt_id"),
                    }, reply_to=request_id))
                else:
                    self._send_error(wire, proto.ERR_BAD_MESSAGE,
                                     f"不支持的消息类型: {kind}", request_id)
        except (WireError, ConnectionError, OSError, ssl.SSLError) as e:
            log.debug("代理连接结束: %s", e)
        except Exception:
            log.exception("处理代理连接时发生异常")
        finally:
            if conn is not None:
                conn.close()
                with self._lock:
                    current = self._connections.get(conn.agent_id)
                    if current is conn:
                        self._connections.pop(conn.agent_id, None)
                        current_removed = True
                    else:
                        current_removed = False
                if current_removed:
                    try:
                        self.store.mark_agent_offline(conn.agent_id)
                    except Exception:
                        log.exception("标记代理离线失败")
            elif wire is not None:
                wire.close()
            elif sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            with self._lock:
                self._threads.discard(thread)

    def _connection(self, agent_id: str) -> _AgentConnection:
        with self._lock:
            conn = self._connections.get(agent_id)
        if conn is None:
            raise AgentOffline(f"代理 {agent_id} 当前未连接")
        return conn

    def is_connected(self, agent_id: str) -> bool:
        with self._lock:
            return agent_id in self._connections

    def connected_agent_ids(self) -> list[str]:
        with self._lock:
            return list(self._connections)

    def request_pair(self, agent_id: str, address: str, pairing_port: int,
                     pairing_code: str, *, timeout: float = 25.0
                     ) -> dict:
        if not isinstance(address, str) or not address.strip():
            raise ControlError("address 不能为空")
        if (isinstance(pairing_port, bool)
                or not isinstance(pairing_port, int)
                or not (1 <= pairing_port <= 65535)):
            raise ControlError("pairing_port 必须是 1~65535 的整数")
        if not isinstance(pairing_code, str) or not pairing_code.strip():
            raise ControlError("pairing_code 不能为空")
        conn = self._connection(agent_id)
        return conn.request("pair_request", {
            "address": address.strip(),
            "pairing_port": pairing_port,
            "pairing_code": pairing_code.strip(),
        }, timeout=timeout)

    def sync_disabled_devices(self, agent_id: str) -> bool:
        """把该代理名下已下线/已归档设备的地址同步给代理，让它停止重连。

        同一地址上仍有在线（未归档未下线）设备时不下发为禁用。
        """
        with self._lock:
            conn = self._connections.get(agent_id)
        if conn is None:
            return False
        devices = self.store.list_devices(include_archived=True)
        active_addresses = {
            d["address"] for d in devices
            if d.get("agent_id") == agent_id and d.get("address")
            and not d.get("disabled_at") and not d.get("archived_at")
        }
        disabled = sorted({
            d["address"] for d in devices
            if d.get("agent_id") == agent_id and d.get("address")
            and (d.get("disabled_at") or d.get("archived_at"))
            and d["address"] not in active_addresses
        })
        try:
            conn.send(make_message("device_registry_sync", {
                "disabled": disabled,
            }))
            return True
        except Exception:
            log.warning("向代理 %s 同步下线设备失败", agent_id, exc_info=True)
            return False

    def add_device(self, agent_id: str, address: str, *, name: str = "",
                   replace_address: str = "", timeout: float = 12.0) -> dict:
        if not isinstance(address, str) or not address.strip():
            raise ControlError("address 不能为空")
        if not isinstance(name, str):
            raise ControlError("name 必须是字符串")
        if not isinstance(replace_address, str):
            raise ControlError("replace_address 必须是字符串")
        conn = self._connection(agent_id)
        return conn.request("device_add", {
            "address": address.strip(),
            "name": name.strip(),
            "replace_address": replace_address.strip(),
        }, timeout=timeout)

    def reconnect_device(self, agent_id: str, address: str, *,
                         timeout: float = 15.0) -> dict:
        if not isinstance(address, str) or not address.strip():
            raise ControlError("address 不能为空")
        conn = self._connection(agent_id)
        return conn.request("device_reconnect", {
            "address": address.strip(),
        }, timeout=timeout)

    def control_device(self, agent_id: str, payload: dict, *,
                       timeout: float = 15.0) -> dict:
        if not isinstance(payload, dict):
            raise ControlError("控制请求必须是对象")
        conn = self._connection(agent_id)
        return conn.request("device_control", payload, timeout=timeout)

    def start_job(self, agent_id: str, payload: dict,
                  *, timeout: float = 15.0) -> dict:
        conn = self._connection(agent_id)
        return conn.request("job_start", payload, timeout=timeout)

    def cancel_job(self, agent_id: str, attempt_id: str, *,
                   reason: str = "", timeout: float = 10.0) -> dict:
        conn = self._connection(agent_id)
        return conn.request("job_cancel", {
            "attempt_id": attempt_id,
            "reason": reason,
        }, timeout=timeout)

    def capture_screenshot(self, agent_id: str, device_id: str,
                           address: str, *, timeout: float = 10.0) -> dict:
        if not isinstance(device_id, str) or not device_id.strip():
            raise ControlError("device_id 不能为空")
        if not isinstance(address, str) or not address.strip():
            raise ControlError("address 不能为空")
        conn = self._connection(agent_id)
        return conn.request("screenshot_request", {
            "device_id": device_id.strip(),
            "address": address.strip(),
        }, timeout=timeout)

    def start_screen(self, agent_id: str, payload: dict, *,
                     timeout: float = 12.0) -> dict:
        conn = self._connection(agent_id)
        return conn.request("screen_start", payload, timeout=timeout)

    def stop_screen(self, agent_id: str, device_id: str, *,
                    timeout: float = 5.0) -> dict:
        conn = self._connection(agent_id)
        return conn.request("screen_stop", {
            "device_id": device_id,
        }, timeout=timeout)

    def get_job_result(self, attempt_id: str) -> dict | None:
        with self._lock:
            result = self._job_results.get(attempt_id)
            return dict(result) if result is not None else None
