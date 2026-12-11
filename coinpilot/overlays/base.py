# -*- coding: utf-8 -*-
"""叠加控件契约。

叠加控件回答两件事：

1. ``detect(screen)``：当前快照上有没有我；
2. ``dismiss()`` / ``find()``：如何只读定位、如何执行一次动作。

控件不做页面导航，也不决定任务流程；导航和「识别到什么调什么」由
``Navigator`` 负责。
"""
from __future__ import annotations

from abc import ABC

from ..screen import Screen


class BaseOverlay(ABC):
    key: str = ""

    def detect(self, screen: Screen) -> bool:
        """只读判断当前快照上是否存在该控件。"""
        return False
