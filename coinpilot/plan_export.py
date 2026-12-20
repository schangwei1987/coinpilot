# -*- coding: utf-8 -*-
"""把计划配置字典写成与命令行配置文件一致的 TOML 文本。

只覆盖 coinpilot 计划配置使用的值类型（字符串、整数、浮点、布尔、
数组、内联表），不依赖第三方库；输出可被 ``tomllib.loads`` 原样读回。
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Mapping

_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# 顶层键的书写顺序：与示例配置 configs/*.toml 保持一致。
_TOP_ORDER = (
    "version", "name", "description", "default_app", "state_key",
    "day_reset_hour", "app_grouping", "rounds", "round_interval",
    "task_interval", "app_switch_interval",
)
_SECTION_ORDER = ("resume", "logging", "recovery")
_ITEM_ORDER = ("id", "app", "task", "enabled")


def _key(name: Any) -> str:
    text = str(name)
    return text if _BARE_KEY_RE.match(text) else _quote(text)


def _quote(text: str) -> str:
    # JSON 字符串转义是 TOML basic string 的子集，中文保持原样。
    return json.dumps(str(text), ensure_ascii=False)


def _value(value: Any, where: str = "") -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError(f"{where or '值'} 不支持非有限浮点数")
        return repr(value)
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, (list, tuple)):
        items = ", ".join(_value(item, where) for item in value)
        return "[" + items + "]"
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        parts = [f"{_key(k)} = {_value(v, where)}" for k, v in value.items()]
        return "{ " + ", ".join(parts) + " }"
    raise ValueError(
        f"{where or '值'} 不支持的配置值类型: {type(value).__name__}")


def dump_plan_toml(plan: Mapping[str, Any], *, header: bool = True) -> str:
    """把计划配置字典序列化为 TOML 文本（末尾带换行）。"""
    if not isinstance(plan, Mapping):
        raise ValueError("计划配置顶层必须是对象")
    lines: list[str] = []
    if header:
        lines.append("# coinpilot 计划配置（由 Web 控制台导出）")
        lines.append("# 命令行执行：python main.py --config <文件名>.toml")
        lines.append("")

    # 1. 顶层标量（含数组）必须写在任何表之前。
    top_keys = [key for key in _TOP_ORDER if key in plan]
    top_keys += sorted(
        key for key in plan
        if key not in _TOP_ORDER and key != "tasks"
        and not isinstance(plan[key], Mapping))
    for key in top_keys:
        lines.append(f"{_key(key)} = {_value(plan[key], key)}")

    # 2. 顶层子表：[resume] / [logging] / [recovery] 等。
    section_keys = [key for key in _SECTION_ORDER
                    if key in plan and isinstance(plan[key], Mapping)]
    section_keys += sorted(
        key for key in plan
        if key not in _SECTION_ORDER and key != "tasks"
        and isinstance(plan[key], Mapping))
    for key in section_keys:
        section = plan[key]
        if lines and lines[-1] != "":
            lines.append("")
        lines.append(f"[{_key(key)}]")
        for sub_key in sorted(section):
            lines.append(
                f"{_key(sub_key)} = "
                f"{_value(section[sub_key], f'{key}.{sub_key}')}")

    # 3. 任务数组：[[tasks]] + [tasks.params]。
    tasks = plan.get("tasks")
    if isinstance(tasks, (list, tuple)):
        for index, item in enumerate(tasks):
            if not isinstance(item, Mapping):
                raise ValueError(f"tasks[{index}] 必须是对象")
            if lines and lines[-1] != "":
                lines.append("")
            lines.append("[[tasks]]")
            item_keys = [key for key in _ITEM_ORDER if key in item]
            item_keys += sorted(
                key for key in item
                if key not in _ITEM_ORDER and key != "params"
                and not isinstance(item[key], Mapping))
            for key in item_keys:
                lines.append(
                    f"{_key(key)} = "
                    f"{_value(item[key], f'tasks[{index}].{key}')}")
            params = item.get("params")
            if isinstance(params, Mapping) and not params:
                lines.append("params = {}")
            elif isinstance(params, Mapping) and params:
                lines.append("")
                lines.append("[tasks.params]")
                for key in params:
                    lines.append(
                        f"{_key(key)} = "
                        f"{_value(params[key], f'tasks[{index}].params.{key}')}")
    return "\n".join(lines).rstrip() + "\n"
