# -*- coding: utf-8 -*-
"""组合任务：到饭点领饭补。

流程
    任务中心「日常任务」行「到饭点领饭补」→ 右侧「去补签」进入 H5 活动页
    （``KwaiYodaWebViewActivity``）。页面有四个时段入口（早饭/午饭/晚饭/
    夜宵），分四个时段开放：

    - 已经错过的时段未领：显示「<时段>待补签」，可以补签；
    - 未到时间的时段：只显示时段名，底部主按钮是可点击倒计时
      「mm:ss后领<时段>补贴」，**不能早签**，本任务不点；
    - 到点的当前时段：主按钮变为可领取文案，可以直接领取；
    - 已处理时段：显示「已补签」/「已领」。

    无论何时进入，都从上到下依次点击当前可点击的时段按钮，直到没有可继续
    的按钮。每次点击「待补签」/领取按钮都会打开奖励视频页
    （``AwardVideoPlayActivity``），用 ``AdSession`` 看广告到领取完成，
    返回 H5 后该时段变为「已补签」/「已领」，再处理下一个。

    奖励也可能是**直播形式广告**（``PhotoDetailActivity`` +
    ``live_audience_plugin``，没有 video_countdown）：只按倒计时/Activity
    判断会一直等不到广告页，因此进入前先按快照区分形态，直播广告按
    ``AD_LIVE_WAIT`` 观看后点右上角关闭，再回到饭补页核对进度。

    点时段后也可能**不进广告页，直接盖「恭喜获得X补贴」浮层**（2026-12-28
    实测）：浮层里除「看广告最多再得…金币」加码入口外，唯一的关闭控件是
    底部无文案、水平居中的圆形 X。不关掉它，下层「领取饭补48金币」仍在
    无障碍树里，会被当成未完成反复点击，所以识别到浮层后先点 X 关闭再
    核对时段状态。

结束条件
    页面上没有任何可点击的待补签/可领取时段按钮（未到时间的倒计时按钮
    不算可点入口），或达到调试上限/连续失败上限。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules.ad_video import AdSession, is_live_ad_screen
from ..modules.ids import ModuleId
from ..modules.meal import (
    all_slots_claimed, find_reward_popup_close, is_reward_popup, slot_key,
    slot_states)
from .base import require_task_entry
from .... import timing
from ....screen import Screen
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)


class MealSubsidyTask(BaseTask):
    name = "到饭点领饭补"

    def __init__(self, max_rounds: int = None, max_failures: int = None,
                 entry_scrolls: int = None,
                 click_wait: float = None,
                 slot_update_timeout: float = None,
                 round_delay_min: float = None,
                 round_delay_max: float = None):
        """
        max_rounds: 调试用，最多点击多少个时段后结束（0 = 直到没有可点时段）
        max_failures: 连续多少次未确认完成则结束
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        click_wait: 点击时段按钮后等待进入广告页/页面变化的秒数
        slot_update_timeout: 看完广告返回后等待该时段变为已补签的秒数
        round_delay_min / round_delay_max: 两个时段之间的随机间隔
        """
        self.max_rounds = (config.MEAL_MAX_ROUNDS
                           if max_rounds is None else max_rounds)
        self.max_failures = (config.MEAL_MAX_FAILURES
                             if max_failures is None else max_failures)
        self.entry_scrolls = (config.MEAL_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.click_wait = (config.MEAL_CLICK_WAIT
                           if click_wait is None else click_wait)
        self.slot_update_timeout = (
            config.MEAL_SLOT_UPDATE_TIMEOUT
            if slot_update_timeout is None else slot_update_timeout)
        self.round_delay_min = (config.MEAL_ROUND_DELAY_MIN
                                if round_delay_min is None
                                else round_delay_min)
        self.round_delay_max = (config.MEAL_ROUND_DELAY_MAX
                                if round_delay_max is None
                                else round_delay_max)
        if self.round_delay_min > self.round_delay_max:
            self.round_delay_min, self.round_delay_max = (
                self.round_delay_max, self.round_delay_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.MEAL)
        if page is not None and page.is_visible():
            screen = page.snapshot()
            if page.slot_actions(screen):
                return True
            states = slot_states(screen)
            if all_slots_claimed(screen):
                return TaskResult.done(
                    "四个饭补时段均已领取", code="done.completed",
                    slots=states)
            return TaskResult.limited(
                "尚有饭补时段未领取", code="limit.incomplete", slots=states)
        if not ctx.center.is_task_center():
            return False
        # 入口在长列表里且文案会随状态变化（去补签/去查看），
        # 具体查找和点击交给 start()。
        return True

    def is_done(self, ctx) -> bool | None:
        """在饭补页时按四个时段是否全部已领判断；任务中心不脑补。"""
        page = ctx.nav.view(ModuleId.MEAL)
        if page is not None and page.is_visible():
            return all_slots_claimed(page.snapshot())
        return None

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.MEAL)
        if page is not None and page.is_visible():
            return True
        entry = require_task_entry(
            ctx, "meal-subsidy", config.MEAL_TASK_TITLE,
            scrolls=self.entry_scrolls)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)

        if page.wait_visible(config.MEAL_ENTER_TIMEOUT):
            log.info("已进入饭补活动页")
            return True
        log.warning("点击后未识别到饭补活动页")
        return False

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.MEAL)
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        session = AdSession(ad)
        rounds = 0
        failures = 0

        while True:
            task_progress(ctx, "到饭点领饭补")
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 次点击，结束「%s」",
                         self.max_rounds, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", rounds=rounds)

            screen = page.snapshot()
            if not page.is_visible(screen):
                log.warning("当前不在饭补活动页，结束「%s」", self.name)
                return TaskResult.blocked("当前不在饭补活动页", rounds=rounds)

            if is_reward_popup(screen):
                # 上一轮领奖浮层还在：先关掉再看时段，别把下层按钮当待领
                self._close_reward_popup(ctx, screen)
                screen = page.snapshot()

            actions = page.slot_actions(screen)
            if not actions:
                states = slot_states(screen)
                if all_slots_claimed(screen):
                    log.info("四个饭补时段均已领取，结束「%s」", self.name)
                    return TaskResult.done(
                        "四个饭补时段均已领取", code="done.completed",
                        slots=states, rounds=rounds)
                log.info("尚有饭补时段未领取（%s），结束「%s」", states,
                         self.name)
                return TaskResult.limited(
                    "尚有饭补时段未领取", code="limit.incomplete",
                    slots=states, rounds=rounds)

            target = actions[0]
            text = ((target.text or "") + " " + (target.desc or "")).strip()
            key = slot_key(text)
            log.info("▶ 第 %d 次：点击饭补时段「%s」@ %s",
                     rounds + 1, text, target.bounds)
            ctx.device.click_bounds(target.bounds)
            rounds += 1

            if self._complete_action(ctx, page, ad, session, key):
                failures = 0
                log.info("「%s」已完成（已补签/已领取）", key)
            else:
                failures += 1
                log.warning("「%s」未确认完成（连续失败 %d/%d）",
                            key, failures, self.max_failures)
                if failures >= self.max_failures:
                    log.warning("连续 %d 次未确认完成，结束「%s」",
                                failures, self.name)
                    return TaskResult.blocked(
                        "连续未确认饭补时段完成", failures=failures,
                        last_slot=key, rounds=rounds)

            timing.pause(self.round_delay_min, self.round_delay_max)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.MEAL)
        if page is not None and page.is_visible():
            log.info("收尾：从饭补活动页返回任务中心")
        super().finish(ctx)

    # ---------- 单次点击后的处理 ----------
    def _complete_action(self, ctx, page, ad, session, key) -> bool:
        """点击后等待广告页（普通/直播）或页面状态直接变化，并确认时段已完成。"""
        deadline = time.monotonic() + self.click_wait
        start = time.monotonic()
        while time.monotonic() < deadline:
            if ad.is_visible():
                return self._watch_ad(ctx, page, ad, session, key)

            elapsed = time.monotonic() - start
            if elapsed >= 1.0:
                try:
                    screen = page.snapshot()
                except Exception:
                    screen = None
                if screen is not None:
                    if is_live_ad_screen(screen):
                        # 直播形式广告没有倒计时也不是 RewardVideo Activity，
                        # 只按 ad.is_visible() 判断会一直等不到广告页。
                        return self._watch_ad(ctx, page, ad, session, key,
                                              live=True)
                    if is_reward_popup(screen):
                        # 点时段后直接盖「恭喜获得X补贴」浮层（不一定是广告页），
                        # 浮层出现即表示该时段已领到，关掉 X 即可。
                        return self._close_reward_popup(ctx, screen)
                    if page.is_visible(screen):
                        if not page.is_pending(screen, key):
                            return True
                        self._close_popup_if_any(ctx, screen)
            time.sleep(config.MEAL_POLL_INTERVAL)

        log.warning("点击「%s」后未进入广告页，也未看到时段状态变化", key)
        return False

    def _watch_ad(self, ctx, page, ad, session, key, live=False) -> bool:
        if live:
            log.info("进入直播形式饭补广告，观看 %.0fs 后关闭 ...",
                     config.AD_LIVE_WAIT)
            result = session.watch_one(
                known_live=True, live_left=lambda: page.is_visible())
        else:
            log.info("进入奖励视频页，观看饭补广告 ...")
            result = session.watch_one()
        log.info("饭补广告结果：%s%s", result.kind,
                 f"（{result.text}）" if result.text else "")
        if result.kind in ("no_ad", "live_failed"):
            log.warning("未识别到有效饭补广告（%s）", result.kind)
            # 仍在广告页/异常页时尽量退回饭补页，避免界面卡住
            session.leave_to(ctx.nav, ModuleId.MEAL)
            return False

        if not session.leave_to(ctx.nav, ModuleId.MEAL):
            log.warning("看完广告后未返回饭补活动页，尝试重新进入")
            if page.is_visible():
                return self._wait_slot_done(ctx, page, key)
            if not self.start(ctx):
                return False

        return self._wait_slot_done(ctx, page, key)

    def _wait_slot_done(self, ctx, page, key) -> bool:
        deadline = time.monotonic() + self.slot_update_timeout
        while True:
            task_progress(ctx, f"等待饭补「{key}」更新")
            try:
                screen = page.snapshot()
            except Exception:
                screen = None
            if screen is not None and is_reward_popup(screen):
                # 广告看完回到 H5 也会盖这层浮层，先关掉才能看到时段状态
                self._close_reward_popup(ctx, screen)
                screen = None
            if (screen is not None and page.is_visible(screen)
                    and not page.is_pending(screen, key)):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(config.MEAL_POLL_INTERVAL)

    def _close_reward_popup(self, ctx, screen: Screen) -> bool:
        """关闭「恭喜获得X补贴」浮层：点底部居中的无文案 X。

        浮层里的「看广告最多再得…金币」是加码入口，不能点。
        """
        node = find_reward_popup_close(screen)
        if node is None or node.bounds is None:
            log.warning("识别到饭补领奖浮层，但未找到关闭按钮")
            return False
        log.info("关闭饭补领奖浮层 @ %s", node.bounds)
        ctx.device.click_bounds(node.bounds)
        time.sleep(0.8)
        return True

    def _close_popup_if_any(self, ctx, screen: Screen) -> bool:
        """点击后如果出现奖励确认弹窗，点明确的确认按钮关闭。"""
        if is_reward_popup(screen):
            return self._close_reward_popup(ctx, screen)
        for text in config.MEAL_POPUP_OK_TEXTS:
            node = screen.find_text(text)
            if node is not None and node.clickable and node.bounds:
                log.info("关闭饭补弹窗「%s」", text)
                ctx.device.click_bounds(node.bounds)
                time.sleep(0.8)
                return True
        return False
