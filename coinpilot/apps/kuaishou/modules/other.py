# -*- coding: utf-8 -*-
"""兜底模块：不在快手内，或没有任何已知锚点。"""
from __future__ import annotations

import time

from .. import spec as config
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId


class OtherModule(BaseModule):
    id = ModuleId.OTHER
    priority = 0

    def detect(self, screen: Screen) -> ModuleMatch | None:
        return ModuleMatch(self.id, 0, ["fallback"])

    def leave_step(self, nav) -> bool:
        """未知页面：快手内按返回；其它应用交给 Navigator 重新拉起。"""
        screen = nav.snapshot()
        if (screen.pkg == config.APP_PACKAGE
                and "HomeActivity" in screen.activity):
            # 首页转场中，返回键会退出应用
            time.sleep(2.0)
            return False
        if screen.pkg != config.APP_PACKAGE:
            return False
        nav.device.press_back()
        time.sleep(1.5)
        return True
