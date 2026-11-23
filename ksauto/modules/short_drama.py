# -*- coding: utf-8 -*-
"""短剧模块（占位，待真机标定后启用）。

接入步骤（见 docs/MODULE_ARCHITECTURE.md §11）：
1. `python main.py --dump-ui debug/short_drama/` 记录播放器 Activity 与唯一锚点；
2. 在 ``detect`` 里用「Activity + 选集/标题/进度控件」组合判定；
3. Phase 2 实现 ``leave_step``（先返回键，必要时找播放器关闭按钮）。

未标定前始终返回 None，不影响现有识别结果。
"""
from __future__ import annotations

from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch


class ShortDramaModule(BaseModule):
    id = ModuleId.SHORT_DRAMA
    priority = 50

    def detect(self, screen: Screen) -> ModuleMatch | None:
        return None
