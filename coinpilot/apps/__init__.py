# -*- coding: utf-8 -*-
"""应用层公开接口。导出延迟加载，避免应用配置与注册表循环导入。"""

__all__ = [
    "APP_PROFILES",
    "AppProfile",
    "AppSession",
    "DEFAULT_APP_KEY",
    "UnknownAppError",
    "format_app_list",
    "get_app",
    "list_apps",
]


def __getattr__(name):
    if name == "AppProfile":
        from .base import AppProfile
        return AppProfile
    if name == "AppSession":
        from .session import AppSession
        return AppSession
    if name in {
        "APP_PROFILES",
        "DEFAULT_APP_KEY",
        "UnknownAppError",
        "format_app_list",
        "get_app",
        "list_apps",
    }:
        from . import registry
        return getattr(registry, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
