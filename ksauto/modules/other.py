# -*- coding: utf-8 -*-
"""兜底模块：不在快手内，或没有任何已知锚点。"""
from __future__ import annotations

from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class OtherModule(BaseModule):
    id = ModuleId.OTHER
    priority = 0

    def detect(self, screen: Screen) -> ModuleMatch | None:
        return ModuleMatch(self.id, 0, ["fallback"])
