"""应用无关的任务规格表操作。"""
from __future__ import annotations

from typing import Any, Mapping

from .base import BaseTask
from .spec import TaskRegistryError, TaskSpec


def build_aliases(specs: Mapping[str, TaskSpec]) -> dict[str, str]:
    """把任务键、标签与别名映射到规范键。"""
    aliases: dict[str, str] = {}
    for key, spec in specs.items():
        for name in (key, spec.label, *spec.aliases):
            aliases[name.lower()] = key
    return aliases


def resolve_task_key(name: str,
                     specs: Mapping[str, TaskSpec]) -> str | None:
    """把任务键或别名解析成规范键；未知返回 None。"""
    if not isinstance(name, str):
        return None
    key = name.strip()
    if not key:
        return None
    aliases = build_aliases(specs)
    return aliases.get(key.lower()) or aliases.get(key)


def parse_task_list(value: str | None,
                    specs: Mapping[str, TaskSpec]) -> list[str]:
    """解析逗号分隔的任务键/别名；空或 all 表示全部。"""
    value = (value or "").strip()
    if not value or value.lower() == "all":
        return list(specs)

    selected: list[str] = []
    for part in value.replace("，", ",").split(","):
        raw = part.strip()
        if not raw:
            continue
        key = resolve_task_key(raw, specs)
        if key is None:
            raise TaskRegistryError(
                f"未知任务: {raw}\n可用任务: {', '.join(specs)}（或 all）")
        if key not in selected:
            selected.append(key)
    return selected


def build_task(key: str, params: Mapping[str, Any] | None,
               specs: Mapping[str, TaskSpec]) -> BaseTask:
    """按指定应用的任务规格构造任务。"""
    spec = specs.get(key)
    if spec is None:
        raise TaskRegistryError(
            f"未知任务: {key}；可用任务: {', '.join(specs)}")
    return spec.build(params)
