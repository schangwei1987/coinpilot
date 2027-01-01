# -*- coding: utf-8 -*-
"""
开屏 / 激励广告的「跳过」控件。

只认屏幕上部区域的可点击「跳过」：广告里的「跳过广告 / 5s | 跳过」文案
形态不一，用包含匹配，但限定在屏幕顶部 30% 内，避免误点内容里的文案。

屏幕高度取当前 dump 里节点 bounds 的最大 y2（真实 dump 一定含全屏容器，
如 ``action_bar_root``）；取不到高度时不判定，避免把内容里的「跳过」当广告。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ....overlays.base import BaseOverlay
from ....screen import Screen

log = logging.getLogger(__name__)


def ad_skip_bounds(screen: Screen):
    """只读：屏幕上部「跳过」控件的 bounds；没有则返回 None。"""
    nodes = getattr(screen, "nodes", ()) or ()
    height = 0
    for node in nodes:
        bounds = node.bounds or (0, 0, 0, 0)
        height = max(height, int(bounds[3]))
    if not height:
        return None
    limit = height * config.AD_SKIP_MAX_Y_RATIO
    best = None
    for node in nodes:
        if not node.clickable:
            continue
        label = (node.text or node.desc or "").strip()
        if not label:
            continue
        if not any(text in label for text in config.AD_SKIP_TEXTS):
            continue
        if not node.bounds:
            continue
        if node.bounds[3] > limit:
            continue
        # 取最靠上、面积最小的那个（避免命中整屏遮罩）
        key = (node.bounds[1], node.area)
        if best is None or key < best[0]:
            best = (key, node.bounds)
    return best[1] if best else None


class AdSkipOverlay(BaseOverlay):
    key = "ad_skip"

    def __init__(self, device):
        self.device = device

    def detect(self, screen: Screen) -> bool:
        return ad_skip_bounds(screen) is not None

    def dismiss(self, screen: Screen = None) -> bool:
        """点一次「跳过」；返回是否真的点了。"""
        screen = screen or Screen.capture(self.device)
        bounds = ad_skip_bounds(screen)
        if bounds is None:
            return False
        log.info("点击广告「跳过」@ %s", bounds)
        self.device.click_bounds(bounds)
        time.sleep(config.AD_SKIP_SETTLE)
        return True
