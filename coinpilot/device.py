# -*- coding: utf-8 -*-
"""设备层：统一封装 uiautomator2 与 adb 两种后端。

- 优先用 uiautomator2（截图、点击、层级都更快）；
- u2 不可用时自动退回 adb（screencap / input / uiautomator dump）；
- 上层页面和任务只依赖这里的接口，不关心后端。
"""
import base64
import io
import logging
import os
import random
import re
import tempfile
import time
from contextlib import contextmanager

import adbutils
from PIL import Image

from . import runtime_defaults as defaults, timing
from .screen import Screen, parse_nodes

log = logging.getLogger(__name__)


class DeviceError(RuntimeError):
    pass


def jittered_point(bounds, jitter_px: int = None):
    """在控件内部随机取一个点：中心 ± jitter，并留出 20% 边缘安全区。

    bounds 很小时安全区会自动收缩，保证落点仍在控件内。
    """
    x1, y1, x2, y2 = bounds
    if x2 <= x1 or y2 <= y1:
        return None
    jitter = defaults.TAP_JITTER_MAX_PX if jitter_px is None else jitter_px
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
        self._last_dump_reset = 0.0
        self._last_adb_dump_output = ""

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

    def _ensure_connected(self, timeout: float = defaults.DEVICE_READY_TIMEOUT) -> None:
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

    def _touch_io(self) -> None:
        """设备操作前检查 watchdog，并刷新 IO 时钟。"""
        watchdog = getattr(self, "watchdog", None)
        if watchdog is None:
            return
        watchdog.check()
        watchdog.touch_io()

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

    def _reset_dump_service(self) -> None:
        """层级连续为空时重启 uiautomator 服务。

        实测（2026-12-25，0.202）：u2 服务存活时 adb ``uiautomator dump``
        会直接失败（输出 Killed、不产出文件），所以必须真正重启 u2 服务：

        - 父进程持有自己启动的服务（``_process`` 非空）时，直接
          ``reset_uiautomator()`` 会 kill 旧服务并重新拉起；
        - 不能放到子进程里 ``u2.connect().reset_uiautomator()``：新连接的
          ``_process`` 为空，/ping 存活时不会 kill 任何进程，只会空等
          10 秒后原样返回；
        - 没有可用 u2 句柄时，结束设备端服务进程再重连（``u2.connect()``
          发现 /ping 失败会自动重新 launch）。
        """
        now = time.time()
        if now - self._last_dump_reset < defaults.DUMP_RESET_COOLDOWN:
            return
        self._last_dump_reset = now
        detail = getattr(self, "_last_adb_dump_output", "")
        if detail:
            log.warning("uiautomator 层级连续为空，重置 uiautomator 服务 ..."
                        "（adb dump: %s）", detail[:160])
        else:
            log.warning("uiautomator 层级连续为空，重置 uiautomator 服务 ...")
        u2 = self._u2
        if u2 is not None and getattr(u2, "_process", None) is not None:
            try:
                u2.reset_uiautomator()
                return
            except Exception as e:
                log.warning("重置 uiautomator 服务失败: %s，改为重启设备端服务",
                            e)
        self._restart_u2_server()

    def _restart_u2_server(self) -> None:
        """结束设备端 uiautomator2 服务进程并重连（connect 会自动拉起）。"""
        self._u2 = None
        try:
            # 方括号写法避免 pkill -f 匹配到本命令自己的 sh 进程
            self._adb_shell("pkill -f 'wetest[.]uia2[.]Main'",
                            timeout=defaults.ADB_SHELL_TIMEOUT)
        except Exception as e:
            log.debug("停止设备端 uiautomator2 服务失败（忽略）: %s", e)
        time.sleep(0.5)
        self._reconnect_u2()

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

    def _adb_shell(self, cmd, timeout: float = None):
        """adb shell 失败时重连并重试一次（无线调试偶尔会断）。

        adb 默认超时 600s，uiautomator 服务卡住时会把任务挂死；统一用一个
        更短的默认超时。需要更长的调用（如安装）可显式传 timeout。
        """
        self._touch_io()
        timeout = defaults.ADB_SHELL_TIMEOUT if timeout is None else timeout
        last = None
        for attempt in range(2):
            try:
                return self._adb_device.shell(cmd, timeout=timeout)
            except Exception as e:
                last = e
                if attempt == 0:
                    log.warning("adb 命令失败/超时（%.0fs），尝试重连: %s",
                                timeout, e)
                    self._reconnect_adb()
                    time.sleep(0.8)
        raise last

    def shell(self, cmd, timeout: float = None) -> str:
        """执行一条 adb shell 命令（带断线重连重试），供只读查询复用。"""
        return self._adb_shell(cmd, timeout=timeout)

    # ---------- 基础操作 ----------
    def _u2_screenshot(self):
        """u2 截图，显式带短 HTTP 超时（默认 300s 会挂死任务）。"""
        data = self._u2.jsonrpc.takeScreenshot(
            1, 80, http_timeout=defaults.DUMP_HTTP_TIMEOUT)
        if not data:
            return None
        return Image.open(io.BytesIO(base64.b64decode(data)))

    def screenshot(self) -> Image.Image:
        self._touch_io()
        if self._u2 is not None:
            try:
                img = self._u2_screenshot()
                if img is not None:
                    return img.convert("RGB")
                log.warning("u2 截图返回空，本次改用 adb（保留 u2 连接）")
            except Exception as e:
                log.warning("u2 截图失败/超时，改用 adb: %s", e)
            # 注意：不能因为一次截图失败就把 self._u2 置空——u2 服务可能仍
            # 正常（层级还能抓），而 u2 服务存活时 adb uiautomator dump 会
            # 直接失败，置空后 dump 将永远没有可用后端（2026-12-25 实测）。

        remote = "/sdcard/_coinpilot_screen.png"
        local = os.path.join(tempfile.gettempdir(), "_coinpilot_screen.png")
        last_error = None
        for attempt in range(2):
            try:
                os.remove(local)
            except OSError:
                pass
            self._adb_shell(f"screencap -p {remote}")
            self._adb_device.sync.pull(remote, local)
            try:
                return Image.open(local).convert("RGB")
            except Exception as e:
                last_error = e
                log.warning("adb 截图无效（第 %d/2 次）: %s", attempt + 1, e)
                time.sleep(0.5)
        raise DeviceError(f"adb 截图失败: {last_error}")

    @staticmethod
    def _valid_dump(xml: str) -> bool:
        return bool(xml) and "</hierarchy>" in xml and "<node" in xml

    def _adb_dump_once(self) -> str:
        """用 adb ``uiautomator dump`` 抓一次层级（先删旧文件避免读到脏数据）。

        失败时（例如 u2 服务存活导致 ``uiautomator dump`` 输出 Killed）记录
        原始输出，供重置日志诊断；不能只看 cat 的 No such file 报错。
        """
        self._adb_shell("rm -f /sdcard/_coinpilot_ui.xml",
                        timeout=defaults.ADB_DUMP_TIMEOUT)
        out = self._adb_shell("uiautomator dump /sdcard/_coinpilot_ui.xml",
                              timeout=defaults.ADB_DUMP_TIMEOUT)
        xml = self._adb_shell("cat /sdcard/_coinpilot_ui.xml",
                              timeout=defaults.ADB_DUMP_TIMEOUT) or ""
        if not self._valid_dump(xml):
            self._last_adb_dump_output = (out or "").strip()
            log.debug("adb uiautomator dump 未产出有效层级: %s",
                      self._last_adb_dump_output[:200])
        else:
            self._last_adb_dump_output = ""
        return xml

    @contextmanager
    def adb_dump_mode(self):
        """临时切到 adb 后端（长 H5 列表定位兜底）。

        uiautomator2 常驻 UiAutomation 在长 WebView 列表滚动若干屏后会丢失
        H5 节点（43.1 实测），且会阻止 adb ``uiautomator dump`` 启动。
        临时停掉 u2 服务后，dump / app_current / window_size / screenshot /
        press_back 都会自动回退到 adb 实现，拿到完整 DOM 与可见节点 bounds。
        退出时恢复 u2 连接；恢复失败则保持 adb 后端（功能不受影响）。
        """
        u2 = self._u2
        if u2 is not None:
            try:
                u2.stop_uiautomator()
            except Exception as e:
                log.debug("暂停 uiautomator2 失败（忽略）: %s", e)
            self._u2 = None
        try:
            yield self
        finally:
            if u2 is not None:
                try:
                    u2.start_uiautomator()
                    self._u2 = u2
                except Exception as e:
                    log.warning("恢复 uiautomator2 失败，继续使用 adb 后端: %s",
                                e)
                    self._u2 = None

    def _u2_dump_once(self) -> str:
        if self._u2 is None:
            return ""
        return self._u2.jsonrpc.dumpWindowHierarchy(
            False, self._u2.settings["max_depth"],
            http_timeout=defaults.DUMP_HTTP_TIMEOUT) or ""

    def dump(self, retries: int = 3) -> str:
        """获取控件树。空/截断结果会重试，避免转场或无线抖动导致误判。

        uiautomator2 的 HTTP 默认超时是 300s，视频流/直播页偶发卡住会把
        任务挂死；这里显式传短超时，超时后本次及后续都回退 adb dump。
        """
        self._touch_io()
        last = ""
        for _ in range(retries):
            if self._u2 is not None:
                try:
                    last = self._u2_dump_once()
                except Exception as e:
                    log.warning("u2 获取层级失败/超时（%.1fs），改用 adb: %s",
                                defaults.DUMP_HTTP_TIMEOUT, e)
                    self._u2 = None

            if not self._valid_dump(last):
                try:
                    last = self._adb_dump_once()
                except Exception as e:
                    log.warning("adb 获取层级失败/超时: %s", e)
                    self._reconnect_adb()
                    # uiautomator 服务卡住时不要连续重试（每次都要等超时）；
                    # 返回已有结果，让上层按自己的节奏再采样。
                    self._reset_dump_service()
                    return self._retry_after_reset(last)

            if self._valid_dump(last):
                return last
            time.sleep(0.8)

        # 两种后端都拿不到节点：多半是 uiautomator 服务卡死，重启它。
        self._reset_dump_service()
        return self._retry_after_reset(last)

    def _retry_after_reset(self, last: str) -> str:
        """重置 uiautomator 服务后立刻再抓一次，尽快恢复。"""
        if self._u2 is None:
            self._reconnect_u2()
        if self._u2 is None:
            return last or ""
        try:
            retry = self._u2_dump_once()
            if self._valid_dump(retry):
                return retry
        except Exception as e:
            log.warning("重置后 u2 获取层级仍失败: %s", e)
            self._u2 = None
        return last or ""

    def snapshot(self, image: bool = False) -> Screen:
        """采集一次统一快照（包名/Activity/控件树，截图可选）。

        识别器与页面识别共用同一份快照，避免同一决策内重复 dump。
        """
        return Screen.capture(self, image=image)

    def has_desc(self, desc: str) -> bool:
        """界面里是否存在指定 content-desc 的控件（比整棵 dump 快）。"""
        if self._u2 is not None:
            try:
                return bool(self._u2(description=desc).exists(timeout=0))
            except Exception:
                self._u2 = None
        return f'content-desc="{desc}"' in self.dump()

    def _nodes(self):
        """当前界面的节点快照（统一由 screen.parse_nodes 解析）。"""
        return parse_nodes(self.dump())

    def find_bounds(self, desc: str):
        """返回 content-desc 完全匹配的第一个控件的 (x1, y1, x2, y2)。"""
        for n in self._nodes():
            if n.desc == desc and n.area > 0:
                return n.bounds
        return None

    def find_bounds_prefix(self, prefix: str, clickable: bool = True, min_x: int = 0):
        """content-desc 以 prefix 开头的控件（可选只看可点击、限制在右半屏）。"""
        for n in self._nodes():
            if not n.desc.startswith(prefix):
                continue
            if clickable and not n.clickable:
                continue
            if n.area > 0 and n.bounds[0] >= min_x:
                return n.bounds
        return None

    def find_clickable_descs(self, min_x: int = 0):
        """一次 dump 取出所有可点击节点：{content-desc: bounds}。"""
        result = {}
        for n in self._nodes():
            if not n.clickable or not n.desc or n.area <= 0:
                continue
            if n.bounds[0] >= min_x:
                result.setdefault(n.desc, n.bounds)
        return result

    def find_bounds_by_resource_id(self, resource_id: str):
        for n in self._nodes():
            if n.rid == resource_id and n.area > 0:
                return n.bounds
        return None

    def find_text_by_resource_id(self, resource_id: str):
        """resource-id 对应节点的 text；节点不存在返回 None，文本为空返回 ""。"""
        for n in self._nodes():
            if n.rid == resource_id:
                return n.text
        return None

    def find_bounds_by_text(self, text: str):
        for n in self._nodes():
            if n.text == text and n.area > 0:
                return n.bounds
        return None

    def set_text(self, text: str, resource_id: str = None) -> None:
        """向输入框写入文本。中文依赖 uiautomator2 的 ACTION_SET_TEXT。"""
        self._touch_io()
        if self._u2 is not None:
            sel = self._u2(resourceId=resource_id) if resource_id else self._u2(focused=True)
            sel.set_text(text)
            return
        if not text.isascii():
            raise DeviceError("adb 后端无法输入中文（缺少 uiautomator2）")
        self._adb_shell(["input", "text", text.replace(" ", "%s")])

    def tap(self, x: int, y: int) -> None:
        """点击。

        与 ``swipe`` 同理，优先走 adb ``input tap``：uiautomator2 注入的
        点击在快手信息流的「看全集」等控件上会被识别成长按，弹出
        「分享给朋友」浮层而不是进入短剧详情页。
        """
        try:
            self._adb_shell(["input", "tap", str(x), str(y)])
            return
        except Exception as e:
            log.warning("adb 点击失败，改用 u2: %s", e)
        if self._u2 is not None:
            self._u2.click(x, y)

    def click_bounds(self, bounds):
        """在控件内部随机取点点击，避免每次都命中同一个像素。"""
        point = jittered_point(bounds)
        if point is None:
            return None
        self.tap(*point)
        log.debug("点击随机点 (%d, %d)，控件 %s", point[0], point[1], bounds)
        return point

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.25) -> None:
        """滑动。

        优先走 adb ``input swipe``：uiautomator2 的注入式 swipe 在快手
        短视频/短剧播放页会被识别成长按，弹出「分享给朋友」浮层（分享到
        微信/不感兴趣/举报/倍速菜单），导致上滑切视频失效。adb 的
        ``input swipe`` 实测能正常切到下一个视频/下一集。
        """
        try:
            self._adb_shell(
                ["input", "swipe", str(x1), str(y1), str(x2), str(y2),
                 str(int(duration * 1000))])
            return
        except Exception as e:
            log.warning("adb 滑动失败，改用 u2: %s", e)
        if self._u2 is not None:
            self._u2.swipe(x1, y1, x2, y2, duration=duration)

    def scroll_drag(self, x1: int, y1: int, x2: int, y2: int,
                    duration: float = 0.35, hold: float = 0.18,
                    steps: int = 8) -> None:
        """无惯性拖拽滚动（用于列表滚动，替代会触发 fling 的 input swipe）。

        adb ``input swipe`` 松手时保留滑动速度，RecyclerView 会按惯性继续
        滚动，距离不可控且常冲过目标。这里通过 uiautomator2 分段注入
        DOWN → MOVE → UP，并在松手前停顿 ``hold`` 秒，让速度归零后再抬手，
        滚动距离只由手势位移决定。

        u2 不可用时（如河马 ``adb_dump_mode`` 临时停掉 u2）改用 adb
        ``input motionevent`` 分段注入实现同样的无惯性拖拽；设备不支持时
        再回退到 ``input swipe``。
        """
        if self._u2 is not None:
            touch = self._u2.touch
            ok = False
            try:
                touch.down(x1, y1)
                for i in range(1, steps + 1):
                    x = int(round(x1 + (x2 - x1) * i / steps))
                    y = int(round(y1 + (y2 - y1) * i / steps))
                    touch.move(x, y)
                    time.sleep(duration / steps)
                time.sleep(hold)
                ok = True
            except Exception as e:
                log.warning("u2 拖拽失败，改用 adb 滑动: %s", e)
            finally:
                try:
                    touch.up(x2, y2)
                except Exception:
                    pass
            if ok:
                return
        elif self._adb_motion_drag(x1, y1, x2, y2,
                                   duration=duration, hold=hold, steps=steps):
            return
        self.swipe(x1, y1, x2, y2, duration=duration + hold)

    def _adb_motion_drag(self, x1: int, y1: int, x2: int, y2: int,
                         duration: float = 0.35, hold: float = 0.18,
                         steps: int = 8) -> bool:
        """adb 后端无惯性拖拽：DOWN → 分段 MOVE → 停顿 → UP。

        每次 ``input motionevent`` 是独立进程，但输入分发器会保持按下状态，
        分段注入可生效（Android 12 / SDK 31 实测）。设备不支持 motionevent
        时返回 False，由调用方回退 ``swipe``。
        """
        cmds = [f"input motionevent DOWN {x1} {y1}"]
        for i in range(1, steps + 1):
            x = int(round(x1 + (x2 - x1) * i / steps))
            y = int(round(y1 + (y2 - y1) * i / steps))
            cmds.append(f"input motionevent MOVE {x} {y}")
        if hold > 0:
            cmds.append(f"sleep {hold:.2f}")
        cmds.append(f"input motionevent UP {x2} {y2}")
        try:
            out = self._adb_shell("; ".join(cmds), timeout=10.0) or ""
        except Exception as e:
            log.debug("adb motionevent 拖拽失败（忽略）: %s", e)
            return False
        if "Unknown command" in out or "Usage:" in out:
            return False
        return True

    def swipe_up(self, start_ratio=None, end_ratio=None,
                 x_range=None, duration_range=None) -> None:
        """基础函数：一次随机起点/时长的上滑（切换下一个视频）。

        视频流和广告视频流都用它，避免各任务重复写坐标抖动代码。

        ``start_ratio`` / ``end_ratio`` 可以是单个比例，也可以是
        ``(min, max)`` 区间：传区间时在区间内均匀取点（起点、终点、时长
        都随机，减少固定手势特征）；传单值时保留原来的小抖动。
        ``x_range`` 为 ``(min, max)`` 横向起点区间，默认屏幕中线 ±5%；
        传了 ``x_range`` 会附加 ±2% 屏宽的横向漂移，让轨迹略微倾斜。
        """
        w, h = self.window_size()
        jy = int(h * defaults.SWIPE_Y_JITTER_RATIO)

        if x_range is None:
            jx = int(w * defaults.SWIPE_X_JITTER_RATIO)
            x1 = w // 2 + random.randint(-jx, jx)
            x2 = x1
        else:
            x1 = int(w * random.uniform(*x_range))
            drift = int(w * defaults.SWIPE_X_DRIFT_RATIO)
            x2 = x1 + random.randint(-drift, drift) if drift else x1

        y1 = self._swipe_coord(h, start_ratio,
                               defaults.SWIPE_START_RATIO, jy)
        y2 = self._swipe_coord(h, end_ratio,
                               defaults.SWIPE_END_RATIO, jy)
        if duration_range is None:
            duration = random.uniform(
                defaults.SWIPE_DURATION_MIN, defaults.SWIPE_DURATION_MAX)
        else:
            duration = random.uniform(*duration_range)
        log.debug("上滑 (%d,%d) -> (%d,%d)，时长 %.2fs",
                  x1, y1, x2, y2, duration)
        self.swipe(x1, y1, x2, y2, duration=duration)

    @staticmethod
    def _swipe_coord(size: int, value, default: float, jitter: int) -> int:
        if value is None:
            value = default
        if isinstance(value, (tuple, list)):
            return int(size * random.uniform(*value))
        return int(size * value) + random.randint(-jitter, jitter)

    def press_back(self) -> None:
        self._touch_io()
        if self._u2 is not None:
            try:
                self._u2.press("back")
                return
            except Exception as e:
                log.warning("u2 按键失败，改用 adb: %s", e)
                self._u2 = None
        self._adb_shell(["input", "keyevent", "KEYCODE_BACK"])

    def window_size(self):
        self._touch_io()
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

    # ---------- 亮屏 / 锁屏 ----------
    _KEYGUARD_RE = re.compile(
        r"mDreamingLockscreen=true|mShowingLockscreen=true|"
        r"mKeyguardShowing=true|isStatusBarKeyguard=true|"
        r"showingLockscreen=true|keyguardShowing=true|"
        r"keyguard_lock_screen_panel|hw_keyguard_indication_text|"
        r"使用指纹或上滑解锁",
        re.IGNORECASE)

    def _keyguard_visible(self, output: str) -> bool:
        if not output:
            return False
        if self._KEYGUARD_RE.search(output):
            return True
        for line in output.splitlines():
            if ("mCurrentFocus" in line or "mFocusedApp" in line) and (
                    "keyguard" in line.lower()
                    or "notificationshade" in line.lower()):
                return True
        return False

    def is_screen_on(self) -> bool:
        """屏幕是否亮着；读取失败时按亮屏处理，避免误伤正常执行。"""
        try:
            out = self._adb_shell("dumpsys power") or ""
        except Exception as e:
            log.debug("读取电源状态失败（忽略）: %s", e)
            return True
        m = re.search(r"mWakefulness=(\w+)", out)
        if m:
            return m.group(1).lower() == "awake"
        m = re.search(r"Display Power:\s*state=(\w+)", out)
        if m:
            return m.group(1).upper() == "ON"
        return True

    def is_locked(self) -> bool:
        """当前是否处于锁屏（keyguard）状态；读取失败按未锁屏处理。"""
        for command in ("dumpsys window", "dumpsys window policy"):
            try:
                out = self._adb_shell(command) or ""
            except Exception as e:
                log.debug("读取锁屏状态失败（%s，忽略）: %s", command, e)
                continue
            if self._keyguard_visible(out):
                return True
        return False

    def keep_screen_awake(self) -> bool:
        """插电时保持常亮，避免任务间隔/长等待期间自动熄屏锁屏。"""
        try:
            self._adb_shell(["svc", "power", "stayon", "true"])
            log.info("已设置设备插电常亮（svc power stayon true）")
            return True
        except Exception as e:
            log.warning("设置设备常亮失败（忽略）: %s", e)
            return False

    def wake_and_unlock(self, retries: int = 2) -> bool:
        """点亮屏幕并尝试上滑解锁；返回最终是否亮屏且未锁屏。

        只做无密码场景的唤醒/上滑解锁；如果设备设置了密码/指纹而无法解锁，
        返回 False，由调用方给出明确的“设备锁屏”原因，而不是干等导航超时。
        """
        if not self.is_screen_on():
            log.info("设备熄屏，发送唤醒键")
            try:
                self._adb_shell(["input", "keyevent", "KEYCODE_WAKEUP"])
            except Exception as e:
                log.warning("唤醒设备失败: %s", e)
            time.sleep(0.6)
        if not self.is_locked():
            return True
        try:
            w, h = self.window_size()
        except Exception:
            w, h = 1080, 2340
        for attempt in range(1, max(1, retries) + 1):
            log.info("设备处于锁屏状态，尝试上滑解锁（第 %d/%d 次）",
                     attempt, max(1, retries))
            try:
                self.swipe(w // 2, int(h * 0.85), w // 2, int(h * 0.25),
                           duration=0.25)
            except Exception as e:
                log.warning("上滑解锁失败: %s", e)
            time.sleep(0.8)
            if not self.is_locked():
                log.info("设备已解锁")
                return True
        log.warning("设备仍处于锁屏状态（可能需要密码/指纹），无法自动解锁")
        return False

    # ---------- 应用 ----------
    def app_current(self):
        """返回 (package, activity)，拿不到时返回 ('', '')。

        统一走 ``_adb_shell``（30 秒超时 + 断线重连一次）：uiautomator2 的
        ``app_current()`` 内部是 adbutils 的 ``dumpsys window``，默认 socket
        超时 600 秒，无线 adb 抖动时会把任务卡住 10 分钟（watchdog 只能在
        下一次设备操作前发现，无法中断阻塞中的调用）。
        """
        out = self._adb_shell(
            "dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'")
        m = re.search(r"([\w.]+)/([\w.$]+)", out)
        return (m.group(1), m.group(2)) if m else ("", "")

    def is_foreground(self, package: str) -> bool:
        if not package:
            raise ValueError("is_foreground requires an application package")
        return self.app_current()[0] == package

    def ensure_webview_accessibility(self, packages=()) -> bool:
        """确保 WebView 把 H5 DOM 暴露给 uiautomator（Android 10 必需）。

        Android 10（如 43.250）上 Huawei WebView 默认不生成 H5 无障碍节点，
        福利中心等 H5 页面 dump 只有 WebView 外壳、没有「看剧领金币」等
        文本，导致领取/签到找不到按钮。WebView 启动时读取
        ``/data/local/tmp/webview-command-line``，加入
        ``--force-renderer-accessibility`` 后即可在 dump 中看到 H5 节点。

        命令只在 WebView 初始化时读取，所以首次写入后需要重启应用；
        传入 ``packages`` 会 force-stop 它们，交由后续导航重新拉起。
        返回是否发生了写入（已有该 flag 时什么都不做，返回 False）。
        """
        path = defaults.WEBVIEW_COMMAND_LINE_FILE
        flag = defaults.WEBVIEW_ACCESSIBILITY_FLAG
        try:
            out = self._adb_shell(
                ["sh", "-c", f"cat {path} 2>/dev/null || true"]) or ""
        except Exception as e:
            log.warning("读取 WebView 启动参数失败（忽略）: %s", e)
            out = ""
        lines = [line.strip() for line in out.splitlines() if line.strip()]
        if flag in lines:
            return False
        lines.append(flag)
        content = "\n".join(lines) + "\n"
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        try:
            self._adb_shell(
                ["sh", "-c",
                 f"echo {encoded} | base64 -d > {path}"])
        except Exception as e:
            log.warning("写入 WebView 启动参数失败（忽略）: %s", e)
            return False
        log.info("已启用 WebView 渲染辅助功能（%s），H5 页面控件将可识别",
                 flag)
        for package in packages or ():
            if not package:
                continue
            log.info("WebView 启动参数需重启应用生效，先关闭 %s", package)
            self.force_stop(package)
        return True

    def force_stop(self, package: str) -> None:
        """强制停止应用（应用切换 / 重启兜底）。"""
        if not package:
            raise ValueError("force_stop requires an application package")
        self._adb_shell(["am", "force-stop", package])

    def restart_app(self, package: str, name: str = None) -> bool:
        """强制停止后重新启动应用（挂件不渲染时用于恢复）。"""
        if not package:
            raise ValueError("restart_app requires an application package")
        name = name or package
        log.info("重启 %s ...", name)
        self.force_stop(package)
        time.sleep(1.5)
        return self.launch(package, name=name)

    def launch(self, package: str, name: str = None) -> bool:
        """启动应用并等待进入前台。"""
        self._touch_io()
        if not package:
            raise ValueError("launch requires an application package")
        name = name or package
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

        if timing.wait_until(lambda: self.is_foreground(package),
                             defaults.APP_FRONT_TIMEOUT, interval=0.5,
                             desc="等待应用进入前台"):
            log.info("%s 已进入前台", name)
            return True
        log.warning("%ss 内未检测到 %s 进入前台",
                    defaults.APP_FRONT_TIMEOUT, name)
        return False
