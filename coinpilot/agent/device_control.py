# -*- coding: utf-8 -*-
"""设备控制动作：亮屏、解锁、熄屏、亮度、静音、常亮和状态读取。

只接受白名单动作，全部通过 adb shell 执行，不接收任意命令。
状态读取失败时返回保守默认值，控制命令失败时返回明确错误。
"""
from __future__ import annotations

import re
import time

from ..contracts.agent import DEVICE_CONTROL_ACTIONS as ACTIONS

_KEYGUARD_RE = re.compile(
    r"mDreamingLockscreen=true|mShowingLockscreen=true|"
    r"mKeyguardShowing=true|isStatusBarKeyguard=true|"
    r"showingLockscreen=true|keyguardShowing=true|"
    r"keyguard_lock_screen_panel|hw_keyguard_indication_text|"
    r"使用指纹或上滑解锁",
    re.IGNORECASE)


class DeviceControlError(RuntimeError):
    pass


def _int_from(pattern: str, text: str, default=None):
    match = re.search(pattern, text or "", re.IGNORECASE)
    if not match:
        return default
    try:
        return int(match.group(1))
    except (TypeError, ValueError):
        return default


class DeviceController:
    """在代理侧执行单台设备的控制动作，并保存可恢复的原始亮度/音量。"""

    def __init__(self, backend, *, sleep=time.sleep, clock=time.monotonic):
        self.backend = backend
        self._sleep = sleep
        self._clock = clock
        self._saved: dict[str, dict] = {}

    # ------------------------------------------------------------ 入口
    def control(self, address: str, action: str, params: dict | None = None
                ) -> dict:
        if action not in ACTIONS:
            return {"ok": False, "action": action,
                    "message": f"不支持的控制动作: {action}", "state": {}}
        handler = getattr(self, f"_do_{action}")
        try:
            result = handler(address, params or {})
        except Exception as e:
            return {"ok": False, "action": action,
                    "message": f"{type(e).__name__}: {e}",
                    "state": self._safe_status(address)}
        result.setdefault("ok", True)
        result["action"] = action
        # 应用版本查询是只读动作，不附带设备状态（否则每次多跑 5 条 dumpsys）。
        if action == "apps":
            return result
        if not isinstance(result.get("state"), dict) or not result["state"]:
            result["state"] = self._safe_status(address)
        return result

    # ------------------------------------------------------------ 状态读取
    def _shell(self, address: str, command, timeout: float = 10.0) -> str:
        try:
            output = self.backend.shell(address, command, timeout=timeout)
        except TypeError:
            output = self.backend.shell(address, command)
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        return str(output or "")

    def _screen_on(self, address: str) -> bool:
        try:
            out = self._shell(address, "dumpsys power")
        except Exception:
            return True
        match = re.search(r"mWakefulness=(\w+)", out)
        if match:
            return match.group(1).lower() == "awake"
        match = re.search(r"Display Power:\s*state=(\w+)", out)
        if match:
            return match.group(1).upper() == "ON"
        return True

    def _locked(self, address: str) -> bool:
        for command in ("dumpsys window", "dumpsys window policy"):
            try:
                out = self._shell(address, command)
            except Exception:
                continue
            if _KEYGUARD_RE.search(out or ""):
                return True
            for line in (out or "").splitlines():
                if ("mCurrentFocus" in line or "mFocusedApp" in line) and (
                        "keyguard" in line.lower()
                        or "notificationshade" in line.lower()):
                    return True
        return False

    def _battery(self, address: str) -> tuple[int | None, bool]:
        try:
            out = self._shell(address, "dumpsys battery")
        except Exception:
            return None, False
        level = _int_from(r"level:\s*(\d+)", out)
        status = _int_from(r"status:\s*(\d+)", out, default=0)
        return level, status in (2, 5)

    def _brightness(self, address: str) -> tuple[int | None, int]:
        try:
            value = _int_from(
                r"(-?\d+)",
                self._shell(address, "settings get system screen_brightness"))
        except Exception:
            value = None
        try:
            mode = _int_from(
                r"(\d+)",
                self._shell(address, "settings get system screen_brightness_mode"),
                default=0)
        except Exception:
            mode = 0
        return value, int(mode or 0)

    def _volume(self, address: str) -> tuple[int | None, int | None]:
        commands = (
            "cmd media_session volume --stream 3 --get",
            "media volume --stream 3 --get",
        )
        for command in commands:
            try:
                out = self._shell(address, command)
            except Exception:
                continue
            match = re.search(
                r"volume is (\d+) in range \[(\d+)\.\.(\d+)\]", out or "")
            if match:
                return int(match.group(1)), int(match.group(3))
            match = re.search(r"volume:\s*(\d+),\s*max:\s*(\d+)", out or "")
            if match:
                return int(match.group(1)), int(match.group(2))
            match = re.search(r"volume[^\d]*(\d+)[^\d]+(?:range|max)[^\d]*(\d+)",
                              out or "", re.IGNORECASE)
            if match:
                return int(match.group(1)), int(match.group(2))
        return None, None

    def _stay_awake(self, address: str) -> bool | None:
        try:
            out = self._shell(
                address, "settings get global stay_on_while_plugged_in").strip()
        except Exception:
            return None
        if not out or not re.fullmatch(r"-?\d+", out):
            return None
        return int(out) != 0

    def status(self, address: str) -> dict:
        screen_on = self._screen_on(address)
        locked = self._locked(address) if screen_on else True
        level, charging = self._battery(address)
        brightness, mode = self._brightness(address)
        volume, volume_max = self._volume(address)
        percent = None
        if brightness is not None:
            percent = max(0, min(100, round(brightness * 100 / 255)))
        volume_percent = None
        if volume is not None and volume_max:
            volume_percent = max(0, min(100, round(volume * 100 / volume_max)))
        return {
            "screen_on": screen_on,
            "locked": locked,
            "battery": level,
            "charging": charging,
            "brightness": brightness,
            "brightness_percent": percent,
            "brightness_mode": "自动" if mode == 1 else "手动",
            "volume": volume,
            "volume_max": volume_max,
            "volume_percent": volume_percent,
            "muted": (volume == 0) if volume is not None else None,
            "stay_awake": self._stay_awake(address),
        }

    def _safe_status(self, address: str) -> dict:
        try:
            return self.status(address)
        except Exception:
            return {}

    # ------------------------------------------------------------ 电源
    def _do_status(self, address: str, params: dict) -> dict:
        return {"ok": True, "message": "设备状态已刷新",
                "state": self.status(address)}

    # ------------------------------------------------------------ 应用
    def _do_apps(self, address: str, params: dict) -> dict:
        """查询已支持应用的安装状态与版本（只读）。"""
        from ..apps.inventory import collect

        apps = collect(lambda command: self._shell(address, command, timeout=8.0))
        installed = sum(1 for app in apps if app.get("installed"))
        return {"ok": True,
                "message": f"已读取 {len(apps)} 个应用的版本（已安装 {installed} 个）",
                "apps": apps}

    def _do_wake(self, address: str, params: dict) -> dict:
        if not self._screen_on(address):
            self._shell(address, ["input", "keyevent", "KEYCODE_WAKEUP"])
            self._sleep(0.4)
        state = self.status(address)
        message = "已点亮屏幕" if not state.get("locked") else "已点亮屏幕，设备仍处于锁屏状态"
        return {"ok": True, "message": message, "state": state}

    def _do_unlock(self, address: str, params: dict) -> dict:
        if not self._screen_on(address):
            self._shell(address, ["input", "keyevent", "KEYCODE_WAKEUP"])
            self._sleep(0.4)
        try:
            self._shell(address, "wm dismiss-keyguard")
        except Exception:
            pass
        self._sleep(0.4)
        if self._locked(address):
            width, height = self._window_size(address)
            self._shell(address, [
                "input", "swipe", str(width // 2), str(int(height * 0.85)),
                str(width // 2), str(int(height * 0.25)), "250"])
            self._sleep(0.6)
        state = self.status(address)
        locked = bool(state.get("locked"))
        return {"ok": not locked,
                "message": "已解锁设备" if not locked else "设备仍处于锁屏状态（可能需要密码或指纹）",
                "state": state}

    def _do_screen_off(self, address: str, params: dict) -> dict:
        try:
            self._shell(address, ["input", "keyevent", "KEYCODE_SLEEP"])
        except Exception:
            self._shell(address, ["input", "keyevent", "KEYCODE_POWER"])
        self._sleep(0.3)
        return {"ok": True, "message": "屏幕已熄灭",
                "state": self.status(address)}

    def _window_size(self, address: str) -> tuple[int, int]:
        try:
            out = self._shell(address, "wm size")
        except Exception:
            return 1080, 2340
        match = re.search(r"(\d+)x(\d+)", out)
        if not match:
            return 1080, 2340
        return int(match.group(1)), int(match.group(2))

    # ------------------------------------------------------------ 显示
    def _do_dim(self, address: str, params: dict) -> dict:
        saved = self._saved.setdefault(address, {})
        if "brightness" not in saved:
            brightness, mode = self._brightness(address)
            saved["brightness"] = brightness
            saved["brightness_mode"] = mode
        self._shell(address, "settings put system screen_brightness_mode 0")
        self._shell(address, "settings put system screen_brightness 0")
        return {"ok": True, "message": "已调到最暗（省电模式）",
                "state": self.status(address)}

    def _do_restore_brightness(self, address: str, params: dict) -> dict:
        saved = self._saved.get(address) or {}
        brightness = saved.get("brightness")
        mode = saved.get("brightness_mode")
        if mode == 1:
            self._shell(address, "settings put system screen_brightness_mode 1")
        elif brightness is not None:
            self._shell(address, "settings put system screen_brightness_mode 0")
            self._shell(
                address, f"settings put system screen_brightness {int(brightness)}")
        else:
            self._shell(address, "settings put system screen_brightness_mode 1")
        self._saved.pop(address, None)
        return {"ok": True, "message": "已恢复亮度",
                "state": self.status(address)}

    # ------------------------------------------------------------ 声音
    def _set_volume(self, address: str, value: int) -> None:
        commands = (
            f"cmd media_session volume --stream 3 --set {int(value)}",
            f"media volume --stream 3 --set {int(value)}",
        )
        last = None
        for command in commands:
            try:
                output = self._shell(address, command)
            except Exception as e:
                last = e
                continue
            # Android 10 等旧系统没有 cmd media_session，会返回
            # “No shell command implementation.” 且不报错；设置后回读确认，
            # 不一致时继续尝试下一条命令。
            if "No shell command implementation" in (output or ""):
                continue
            current, _ = self._volume(address)
            if current is not None and int(current) == int(value):
                return
        # 回读失败时以最后一次命令错误为准，否则按命令无实现处理。
        if last is not None:
            raise last
        raise DeviceControlError("设备不支持通过 adb 设置媒体音量")

    def _do_mute(self, address: str, params: dict) -> dict:
        saved = self._saved.setdefault(address, {})
        if "volume" not in saved:
            volume, _ = self._volume(address)
            saved["volume"] = volume
        self._set_volume(address, 0)
        return {"ok": True, "message": "已静音",
                "state": self.status(address)}

    def _do_unmute(self, address: str, params: dict) -> dict:
        saved = self._saved.get(address) or {}
        volume = saved.get("volume")
        if not isinstance(volume, int) or volume <= 0:
            volume, volume_max = self._volume(address)
            if not isinstance(volume, int) or volume <= 0:
                volume = max(1, int((volume_max or 15) * 0.6))
        self._set_volume(address, volume)
        if address in self._saved:
            self._saved[address].pop("volume", None)
        return {"ok": True, "message": "已恢复音量",
                "state": self.status(address)}

    # ------------------------------------------------------------ 常亮
    def _do_stay_awake_on(self, address: str, params: dict) -> dict:
        self._shell(address, ["svc", "power", "stayon", "true"])
        return {"ok": True, "message": "已开启插电常亮",
                "state": self.status(address)}

    def _do_stay_awake_off(self, address: str, params: dict) -> dict:
        self._shell(address, ["svc", "power", "stayon", "false"])
        return {"ok": True, "message": "已关闭插电常亮",
                "state": self.status(address)}
