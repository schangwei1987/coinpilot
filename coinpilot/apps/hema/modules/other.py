# -*- coding: utf-8 -*-
"""河马剧场兜底模块：转场等待、退出福利中心/广告、非本应用。

关键约束：
- 启动页/播放页转场时不能按返回，否则会退出 App；
- MainActivity 上的福利中心要按一次返回退出；
- 广告页按返回失败时由 Navigator.ensure 的超时 + 重启兜底，任务循环内不重启。
"""
from __future__ import annotations

import time

from .. import spec as config
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from . import welfare
from .ids import ModuleId


class OtherModule(BaseModule):
    id = ModuleId.OTHER
    priority = 0

    def detect(self, screen: Screen) -> ModuleMatch | None:
        return ModuleMatch(self.id, 0, ["fallback"])

    def leave_step(self, nav) -> bool:
        screen = nav.snapshot()
        if screen.pkg != config.APP_PACKAGE:
            # 其它应用在前台：交给 Navigator 重新拉起河马剧场。
            return False

        activity = screen.activity or ""
        if (config.SPLASH_ACTIVITY_HINT in activity
                or config.PLAYER_ACTIVITY in activity):
            # 启动/播放页转场中，识别不到锚点只是 dump 时序问题。
            time.sleep(1.5)
            return False

        if config.HOME_ACTIVITY in activity:
            if welfare.is_main_activity_welfare(screen):
                # 3.17+ 福利中心内嵌在 MainActivity 的「赚钱」tab，按返回
                # 不会离开；点底部「首页」tab 回到看剧页。
                bounds = welfare.home_tab_bounds(screen)
                if bounds is not None:
                    nav.device.click_bounds(bounds)
                    time.sleep(1.5)
                    return True
                nav.device.press_back()
                time.sleep(1.5)
                return True
            # 首页信息流转场：等待，不按返回。
            time.sleep(1.5)
            return False

        # 福利中心 H5、通用 WebView、站内广告等：按一次返回。
        nav.device.press_back()
        time.sleep(1.5)
        return True
