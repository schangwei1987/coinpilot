# -*- coding: utf-8 -*-
"""河马剧场广告 / 看视频页。

信息流里会插入穿山甲等广告：这类页面没有金币控件，而且上滑/点击很容易
被广告当成「查看详情」，直接跳到抖音极速版、浏览器等其它应用。于是把
广告识别成独立模块，``leave_step`` 只等待——不滑、不点、不按返回。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from ..rids import has_rid
from ....screen import Bounds, Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def _has_ring(screen: Screen) -> bool:
    return (has_rid(screen, config.WELFARE_RING_RID)
            or has_rid(screen, config.WELFARE_BKG_RID))


def _visible_nodes(screen: Screen):
    for node in (getattr(screen, "nodes", ()) or ()):
        if node.bounds and node.area > 0:
            yield node


def _node_label(node) -> str:
    return ((node.text or "") or (node.desc or "")).strip()


def is_ad_activity(activity: str) -> bool:
    """Activity 名是否命中已知广告 SDK 特征。"""
    activity = (activity or "").lower()
    return any(hint in activity for hint in config.AD_ACTIVITY_HINTS)


def find_skip_action(screen: Screen,
                     window_size: tuple[int, int] | None = None):
    """广告页顶部的「跳过」控件：返回 ``(label, bounds)`` 或 ``None``。

    真机实测「跳过」节点 ``clickable=false``（WebView/自定义视图里），
    所以不按 clickable 过滤；只取顶部区域、短文案的节点，点其 bounds 中心。
    """
    if screen is None:
        return None
    if window_size is not None:
        _, height = window_size
    else:
        height = max((n.bounds[3] for n in _visible_nodes(screen)), default=0)
    if height <= 0:
        return None
    candidates = []
    for node in _visible_nodes(screen):
        label = _node_label(node)
        if not label or "跳过" not in label or len(label) > 24:
            continue
        x1, y1, x2, y2 = node.bounds
        if y1 > height * config.AD_SKIP_MAX_Y_RATIO:
            continue
        if label == "跳过":
            rank = 0
        elif label.endswith("跳过"):
            rank = 1
        else:
            rank = 2
        candidates.append((rank, y1, -x2, label, node.bounds))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:3])
    _, _, _, label, bounds = candidates[0]
    return label, bounds


def find_abandon_confirm_action(screen: Screen):
    """广告挽留/放弃领奖弹窗的确认按钮：返回 ``(label, bounds)`` 或 ``None``。

    只认明确提示过的挽留弹窗，避免把广告正文里的「是」误当成确认按钮。
    绝不返回「继续试玩 / 继续浏览 / 继续观看 / 领取」等按钮。
    """
    if screen is None:
        return None
    nodes = list(_visible_nodes(screen))
    labels = [_node_label(node) for node in nodes]
    prompt = any(
        any(hint in label for hint in config.AD_ABANDON_PROMPT_HINTS)
        for label in labels)
    if not prompt:
        return None

    def find_exact(text, clickable_only=True):
        for node in nodes:
            if clickable_only and not node.clickable:
                continue
            if _node_label(node) == text:
                return node.bounds
        return None

    for text in config.AD_ABANDON_CONFIRM_LABELS:
        bounds = find_exact(text, clickable_only=True)
        if bounds is not None:
            return text, bounds
    if any(config.AD_ABANDON_YES_PROMPT in label for label in labels):
        for text in config.AD_ABANDON_YES_LABELS:
            bounds = find_exact(text, clickable_only=True)
            if bounds is not None:
                return text, bounds
    for text in config.AD_ABANDON_CONFIRM_LABELS:
        bounds = find_exact(text, clickable_only=False)
        if bounds is not None:
            return text, bounds
    return None


def find_direct_abandon_action(screen: Screen):
    """广告浮层上的直接放弃按钮（无挽留弹窗）：返回 ``(label, bounds)``。

    2026-12-30 实测 Maplehaze 互动激励视频（``MHRewardVideoNewActivity``）
    「恭喜获得限时福利 / 点击宝箱 解锁福利」浮层：没有「跳过」，右上角 X
    是自绘图标不在无障碍树里，返回键也无效；只有底部可点 TextView
    ``com.dz.hmjc:id/mh_reward_give_up`` 文案「放弃福利」。点它只关闭福利
    浮层，激励视频倒计时继续、奖励照常发放。
    """
    if screen is None:
        return None
    nodes = list(_visible_nodes(screen))
    for text in config.AD_DIRECT_ABANDON_LABELS:
        for clickable_only in (True, False):
            for node in nodes:
                if clickable_only and not node.clickable:
                    continue
                if _node_label(node) == text:
                    return text, node.bounds
    return None


def is_ad_landing_screen(screen: Screen) -> bool:
    """是否广告落地页/摇一摇 offer 页（没有可用的关闭控件）。

    2027-01-02 深夜 0.201 实测 smartdigimkt 激励视频
    （``com.smartdigimkt.sdk.basead.ui.ATPortraitActivity``）：点顶部角落
    「X」/静音后进入 ``sdm_myoffer_*`` 摇一摇 offer 页（「摇动或点击后跳转
    三方应用/详情页」+「点击查看详情」），无障碍树里没有任何关闭/跳过控件，
    点任何位置都会跳落地页、返回键无效。命中后关闭循环不应再盲点角落。
    """
    if screen is None:
        return False
    for node in _visible_nodes(screen):
        rid = (node.rid or "").lower()
        if any(hint in rid for hint in config.AD_LANDING_RID_HINTS):
            return True
        label = _node_label(node)
        if label and any(hint in label
                         for hint in config.AD_LANDING_TEXT_HINTS):
            return True
    return False


_COUNTDOWN_RE = re.compile(r"(\d+)\s*[Ss秒]?\s*后可领取奖励")


def find_ad_countdown_seconds(screen: Screen) -> int | None:
    """激励视频顶部「NS后可领取奖励」倒计时剩余秒数；没有返回 None。

    2027-01-02 实测 Maplehaze 激励视频（``MHRewardVideoNewActivity``）：
    倒计时结束前点右上角 X 会打开落地页/跳出应用，返回键也无效，必须等
    倒计时结束再关闭。节点 rid 为 ``sdk_reward_countdown``。
    """
    if screen is None:
        return None
    for node in _visible_nodes(screen):
        label = _node_label(node)
        rid = (node.rid or "").lower()
        if "countdown" not in rid and "后可领取奖励" not in label:
            continue
        m = _COUNTDOWN_RE.search(label) or re.search(r"(\d+)", label)
        if m:
            try:
                return int(m.group(1))
            except (TypeError, ValueError):
                continue
    return None


def is_endcard_screen(screen: Screen) -> bool:
    """是否广告结束卡（Sigmob ``Endcard112`` WebView / ``endcard_btn``）。"""
    if screen is None:
        return False
    for node in _visible_nodes(screen):
        rid = (node.rid or "").lower()
        if any(hint in rid for hint in config.AD_ENDCARD_RID_HINTS):
            return True
        label = _node_label(node).lower()
        if label and any(label.startswith(hint)
                         for hint in config.AD_ENDCARD_TEXT_HINTS):
            return True
    return False


def find_endcard_close_action(screen: Screen,
                              window_size: tuple[int, int] | None = None):
    """结束卡右上角关闭 X 的兜底点击区域：返回 ``(label, bounds)`` 或 None。

    2027-01-02 0.202 实测 Sigmob 结束卡：关闭 X 画在 WebView 画布上，不在
    无障碍树里（树里只有「反馈」按钮），OCR 也认不出 X；按顶部右上角固定
    位置点击（``AD_CORNER_CLOSE_POINTS[0]``，与实测 X 圆心重合）。
    """
    if screen is None or not is_endcard_screen(screen):
        return None
    if window_size is not None:
        width, height = window_size
    else:
        nodes = list(_visible_nodes(screen))
        if not nodes:
            return None
        width = max(n.bounds[2] for n in nodes)
        height = max(n.bounds[3] for n in nodes)
    if width <= 0 or height <= 0:
        return None
    rx, ry = config.AD_CORNER_CLOSE_POINTS[0]
    cx, cy = int(width * rx), int(height * ry)
    hw = max(8, int(width * 0.03))
    hh = max(8, int(height * 0.02))
    return "关闭X(结束卡)", (max(0, cx - hw), max(0, cy - hh),
                            min(width, cx + hw), min(height, cy + hh))


def find_resume_action(screen: Screen, activity: str | None = None):
    """插屏广告的退出按钮「继续播放视频内容」：返回 ``(label, bounds)`` 或 None。

    2027-01-01 0.201 实测 Octopus 插屏（``com.octopus.ad.internal.activity.
    StopoverDialogActivity``）：「点击去逛 即刻提前领取」+「立即前往」是陷阱
    （会跳落地页），底部可点 TextView ``com.dz.hmjc:id/tv_continue`` 文案
    「继续播放视频内容」才是关闭插屏回到内容页的按钮；该页返回键无效、
    角落也没有 X。只在 Octopus 插屏 Activity 下生效，避免误点激励视频挽留
    弹窗里的「继续观看」（那是继续看广告，不是退出）。
    """
    if screen is None:
        return None
    act = (activity if activity is not None
           else getattr(screen, "activity", "") or "").lower()
    if not any(hint in act for hint in config.AD_RESUME_ACTIVITY_HINTS):
        return None
    nodes = list(_visible_nodes(screen))
    if not nodes:
        return None
    for text in config.AD_RESUME_LABELS:
        for clickable_only in (True, False):
            for node in nodes:
                if clickable_only and not node.clickable:
                    continue
                if _node_label(node) == text:
                    return text, node.bounds
    for rid in config.AD_RESUME_RIDS:
        for node in nodes:
            if (node.rid or "") != rid:
                continue
            return _node_label(node) or "继续播放视频内容", node.bounds
    return None


def find_labeled_close_action(screen: Screen):
    """广告页的「关闭广告 / 关闭」文案控件（兜底，优先级低于「跳过」）。

    兼容带前缀的关闭按钮：2026-12-30 0.202 实测 BeiZi 激励视频
    （``BeiZiNewRewardVideoActivity``）结束卡顶部可点 TextView
    「已经获得奖励 ｜ 关闭」（``beizi_reward_video_ad_end_car_close_tv``），
    文案不是精确「关闭」；该页返回键完全无效，不识别就只能空按返回。

    精确文案（「关闭广告 / 关闭」）不要求节点 ``clickable``：2026-12-31
    0.201 实测 UBiX 激励视频（``com.ubix.ssp.open.comm.UBiXVideoActivity``）
    结束卡「恭喜获得奖励 … / 关闭广告」的 TextView 无障碍树里
    ``clickable=false``，点 bounds 中心有效；只认 clickable 节点会漏掉，
    落到角落 X（误点左上角静音图标）后空按返回。可点节点仍然优先。
    """
    if screen is None:
        return None
    nodes = list(_visible_nodes(screen))
    for clickable_only in (True, False):
        for text in config.AD_CLOSE_LABELS:
            for node in nodes:
                if clickable_only and not node.clickable:
                    continue
                label = _node_label(node)
                if label == text:
                    return label, node.bounds
    for node in nodes:
        if not node.clickable:
            continue
        label = _node_label(node)
        rid = (node.rid or "").lower()
        if not label or len(label) > 20 or "关闭" not in label:
            continue
        if (any(hint in rid for hint in config.AD_CLOSE_RID_HINTS)
                or (label.endswith(("关闭", "关闭广告"))
                    and any(word in label for word in ("奖励", "获得")))):
            return label, node.bounds
    return None


def find_ad_close_candidates(screen: Screen,
                             window_size: tuple[int, int] | None = None):
    """广告页顶部角落的关闭 X 候选（``[(label, bounds), ...]``）。

    兼容：
    - AdBid 激励视频：右上角匿名关闭图标（点后弹「温馨提示」→「坚持退出」）；
    - 穿山甲全屏直播广告：左上角匿名 X（``clickable=false``，点 bounds 有效），
      右上角是静音图标（先点静音不关闭，下一次尝试会换左上角 X）。
    """
    if screen is None:
        return []
    nodes = list(_visible_nodes(screen))
    if not nodes:
        return []
    if window_size is not None:
        width, height = window_size
    else:
        width = max(n.bounds[2] for n in nodes)
        height = max(n.bounds[3] for n in nodes)
    if width <= 0 or height <= 0:
        return []
    candidates = []
    for node in nodes:
        label = _node_label(node)
        rid = (node.rid or "").lower()
        cls = node.cls or ""
        x1, y1, x2, y2 = node.bounds
        if y2 > height * 0.15:
            continue
        if label:
            if not any(key in label.lower()
                       for key in ("关闭", "close", "×", "x")):
                continue
            rank = 0 if node.clickable else 1
        else:
            if "Image" not in cls and "close" not in rid:
                continue
            if not (24 <= x2 - x1 <= 160 and 24 <= y2 - y1 <= 160):
                continue
            if "close" in rid:
                rank = 0
            elif node.clickable:
                rank = 1
            else:
                rank = 2
        if x1 >= width * 0.72:
            side = 0          # 右上角优先
        elif x2 <= width * 0.28:
            side = 1          # 左上角兜底
        else:
            continue
        candidates.append((rank, side, y1, -x2, node.bounds))
    candidates.sort(key=lambda item: item[:4])
    result = []
    seen = set()
    for item in candidates:
        bounds = item[4]
        if bounds in seen:
            continue
        seen.add(bounds)
        result.append(("关闭X", bounds))
    return result


def find_ad_close_x(screen: Screen,
                    window_size: tuple[int, int] | None = None):
    """广告页顶部角落的首选关闭 X（见 ``find_ad_close_candidates``）。"""
    candidates = find_ad_close_candidates(screen, window_size)
    return candidates[0] if candidates else None


def ad_rid_signal(screen: Screen) -> str | None:
    """无金币控件时命中的广告容器/控件 resource-id。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return None
    if not hasattr(screen, "nodes"):
        return None
    for rid in config.AD_CONTAINER_RIDS:
        if has_rid(screen, rid):
            return rid
    return None


