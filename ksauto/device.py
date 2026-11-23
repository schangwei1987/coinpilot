# -*- coding: utf-8 -*-
"""设备层：统一封装 uiautomator2 与 adb 两种后端。

- 优先用 uiautomator2（截图、点击、层级都更快）；
- u2 不可用时自动退回 adb（screencap / input / uiautomator dump）；
- 上层页面和任务只依赖这里的接口，不关心后端。
"""
import logging
import os
import random
import re
import tempfile
import time

import adbutils
from PIL import Image

from . import config

log = logging.getLogger(__name__)


class DeviceError(RuntimeError):
    pass


def _parse_bounds(text: str):
    m = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", text or "")
    if not m:
        return None
    return tuple(map(int, m.groups()))


def jittered_point(bounds, jitter_px: int = None):
    """在控件内部随机取一个点：中心 ± jitter，并留出 20% 边缘安全区。

    bounds 很小时安全区会自动收缩，保证落点仍在控件内。
    """
    x1, y1, x2, y2 = bounds
    if x2 <= x1 or y2 <= y1:
        return None
    jitter = config.TAP_JITTER_MAX_PX if jitter_px is None else jitter_px
    margin_x = max(2, int((x2 - x1) * 0.2))
    margin_y = max(2, int((y2 - y1) * 0.2))
    cx = (x1 + x2) // 2 + random.randint(-jitter, jitter)
    cy = (y1 + y2) // 2 + random.randint(-jitter, jitter)
    cx = min(max(cx, x1 + margin_x), x2 - margin_x)
    cy = min(max(cy, y1 + margin_y), y2 - margin_y)
    return cx, cy


