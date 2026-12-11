# -*- coding: utf-8 -*-
"""模块识别：一次 Screen 快照 → 得分最高的 ModuleMatch。

识别只读，不操作设备。得分相同时按模块 ``priority`` 决胜；
任何模块的 ``detect`` 抛异常都按未命中处理，保证转场期间不中断。
"""
from __future__ import annotations

import logging
import re

from . import config
from .modules import BaseModule, ModuleId, ModuleMatch, build_modules
from .screen import Screen

log = logging.getLogger(__name__)


def detect_overlays(screen: Screen) -> set[str]:
    """识别当前快照上叠加了哪些任务控件（Phase 0 只用于 --inspect 展示）。"""
    keys: set[str] = set()

    if (screen.find_rid(config.AD_COUNTDOWN_RID) is not None
            or re.search(config.AD_VIDEO_FEED_COUNTDOWN_RE, screen.joined_text())):
        keys.add("countdown")
    if (screen.find_desc(config.RED_PACKET_DESC) is not None
            or screen.find_rid(config.AD_VIDEO_WIDGET_RID) is not None):
        keys.add("progress_ring")
    if (screen.find_desc(config.AD_CLOSE_DESC) is not None
            or screen.find_rid(config.AD_VIDEO_FEED_CLOSE_RID) is not None):
        keys.add("close_button")
    if any(n.rid in config.AD_LIVE_CLOSE_RIDS for n in screen.nodes):
        keys.add("close_button")
    if any(h in screen.xml for h in config.AD_SURPRISE_HINTS):
        keys.add("close_button")
    if config.CHEST_REWARD_TITLE in screen.xml:
        keys.add("reward_modal")
    if any(n.text.strip() == config.SHORT_DRAMA_WIDGET_TEXT
           for n in screen.nodes):
        keys.add("short_drama_ring")
    if any(n.cls == config.CHECKIN_BUTTON_CLASS
           and n.text.strip().startswith(config.CHECKIN_PENDING_PREFIX)
           for n in screen.nodes):
        keys.add("checkin_pending")
    novel_page = (
        any(hint in screen.xml for hint in
            config.NOVEL_CHANNEL_HINTS + config.NOVEL_READER_HINTS)
        or any(rid in screen.xml for rid in
               config.NOVEL_CHANNEL_RIDS + config.NOVEL_READER_RIDS
               + config.NOVEL_INTRO_RIDS))
    if novel_page:
        keys.add("novel_page")
        if (config.NOVEL_READER_COIN_RID in screen.xml
                or any(hint in (n.text + n.desc) for n in screen.nodes
                       for hint in config.NOVEL_COIN_HINTS)):
            keys.add("novel_coin")
    if screen.find_text(config.AD_CLAIM_TEXT) is not None:
        keys.add("daily_task_entry")
    for n in screen.nodes:
        text = n.text.strip()
        if n.clickable and text.startswith(config.CHEST_CLAIM_PREFIX):
            keys.add("chest")
            break
    return keys


class Recognizer:
    def __init__(self, device, modules: list[BaseModule] | None = None):
        self.device = device
        self.modules = list(modules) if modules is not None else build_modules()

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
            if best is None or (match.score, module.priority) > (best.score, best_priority):
                best = match
                best_priority = module.priority

        if best is None:
            best = ModuleMatch(ModuleId.OTHER, 0, ["no_module_match"])
        best.overlays |= detect_overlays(screen)
        return best
