# -*- coding: utf-8 -*-
"""应用无关的模块识别：一次 Screen 快照 → 得分最高的 ModuleMatch。"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from ..modules.base import BaseModule, ModuleMatch
from ..screen import Screen

log = logging.getLogger(__name__)


class Recognizer:
    def __init__(self, device, modules: Iterable[BaseModule],
                 overlay_detector: Callable[[Screen], set[str]],
                 unknown_module="other"):
        if modules is None:
            raise ValueError("Recognizer 必须由应用提供 modules")
        if overlay_detector is None:
            raise ValueError("Recognizer 必须由应用提供 overlay_detector")
        self.device = device
        self.modules = list(modules)
        self.overlay_detector = overlay_detector
        self.unknown_module = unknown_module

    def identify(self, image: bool = False) -> ModuleMatch:
        return self.identify_screen(Screen.capture(self.device, image=image))

    def identify_screen(self, screen: Screen) -> ModuleMatch:
        best: ModuleMatch | None = None
        best_priority = -1

        for module in self.modules:
            try:
                match = module.detect(screen)
            except Exception as e:
                log.debug("模块 %s 识别失败（忽略）: %s",
                          getattr(module, "id", "?"), e)
                continue
            if match is None:
                continue
            if best is None or (match.score, module.priority) > (
                    best.score, best_priority):
                best = match
                best_priority = module.priority

        if best is None:
            best = ModuleMatch(self.unknown_module, 0, ["no_module_match"])
        best.overlays |= self.overlay_detector(screen)
        return best