def ad_text_signal(screen: Screen) -> str | None:
    """无金币控件时命中的广告文案。"""
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return None
    if not hasattr(screen, "contains_text"):
        return None
    for hint in config.AD_TEXT_HINTS:
        if hint and screen.contains_text(hint):
            return hint
    return None


def _is_welfare_page(screen: Screen) -> bool:
    """福利中心及其 H5 页面：任务列表里嵌有带「广告」标签的任务行，
    不能按全屏广告页识别（否则会把福利中心当广告页按返回退出）。
    3.17+ 福利中心内嵌在 MainActivity 里，需要结合页面文案判断。"""
    from .welfare import in_welfare_screen
    return in_welfare_screen(screen)


def looks_like_ad_screen(screen: Screen) -> bool:
    """疑似广告页：金币控件不存在，且出现广告容器或文案。

    用于任务在上滑前做最后一道保护：即使页面识别被误判成看剧页，
    只要命中广告信号就绝不在该页面上滑。
    """
    if screen is None or screen.pkg != config.APP_PACKAGE:
        return False
    if not hasattr(screen, "nodes"):
        return False
    if _is_welfare_page(screen):
        return False
    if _has_ring(screen):
        return False
    return bool(ad_rid_signal(screen) or ad_text_signal(screen))


class AdModule(BaseModule):
    id = ModuleId.AD
    priority = 90

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if screen is None or screen.pkg != config.APP_PACKAGE:
            return None

        # 启动页交给 OtherModule 等待，避免返回键退出 App。
        if config.SPLASH_ACTIVITY_HINT in (screen.activity or ""):
            return None
        # 福利中心 / H5 页面由 WelfareModule / OtherModule 处理；页面里的
        # 任务行自带「广告」标签与 tv_sky_text，不能误判成全屏广告。
        if _is_welfare_page(screen):
            return None

        activity = (screen.activity or "").lower()
        if any(h in activity for h in config.AD_ACTIVITY_HINTS):
            return ModuleMatch(self.id, 90,
                               [f"activity:{screen.activity}"])

        # 信息流广告通常仍在 MainActivity/播放页：金币控件消失 + 广告容器/
        # 文案。控件还在时绝不当成广告，避免把正常剧集误判。
        if self._has_ring(screen):
            return None
        rid = ad_rid_signal(screen)
        if rid is not None:
            return ModuleMatch(self.id, 86, [f"rid:{rid}"])
        hint = ad_text_signal(screen)
        if hint is not None:
            return ModuleMatch(self.id, 85, [f"text:{hint}"])
        return None

    @staticmethod
    def _has_ring(screen: Screen) -> bool:
        return _has_ring(screen)

    def leave_step(self, nav) -> bool:
        """广告页按返回关闭。

        整屏广告会把上滑当成「打开详情」（实测 75%/60% 起滑都会打开
        闲鱼/BeiZi 落地页），返回键才可靠：落地页 → 插屏广告 → 信息流。
        如果返回退出了 App，``_navigate`` 下一轮会检测到非前台并重新拉起。
        """
        nav.device.press_back()
        time.sleep(1.0)
        return True
