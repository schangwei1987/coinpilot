# -*- coding: utf-8 -*-
"""河马剧场广告 / 看视频页。

信息流里会插入穿山甲等广告：这类页面没有金币控件，而且上滑/点击很容易
被广告当成「查看详情」，直接跳到抖音极速版、浏览器等其它应用。于是把
广告识别成独立模块，``leave_step`` 只等待——不滑、不点、不按返回。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..rids import has_rid
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


class AdModule(BaseModule):
    id = ModuleId.AD
    priority = 90

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return None

        # 启动页交给 OtherModule 等待，避免返回键退出 App。
        if config.SPLASH_ACTIVITY_HINT in (screen.activity or ""):
            return None

        activity = (screen.activity or "").lower()
        if any(h in activity for h in config.AD_ACTIVITY_HINTS):
            return ModuleMatch(self.id, 90,
                               [f"activity:{screen.activity}"])

        # 信息流广告通常仍在 MainActivity/播放页：金币控件消失 + 广告文案。
        # 控件还在时绝不当成广告，避免把正常剧集误判。
        if self._has_ring(screen):
            return None
        if screen.contains_text(*config.AD_TEXT_HINTS):
            return ModuleMatch(self.id, 85, ["text:ad-hint"])
        return None

    @staticmethod
    def _has_ring(screen: Screen) -> bool:
        return (has_rid(screen, config.WELFARE_RING_RID)
                or has_rid(screen, config.WELFARE_BKG_RID))

    def leave_step(self, nav) -> bool:
        """广告页按返回关闭。

        整屏广告会把上滑当成「打开详情」（实测 75%/60% 起滑都会打开
        闲鱼/BeiZi 落地页），返回键才可靠：落地页 → 插屏广告 → 信息流。
        如果返回退出了 App，``_navigate`` 下一轮会检测到非前台并重新拉起。
        """
        nav.device.press_back()
        time.sleep(1.0)
        return True
