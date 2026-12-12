# -*- coding: utf-8 -*-
"""直播形态广告（实测落在 PhotoDetailActivity + live_audience_plugin）。

没有 ``video_countdown``，观看约 30 秒后右上角才出现关闭按钮；
按返回键通常退不出去，必须点 X。
"""
from __future__ import annotations

import time

from .. import spec as config
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId


class LiveModule(BaseModule):
    id = ModuleId.LIVE
    priority = 80

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        signals = []
        for n in screen.nodes:
            if n.rid in config.AD_LIVE_CLOSE_RIDS:
                signals.append(f"rid:{n.rid}")
                break
        if "live_audience_plugin" in screen.xml:
            signals.append("text:live_audience_plugin")

        if not signals:
            return None
        return ModuleMatch(self.id, 80, signals)

    def leave_step(self, nav) -> bool:
        """退出直播广告：只点右上角 X，绝不按返回（返回键退不出去）。

        关闭按钮通常要观看约 30s 后才出现；没出现就等下一轮。
        """
        cand = nav.overlays.close_button.find(
            kinds=("close_view", "live_rid", "label", "anonymous"))
        if cand is None:
            time.sleep(1.0)
            return False
        nav.overlays.close_button.click(cand)
        time.sleep(config.CLOSE_TAP_WAIT)
        return True
