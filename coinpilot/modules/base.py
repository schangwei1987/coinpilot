# -*- coding: utf-8 -*-
"""基础模块契约。

模块只回答两件事（Phase 0 先只做第一件）：

1. ``detect(screen)``：当前快照是不是我？返回证据、得分和叠加控件；
2. ``leave_step(nav)``：如果是我，退出/关闭的**一步**动作是什么。

真正的循环、重启兜底和「识别到什么就调什么」由 Navigator 负责。
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Hashable

from ..screen import Screen

__all__ = ["BaseModule", "ModuleId", "ModuleMatch"]


@dataclass
class ModuleMatch:
    module: Hashable
    score: int = 0
    signals: list[str] = field(default_factory=list)
    overlays: set[str] = field(default_factory=set)

    def add_signal(self, signal: str) -> "ModuleMatch":
        self.signals.append(signal)
        return self


class BaseModule(ABC):
    id: Hashable
    priority: int = 0

    @abstractmethod
    def detect(self, screen: Screen) -> ModuleMatch | None:
        """只读判断：命中返回 ModuleMatch，否则 None。不得操作设备。"""

    def leave_step(self, nav) -> bool:
        """退出/关闭的一步动作。返回是否有进展。

        默认兜底是「按一次返回」；不可靠的模块（直播、任务中心、广告视频流）
        必须覆盖，改用点击关闭按钮或等待。
        """
        nav.device.press_back()
        time.sleep(1.5)
        return True


def __getattr__(name):
    if name == "ModuleId":
        from ..apps.kuaishou.modules.ids import ModuleId
        return ModuleId
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
