# -*- coding: utf-8 -*-
"""到饭点领饭补：H5 活动页识别与可点击时段解析。

入口
    任务中心「日常任务」行「到饭点领饭补」→ 右侧「去补签」（有可补签时段
    时）/「去查看」，点击后在 ``KwaiYodaWebViewActivity`` 打开 H5 活动页
    （与「连续打卡白拿新款手机」同 Activity，靠页面文案区分）。

页面结构（1080×2340 真机实测）
    四个时段卡横排：早饭、午饭、晚饭、夜宵。
    - 可补签：``android.widget.Button``，文案「<时段>待补签」；
    - 已处理：普通 TextView，文案「已补签」/「已领」；
    - 未到时段：普通 TextView 只显示时段名，底部主按钮是**可点击的倒计时**
      「mm:ss后领<时段>补贴」——不能提前签，必须排除；
    - 当前时段到点后主按钮变为可领取文案（实测「领取饭补48金币」，
      不含时段名；旧文案如「领夜宵补贴」），按可点击且含「领」、含时段名
      或「补贴/饭补」且不含倒计时/「后」字识别；
    - 底部固定的「看广告 / 看视频」入口不是 ``Button`` 且文案不含「补贴」，
      不会误点。

点击任一可领取/待补签按钮都会进入奖励视频页（``AwardVideoPlayActivity``），
看完广告返回 H5 后该时段变为「已补签」/「已领」。
"""
from __future__ import annotations

