# -*- coding: utf-8 -*-
"""走路赚金币：H5 活动页识别与领取按钮解析。

入口
    任务中心「日常任务」行「走路赚金币」→ 右侧「去走路」，点击后在
    ``KwaiYodaWebViewActivity`` 打开 H5 活动页（与打卡/饭补同 Activity，
    靠「今日步数」文案区分）。

页面结构（1080×2340 真机实测）
    - 顶部显示「今日步数」与 1 步 / 1 千步 / 3 千步 / 1 万步里程碑奖励；
    - 达到里程碑后主按钮为 ``android.widget.Button``「领取X金币」（一次领取
      所有已达标的奖励），点击后直接到账（无广告弹窗），按钮变为
      「再走N步领X金币」，页面出现「已领取X金币」；
    - 未达到下一里程碑时按钮文案以「再走」开头，不是可领取状态；
    - 页面下方「连续打卡7天领大奖已打卡N天」为连续签到展示，不在本任务
      单独点击。

注意
    任务中心入口按钮始终是「去走路」（领取后描述变为「已领取X金币」），
    所以不能靠入口判断今天是否已领完；进入页面后按是否有「领取」按钮决定。
"""
from __future__ import annotations

import logging

from .. import spec as config
from .... import timing
from ....screen import Screen
from ....modules.base import BaseModule, ModuleMatch
from .ids import ModuleId

log = logging.getLogger(__name__)


def is_walk_page(screen: Screen) -> bool:
    """是否是「走路赚金币」H5 活动页。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    return screen.contains_text(*config.WALK_PAGE_HINTS)


def node_label(node) -> str:
    return ((node.text or "") + " " + (node.desc or "")).strip()


def _is_claimable(node) -> bool:
    if not node or not node.clickable or not node.bounds:
        return False
    text = node_label(node).strip()
    if not text:
        return False
    if any(hint in text for hint in config.WALK_NOT_CLAIMABLE_HINTS):
        return False
    if node.cls == config.WALK_BUTTON_CLASS:
        return text.startswith(config.WALK_CLAIM_PREFIXES)
    # 非 Button 的兜底：仅接受「领取...金币」这类明确文案
    return (text.startswith(config.WALK_CLAIM_PREFIXES)
            and "金币" in text)


def find_claim_actions(screen: Screen):
    """当前页所有可点击的「领取」按钮，按从上到下排序并去重。"""
    result = []
    seen = set()
    for node in getattr(screen, "nodes", ()) or ():
        if not _is_claimable(node):
            continue
        key = (node.bounds, node_label(node))
        if key in seen:
            continue
        seen.add(key)
        result.append(node)
    result.sort(key=lambda n: (n.bounds[1], n.bounds[0]))
    return result


class WalkModule(BaseModule):
    id = ModuleId.WALK
    priority = 65

    def detect(self, screen: Screen) -> ModuleMatch | None:
        if not is_walk_page(screen):
            return None
        signals = [f"text:{config.WALK_PAGE_HINTS[0]}"]
        if find_claim_actions(screen):
            signals.append("walk_claimable")
        return ModuleMatch(self.id, 67, signals)

    def leave_step(self, nav) -> bool:
        """退出走路赚金币 H5：返回一次即回到任务中心。"""
        log.info("从走路赚金币活动页返回任务中心")
        nav.device.press_back()
        timing.pause(1.0, 1.5)
        return True


class WalkView:
    """走路赚金币活动页操作门面。"""

    def __init__(self, device, nav=None):
        self.device = device
        self.nav = nav

    def snapshot(self) -> Screen:
        return Screen.capture(self.device)

    # ---------- 识别 ----------
    def is_visible(self, screen: Screen = None) -> bool:
        return is_walk_page(screen or self.snapshot())

    def wait_visible(self, timeout: float = None) -> bool:
        timeout = (config.WALK_ENTER_TIMEOUT
                   if timeout is None else timeout)
        return timing.wait_until(self.is_visible, timeout, interval=0.5,
                                 desc="等待走路赚金币活动页")

    # ---------- 领取 ----------
    def claim_actions(self, screen: Screen = None):
        return find_claim_actions(screen or self.snapshot())

    def wait_claim_done(self, claimed_text: str, timeout: float = None) -> bool:
        """等待刚才点击的「领取X金币」按钮变为不可领取状态。"""
        timeout = (config.WALK_ACTION_TIMEOUT
                   if timeout is None else timeout)

        def done():
            screen = self.snapshot()
            if not self.is_visible(screen):
                return False
            return not any(node_label(node) == claimed_text
                           for node in self.claim_actions(screen))

        return timing.wait_until(done, timeout, interval=0.5,
                                 desc=f"等待走路奖励「{claimed_text}」领取完成")


WALK_FUTURE_HINTS = ("再走", "未达到", "不可领取")


def remaining_milestone_texts(screen: Screen) -> list[str]:
    """页面里仍提示「再走N步领X金币」等未达标文案的节点文本。"""
    texts = []
    for node in getattr(screen, "nodes", ()) or ():
        text = node_label(node)
        if text and any(hint in text for hint in WALK_FUTURE_HINTS):
            texts.append(text)
    return texts


def all_milestones_claimed(screen: Screen) -> bool:
    """无「领取」按钮且没有未达标里程碑提示 = 今日里程碑全部领完。"""
    if find_claim_actions(screen):
        return False
    return not remaining_milestone_texts(screen)
