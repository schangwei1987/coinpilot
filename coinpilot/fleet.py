# -*- coding: utf-8 -*-
"""多设备 supervisor。

每台设备启动一个独立的 ``coinpilot.worker`` 子进程：各自连接设备、
执行同一份 ``--config``、写自己的日志/状态/设备锁。supervisor 负责：

- 读取设备清单 / adb 设备列表；
- 无线设备预连接（``adb connect`` + 重试）；
- 统一 ``start_at`` 同步启动 barrier；
- 收集退出码，写 fleet 汇总。

一台设备一个进程，避免 u2/adb 阻塞、全局日志上下文互相影响。
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .apps.registry import UnknownAppError, get_app
from .plan import PlanError, resolve_value
from .runtime.state import safe_name

try:
    import adbutils
except Exception:  # pragma: no cover - 依赖缺失时给出明确错误
    adbutils = None

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent

_FLEET_KEYS = {"version", "name", "devices"}
_DEVICE_KEYS = {"serial", "name", "apps", "enabled", "start_delay"}


class FleetError(RuntimeError):
    """设备清单或运行参数错误。"""


@dataclass
class FleetDevice:
    serial: str
    name: str = ""
    apps: tuple[str, ...] = ()
    enabled: bool = True
    start_delay: Any = 0

    @property
    def label(self) -> str:
        return self.name or self.serial


@dataclass
class FleetRun:
    device: FleetDevice
    proc: subprocess.Popen | None = None
    console_log: Path | None = None
    log_root: Path | None = None
    error: str = ""


# ---------------------------------------------------------------- 设备清单
def load_devices(path: str | Path) -> list[FleetDevice]:
    device_path = Path(path)
    try:
        text = device_path.read_text(encoding="utf-8-sig")
    except OSError as e:
        raise FleetError(f"无法读取设备清单 {device_path}: {e}") from e
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise FleetError(f"设备清单 {device_path} 解析失败: {e}") from e

    if not isinstance(raw, dict):
        raise FleetError("设备清单顶层必须是对象/表")
    unknown = sorted(set(raw) - _FLEET_KEYS)
    if unknown:
        raise FleetError(
            f"设备清单包含未知键 {', '.join(unknown)}；"
            f"可用键: {', '.join(sorted(_FLEET_KEYS))}")

    version = raw.get("version", 1)
    if isinstance(version, bool) or version != 1:
        raise FleetError(f"不支持的设备清单版本 {version!r}（当前只支持 1）")

    raw_devices = raw.get("devices")
    if not isinstance(raw_devices, list) or not raw_devices:
        raise FleetError("devices 必须是非空数组，例如 [[devices]]")

    devices: list[FleetDevice] = []
    seen: set[str] = set()
    for index, item in enumerate(raw_devices, 1):
        where = f"devices[{index}]"
        if not isinstance(item, dict):
            raise FleetError(f"{where} 必须是对象/表")
        unknown = sorted(set(item) - _DEVICE_KEYS)
        if unknown:
            raise FleetError(
                f"{where} 包含未知键 {', '.join(unknown)}；"
                f"可用键: {', '.join(sorted(_DEVICE_KEYS))}")

        serial = item.get("serial")
        if not isinstance(serial, str) or not serial.strip():
            raise FleetError(f"{where}.serial 必须是非空字符串")
        serial = serial.strip()
        if serial in seen:
            raise FleetError(f"devices 中 serial 重复: {serial}")
        seen.add(serial)

        name = item.get("name", "")
        if not isinstance(name, str):
            raise FleetError(f"{where}.name 必须是字符串")

        apps_raw = item.get("apps", [])
        if not isinstance(apps_raw, list):
            raise FleetError(f"{where}.apps 必须是字符串数组")
        apps: list[str] = []
        for app_name in apps_raw:
            if not isinstance(app_name, str) or not app_name.strip():
                raise FleetError(f"{where}.apps 必须是非空字符串数组")
            try:
                apps.append(get_app(app_name).key)
            except UnknownAppError as e:
                raise FleetError(f"{where}.apps {e}") from e

        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise FleetError(f"{where}.enabled 必须是 true/false")

        start_delay = item.get("start_delay", 0)
        if (isinstance(start_delay, bool)
                or not isinstance(start_delay, (int, float, str))):
            raise FleetError(
                f"{where}.start_delay 必须是数字或随机表达式")
        try:
            probe = resolve_value(start_delay)
        except PlanError as e:
            raise FleetError(f"{where}.start_delay 表达式错误: {e}") from e
        if isinstance(probe, bool) or not isinstance(probe, (int, float)):
            raise FleetError(f"{where}.start_delay 必须解析为数字")

        devices.append(FleetDevice(
            serial=serial,
            name=name.strip(),
            apps=tuple(apps),
            enabled=enabled,
            start_delay=start_delay,
        ))
    return devices


def resolve_devices(args) -> list[FleetDevice]:
    """从 --fleet / --devices / --all-devices 解析启用的设备。"""
    sources = [bool(args.fleet), bool(args.devices), bool(args.all_devices)]
    if sum(sources) > 1:
        raise FleetError("--fleet / --devices / --all-devices 只能选一个")
    if not any(sources):
        raise FleetError("未指定设备；使用 --fleet / --devices / --all-devices")

    if args.fleet:
        devices = load_devices(args.fleet)
    elif args.devices:
        serials = [part.strip()
                   for part in str(args.devices).replace("，", ",").split(",")
                   if part.strip()]
        if not serials:
            raise FleetError("--devices 不能为空")
        seen: set[str] = set()
        devices = []
        for serial in serials:
            if serial in seen:
                continue
            seen.add(serial)
            devices.append(FleetDevice(serial=serial))
    else:
        states = _adb_states()
        if not states:
            raise FleetError("adb 当前没有设备")
        devices = [FleetDevice(serial=serial) for serial in states]

    enabled = [device for device in devices if device.enabled]
    if not enabled:
        raise FleetError("没有启用的设备")
    return enabled


# ---------------------------------------------------------------- 预连接
def _adb_states() -> dict[str, str]:
    if adbutils is None:
        raise FleetError("adbutils 不可用，无法发现设备")
    return {d.serial: getattr(d, "state", "device")
            for d in adbutils.adb.device_list()}


def preconnect(serial: str, *, retries: int = 3, interval: float = 2.0,
               timeout: float = 10.0, states_fn=None, connect_fn=None,
               sleep=time.sleep, clock=time.monotonic) -> bool:
    """确认设备在线；无线设备不在列表时自动 ``adb connect``。"""
    states_fn = states_fn or _adb_states
    if connect_fn is None:
        if adbutils is None:
            raise FleetError("adbutils 不可用，无法连接无线设备")
        connect_fn = lambda value: adbutils.adb.connect(value)

    wireless = ":" in serial
    attempts = max(1, retries if wireless else 1)
    for attempt in range(1, attempts + 1):
        try:
            if states_fn().get(serial) == "device":
                log.info("%s 已在线", serial)
                return True
        except FleetError:
            raise
        except Exception as e:
            log.warning("%s 查询设备状态失败: %s", serial, e)

        if wireless:
            try:
                result = connect_fn(serial)
                log.info("%s adb connect: %s", serial, result)
            except Exception as e:
                log.warning("%s adb connect 失败（第 %d/%d 次）: %s",
                            serial, attempt, attempts, e)

        deadline = clock() + max(0.0, timeout)
        while clock() < deadline:
            sleep(0.5)
            try:
                if states_fn().get(serial) == "device":
                    log.info("%s 已就绪", serial)
                    return True
            except FleetError:
                raise
            except Exception:
                pass

        if attempt < attempts:
            sleep(interval)

    log.error("%s 预连接失败", serial)
    return False


# ---------------------------------------------------------------- worker
def _resolve_delay(value: Any) -> float:
    try:
        resolved = resolve_value(value)
    except PlanError as e:
        log.warning("start_delay 解析失败（按 0 处理）: %s", e)
        return 0.0
    if isinstance(resolved, bool) or not isinstance(resolved, (int, float)):
        log.warning("start_delay 不是数字（按 0 处理）: %r", resolved)
        return 0.0
    return max(0.0, float(resolved))


def build_worker_cmd(device: FleetDevice, args, fleet_dir: Path,
                     start_at: float | None) -> list[str]:
    cmd = [
        sys.executable, "-m", "coinpilot.worker",
        "--serial", device.serial,
        "--config", str(Path(args.config).resolve()),
        "--log-dir", str(fleet_dir.resolve()),
    ]
    if device.apps:
        cmd.extend(["--only-apps", ",".join(device.apps)])
    if start_at is not None:
        cmd.extend(["--start-at", f"{start_at:.3f}"])
    if getattr(args, "fresh", False):
        cmd.append("--fresh")
    if getattr(args, "verbose", False):
        cmd.append("--verbose")
    if getattr(args, "log_level", None):
        cmd.extend(["--log-level", args.log_level])
    return cmd


def _worker_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    old_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (str(REPO_ROOT)
                         + (os.pathsep + old_path if old_path else ""))
    return env


def _setup_fleet_logging(fleet_dir: Path,
                         verbose: bool = False) -> list[logging.Handler]:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    try:
        handlers.append(logging.FileHandler(
            fleet_dir / "supervisor.log", encoding="utf-8"))
    except OSError as e:
        print(f"无法写入 supervisor.log: {e}", file=sys.stderr)
    logging.basicConfig(level=level, handlers=handlers,
                        format="%(asctime)s [%(levelname)s] %(message)s",
                        datefmt="%H:%M:%S", force=True)
    return handlers


def _close_fleet_logging(handlers: list[logging.Handler]) -> None:
    root = logging.getLogger()
    for handler in handlers:
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 汇总
def _write_summary(fleet_dir: Path, summary: dict) -> None:
    tmp = fleet_dir / "summary.json.tmp"
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    os.replace(tmp, fleet_dir / "summary.json")


def _print_summary(rows: list[dict]) -> None:
    print("\n多设备执行结果：")
    for row in rows:
        print(f"  {row['name']:<16} {row['status']:<10} "
              f"exit={row['exit_code']:<3} {row['log_root']}")
    if not rows:
        print("  （无在线设备）")


def _run_fleet_online(args, devices: list[FleetDevice], fleet_dir: Path,
                      run_id: str, started_at: str) -> int:
    log.info("多设备任务开始：%d 台设备，fleet 目录 %s", len(devices), fleet_dir)

    online: list[FleetDevice] = []
    offline: list[FleetDevice] = []
    for device in devices:
        try:
            ready = preconnect(device.serial)
        except FleetError as e:
            log.error("%s 预连接异常: %s", device.label, e)
            ready = False
        if ready:
            online.append(device)
        else:
            offline.append(device)
            log.warning("%s 预连接失败，跳过", device.label)

    def abort(reason: str, code: int = 2) -> int:
        summary = {
            "schema": 1,
            "fleet_run_id": run_id,
            "fleet_dir": str(fleet_dir),
            "started_at": started_at,
            "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "config": str(Path(args.config).resolve()),
            "sync_start": False,
            "start_lead": float(args.start_lead),
            "devices": [],
            "offline": [
                {"serial": device.serial, "name": device.label}
                for device in offline
            ],
            "interrupted": False,
            "aborted": reason,
        }
        _write_summary(fleet_dir, summary)
        return code

    if offline and getattr(args, "require_all", False):
        log.error("有 %d 台设备未就绪，--require-all 要求整体退出",
                  len(offline))
        return abort("require_all: offline devices")
    if not online:
        log.error("没有可用设备，退出")
        return abort("no online devices")

    sync = getattr(args, "sync_start", None)
    if sync is None:
        sync = len(online) > 1
    base_start = time.time() + (max(0.0, args.start_lead) if sync else 0.0)
    if sync:
        log.info("同步启动：%.1f 秒后开始", args.start_lead)
    else:
        log.info("未启用同步启动，各设备独立开始")

    runs: list[FleetRun] = []
    for device in online:
        delay = _resolve_delay(device.start_delay)
        start_at = base_start + delay
        device_dir = fleet_dir / safe_name(device.serial)
        device_dir.mkdir(parents=True, exist_ok=True)
        console_log = device_dir / "console.log"
        cmd = build_worker_cmd(device, args, fleet_dir, start_at)
        run = FleetRun(device=device, console_log=console_log,
                       log_root=device_dir)
        try:
            stream = open(console_log, "w", encoding="utf-8")
            try:
                run.proc = subprocess.Popen(
                    cmd, stdout=stream, stderr=subprocess.STDOUT,
                    cwd=str(REPO_ROOT), env=_worker_env())
            finally:
                stream.close()
        except Exception as e:
            run.error = f"{type(e).__name__}: {e}"
            log.error("%s 启动 worker 失败: %s", device.label, e)
        runs.append(run)

    interrupted = False
    try:
        while any(run.proc is not None and run.proc.poll() is None
                  for run in runs):
            time.sleep(1.0)
    except KeyboardInterrupt:
        interrupted = True
        log.warning("收到中断，正在停止所有 worker ...")
        for run in runs:
            if run.proc is not None and run.proc.poll() is None:
                run.proc.terminate()
        deadline = time.time() + 8.0
        while (time.time() < deadline
               and any(run.proc is not None and run.proc.poll() is None
                       for run in runs)):
            time.sleep(0.2)
        for run in runs:
            if run.proc is not None and run.proc.poll() is None:
                run.proc.kill()

    rows = []
    for run in runs:
        code = run.proc.poll() if run.proc is not None else -1
        if code is None:
            code = -1
        if interrupted and code != 0:
            status = "interrupted"
        elif code == 0:
            status = "ok"
        else:
            status = "failed"
        rows.append({
            "serial": run.device.serial,
            "name": run.device.label,
            "status": status,
            "exit_code": int(code),
            "log_root": str(run.log_root),
            "console_log": str(run.console_log),
            "error": run.error,
        })

    summary = {
        "schema": 1,
        "fleet_run_id": run_id,
        "fleet_dir": str(fleet_dir),
        "started_at": started_at,
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "config": str(Path(args.config).resolve()),
        "sync_start": bool(sync),
        "start_lead": float(args.start_lead),
        "devices": rows,
        "offline": [
            {"serial": device.serial, "name": device.label}
            for device in offline
        ],
        "interrupted": interrupted,
    }
    _write_summary(fleet_dir, summary)
    _print_summary(rows)

    ok = not interrupted and all(row["exit_code"] == 0 for row in rows)
    log.info("多设备任务结束：%s，汇总 %s",
             "成功" if ok else "有失败", fleet_dir / "summary.json")
    if interrupted:
        return 130
    return 0 if ok else 1


# ---------------------------------------------------------------- 主流程
def run_fleet(args) -> int:
    try:
        if not args.config:
            raise FleetError("多设备模式需要同时指定 --config")
        if getattr(args, "serial", None):
            raise FleetError("多设备模式请使用 --devices / --fleet，"
                             "不要同时传 -s")
        if args.status or args.dry_run or args.list_tasks or args.list_apps:
            raise FleetError("多设备模式不支持 "
                             "--status / --dry-run / --list-tasks / --list-apps")
        if args.only_apps:
            raise FleetError("多设备模式请使用设备清单里的 apps，"
                             "不要传 --only-apps")
        if args.start_lead < 0:
            raise FleetError("--start-lead 不能为负数")
        if not Path(args.config).is_file():
            raise FleetError(f"配置文件不存在: {args.config}")
        devices = resolve_devices(args)
    except FleetError as e:
        print(f"多设备配置错误: {e}", file=sys.stderr)
        return 2

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    fleet_dir = Path(args.log_dir or "logs") / f"fleet-{run_id}"
    try:
        fleet_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"无法创建 fleet 目录 {fleet_dir}: {e}", file=sys.stderr)
        return 2
    handlers = _setup_fleet_logging(
        fleet_dir, verbose=getattr(args, "verbose", False))
    try:
        return _run_fleet_online(args, devices, fleet_dir, run_id, started_at)
    finally:
        _close_fleet_logging(handlers)

