# -*- coding: utf-8 -*-
"""广告视频流（PhotoDetailActivity + 左上角进度环 + X/Y 计数）。

与直播广告共用 PhotoDetailActivity，所以识别必须看锚点：
``icon_container``（进度环）或 ``award_shopping_count_text_view``（X/Y）。
得分略高于直播，保证同帧两者都命中时优先识别为广告视频流。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from .. import spec as config
from .... import timing
from .. import vision
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId


class AdVideoFeedModule(BaseModule):
    id = ModuleId.AD_VIDEO_FEED
    priority = 82

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        # 新形态（连续刷广告得金币）：PhotoDetailActivity + commercial_neo 播放器
        root = screen.find_rid(config.AD_VIDEO_FEED_ROOT_RID)
        player = screen.find_rid(config.AD_VIDEO_FEED_PLAYER_RID)
        if root is not None or player is not None:
            signals = []
            if root is not None:
                signals.append(f"rid:{config.AD_VIDEO_FEED_ROOT_RID}")
            if player is not None:
                signals.append(f"rid:{config.AD_VIDEO_FEED_PLAYER_RID}")
            if re.search(config.AD_VIDEO_FEED_COUNTDOWN_RE, screen.joined_text()):
                signals.append("countdown_text")
            return ModuleMatch(self.id, 86, signals)

        # 旧形态：左上角 icon_container + X/Y 计数
        ring = screen.find_rid(config.AD_VIDEO_WIDGET_RID)
        counter = screen.find_rid(config.AD_VIDEO_COUNTER_RID)
        if ring is None and counter is None:
            return None

        in_activity = config.AD_VIDEO_ACTIVITY_HINT in screen.activity
        signals = []
        if ring is not None:
            signals.append(f"rid:{config.AD_VIDEO_WIDGET_RID}")
        if counter is not None:
            signals.append(f"rid:{config.AD_VIDEO_COUNTER_RID}")
        if in_activity:
            signals.append(f"activity:{config.AD_VIDEO_ACTIVITY_HINT}")
        return ModuleMatch(self.id, 82 if in_activity else 76, signals)

    def leave_step(self, nav) -> bool:
        """退出广告视频流。

        新形态：左上角 video_close_icon → 「别走」挽留框 → close_view；
        旧形态：按返回 → 挽留框 → close_view。
        领取 toast 期间顶栏会消失约 2 秒，所以等关闭按钮恢复再判定。
        """
        screen = nav.snapshot()
        close = nav.overlays.close_button

        # 1) 挽留框 / 「再看1个」弹窗
        cand = close.find(screen=screen, kinds=("close_view",))
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
            return True

        # 2) 新形态：左上角 video_close_icon
        is_feed = (screen.find_rid(config.AD_VIDEO_FEED_ROOT_RID) is not None
                   or screen.find_rid(config.AD_VIDEO_FEED_PLAYER_RID) is not None)
        if is_feed:
            cand = close.find(screen=screen, kinds=("feed_rid",))
            if cand is not None:
                close.click(cand)
                time.sleep(1.5)
                return True
            bounds = timing.poll(
                lambda: nav.device.find_bounds_by_resource_id(
                    config.AD_VIDEO_FEED_CLOSE_RID),
                config.AD_VIDEO_FEED_CLOSE_WAIT, interval=0.5,
                desc="等待广告视频关闭按钮")
            if bounds is not None:
                nav.device.click_bounds(bounds)
                time.sleep(1.5)
                return True

        # 3) 旧形态，或关闭控件异常：返回键唤起挽留框，再轮询 close_view。
        #    弹窗动画约 1~2 秒，不能连续按返回（会把挽留框按掉）。
        nav.device.press_back()
        time.sleep(1.0)
        cand = timing.poll(lambda: close.find(kinds=("close_view",)),
                           config.AD_POPUP_TIMEOUT, interval=0.5,
                           desc="等待广告视频挽留弹窗")
        if cand is not None:
            close.click(cand)
            time.sleep(config.CLOSE_TAP_WAIT)
        return True


@dataclass
class FeedState:
    """「连续刷广告得金币」页的状态（一次 dump 解析）。"""

    in_activity: bool = False
    on_page: bool = False
    seconds: int | None = None
    coins: int | None = None
    claimed: bool = False
    can_continue: bool = False
    finished: bool = False


class AdVideoFeedView:
    """广告视频内容页（PhotoDetailActivity）的操作门面。

    旧形态：左上角进度环 ``icon_container`` + ``X/Y`` 计数；
    新形态：``award_video_root_view`` + 底部拆分倒计时。
    """

    def __init__(self, device):
        self.device = device

    def in_activity(self) -> bool:
        pkg, activity = self.device.app_current()
        return (pkg == config.APP_PACKAGE
                and config.AD_VIDEO_ACTIVITY_HINT in activity)

    def state(self):
        """一次 dump 返回 (进度环 bounds, 已完成数, 总数)。"""
        bounds = None
        done = total = None
        screen = Screen.capture(self.device)
        for node in screen.nodes:
            if node.rid == config.AD_VIDEO_WIDGET_RID and node.bounds:
                b = node.bounds
                if b[2] > b[0] and b[3] > b[1]:
                    bounds = b
            elif node.rid == config.AD_VIDEO_COUNTER_RID:
                m = re.search(r"(\d+)\s*/\s*(\d+)", node.text)
                if m:
                    done, total = int(m.group(1)), int(m.group(2))
        return bounds, done, total

    def feed_state(self) -> FeedState:
        """「连续刷广告得金币」页状态：倒计时/金币/领取/可继续/已结束。

        倒计时文案被拆成多个 TextView（「观看」「23」「秒后 可得」「19金币」），
        所以拼接所有 text 后用正则解析。
        """
        screen = Screen.capture(self.device)
        in_activity = (
            screen.pkg == config.APP_PACKAGE
            and config.AD_VIDEO_ACTIVITY_HINT in screen.activity
        )
        joined = screen.joined_text()
        m = re.search(config.AD_VIDEO_FEED_COUNTDOWN_RE, joined)
        claimed = any(h in joined for h in config.AD_VIDEO_FEED_CLAIMED_HINTS)
        can_continue = any(h in joined
                           for h in config.AD_VIDEO_FEED_CONTINUE_HINTS)
        finished = any(h in joined for h in config.AD_VIDEO_FEED_END_HINTS)

        # 领取 toast 出现的瞬间播放器控件会短暂消失，所以把
        # 关闭按钮 / 领取提示 / 继续提示也算作「还在广告页」的证据。
        has_anchor = (
            screen.find_rid(config.AD_VIDEO_FEED_ROOT_RID) is not None
            or screen.find_rid(config.AD_VIDEO_FEED_PLAYER_RID) is not None
            or screen.find_rid(config.AD_VIDEO_FEED_CLOSE_RID) is not None
            or m is not None
            or claimed
            or can_continue
        )
        return FeedState(
            in_activity=in_activity,
            on_page=in_activity and has_anchor,
            seconds=int(m.group(1)) if m else None,
            coins=int(m.group(2)) if m else None,
            claimed=claimed,
            can_continue=can_continue,
            finished=finished,
        )

    def form(self) -> str:
        """一次判断页面形态："feed"（连续刷广告）/ "legacy"（X/50）/ "none"。"""
        if not self.in_activity():
            return "none"
        if self.feed_state().on_page:
            return "feed"
        screen = Screen.capture(self.device)
        if (screen.find_rid(config.AD_VIDEO_WIDGET_RID) is not None
                or screen.find_rid(config.AD_VIDEO_COUNTER_RID) is not None):
            return "legacy"
        return "none"

    def is_visible(self) -> bool:
        return self.form() != "none"

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = config.AD_VIDEO_ENTER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_visible, timeout, interval=0.5,
                                 desc="等待广告视频页出现")

    def progress(self, bounds=None):
        """当前广告视频的观看进度（圆弧角度）；读不到返回 None。"""
        if bounds is None:
            bounds = self.state()[0]
        if bounds is None:
            return None
        return vision.measure_arc(self.device.screenshot(), bounds)
