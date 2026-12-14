# -*- coding: utf-8 -*-
"""代理与当前控制面任务声明版本的兼容性判断。"""
from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def current_catalog_version() -> str:
    from ..tasks.catalog import build_catalog
    return str(build_catalog()["version"])


def agent_compatible(agent: dict, *,
                     catalog_version: str | None = None) -> bool:
    capabilities = agent.get("capabilities") or {}
    if not isinstance(capabilities, dict):
        return False
    if not capabilities.get("jobs"):
        return False
    expected = catalog_version or current_catalog_version()
    return capabilities.get("catalog_version") == expected


def agent_compatibility_detail(agent: dict, *,
                               catalog_version: str | None = None) -> dict:
    capabilities = agent.get("capabilities") or {}
    expected = catalog_version or current_catalog_version()
    reasons = []
    if not isinstance(capabilities, dict) or not capabilities.get("jobs"):
        reasons.append("代理不支持作业执行")
    if not isinstance(capabilities, dict) or \
            capabilities.get("catalog_version") != expected:
        reasons.append("任务目录版本不一致")
    return {"compatible": not reasons, "reasons": reasons,
            "catalog_version": expected}
