# -*- coding: utf-8 -*-
"""adb 设备接入、稳定身份读取和配对。"""
from __future__ import annotations

import io
import os
import subprocess
from dataclasses import dataclass

from ..contracts import agent as proto


@dataclass(frozen=True)
class PairResult:
    ok: bool
    code: str
    message: str = ""


def _valid_identity(value: str) -> bool:
    text = (value or "").strip()
    if len(text) < 4:
        return False
    return text.lower() not in {
        "unknown", "null", "none", "0123456789abcdef",
        "0000000000000000", "00000000",
    }


def _pair_host(address: str) -> str:
    text = address.strip()
    if text.startswith("["):
        end = text.find("]")
        if end > 0:
            return text[1:end]
    if text.count(":") == 1:
        host, _, port = text.rpartition(":")
        if port.isdigit():
            return host
    return text


def classify_pair_output(returncode: int, output: str, *,
                         timed_out: bool = False) -> PairResult:
    """把 adb pair 的输出归类为稳定的结果码。"""
    text = (output or "").strip()
    lower = text.lower()
    if timed_out:
        return PairResult(False, proto.PAIR_TIMEOUT, text or "配对超时")
    if "successfully paired" in lower or (
            returncode == 0 and "paired" in lower and "not" not in lower):
        return PairResult(True, proto.PAIR_OK, text)
    if ("wrong password" in lower or "invalid" in lower
            or "mismatch" in lower or "incorrect" in lower):
        return PairResult(False, proto.PAIR_CODE_INVALID, text)
    if ("refused" in lower or "cannot connect" in lower
            or "failed to connect" in lower or "unable to connect" in lower
            or "no route to host" in lower):
        return PairResult(False, proto.PAIR_REFUSED, text)
    if "timed out" in lower or "timeout" in lower:
        return PairResult(False, proto.PAIR_TIMEOUT, text)
    return PairResult(False, proto.PAIR_FAILED, text or "配对失败")


