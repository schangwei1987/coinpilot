# -*- coding: utf-8 -*-
"""单设备 worker：由 ``coinpilot.fleet`` supervisor 启动。

worker 只负责把设备 serial 和配置转交给 ``cli.main``；日志目录、
``--only-apps`` 过滤、同步启动 ``--start-at`` 都由 supervisor 传入。
"""
from __future__ import annotations

import argparse
import sys

from .cli import _fix_console_encoding, main as cli_main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coinpilot.worker",
        description="单设备执行器（由 coinpilot.fleet 启动）")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--log-dir", default="logs")
    parser.add_argument("--only-apps", default=None)
    parser.add_argument("--start-at", type=float, default=None)
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--log-level", default=None,
                        choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv=None) -> int:
    _fix_console_encoding()
    args = build_parser().parse_args(argv)
    cli_args = [
        "--serial", args.serial,
        "--config", args.config,
        "--log-dir", args.log_dir,
    ]
    if args.only_apps:
        cli_args.extend(["--only-apps", args.only_apps])
    if args.start_at is not None:
        cli_args.extend(["--start-at", str(args.start_at)])
    if args.fresh:
        cli_args.append("--fresh")
    if args.log_level:
        cli_args.extend(["--log-level", args.log_level])
    if args.verbose:
        cli_args.append("--verbose")
    return cli_main(cli_args)


if __name__ == "__main__":
    sys.exit(main())
