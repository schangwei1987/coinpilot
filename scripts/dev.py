# -*- coding: utf-8 -*-
"""本机开发启动器：在宿主机直接运行控制面和设备代理，替代 Docker Compose。

Docker 仍用于正式部署（`deploy/docker-compose.yml`），本脚本只服务开发：
代码改动无需重建镜像，`web/` 静态文件改完刷新浏览器即可。

用法（在仓库根目录执行）：

    python scripts/dev.py setup            # 初始化本机数据库、用户、代理令牌和代理配置
    python scripts/dev.py setup --reset-password
    python scripts/dev.py server           # 只启动控制面（Web 8080 + 代理连接 8765）
    python scripts/dev.py agent            # 只启动设备代理
    python scripts/dev.py all              # 同时启动，Ctrl+C 依次停止（代理先排空）

配置来源是仓库根目录的 `.env`（已被 gitignore，VS Code 的
`python.terminal.useEnvFile` 也会自动加载它）。`setup` 会补全缺失项。
"""
from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "control.db"
AGENT_CONFIG = DATA_DIR / "agent.toml"
TOOLS_DIR = DATA_DIR / "tools"
DEFAULT_AGENT_NAME = "local-win-1"

_ENV_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


# --------------------------------------------------------------- .env 读写
def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            match = _ENV_LINE.match(line)
            if match:
                values[match.group(1)] = match.group(2).strip().strip('"\'')
    return values


def save_env(updates: dict[str, str]) -> None:
    """只改写给定键，保留注释和其他行。"""
    lines: list[str] = []
    remaining = dict(updates)
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            match = _ENV_LINE.match(line)
            if match and match.group(1) in remaining:
                key = match.group(1)
                lines.append(f"{key}={remaining.pop(key)}")
            else:
                lines.append(line)
    for key, value in remaining.items():
        lines.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")


def _port_free(port: int, host: str = "127.0.0.1") -> bool:
    # Windows 上 SO_REUSEADDR 允许抢占已监听端口，探测时不能设置它，
    # 否则重复启动会误判端口空闲。
    bind_host = "0.0.0.0" if host in ("", "0.0.0.0") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((bind_host, port))
        except OSError:
            return False
    return True


def _probe_host(host: str) -> str:
    """监听所有网卡时，本机探测走回环地址。"""
    return "127.0.0.1" if host in ("", "0.0.0.0", "::") else host


def _wait_port(port: int, host: str = "127.0.0.1",
               timeout: float = 20.0) -> bool:
    target = _probe_host(host)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            if probe.connect_ex((target, port)) == 0:
                return True
        time.sleep(0.2)
    return False


def _web_host(env: dict[str, str]) -> str:
    return (env.get("COINPILOT_WEB_HOST") or "127.0.0.1").strip()


def _console_hosts(host: str) -> list[str]:
    """返回浏览器可用的访问地址主机名；监听 0.0.0.0 时补上局域网 IP。"""
    if host not in ("", "0.0.0.0", "::"):
        return [host]
    hosts = ["127.0.0.1"]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # UDP connect 只查路由，不会真的发包。
            probe.connect(("192.0.2.1", 80))
            lan_ip = probe.getsockname()[0]
        if lan_ip and lan_ip not in hosts and not lan_ip.startswith("127."):
            hosts.append(lan_ip)
    except OSError:
        pass
    return hosts


# ------------------------------------------------------------------ setup
def _scrcpy_server() -> tuple[str, str]:
    """返回本机可用的 scrcpy-server 路径和版本；找不到时返回空值。"""
    version = os.environ.get("SCRCPY_VERSION", "").strip()
    candidates = [
        TOOLS_DIR / "scrcpy-server",
        ROOT / "tmp" / "t6" / "scrcpy-server-v3.1",
    ]
    if os.environ.get("SCRCPY_SERVER_PATH"):
        candidates.insert(0, Path(os.environ["SCRCPY_SERVER_PATH"]))
    for path in candidates:
        if path.is_file():
            if not version:
                match = re.search(r"v(\d+(?:\.\d+)+)", path.name)
                version = match.group(1) if match else "3.1"
            return str(path), version
    exe = shutil.which("scrcpy")
    if exe:
        return "", version or "3.1"
    return "", ""


def _ensure_tools() -> tuple[str, str]:
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    target = TOOLS_DIR / "scrcpy-server"
    if not target.is_file():
        for source in (ROOT / "tmp" / "t6" / "scrcpy-server-v3.1",):
            if source.is_file():
                shutil.copyfile(source, target)
                break
    return _scrcpy_server()


def _adb_path() -> str:
    """TOML 基本字符串里反斜杠要转义，统一输出正斜杠路径。"""
    candidate = (ROOT / ".venv" / "Lib" / "site-packages" / "adbutils"
                 / "binaries" / "adb.exe")
    if candidate.is_file():
        return candidate.as_posix()
    found = shutil.which("adb")
    return Path(found).as_posix() if found else "adb"


