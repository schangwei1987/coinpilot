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


def _has_ring(screen: Screen) -> bool:
    return (has_rid(screen, config.WELFARE_RING_RID)
            or has_rid(screen, config.WELFARE_BKG_RID))


def ad_rid_signal(screen: Screen) -> str | None:
    """无金币控件时命中的广告容器/控件 resource-id。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return None
    if not hasattr(screen, "nodes"):
        return None
    for rid in config.AD_CONTAINER_RIDS:
        if has_rid(screen, rid):
            return rid
    return None


def ad_text_signal(screen: Screen) -> str | None:
    """无金币控件时命中的广告文案。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return None
    if not hasattr(screen, "contains_text"):
        return None
    for hint in config.AD_TEXT_HINTS:
        if hint and screen.contains_text(hint):
            return hint
    return None


def _is_welfare_activity(screen: Screen) -> bool:
    """福利中心及其 H5 页面：任务列表里嵌有带「广告」标签的任务行，
    不能按全屏广告页识别（否则会把福利中心当广告页按返回退出）。"""
    activity = screen.activity or ""
    return (config.WELFARE_ACTIVITY in activity
            or config.WEB_ACTIVITY in activity)


def looks_like_ad_screen(screen: Screen) -> bool:
    """疑似广告页：金币控件不存在，且出现广告容器或文案。

    用于任务在上滑前做最后一道保护：即使页面识别被误判成看剧页，
    只要命中广告信号就绝不在该页面上滑。
    """
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if not hasattr(screen, "nodes"):
        return False
    if _is_welfare_activity(screen):
        return False
    if _has_ring(screen):
        return False
    return bool(ad_rid_signal(screen) or ad_text_signal(screen))


class AdModule(BaseModule):
    id = ModuleId.AD
    priority = 90

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return None

        # 启动页交给 OtherModule 等待，避免返回键退出 App。
        if config.SPLASH_ACTIVITY_HINT in (screen.activity or ""):
            return None
        # 福利中心 / H5 页面由 WelfareModule / OtherModule 处理；页面里的
        # 任务行自带「广告」标签与 tv_sky_text，不能误判成全屏广告。
        if _is_welfare_activity(screen):
            return None

        activity = (screen.activity or "").lower()
        if any(h in activity for h in config.AD_ACTIVITY_HINTS):
            return ModuleMatch(self.id, 90,
                               [f"activity:{screen.activity}"])

        # 信息流广告通常仍在 MainActivity/播放页：金币控件消失 + 广告容器/
        # 文案。控件还在时绝不当成广告，避免把正常剧集误判。
        if self._has_ring(screen):
            return None
        rid = ad_rid_signal(screen)
        if rid is not None:
            return ModuleMatch(self.id, 86, [f"rid:{rid}"])
        hint = ad_text_signal(screen)
        if hint is not None:
            return ModuleMatch(self.id, 85, [f"text:{hint}"])
        return None

    @staticmethod
    def _has_ring(screen: Screen) -> bool:
        return _has_ring(screen)

    def leave_step(self, nav) -> bool:
        """广告页按返回关闭。

        整屏广告会把上滑当成「打开详情」（实测 75%/60% 起滑都会打开
        闲鱼/BeiZi 落地页），返回键才可靠：落地页 → 插屏广告 → 信息流。
        如果返回退出了 App，``_navigate`` 下一轮会检测到非前台并重新拉起。
        """
        nav.device.press_back()
        time.sleep(1.0)
        return True
