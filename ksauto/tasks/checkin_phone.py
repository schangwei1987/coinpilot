# -*- coding: utf-8 -*-
"""组合任务：连续打卡白拿新款手机。

入口
    任务中心列表「连续打卡白拿新款手机」→ 右侧「去领取」，点击后进入
    H5 打卡活动页（``KwaiYodaWebViewActivity``，标题「完成365天打卡任务
    白拿好礼」）。

组合结构
    这个任务由多个「今日打卡子任务」组成：每日签到、看广告、看视频……
    本文件只实现**入口 + 今日子任务循环**，具体子任务的识别与点击交给
    ``CheckinView``：

    - 子任务进度：「今日打卡任务 X/Y」；
    - 子任务按钮：``android.widget.Button``，待完成时文案以「去」开头
      （实测「去签到」），完成后变成「已完成」。

    新增子任务（看广告/看视频等）时，如果只是「点一下按钮即可完成」，
    无需改这里；需要额外的驱动步骤时，在 ``_run_pending`` 里按按钮文案
    增加分支即可。

结束条件
    ``X == Y``：今日所有打卡任务都是「已完成」，任务结束并回到任务中心。
    同一子任务连续点击 ``max_attempts`` 次仍未完成时放弃它（避免死循环），
    其它子任务继续。
"""
import logging
import time

from .. import config, timing
from ..modules import ModuleId
from .base import BaseTask

log = logging.getLogger(__name__)


class CheckinPhoneTask(BaseTask):
    name = "连续打卡白拿新款手机"

    def __init__(self, max_rounds: int = None, action_timeout: float = None,
                 max_attempts: int = None,
                 round_delay_min: float = None,
                 round_delay_max: float = None):
        """
        max_rounds: 调试用，最多点击多少次子任务后结束（0 = 直到全部完成）
        action_timeout: 点击子任务后等待「已完成」的秒数
        max_attempts: 同一子任务最多点击几次仍未完成则放弃
        round_delay_min / round_delay_max: 两个子任务之间的随机间隔
        """
        self.max_rounds = (config.CHECKIN_MAX_ROUNDS
                           if max_rounds is None else max_rounds)
        self.action_timeout = (config.CHECKIN_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.max_attempts = (config.CHECKIN_MAX_ATTEMPTS
                             if max_attempts is None else max_attempts)
        self.round_delay_min = (config.CHECKIN_ROUND_DELAY_MIN
                                if round_delay_min is None else round_delay_min)
        self.round_delay_max = (config.CHECKIN_ROUND_DELAY_MAX
                                if round_delay_max is None else round_delay_max)
        if self.round_delay_min > self.round_delay_max:
            self.round_delay_min, self.round_delay_max = (
                self.round_delay_max, self.round_delay_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page.is_checkin_page():
            if page.is_finished():
                log.info("今日打卡任务已完成，跳过「%s」", self.name)
                return False
            return True
        if not ctx.center.is_task_center():
            return False
        # 任务中心列表很长且懒加载，入口可能在屏幕外；这里只确认在任务中心，
        # 具体入口由 start() 回顶后逐屏查找（找不到会返回 False）。
        return True

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page.is_checkin_page():
            return True

        if not ctx.center.ensure():
            return False

        bounds = ctx.center.find_task_entry(config.CHECKIN_TASK_TITLE,
                                            config.CHECKIN_CLAIM_TEXT,
                                            scrolls=config.CHECKIN_ENTRY_SCROLLS)
        if bounds is None:
            log.info("未找到「%s」的「%s」按钮",
                     config.CHECKIN_TASK_TITLE, config.CHECKIN_CLAIM_TEXT)
            # 上面的逐屏查找会把页面停在列表底部，恢复回顶部方便后续任务
            ctx.center.scroll_to_top(times=3)
            return False

        log.info("点击「%s」的「%s」@ %s", config.CHECKIN_TASK_TITLE,
                 config.CHECKIN_CLAIM_TEXT, bounds)
        ctx.device.click_bounds(bounds)

        if page.wait_visible(config.CHECKIN_ENTER_TIMEOUT):
            log.info("已进入打卡活动页")
            return True
        log.warning("点击后未识别到打卡活动页")
        return False

    def run(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.CHECKIN)
        rounds = 0
        attempts = {}
        idle = 0

        while True:
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 次，结束「%s」", self.max_rounds, self.name)
                return

            screen = page.snapshot()
            if not page.is_checkin_page(screen):
                idle += 1
                if idle >= 3:
                    log.warning("已离开打卡活动页，结束「%s」", self.name)
                    return
                time.sleep(1.0)
                continue
            idle = 0

            progress = page.progress(screen)
            if page.is_finished(screen):
                done, total = progress
                log.info("今日打卡任务 %d/%d，所有任务已完成，结束「%s」",
                         done, total, self.name)
                return

            pending = page.pending(screen)
            if not pending:
                # 子任务区可能还在渲染（点击后动画约 1~2 秒；实测签到后
                # 按钮先短暂隐藏再变成「已完成」），留 5 秒观察，避免把
                # 动画中间的空白误判成「全部完成」
                idle += 1
                if idle >= 5:
                    log.info("没有待完成的打卡子任务（进度 %s），结束「%s」",
                             progress, self.name)
                    return
                time.sleep(1.0)
                continue

            node = self._pick(pending, attempts)
            if node is None:
                log.warning("剩余打卡子任务多次点击仍未完成：%s，结束「%s」",
                            "、".join(n.text for n in pending), self.name)
                return

            label = node.text.strip()
            attempts[label] = attempts.get(label, 0) + 1
            rounds += 1
            if not self._run_pending(ctx, page, node):
                log.warning("点击「%s」后未检测到完成状态（%d/%d）",
                            label, attempts[label], self.max_attempts)
            timing.pause(self.round_delay_min, self.round_delay_max)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page is not None and page.is_checkin_page():
            log.info("收尾：从打卡活动页返回任务中心")
        super().finish(ctx)

    # ---------- 子任务 ----------
    def _pick(self, pending, attempts):
        """选一个还允许重试的待完成子任务。"""
        for node in pending:
            if attempts.get(node.text.strip(), 0) < self.max_attempts:
                return node
        return None

    def _run_pending(self, ctx, page, node) -> bool:
        """完成一个待打卡子任务；目前「去签到」是点一下就完成。

        后续子任务（看广告 / 看视频）如果需要点击后跳转到别的页面，
        在这里按 ``node.text`` 增加分支；不需要额外步骤的保持默认点击。
        """
        if not page.tap(node):
            return False
        return page.wait_action_done(node.bounds, self.action_timeout)
