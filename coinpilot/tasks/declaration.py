# -*- coding: utf-8 -*-
"""任务声明：供网页表单、控制面校验和目录生成使用的元数据。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

_PARAM_TYPES = ("int", "float", "bool", "string")
_RESUME_POLICIES = ("auto", "checkpoint", "always")


class TaskCatalogError(ValueError):
    """任务声明不完整、不一致或参数校验失败。"""


@dataclass(frozen=True)
class ParamSpec:
    name: str
    type: str
    label: str
    description: str
    default: Any
    minimum: int | float | None = None
    maximum: int | float | None = None
    choices: tuple[Any, ...] = ()
    advanced: bool = False
    unit: str = ""
    widget: str = ""

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise TaskCatalogError("参数 name 必须是非空字符串")
        if self.type not in _PARAM_TYPES:
            raise TaskCatalogError(
                f"参数 {self.name} 类型非法: {self.type!r}；"
                f"可用类型: {', '.join(_PARAM_TYPES)}")
        for field_name, value in (("label", self.label),
                                  ("description", self.description)):
            if not isinstance(value, str) or not value.strip():
                raise TaskCatalogError(
                    f"参数 {self.name} 的 {field_name} 必须是非空字符串")
        if self.default is None:
            raise TaskCatalogError(f"参数 {self.name} 必须声明默认值")
        if self.minimum is not None or self.maximum is not None:
            if self.type not in ("int", "float"):
                raise TaskCatalogError(
                    f"参数 {self.name} 只有数值类型可以设置范围")
        if (self.minimum is not None and self.maximum is not None
                and self.minimum > self.maximum):
            raise TaskCatalogError(
                f"参数 {self.name} 的 minimum 大于 maximum")
        if not isinstance(self.choices, tuple):
            raise TaskCatalogError(f"参数 {self.name} 的 choices 必须是元组")
        if not isinstance(self.advanced, bool):
            raise TaskCatalogError(f"参数 {self.name} 的 advanced 必须是布尔值")
        if not isinstance(self.unit, str):
            raise TaskCatalogError(f"参数 {self.name} 的 unit 必须是字符串")
        if not isinstance(self.widget, str):
            raise TaskCatalogError(f"参数 {self.name} 的 widget 必须是字符串")
        self._check_value(self.default)
        if self.choices and self.default not in self.choices:
            raise TaskCatalogError(
                f"参数 {self.name} 的默认值不在 choices 中")

    def _check_value(self, value: Any) -> None:
        if self.type == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise TaskCatalogError(
                    f"参数 {self.name}（{self.label}）必须是整数")
        elif self.type == "float":
            if (isinstance(value, bool)
                    or not isinstance(value, (int, float))):
                raise TaskCatalogError(
                    f"参数 {self.name}（{self.label}）必须是数字")
        elif self.type == "bool":
            if not isinstance(value, bool):
                raise TaskCatalogError(
                    f"参数 {self.name}（{self.label}）必须是 true/false")
        elif self.type == "string":
            if not isinstance(value, str):
                raise TaskCatalogError(
                    f"参数 {self.name}（{self.label}）必须是字符串")
        if self.type in ("int", "float") and value is not None:
            if self.minimum is not None and value < self.minimum:
                bound = f"{self.minimum}{self.unit}"
                raise TaskCatalogError(
                    f"参数 {self.name}（{self.label}）不能小于 {bound}")
            if self.maximum is not None and value > self.maximum:
                bound = f"{self.maximum}{self.unit}"
                raise TaskCatalogError(
                    f"参数 {self.name}（{self.label}）不能大于 {bound}")
        if self.choices and value not in self.choices:
            choices = " / ".join(repr(item) for item in self.choices)
            raise TaskCatalogError(
                f"参数 {self.name}（{self.label}）必须是 {choices} 之一")

    def validate(self, value: Any) -> Any:
        if value is None:
            return None
        self._check_value(value)
        return value

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "type": self.type,
            "description": self.description,
            "default": self.default,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "choices": list(self.choices),
            "advanced": self.advanced,
            "unit": self.unit,
            "widget": self.widget,
        }


@dataclass(frozen=True)
class TaskDeclaration:
    key: str
    label: str
    description: str
    resume_policy: str = "auto"
    params: tuple[ParamSpec, ...] = ()
    revision: int = 1
    auto_retry: bool = False
    estimate_minutes: tuple[float, float] | None = None

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key.strip():
            raise TaskCatalogError("任务声明 key 必须是非空字符串")
        for field_name, value in (("label", self.label),
                                  ("description", self.description)):
            if not isinstance(value, str) or not value.strip():
                raise TaskCatalogError(
                    f"任务 {self.key} 的 {field_name} 必须是非空字符串")
        if self.resume_policy not in _RESUME_POLICIES:
            raise TaskCatalogError(
                f"任务 {self.key} 的 resume_policy 非法: "
                f"{self.resume_policy!r}")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) \
                or self.revision < 1:
            raise TaskCatalogError(f"任务 {self.key} 的 revision 必须是正整数")
        if not isinstance(self.auto_retry, bool):
            raise TaskCatalogError(f"任务 {self.key} 的 auto_retry 必须是布尔值")
        if not isinstance(self.params, tuple):
            raise TaskCatalogError(f"任务 {self.key} 的 params 必须是元组")
        names = [param.name for param in self.params]
        if len(names) != len(set(names)):
            raise TaskCatalogError(f"任务 {self.key} 的参数声明重复")
        if self.estimate_minutes is not None:
            if (not isinstance(self.estimate_minutes, tuple)
                    or len(self.estimate_minutes) != 2):
                raise TaskCatalogError(
                    f"任务 {self.key} 的 estimate_minutes 必须是 (最小, 最大)")
            low, high = self.estimate_minutes
            if any(isinstance(v, bool) or not isinstance(v, (int, float))
                   for v in (low, high)):
                raise TaskCatalogError(
                    f"任务 {self.key} 的预计耗时必须是数字")
            if low < 0 or high < low:
                raise TaskCatalogError(
                    f"任务 {self.key} 的预计耗时范围非法")

    @property
    def param_names(self) -> tuple[str, ...]:
        return tuple(param.name for param in self.params)

    def param(self, name: str) -> ParamSpec:
        for spec in self.params:
            if spec.name == name:
                return spec
        raise TaskCatalogError(f"任务 {self.key} 没有参数 {name}")

    def validate(self, params: Mapping[str, Any] | None) -> dict[str, Any]:
        params = dict(params or {})
        allowed = set(self.param_names)
        unknown = sorted(set(params) - allowed)
        if unknown:
            raise TaskCatalogError(
                f"任务 {self.key} 不支持参数 {', '.join(unknown)}；"
                f"可用参数: {', '.join(self.param_names) or '（无）'}")
        for name, value in params.items():
            self.param(name).validate(value)
        return params

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "revision": self.revision,
            "resume_policy": self.resume_policy,
            "auto_retry": self.auto_retry,
            "estimated_minutes": (
                list(self.estimate_minutes)
                if self.estimate_minutes is not None else None
            ),
            "params": [param.to_dict() for param in self.params],
        }
