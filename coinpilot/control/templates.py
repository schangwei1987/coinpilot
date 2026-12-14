# -*- coding: utf-8 -*-
"""把现有 TOML/JSON 编排配置导入为作业模板快照。"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from ..plan import PlanError, load_plan
from .store import ControlError, ControlStore


def plan_definition_from_file(path: str | Path) -> tuple[str, dict]:
    """校验配置文件并返回 (默认名称, 作业快照定义)。"""
    config_path = Path(path).expanduser()
    try:
        plan = load_plan(config_path)
    except PlanError as e:
        raise ControlError(f"编排配置错误: {e}") from e
    suffix = config_path.suffix.lower()
    try:
        text = config_path.read_text(encoding="utf-8-sig")
        if suffix == ".toml":
            raw = tomllib.loads(text)
        elif suffix == ".json":
            raw = json.loads(text)
        else:
            raise ControlError("配置文件必须是 .toml 或 .json")
    except (OSError, tomllib.TOMLDecodeError, json.JSONDecodeError) as e:
        raise ControlError(f"无法读取编排配置: {e}") from e
    if not isinstance(raw, dict):
        raise ControlError("编排配置顶层必须是对象")
    definition = {"plan": raw}
    try:
        json.dumps(definition, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise ControlError(f"编排配置无法保存为 JSON: {e}") from e
    name = plan.name or config_path.stem
    return name, definition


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
