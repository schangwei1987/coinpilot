# -*- coding: utf-8 -*-
"""代理配置加载。令牌优先从环境变量或独立文件读取。"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


class AgentConfigError(ValueError):
    """代理配置缺失或格式错误。"""


@dataclass(frozen=True)
class AgentConfig:
    agent_id: str
    token: str
    server_host: str
    server_port: int
    name: str = ""
    server_id: str | None = None
    devices: tuple[str, ...] = ()
    discover_usb: bool = True
    heartbeat_interval: float = 30.0
    inventory_interval: float = 10.0
    connect_timeout: float = 10.0
    request_timeout: float = 30.0
    adb_path: str = "adb"
    tls_ca_file: str | None = None
    allow_insecure: bool = False
    run_root: str = "agent-data/attempts"
    state_root: str = "agent-data/device-state"
    incident_root: str = "agent-data/incidents"
    log_spool_max_lines: int = 20000
    log_spool_max_bytes: int = 16 * 1024 * 1024
    log_chunk_lines: int = 100
    log_flush_interval: float = 0.2
    cancel_grace_seconds: float = 10.0
    lease_renew_interval: float = 10.0
    scrcpy_server_path: str = ""
    scrcpy_version: str = ""
    screen_max_size: int = 1280
    screen_max_fps: int = 15
    screen_bitrate: int = 2_000_000

    def __post_init__(self):
        if not isinstance(self.agent_id, str) or not self.agent_id.strip():
            raise AgentConfigError("agent.id 不能为空")
        if not isinstance(self.token, str) or not self.token.strip():
            raise AgentConfigError("代理令牌不能为空")
        if not isinstance(self.server_host, str) or not self.server_host.strip():
            raise AgentConfigError("control.host 不能为空")
        if (isinstance(self.server_port, bool)
                or not isinstance(self.server_port, int)
                or not (1 <= self.server_port <= 65535)):
            raise AgentConfigError("control.port 必须是 1~65535 的整数")
        if any(not isinstance(item, str) or not item.strip()
               for item in self.devices):
            raise AgentConfigError("agent.devices 必须是非空字符串数组")
        for name in ("heartbeat_interval", "inventory_interval",
                     "connect_timeout", "request_timeout",
                     "log_flush_interval", "cancel_grace_seconds",
                     "lease_renew_interval"):
            value = getattr(self, name)
            if (isinstance(value, bool)
                    or not isinstance(value, (int, float)) or value <= 0):
                raise AgentConfigError(f"{name} 必须是正数")
        for name in ("log_spool_max_lines", "log_spool_max_bytes",
                     "log_chunk_lines", "screen_max_size",
                     "screen_max_fps", "screen_bitrate"):
            value = getattr(self, name)
            if (isinstance(value, bool) or not isinstance(value, int)
                    or value <= 0):
                raise AgentConfigError(f"{name} 必须是正整数")
        for name in ("run_root", "state_root", "incident_root"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name):
                raise AgentConfigError(f"{name} 不能为空")


_ALLOWED_TOP = {"control", "agent"}
_ALLOWED_CONTROL = {"host", "port", "server_id", "ca_file",
                    "allow_insecure"}
_ALLOWED_AGENT = {"id", "name", "devices", "discover_usb",
                  "heartbeat_interval", "inventory_interval",
                  "connect_timeout", "request_timeout", "adb_path",
                  "token", "token_env", "token_file",
                  "run_root", "state_root", "incident_root",
                  "log_spool_max_lines", "log_spool_max_bytes",
                  "log_chunk_lines", "log_flush_interval",
                  "cancel_grace_seconds", "lease_renew_interval",
                  "scrcpy_server_path", "scrcpy_version",
                  "screen_max_size", "screen_max_fps", "screen_bitrate"}


def _check_keys(raw: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise AgentConfigError(
            f"{where} 包含未知字段 {', '.join(unknown)}")


def load_config(path: str | Path) -> AgentConfig:
    config_path = Path(path).expanduser()
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
    except OSError as e:
        raise AgentConfigError(f"无法读取代理配置 {config_path}: {e}") from e
    except tomllib.TOMLDecodeError as e:
        raise AgentConfigError(f"代理配置解析失败: {e}") from e
    if not isinstance(raw, dict):
        raise AgentConfigError("代理配置顶层必须是对象")
    _check_keys(raw, _ALLOWED_TOP, "配置")
    control = raw.get("control")
    agent = raw.get("agent")
    if not isinstance(control, dict):
        raise AgentConfigError("缺少 [control] 配置")
    if not isinstance(agent, dict):
        raise AgentConfigError("缺少 [agent] 配置")
    _check_keys(control, _ALLOWED_CONTROL, "control")
    _check_keys(agent, _ALLOWED_AGENT, "agent")

    token_env = agent.get("token_env") or "COINPILOT_AGENT_TOKEN"
    token = os.environ.get(str(token_env), "")
    if not token and agent.get("token_file"):
        token_path = Path(str(agent["token_file"])).expanduser()
        try:
            token = token_path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise AgentConfigError(f"无法读取令牌文件: {e}") from e
    if not token and isinstance(agent.get("token"), str):
        token = agent["token"].strip()
    if not token:
        raise AgentConfigError(
            f"缺少代理令牌（设置环境变量 {token_env}、token_file 或 token）")

    devices = agent.get("devices", [])
    if not isinstance(devices, list):
        raise AgentConfigError("agent.devices 必须是数组")
    return AgentConfig(
        agent_id=str(agent.get("id", "")).strip(),
        name=str(agent.get("name", "") or "").strip(),
        token=token,
        server_host=str(control.get("host", "")).strip(),
        server_port=control.get("port"),
        server_id=(str(control["server_id"]).strip()
                   if control.get("server_id") else None),
        devices=tuple(item.strip() for item in devices),
        discover_usb=bool(agent.get("discover_usb", True)),
        heartbeat_interval=float(agent.get("heartbeat_interval", 30.0)),
        inventory_interval=float(agent.get("inventory_interval", 10.0)),
        connect_timeout=float(agent.get("connect_timeout", 10.0)),
        request_timeout=float(agent.get("request_timeout", 30.0)),
        adb_path=str(agent.get("adb_path", "adb")),
        tls_ca_file=(str(control["ca_file"])
                     if control.get("ca_file") else None),
        allow_insecure=bool(control.get("allow_insecure", False)),
        run_root=str(agent.get("run_root", "agent-data/attempts")),
        state_root=str(agent.get("state_root", "agent-data/device-state")),
        incident_root=str(agent.get("incident_root", "agent-data/incidents")),
        log_spool_max_lines=int(agent.get("log_spool_max_lines", 20000)),
        log_spool_max_bytes=int(
            agent.get("log_spool_max_bytes", 16 * 1024 * 1024)),
        log_chunk_lines=int(agent.get("log_chunk_lines", 100)),
        log_flush_interval=float(agent.get("log_flush_interval", 0.2)),
        cancel_grace_seconds=float(agent.get("cancel_grace_seconds", 10.0)),
        lease_renew_interval=float(agent.get("lease_renew_interval", 10.0)),
        scrcpy_server_path=str(agent.get("scrcpy_server_path", "") or ""),
        scrcpy_version=str(agent.get("scrcpy_version", "") or ""),
        screen_max_size=int(agent.get("screen_max_size", 1280)),
        screen_max_fps=int(agent.get("screen_max_fps", 15)),
        screen_bitrate=int(agent.get("screen_bitrate", 2_000_000)),
    )
