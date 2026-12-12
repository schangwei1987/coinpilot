"""应用无关的任务规格与构造校验。"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .base import BaseTask


class TaskRegistryError(ValueError):
    """任务键未知、参数名未知等配置错误。"""


@dataclass(frozen=True)
class TaskSpec:
    key: str
    label: str
    factory: Callable[..., BaseTask]
    aliases: tuple[str, ...] = ()
    resume_policy: str = "auto"

    def __post_init__(self):
        if self.resume_policy not in ("auto", "checkpoint", "always"):
            raise TaskRegistryError(
                f"任务 {self.key} 的 resume_policy 非法: {self.resume_policy!r}；"
                "可用值: auto / checkpoint / always")

    def param_names(self) -> tuple[str, ...]:
        """任务构造参数就是配置文件可接受的参数。"""
        sig = inspect.signature(self.factory)
        return tuple(name for name in sig.parameters if name != "self")

    def build(self, params: Mapping[str, Any] | None = None) -> BaseTask:
        params = dict(params or {})
        allowed = self.param_names()
        unknown = sorted(set(params) - set(allowed))
        if unknown:
            raise TaskRegistryError(
                f"任务 {self.key} 不支持参数 {', '.join(unknown)}；"
                f"可用参数: {', '.join(allowed) if allowed else '（无）'}")
        return self.factory(**params)
