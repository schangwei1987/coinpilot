# -*- coding: utf-8 -*-
"""已支持应用的安装状态与版本采集。

应用清单只取注册表（``list_apps``），因此天然与当前支持的应用一致；代理侧
设备控制动作 ``apps`` 与命令行 ``--device-apps`` 共用这里的解析逻辑。

``dumpsys package`` 全量输出很大，只 grep 三个关键字段；不要给 grep 加
``-m``（43.1 实测在管道提前关闭会输出
``Failed to write while dumping service package: Broken pipe``）。
"""
from __future__ import annotations

import re
from typing import Callable

from .registry import list_apps

_VERSION_COMMAND = (
    "dumpsys package {package} | grep -aE "
    "'versionName=|versionCode=|lastUpdateTime='")

_VERSION_NAME_RE = re.compile(r"versionName=(\S+)")
_VERSION_CODE_RE = re.compile(r"versionCode=(\d+)")
_UPDATE_TIME_RE = re.compile(r"lastUpdateTime=([0-9: -]+)")


def supported_apps() -> list[dict]:
    """当前支持的应用（key / label / package）。"""
    return [{"key": profile.key, "label": profile.label,
             "package": profile.package} for profile in list_apps()]


def parse_package_dump(text: str) -> dict:
    """解析 ``dumpsys package`` 过滤结果；空输出表示未安装。"""
    text = text or ""
    name = _VERSION_NAME_RE.search(text)
    code = _VERSION_CODE_RE.search(text)
    updated = _UPDATE_TIME_RE.search(text)
    version_code = None
    if code:
        try:
            version_code = int(code.group(1))
        except ValueError:
            version_code = None
    return {
        "version_name": name.group(1) if name else "",
        "version_code": version_code,
        "updated_at": updated.group(1).strip() if updated else "",
    }


def collect(shell: Callable[[str], str], apps=None) -> list[dict]:
    """逐个应用查询安装状态与版本；``shell`` 收到一条 adb shell 命令。"""
    entries: list[dict] = []
    for app in (supported_apps() if apps is None else apps):
        info = parse_package_dump(shell(_VERSION_COMMAND.format(
            package=app["package"])))
        entry = dict(app)
        entry["installed"] = bool(info["version_name"] or info["version_code"])
        entry.update(info)
        entries.append(entry)
    return entries
