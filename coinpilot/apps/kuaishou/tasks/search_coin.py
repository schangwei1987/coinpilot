# -*- coding: utf-8 -*-
"""小任务：搜索赚金币。

流程
    任务中心「日常任务」行「搜索赚金币」+ 右侧「去搜索」（行描述
    ``框内搜多得奖励 已完成X/Y``）→ 进入 ``SearchActivity``，搜索框里
    已经预置本次搜索词 → 点右上角「搜索」→ 结果页右侧放大镜挂件出现
    「倒计时 mm:ss」（实测约 15 秒）→ 在结果页上滑浏览直到倒计时结束 →
    返回任务中心，任务行进度 +1 → 重复，直到 ``X == Y``。

实现
    页面识别/点击/倒计时/退出全部交给基础模块 ``SearchModule`` /
    ``SearchView``；本任务只负责轮次、失败计数和用任务行进度判定结束。

结束条件
    1. 任务行进度 ``X >= Y``（每天 2 次）；
    2. 调试参数 ``max_rounds`` 达到上限；
    3. 连续 ``max_failures`` 次搜索未确认完成。

注意
    结果页有持续动效，``adb shell uiautomator dump`` 会失败；本任务的
    快照统一走 ``Device.dump()``（优先 uiautomator2 HTTP dump）。
"""
import logging

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                           task_progress)

log = logging.getLogger(__name__)


