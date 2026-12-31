"""快手极速版叠加控件的快照识别规则。"""
from __future__ import annotations

import re

from .. import spec as config
from ....screen import Screen
from .task_center_popups import match_xml_rules


def detect_overlays(screen: Screen) -> set[str]:
    """识别当前快照上叠加了哪些快手任务控件。"""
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
    if screen.contains_text(*config.AD_SURPRISE_HINTS):
        keys.add("close_button")
    if screen.contains_text(config.CHEST_REWARD_TITLE):
        keys.add("reward_modal")
    if any(n.text.strip() == config.SHORT_DRAMA_WIDGET_TEXT
           for n in screen.nodes):
        keys.add("short_drama_ring")
    if any(n.cls == config.CHECKIN_BUTTON_CLASS
           and n.text.strip().startswith(config.CHECKIN_PENDING_PREFIX)
           for n in screen.nodes):
        keys.add("checkin_pending")
    novel_page = (
        screen.contains_text(*(config.NOVEL_CHANNEL_HINTS
                               + config.NOVEL_READER_HINTS))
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
    if match_xml_rules(screen) is not None:
        keys.add("task_center_popup")
    for node in screen.nodes:
        text = node.text.strip()
        if node.clickable and text.startswith(config.CHEST_CLAIM_PREFIX):
            keys.add("chest")
            break
    return keys
