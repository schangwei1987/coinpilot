# -*- coding: utf-8 -*-
"""奖励视频页（AwardVideoPlayActivity）：看广告得金币的普通形态。

左上角 ``video_countdown`` 先显示「Xs后可领取」，结束后变成「已成功领取」。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .. import spec as config
from .... import runtime_defaults
from .... import timing
from ..overlays import OverlayRegistry
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def is_live_ad_screen(screen: Screen) -> bool:
    """是否直播形式广告页（PhotoDetailActivity + live_audience_plugin）。

    与普通奖励视频页（AwardVideoPlayActivity）不同：没有 video_countdown，
    右上角关闭按钮约观看 30 秒后才可出现；按返回键退不出去。
    """
    if screen.pkg != config.APP_PACKAGE:
        return False
    return ("live_audience_plugin" in screen.xml
            or any(n.rid in config.AD_LIVE_CLOSE_RIDS for n in screen.nodes))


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

    def find_continue_action(self, screen: Screen = None):
        """完成一条广告后定位「领取奖励/继续看广告」控件。"""
        screen = screen or Screen.capture(self.device)
        for node in screen.nodes:
            if (node.bounds
                    and any(hint in node.label
                            for hint in config.AD_CONTINUE_HINTS)):
                return node.bounds
        return None

    def wait_continue_state(self, timeout: float = None):
        """等待继续按钮、广告组完成提示或广告页自行退出。"""
        timeout = config.AD_CONTINUE_WAIT if timeout is None else timeout

        def step():
            screen = Screen.capture(self.device)
            joined = screen.joined_text()
            if any(hint in joined for hint in config.AD_GROUP_END_HINTS):
                return "finished", None
            bounds = self.find_continue_action(screen)
            if bounds is not None:
                return "continue", bounds
            if not self.is_visible():
                return "left", None
            return None

        return timing.poll(step, timeout, interval=0.5,
                           desc="等待广告组继续/完成状态")

    def wait_next_countdown(self, timeout: float = None):
        """点继续后等待下一条广告的「Xs后可领取」倒计时，而非旧领取文案。"""
        timeout = config.AD_NEXT_AD_TIMEOUT if timeout is None else timeout

        def step():
            screen = Screen.capture(self.device)
            text = self.countdown.text(screen)
            if "后可领取" in text:
                return "next", text
            if any(hint in screen.joined_text()
                   for hint in config.AD_GROUP_END_HINTS):
                return "finished", ""
            if not self.is_visible():
                return "left", ""
            return None

        return timing.poll(step, timeout, interval=0.5,
                           desc="等待下一条广告倒计时")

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

    def wait_live_ad(self, wait: float = None, interval: float = None,
                     left=None) -> str:
        """处理直播形式广告：没有倒计时，观看约 wait 秒后点右上角关闭。

        ``left`` 可选：返回是否已离开广告页（回到调用方页面）。默认按
        「离开快手或回到任务中心」判断；从活动页进入的直播广告关闭后会回到
        活动页而非任务中心，调用方需要传入自己的判断。

        返回值：
          "countdown" 等待期间出现了常规倒计时 → 交给正常流程；
          "gone"      广告页自行消失；
          "closed"    点到了右上角关闭按钮；
          ""          始终没找到关闭按钮。
        """
        wait = config.AD_LIVE_WAIT if wait is None else wait
        interval = config.AD_PROBE_INTERVAL if interval is None else interval
        log.info("  疑似直播形式广告，等待 %.0fs 后关闭", wait)

        def _left() -> bool:
            if left is not None:
                return bool(left())
            pkg, _ = self.device.app_current()
            return (pkg != config.APP_PACKAGE
                    or config.TASK_CENTER_HINT in self.device.dump())

        def wait_step():
            text = self.countdown_text()
            if self.is_valid_ad_text(text):
                log.info("  出现常规倒计时: %s", text)
                return "countdown"
            if _left():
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
            if _left():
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


@dataclass
class AdWatchResult:
    """看一个广告的结果（看广告任务 / 打卡子任务共用）。

    kind:
        claimed      常规/直播广告，已确认领取
        unclaimed    抓到有效倒计时，但没确认领取
        surprise     命中「惊喜活动」页，已关闭跳过
        live_closed  直播形式广告已关闭（按完成处理）
        live_failed  直播形式广告未能关闭
        no_ad        没抓到有效广告倒计时
    """

    kind: str
    text: str = ""
    closed: bool = False


class AdSession:
    """一个广告的公共消费流程，供 ``WatchAdTask`` 和打卡子任务复用。

    只负责「识别形态 → 等待领取」，不负责入口点击、重试计数和下一轮；
    退出广告页统一走 ``leave_to()``，避免各任务重复写返回/弹窗逻辑。
    """

    def __init__(self, ad_view, sample_interval: float = None,
                 max_wait: float = None, probe_timeout: float = None,
                 probe_interval: float = None, live_wait: float = None):
        self.ad_view = ad_view
        self.sample_interval = (config.AD_SAMPLE_INTERVAL
                                if sample_interval is None else sample_interval)
        self.max_wait = config.AD_MAX_WAIT if max_wait is None else max_wait
        self.probe_timeout = (config.AD_PROBE_TIMEOUT
                              if probe_timeout is None else probe_timeout)
        self.probe_interval = (config.AD_PROBE_INTERVAL
                               if probe_interval is None else probe_interval)
        self.live_wait = config.AD_LIVE_WAIT if live_wait is None else live_wait

    def watch_one(self, countdown_text: str = None, live_left=None,
                  known_live: bool = False) -> AdWatchResult:
        """看完当前广告页。调用前应确认已经进入广告页。

        ``live_left`` 透传给 ``wait_live_ad``，用于判断直播广告是否已退出；
        ``known_live`` 表示调用方已确认是直播形式广告，跳过常规倒计时探测，
        直接按 ``live_wait``（默认 30s）观看后关闭。
        """
        ad = self.ad_view

        # 先快速识别「惊喜活动 金币不停」页：无倒计时，点胶囊关闭即可。
        surprise = ad.is_surprise_form()
        if known_live and not surprise:
            text = ""
        else:
            text = ("" if surprise else
                    countdown_text or ad.wait_countdown(
                        self.probe_timeout, self.probe_interval))
            if not text and not surprise:
                surprise = ad.is_surprise_form()

        if surprise:
            closed = ad.close_surprise_ad()
            return AdWatchResult("surprise", closed=closed)

        if not text and (known_live or ad.is_live_form()):
            live = ad.wait_live_ad(self.live_wait, self.probe_interval,
                                   left=live_left)
            if live == "countdown":
                text = ad.wait_countdown(self.probe_timeout,
                                         self.probe_interval)
                if not text:
                    return AdWatchResult("no_ad")
            elif live in ("closed", "gone"):
                return AdWatchResult("live_closed", text=live)
            else:
                return AdWatchResult("live_failed")

        if text:
            claimed = ad.wait_claimed(self.max_wait, self.sample_interval)
            return AdWatchResult("claimed" if claimed else "unclaimed",
                                 text=text)
        return AdWatchResult("no_ad")

    def leave_to(self, nav, target, timeout: float = None) -> bool:
        """退出广告页到目标模块。

        先处理已经出现的 close_view 挽留框；没有就按一次返回，优先等目标
        页面出现（打卡页是常见的快速路径）。退不出去再交给 Navigator 的
        模块策略兜底。
        """
        if nav is None:
            return False
        # timeout 的 None 表示「用默认值」，必须在传进 wait_target() 前解析：
        # 那里只接受 float，None 会在 time.time() + timeout 处抛 TypeError。
        timeout = (runtime_defaults.NAV_LEAVE_TIMEOUT
                   if timeout is None else timeout)

        # 广告可能自行关闭、惊喜活动页也可能直接回任务中心：先确认当前位置，
        # 已经在目标页就不要多按一次返回（在任务中心按返回会退出应用）。
        # 这里用严格模块识别，不走 nav.at() 的起点页视觉兜底，避免把
        # 视频流误判成任务中心。
        current = nav.identify().module
        if current is target:
            return True
        if current is ModuleId.TASK_CENTER and target is not ModuleId.TASK_CENTER:
            return False

        close = nav.overlays.close_button
        cand = close.find(kinds=("close_view",))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
        else:
            nav.device.press_back()
            time.sleep(1.0)
            # 打卡/任务中心通常按一次返回就到；先快速判定，避免每次都等
            # close_view 弹窗的轮询超时。
            if nav.wait_target(target, timeout=3.0):
                return True
            cand = timing.poll(lambda: close.find(kinds=("close_view",)),
                               2.0, interval=0.3,
                               desc="等待广告挽留弹窗")
            if cand is not None:
                close.click(cand)
                time.sleep(config.CLOSE_TAP_WAIT)

        # 返回后可能直接落到任务中心（惊喜活动页常见）；到任务中心就不再
        # 按返回，交给上层重新进入目标页面。
        if (nav.identify().module is ModuleId.TASK_CENTER
                and target is not ModuleId.TASK_CENTER):
            return False
        if nav.wait_target(target, timeout=timeout):
            return True
        return nav.leave(target, timeout=timeout)
