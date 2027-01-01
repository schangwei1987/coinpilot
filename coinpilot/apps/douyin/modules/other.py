# -*- coding: utf-8 -*-
"""
抖音极速版兜底模块：开屏/转场等待、非本应用、未知页面。

关键约束：
- ``SplashActivity`` 既是首页又承担启动转场，在这上面按返回会退出应用，
  所以只能等待，不能按返回；
- 广告落地页/外部应用交给 Navigator 重新拉起，不在模块里重启。
"""
from __future__ import annotations

import time

from .. import spec as config
from ....modules.base import BaseModule, ModuleMatch
from ....screen import Screen
from .ids import ModuleId


class OtherModule(BaseModule):
    id = ModuleId.OTHER
    priority = 0

    def detect(self, screen: Screen) -> ModuleMatch | None:
        return ModuleMatch(self.id, 0, ["fallback"])

    def leave_step(self, nav) -> bool:
        screen = nav.snapshot()
        if screen.pkg != config.APP_PACKAGE:
            # 其它应用在前台：交给 Navigator 重新拉起抖音极速版。
            return False
        activity = screen.activity or ""
        if config.HOME_ACTIVITY_HINT in activity:
            # 启动/转场/信息流：等待，不按返回。
            time.sleep(1.5)
            return False
        nav.device.press_back()
        time.sleep(1.5)
        return True
