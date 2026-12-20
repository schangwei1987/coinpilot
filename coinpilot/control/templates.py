# -*- coding: utf-8 -*-
"""把现有 TOML/JSON 编排配置导入为作业模板快照。"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from ..plan import PlanError, plan_from_dict
from .store import ControlError, ControlStore


def plan_definition_from_text(text: str, fmt: str = "auto", *,
                              source: str = "<import>") -> tuple[str, dict]:
    """校验配置文本并返回 (默认名称, 作业快照定义)。"""
    if not isinstance(text, str) or not text.strip():
        raise ControlError("配置内容不能为空")
    normalized = fmt.strip().lower() if isinstance(fmt, str) else "auto"
    if normalized not in ("auto", "toml", "json"):
        raise ControlError("format 只能是 toml、json 或 auto")
    body = text.lstrip("\ufeff")
    if normalized == "auto":
        stripped = body.lstrip()
        normalized = "json" if stripped.startswith("{") else "toml"
    try:
        if normalized == "json":
            raw = json.loads(body)
        else:
            raw = tomllib.loads(body)
    except (tomllib.TOMLDecodeError, json.JSONDecodeError, ValueError) as e:
        label = "JSON" if normalized == "json" else "TOML"
        raise ControlError(f"配置文件 {label} 解析失败: {e}") from e
    if not isinstance(raw, dict):
        raise ControlError("编排配置顶层必须是对象")
    try:
        plan_from_dict(raw, source=source)
    except PlanError as e:
        raise ControlError(f"编排配置错误: {e}") from e
    try:
        json.dumps({"plan": raw}, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise ControlError(f"编排配置无法保存为 JSON: {e}") from e
    name = raw.get("name")
    default_name = (name.strip() if isinstance(name, str) and name.strip()
                    else Path(source).stem)
    return default_name, {"plan": raw}


def plan_definition_from_file(path: str | Path) -> tuple[str, dict]:
    """校验配置文件并返回 (默认名称, 作业快照定义)。"""
    config_path = Path(path).expanduser()
    suffix = config_path.suffix.lower()
    if suffix not in (".toml", ".json"):
        raise ControlError("配置文件必须是 .toml 或 .json")
    try:
        text = config_path.read_text(encoding="utf-8-sig")
    except OSError as e:
        raise ControlError(f"无法读取编排配置: {e}") from e
    fmt = "json" if suffix == ".json" else "toml"
    return plan_definition_from_text(text, fmt, source=str(config_path))


def import_plan_template(store: ControlStore, path: str | Path, *,
                         name: str | None = None,
                         template_id: str | None = None,
                         now=None) -> dict:
    default_name, definition = plan_definition_from_file(path)
    return store.create_template(
        name or default_name, definition,
        template_id=template_id, now=now)


def create_job_from_template(store: ControlStore, device_id: str,
                             template_id: str, *, resume: str = "continue",
                             priority: int = 0, created_by: str = "",
                             idempotency_key: str | None = None,
                             now=None) -> dict:
    template = store.get_template(template_id)
    return store.create_job(
        device_id, template["definition"], template_id=template_id,
        resume=resume, priority=priority, created_by=created_by,
        idempotency_key=idempotency_key, now=now)
