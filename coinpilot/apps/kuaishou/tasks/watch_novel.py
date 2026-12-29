# -*- coding: utf-8 -*-
"""小任务：看小说领金币。

流程
    任务中心「看小说领金币」→「领福利」→ 小说频道。循环：

    1. 读取服务端阅读进度（``NovelView.read_reading_progress()``）：只横向
       滑动卡片、不点击任何卡片，从「时长」卡片得到已读分钟数；
    2. 已读达到目标（默认 120 分钟）→ 今日完成：反复调用领奖函数
       （``NovelView.claim_ready_rewards()``），直到签到 / 时长 / 阅读三张
       卡片都没有「立即领取」；
    3. 未完成 → 继续阅读 ``目标 - 已读 + 缓冲`` 分钟（默认缓冲 3 分钟）；
       如果这个数值超过 ``max_minutes``，只读 ``max_minutes`` 分钟；
    4. 回到频道，重复 1~3，直到完成；
    5. 读不到进度时按兜底分钟数（默认 120 分钟）阅读，下一轮仍读不到才结束。

    阅读时每 ``page_interval_min`` ~ ``page_interval_max`` 秒（默认 5~10 秒，
    随机）翻一页；页面识别、卡片读取、选书、翻页、退出都交给基础模块
    ``NovelModule`` / ``NovelView``，本任务只负责节奏、阅读目标与结束条件。
"""
import logging
import time

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)

_BOOK_FINISHED = object()      # 内部信号：小说连载看完，需要回频道换书


