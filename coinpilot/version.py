# -*- coding: utf-8 -*-
"""程序版本与构建标识。

版本号格式：``YYYYMMDD.NN-<短提交号>``，例如 ``20261220.01-7f326cc``：

- ``YYYYMMDD``：提交日期（Asia/Shanghai，UTC+8）；
- ``NN``：当天第几次发布，从 ``01`` 开始，按当天提交数递增；
- 短提交号：7 位 git commit 号，用于追溯来源；
- 本地开发有未提交改动时附加 ``-dirty``（正式构建不带）。

取值优先级：环境变量 ``COINPILOT_VERSION`` > 构建时生成的
``coinpilot/_build_info.py``（由 ``scripts/version.py stamp`` 写入）>
运行时 git 仓库信息 > 兜底 ``00000000.00-unknown``。
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

API_VERSION = 1
DEV_VERSION = "00000000.00-unknown"
# 北京时间固定 UTC+8（1991 年后无夏令时），不依赖系统时区数据库。
SHANGHAI = timezone(timedelta(hours=8), "Asia/Shanghai")

_ROOT = Path(__file__).resolve().parents[1]
_BUILD_INFO_PATH = Path(__file__).with_name("_build_info.py")
_VERSION_RE = re.compile(r"^(\d{8})\.(\d{2,})-([0-9A-Za-z]+)(-dirty)?$")
_BUILD_VALUE_RE = re.compile(
    r'^\s*(BUILD_VERSION|BUILD_TIME)\s*=\s*["\']([^"\']*)["\']', re.MULTILINE)


def parse_version(text: str) -> dict | None:
    """解析版本号；格式不合法时返回 None。"""
    if not isinstance(text, str):
        return None
    match = _VERSION_RE.match(text.strip())
    if not match:
        return None
    yyyymmdd, seq, commit, dirty = match.groups()
    try:
        day = datetime.strptime(yyyymmdd, "%Y%m%d")
    except ValueError:
        return None
    return {
        "version": text.strip(),
        "date": day.strftime("%Y-%m-%d"),
        "seq": int(seq),
        "commit": commit,
        "dirty": bool(dirty),
    }


def version_key(text: str) -> tuple[int, int]:
    """自动更新比较用的排序键：只看日期与当日序号，忽略提交号。"""
    info = parse_version(text)
    if info is None:
        return (0, 0)
    return (int(info["date"].replace("-", "")), info["seq"])


def is_newer(candidate: str, current: str) -> bool:
    """candidate 是否比 current 更新。"""
    return version_key(candidate) > version_key(current)


def _git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def git_version(root: Path | None = None, include_dirty: bool = True) -> str | None:
    """从 git 仓库推导版本号；不在仓库中或无提交时返回 None。"""
    root = _ROOT if root is None else Path(root)
    head = _git(root, "log", "-1", "--format=%ct %H")
    if not head:
        return None
    parts = head.split()
    if len(parts) != 2:
        return None
    try:
        head_ts = int(parts[0])
    except ValueError:
        return None
    head_hash = parts[1]
    head_day = datetime.fromtimestamp(head_ts, SHANGHAI).strftime("%Y%m%d")
    log = _git(root, "log", "HEAD", "--format=%ct") or ""
    same_day = 0
    for line in log.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ts = int(line)
        except ValueError:
            continue
        if datetime.fromtimestamp(ts, SHANGHAI).strftime("%Y%m%d") == head_day:
            same_day += 1
    seq = max(1, same_day)
    version = f"{head_day}.{seq:02d}-{head_hash[:7]}"
    if include_dirty:
        status = _git(root, "status", "--porcelain", "--untracked-files=no")
        if status:
            version += "-dirty"
    return version


def read_build_info(path: Path | None = None) -> dict:
    """读取构建时生成的 _build_info.py（不存在或损坏时返回空字典）。"""
    path = _BUILD_INFO_PATH if path is None else Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    values = {key: value for key, value in _BUILD_VALUE_RE.findall(text)}
    if not values.get("BUILD_VERSION"):
        return {}
    return {
        "version": values["BUILD_VERSION"].strip(),
        "built_at": values.get("BUILD_TIME", "").strip(),
    }


def resolve_version(root: Path | None = None, env: dict | None = None,
                    build_info_path: Path | None = None,
                    use_build_info: bool = True) -> tuple[str, str, str]:
    """按优先级解析版本，返回 ``(version, source, built_at)``。"""
    env = os.environ if env is None else env
    injected = str(env.get("COINPILOT_VERSION", "") or "").strip()
    if injected:
        return injected, "env", ""
    if use_build_info:
        info = read_build_info(build_info_path)
        if info.get("version"):
            return info["version"], "build", info.get("built_at", "")
    from_git = git_version(root)
    if from_git:
        return from_git, "git", ""
    return DEV_VERSION, "dev", ""


@lru_cache(maxsize=1)
def get_version_info() -> dict:
    """当前版本的结构化信息。"""
    version, source, built_at = resolve_version()
    parsed = parse_version(version)
    if parsed is None:
        parsed = {
            "version": version,
            "date": "",
            "seq": 0,
            "commit": "",
            "dirty": version.endswith("-dirty"),
        }
    parsed.update({"source": source, "built_at": built_at})
    return parsed


def version_payload() -> dict:
    """返回给 Web 接口/界面的版本信息副本。"""
    return dict(get_version_info())


VERSION = get_version_info()["version"]
APP_VERSION = VERSION
BUILD_ID = VERSION
