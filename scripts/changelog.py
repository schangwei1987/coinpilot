# -*- coding: utf-8 -*-
"""更新日志维护工具。

用法（在仓库根目录执行）：

    python scripts/changelog.py add "新增某某功能"   # 追加到今天的段落
    python scripts/changelog.py list                # 打印解析结果
    python scripts/changelog.py check               # 校验格式

只记录用户能感知到的能力新增或改进：一条一句话、面向使用者描述效果，
不写内部重构、测试、依赖升级等技术细节。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coinpilot.changelog import (CHANGELOG_PATH, add_entry,  # noqa: E402
                                 load_changelog, validate_changelog)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="coinpilot 更新日志工具")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="追加一条更新到今天（或指定日期）")
    add.add_argument("item", nargs="+", help="更新内容（面向用户的描述）")
    add.add_argument("--date", default=None, help="YYYY-MM-DD，默认今天")
    sub.add_parser("list", help="打印解析后的更新日志")
    sub.add_parser("check", help="校验 CHANGELOG.md 格式")
    args = parser.parse_args(argv)

    if args.command == "add":
        item = " ".join(args.item)
        try:
            written = add_entry(item, date=args.date)
        except ValueError as e:
            print(f"添加失败: {e}", file=sys.stderr)
            return 2
        if written:
            print(f"已写入 {CHANGELOG_PATH.name}: {item}")
        else:
            print("该条目已存在，未重复写入")
        return 0
    if args.command == "list":
        print(json.dumps(load_changelog(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "check":
        try:
            text = CHANGELOG_PATH.read_text(encoding="utf-8")
        except OSError as e:
            print(f"无法读取 {CHANGELOG_PATH}: {e}", file=sys.stderr)
            return 2
        errors = validate_changelog(text)
        if errors:
            for error in errors:
                print(f"错误: {error}", file=sys.stderr)
            return 1
        print(f"{CHANGELOG_PATH.name} 格式正常")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
