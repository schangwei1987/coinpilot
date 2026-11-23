# -*- coding: utf-8 -*-
"""页面对象：起点页（去赚钱/任务中心）与看视频页。

起点页没有可读的无障碍文字，只能靠视觉锚点判断；看视频页可以通过
tk_uge_red_packet 这个 content-desc 快速识别。
"""
import logging
import re
import time
from dataclasses import dataclass

from . import config, timing, vision
from .modules import ModuleId
from .overlays import CloseButtonOverlay, OverlayRegistry
from .screen import parse_nodes

log = logging.getLogger(__name__)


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


def _iter_nodes(xml: str):
    """兼容层：把统一解析结果转成节点字典。

    Phase 0 保留旧调用方签名；Phase 3 页面对象拆到 modules/ 后删除。
    """
    for n in parse_nodes(xml):
        yield {
            "text": n.text,
            "desc": n.desc,
            "rid": n.rid,
            "cls": n.cls,
            "clickable": n.clickable,
            "bounds": n.bounds,
        }


def is_feed_visible(device) -> bool:
    """是否在看视频页（推荐流）。

    优先看红包挂件；挂件偶尔不渲染，此时用视频流特征控件兜底：
    必须在前台 HomeActivity 里，且出现点赞/评论/分享/暂停等任一控件。
    任务中心的 WebView 不会出现这些控件（实测为 0）。
    """
    if device.has_desc(config.RED_PACKET_DESC):
        return True
    pkg, activity = device.app_current()
    if pkg != config.APP_PACKAGE or "HomeActivity" not in activity:
        return False
    xml = device.dump()
    return any(hint in xml for hint in config.FEED_HINTS)


