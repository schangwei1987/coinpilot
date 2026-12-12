# -*- coding: utf-8 -*-
"""倒计时叠加控件（奖励视频页左上角 video_countdown）。

文案先显示「Xs后可领取XXX金币」，结束后变成「已成功领取XXX金币」。
读取逻辑原来散落在 ``AdPage.wait_countdown / wait_claimed``，这里收敛成
一个控件；页面是否还在由调用方通过 ``still`` 回调判断。
"""
from __future__ import annotations

import logging

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....overlays.base import BaseOverlay

log = logging.getLogger(__name__)


class CountdownOverlay(BaseOverlay):
    key = "countdown"

    def __init__(self, device, rid: str = None,
                 valid_hints: tuple = None, claimed_prefix: str = None):
        self.device = device
        self.rid = config.AD_COUNTDOWN_RID if rid is None else rid
        self.valid_hints = config.AD_VALID_HINTS if valid_hints is None else valid_hints
        self.claimed_prefix = (config.AD_CLAIMED_PREFIX if claimed_prefix is None
                               else claimed_prefix)

    # ---------- 读取 ----------
    def detect(self, screen: Screen) -> bool:
        return screen.find_rid(self.rid) is not None

    def text(self, screen: Screen = None) -> str:
        """倒计时/领取结果文案（已去空白）；读不到返回 ""。"""
        if screen is not None:
            node = screen.find_rid(self.rid)
            return ((node.text if node else "") or "").strip()
        return (self.device.find_text_by_resource_id(self.rid) or "").strip()

    def is_valid(self, text: str) -> bool:
        """「24s后可领取327金币」「已成功领取327金币」这类有效广告文案。"""
        return bool(text) and any(hint in text for hint in self.valid_hints)

    # ---------- 等待 ----------
    def wait_valid(self, timeout: float = None, interval: float = None,
                   still=None) -> str:
        """等待抓到有效倒计时文案；超时或页面消失返回 ""。"""
        timeout = config.AD_PROBE_TIMEOUT if timeout is None else timeout
        interval = config.AD_PROBE_INTERVAL if interval is None else interval
        last = [None]

        def step():
            if still is not None and not still():
                log.info("  广告页已不可见")
                return ""
            text = self.text()
            if text and text != last[0]:
                log.info("  广告状态: %s", text)
                last[0] = text
            return text if self.is_valid(text) else None

        return timing.poll(step, timeout, interval, desc="抓取广告倒计时") or ""

    def wait_claimed(self, timeout: float = None, interval: float = None,
                     still=None) -> bool:
        """每 interval 秒读一次倒计时文案，直到出现「已成功领取」。"""
        timeout = config.AD_MAX_WAIT if timeout is None else timeout
        interval = config.AD_SAMPLE_INTERVAL if interval is None else interval
        last = [None]

        def step():
            if still is not None and not still():
                log.warning("  广告页已不可见，停止等待")
                return False
            text = self.text()
            if text and text != last[0]:
                log.info("  广告状态: %s", text)
                last[0] = text
            if text.startswith(self.claimed_prefix):
                log.info("  已成功领取")
                return True
            return None

        return bool(timing.poll(step, timeout, interval, desc="等待广告领取完成"))
