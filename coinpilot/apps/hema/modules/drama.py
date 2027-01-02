# -*- coding: utf-8 -*-
"""河马剧场看剧页（默认首页信息流 / 播放页）。

两种形态共用同一个模块：只要带金币控件、且是首页或播放 Activity，
就认为处于「看剧」状态。福利中心（WelfareActivity 或 MainActivity 上的
残留福利中心）不算看剧页，交给 OtherModule 退出。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..rids import find_rid, has_rid
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from . import welfare
from .ids import ModuleId

log = logging.getLogger(__name__)


def _is_rid(node, rid: str) -> bool:
    if not rid:
        return False
    if node.rid == rid:
        return True
    short = rid.rsplit("/", 1)[-1]
    return bool(short) and (node.rid == short
                            or node.rid.endswith(":id/" + short))


def _bottom_tabs(screen: Screen) -> set[str]:
    tabs: set[str] = set()
    for node in screen.nodes:
        if not _is_rid(node, config.BOTTOM_TAB_RID):
            continue
        text = node.text.strip()
        if text in config.BOTTOM_TAB_TEXTS:
            tabs.add(text)
    return tabs


class DramaModule(BaseModule):
    id = ModuleId.DRAMA
    priority = 60

    def __init__(self):
        # 点击金币控件未成功进入福利中心时记录时间，冷却期内不再连点。
        self._last_enter_click = 0.0
        self._enter_clicks = 0

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return None

        activity = screen.activity or ""
        if config.PLAYER_ACTIVITY in activity:
            return self._detect_player(screen)
        if config.HOME_ACTIVITY in activity:
            return self._detect_home(screen)
        return None

    def _detect_player(self, screen: Screen) -> ModuleMatch | None:
        # 播放页上的信息流/激励广告仍停留在 NewPlayDetailActivity，并会盖住
        # 金币控件。没有金币控件时不能再凭 Activity 直接判成看剧页，否则
        # 任务会把广告页当成看剧页并在上面上滑，触发广告深链跳出应用。
        if not (has_rid(screen, config.WELFARE_RING_RID)
                or has_rid(screen, config.WELFARE_BKG_RID)):
            return None
        signals = [f"activity:{config.PLAYER_ACTIVITY}"]
        score = 70
        if has_rid(screen, config.EPISODE_RID):
            score = 78
            signals.append(f"rid:{config.EPISODE_RID}")
        if has_rid(screen, config.WELFARE_TEXT_RID):
            score = 80
            signals.append(f"rid:{config.WELFARE_TEXT_RID}")
        return ModuleMatch(self.id, score, signals)

    def _detect_home(self, screen: Screen) -> ModuleMatch | None:
        # MainActivity 同时承载首页信息流和福利中心（3.17+ 福利中心是
        # MainActivity 的「赚钱」tab）；带「福利中心 / 日常任务」文案时
        # 交给 WelfareModule 识别。
        if screen.contains_text(*config.WELFARE_CENTER_HINTS):
            return None

        signals = [f"activity:{config.HOME_ACTIVITY}"]
        score = 0
        tabs = _bottom_tabs(screen)
        if len(tabs) >= 3:
            score = 74
            signals.append("tabs:" + ",".join(sorted(tabs)))

        anchors = [rid for rid in config.HOME_FEED_ANCHOR_RIDS
                   if has_rid(screen, rid)]
        if anchors:
            score = max(score, 68)
            signals.extend(f"rid:{rid}" for rid in anchors)

        if has_rid(screen, config.WELFARE_TEXT_RID):
            score = max(score, 62)
            signals.append(f"rid:{config.WELFARE_TEXT_RID}")

        # 202 上首页信息流锚点和底部导航经常不在 dump 里（底栏是 text_only_tab
        # 且 text 为空），整屏只能看到金币控件；它同样只在看剧页出现，用它兜住
        # 识别，避免入口点击失败后退化成 other 直接空等导航超时。
        widget = [rid for rid in config.HOME_WIDGET_ANCHOR_RIDS
                  if has_rid(screen, rid)]
        if widget:
            score = max(score, 66)
            signals.extend(f"rid:{rid}" for rid in widget)

        if score == 0:
            return None
        return ModuleMatch(self.id, score, signals)

    def leave_step(self, nav) -> bool:
        """离开看剧页：点击右上角金币控件进入福利中心。

        仅在仍识别为看剧页且金币控件可见时点击；点击后等待进入福利中心，
        失败时短暂冷却，避免连续误点。失败返回 False，不按返回键（避免
        退出 App），交给 Navigator 超时后走重启兜底。
        """
        device = getattr(nav, "device", None)
        if device is None:
            return False
        try:
            screen = nav.snapshot()
        except Exception:
            return False
        if screen.pkg != config.APP_PACKAGE:
            return False

        identify = getattr(nav, "identify_screen", None)
        try:
            match = (identify(screen) if identify is not None
                     else self.detect(screen))
        except Exception:
            match = None
        if match is None or match.module is not ModuleId.DRAMA:
            log.debug("当前页面已不是看剧页，不点击金币控件")
            return False

        ring = _welfare_ring(nav)
        if (welfare.entry_bounds(screen, ring) is None
                and welfare.welfare_tab_bounds(screen) is None):
            log.warning("未找到金币控件，无法从看剧页进入福利中心")
            return False

        now = time.monotonic()
        if (self._last_enter_click
                and now - self._last_enter_click
                < config.WELFARE_ENTER_CLICK_COOLDOWN):
            log.debug("金币控件点击冷却中，跳过本次点击")
            return False

        self._last_enter_click = now
        self._enter_clicks += 1
        if welfare.enter_welfare_device(
                device, nav, ring, config.WELFARE_ENTER_WAIT,
                screen=screen):
            log.info("已从看剧页进入福利中心")
            self._last_enter_click = 0.0
            return True
        log.warning("点击金币控件后未进入福利中心（第 %d 次），"
                    "冷却 %.1fs", self._enter_clicks,
                    config.WELFARE_ENTER_CLICK_COOLDOWN)
        return False


def _welfare_ring(nav):
    overlays = getattr(nav, "overlays", None)
    ring = getattr(overlays, "welfare_ring", None)
    if ring is not None:
        return ring
    overlay = getattr(nav, "overlay", None)
    if overlay is not None:
        try:
            return overlay("welfare_ring")
        except Exception:
            return None
    return None


class DramaView:
    """看剧页门面：等待控件、读剧集、上滑下一集。"""

    def __init__(self, device, nav, overlays=None):
        self.device = device
        self.nav = nav
        self.ring = (getattr(overlays, "welfare_ring", None)
                     if overlays is not None
                     else nav.overlays.welfare_ring)

    # ---------- 对齐到看剧页 ----------
    def ensure(self, timeout: float = None, restarts: int = None) -> bool:
        return self.nav.ensure(ModuleId.DRAMA, timeout=timeout,
                               restarts=restarts)

    def restart(self, timeout: float = None) -> bool:
        return self.nav.restart(ModuleId.DRAMA, timeout=timeout)

    # ---------- 只读状态 ----------
    def is_visible(self) -> bool:
        return self.nav.identify().module is ModuleId.DRAMA

    def is_start_page(self) -> bool:
        """首页/播放页就是本应用的起点；无需视觉识别。"""
        return self.is_visible()

    def scroll_to_top(self, times: int = 1) -> None:
        """看剧页没有任务列表；保留空实现，兼容 Navigator.ensure 的重试路径。"""
        return None

    def wait_widget(self, timeout: float = None) -> bool:
        timeout = config.WIDGET_WAIT if timeout is None else timeout
        return timing.wait_until(
            lambda: self.ring.find(self.nav.snapshot()) is not None,
            timeout, interval=0.5, desc="等待金币控件")

    def has_widget(self, screen: Screen = None) -> bool:
        return self.ring.find(screen or self.nav.snapshot()) is not None

    def episode_text(self, screen: Screen = None) -> str:
        node = find_rid(screen or self.nav.snapshot(), config.EPISODE_RID)
        return node.text.strip() if node is not None else ""

    # ---------- 动作 ----------
    def swipe_next(self) -> None:
        """上滑下一集；由 Navigator 保证上滑发生在应用内。"""
        swipe = getattr(self.nav, "swipe_up_in_app", None)
        if swipe is not None:
            swipe()
            return
        self.device.swipe_up()