class StartPage:
    """起点：底部「去赚钱」= 任务中心。所有任务从这里开始、结束后回到这里。

    导航与重启统一委托给 ``Navigator``；本类只保留起点页专用的读取能力
    （视觉按钮、日常任务行、滚动）。
    """

    def __init__(self, device, nav=None):
        self.device = device
        self.nav = nav
        self.overlays = (nav.overlays if nav is not None
                         else OverlayRegistry(device))

    # ---------- 识别 ----------
    def action_point(self):
        """找到「连续看视频」区块的操作按钮（领金币 / 去看视频）。"""
        return vision.find_start_action(self.device.screenshot())

    def is_start_page(self) -> bool:
        """起点页判定（视觉锚点）；Navigator 用它兜底任务中心文本锚点。"""
        return self.action_point() is not None

    def is_watch_feed(self) -> bool:
        return is_feed_visible(self.device)

    def scroll_to_top(self) -> None:
        """手指下拉 = 页面回到顶部；只在找不到锚点时用一次，避免触发刷新。"""
        w, h = self.device.window_size()
        self.device.swipe(w // 2, int(h * 0.35), w // 2, int(h * 0.75), duration=0.4)
        time.sleep(1.0)

    # ---------- 对齐到起点 ----------
    def ensure(self, timeout: float = config.START_PAGE_TIMEOUT,
               restarts: int = config.START_RESTART_ATTEMPTS) -> bool:
        """无论当前在哪个页面，都把界面恢复到「去赚钱」并确认锚点可见。"""
        if self.nav is not None:
            return self.nav.ensure(ModuleId.TASK_CENTER, timeout=timeout,
                                   restarts=restarts)

        # 没有 Navigator 时的退化路径（测试/嵌入式使用）：只做锚点检查
        if self.is_start_page():
            return True
        self.scroll_to_top()
        return self.is_start_page()

    def restart(self, timeout: float = None) -> bool:
        """基础函数：重启应用并回到起点页。"""
        if self.nav is not None:
            return self.nav.restart(ModuleId.TASK_CENTER, timeout=timeout)
        if not self.device.restart_app():
            return False
        return timing.wait_until(self.is_start_page,
                                 config.START_PAGE_TIMEOUT if timeout is None else timeout,
                                 interval=1.0, desc="等待起点页")

    # ---------- 开始条件：领金币 → 去看视频 ----------
    def enter_watch_task(self, max_attempts: int = 3) -> bool:
        """在起点页执行「领金币（如有）→ 去看视频」，进入看视频小任务页。

        状态机：
          - 按钮是「领金币」：点击后出现奖励弹窗，点「继续赚钱」会直接进入看视频页；
          - 按钮是「去看视频」：点击后直接进入看视频页；
          - 两种情况都用「是否出现红包挂件」来确认，不做文字识别。
        """
        for attempt in range(1, max_attempts + 1):
            if self.is_watch_feed():
                log.info("已进入看视频页")
                return True
            if not self.ensure():
                return False

            pos = self.action_point()
            if pos is None:
                self.scroll_to_top()
                pos = self.action_point()
            if pos is None:
                log.warning("未找到起点页的「领金币/去看视频」按钮")
                continue

            log.info("点击起点页按钮（领金币或去看视频）@ %s", pos)
            self.device.tap(*pos)
            if self._wait_feed_or_modal(timeout=8.0):
                return True
            log.info("第 %d 次尝试未进入看视频页，重试", attempt)

        log.warning("多次尝试后仍未进入看视频页")
        return False

    def _wait_feed_or_modal(self, timeout: float) -> bool:
        def step():
            time.sleep(config.POST_TAP_WAIT)
            if self.is_watch_feed():
                log.info("已进入看视频页")
                return True

            pos = vision.find_modal_continue(self.device.screenshot())
            if pos is None:
                return None

            log.info("检测到「任务完成奖励」弹窗，点击「继续赚钱」@ %s", pos)
            self.device.tap(*pos)
            ok = timing.wait_until(self.is_watch_feed, config.FEED_TIMEOUT,
                                   interval=config.POST_TAP_WAIT,
                                   desc="进入看视频页")
            if ok:
                log.info("已进入看视频页")
            return ok

        return bool(timing.poll(step, timeout, interval=0,
                                desc="进入看视频页"))

    # ---------- 日常任务（看广告得金币等） ----------
    def is_task_center(self) -> bool:
        """是否在任务中心（含「日常任务」列表的页面）。"""
        return config.TASK_CENTER_HINT in self.device.dump()

    def find_daily_task_action(self, title: str, button_text: str):
        """在任务中心找指定日常任务行右侧的按钮（不滚动）。"""
        return self.overlays.daily_task_entry.find(title, button_text)

    def find_ad_entry(self, scrolls: int = 3):
        """找「看广告得金币」行的「领福利」按钮；找不到时上滑页面继续找。"""
        for i in range(scrolls + 1):
            bounds = self.find_daily_task_action(config.AD_TASK_TITLE, config.AD_CLAIM_TEXT)
            if bounds:
                return bounds
            if i < scrolls:
                self._scroll_up_once()
        return None

    def _scroll_up_once(self) -> None:
        """手指上滑 = 内容向上，露出更下方的「日常任务」列表。"""
        w, h = self.device.window_size()
        self.device.swipe(w // 2, int(h * 0.72), w // 2, int(h * 0.34), duration=0.35)
        time.sleep(1.0)


class WatchFeed:
    """看视频小任务页：普通推荐流 + 左上角红包进度挂件。"""

    def __init__(self, device):
        self.device = device

    def is_visible(self) -> bool:
        return is_feed_visible(self.device)

    def has_widget(self) -> bool:
        """红包进度挂件是否真的渲染出来了。"""
        return self.device.has_desc(config.RED_PACKET_DESC)

    def wait_widget(self, timeout: float = config.WIDGET_WAIT) -> bool:
        return timing.wait_until(self.has_widget, timeout, interval=0.5,
                                 desc="等待红包挂件渲染")

    def ring_bounds(self):
        """红包挂件的 bounds；取不到时用实机标定的默认值。"""
        return self.device.find_bounds(config.RED_PACKET_DESC) or config.DEFAULT_RED_PACKET_BOX

    def progress(self, bounds=None):
        """当前红包进度（圆弧角度 0~360）；进度环不可见返回 None。"""
        bounds = bounds or self.ring_bounds()
        return vision.measure_arc(self.device.screenshot(), bounds)


class AdPage:
    """看广告得金币：奖励视频页（AwardVideoPlayActivity）。

    左上角 `video_countdown` 文案先显示「Xs后可领取XXX金币」，
    倒计时结束后变成「已成功领取XXX金币」。按返回键会弹出「再看1个」弹窗，
    右上角 X 的 content-desc 是 close_view。
    """

    def __init__(self, device):
        self.device = device
        self.close_button = CloseButtonOverlay(device)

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
        """左上角倒计时/领取结果文案（已去空白）；读不到返回 ""。"""
        return (self.device.find_text_by_resource_id(config.AD_COUNTDOWN_RID) or "").strip()

    @staticmethod
    def is_valid_ad_text(text: str) -> bool:
        """「24s后可领取327金币」「已成功领取327金币」这类有效广告文案。"""
        return bool(text) and any(hint in text for hint in config.AD_VALID_HINTS)

    def wait_countdown(self, timeout: float = None, interval: float = None) -> str:
        """进入广告页后，等待抓到有效倒计时文案。

        返回首次抓到的有效文案；超时或广告页消失返回 ""。用于区分
        「真的开始播广告」和「点进去后没加载出广告」两种情况。
        """
        timeout = config.AD_PROBE_TIMEOUT if timeout is None else timeout
        interval = config.AD_PROBE_INTERVAL if interval is None else interval
        last = None

        def step():
            nonlocal last
            if not self.is_visible():
                log.info("  广告页已不可见")
                return ""          # 空串作为「提前结束」的返回值
            text = self.countdown_text()
            if text and text != last:
                log.info("  广告状态: %s", text)
                last = text
            if self.is_valid_ad_text(text):
                return text
            return None

        return timing.poll(step, timeout, interval, desc="抓取广告倒计时") or ""

    def wait_claimed(self, timeout: float = None, interval: float = None) -> bool:
        """每 interval 秒读一次倒计时文案，直到出现「已成功领取」。"""
        timeout = config.AD_MAX_WAIT if timeout is None else timeout
        interval = config.AD_SAMPLE_INTERVAL if interval is None else interval
        last = None

        def step():
            nonlocal last
            if not self.is_visible():
                log.warning("  广告页已不可见，停止等待")
                return False
            text = self.countdown_text()
            if text and text != last:
                log.info("  广告状态: %s", text)
                last = text
            if text.startswith(config.AD_CLAIMED_PREFIX):
                log.info("  已成功领取")
                return True
            return None

        return bool(timing.poll(step, timeout, interval, desc="等待广告领取完成"))

    def close_popup(self, timeout: float = None) -> bool:
        """点击「再看1个」弹窗右上角的 X（content-desc=close_view）。"""
        timeout = config.AD_POPUP_TIMEOUT if timeout is None else timeout
        return self.close_button.dismiss(timeout, kinds=("close_view",))

    # ---------- 直播形式广告 ----------
    def is_live_form(self) -> bool:
        """是否直播形式的广告：没有 video_countdown，且已离开任务中心。

        直播广告的 Activity 不一定还是 AwardVideoPlayActivity（实测是
        PhotoDetailActivity），所以不用 Activity 名判断，只看三件事：
        仍在快手内、任务中心锚点「日常任务」不存在、读不到倒计时文案。
        """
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
        """是否「惊喜活动 金币不停」这类无倒计时的全屏活动页。

        实测 Activity 仍是 AwardVideoPlayActivity；大标题是图片，但
        「完成全部任务可得」「到底啦！」等文本在无障碍树里。
        """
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
        返回 True 表示已点掉关闭流程（是否回到任务中心由上层再确认）。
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


class ChestPage:
    """任务中心宝箱挂件，以及领取后的「开宝箱奖励已到账」弹窗。

    宝箱挂件在无障碍树里：
      可领取：text="点击领176"，clickable=true
      倒计时：text="19:55 领58"（不可领取）
    奖励弹窗右上角的 X 是匿名 android.widget.Image，只能按 class/位置识别。
    """

    def __init__(self, device):
        self.device = device
        self.close_button = CloseButtonOverlay(device)

    def find_claim(self):
        """找「点击领XXX」的宝箱按钮；没有可领取宝箱返回 None。"""
        for n in _iter_nodes(self.device.dump()):
            if not n["clickable"] or n["bounds"] is None:
                continue
            text = n["text"].strip()
            if not text.startswith(config.CHEST_CLAIM_PREFIX):
                continue
            if not any(ch.isdigit() for ch in text):
                continue
            x1, y1, x2, y2 = n["bounds"]
            if x2 <= x1 or y2 <= y1:
                continue
            return n["bounds"]
        return None

    def claim_text(self) -> str:
        """可领取宝箱的文案（如「点击领176」）；没有返回 ""。"""
        for n in _iter_nodes(self.device.dump()):
            text = n["text"].strip()
            if n["clickable"] and text.startswith(config.CHEST_CLAIM_PREFIX):
                return text
        return ""

    def reward_visible(self) -> bool:
        return config.CHEST_REWARD_TITLE in self.device.dump()

    def wait_reward(self, timeout: float = None) -> bool:
        timeout = config.CHEST_REWARD_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.reward_visible, timeout, interval=0.5,
                                 desc="等待宝箱奖励弹窗")

    def _find_close_button(self):
        """弹窗右上角的小 X（统一匿名候选链）。"""
        cand = self.close_button.find(kinds=("anonymous",))
        return cand.bounds if cand is not None else None

    def close_reward(self, timeout: float = None) -> bool:
        """点 X 关闭奖励弹窗，直到标题消失。"""
        timeout = config.CHEST_CLOSE_TIMEOUT if timeout is None else timeout
        state = {"clicked": False}

        def step():
            if state["clicked"] and not self.reward_visible():
                return True
            if not state["clicked"]:
                bounds = self._find_close_button()
                if bounds:
                    self.device.click_bounds(bounds)
                    log.info("  点击宝箱弹窗 X @ %s", bounds)
                    state["clicked"] = True
                    time.sleep(1.0)
            return None

        if timing.poll(step, timeout, interval=0.5, desc="关闭宝箱奖励弹窗"):
            return True
        return not self.reward_visible()


class AdVideoPage:
    """刷广告视频赚金币：PhotoDetailActivity 里的广告视频流。

    左上角：
      icon_container                    进度环（黄色圆弧，用 measure_arc 测量）
      award_shopping_count_text_view    「3/50」已完成数 / 总数
    右下列表与普通视频流一致：未点赞 / 评论 / 未收藏 / 分享。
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
        for n in _iter_nodes(self.device.dump()):
            if n["rid"] == config.AD_VIDEO_WIDGET_RID and n["bounds"]:
                b = n["bounds"]
                if b[2] > b[0] and b[3] > b[1]:
                    bounds = b
            elif n["rid"] == config.AD_VIDEO_COUNTER_RID:
                m = re.search(r"(\d+)\s*/\s*(\d+)", n["text"])
                if m:
                    done, total = int(m.group(1)), int(m.group(2))
        return bounds, done, total

    def feed_state(self) -> FeedState:
        """「连续刷广告得金币」页状态：倒计时/金币/领取/可继续/已结束。

        倒计时文案被拆成多个 TextView（「观看」「23」「秒后 可得」「19金币」），
        所以拼接所有 text 后用正则解析。
        """
        screen = self.device.snapshot()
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
        screen = self.device.snapshot()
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