class SearchCoinTask(BaseTask):
    name = "搜索赚金币"

    def __init__(self, max_rounds: int = None, max_failures: int = None,
                 entry_scrolls: int = None, swipe_interval: float = None,
                 round_delay_min: float = None,
                 round_delay_max: float = None):
        """
        max_rounds: 调试用，最多搜索多少次后结束（0 = 直到任务行 X/Y 满）
        max_failures: 连续多少次未确认搜索完成后结束
        entry_scrolls: 任务中心入口/进度最多下滑查找多少屏
        swipe_interval: 等待倒计时期间上滑浏览结果的间隔（秒）
        round_delay_min / round_delay_max: 两次搜索之间的随机间隔
        """
        self.max_rounds = (config.SEARCH_MAX_ROUNDS
                           if max_rounds is None else max_rounds)
        self.max_failures = (config.SEARCH_MAX_FAILURES
                             if max_failures is None else max_failures)
        self.entry_scrolls = (config.SEARCH_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.swipe_interval = (config.SEARCH_SWIPE_INTERVAL
                               if swipe_interval is None else swipe_interval)
        self.round_delay_min = (config.SEARCH_ROUND_DELAY_MIN
                                if round_delay_min is None
                                else round_delay_min)
        self.round_delay_max = (config.SEARCH_ROUND_DELAY_MAX
                                if round_delay_max is None
                                else round_delay_max)
        if self.round_delay_min > self.round_delay_max:
            self.round_delay_min, self.round_delay_max = (
                self.round_delay_max, self.round_delay_min)
        # _leave_and_check() 的结果，供调用方更新失败计数/结束判断
        self._last_checked = None
        self._last_advanced = False
        self._last_finished = False

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.SEARCH)
        if page.is_visible():
            return True
        if not ctx.center.is_task_center():
            return False
        # 只读当前屏进度；入口经常在列表下方，屏幕外时交给 start() 查找。
        progress = ctx.center.daily_task_progress(config.SEARCH_TASK_TITLE)
        if progress is not None and progress[0] >= progress[1]:
            log.info("今日搜索任务已完成 %d/%d，跳过", *progress)
            return TaskResult.done(
                "今日搜索任务已完成", code="done.already_done",
                progress=list(progress))
        return True

    def is_done(self, ctx) -> bool | None:
        """任务中心行 ``X/Y`` 满即今天已完成；行不在当前屏时返回 None。"""
        page = ctx.nav.view(ModuleId.SEARCH)
        if page.is_visible():
            return None
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.daily_task_progress(config.SEARCH_TASK_TITLE)
        if progress is None:
            return None
        return progress[0] >= progress[1]

    def start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.SEARCH)
        if page.is_visible():
            return True
        entry = require_task_entry(
            ctx, "search-coin", config.SEARCH_TASK_TITLE,
            scrolls=self.entry_scrolls)
        if entry is None:
            return False
        if entry.button_text == config.SEARCH_DONE_TEXT:
            log.info("今日搜索任务已完成（按钮「%s」），跳过",
                     entry.button_text)
            ctx.center.scroll_to_top()
            return TaskResult.done(
                "今日搜索任务已完成", code="done.already_done",
                title=entry.title, button=entry.button_text)
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)
        if page.wait_visible(config.SEARCH_ENTER_TIMEOUT):
            log.info("已进入搜索页")
            return True
        log.warning("点击后未识别到搜索页")
        return False

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.SEARCH)
        rounds = 0
        failures = 0
        idle = 0
        last_progress = None

        while True:
            task_progress(ctx, "搜索任务")
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 次搜索，结束「%s」",
                         self.max_rounds, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", rounds=rounds)

            # ---- 不在搜索页：回任务中心取进度，未完成则重新进入 ----
            if not page.is_visible():
                idle = 0
                if not ctx.center.ensure():
                    log.warning("无法回到任务中心，结束「%s」", self.name)
                    return TaskResult.blocked("无法回到任务中心",
                                              rounds=rounds)
                progress = ctx.center.find_task_progress(
                    config.SEARCH_TASK_TITLE, scrolls=self.entry_scrolls)
                if self._finished(progress):
                    log.info("今日搜索任务已完成 %d/%d，结束「%s」",
                             progress[0], progress[1], self.name)
                    return TaskResult.done("今日搜索任务已完成",
                                           progress=list(progress))
                if progress is not None:
                    last_progress = progress
                started = self.start(ctx)
                if isinstance(started, TaskResult):
                    return started
                if not started:
                    log.warning("未能进入搜索页（入口不可用），结束「%s」",
                                self.name)
                    return TaskResult.blocked(
                        "未能进入搜索页", rounds=rounds,
                        failures=failures)

            # ---- 入口页：点右上角「搜索」----
            if page.is_home():
                log.info("搜索入口页，使用预置搜索词发起搜索")
                if not page.tap_search():
                    failures += 1
                    log.warning("点击「搜索」失败（连续 %d/%d）",
                                failures, self.max_failures)
                    if not self._leave_and_check(ctx, page, last_progress):
                        return TaskResult.blocked(
                            "未能返回任务中心", rounds=rounds,
                            failures=failures)
                    last_progress = self._last_checked
                    if self._last_advanced:
                        failures = 0
                    if self._last_finished:
                        return TaskResult.done("今日搜索任务已完成")
                    if failures >= self.max_failures:
                        return TaskResult.blocked(
                            "连续点击搜索失败", failures=failures,
                            rounds=rounds)
                    continue
                if not page.wait_result(config.SEARCH_RESULT_TIMEOUT):
                    failures += 1
                    log.warning("点击「搜索」后未进入结果页（连续 %d/%d）",
                                failures, self.max_failures)
                    if not self._leave_and_check(ctx, page, last_progress):
                        return TaskResult.blocked(
                            "未能返回任务中心", rounds=rounds,
                            failures=failures)
                    last_progress = self._last_checked
                    if self._last_advanced:
                        failures = 0
                    if self._last_finished:
                        return TaskResult.done("今日搜索任务已完成")
                    if failures >= self.max_failures:
                        return TaskResult.blocked(
                            "点击搜索后未进入结果页", failures=failures,
                            rounds=rounds)
                    continue
                # 进入结果页后继续下一段：等待倒计时结束
                continue

            # ---- 结果页：上滑浏览直到放大镜倒计时结束 ----
            if page.is_result():
                query = page.query_text()
                if query:
                    log.info("▶ 第 %d 次搜索：%s", rounds + 1, query)
                else:
                    log.info("▶ 第 %d 次搜索", rounds + 1)
                ok = page.browse_until_done(
                    swipe_interval=self.swipe_interval)
                rounds += 1
                if ok:
                    failures = 0
                    log.info("  本次搜索已确认完成（累计 %d 次）", rounds)
                else:
                    failures += 1
                    log.warning("  本次搜索未确认完成（连续 %d/%d）",
                                failures, self.max_failures)

                if not self._leave_and_check(ctx, page, last_progress):
                    return TaskResult.blocked(
                        "未能返回任务中心", rounds=rounds,
                        failures=failures)
                last_progress = self._last_checked
                if self._last_advanced:
                    failures = 0
                if self._last_finished:
                    return TaskResult.done("今日搜索任务已完成")
                if failures >= self.max_failures:
                    log.warning("连续 %d 次搜索未完成，结束「%s」",
                                failures, self.name)
                    return TaskResult.blocked(
                        "连续搜索未确认完成", failures=failures,
                        rounds=rounds)
                timing.pause(self.round_delay_min, self.round_delay_max)
                continue

            # ---- SearchActivity 内的其它页面（弹窗/详情等）：返回一步 ----
            idle += 1
            if idle >= 3:
                failures += 1
                idle = 0
                log.warning("搜索页状态无法识别（连续 %d/%d）",
                            failures, self.max_failures)
                if failures >= self.max_failures:
                    log.warning("多次无法识别搜索页，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "多次无法识别搜索页", failures=failures,
                        rounds=rounds)
            log.info("当前不是搜索入口/结果页，按返回恢复")
            ctx.device.press_back()
            timing.pause(0.8, 1.5)

    # ---------- 收尾 / 进度 ----------
    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SEARCH)
        if page is not None and page.is_visible():
            log.info("收尾：从搜索页返回任务中心")
        super().finish(ctx)

    @staticmethod
    def _finished(progress) -> bool:
        return bool(progress and progress[1] > 0
                    and progress[0] >= progress[1])

    def _leave_and_check(self, ctx, page, last_progress) -> bool:
        """返回任务中心并核对任务行进度；无法返回时交给框架恢复。

        结果写入 ``_last_checked`` / ``_last_finished``，供调用方更新
        失败计数与判断结束。
        """
        self._last_checked = last_progress
        self._last_advanced = False
        self._last_finished = False
        if not page.leave_to_task_center():
            log.warning("未能返回任务中心，交由框架恢复")
            return False
        progress = ctx.center.find_task_progress(
            config.SEARCH_TASK_TITLE, scrolls=self.entry_scrolls)
        if progress is None:
            log.info("暂未读取到搜索任务行进度")
            return True
        self._last_checked = progress
        if (last_progress is not None
                and progress[0] > last_progress[0]):
            self._last_advanced = True
            log.info("任务行进度 %d/%d → %d/%d",
                     last_progress[0], last_progress[1],
                     progress[0], progress[1])
        else:
            log.info("任务行进度 %d/%d", progress[0], progress[1])
        if self._finished(progress):
            log.info("今日搜索任务已完成 %d/%d，结束「%s」",
                     progress[0], progress[1], self.name)
            self._last_finished = True
        return True
