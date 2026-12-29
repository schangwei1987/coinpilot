# -*- coding: utf-8 -*-
"""短剧频道 / 短剧详情页（看短剧领金币任务的基础页面）。

两条进入路径
    1. 任务中心「日常任务」→「看短剧领金币」→「去领取」。进入短剧频道
       （HomeActivity），左上角有「看短剧」红包控件，胶囊外圈黄色进度弧
       就是领金币进度。**只有这条路径有「看短剧」/领金币控件**。
    2. 任意信息流左下角「看全集」→ 短剧详情页（PhotoDetailActivity）。
       这条路径没有「看短剧」控件，用「第N集」/「全M集」判断进度。
       任务进行中入口会变成「观看完整短剧，继续领金币」（旧版「查看完整
       短剧继续计时」），与「看全集」一样都进入剧集，由 ``entry`` 统一识别。

识别
    短剧频道可能落在 ``HomeActivity``，详情页落在 ``PhotoDetailActivity``，
    两者都还带着普通视频流的「暂停视频/未点赞/评论/分享」，所以识别不能
    只看 Activity：
    - 左上角 ``text="看短剧"``（准确命中领金币控件，70 分）；
    - 详情页标题 ``nasa_detail_title_serial_info``（无控件时的主锚点，68 分）；
    - ``element_caption_label`` 的「第N集」（66 分）；
    - 底部/浮层「…完整短剧…继续…」按钮（62 分兜底）。

切集、广告与分享浮层
    任务每集看 30~45 秒就上滑下一集；上滑后可能落到广告/推荐视频
    （仍是 ``PhotoDetailActivity``，底部提示「上滑继续观看短剧」），
    详情页锚点会消失；``is_ad`` 识别广告，任务等待 10 秒后再上滑跳过。
    该页面上的点击/上滑**必须**走 adb（``input tap`` /
    ``input swipe``）：uiautomator2 的注入式手势会被识别成长按，弹出
    「分享给朋友」浮层（分享到微信/不感兴趣/举报/倍速），浮层会盖住
    标题和集数锚点，「看全集」等点击也会被吃掉（见 ``Device.tap`` /
    ``Device.swipe``）。

完成
    左上角红包控件文案从「看短剧」变成「查看收益/查收益」时，说明今日
    短剧任务已完成；``find_earnings_widget`` /
    ``ShortDramaView.reward_finished`` 负责识别，任务据此立即结束，不再
    切换下一部短剧。这是任务唯一的正常结束条件。

退出
    短剧频道没有底部「去赚钱」标签。返回时会出现「确定要离开吗」挽留弹窗，
    必须点「狠心离开」才真正回到任务中心；详情页按一次返回则回到信息流。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from ..overlays.short_drama_popups import ShortDramaPopupGuard
from .ids import ModuleId

log = logging.getLogger(__name__)

# 控件必须在屏幕左上角，避免把别处的「看短剧」文案误当成进度控件
_WIDGET_X_RATIO = 0.35
_WIDGET_Y_RATIO = 0.45


def _screen_size(screen: Screen):
    """从控件树估算屏幕尺寸（根节点的 bounds 就是整屏）。"""
    w = h = 0
    for node in screen.nodes:
        b = node.bounds
        if not b:
            continue
        w = max(w, b[2])
        h = max(h, b[3])
    # 单测/转场时的残缺层级没有整屏根节点，用实机分辨率兜底
    return (w if w >= 720 else 1080), (h if h >= 1280 else 2340)


def _find_top_left_texts(screen: Screen, texts):
    w, h = _screen_size(screen)
    for node in screen.nodes:
        if node.text.strip() not in texts or not node.bounds:
            continue
        x1, y1, x2, y2 = node.bounds
        if x1 < w * _WIDGET_X_RATIO and y2 < h * _WIDGET_Y_RATIO:
            return node
    return None


def _find_top_left_text(screen: Screen, text: str):
    return _find_top_left_texts(screen, (text,))


def find_drama_widget(screen: Screen):
    """左上角「看短剧」领金币控件节点；没有返回 None。"""
    return _find_top_left_text(screen, config.SHORT_DRAMA_WIDGET_TEXT)


def find_earnings_widget(screen: Screen):
    """左上角红包控件变成「查看收益/查收益」时的节点；没有返回 None。

    这是短剧任务的**完成状态**：红包不再显示「看短剧」和进度弧，而是
    「查看收益」，此时应结束任务。
    """
    return _find_top_left_texts(screen, config.SHORT_DRAMA_EARNINGS_TEXTS)


def _contains(outer, inner) -> bool:
    """inner 是否完全落在 outer 矩形内。"""
    if not outer or not inner:
        return False
    return (outer[0] <= inner[0] and outer[1] <= inner[1]
            and outer[2] >= inner[2] and outer[3] >= inner[3])


def find_drama_cta(screen: Screen):
    """「查看完整短剧继续计时」/「观看完整短剧，继续领金币」按钮节点。

    文案里必须同时出现「完整短剧」和「继续/领金币/计时」等谓语，避免把
    详情页里普通的「完整短剧」描述误当成入口。真机上的按钮文字节点
    可能不可点击，可点击的是包住文字的按钮容器（如 [33,2115][712,2226]），
    因此优先返回包含匹配文字的 clickable 容器（面积不超过文字节点 4 倍，
    排除整屏容器）；否则返回面积最小的匹配文字节点。
    """
    w, h = _screen_size(screen)
    matched = []
    for node in screen.nodes:
        label = node.text + " " + node.desc
        if not (config.SHORT_DRAMA_CTA_HINT in label
                and any(hint in label
                        for hint in config.SHORT_DRAMA_CTA_EXTRA_HINTS)
                and node.bounds):
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 <= x1 or y2 <= y1:
            continue
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if not (0 <= cx <= w and 0 <= cy <= h):
            continue
        matched.append(node)
    if not matched:
        return None
    clickable = []
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 <= x1 or y2 <= y1:
            continue
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        if not (0 <= cx <= w and 0 <= cy <= h):
            continue
        if any(_contains(node.bounds, m.bounds)
               and node.area <= m.area * 4 for m in matched):
            clickable.append(node)
    if clickable:
        return min(clickable, key=lambda n: n.area)
    return min(matched, key=lambda n: n.area)


def find_share_panel(screen: Screen):
    """详情页「分享给朋友」浮层节点；没有返回 None。

    浮层由长按视频/注入式 swipe 触发，会盖住标题和集数锚点。它不是
    「离开详情页」，关掉后应继续观看。
    """
    node = screen.find_rid(config.SHORT_DRAMA_SHARE_PANEL_RID)
    if node is not None:
        return node
    for n in screen.nodes:
        if n.text.strip() == config.SHORT_DRAMA_SHARE_PANEL_TEXT:
            return n
    return None


def find_full_series(screen: Screen):
    """信息流左下角「看全集」按钮节点；没有返回 None。"""
    for node in screen.nodes:
        if node.text.strip() == config.SHORT_DRAMA_FULL_SERIES_TEXT and node.bounds:
            return node
    return None


def find_continue_hint(screen: Screen):
    """底部「上滑继续观看短剧」提示节点；没有返回 None。

    剧集播完/上滑落到推荐视频（仍是 PhotoDetailActivity）时详情页锚点
    消失、底部出现该提示，直接上滑即可继续下一集/下一部，不需要按
    「无入口」计数。
    """
    for node in screen.nodes:
        for label in (node.text, node.desc):
            if (label or "").strip() == config.SHORT_DRAMA_CONTINUE_HINT:
                return node
    return None


def find_leave_button(screen: Screen):
    """挽留弹窗上的离开按钮，返回 ``(node, 文案)``；没有返回 ``(None, "")``。

    不同版本弹窗按钮文案不同（「狠心离开」/「直接退出」/「坚持离开」），
    统一按 ``SHORT_DRAMA_LEAVE_TEXTS`` 匹配。
    """
    for node in screen.nodes:
        if not node.bounds:
            continue
        label = (node.text or "") + " " + (node.desc or "")
        for text in config.SHORT_DRAMA_LEAVE_TEXTS:
            if text in label:
                return node, text
    return None, ""


def entry_kind(node) -> str:
    """剧集入口类型：``full_series``（看全集）/ ``cta``（完整短剧）/ ``""``。"""
    if node is None:
        return ""
    label = (getattr(node, "text", "") or getattr(node, "desc", "") or "").strip()
    if label == config.SHORT_DRAMA_FULL_SERIES_TEXT:
        return "full_series"
    return "cta"


def find_inline_ad(screen: Screen) -> bool:
    """详情页/信息流里是否正在播放广告。

    只在强信号下判定：奖励视频 Activity、``commercial_neo`` 广告播放器，
    或屏幕顶部（y < 25%）的「广告」标识。普通详情页常驻的
    ``ad_serial_*`` / 相似推荐容器不能当广告依据。
    """
    if config.AD_ACTIVITY_HINT in screen.activity:
        return True
    _, h = _screen_size(screen)
    for node in screen.nodes:
        if node.area <= 0:
            continue
        if node.rid in config.SHORT_DRAMA_AD_RIDS:
            return True
        if (node.text.strip() == config.SHORT_DRAMA_AD_TEXT
                and node.bounds[1] < h * 0.25):
            return True
    return False


def find_episode_node(screen: Screen):
    """详情页「第N集｜…」节点；没有返回 None。"""
    for node in screen.nodes:
        if (node.rid == config.SHORT_DRAMA_CAPTION_RID
                and re.search(config.SHORT_DRAMA_EPISODE_RE, node.text)):
            return node
    return None


def _feed_panel_bounds(screen: Screen):
    """信息流左下角短剧信息面板的 bounds；不在短剧信息流返回 None。"""
    node = screen.find_rid(config.SHORT_DRAMA_FEED_PANEL_RID)
    return node.bounds if node is not None and node.area > 0 else None


def has_episode_info(screen: Screen) -> bool:
    """是否有详情页集数锚点（无 rid 的换肤/转场用双锚点兜底）。

    信息流底部也有「第N集 / 全M集」（旧版 ``tube_panel_episode_name``，
    新版在 ``tube_tk_info_panel`` 里且没有 rid），必须先排除，否则会把
    信息流误判成详情页。信息流才有「看全集」入口，详情页没有。
    """
    if screen.find_rid(config.SHORT_DRAMA_FEED_EPISODE_RID) is not None:
        return False
    if find_episode_node(screen) is not None:
        return True
    if find_full_series(screen) is not None:
        return False
    panel = _feed_panel_bounds(screen)
    has_episode = False
    has_total = False
    for node in screen.nodes:
        if panel is not None and _contains(panel, node.bounds):
            continue
        if not has_episode and re.search(config.SHORT_DRAMA_EPISODE_RE,
                                        node.text):
            has_episode = True
        if not has_total and re.search(config.SHORT_DRAMA_TOTAL_RE, node.text):
            has_total = True
        if has_episode and has_total:
            return True
    return False


def _episode_number(text: str):
    m = re.search(config.SHORT_DRAMA_EPISODE_RE, text or "")
    return int(m.group(1)) if m else None


def _total_number(text: str):
    m = re.search(config.SHORT_DRAMA_TOTAL_RE, text or "")
    return int(m.group(1)) if m else None


def find_episode(screen: Screen):
    """当前集数 / 总集数；解析不到的部分返回 None。"""
    current = total = None

    caption = None
    for node in screen.nodes:
        if node.rid == config.SHORT_DRAMA_CAPTION_RID:
            caption = node
            break
    if caption is not None:
        current = _episode_number(caption.text)
    if current is None:
        for node in screen.nodes:
            current = _episode_number(node.text)
            if current is not None:
                break

    for node in screen.nodes:
        if node.rid == config.SHORT_DRAMA_TOTAL_RID:
            total = _total_number(node.text)
            if total is not None:
                break
    if total is None:
        for node in screen.nodes:
            total = _total_number(node.text)
            if total is not None:
                break
    return current, total


def _is_system_ui(node) -> bool:
    """状态栏/导航栏等系统 UI 节点（不是快手页面内容）。"""
    return node.rid.startswith(config.SYSTEM_UI_RID_PREFIX)


def find_drama_title(screen: Screen):
    """详情页顶部的短剧标题；没有返回 None。"""
    for node in screen.nodes:
        if node.rid == config.SHORT_DRAMA_DETAIL_TITLE_RID:
            text = node.text.strip()
            if text:
                return text
    return None


def find_hot_countdown(screen: Screen):
    """「看热门短剧得海量金币」左上角 mm:ss 倒计时节点；没有返回 None。

    与 ``ShortDramaRingOverlay`` 的几何位置相同，但文案是 ``04:56``。
    只认屏幕左上角，避开系统时钟和底部视频时长。
    """
    w, h = _screen_size(screen)
    for node in screen.nodes:
        if not node.bounds or _is_system_ui(node):
            continue
        if not re.fullmatch(config.HOT_DRAMA_COUNTDOWN_RE, node.text.strip()):
            continue
        x1, y1, x2, y2 = node.bounds
        # 整个节点都要在左侧：系统时钟 `9:40` 的 x1≈354，若只看
        # x1 < 0.35w 会被误当成倒计时。
        if x2 < w * config.HOT_DRAMA_WIDGET_X_RATIO \
                and y2 < h * config.HOT_DRAMA_WIDGET_Y_RATIO:
            return node
    return None


def parse_hot_countdown(text: str):
    """把 ``04:56`` 解析成剩余秒数；格式不对返回 None。"""
    m = re.fullmatch(config.HOT_DRAMA_COUNTDOWN_RE, (text or "").strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def find_last_episode(screen: Screen):
    """「已是最后一集」提示节点；没有返回 None。"""
    for node in screen.nodes:
        if node.text.strip() == config.HOT_DRAMA_LAST_EPISODE_TEXT:
            return node
    return None


def find_hot_completed(screen: Screen):
    """左上角倒计时变成「已完成」的节点（20 分钟累计完成）；没有返回 None。"""
    w, h = _screen_size(screen)
    for node in screen.nodes:
        if not node.bounds or _is_system_ui(node):
            continue
        if node.text.strip() not in config.HOT_DRAMA_COMPLETED_TEXTS:
            continue
        x1, y1, x2, y2 = node.bounds
        if x2 < w * config.HOT_DRAMA_WIDGET_X_RATIO \
                and y2 < h * config.HOT_DRAMA_WIDGET_Y_RATIO:
            return node
    return None


class ShortDramaModule(BaseModule):
    id = ModuleId.SHORT_DRAMA
    priority = 50

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen.pkg != config.APP_PACKAGE:
            return None

        # 「看热门短剧得海量金币」任务的页面：左上角是 mm:ss 倒计时，
        # 没有「看短剧」文案（那是另一个任务的控件）。20 分钟累计完成后
        # 同一个控件会变成「已完成」。
        if find_hot_countdown(screen) is not None:
            return ModuleMatch(self.id, 72, ["hot_drama_countdown"])
        if find_hot_completed(screen) is not None:
            return ModuleMatch(self.id, 72, ["hot_drama_completed"])

        widget = find_drama_widget(screen)
        if widget is not None:
            return ModuleMatch(self.id, 70,
                               [f"text:{config.SHORT_DRAMA_WIDGET_TEXT}"])

        # 任务已完成：红包控件变成「查看收益」，页面上仍有短剧内容
        earnings = find_earnings_widget(screen)
        if earnings is not None:
            return ModuleMatch(self.id, 70,
                               [f"text:{config.SHORT_DRAMA_EARNINGS_TEXT}"])

        # 没有红包控件（信息流「看全集」进入）时，用详情页标题/集数识别
        title = find_drama_title(screen)
        if title is not None:
            return ModuleMatch(self.id, 68,
                               [f"rid:{config.SHORT_DRAMA_DETAIL_TITLE_RID}"])
        if has_episode_info(screen):
            return ModuleMatch(self.id, 66,
                               ["text:第N集"])

        # 剧集结束/计时上限浮层的兜底
        cta = find_drama_cta(screen)
        if cta is not None:
            return ModuleMatch(self.id, 62,
                               [f"text:{config.SHORT_DRAMA_CTA_HINT}"])
        return None

    def leave_step(self, nav) -> bool:
        """退出短剧页：挽留弹窗（规则守卫 purpose=leave）→ 顶部返回 → 返回键。

        返回时会弹「确定要离开吗」；必须点弹窗里的离开按钮（兼容
        「狠心离开」/「直接退出」/「坚持离开」），否则会一直停在
        短剧频道。弹窗识别与关闭走短剧规则表，退出意图用 ``purpose="leave"``。
        """
        screen = nav.snapshot()
        overlays = getattr(nav, "overlays", None)
        guard = (getattr(overlays, "short_drama_popups", None)
                 if overlays is not None else None)
        if guard is None:
            close_button = (getattr(overlays, "close_button", None)
                            if overlays is not None else None)
            guard = ShortDramaPopupGuard(nav.device,
                                         close_button=close_button)
        cleared = guard.clear(screen=screen, purpose="leave", settle=0.0)
        if not cleared:
            log.warning("短剧页退出弹窗未能关闭，交由导航重试")
            return True
        if guard.last_cleared_count:
            log.info("短剧页退出弹窗已按规则关闭")
            time.sleep(1.5)
            return True

        w, h = _screen_size(screen)
        for node in screen.nodes:
            if not node.clickable or not node.bounds:
                continue
            if "返回" not in node.desc and "返回" not in node.text:
                continue
            x1, y1, x2, y2 = node.bounds
            if x1 < w * 0.25 and y2 < h * 0.30:
                nav.device.click_bounds(node.bounds)
                time.sleep(1.5)
                return True

        nav.device.press_back()
        time.sleep(1.5)
        return True


class ShortDramaView:
    """短剧页操作门面：控件/集数/入口/广告/完成状态。

    入口既可能是「看全集」，也可能是任务进行中出现的「观看完整短剧，
    继续领金币」；两者都通过 ``entry`` / ``enter_entry`` 统一处理。
    进度弧只保留测量能力，任务本身按「第N集」和观看时长推进。
    """

    def __init__(self, device, nav):
        self.device = device
        self.nav = nav
        self.ring = nav.overlays.drama_ring
        # 兼容单测里只提供 drama_ring 的假 overlays
        self.hot_ring = getattr(nav.overlays, "hot_drama_countdown", None)
        overlays = getattr(nav, "overlays", None)
        guard = getattr(overlays, "short_drama_popups", None) if overlays else None
        self._popups = guard if guard is not None else ShortDramaPopupGuard(device)

    # ---------- 弹窗守卫 ----------
    def clear_popups(self, screen: Screen = None, purpose: str = "keep") -> bool:
        """关闭当前页面上的阻断弹窗；返回 False 表示有弹窗但关不掉。

        purpose="keep"（默认）：挽留弹窗留在当前页（点「继续观看」/ 关 X）；
        purpose="leave"：主动退出详情页时让挽留弹窗点「狠心离开」。
        """
        return self._popups.clear(screen=screen, purpose=purpose)

    def popups_cleared(self) -> int:
        """最近一次 ``clear_popups`` 关闭的弹窗个数（调用方据此刷新快照）。"""
        return self._popups.last_cleared_count

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_visible(self, screen: Screen = None) -> bool:
        """短剧频道：左上角「看短剧」领金币控件存在。"""
        return self.ring.visible(screen)

    def has_widget(self, screen: Screen = None) -> bool:
        """当前页是否有「看短剧」领金币控件（只有任务入口才有）。"""
        return self.ring.visible(screen)

    def reward_finished(self, screen: Screen = None) -> bool:
        """红包控件是否已变成「查看收益」——短剧任务完成，应结束。"""
        return find_earnings_widget(screen or self.snapshot()) is not None

    def share_panel(self, screen: Screen = None):
        return find_share_panel(screen or self.snapshot())

    def has_share_panel(self, screen: Screen = None) -> bool:
        return self.share_panel(screen) is not None

    def dismiss_share_panel(self) -> bool:
        """按返回关闭「分享给朋友」浮层；没有浮层返回 False。"""
        if not self.has_share_panel():
            return False
        log.info("出现「%s」浮层，按返回关闭后继续观看",
                 config.SHORT_DRAMA_SHARE_PANEL_TEXT)
        self.device.press_back()
        time.sleep(1.2)
        return True

    def in_detail(self, screen: Screen = None) -> bool:
        """是否在短剧详情页（有标题/集数锚点）。"""
        screen = screen or self.snapshot()
        if find_drama_title(screen) is not None:
            return True
        return has_episode_info(screen)

    def is_drama_page(self, screen: Screen = None) -> bool:
        screen = screen or self.snapshot()
        return self.is_visible(screen) or self.in_detail(screen)

    def is_channel(self, screen: Screen = None) -> bool:
        """短剧频道信息流页：HomeActivity 上出现「看短剧」控件或剧集入口。"""
        screen = screen or self.snapshot()
        if screen.pkg != config.APP_PACKAGE \
                or "HomeActivity" not in screen.activity:
            return False
        return self.is_visible(screen) or self.entry(screen) is not None

    # ---------- 看热门短剧得海量金币 ----------
    def hot_countdown(self, screen: Screen = None):
        """左上角倒计时剩余秒数；不是热门短剧页返回 None。"""
        screen = screen or self.snapshot()
        if self.hot_ring is not None:
            return self.hot_ring.seconds(screen)
        node = find_hot_countdown(screen)
        return parse_hot_countdown(node.text) if node is not None else None

    def is_hot_page(self, screen: Screen = None) -> bool:
        """当前页是否是「看热门短剧」任务页（mm:ss 倒计时或「已完成」）。"""
        screen = screen or self.snapshot()
        if self.hot_ring is not None:
            return self.hot_ring.visible(screen)
        return find_hot_countdown(screen) is not None

    def hot_completed(self, screen: Screen = None) -> bool:
        """20 分钟累计完成：左上角控件变成「已完成」。"""
        return find_hot_completed(screen or self.snapshot()) is not None

    def wait_hot_page(self, timeout: float = None) -> bool:
        timeout = (config.HOT_DRAMA_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_hot_page, timeout, interval=0.5,
                                 desc="等待热门短剧倒计时")

    def last_episode(self, screen: Screen = None) -> bool:
        return find_last_episode(screen or self.snapshot()) is not None

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = config.SHORT_DRAMA_ENTER_TIMEOUT if timeout is None else timeout
        return timing.wait_until(self.is_drama_page, timeout, interval=0.5,
                                 desc="等待短剧页出现")

    def wait_detail(self, timeout: float = None) -> bool:
        timeout = (config.SHORT_DRAMA_FULL_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.in_detail, timeout, interval=0.5,
                                 desc="等待短剧详情页")

    def wait_left_detail(self, timeout: float = None) -> bool:
        timeout = (config.SHORT_DRAMA_NEXT_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(lambda: not self.in_detail(), timeout,
                                 interval=0.5, desc="退出短剧详情页")

    def title(self, screen: Screen = None):
        return find_drama_title(screen or self.snapshot())

    def episode(self, screen: Screen = None):
        """(当前集数, 总集数)；解析不到的部分为 None。"""
        return find_episode(screen or self.snapshot())

    def is_ad(self, screen: Screen = None) -> bool:
        """当前页是否正在播放广告。"""
        return find_inline_ad(screen or self.snapshot())

    def earnings_label(self, screen: Screen = None) -> str:
        """左上角红包控件完成后的实际文案（查看收益/查收益）。"""
        node = find_earnings_widget(screen or self.snapshot())
        return node.text.strip() if node is not None else config.SHORT_DRAMA_EARNINGS_TEXT

    def entry(self, screen: Screen = None):
        """信息流左下角的剧集入口节点：「看全集」或「…完整短剧…」按钮。

        运行时入口文案会从「看全集」变成「观看完整短剧，继续领金币」
        （旧版「查看完整短剧继续计时」），两者点击后都进入剧集，统一处理。
        """
        screen = screen or self.snapshot()
        node = find_full_series(screen)
        if node is not None:
            return node
        return find_drama_cta(screen)

    def has_entry(self, screen: Screen = None) -> bool:
        return self.entry(screen) is not None

    def has_continue_hint(self, screen: Screen = None) -> bool:
        """底部是否出现「上滑继续观看短剧」提示。"""
        return find_continue_hint(screen or self.snapshot()) is not None

    @staticmethod
    def entry_label(node) -> str:
        """入口按钮的实际文案，用于日志。"""
        label = (node.text or node.desc or "").strip()
        return label or config.SHORT_DRAMA_CTA_HINT

    @staticmethod
    def entry_kind(node) -> str:
        """入口类型：``full_series``（看全集）/ ``cta``（完整短剧）。"""
        return entry_kind(node)

    # ---------- 进度 ----------
    def bounds(self, screen: Screen = None):
        return self.ring.bounds(screen)

    def progress(self, bounds=None, screen: Screen = None):
        """当前剧集进度弧角度（0~360°）；控件不可见/截图不可用返回 None。"""
        try:
            return self.ring.measure(bounds, screen)
        except Exception as e:
            log.debug("读取短剧进度弧失败（忽略）: %s", e)
            return None

    # ---------- 动作 ----------
    def enter_entry(self, screen: Screen = None) -> bool:
        """点击「看全集」或「…完整短剧…」入口进入剧集详情页。"""
        node = self.entry(screen)
        if node is None:
            # 信息流切换的瞬间旧快照可能没有按钮，重抓一次
            time.sleep(0.5)
            node = self.entry()
        if node is None:
            return False
        log.info("点击「%s」（%s）@ %s", self.entry_label(node),
                 self.entry_kind(node), node.bounds)
        self.device.click_bounds(node.bounds)
        time.sleep(1.5)
        return self.wait_detail()

    def tap_center(self) -> None:
        """点视频中间：暂停/继续播放的兜底动作。"""
        w, h = self.device.window_size()
        self.device.tap(w // 2, h // 2)
        time.sleep(0.5)
