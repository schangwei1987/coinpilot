# -*- coding: utf-8 -*-
"""启动设备代理：读取配置、连接控制面并周期上报设备清单。"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time

from ..version import VERSION
from .adb import AdbutilsBackend
from .client import (AgentAuthError, AgentClient, AgentClientError,
                     AgentServerMismatch)
from .config import AgentConfigError, load_config

log = logging.getLogger(__name__)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m coinpilot.agent",
        description="coinpilot 设备代理（仅连接、设备清单和配对）")
    parser.add_argument("--config", required=True, help="代理 TOML 配置文件")
    parser.add_argument("-V", "--version", action="version",
                        version=f"CoinPilot Agent {VERSION}")
    parser.add_argument("--drain-timeout", type=float, default=300.0,
                        help="停止前等待当前作业完成的最长秒数")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S")
    try:
        config = load_config(args.config)
    except AgentConfigError as e:
        print(f"代理配置错误: {e}", file=sys.stderr)
        return 2

    backend = AdbutilsBackend(config.adb_path)
    client = AgentClient(config, backend)
    stop = threading.Event()

    def _stop(signum, frame):
        stop.set()

    # Windows 上本机开发由 scripts/dev.py 用 CTRL_BREAK_EVENT 优雅停止；
    # 只注册 SIGINT 时 Ctrl+Break 会直接杀进程，跳过排空。
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _stop)
            except (ValueError, OSError):
                pass
    exit_code = 0
    try:
        client.run(stop)
    except (AgentServerMismatch, AgentAuthError, AgentClientError) as e:
        log.error("代理停止: %s", e)
        exit_code = 2
    finally:
        if exit_code == 0 and args.drain_timeout > 0:
            client.jobs.begin_drain()
            if client.jobs.active_count():
                log.info("代理排空：等待当前作业结束（最多 %.0f 秒）",
                         args.drain_timeout)
            deadline = time.monotonic() + args.drain_timeout
            while (client.jobs.active_count() > 0
                   and time.monotonic() < deadline):
                time.sleep(0.2)
            if client.jobs.active_count() > 0:
                log.warning("排空超时，取消剩余作业后退出")
        client.screens.shutdown()
        client.jobs.shutdown()
        client.shutdown()
        client.close()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
