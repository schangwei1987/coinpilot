# -*- coding: utf-8 -*-
"""从应用任务注册表和声明生成完整任务目录。"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping

from .declaration import TaskCatalogError, TaskDeclaration
from .registry import resolve_task_key

CATALOG_SCHEMA_VERSION = 1


def _declaration_for(profile, key: str) -> TaskDeclaration:
    declarations = getattr(profile, "task_declarations", None) or {}
    declaration = declarations.get(key)
    if declaration is None:
        raise TaskCatalogError(
            f"应用 {profile.key} 的任务 {key} 缺少任务声明")
    return declaration


def _check_declaration(profile, key: str, spec,
                       declaration: TaskDeclaration) -> None:
    where = f"{profile.key}/{key}"
    if declaration.key != key:
        raise TaskCatalogError(
            f"{where} 的声明 key 不一致: {declaration.key!r}")
    if declaration.label != spec.label:
        raise TaskCatalogError(
            f"{where} 的声明名称与任务规格不一致: "
            f"{declaration.label!r} != {spec.label!r}")
    if declaration.resume_policy != spec.resume_policy:
        raise TaskCatalogError(
            f"{where} 的恢复策略与任务规格不一致: "
            f"{declaration.resume_policy!r} != {spec.resume_policy!r}")
    task_params = set(spec.param_names())
    declared = set(declaration.param_names)
    missing = sorted(task_params - declared)
    extra = sorted(declared - task_params)
    if missing:
        raise TaskCatalogError(
            f"{where} 的声明缺少参数: {', '.join(missing)}")
    if extra:
        raise TaskCatalogError(
            f"{where} 的声明包含未使用参数: {', '.join(extra)}")


def _app_entry(profile) -> dict[str, Any]:
    declarations = getattr(profile, "task_declarations", None) or {}
    extra_declarations = sorted(set(declarations) - set(profile.tasks))
    if extra_declarations:
        raise TaskCatalogError(
            f"应用 {profile.key} 的声明引用了未知任务: "
            f"{', '.join(extra_declarations)}")
    tasks = []
    for key, spec in profile.tasks.items():
        declaration = _declaration_for(profile, key)
        _check_declaration(profile, key, spec, declaration)
        task = declaration.to_dict()
        task["aliases"] = list(spec.aliases)
        tasks.append(task)
    return {
        "key": profile.key,
        "label": profile.label,
        "package": profile.package,
        "tasks": tasks,
    }


def _digest(document: Mapping[str, Any]) -> str:
    payload = json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_catalog(apps: Iterable | None = None) -> dict[str, Any]:
    """生成可直接序列化为 JSON 的目录并附带内容摘要。"""
    if apps is None:
        from ..apps.registry import list_apps
        apps = list_apps()
    app_entries = [_app_entry(profile) for profile in apps]
    body = {"schema": CATALOG_SCHEMA_VERSION, "apps": app_entries}
    version = _digest(body)
    return {"schema": CATALOG_SCHEMA_VERSION, "version": version,
            "apps": app_entries}


def get_declaration(app, task: str) -> TaskDeclaration:
    """按任务键、别名或名称取声明。"""
    key = resolve_task_key(task, app.tasks)
    if key is None:
        raise TaskCatalogError(
            f"应用 {app.key} 未知任务 {task!r}；"
            f"可用任务: {', '.join(app.tasks)}")
    return _declaration_for(app, key)


def validate_task_params(app, task: str,
                         params: Mapping[str, Any] | None) -> dict[str, Any]:
    """按任务声明校验参数，不连接设备、不构造任务。"""
    return get_declaration(app, task).validate(params)
