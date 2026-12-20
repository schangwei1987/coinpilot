# -*- coding: utf-8 -*-
"""代理连接使用的 JSON 行协议传输。

每条消息一行 UTF-8 JSON。消息结构由上层协议校验；这里只负责分帧、
长度限制和信封基本字段。传输可以套在 TLS socket 上，后续 WebSocket
实现也只需替换这一层。
"""
from __future__ import annotations

import json
import socket
import threading
from typing import Any

from .agent import PROTOCOL_VERSION

# 截图以 base64 随消息返回，上限比普通控制消息宽。
MAX_MESSAGE_BYTES = 4 * 1024 * 1024


class WireError(ValueError):
    """消息超过大小限制、不是合法 JSON 或信封字段错误。"""


def make_message(kind: str, payload: dict[str, Any] | None = None, *,
                 request_id: str | None = None,
                 reply_to: str | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {
        "protocol": PROTOCOL_VERSION,
        "type": kind,
        "payload": dict(payload or {}),
    }
    if request_id is not None:
        message["request_id"] = request_id
    if reply_to is not None:
        message["reply_to"] = reply_to
    return message


def validate_message(message: Any) -> dict[str, Any]:
    if not isinstance(message, dict):
        raise WireError("消息必须是 JSON 对象")
    protocol = message.get("protocol")
    if isinstance(protocol, bool) or protocol != PROTOCOL_VERSION:
        raise WireError(
            f"不支持的协议版本 {protocol!r}（当前 {PROTOCOL_VERSION}）")
    kind = message.get("type")
    if not isinstance(kind, str) or not kind:
        raise WireError("消息缺少 type")
    payload = message.get("payload", {})
    if not isinstance(payload, dict):
        raise WireError("消息 payload 必须是对象")
    for key in ("request_id", "reply_to"):
        value = message.get(key)
        if value is not None and not isinstance(value, str):
            raise WireError(f"消息 {key} 必须是字符串")
    return message


def enable_keepalive(sock: socket.socket, *, idle: int = 30,
                     interval: int = 10, count: int = 3) -> None:
    """开启 TCP keepalive，让半开连接（对端已消失但没有 FIN/RST）能被发现。"""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError:
        return
    if hasattr(socket, "SIO_KEEPALIVE_VALS") and hasattr(sock, "ioctl"):
        try:
            sock.ioctl(socket.SIO_KEEPALIVE_VALS,
                       (1, int(idle * 1000), int(interval * 1000)))
            return
        except OSError:
            pass
    for name, value in (("TCP_KEEPIDLE", idle),
                        ("TCP_KEEPINTVL", interval),
                        ("TCP_KEEPCNT", count)):
        option = getattr(socket, name, None)
        if option is None:
            continue
        try:
            sock.setsockopt(socket.IPPROTO_TCP, option, int(value))
        except OSError:
            pass


class JsonLineSocket:
    """在已连接的 socket 上收发 JSON 行消息，发送线程安全。"""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        enable_keepalive(sock)
        self._reader = sock.makefile("rb")
        self._send_lock = threading.Lock()
        self._closed = False

    def settimeout(self, seconds: float | None) -> None:
        self.sock.settimeout(seconds)

    def send(self, message: dict[str, Any]) -> None:
        validate_message(message)
        data = json.dumps(message, ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8") + b"\n"
        if len(data) > MAX_MESSAGE_BYTES:
            raise WireError("发送消息超过大小限制")
        with self._send_lock:
            if self._closed:
                raise ConnectionError("连接已关闭")
            try:
                self.sock.sendall(data)
            except OSError as e:
                raise ConnectionError(f"发送失败: {e}") from e

    def recv(self) -> dict[str, Any] | None:
        """读取一条消息；对端正常关闭返回 None。"""
        if self._closed:
            return None
        try:
            line = self._reader.readline(MAX_MESSAGE_BYTES + 2)
        except (OSError, ValueError) as e:
            raise ConnectionError(f"读取失败: {e}") from e
        if not line:
            return None
        if len(line) > MAX_MESSAGE_BYTES + 1 or not line.endswith(b"\n"):
            raise WireError("接收消息超过大小限制或缺少换行")
        try:
            message = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise WireError(f"消息不是合法 JSON: {e}") from e
        return validate_message(message)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._reader.close()
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