class WatchNovelTask(BaseTask):
    name = "看小说领金币"

    def __init__(self, max_minutes: float = None, max_pages: int = 0,
                 max_books: int = 0,
                 page_interval_min: float = None,
                 page_interval_max: float = None,
                 max_ad_failures: int = None,
                 entry_scrolls: int = None,
                 max_idle: int = None,
                 fallback_minutes: float = None,
                 goal_buffer_minutes: float = None,
                 target_minutes: float = None):
        """
        max_minutes: 单次阅读最大分钟数（0 = 不限；本次目标超过它时按它读）
        max_pages: 调试用，最多翻多少页后结束（0 = 按结束条件）
        max_books: 调试用，最多打开多少本小说后结束（0 = 按结束条件）
        page_interval_min / page_interval_max: 两次翻页之间的随机间隔（秒）
        max_ad_failures: 连续多少次关不掉阅读页广告后结束
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        max_idle: 连续多少次不在小说页后结束（中间会尝试重进）
        fallback_minutes: 读不到服务端阅读进度时的兜底阅读分钟数（0 = 不限）
        goal_buffer_minutes: 服务端剩余分钟之外额外多读的缓冲分钟数
        target_minutes: 每日阅读目标分钟数（默认 120）
        """
        self.max_minutes = (config.NOVEL_MAX_MINUTES
                            if max_minutes is None else max_minutes)
        self.max_pages = max_pages
        self.max_books = max_books
        self.page_interval_min = (config.NOVEL_PAGE_INTERVAL_MIN
                                  if page_interval_min is None
                                  else page_interval_min)
        self.page_interval_max = (config.NOVEL_PAGE_INTERVAL_MAX
                                  if page_interval_max is None
                                  else page_interval_max)
        self.max_ad_failures = (config.NOVEL_AD_MAX_FAILURES
                                if max_ad_failures is None
                                else max_ad_failures)
        self.entry_scrolls = (config.NOVEL_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.max_idle = (config.NOVEL_MAX_IDLE
                         if max_idle is None else max_idle)
        self.fallback_minutes = (config.NOVEL_FALLBACK_MINUTES
                                 if fallback_minutes is None
                                 else fallback_minutes)
        self.goal_buffer_minutes = (config.NOVEL_READING_GOAL_BUFFER_MINUTES
                                    if goal_buffer_minutes is None
                                    else goal_buffer_minutes)
        self.target_minutes = (config.NOVEL_READING_TARGET_MINUTES
                               if target_minutes is None else target_minutes)
        if self.page_interval_min > self.page_interval_max:
            self.page_interval_min, self.page_interval_max = (
                self.page_interval_max, self.page_interval_min)
        # 本次任务进程内已看完的书；框架恢复会再次调用 run()，保留它避免
        # 反复点回「最近阅读」里那本已完结的书
        self._finished_books = set()

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.NOVEL)
        if page.is_novel_page():
            return True
        return ctx.center.is_task_center()

    def is_done(self, ctx) -> bool | None:
        """服务端进度需要横向滑动卡片才能读，只读探测无法可靠判断。"""
        return None

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.NOVEL)
        if page.is_novel_page():
            return True

        entry = require_task_entry(
            ctx, "watch-novel", config.NOVEL_TASK_TITLE,
            scrolls=self.entry_scrolls)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)

        if page.wait_visible(config.NOVEL_ENTER_TIMEOUT):
            log.info("已进入小说页")
            if not page.clear_popups():
                log.warning("小说弹窗无法关闭")
            return True
        log.warning("点击后未识别到小说页")
        return False

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.NOVEL)
        started = time.monotonic()

        counters = {"pages": 0, "books": 0, "ad_failures": 0,
                    "open_failures": 0, "session_started": started}
        finished_books = self._finished_books  # 本次任务已看完的书名，选书时排除
        prefer_recent = True         # 平常优先最近阅读；看完后改从推荐小说随机选
        idle = 0
        fallback_rounds = 0
        last_claim_state = None
        claim_stall = 0

        # 从阅读页/介绍页开始时先回频道读服务端进度，避免重复阅读
        if page.is_novel_page() and not page.is_channel():
            if self._back_to_channel(ctx, page):
                log.info("已回到小说频道读取服务端阅读进度")
            else:
                log.warning("无法回到小说频道，按兜底 %.1f 分钟阅读",
                            self.fallback_minutes)

        while True:
            task_progress(ctx, "读取小说进度")
            # ---- 1. 确保在小说频道 ----
            screen = page.snapshot()
            if not page.is_novel_page(screen):
                idle += 1
                if ctx.center.is_task_center():
                    log.warning("已回到任务中心，尝试重新进入小说页")
                    if self.start(ctx):
                        idle = 0
                        continue
                    return TaskResult.blocked(
                        "重新进入小说页失败", idle=idle,
                        pages=counters["pages"])
                if idle >= config.NOVEL_LEFT_CONFIRM + self.max_idle:
                    log.warning("连续 %d 次不在小说页，尝试重新进入", idle)
                    if self.start(ctx):
                        idle = 0
                        continue
                    return TaskResult.blocked(
                        "连续不在小说页且重新进入失败",
                        idle=idle, pages=counters["pages"])
                log.info("当前不是小说页（%d），按返回恢复", idle)
                ctx.device.press_back()
                time.sleep(1.5)
                continue
            idle = 0
            if not page.is_channel(screen):
                if not self._back_to_channel(ctx, page):
                    return TaskResult.blocked(
                        "无法回到小说频道", pages=counters["pages"],
                        books=counters["books"])
                continue

            # ---- 1.5 清理阻断弹窗（如首次进入的「内容公示」）----
            if not page.clear_popups(screen):
                log.warning("小说弹窗无法关闭，结束「%s」", self.name)
                return TaskResult.blocked(
                    "小说弹窗无法关闭", pages=counters["pages"],
                    books=counters["books"])
            if page.popups_cleared():
                screen = page.snapshot()

            # ---- 2. 读取服务端已读分钟（只滑动，不点击卡片）----
            state = page.read_reading_state()
            minutes = state.minutes
            if minutes is not None:
                fallback_rounds = 0

            # ---- 2.1 时长卡片有已达阶段可领取：先领奖再重读进度 ----
            # 已达阶段未领取时，服务端标题只显示阶段分钟数（如「已看60分钟」），
            # 真实累计分钟要领取后才会在下一阶段（「再看N分钟」）显示出来；
            # 不先领取会把进度读小，导致重复阅读。
            if (state.duration_claimable
                    and (minutes is None
                         or minutes < self.target_minutes)):
                claim_state = (minutes, True)
                if claim_state == last_claim_state:
                    claim_stall += 1
                else:
                    claim_stall = 1
                    last_claim_state = claim_state
                if claim_stall > config.NOVEL_CLAIM_STALL_LIMIT:
                    log.warning("时长卡片连续 %d 次可领取但进度没有变化"
                                "（已读 %s 分钟），结束「%s」",
                                claim_stall - 1, minutes, self.name)
                    return TaskResult.blocked(
                        "时长卡片可领取但领奖后进度无变化",
                        minutes=minutes, pages=counters["pages"],
                        books=counters["books"])
                log.info("时长卡片有已达阶段可领取（当前读到已读 %s 分钟），"
                         "先领奖再重新读取进度",
                         minutes if minutes is not None else "?")
                claimed = self._claim_until_done(ctx, page)
                log.info("已领取：%s，重新读取服务端进度",
                         "、".join(claimed) or "无可领取")
                continue
            last_claim_state = None
            claim_stall = 0

            if minutes is None:
                fallback_rounds += 1
                if fallback_rounds > config.NOVEL_FALLBACK_MAX_ROUNDS:
                    log.warning("连续 %d 轮读不到服务端阅读进度，结束「%s」",
                                fallback_rounds - 1, self.name)
                    return TaskResult.limited(
                        "读不到阅读进度，按兜底时长结束",
                        code="limit.fallback",
                        pages=counters["pages"], books=counters["books"])
                log.warning("未读到服务端阅读进度（连续 %d/%d 轮），"
                            "按兜底 %.1f 分钟阅读",
                            fallback_rounds, config.NOVEL_FALLBACK_MAX_ROUNDS,
                            self.fallback_minutes)

            # ---- 3. 是否完成：完成则反复领奖直到都领取 ----
            if minutes is not None and minutes >= self.target_minutes:
                claimed = self._claim_until_done(ctx, page)
                log.info("今日阅读已完成（已读 %s 分钟，领奖：%s），结束「%s」",
                         minutes, "、".join(claimed) or "无可领取",
                         self.name)
                return TaskResult.done(
                    "今日阅读已完成", minutes=minutes, claimed=claimed,
                    pages=counters["pages"], books=counters["books"])

            # ---- 4. 计算本次阅读目标 ----
            if minutes is None:
                goal_minutes = self.fallback_minutes
            else:
                goal_minutes = (self.target_minutes - minutes
                                + self.goal_buffer_minutes)
            if self.max_minutes and goal_minutes > self.max_minutes:
                goal_minutes = self.max_minutes
            log.info("服务端已读 %s 分钟，本次阅读目标 %.1f 分钟",
                     minutes if minutes is not None else "?",
                     goal_minutes)
            goal_seconds = goal_minutes * 60.0 if goal_minutes else 0.0
            counters["session_started"] = time.monotonic()

            # ---- 5. 阅读本次目标 ----
            result = self._read_goal(
                ctx, page, goal_seconds, counters,
                finished_books=finished_books,
                prefer_recent=prefer_recent)
            if result is _BOOK_FINISHED:
                log.info("小说已看完，返回小说频道重新选书")
                if not self._back_to_channel(ctx, page):
                    return TaskResult.blocked(
                        "小说看完后无法回到小说频道",
                        pages=counters["pages"], books=counters["books"])
                prefer_recent = False
                continue
            if isinstance(result, TaskResult):
                return result

            # ---- 6. 回到频道，下一轮重新读取进度 ----
            if not self._back_to_channel(ctx, page):
                return TaskResult.blocked(
                    "阅读目标完成但无法回到小说频道",
                    pages=counters["pages"], books=counters["books"])

    def _claim_until_done(self, ctx, page) -> list:
        """反复调用领奖函数，直到没有可领取项。"""
        claimed = []
        for call in range(1, config.NOVEL_CLAIM_MAX_CALLS + 1):
            task_progress(ctx, "领取小说福利")
            got = page.claim_ready_rewards()
            if not got:
                break
            claimed.extend(got)
            log.info("第 %d 次领奖：%s", call, "、".join(got))
            time.sleep(0.5)
        return claimed

    def _on_book_finished(self, page, screen, finished_books):
        """记录看完的书名并返回内部信号，由外层循环回频道重新选书。"""
        title = page.book_title(screen)
        if title:
            finished_books.add(title)
        log.info("检测到小说看完（%s），按返回回频道换书",
                 title or "未知书名")
        return _BOOK_FINISHED

    def _read_goal(self, ctx, page, goal_seconds, counters,
                   finished_books=None, prefer_recent=True):
        """阅读到目标时长后返回 None；被阻塞/达到调试上限时返回 TaskResult。

        遇到小说看完结束页返回内部信号 ``_BOOK_FINISHED``。
        """
        if finished_books is None:
            finished_books = set()
        pages = counters["pages"]
        books = counters["books"]
        ad_failures = counters["ad_failures"]
        open_failures = counters["open_failures"]
        session_started = counters["session_started"]
        idle = 0
        last_sig = None
        stall = 0

        try:
            # 进入阅读页：频道 → 开书；介绍页 → 左滑进入正文
            while not page.is_reader():
                screen = page.snapshot()
                if not page.clear_popups(screen):
                    log.warning("小说弹窗无法关闭，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "小说弹窗无法关闭", pages=pages, books=books)
                if page.popups_cleared():
                    screen = page.snapshot()
                if page.book_finished(screen):
                    return self._on_book_finished(
                        page, screen, finished_books)
                if page.is_intro_page(screen):
                    ok = page.enter_from_intro(screen)
                elif page.is_channel(screen):
                    ok = self._open_book(
                        page, screen, exclude=finished_books,
                        prefer_recent=prefer_recent)
                else:
                    # 不在小说页：交给外层重新定位/返回
                    break
                if ok:
                    open_failures = 0
                    break
                if (getattr(page, "last_open_error", "")
                        == config.NOVEL_OPEN_NO_BOOK_REASON):
                    log.warning("小说频道找不到可以阅读的小说，结束「%s」",
                                self.name)
                    return TaskResult.blocked(
                        config.NOVEL_OPEN_NO_BOOK_REASON,
                        pages=pages, books=books)
                open_failures += 1
                log.warning("未能进入小说正文（连续 %d/%d）",
                            open_failures, config.NOVEL_MAX_OPEN_FAILURES)
                if open_failures >= config.NOVEL_MAX_OPEN_FAILURES:
                    return TaskResult.blocked(
                        "连续未能打开小说", open_failures=open_failures,
                        pages=pages, books=books)
                timing.pause(2.0, 4.0)
            if page.is_reader():
                books += 1
                log.info("▶ 第 %d 本小说（已阅读 %.1f 分钟）",
                         books,
                         (time.monotonic() - session_started) / 60.0)

            while True:
                task_progress(ctx, "小说翻页")
                now = time.monotonic()
                if goal_seconds and now - session_started >= goal_seconds:
                    log.info("本次已阅读 %.1f 分钟，达到目标 %.1f 分钟，"
                             "回小说频道核对进度",
                             (now - session_started) / 60.0,
                             goal_seconds / 60.0)
                    return None
                if self.max_pages and pages >= self.max_pages:
                    log.info("达到调试上限 %d 页，结束「%s」", self.max_pages,
                             self.name)
                    return TaskResult.limited("达到调试上限",
                                              code="limit.cap", pages=pages)
                if self.max_books and books >= self.max_books:
                    log.info("达到调试上限 %d 本小说，结束「%s」",
                             self.max_books, self.name)
                    return TaskResult.limited("达到调试上限",
                                              code="limit.cap", books=books)

                screen = page.snapshot()
                if not page.clear_popups(screen):
                    log.warning("小说弹窗无法关闭，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "小说弹窗无法关闭", pages=pages, books=books)
                if page.popups_cleared():
                    screen = page.snapshot()

                if page.book_finished(screen):
                    return self._on_book_finished(
                        page, screen, finished_books)

                if page.finished(screen):
                    log.info("页面出现「%s」，回频道核对阅读进度",
                             page.end_hint(screen) or "任务完成")
                    return None

                # 阅读页广告覆盖层：中间大面积广告会吞掉左滑翻页
                if not page.is_channel(screen) and page.ad_visible(screen):
                    log.info("检测到阅读页广告覆盖层，尝试关闭")
                    if page.dismiss_ad(screen):
                        ad_failures = 0
                        idle = 0
                        last_sig = None
                        time.sleep(0.5)
                        continue
                    ad_failures += 1
                    log.warning("广告关闭失败（连续 %d/%d）",
                                ad_failures, self.max_ad_failures)
                    if ad_failures >= self.max_ad_failures:
                        return TaskResult.blocked(
                            "连续无法关闭阅读页广告",
                            ad_failures=ad_failures, pages=pages,
                            books=books)
                    time.sleep(2.0)
                    continue
                ad_failures = 0

                # 不在小说页：可能是阅读页里的广告/转场，先确认再恢复
                if not page.is_novel_page(screen):
                    idle += 1
                    if idle < config.NOVEL_LEFT_CONFIRM:
                        log.info("页面暂时不是小说页（%d/%d），等待恢复",
                                 idle, config.NOVEL_LEFT_CONFIRM)
                        time.sleep(1.0)
                        continue
                    if ctx.center.is_task_center():
                        log.warning("已回到任务中心，尝试重新进入小说页")
                        if self.start(ctx):
                            idle = 0
                            continue
                        return TaskResult.blocked(
                            "重新进入小说页失败", idle=idle, pages=pages)
                    if idle >= config.NOVEL_LEFT_CONFIRM + self.max_idle:
                        log.warning("连续 %d 次不在小说页，尝试重新进入", idle)
                        if self.start(ctx):
                            idle = 0
                            continue
                        return TaskResult.blocked(
                            "连续不在小说页且重新进入失败",
                            idle=idle, pages=pages)
                    log.info("当前不是小说页（%d），按返回恢复阅读", idle)
                    ctx.device.press_back()
                    time.sleep(1.5)
                    continue
                idle = 0

                # 书籍介绍页：左滑进入正文
                if page.is_intro_page(screen):
                    log.info("当前在书籍介绍页，左滑进入正文")
                    if page.enter_from_intro(screen):
                        open_failures = 0
                        last_sig = None
                        stall = 0
                        continue
                    open_failures += 1
                    log.warning("从书籍介绍页进入正文失败（连续 %d/%d）",
                                open_failures, config.NOVEL_MAX_OPEN_FAILURES)
                    if open_failures >= config.NOVEL_MAX_OPEN_FAILURES:
                        return TaskResult.blocked(
                            "从书籍介绍页进入正文失败",
                            open_failures=open_failures, pages=pages)
                    timing.pause(2.0, 4.0)
                    continue

                # 频道页（例如被返回）：重新选一本进入正文
                if not page.is_reader(screen):
                    if not self._open_book(
                            page, screen, exclude=finished_books,
                            prefer_recent=prefer_recent):
                        if (getattr(page, "last_open_error", "")
                                == config.NOVEL_OPEN_NO_BOOK_REASON):
                            log.warning("小说频道找不到可以阅读的小说，"
                                        "结束「%s」", self.name)
                            return TaskResult.blocked(
                                config.NOVEL_OPEN_NO_BOOK_REASON,
                                pages=pages, books=books)
                        open_failures += 1
                        log.warning("未能打开小说（连续 %d/%d）",
                                    open_failures,
                                    config.NOVEL_MAX_OPEN_FAILURES)
                        if open_failures >= config.NOVEL_MAX_OPEN_FAILURES:
                            return TaskResult.blocked(
                                "连续未能打开小说",
                                open_failures=open_failures, pages=pages)
                        timing.pause(2.0, 4.0)
                        continue
                    open_failures = 0
                    books += 1
                    last_sig = None
                    stall = 0
                    log.info("▶ 第 %d 本小说", books)
                    continue

                # 翻页是否真的生效：正文指纹连续不变 → 被广告/覆盖层拦截
                sig = page.page_signature(screen)
                if sig is None:
                    last_sig = None
                    stall = 0
                elif last_sig is not None and sig == last_sig:
                    stall += 1
                    if stall >= config.NOVEL_PAGE_STALL_CONFIRM:
                        log.warning("连续 %d 次翻页正文没有变化，"
                                    "疑似被广告/覆盖层拦截", stall)
                        if page.ad_visible(screen):
                            page.dismiss_ad(screen)
                        else:
                            log.info("尝试按返回关闭覆盖层")
                            ctx.device.press_back()
                            time.sleep(1.5)
                        stall = 0
                        last_sig = None
                        continue
                else:
                    stall = 0
                last_sig = sig

                # 随机 5~10 秒后翻一页
                timing.pause(self.page_interval_min, self.page_interval_max,
                             "  %.1fs 后翻页")
                pages += 1
                action = page.turn_page(screen)
                # 留出翻页动画/新页面渲染时间，下一轮再判断正文指纹是否变化
                time.sleep(0.5)
                log.info("  翻第 %d 页（%s），本次已阅读 %.1f 分钟",
                         pages, action,
                         (time.monotonic() - session_started) / 60.0)
        finally:
            counters["pages"] = pages
            counters["books"] = books
            counters["ad_failures"] = ad_failures
            counters["open_failures"] = open_failures

    def finish(self, ctx) -> None:
        """收尾：领奖已在「今日阅读已完成」分支完成，这里只回到起点页。"""
        super().finish(ctx)

    # ---------- 选书 / 回频道 ----------
    @staticmethod
    def _open_book(page, screen=None, exclude=(), prefer_recent=True) -> bool:
        if prefer_recent:
            log.info("小说频道：优先从「最近阅读」选一本")
            if page.open_book(screen, prefer_recent=True, exclude=exclude):
                return True
            if (getattr(page, "last_open_error", "")
                    == config.NOVEL_OPEN_NO_BOOK_REASON):
                return False
            # 频道被下滑时「最近阅读」可能不在屏幕上：回顶后再试一次
            page.scroll_to_top()
            return page.open_book(prefer_recent=True, exclude=exclude)
        log.info("小说频道：往下翻找「推荐小说」随机选一本")
        return page.open_book(screen, prefer_recent=False, exclude=exclude)

    def _back_to_channel(self, ctx, page) -> bool:
        """退出阅读页/介绍页回到小说频道；中途退回任务中心则重新进入。"""
        for _ in range(3):
            if page.is_channel():
                return True
            if not page.is_novel_page():
                break
            log.info("返回小说频道")
            ctx.nav.step_out(ModuleId.NOVEL)
            time.sleep(1.5)
        if page.is_channel():
            return True
        if ctx.center.is_task_center() and self.start(ctx):
            return page.is_channel()
        return page.is_channel()