def _write_agent_config(agent_id: str, name: str, scrcpy_path: str,
                        scrcpy_version: str) -> None:
    """生成本机代理配置；路径全部指向仓库内的 data/agent-data。"""
    data_agent = (DATA_DIR / "agent-data").as_posix()
    lines = [
        "# 由 scripts/dev.py setup 生成；本机开发用，不要提交（data/ 已忽略）。",
        "# 令牌从环境变量 COINPILOT_AGENT_TOKEN 读取（根目录 .env）。",
        "",
        "[control]",
        'host = "127.0.0.1"',
        "port = 8765",
        "",
        "[agent]",
        f'id = "{agent_id}"',
        f'name = "{name}"',
        "devices = []",
        "discover_usb = true",
        "heartbeat_interval = 30",
        "inventory_interval = 10",
        "connect_timeout = 10",
        "request_timeout = 30",
        f'adb_path = "{_adb_path()}"',
        f'run_root = "{data_agent}/attempts"',
        f'state_root = "{data_agent}/device-state"',
        f'incident_root = "{data_agent}/incidents"',
        "log_spool_max_lines = 20000",
        "log_spool_max_bytes = 16777216",
        "log_chunk_lines = 100",
        "log_flush_interval = 0.2",
        "cancel_grace_seconds = 10",
        "lease_renew_interval = 10",
        "screen_max_size = 1280",
        "screen_max_fps = 15",
        "screen_bitrate = 2000000",
    ]
    if scrcpy_path:
        lines.append(f'scrcpy_server_path = "{Path(scrcpy_path).as_posix()}"')
    if scrcpy_version:
        lines.append(f'scrcpy_version = "{scrcpy_version}"')
    AGENT_CONFIG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_setup(args) -> int:
    sys.path.insert(0, str(ROOT))
    from coinpilot.control.auth import verify_token
    from coinpilot.control.server import _backup_before_migration
    from coinpilot.control.store import ControlStore

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    env = load_env()
    updates: dict[str, str] = {}

    username = env.get("COINPILOT_ADMIN_USER") or "admin"
    password = env.get("COINPILOT_ADMIN_PASSWORD") or ""
    if not password:
        password = secrets.token_urlsafe(12)
        updates["COINPILOT_ADMIN_PASSWORD"] = password
    updates.setdefault("COINPILOT_ADMIN_USER", username)

    backup = _backup_before_migration(DB_PATH, None)
    if backup is not None:
        print(f"[setup] 数据库迁移前已备份：{backup}")

    with ControlStore(DB_PATH) as store:
        if store.user_count() == 0:
            store.create_user(username, password)
            print(f"[setup] 已创建登录用户 {username}")
        elif args.reset_password or not store.verify_user(username, password):
            store.set_user_password(username, password)
            print(f"[setup] 已写入 {username} 的密码（.env 中的值），"
                  "旧会话全部失效")
        else:
            print(f"[setup] 登录用户 {username} 的密码与 .env 一致")

        token = env.get("COINPILOT_AGENT_TOKEN") or ""
        agent = next(
            (item for item in store.list_agents()
             if item["name"] == args.agent_name), None)
        if agent is None and token:
            agent = next(
                (item for item in store.list_agents()
                 if verify_token(token, item["token_hash"] or "")), None)
        if agent is None:
            agent, token = store.create_agent_with_token(args.agent_name)
            updates["COINPILOT_AGENT_TOKEN"] = token
            print(f"[setup] 已创建代理 {agent['name']}（{agent['id']}）")
        elif not verify_token(token, agent["token_hash"] or ""):
            # 明文令牌无法找回，只保存摘要；本机开发直接轮换。
            agent, token = store.rotate_agent_token(agent["id"])
            updates["COINPILOT_AGENT_TOKEN"] = token
            print(f"[setup] 已轮换代理令牌 {agent['name']}（{agent['id']}）")
        else:
            print(f"[setup] 代理令牌有效：{agent['name']}（{agent['id']}）")
        store.checkpoint()
        agent_id, agent_name = agent["id"], agent["name"]

    scrcpy_path, scrcpy_version = _ensure_tools()
    _write_agent_config(agent_id, agent_name, scrcpy_path, scrcpy_version)
    print(f"[setup] 代理配置：{AGENT_CONFIG.relative_to(ROOT)}")
    if scrcpy_path:
        print(f"[setup] scrcpy-server：{scrcpy_path}（v{scrcpy_version}）")
    else:
        print("[setup] 未找到 scrcpy-server，实时屏幕会退回截图模式")

    for key, default in (("COINPILOT_WEB_HOST", "127.0.0.1"),
                         ("COINPILOT_WEB_PORT", "8080"),
                         ("COINPILOT_AGENT_PORT", "8765")):
        # 只补缺失项；已存在的值（如自定义 COINPILOT_WEB_HOST）不要覆盖。
        if key not in env:
            updates.setdefault(key, default)
    save_env(updates)
    print(f"[setup] 环境变量：{ENV_FILE.relative_to(ROOT)}"
          "（登录本机控制台用这个文件，不要用 deploy/.env）")
    if (ROOT / "deploy" / ".env").is_file():
        print("[setup] 注意：deploy/.env 是 Docker 部署的凭据，与本机库不同，"
              "登录会被拒绝")
    print("\n下一步：python scripts/dev.py all"
          "（或 VS Code 里 F5 选择「coinpilot: 全部」）")
    return 0


