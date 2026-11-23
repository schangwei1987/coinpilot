# -*- coding: utf-8 -*-
"""奖励视频页（AwardVideoPlayActivity）：看广告得金币的普通形态。

左上角 ``video_countdown`` 先显示「Xs后可领取」，结束后变成「已成功领取」。
"""
from __future__ import annotations

import logging
import time

from .. import config, timing
from ..overlays import OverlayRegistry
from ..screen import Screen
from .base import BaseModule, ModuleId, ModuleMatch

log = logging.getLogger(__name__)


class AdVideoModule(BaseModule):
    id = ModuleId.AD_VIDEO
    priority = 75

    def detect(self, screen: Screen) -> ModuleMatch | None:
        in_activity = (screen.pkg == config.APP_PACKAGE
                       and config.AD_ACTIVITY_HINT in screen.activity)
        node = screen.find_rid(config.AD_COUNTDOWN_RID)

        if node is not None:
            text = (node.text or "").strip()
            signals = [f"rid:{config.AD_COUNTDOWN_RID}"]
            if any(h in text for h in config.AD_VALID_HINTS):
                signals.append(f"text:{text}")
            return ModuleMatch(self.id, 78 if in_activity else 70, signals)

        if in_activity:
            # Activity 已进入但倒计时控件还没渲染出来
            return ModuleMatch(self.id, 55,
                               [f"activity:{config.AD_ACTIVITY_HINT}"])
        return None

    def leave_step(self, nav) -> bool:
        """退出奖励视频页：点挽留框 close_view，没有就按一次返回再轮询。

        按返回会弹出「再看1个」挽留框，弹窗动画约 1~2 秒，所以按完必须
        轮询 close_view 而不是继续按返回——连续按返回会把刚弹出的挽留框
        按掉，导致一直退不出去。
        """
        close = nav.overlays.close_button

        cand = close.find(kinds=("close_view",))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True

        nav.device.press_back()
        time.sleep(1.0)
        cand = timing.poll(lambda: close.find(kinds=("close_view",)),
                           config.AD_POPUP_TIMEOUT, interval=0.5,
                           desc="等待广告挽留弹窗")
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
        return True


