# -*- coding: utf-8 -*-
"""Web 登录用户管理命令。

用法：
    COINPILOT_ADMIN_PASSWORD=secret python -m coinpilot.control.user_admin \
        --db control.db create-user --username admin
    COINPILOT_ADMIN_PASSWORD=newpass python -m coinpilot.control.user_admin \
        --db control.db reset-password --username admin
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from .store import ControlError, ControlStore


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m coinpilot.control.user_admin",
        description="coinpilot Web 登录用户管理")
    parser.add_argument("--db", default="data/control.db")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-user", help="创建登录用户")
    create.add_argument("--username", required=True)
    create.add_argument("--password-stdin", action="store_true",
                        help="从标准输入读取密码")
    reset = sub.add_parser("reset-password", help="重置登录密码并踢掉旧会话")
    reset.add_argument("--username", required=True)
    reset.add_argument("--password-stdin", action="store_true",
                       help="从标准输入读取密码")
    args = parser.parse_args(argv)
    password = os.environ.get("COINPILOT_ADMIN_PASSWORD", "")
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    if not password:
        password = getpass.getpass("密码: ")
    try:
        with ControlStore(args.db) as store:
            if args.command == "create-user":
                user = store.create_user(args.username, password)
            else:
                user = store.set_user_password(args.username, password)
            store.checkpoint()
        print(f"已保存用户: {user['username']} ({user['id']})")
    except ControlError as e:
        print(f"操作失败: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
