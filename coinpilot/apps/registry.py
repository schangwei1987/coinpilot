# -*- coding: utf-8 -*-
"""应用注册表：key / 别名 / 中文名 → AppProfile。"""
from __future__ import annotations

from .base import AppProfile
from .douyin import DOUYIN
from .hema import HEMA
from .kuaishou import KUAISHOU

DEFAULT_APP_KEY = "kuaishou"

# 应用登记表；新应用接入时在这里增加一行（或由测试临时 patch）。
APP_PROFILES: dict[str, AppProfile] = {
    KUAISHOU.key: KUAISHOU,
    HEMA.key: HEMA,
    DOUYIN.key: DOUYIN,
}


class UnknownAppError(ValueError):
    """配置/命令行里的应用键未知。"""


def get_app(name: str | None = None) -> AppProfile:
    """按 key / 别名 / 中文名取应用；None 表示默认应用。"""
    if name is None or not str(name).strip():
        profile = APP_PROFILES.get(DEFAULT_APP_KEY)
        if profile is None:
            raise UnknownAppError(
                f"默认应用 {DEFAULT_APP_KEY!r} 未注册；"
                f"可用应用: {', '.join(sorted(APP_PROFILES))}")
        return profile

    text = str(name).strip()
    if text in APP_PROFILES:
        return APP_PROFILES[text]

    lower = text.lower()
    for profile in APP_PROFILES.values():
        names = (profile.key, profile.label, *profile.aliases)
        if any(lower == item.lower() for item in names):
            return profile

    raise UnknownAppError(
        f"未知应用 {name!r}；可用应用: {', '.join(sorted(APP_PROFILES))}")


def list_apps() -> list[AppProfile]:
    return list(APP_PROFILES.values())


def format_app_list() -> str:
    lines = ["可用应用："]
    for profile in list_apps():
        lines.append(f"  {profile.key:<12} {profile.label}  ({profile.package})")
    return "\n".join(lines)