class AdVideoView:
    """奖励视频页（AwardVideoPlayActivity）：普通/直播/惊喜活动三种形态。

    左上角 ``video_countdown`` 先显示「Xs后可领取」，结束后变成「已成功领取」。
    倒计时读取交给 ``CountdownOverlay``，关闭交给 ``CloseButtonOverlay``。
    """

    def __init__(self, device, overlays=None):
        self.device = device
        self.overlays = overlays if overlays is not None else OverlayRegistry(device)
        self.countdown = self.overlays.countdown
        self.close_button = self.overlays.close_button

    def is_visible(self) -> bool:
        pkg, activity = self.device.app_current()
        if pkg == config.APP_PACKAGE and config.AD_ACTIVITY_HINT in activity:
            return True
        return self.device.find_bounds_by_resource_id(config.AD_COUNTDOWN_RID) is not None

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = config.AD_ENTER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_visible, timeout, interval=0.5,
                                 desc="等待广告页出现")

    def countdown_text(self) -> str:
        return self.countdown.text()

    def is_valid_ad_text(self, text: str) -> bool:
        return self.countdown.is_valid(text)

    def wait_countdown(self, timeout: float = None, interval: float = None) -> str:
        """进入广告页后等待抓到有效倒计时文案。"""
        return self.countdown.wait_valid(timeout, interval, still=self.is_visible)

    def wait_claimed(self, timeout: float = None, interval: float = None) -> bool:
        """每 interval 秒读一次倒计时文案，直到出现「已成功领取」。"""
        return self.countdown.wait_claimed(timeout, interval,
                                           still=self.is_visible)

    def close_popup(self, timeout: float = None) -> bool:
        """点击「再看1个」弹窗右上角的 X（content-desc=close_view）。"""
        return self.close_button.dismiss(timeout, kinds=("close_view",))

    # ---------- 直播形式广告 ----------
    def is_live_form(self) -> bool:
        """是否直播形式的广告：没有 video_countdown，且已离开任务中心。"""
        pkg, _ = self.device.app_current()
        if pkg != config.APP_PACKAGE:
            return False
        if config.TASK_CENTER_HINT in self.device.dump():
            return False
        return not self.countdown_text().strip()

    def find_live_close(self):
        """直播形式广告右上角的关闭按钮（统一候选链）。"""
        cand = self.close_button.find(
            kinds=("close_view", "live_rid", "label", "anonymous"))
        return cand.bounds if cand is not None else None

    def wait_live_ad(self, wait: float = None, interval: float = None) -> str:
        """处理直播形式广告：没有倒计时，观看约 wait 秒后点右上角关闭。

        返回值：
          "countdown" 等待期间出现了常规倒计时 → 交给正常流程；
          "gone"      广告页自行消失；
          "closed"    点到了右上角关闭按钮；
          ""          始终没找到关闭按钮。
        """
        wait = config.AD_LIVE_WAIT if wait is None else wait
        interval = config.AD_PROBE_INTERVAL if interval is None else interval
        log.info("  疑似直播形式广告，等待 %.0fs 后关闭", wait)

        def wait_step():
            text = self.countdown_text()
            if self.is_valid_ad_text(text):
                log.info("  出现常规倒计时: %s", text)
                return "countdown"
            pkg, _ = self.device.app_current()
            if pkg != config.APP_PACKAGE or config.TASK_CENTER_HINT in self.device.dump():
                log.info("  已离开直播广告")
                return "gone"
            return None

        result = timing.poll(wait_step, wait, interval, desc="等待直播广告")
        if result:
            return result

        clicks = 0  # 最多点 2 次，避免在别的页面反复误触右上角

        def close_step():
            nonlocal clicks
            text = self.countdown_text()
            if self.is_valid_ad_text(text):
                log.info("  出现常规倒计时: %s", text)
                return "countdown"

            # 关掉之后立即停手，不要在任务中心等别的页面点右上角，避免误触
            pkg, _ = self.device.app_current()
            left = (pkg != config.APP_PACKAGE
                    or config.TASK_CENTER_HINT in self.device.dump())
            if left:
                log.info("  直播广告已关闭" if clicks else "  已离开直播广告")
                return "closed" if clicks else "gone"

            bounds = self.find_live_close() if clicks < 2 else None
            if bounds:
                self.device.click_bounds(bounds)
                log.info("  点击直播广告关闭按钮 @ %s", bounds)
                clicks += 1
                time.sleep(1.5)
                return None
            time.sleep(0.5)
            return None

        result = timing.poll(close_step, config.AD_LIVE_CLOSE_TIMEOUT,
                             interval=0, desc="关闭直播广告")
        if result:
            return result
        if clicks:
            log.info("  已点击关闭按钮")
            return "closed"
        log.warning("  %.0fs 后仍未找到右上角关闭按钮", wait)
        return ""

    # ---------- 惊喜活动页 ----------
    def is_surprise_form(self) -> bool:
        """是否「惊喜活动 金币不停」这类无倒计时的全屏活动页。"""
        pkg, _ = self.device.app_current()
        if pkg != config.APP_PACKAGE:
            return False
        xml = self.device.dump()
        return any(hint in xml for hint in config.AD_SURPRISE_HINTS)

    def find_surprise_close(self):
        """活动页右上角「广告 | ✕」胶囊的 bounds；找不到返回 None。"""
        cand = self.close_button.find(kinds=("surprise",))
        return cand.bounds if cand is not None else None

    def close_surprise_ad(self, timeout: float = None) -> bool:
        """关闭「惊喜活动 金币不停」页，不重启应用。

        点右上角「广告 | ✕」→ 出现「完成全部任务 可领…」确认框 →
        点其 close_view，确认框和活动页一起退出、回到任务中心。
        """
        cand = self.close_button.find(kinds=("surprise",))
        if cand is None:
            log.warning("  未找到活动页右上角「%s | ✕」按钮",
                        config.AD_SURPRISE_CLOSE_TEXT)
            return False

        self.close_button.click(cand)
        time.sleep(1.5)

        timeout = config.AD_SURPRISE_CLOSE_TIMEOUT if timeout is None else timeout
        if self.close_popup(timeout):
            log.info("  已关闭活动页确认弹窗")
            time.sleep(1.0)
            return True

        # 有些版本点胶囊会直接退出，没有确认弹窗
        if (self.device.find_bounds(config.AD_CLOSE_DESC) is None
                and not self.is_surprise_form()):
            log.info("  活动页已直接关闭")
            return True
        return False
