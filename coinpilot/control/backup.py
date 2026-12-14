# -*- coding: utf-8 -*-
"""SQLite 备份与恢复命令行入口。

用法：
    python -m coinpilot.control.backup backup <数据库> <备份文件>
    python -m coinpilot.control.backup restore <备份文件> <目标数据库>
"""
from __future__ import annotations

import argparse
import sys

from .db import backup_database, restore_database


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m coinpilot.control.backup",
        description="coinpilot 控制面数据库备份与恢复")
    sub = parser.add_subparsers(dest="command", required=True)

    backup = sub.add_parser("backup", help="在线生成数据库完整快照")
    backup.add_argument("source", help="当前数据库文件")
    backup.add_argument("destination", help="备份文件")

    restore = sub.add_parser(
        "restore", help="从备份恢复；执行前必须停止控制面")
    restore.add_argument("backup", help="备份文件")
    restore.add_argument("target", help="目标数据库文件")

    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            path = backup_database(args.source, args.destination)
            print(f"已备份到: {path}")
        else:
            path = restore_database(args.backup, args.target)
            print(f"已恢复到: {path}")
    except Exception as e:
        print(f"操作失败: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
