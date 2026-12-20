# -*- coding: utf-8 -*-
"""版本号工具：查看当前版本、输出 JSON、生成构建信息文件。

用法（在仓库根目录执行）：

    python scripts/version.py show      # 显示当前版本号
    python scripts/version.py json      # 输出结构化版本信息
    python scripts/version.py stamp     # 从 git 生成 coinpilot/_build_info.py
                                        # （镜像/发布包构建前执行，文件不入库）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coinpilot.version import (  # noqa: E402
    _BUILD_INFO_PATH, get_version_info, git_version, parse_version)

BUILD_INFO_TEMPLATE = """# -*- coding: utf-8 -*-
# 自动生成，请勿提交（由 scripts/version.py stamp 生成）。
BUILD_VERSION = "{version}"
BUILD_TIME = "{built_at}"
"""


def stamp() -> int:
    version = git_version(ROOT, include_dirty=False)
    if not version:
        print("无法从 git 推导版本号（需要 git 仓库和至少一次提交）",
              file=sys.stderr)
        return 2
    dirty = git_version(ROOT, include_dirty=True) != version
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _BUILD_INFO_PATH.write_text(
        BUILD_INFO_TEMPLATE.format(version=version, built_at=built_at),
        encoding="utf-8")
    print(f"已写入 {_BUILD_INFO_PATH.relative_to(ROOT)}: {version}")
    if dirty:
        print("提示：工作区有未提交改动，版本号不包含 -dirty 后缀",
              file=sys.stderr)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="coinpilot 版本号工具")
    parser.add_argument("command", nargs="?", default="show",
                        choices=("show", "json", "stamp"))
    args = parser.parse_args(argv)
    if args.command == "stamp":
        return stamp()
    info = get_version_info()
    if args.command == "json":
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    print(f"CoinPilot {info['version']}")
    if parse_version(info["version"]):
        print(f"发布日期: {info['date']}  当日序号: {info['seq']:02d}  "
              f"提交: {info['commit']}  来源: {info['source']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