class AdbutilsBackend:
    """使用 adbutils/adb 命令访问设备。测试中可替换为假后端。"""

    def __init__(self, adb_path: str | None = None):
        self.adb_path = adb_path or os.environ.get("ANDROID_ADB_PATH") or "adb"

    @staticmethod
    def _adbutils():
        try:
            import adbutils
        except Exception as e:
            raise RuntimeError("adbutils 不可用") from e
        return adbutils

    def list_devices(self) -> dict[str, str]:
        adbutils = self._adbutils()
        # device_list() 只返回 state == "device" 的设备，会吞掉
        # unauthorized / offline 状态，导致界面把等待授权的手机误报为不可达。
        return {info.serial: info.state for info in adbutils.adb.list()}

    def connect(self, address: str, timeout: float = 10.0) -> str:
        adbutils = self._adbutils()
        return str(adbutils.adb.connect(address, timeout=timeout))

    def disconnect(self, address: str) -> None:
        adbutils = self._adbutils()
        adbutils.adb.disconnect(address)

    def reconnect(self, mode: str = "offline", timeout: float = 5.0) -> str:
        """让 adb server 重新连接指定状态的设备（主要用于 USB 传输层恢复）。"""
        try:
            completed = subprocess.run(
                [self.adb_path, "reconnect", str(mode)],
                capture_output=True, text=True, timeout=timeout)
            return "\n".join(
                part for part in (completed.stdout, completed.stderr) if part
            ).strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RuntimeError(f"adb reconnect 失败: {e}") from e

    def shell(self, serial: str, command, timeout: float | None = None) -> str:
        adbutils = self._adbutils()
        if timeout is None:
            output = adbutils.adb.device(serial).shell(command)
        else:
            output = adbutils.adb.device(serial).shell(command, timeout=timeout)
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        return str(output or "").strip()

    def read_identity(self, serial: str) -> str | None:
        serialno = self.shell(serial, "getprop ro.serialno")
        if _valid_identity(serialno):
            return f"serial:{serialno.strip()}"
        android_id = self.shell(serial, "settings get secure android_id")
        if _valid_identity(android_id):
            return f"android:{android_id.strip()}"
        return None

    def device_info(self, serial: str) -> dict[str, str]:
        result = {"model": "", "android_version": ""}
        try:
            result["model"] = self.shell(serial, "getprop ro.product.model")
        except Exception:
            pass
        try:
            result["android_version"] = self.shell(
                serial, "getprop ro.build.version.release")
        except Exception:
            pass
        return result

    def capture_screenshot(self, address: str,
                           max_side: int = 1280) -> tuple[bytes, str]:
        """用现有设备层（uiautomator2/adb）截图并编码为压缩 JPEG。"""
        from ..device import Device
        image = Device(address).screenshot()
        if image.mode != "RGB":
            image = image.convert("RGB")
        image.thumbnail((max_side, max_side))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=82)
        return buffer.getvalue(), "image/jpeg"

    def pair(self, address: str, pairing_port: int, pairing_code: str,
             timeout: float = 20.0) -> PairResult:
        target = f"{_pair_host(address)}:{int(pairing_port)}"
        try:
            completed = subprocess.run(
                [self.adb_path, "pair", target, str(pairing_code)],
                capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            return PairResult(False, proto.PAIR_ADB_UNAVAILABLE,
                              f"找不到 adb: {self.adb_path}")
        except subprocess.TimeoutExpired:
            return PairResult(False, proto.PAIR_TIMEOUT, "adb pair 超时")
        except OSError as e:
            return PairResult(False, proto.PAIR_ADB_UNAVAILABLE, str(e))
        output = "\n".join(part for part in
                           (completed.stdout, completed.stderr) if part)
        return classify_pair_output(completed.returncode, output)


class InventoryCollector:
    """把配置地址和 adb 可见设备整理成上报条目。"""

    def __init__(self, backend, addresses=(), discover_usb: bool = True,
                 connect_timeout: float = 10.0, names=None,
                 reconnect_snapshot=None):
        self.backend = backend
        self.addresses = tuple(dict.fromkeys(
            item.strip() for item in addresses if item.strip()))
        self.discover_usb = bool(discover_usb)
        self.connect_timeout = float(connect_timeout)
        self.names = {str(k).strip(): str(v).strip()
                      for k, v in (names or {}).items()
                      if str(k).strip() and str(v).strip()}
        # 提供快照时表示重连由代理侧监督器异步负责，清单收集不再同步 connect，
        # 避免离线设备拖慢清单上报甚至拖断代理连接。
        self.reconnect_snapshot = (dict(reconnect_snapshot)
                                   if reconnect_snapshot is not None else None)

    def _reconnect_info(self, address: str):
        if self.reconnect_snapshot is None:
            return None
        info = self.reconnect_snapshot.get(address)
        return dict(info) if isinstance(info, dict) else None

    def collect(self) -> list[dict]:
        states: dict[str, str] = {}
        adb_error = ""
        try:
            states = dict(self.backend.list_devices())
        except Exception as e:
            adb_error = f"{type(e).__name__}: {e}"

        connect_errors: dict[str, str] = {}
        attempted = False
        if self.reconnect_snapshot is None:
            for address in self.addresses:
                if ":" in address and states.get(address) != "device":
                    attempted = True
                    try:
                        result = self.backend.connect(
                            address, timeout=self.connect_timeout)
                        connect_errors[address] = str(result or "")
                    except Exception as e:
                        connect_errors[address] = f"{type(e).__name__}: {e}"
        if attempted:
            try:
                states = dict(self.backend.list_devices())
            except Exception as e:
                adb_error = adb_error or f"{type(e).__name__}: {e}"

        targets = list(self.addresses)
        if self.discover_usb:
            for serial in states:
                if serial not in targets:
                    targets.append(serial)

        entries: list[dict] = []
        for serial in dict.fromkeys(targets):
            transport = "wireless" if ":" in serial else "usb"
            state = states.get(serial)
            if state == "device":
                try:
                    identity = self.backend.read_identity(serial)
                except Exception as e:
                    identity = None
                    identity_error = f"{type(e).__name__}: {e}"
                else:
                    identity_error = ""
                if not identity:
                    entry = {
                        "kind": "pending", "address": serial,
                        "transport": transport,
                        "connection_status": "unknown",
                        "error": identity_error or "无法读取稳定设备身份",
                    }
                    if self.names.get(serial):
                        entry["name"] = self.names[serial]
                    entries.append(entry)
                    continue
                try:
                    info = self.backend.device_info(serial) or {}
                except Exception:
                    info = {}
                entry = {
                    "kind": "device",
                    "identity": identity,
                    "address": serial,
                    "transport": transport,
                    "connection_status": "online",
                    "model": str(info.get("model") or ""),
                    "android_version": str(info.get("android_version") or ""),
                }
                if self.names.get(serial):
                    entry["name"] = self.names[serial]
                entries.append(entry)
            elif state == "unauthorized":
                entry = {
                    "kind": "pending", "address": serial,
                    "transport": transport,
                    "connection_status": "unauthorized",
                    "error": "等待手机确认调试授权",
                }
                if self.names.get(serial):
                    entry["name"] = self.names[serial]
                entries.append(entry)
            else:
                if state is None:
                    detail = (connect_errors.get(serial) or adb_error
                              or "设备不在 adb 列表")
                    status = "unreachable" if (":" in serial or adb_error) \
                        else "offline"
                else:
                    detail = f"adb 状态: {state}"
                    status = "offline" if state == "offline" else "unreachable"
                entry = {
                    "kind": "pending", "address": serial,
                    "transport": transport,
                    "connection_status": status,
                    "error": detail,
                }
                if self.names.get(serial):
                    entry["name"] = self.names[serial]
                entries.append(entry)
        for entry in entries:
            if entry.get("kind") == "pending":
                info = self._reconnect_info(entry.get("address", ""))
                if info:
                    entry["reconnect"] = info
        return entries