class Device:
    def __init__(self, serial: str = None):
        self.adb = adbutils.adb
        self.serial = self._pick_serial(serial)
        self._ensure_connected()
        self._adb_device = self.adb.device(self.serial)
        self._u2 = self._connect_u2()

    # ---------- 连接 ----------
    def _pick_serial(self, want: str) -> str:
        if want:
            return want
        if os.environ.get("ANDROID_SERIAL"):
            return os.environ["ANDROID_SERIAL"]

        devices = self.adb.device_list()
        if not devices:
            raise DeviceError(
                "没有找到任何 adb 设备。请先:\n"
                "  1. 手机打开「开发者选项 -> USB 调试」，用数据线连接并授权\n"
                "  2. 或者用无线调试: adb connect <手机IP>:5555"
            )
        serials = [d.serial for d in devices]
        if len(serials) > 1:
            raise DeviceError("检测到多个设备，请用 -s 指定其中一个:\n  " + "\n  ".join(serials))
        return serials[0]

    def _states(self):
        return {d.serial: getattr(d, "state", "device") for d in self.adb.device_list()}

    def _ensure_connected(self, timeout: float = config.DEVICE_READY_TIMEOUT) -> None:
        if self.serial not in self._states():
            if ":" not in self.serial:
                raise DeviceError(
                    f"设备 {self.serial} 不在 adb 列表中，当前可用: {sorted(self._states())}")
            log.info("%s 不在设备列表中，执行 adb connect ...", self.serial)
            log.info("  %s", self.adb.connect(self.serial))

        deadline = time.time() + timeout
        while time.time() < deadline:
            state = self._states().get(self.serial)
            if state == "device":
                log.info("adb 连接正常 (%s)", self.serial)
                return
            if state == "unauthorized":
                raise DeviceError("设备未授权: 请解锁手机，在弹出的「允许 USB 调试」对话框点确定。")
            time.sleep(0.5)
        raise DeviceError(f"等待设备 {self.serial} 就绪超时，当前状态: {self._states().get(self.serial)}")

    def _connect_u2(self):
        try:
            import uiautomator2 as u2
            d = u2.connect(self.serial)
            d.settings["wait_timeout"] = 10.0
            log.info("uiautomator2 已连接")
            return d
        except Exception as e:
            log.warning("uiautomator2 不可用（%s），改用 adb 后端", e)
            return None

    # ---------- 连接自愈 ----------
    def _reconnect_u2(self) -> None:
        try:
            import uiautomator2 as u2
            self._u2 = u2.connect(self.serial)
            self._u2.settings["wait_timeout"] = 10.0
            log.info("uiautomator2 已重连")
        except Exception as e:
            log.warning("uiautomator2 重连失败: %s", e)
            self._u2 = None

    def _reconnect_adb(self) -> bool:
        """无线调试断开后：断开重连、等设备回到 device 状态、恢复 u2。"""
        try:
            if ":" in self.serial:
                try:
                    self.adb.disconnect(self.serial)
                except Exception:
                    pass
                time.sleep(0.5)
                self.adb.connect(self.serial)
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    if self._states().get(self.serial) == "device":
                        self._adb_device = self.adb.device(self.serial)
                        self._reconnect_u2()
                        return True
                except Exception:
                    pass
                time.sleep(1)
            log.warning("设备重连超时")
        except Exception as e:
            log.warning("adb 重连失败: %s", e)
        return False

    def _adb_shell(self, cmd):
        """adb shell 失败时重连并重试一次（无线调试偶尔会断）。"""
        last = None
        for attempt in range(2):
            try:
                return self._adb_device.shell(cmd)
            except Exception as e:
                last = e
                if attempt == 0:
                    log.warning("adb 命令失败，尝试重连: %s", e)
                    self._reconnect_adb()
                    time.sleep(0.8)
        raise last

    # ---------- 基础操作 ----------
    def screenshot(self) -> Image.Image:
        if self._u2 is not None:
            try:
                img = self._u2.screenshot()
                if isinstance(img, Image.Image):
                    return img.convert("RGB")
                return Image.fromarray(img).convert("RGB")
            except Exception as e:
                log.warning("u2 截图失败，改用 adb: %s", e)
                self._u2 = None

        remote = "/sdcard/_ksauto_screen.png"
        local = os.path.join(tempfile.gettempdir(), "_ksauto_screen.png")
        self._adb_shell(f"screencap -p {remote}")
        self._adb_device.sync.pull(remote, local)
        return Image.open(local).convert("RGB")

    def dump(self, retries: int = 3) -> str:
        """获取控件树。空/截断结果会重试，避免转场或无线抖动导致误判。"""
        last = ""
        for _ in range(retries):
            if self._u2 is not None:
                try:
                    last = self._u2.dump_hierarchy() or ""
                except Exception as e:
                    log.warning("u2 获取层级失败，改用 adb: %s", e)
                    self._u2 = None

            if "</hierarchy>" not in last:
                try:
                    self._adb_shell("uiautomator dump /sdcard/_ksauto_ui.xml")
                    last = self._adb_shell("cat /sdcard/_ksauto_ui.xml") or ""
                except Exception as e:
                    log.warning("adb 获取层级失败: %s", e)
                    self._reconnect_adb()

            if "</hierarchy>" in last and "<node" in last:
                return last
            time.sleep(0.8)
        return last

    def has_desc(self, desc: str) -> bool:
        """界面里是否存在指定 content-desc 的控件（比整棵 dump 快）。"""
        if self._u2 is not None:
            try:
                return bool(self._u2(description=desc).exists(timeout=0))
            except Exception:
                self._u2 = None
        return f'content-desc="{desc}"' in self.dump()

    @staticmethod
    def _attr(tag: str, name: str) -> str:
        m = re.search(name + r'="([^"]*)"', tag)
        return m.group(1) if m else ""

    @staticmethod
    def _tag_bounds(tag: str):
        bounds = _parse_bounds(Device._attr(tag, "bounds"))
        if bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            return bounds
        return None

    def _node_tags(self):
        for m in re.finditer(r"<node\b[^>]*>", self.dump()):
            yield m.group(0)

    def find_bounds(self, desc: str):
        """返回 content-desc 完全匹配的第一个控件的 (x1, y1, x2, y2)。"""
        for tag in self._node_tags():
            if self._attr(tag, "content-desc") != desc:
                continue
            bounds = self._tag_bounds(tag)
            if bounds:
                return bounds
        return None

    def find_bounds_prefix(self, prefix: str, clickable: bool = True, min_x: int = 0):
        """content-desc 以 prefix 开头的控件（可选只看可点击、限制在右半屏）。"""
        for tag in self._node_tags():
            if not self._attr(tag, "content-desc").startswith(prefix):
                continue
            if clickable and self._attr(tag, "clickable") != "true":
                continue
            bounds = self._tag_bounds(tag)
            if bounds and bounds[0] >= min_x:
                return bounds
        return None

    def find_clickable_descs(self, min_x: int = 0):
        """一次 dump 取出所有可点击节点：{content-desc: bounds}。"""
        result = {}
        for tag in self._node_tags():
            if self._attr(tag, "clickable") != "true":
                continue
            desc = self._attr(tag, "content-desc")
            if not desc:
                continue
            bounds = self._tag_bounds(tag)
            if bounds and bounds[0] >= min_x:
                result.setdefault(desc, bounds)
        return result

    def find_bounds_by_resource_id(self, resource_id: str):
        for tag in self._node_tags():
            if self._attr(tag, "resource-id") != resource_id:
                continue
            bounds = self._tag_bounds(tag)
            if bounds:
                return bounds
        return None

    def find_text_by_resource_id(self, resource_id: str):
        """resource-id 对应节点的 text；节点不存在返回 None，文本为空返回 ""。"""
        for tag in self._node_tags():
            if self._attr(tag, "resource-id") == resource_id:
                return self._attr(tag, "text")
        return None

    def find_bounds_by_text(self, text: str):
        for tag in self._node_tags():
            if self._attr(tag, "text") != text:
                continue
            bounds = self._tag_bounds(tag)
            if bounds:
                return bounds
        return None

    def set_text(self, text: str, resource_id: str = None) -> None:
        """向输入框写入文本。中文依赖 uiautomator2 的 ACTION_SET_TEXT。"""
        if self._u2 is not None:
            sel = self._u2(resourceId=resource_id) if resource_id else self._u2(focused=True)
            sel.set_text(text)
            return
        if not text.isascii():
            raise DeviceError("adb 后端无法输入中文（缺少 uiautomator2）")
        self._adb_shell(["input", "text", text.replace(" ", "%s")])

    def tap(self, x: int, y: int) -> None:
        if self._u2 is not None:
            try:
                self._u2.click(x, y)
                return
            except Exception as e:
                log.warning("u2 点击失败，改用 adb: %s", e)
                self._u2 = None
        self._adb_shell(["input", "tap", str(x), str(y)])

    def click_bounds(self, bounds):
        """在控件内部随机取点点击，避免每次都命中同一个像素。"""
        point = jittered_point(bounds)
        if point is None:
            return None
        self.tap(*point)
        log.debug("点击随机点 (%d, %d)，控件 %s", point[0], point[1], bounds)
        return point

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.25) -> None:
        if self._u2 is not None:
            try:
                self._u2.swipe(x1, y1, x2, y2, duration=duration)
                return
            except Exception as e:
                log.warning("u2 滑动失败，改用 adb: %s", e)
                self._u2 = None
        self._adb_shell(
            ["input", "swipe", str(x1), str(y1), str(x2), str(y2), str(int(duration * 1000))])

    def swipe_up(self) -> None:
        """基础函数：一次随机起点/时长的上滑（切换下一个视频）。

        视频流和广告视频流都用它，避免各任务重复写坐标抖动代码。
        """
        w, h = self.window_size()
        jx = int(w * config.SWIPE_X_JITTER_RATIO)
        jy = int(h * config.SWIPE_Y_JITTER_RATIO)
        x = w // 2 + random.randint(-jx, jx)
        y1 = int(h * config.SWIPE_START_RATIO) + random.randint(-jy, jy)
        y2 = int(h * config.SWIPE_END_RATIO) + random.randint(-jy, jy)
        duration = random.uniform(config.SWIPE_DURATION_MIN, config.SWIPE_DURATION_MAX)
        log.debug("上滑 (%d,%d) -> (%d,%d)，时长 %.2fs", x, y1, x, y2, duration)
        self.swipe(x, y1, x, y2, duration=duration)

    def press_back(self) -> None:
        if self._u2 is not None:
            try:
                self._u2.press("back")
                return
            except Exception as e:
                log.warning("u2 按键失败，改用 adb: %s", e)
                self._u2 = None
        self._adb_shell(["input", "keyevent", "KEYCODE_BACK"])

    def window_size(self):
        if self._u2 is not None:
            try:
                return self._u2.window_size()
            except Exception:
                self._u2 = None
        out = self._adb_shell("wm size")
        m = re.search(r"(\d+)x(\d+)", out)
        if not m:
            raise DeviceError("无法获取屏幕分辨率")
        return int(m.group(1)), int(m.group(2))

    # ---------- 应用 ----------
    def app_current(self):
        """返回 (package, activity)，拿不到时返回 ('', '')。"""
        if self._u2 is not None:
            try:
                cur = self._u2.app_current() or {}
                return cur.get("package", ""), cur.get("activity", "")
            except Exception:
                self._u2 = None
        out = self._adb_shell("dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'")
        m = re.search(r"([\w.]+)/([\w.$]+)", out)
        return (m.group(1), m.group(2)) if m else ("", "")

    def is_foreground(self, package: str = None) -> bool:
        return self.app_current()[0] == (package or config.APP_PACKAGE)

    def restart_app(self, package: str = None) -> bool:
        """强制停止后重新启动应用（挂件不渲染时用于恢复）。"""
        package = package or config.APP_PACKAGE
        log.info("重启 %s ...", config.APP_NAME)
        self._adb_shell(["am", "force-stop", package])
        time.sleep(1.5)
        return self.launch(package)

    def launch(self, package: str = None) -> bool:
        """启动应用并等待进入前台。"""
        package = package or config.APP_PACKAGE
        if self._u2 is not None:
            try:
                self._u2.app_start(package)
            except Exception as e:
                log.warning("u2 启动失败，改用 adb: %s", e)
                self._adb_shell(
                    ["monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"])
        else:
            self._adb_shell(
                ["monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"])

        deadline = time.time() + config.APP_FRONT_TIMEOUT
        while time.time() < deadline:
            if self.is_foreground(package):
                log.info("%s 已进入前台", config.APP_NAME)
                return True
            time.sleep(0.5)
        log.warning("%ss 内未检测到 %s 进入前台", config.APP_FRONT_TIMEOUT, config.APP_NAME)
        return False
