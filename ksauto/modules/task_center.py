# -*- coding: utf-8 -*-
"""任务中心（去赚钱）：所有任务的起点。"""
from __future__ import annotations

from .. import config
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class TaskCenterModule(BaseModule):
    id = ModuleId.TASK_CENTER
    priority = 60

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if config.TASK_CENTER_HINT not in screen.xml:
            return None

        match = ModuleMatch(self.id, 60, [f"text:{config.TASK_CENTER_HINT}"])

        for n in screen.nodes:
            text = n.text.strip()
            if n.clickable and text.startswith(config.CHEST_CLAIM_PREFIX):
                match.add_signal("chest")
                break
        if screen.find_text(config.AD_CLAIM_TEXT) is not None:
            match.add_signal(f"text:{config.AD_CLAIM_TEXT}")
        return match
