# -*- coding: utf-8 -*-
"""代理令牌管理命令。

用法：
    python -m coinpilot.control.agent_admin --db control.db \
        create-agent --name linux-1 [--id AGENT_ID]
    python -m coinpilot.control.agent_admin --db control.db \
        revoke-agent --agent-id AGENT_ID
    python -m coinpilot.control.agent_admin --db control.db \
        rotate-token --agent-id AGENT_ID
"""
from __future__ import annotations

import argparse
import json
import sys

from .store import ControlError, ControlStore


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m coinpilot.control.agent_admin",
        description="coinpilot 代理令牌管理")
    parser.add_argument("--db", default="data/control.db",
                        help="控制面 SQLite 数据库文件")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-agent", help="创建代理并签发一次性令牌")
    create.add_argument("--name", required=True, help="代理显示名称")
    create.add_argument("--id", dest="agent_id", help="指定代理编号")

    revoke = sub.add_parser("revoke-agent", help="撤销代理令牌")
    revoke.add_argument("--agent-id", required=True)

    rotate = sub.add_parser(
        "rotate-token", help="重新签发代理令牌（本机开发取回明文用）")
    rotate.add_argument("--agent-id", required=True)

    args = parser.parse_args(argv)
    try:
        with ControlStore(args.db) as store:
            if args.command == "create-agent":
                agent, token = store.create_agent_with_token(
                    args.name, agent_id=args.agent_id)
                print(json.dumps({
                    "agent_id": agent["id"],
                    "name": agent["name"],
                    "token": token,
                    "note": "令牌只显示一次，请立即配置到代理",
                }, ensure_ascii=False, indent=2))
                store.checkpoint()
            elif args.command == "rotate-token":
                agent, token = store.rotate_agent_token(args.agent_id)
                print(json.dumps({
                    "agent_id": agent["id"],
                    "name": agent["name"],
                    "token": token,
                    "note": "旧令牌立即失效，请把新令牌写入代理环境变量",
                }, ensure_ascii=False, indent=2))
                store.checkpoint()
            else:
                agent = store.revoke_agent_token(args.agent_id)
                print(json.dumps({
                    "agent_id": agent["id"],
                    "name": agent["name"],
                    "status": agent["status"],
                    "token_revoked_at": agent["token_revoked_at"],
                }, ensure_ascii=False, indent=2))
                store.checkpoint()
    except (ControlError, OSError) as e:
        print(f"操作失败: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