# -------------------------------------------------------------------- 运行
def _env_int(env: dict[str, str], key: str, default: int) -> int:
    try:
        return int(env.get(key) or default)
    except ValueError:
        return default


def _server_command(env: dict[str, str]) -> list[str]:
    return [
        sys.executable, "-m", "coinpilot.control.server",
        "--db", str(DB_PATH),
        "--log-root", str(DATA_DIR / "logs"),
        "--host", _web_host(env),
        "--port", str(_env_int(env, "COINPILOT_WEB_PORT", 8080)),
        "--agent-host", "127.0.0.1",
        "--agent-port", str(_env_int(env, "COINPILOT_AGENT_PORT", 8765)),
        "--verbose",
    ]


def _agent_command(env: dict[str, str]) -> list[str]:
    return [sys.executable, "-m", "coinpilot.agent",
            "--config", str(AGENT_CONFIG), "--verbose"]


def _popen(command: list[str], env: dict[str, str],
           new_group: bool = False) -> subprocess.Popen:
    kwargs = {}
    if os.name == "nt" and new_group:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    elif new_group:
        kwargs["start_new_session"] = True
    return subprocess.Popen(
        command, cwd=str(ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
        bufsize=1, **kwargs)


class _JobGuard:
    """Windows 作业对象：本进程异常退出时连带结束子进程，避免残留孤儿。"""

    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _JobObjectExtendedLimitInformation = 9

    def __init__(self) -> None:
        self._handle = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.CreateJobObjectW(None, None)
            if not handle:
                return

            class _BasicLimits(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                            ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD),
                            ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t),
                            ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t),
                            ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class _IoCounters(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in (
                    "ReadOperationCount", "WriteOperationCount",
                    "OtherOperationCount", "ReadTransferCount",
                    "WriteTransferCount", "OtherTransferCount")]

            class _ExtendedLimits(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", _BasicLimits),
                            ("IoInfo", _IoCounters),
                            ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = (
                self._JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
            ok = kernel32.SetInformationJobObject(
                handle, self._JobObjectExtendedLimitInformation,
                ctypes.byref(limits), ctypes.sizeof(limits))
            if not ok:
                kernel32.CloseHandle(handle)
                return
            self._handle = handle
            self._kernel32 = kernel32
        except Exception:
            self._handle = None

    def assign(self, proc: subprocess.Popen) -> None:
        if self._handle is None:
            return
        try:
            self._kernel32.AssignProcessToJobObject(
                self._handle, int(proc._handle))  # noqa: SLF001
        except Exception:
            pass

    def assign_self(self) -> None:
        """把启动器自身也放进作业。

        Windows 上 venv 的 python.exe 会再派生一个真实解释器进程，
        只在启动后 assign 子进程会漏掉它；先包住自己，派生出的所有
        子孙进程都会继承作业，父进程被杀时一并结束。
        """
        if self._handle is None:
            return
        try:
            self._kernel32.AssignProcessToJobObject(
                self._handle,
                self._kernel32.GetCurrentProcess())
        except Exception:
            pass


class _SingleInstance:
    """同一时间只允许一个本机开发实例。

    Windows 的 SO_REUSEADDR 语义允许两个进程绑定同一端口，重复启动时
    后一个控制面不会报错，两个代理还会抢同一个连接，所以用文件锁拦住。
    进程退出（包括崩溃）时系统自动释放锁，不会留下需要手工清理的锁文件。
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = open(self.path, "a+", encoding="utf-8")
        except OSError:
            return True  # 拿不到锁文件时不阻塞开发
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()))
        handle.flush()
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._handle.close()
            self._handle = None


def _pump(stream, prefix: str) -> None:
    for line in stream:
        sys.stdout.write(f"{prefix} {line}")
        sys.stdout.flush()


def _stop(proc: subprocess.Popen | None, *, graceful: bool) -> None:
    if proc is None or proc.poll() is not None:
        return
    if graceful and os.name == "nt":
        # 子进程在独立进程组里，Ctrl+Break 只送给它，不会波及本终端。
        try:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        except (OSError, ValueError):
            proc.terminate()
    elif graceful:
        proc.send_signal(signal.SIGTERM)
    else:
        proc.terminate()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()


def _drain_output(proc: subprocess.Popen | None) -> None:
    """进程退出后把剩余日志读干净，避免管道缓冲截断尾部输出。"""
    if proc is None or proc.stdout is None:
        return
    try:
        rest = proc.stdout.read()
    except (OSError, ValueError):
        return
    if rest:
        sys.stdout.write(rest)
        sys.stdout.flush()


def _run(roles: list[str], env: dict[str, str]) -> int:
    base_env = dict(os.environ)
    base_env.update(env)
    base_env.setdefault("PYTHONUTF8", "1")
    base_env.setdefault("PYTHONUNBUFFERED", "1")

    web_host = _web_host(env)
    web_port = _env_int(env, "COINPILOT_WEB_PORT", 8080)
    agent_port = _env_int(env, "COINPILOT_AGENT_PORT", 8765)
    if "server" in roles:
        for name, port, host in (("Web", web_port, web_host),
                                 ("代理连接", agent_port, "127.0.0.1")):
            if not _port_free(port, host):
                print(f"端口 {port}（{name}）已被占用；"
                      "先停掉旧的进程或 Docker 容器", file=sys.stderr)
                return 2
    if "agent" in roles and not env.get("COINPILOT_AGENT_TOKEN"):
        print("缺少 COINPILOT_AGENT_TOKEN，先执行 "
              "python scripts/dev.py setup", file=sys.stderr)
        return 2
    if "agent" in roles and not AGENT_CONFIG.is_file():
        print("缺少 data/agent.toml，先执行 python scripts/dev.py setup",
              file=sys.stderr)
        return 2

    lock = _SingleInstance(DATA_DIR / "dev.lock")
    if not lock.acquire():
        print("已有一个本机开发实例在运行；先停掉它再启动", file=sys.stderr)
        return 2

    server = agent = None
    threads: list[threading.Thread] = []
    guard = _JobGuard()
    guard.assign_self()
    try:
        if "server" in roles:
            server = _popen(_server_command(env), base_env, new_group=True)
            guard.assign(server)
            threads.append(threading.Thread(
                target=_pump, args=(server.stdout, "[server]"), daemon=True))
            threads[-1].start()
            if not _wait_port(web_port, web_host):
                print("控制面未能启动，见上方日志", file=sys.stderr)
                return 2
            urls = "  ".join(f"http://{host}:{web_port}"
                             for host in _console_hosts(web_host))
            print(f"控制台：{urls}"
                  f"  （用户 {env.get('COINPILOT_ADMIN_USER', 'admin')}，"
                  f"密码见 {ENV_FILE.relative_to(ROOT)}）")
        if "agent" in roles:
            agent = _popen(_agent_command(env), base_env, new_group=True)
            guard.assign(agent)
            threads.append(threading.Thread(
                target=_pump, args=(agent.stdout, "[agent]"), daemon=True))
            threads[-1].start()
            print(f"代理已启动：{AGENT_CONFIG.relative_to(ROOT)}"
                  "（连接 127.0.0.1:8765，自动发现 USB / 已连接的无线设备）")

        while True:
            for proc, label in ((server, "server"), (agent, "agent")):
                if proc is not None and proc.poll() is not None:
                    print(f"{label} 已退出（code={proc.returncode}），"
                          "停止其余进程", file=sys.stderr)
                    return proc.returncode or 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，先让代理排空再停止控制面…")
        return 0
    finally:
        # 代理先停：SIGBREAK/SIGTERM 触发排空，最多等 --drain-timeout。
        _stop(agent, graceful=True)
        _stop(server, graceful=True)
        for thread in threads:
            thread.join(timeout=2.0)
        _drain_output(agent)
        _drain_output(server)
        lock.release()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python scripts/dev.py",
        description="coinpilot 本机开发启动器（Docker 仅用于正式部署）")
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="初始化本机用户、代理令牌和代理配置")
    setup.add_argument("--agent-name", default=DEFAULT_AGENT_NAME)
    setup.add_argument("--reset-password", action="store_true",
                       help="把 .env 里的密码重新写入登录用户")

    sub.add_parser("server", help="只启动控制面")
    sub.add_parser("agent", help="只启动设备代理")
    sub.add_parser("all", help="同时启动控制面和代理")

    args = parser.parse_args(argv)
    if args.command == "setup":
        return cmd_setup(args)
    env = load_env()
    if not env:
        print("未找到 .env，先执行 python scripts/dev.py setup",
              file=sys.stderr)
        return 2
    roles = ["server", "agent"] if args.command == "all" else [args.command]
    return _run(roles, env)


if __name__ == "__main__":
    sys.exit(main())