import logging
import re

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def is_meal_page(screen: Screen) -> bool:
    """是否是「到饭点领饭补」H5 活动页。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    if screen.contains_text("待补签", "已补签"):
        return True
    return (config.MEAL_ACTIVITY_HINT in screen.activity
            and screen.contains_text(*config.MEAL_PAGE_HINTS))


def slot_key(text: str) -> str:
    """从按钮/文案里取时段 key（早饭/午饭/晚饭/夜宵）。"""
    text = (text or "").strip()
    for keyword in config.MEAL_SLOT_KEYWORDS:
        if keyword in text:
            return keyword
    return text


def _is_done_text(text: str) -> bool:
    return any(hint in text for hint in config.MEAL_DONE_HINTS)


def _is_actionable(node) -> bool:
    """节点是不是可点击的「领/补签」按钮（含未到点的倒计时按钮需排除）。"""
    if not node or not node.clickable or not node.bounds:
        return False
    text = (node.text or node.desc or "").strip()
    if not text or _is_done_text(text):
        return False

    has_slot = any(k in text for k in config.MEAL_SLOT_KEYWORDS)

    if node.cls == config.MEAL_BUTTON_CLASS:
        if not (has_slot or any(h in text for h in config.MEAL_PENDING_HINTS)):
            return False
        return (any(h in text for h in config.MEAL_PENDING_HINTS)
                or "补签" in text or "领" in text)

    # 底部主按钮（非 Button）：只有含「领」且含时段名或补贴/饭补文案的才考虑。
    # 到点实测文案「领取饭补48金币」不含时段名，必须靠「饭补」识别；
    # 倒计时文案「mm:ss后领夜宵补贴」必须排除（不能早签）；
    # 顶部标题「领夜宵补贴啦!」不可点击，已被 clickable 过滤。
    if "领" not in text:
        return False
    if not (has_slot or any(h in text for h in config.MEAL_CLAIM_HINTS)):
        return False
    if (config.MEAL_COUNTDOWN_HINT in text
            or re.search(config.MEAL_COUNTDOWN_RE, text)):
        return False
    return True


def find_slot_actions(screen: Screen):
    """当前页所有可点击的饭补时段按钮，按从上到下、从左到右排序。"""
    actions = [node for node in screen.nodes if _is_actionable(node)]
    actions.sort(key=lambda n: (n.bounds[1], n.bounds[0]))
    return actions


def is_reward_popup(screen: Screen) -> bool:
    """领取成功后的「恭喜获得早饭补贴」浮层。

    实测（2026-12-28）：点「领取饭补48金币」后不一定进广告页，而是直接盖
    这层浮层，里面除「看广告最多再得…金币」加码入口外，唯一的关闭控件是
    底部无文案、水平居中的圆形 X。不关掉它，下层「领取饭补48金币」按钮
    仍在无障碍树里，会被当成未完成反复点击。识别规则见
    ``overlays/page_popups.py`` 的 ``MEAL_REWARD_POPUP_RULES``。
    """
    from ..overlays.page_popups import (
        MEAL_POPUP_SCOPE, MEAL_REWARD_POPUP_RULES)
    return MEAL_REWARD_POPUP_RULES[0].matches_xml(screen,
                                                   scope=MEAL_POPUP_SCOPE)


def find_reward_popup_close(screen: Screen):
    """浮层关闭 X 的节点；找不到返回 None。

    「看广告最多再得…金币」也是空文案的可点击容器（宽而扁），按近正方形、
    尺寸小、屏幕水平居中三条筛掉；顶部返回、右侧关闭等非居中控件也会排除。
    """
    width = max((n.bounds[2] for n in screen.nodes if n.bounds), default=0)
    best = None
    for node in screen.nodes:
        if not node.clickable or not node.bounds:
            continue
        if (node.text or "").strip() or (node.desc or "").strip():
            continue
        x1, y1, x2, y2 = node.bounds
        w, h = x2 - x1, y2 - y1
        if w <= 0 or h <= 0 or w > 240 or h > 240:
            continue
        if abs(w - h) > max(w, h) * 0.25:
            continue
        if width and abs((x1 + x2) / 2 - width / 2) > width * 0.12:
            continue
        if best is None or node.area < best.area:
            best = node
    return best


class MealModule(BaseModule):
    id = ModuleId.MEAL
    priority = 64

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_meal_page(screen):
            return None
        signals = []
        if screen.contains_text("待补签"):
            signals.append("text:待补签")
        elif screen.contains_text("补贴"):
            signals.append("text:补贴")
        else:
            signals.append("text:饭补")
        if find_slot_actions(screen):
            signals.append("meal_pending")
        return ModuleMatch(self.id, 66, signals)

    def leave_step(self, nav) -> bool:
        """退出饭补 H5：返回一次即回到任务中心。"""
        log.info("从饭补活动页返回任务中心")
        nav.device.press_back()
        timing.pause(1.0, 1.5)
        return True


class MealView:
    """饭补活动页操作门面：识别、待处理时段列表、点击、返回等待。"""

    def __init__(self, device, nav=None):
        self.device = device
        self.nav = nav

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_visible(self, screen: Screen = None) -> bool:
        return is_meal_page(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = (config.MEAL_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_visible, timeout, interval=0.5,
                                 desc="等待饭补活动页")

    # ---------- 时段 ----------
    def slot_actions(self, screen: Screen = None):
        return find_slot_actions(screen or self.snapshot())

    def is_pending(self, screen: Screen, key: str) -> bool:
        """指定时段（早饭/午饭/晚饭/夜宵）是否仍有可点击按钮。"""
        return any(slot_key(_node_text(node)) == key
                   for node in self.slot_actions(screen))

    def wait_slot_done(self, key: str, timeout: float = None) -> bool:
        timeout = (config.MEAL_SLOT_UPDATE_TIMEOUT
                   if timeout is None else timeout)

        def done():
            screen = self.snapshot()
            return self.is_visible(screen) and not self.is_pending(screen, key)

        return timing.wait_until(done, timeout, interval=0.5,
                                 desc=f"等待饭补「{key}」变为已补签")


def _node_text(node) -> str:
    return ((node.text or "") + " " + (node.desc or "")).strip()


# 四个时段的规范名与页面别名（页面可能用早/午/晚/夜宵/宵夜）。
MEAL_SLOT_GROUPS = (
    ("早饭", ("早饭", "早餐")),
    ("午饭", ("午饭", "午餐")),
    ("晚饭", ("晚饭", "晚餐")),
    ("夜宵", ("夜宵", "宵夜")),
)


def _node_text(node) -> str:
    return ((node.text or "") + " " + (node.desc or "")).strip()


_MEAL_TIME_RANGE_RE = re.compile(
    r"^\s*\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}\s*$")
_MEAL_CARD_TOP_MARGIN = 200
_MEAL_CARD_BOTTOM_MARGIN = 30
_MEAL_STATE_PRIORITY = {"done": 3, "pending": 2, "upcoming": 1, "missing": 0}


def _merge_state(old: str | None, new: str | None) -> str | None:
    if new is None:
        return old
    if old is None:
        return new
    if _MEAL_STATE_PRIORITY.get(new, 0) > _MEAL_STATE_PRIORITY.get(old, 0):
        return new
    return old


def _node_state(node) -> str | None:
    """单个节点体现的时段状态；无状态文案返回 None。"""
    text = _node_text(node)
    if not text or _MEAL_TIME_RANGE_RE.match(text):
        return None
    if _is_done_text(text):
        return "done"
    if (any(h in text for h in config.MEAL_PENDING_HINTS)
            or _is_actionable(node)):
        return "pending"
    if (config.MEAL_COUNTDOWN_HINT in text
            or re.search(config.MEAL_COUNTDOWN_RE, text)):
        return "upcoming"
    return None


def _states_by_columns(nodes) -> dict[str, str] | None:
    """按四张时段卡的列位置归属状态。

    实测（2026-12-29）：午饭补签后卡片文案只渲染成「已补签」，不带「午饭·」
    前缀（早饭/晚饭/夜宵都是「早饭·已领」），靠文案里的时段名永远匹配不到
    午饭。四张卡固定横排（早饭/午饭/晚饭/夜宵），每张卡都有 HH:MM-HH:MM
    的时间段文案，用它们作列锚点，把同列卡片内的节点归到对应时段。
    """
    anchors = []
    for node in nodes:
        bounds = getattr(node, "bounds", None)
        if not bounds or len(bounds) != 4:
            continue
        if _MEAL_TIME_RANGE_RE.match(_node_text(node)):
            anchors.append(tuple(bounds))
    if len(anchors) != len(MEAL_SLOT_GROUPS):
        return None
    anchors.sort(key=lambda b: (b[0] + b[2]) / 2)
    states = {}
    for (canonical, _aliases), (ax1, ay1, ax2, ay2) in zip(
            MEAL_SLOT_GROUPS, anchors):
        top = ay1 - _MEAL_CARD_TOP_MARGIN
        bottom = ay2 + _MEAL_CARD_BOTTOM_MARGIN
        status = None
        for node in nodes:
            bounds = getattr(node, "bounds", None)
            if not bounds or len(bounds) != 4:
                continue
            cx = (bounds[0] + bounds[2]) / 2
            cy = (bounds[1] + bounds[3]) / 2
            if not (ax1 <= cx <= ax2 and top <= cy <= bottom):
                continue
            status = _merge_state(status, _node_state(node))
        states[canonical] = status or "missing"
    return states


def slot_states(screen: Screen) -> dict[str, str]:
    """解析四个时段各自状态：done / pending / upcoming / missing。

    仅用于判断「四时段是否全部已领取」，不做点击决策。
    """
    states = {}
    nodes = list(getattr(screen, "nodes", ()) or ())
    for canonical, aliases in MEAL_SLOT_GROUPS:
        status = "missing"
        for node in nodes:
            text = _node_text(node)
            if not text or not any(a in text for a in aliases):
                continue
            state = _node_state(node)
            if state is None and not _MEAL_TIME_RANGE_RE.match(text):
                state = "upcoming"
            status = _merge_state(status, state)
        states[canonical] = status
    by_columns = _states_by_columns(nodes)
    if by_columns:
        for canonical, state in by_columns.items():
            if states.get(canonical, "missing") == "missing":
                states[canonical] = state
            else:
                states[canonical] = _merge_state(states[canonical], state)
    return states


def all_slots_claimed(screen: Screen) -> bool:
    """早饭/午饭/晚饭/夜宵四个时段是否全部已领/已补签。"""
    return all(state == "done" for state in slot_states(screen).values())
