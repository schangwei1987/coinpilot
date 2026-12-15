# -*- coding: utf-8 -*-
"""代理实时屏幕：会话管理、scrcpy 视频源和 H.264 帧转发。

只输出视频编码数据，不开启音频和输入控制，不落盘。没有 scrcpy 环境时
启动失败，由控制面和网页退回截图模式。
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

_VERSION_RE = re.compile(r"^[0-9A-Za-z._-]+$")
_PACKET_CONFIG = 1 << 63
_PACKET_KEYFRAME = 1 << 62
_PTS_MASK = (1 << 62) - 1
_DEVICE_NAME_LEN = 64
_MAX_PACKET = 8 * 1024 * 1024


class ScreenError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


# ------------------------------------------------------------ H.264 SPS 解析
def _split_annexb(data: bytes) -> list[bytes]:
    starts = []
    i = 0
    length = len(data)
    while i < length - 3:
        if data[i] == 0 and data[i + 1] == 0:
            if data[i + 2] == 1:
                starts.append((i, 3))
                i += 3
                continue
            if (i + 3 < length and data[i + 2] == 0
                    and data[i + 3] == 1):
                starts.append((i, 4))
                i += 4
                continue
        i += 1
    nals = []
    for index, (start, prefix) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else length
        nal = data[start + prefix:end]
        if nal:
            nals.append(nal)
    return nals


def _unescape_rbsp(data: bytes) -> bytes:
    out = bytearray()
    zeros = 0
    for byte in data:
        if zeros >= 2 and byte == 0x03:
            zeros = 0
            continue
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


class _BitReader:
    def __init__(self, data: bytes):
        self.data = data
        self.bit = 0

    def u(self, count: int) -> int:
        value = 0
        for _ in range(count):
            if self.bit >= len(self.data) * 8:
                raise ValueError("SPS 数据不足")
            byte = self.data[self.bit // 8]
            value = (value << 1) | ((byte >> (7 - self.bit % 8)) & 1)
            self.bit += 1
        return value

    def ue(self) -> int:
        zeros = 0
        while self.u(1) == 0:
            zeros += 1
            if zeros > 31:
                raise ValueError("SPS 指数哥伦布码无效")
        if zeros == 0:
            return 0
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self) -> int:
        value = self.ue()
        return (value + 1) // 2 if value % 2 else -(value // 2)


def parse_h264_sps(payload: bytes) -> dict | None:
    """从 Annex B H.264 码流中解析 SPS，返回 codec/width/height。"""
    for nal in _split_annexb(payload):
        if not nal or (nal[0] & 0x1F) != 7:
            continue
        try:
            reader = _BitReader(_unescape_rbsp(nal[1:]))
            profile = reader.u(8)
            constraints = reader.u(8)
            level = reader.u(8)
            reader.ue()  # seq_parameter_set_id
            chroma_format = 1
            separate_colour = 0
            if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128,
                           138, 139, 134, 135):
                chroma_format = reader.ue()
                if chroma_format == 3:
                    separate_colour = reader.u(1)
                reader.ue()  # bit_depth_luma_minus8
                reader.ue()  # bit_depth_chroma_minus8
                reader.u(1)  # qpprime_y_zero_transform_bypass_flag
                if reader.u(1):  # seq_scaling_matrix_present_flag
                    return None
            reader.ue()  # log2_max_frame_num_minus4
            poc_type = reader.ue()
            if poc_type == 0:
                reader.ue()
            elif poc_type == 1:
                reader.u(1)
                reader.se()
                reader.se()
                for _ in range(reader.ue()):
                    reader.se()
            reader.ue()  # max_num_ref_frames
            reader.u(1)  # gaps_in_frame_num_value_allowed_flag
            width_mbs = reader.ue() + 1
            height_map = reader.ue() + 1
            frame_mbs_only = reader.u(1)
            if not frame_mbs_only:
                reader.u(1)
            reader.u(1)  # direct_8x8_inference_flag
            crop_left = crop_right = crop_top = crop_bottom = 0
            if reader.u(1):
                crop_left = reader.ue()
                crop_right = reader.ue()
                crop_top = reader.ue()
                crop_bottom = reader.ue()
            chroma_array = 0 if separate_colour else chroma_format
            sub_width = 2 if chroma_array in (1, 2) else 1
            sub_height = 2 if chroma_array == 1 else 1
            crop_unit_x = sub_width
            crop_unit_y = sub_height * (2 - frame_mbs_only)
            width = width_mbs * 16 - (crop_left + crop_right) * crop_unit_x
            height = (2 - frame_mbs_only) * height_map * 16 - (
                crop_top + crop_bottom) * crop_unit_y
            codec = f"avc1.{profile:02X}{constraints:02X}{level:02X}"
            return {"codec": codec, "width": width, "height": height}
        except Exception:
            return None
    return None


# ------------------------------------------------------------ 视频源
class ScrcpySource:
    """通过官方 scrcpy-server 采集只读 H.264 视频流。"""

    def __init__(self, address: str, options: dict, config):
        self.address = address
        self.options = dict(options)
        self.config = config
        self.adb_path = config.adb_path or "adb"
        self._proc: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stopped = False
        self._forward_port: int | None = None
        self._on_frame = None
        self._on_end = None
        self._config_data: bytes | None = None
        self._meta: dict | None = None
        self._meta_event = threading.Event()
        self._stream_codec = ""
        self._stream_width = 0
        self._stream_height = 0

    def _run_adb(self, args: list[str], timeout: float = 15.0):
        return subprocess.run(
            [self.adb_path, "-s", self.address, *args],
            capture_output=True, text=True, timeout=timeout)

    @staticmethod
    def _resolve_server(config) -> tuple[str, str]:
        candidates = []
        if config.scrcpy_server_path:
            candidates.append(config.scrcpy_server_path)
        if os.environ.get("SCRCPY_SERVER_PATH"):
            candidates.append(os.environ["SCRCPY_SERVER_PATH"])
        candidates.extend([
            "/usr/share/scrcpy/scrcpy-server",
            "/usr/local/share/scrcpy/scrcpy-server",
            str(Path(__file__).resolve().parents[2]
                / "deploy" / "agent" / "scrcpy-server"),
        ])
        server_path = next((item for item in candidates if item
                            and Path(item).is_file()), "")
        if not server_path:
            raise ScreenError(
                "scrcpy_unavailable",
                "未找到 scrcpy-server，请安装 scrcpy 或配置 scrcpy_server_path")
        version = (config.scrcpy_version or "").strip()
        if not version:
            version = os.environ.get("SCRCPY_VERSION", "").strip()
        if not version:
            exe = shutil.which("scrcpy")
            if exe:
                try:
                    completed = subprocess.run(
                        [exe, "--version"], capture_output=True, text=True,
                        timeout=5)
                    match = re.search(r"\b\d+(?:\.\d+)+(?:-pre\d+)?\b",
                                      completed.stdout or "")
                    if match:
                        version = match.group(0)
                except Exception:
                    pass
        if not version or not _VERSION_RE.match(version):
            raise ScreenError(
                "scrcpy_version_unknown",
                "无法确定 scrcpy-server 版本，请配置 scrcpy_version")
        return str(Path(server_path).resolve()), version

    @staticmethod
    def _free_port() -> int:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        return port

    @staticmethod
    def _prepare_server_file(server_path: str) -> tuple[str, str | None]:
        """官方 scrcpy-server 发行包是包含 classes.dex 的 zip，ART 需要裸 dex。"""
        path = Path(server_path)
        if not zipfile.is_zipfile(path):
            return str(path), None
        with zipfile.ZipFile(path) as archive:
            try:
                data = archive.read("classes.dex")
            except KeyError:
                return str(path), None
        handle, temp_path = tempfile.mkstemp(
            prefix="scrcpy-server-", suffix=".dex")
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        return temp_path, temp_path

    def _launch(self) -> None:
        server_path, version = self._resolve_server(self.config)
        scid = secrets.randbelow(0x7FFFFFFF) + 1
        # 服务端按 8 位十六进制创建抽象 socket：scrcpy_%08x。
        socket_name = f"scrcpy_{scid:08x}"
        push_path, cleanup_path = self._prepare_server_file(server_path)
        port = self._free_port()
        max_size = int(self.options.get("max_size")
                       or self.config.screen_max_size)
        max_fps = int(self.options.get("max_fps")
                      or self.config.screen_max_fps)
        bitrate = int(self.options.get("bitrate")
                      or self.config.screen_bitrate)
        max_size = max(320, min(1920, max_size))
        max_fps = max(1, min(30, max_fps))
        bitrate = max(300_000, min(8_000_000, bitrate))

        try:
            pushed = self._run_adb(
                ["push", push_path, "/data/local/tmp/scrcpy-server"])
        finally:
            if cleanup_path:
                try:
                    os.unlink(cleanup_path)
                except OSError:
                    pass
        if pushed.returncode != 0:
            raise ScreenError(
                "scrcpy_launch_failed",
                f"推送 scrcpy-server 失败: {pushed.stderr.strip()}")
        forward = self._run_adb(
            ["forward", f"tcp:{port}", f"localabstract:{socket_name}"])
        if forward.returncode != 0:
            raise ScreenError(
                "scrcpy_launch_failed",
                f"创建 adb forward 失败: {forward.stderr.strip()}")
        self._forward_port = port
        remote = (
            "CLASSPATH=/data/local/tmp/scrcpy-server app_process / "
            f"com.genymobile.scrcpy.Server {version} "
            f"scid={scid:08x} tunnel_forward=true log_level=error "
            f"audio=false video=true control=false cleanup=true "
            f"max_size={max_size} max_fps={max_fps} "
            f"video_bit_rate={bitrate}")
        self._proc = subprocess.Popen(
            [self.adb_path, "-s", self.address, "shell", remote],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL)
        deadline = time.monotonic() + 8.0
        last_error = None
        while time.monotonic() < deadline and not self._stopped:
            if self._proc.poll() is not None:
                raise ScreenError("scrcpy_launch_failed",
                                  "scrcpy 服务端进程已退出")
            try:
                sock = socket.create_connection(("127.0.0.1", port),
                                                timeout=1.0)
            except OSError as e:
                last_error = e
                time.sleep(0.1)
                continue
            # adb forward 在服务端尚未创建抽象 socket 时会立即关闭连接，
            # 必须等到服务端真正发送首字节才算连接就绪。
            sock.settimeout(0.3)
            connected = False
            while time.monotonic() < deadline and not self._stopped:
                if self._proc.poll() is not None:
                    sock.close()
                    raise ScreenError("scrcpy_launch_failed",
                                      "scrcpy 服务端进程已退出")
                try:
                    ready = sock.recv(1, socket.MSG_PEEK)
                except socket.timeout:
                    continue
                except OSError as e:
                    ready = b""
                    last_error = e
                if ready:
                    sock.settimeout(None)
                    self._sock = sock
                    return
                sock.close()
                connected = True
                break
            if not connected:
                sock.close()
            time.sleep(0.05)
        raise ScreenError("scrcpy_launch_failed",
                          f"连接 scrcpy 视频流失败: {last_error}")

    @staticmethod
    def _recv_exact(sock: socket.socket, size: int) -> bytes | None:
        chunks = []
        remaining = size
        while remaining > 0:
            data = sock.recv(remaining)
            if not data:
                return None
            chunks.append(data)
            remaining -= len(data)
        return b"".join(chunks)

    def start(self, on_frame, on_end) -> dict:
        self._on_frame = on_frame
        self._on_end = on_end
        try:
            self._launch()
        except Exception:
            self.stop()
            raise
        self._thread = threading.Thread(
            target=self._read_loop, name="scrcpy-video", daemon=True)
        self._thread.start()
        if not self._meta_event.wait(8.0):
            self.stop()
            raise ScreenError("scrcpy_timeout", "等待 scrcpy 视频信息超时")
        if self._meta is None:
            self.stop()
            raise ScreenError("scrcpy_failed", "scrcpy 未返回视频信息")
        return dict(self._meta)

    def _set_meta(self, meta: dict) -> None:
        if self._meta is None:
            self._meta = meta
            self._meta_event.set()

    def _read_loop(self) -> None:
        error = ""
        try:
            sock = self._sock
            if sock is None:
                raise ConnectionError("没有视频连接")
            sock.settimeout(10.0)
            # 协议开头：1 字节连接检测哑字节 + 64 字节设备名 +
            # 12 字节视频编码信息（4 字节 codec id、宽、高，大端）。
            dummy = self._recv_exact(sock, 1)
            if dummy is None:
                raise ConnectionError("scrcpy 未发送连接检测字节")
            meta_name = self._recv_exact(sock, _DEVICE_NAME_LEN)
            if meta_name is None:
                raise ConnectionError("scrcpy 未发送设备信息")
            codec_meta = self._recv_exact(sock, 12)
            if codec_meta is None:
                raise ConnectionError("scrcpy 未发送视频编码信息")
            try:
                self._stream_codec = codec_meta[:4].decode("ascii").strip()
            except UnicodeDecodeError:
                self._stream_codec = ""
            self._stream_width = int.from_bytes(codec_meta[4:8], "big")
            self._stream_height = int.from_bytes(codec_meta[8:12], "big")
            sock.settimeout(None)
            while not self._stopped:
                header = self._recv_exact(sock, 12)
                if header is None:
                    break
                pts_flags = int.from_bytes(header[:8], "big")
                size = int.from_bytes(header[8:12], "big")
                if size <= 0 or size > _MAX_PACKET:
                    raise ValueError(f"视频包大小无效: {size}")
                payload = self._recv_exact(sock, size)
                if payload is None:
                    break
                is_config = bool(pts_flags & _PACKET_CONFIG)
                is_key = bool(pts_flags & _PACKET_KEYFRAME)
                pts = pts_flags & _PTS_MASK
                if is_config:
                    self._config_data = payload
                    parsed = parse_h264_sps(payload) or {}
                    fallback_codec = (
                        "avc1.42E01E"
                        if self._stream_codec in ("", "h264")
                        else f"{self._stream_codec}")
                    self._set_meta({
                        "codec": parsed.get("codec") or fallback_codec,
                        "width": parsed.get("width") or self._stream_width,
                        "height": (parsed.get("height")
                                   or self._stream_height),
                        "fps": int(self.options.get("fps", 0)
                                   or self.config.screen_max_fps),
                    })
                    continue
                if self._meta is None:
                    self._set_meta({
                        "codec": "avc1.42E01E",
                        "width": self._stream_width,
                        "height": self._stream_height,
                        "fps": self.config.screen_max_fps,
                    })
                data = payload
                if is_key and self._config_data:
                    data = self._config_data + payload
                if self._on_frame is not None:
                    self._on_frame(data, is_key, pts)
        except Exception as e:
            if not self._stopped:
                error = str(e) or type(e).__name__
        finally:
            if not self._stopped:
                if self._meta is None:
                    self._meta_event.set()
                if self._on_end is not None:
                    self._on_end(error or "scrcpy 视频流结束")

    def stop(self) -> None:
        if self._stopped:
            self._meta_event.set()
            return
        self._stopped = True
        self._meta_event.set()
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._forward_port is not None:
            try:
                self._run_adb(
                    ["forward", "--remove", f"tcp:{self._forward_port}"],
                    timeout=5.0)
            except Exception:
                pass
            self._forward_port = None
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)


@dataclass
class _AgentScreenSession:
    device_id: str
    source: object
    meta: dict


class AgentScreenManager:
    """每台设备最多一个编码源，多个观看者由控制面复用同一路数据。"""

    def __init__(self, client, config, backend, *, source_factory=None):
        self.client = client
        self.config = config
        self.backend = backend
        self.source_factory = source_factory
        self._lock = threading.RLock()
        self._sessions: dict[str, _AgentScreenSession] = {}
        self._starting: set[str] = set()

    def _new_source(self, address: str, options: dict):
        if self.source_factory is not None:
            return self.source_factory(address, options)
        return ScrcpySource(address, options, self.config)

    def start(self, payload: dict) -> dict:
        device_id = payload.get("device_id")
        address = payload.get("address")
        if (not isinstance(device_id, str) or not device_id
                or not isinstance(address, str) or not address):
            raise ScreenError("invalid_request",
                              "screen_start 缺少 device_id 或 address")
        with self._lock:
            session = self._sessions.get(device_id)
            if session is not None:
                return {"device_id": device_id, **session.meta}
            if device_id in self._starting:
                raise ScreenError("device_busy", "该设备正在启动实时画面")
            self._starting.add(device_id)
        try:
            try:
                states = self.backend.list_devices()
                identity = self.backend.read_identity(address)
            except Exception as e:
                raise ScreenError("device_unavailable",
                                  f"无法核对设备: {e}") from e
            if states.get(address) != "device":
                raise ScreenError("device_unavailable", "设备当前不在线")
            if identity != device_id:
                raise ScreenError("device_identity_mismatch",
                                  "地址上的设备身份与请求不一致")
            options = {
                "max_size": min(int(payload.get("max_size")
                                    or self.config.screen_max_size),
                                self.config.screen_max_size),
                "max_fps": min(int(payload.get("max_fps")
                                   or self.config.screen_max_fps),
                               self.config.screen_max_fps),
                "bitrate": min(int(payload.get("bitrate")
                                   or self.config.screen_bitrate),
                               self.config.screen_bitrate),
            }
            source = self._new_source(address, options)

            def on_frame(data, keyframe, pts):
                try:
                    self.client.send_notification("screen_frame", {
                        "device_id": device_id,
                        "keyframe": bool(keyframe),
                        "pts": int(pts),
                        "data": base64.b64encode(bytes(data)).decode("ascii"),
                    })
                except Exception as e:
                    log.debug("发送实时屏幕帧失败: %s", e)
                    threading.Thread(
                        target=self._stop_after_failure,
                        args=(device_id,), daemon=True).start()

            def on_end(error):
                self._on_source_end(device_id, source, error)

            meta = source.start(on_frame, on_end)
            normalized = {
                "codec": str(meta.get("codec") or "avc1.42E01E"),
                "width": int(meta.get("width") or 0),
                "height": int(meta.get("height") or 0),
                "fps": meta.get("fps") or options["max_fps"],
            }
            with self._lock:
                self._sessions[device_id] = _AgentScreenSession(
                    device_id=device_id, source=source, meta=normalized)
            return {"device_id": device_id, **normalized}
        finally:
            with self._lock:
                self._starting.discard(device_id)

    def _stop_after_failure(self, device_id: str) -> None:
        try:
            self.stop(device_id)
        except Exception:
            pass

    def _on_source_end(self, device_id: str, source, error: str) -> None:
        with self._lock:
            session = self._sessions.get(device_id)
            if session is not None and session.source is source:
                self._sessions.pop(device_id, None)
        try:
            source.stop()
        except Exception:
            pass
        try:
            self.client.send_notification("screen_end", {
                "device_id": device_id,
                "error": error or "",
            })
        except Exception:
            pass

    def stop(self, device_id: str) -> dict:
        with self._lock:
            session = self._sessions.pop(device_id, None)
        if session is None:
            return {"device_id": device_id, "stopped": False}
        try:
            session.source.stop()
        except Exception as e:
            log.debug("停止视频源失败: %s", e)
        return {"device_id": device_id, "stopped": True}

    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def shutdown(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            try:
                session.source.stop()
            except Exception:
                pass
