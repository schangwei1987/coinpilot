# -*- coding: utf-8 -*-
"""小任务：看小说领金币。

流程
    任务中心「看小说领金币」→「领福利」→ 小说频道。默认只点
    「最近阅读」里的第一本；没有最近阅读时才回退「推荐小说 / 猜你喜欢」。
    进入阅读页后开始循环：

    1. 每 ``page_interval_min`` ~ ``page_interval_max`` 秒（默认 5~10 秒，
       随机）翻一页；
    2. 每翻一页前读一次金币进度（包含「金币」的文案，优先 ``X/Y`` 分数，
       其次紧挨「金币」的数字），与上一次比较；
    3. 金币增加 → 记录日志并清零「无变化」计数；
    4. 连续 ``no_progress_pages`` 页金币都没有变化 → 退出当前小说，
       回频道重新选一本（默认仍从最近阅读进入）；连续
       ``max_dead_books`` 次换不成 → 结束。

结束条件
    1. 页面出现「今日已完成 / 今日已达上限 / 明天再来」等提示 → 任务完成；
    2. 小说频道福利卡片的服务端阅读进度已完成：没有可领取的阶段（「已看
       N分钟…」），也没有下一阶段（「再看N分钟…」）→ 任务完成；
       有「再看N分钟」时，本次只读剩余分钟（加缓冲），读完回频道领奖并
       重新读取进度，重跑时天然只补剩余部分；
    3. 读不到服务端进度时先回顶频道 / 回滚福利轮播重试，连续多轮仍读不到
       才按 ``fallback_minutes`` 兜底；兜底期间读到进度会恢复按服务端进度走，
       兜底时长读完后仍读不到才结束；
    4. 总安全上限 ``max_minutes``（默认 0 = 不限）；
    5. 连续多轮阅读后服务端进度没有变化 → 结束；
    6. 调试参数 ``max_pages`` / ``max_books`` 达到上限；
    7. 连续多次离开小说页且无法重新进入。

页面识别、选书、翻页手势、退出都交给基础模块 ``NovelModule`` /
``NovelView``；本任务只负责节奏、阅读目标与金币进度判定。
"""
import logging
import time

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)


class WatchNovelTask(BaseTask):
    name = "看小说领金币"

    def __init__(self, max_minutes: float = None, max_pages: int = 0,
                 max_books: int = 0,
                 page_interval_min: float = None,
                 page_interval_max: float = None,
                 no_progress_pages: int = None,
                 max_dead_books: int = None,
                 max_ad_failures: int = None,
                 entry_scrolls: int = None,
                 max_idle: int = None,
                 fallback_minutes: float = None,
                 goal_buffer_minutes: float = None):
        """
        max_minutes: 总安全上限，累计阅读多少分钟后强制结束（0 = 不限）
        max_pages: 调试用，最多翻多少页后结束（0 = 按结束条件）
        max_books: 调试用，最多打开多少本小说后结束（0 = 按结束条件）
        page_interval_min / page_interval_max: 两次翻页之间的随机间隔（秒）
        no_progress_pages: 连续多少页金币进度无变化后换一本
        max_dead_books: 连续多少次打不开/换不成小说后结束
        max_ad_failures: 连续多少次关不掉阅读页广告后结束
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        max_idle: 连续多少次不在小说页后结束（中间会尝试重进）
        fallback_minutes: 读不到服务端阅读进度时的兜底阅读分钟数（0 = 不限）
        goal_buffer_minutes: 服务端剩余分钟之外额外多读的缓冲分钟数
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
        self.no_progress_pages = (config.NOVEL_NO_PROGRESS_PAGES
                                  if no_progress_pages is None
                                  else no_progress_pages)
        self.max_dead_books = (config.NOVEL_MAX_DEAD_BOOKS
                               if max_dead_books is None else max_dead_books)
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
        if self.page_interval_min > self.page_interval_max:
            self.page_interval_min, self.page_interval_max = (
                self.page_interval_max, self.page_interval_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.NOVEL)
        if page.is_novel_page():
            screen = page.snapshot()
            if page.is_channel(screen):
                progress = page.settle_reading_progress(screen)
                if progress.done:
                    log.info("小说频道已无待领取阶段和下一阶段，"
                             "今日阅读里程碑已完成，跳过")
                    return False
            if page.finished(screen):
                log.info("页面提示今日小说任务已完成，将检查待领取福利")
            return True
        if not ctx.center.is_task_center():
            return False
        # 任务中心列表很长且入口可能在屏幕外；这里只确认在任务中心，
        # 具体入口由 start() 回顶后逐屏查找（找不到会返回 False）。
        return True

    def is_done(self, ctx) -> bool | None:
        """频道页读到服务端进度完成时返回 True；其余无法可靠判断。"""
        page = ctx.nav.view(ModuleId.NOVEL)
        if page.is_novel_page():
            screen = page.snapshot()
            if page.is_channel(screen):
                progress = page.settle_reading_progress(screen)
                if progress.seen:
                    return progress.done
            return page.finished(screen)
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
            return True
        log.warning("点击后未识别到小说页")
        return False

    @staticmethod
    def _same_progress(prev, cur) -> bool:
        """两轮阅读后的服务端进度是否完全一致（用于停滞保护）。"""
        if prev is None or cur is None:
            return False
        return (prev.accumulated_minutes == cur.accumulated_minutes
                and prev.remaining_minutes == cur.remaining_minutes
                and prev.claimable == cur.claimable)

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.NOVEL)
        started = time.monotonic()
        limit = self.max_minutes * 60.0 if self.max_minutes else 0.0

        pages = 0
        books = 0
        idle = 0
        dead_books = 0
        no_progress = 0
        missing_coin = 0
        ad_failures = 0
        last_coin = None
        last_sig = None
        stall = 0

        # ---- 服务端阅读进度驱动的本次目标 ----
        goal_seconds = None
        session_started = None
        session_completed = False
        fallback_used = False
        miss_cycles = 0
        stalled_cycles = 0
        last_progress = None
        ever_seen_progress = False

        # 从阅读页/介绍页开始时先回频道读服务端进度，避免重复阅读
        if page.is_novel_page() and not page.is_channel():
            if self._back_to_channel(ctx, page):
                log.info("已回到小说频道读取服务端阅读进度")
            else:
                log.warning("无法回到小说频道，按兜底 %.1f 分钟阅读",
                            self.fallback_minutes)
                fallback_used = True
                goal_seconds = (self.fallback_minutes * 60.0
                                if self.fallback_minutes else None)
                session_started = time.monotonic()

        while True:
            task_progress(ctx, "小说翻页")
            now = time.monotonic()
            elapsed = now - started
            if limit and elapsed >= limit:
                log.info("累计阅读 %.1f 分钟，达到 %.1f 分钟安全上限，结束「%s」",
                         elapsed / 60.0, self.max_minutes, self.name)
                return TaskResult.limited("达到阅读时长上限",
                                          minutes=round(elapsed / 60.0, 1))
            if self.max_pages and pages >= self.max_pages:
                log.info("达到调试上限 %d 页，结束「%s」", self.max_pages, self.name)
                return TaskResult.limited("达到调试上限", pages=pages)
            if self.max_books and books >= self.max_books:
                log.info("达到调试上限 %d 本小说，结束「%s」",
                         self.max_books, self.name)
                return TaskResult.limited("达到调试上限", books=books)

            screen = page.snapshot()

            if page.finished(screen):
                log.info("页面出现「%s」，今日小说任务完成，结束「%s」",
                         page.end_hint(screen) or "任务完成", self.name)
                return TaskResult.done("页面提示任务完成", pages=pages,
                                       books=books)

            # ---- 阅读页广告覆盖层：中间大面积广告会吞掉左滑翻页 ----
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
                    log.warning("连续 %d 次关不掉广告，结束「%s」",
                                ad_failures, self.name)
                    return TaskResult.blocked(
                        "连续无法关闭阅读页广告",
                        ad_failures=ad_failures, pages=pages, books=books)
                time.sleep(2.0)
                continue
            ad_failures = 0

            # ---- 不在小说页：可能是阅读页里的广告/转场，先确认再恢复 ----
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
                    log.warning("重新进入小说页失败，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "重新进入小说页失败", idle=idle, pages=pages)
                if idle >= config.NOVEL_LEFT_CONFIRM + self.max_idle:
                    log.warning("连续 %d 次不在小说页，尝试重新进入", idle)
                    if self.start(ctx):
                        idle = 0
                        continue
                    log.warning("重新进入小说页失败，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "连续不在小说页且重新进入失败",
                        idle=idle, pages=pages)
                log.info("当前不是小说页（%d），按返回恢复阅读",
                         idle)
                ctx.device.press_back()
                time.sleep(1.5)
                continue
            idle = 0

            # ---- 书籍介绍页：左滑进入正文（不再重复点书） ----
            if page.is_intro_page(screen):
                log.info("当前在书籍介绍页，左滑进入正文")
                if page.enter_from_intro(screen):
                    dead_books = 0
                    last_coin = None
                    no_progress = 0
                    missing_coin = 0
                    last_sig = None
                    stall = 0
                    continue
                dead_books += 1
                log.warning("从书籍介绍页进入正文失败（连续 %d/%d）",
                            dead_books, self.max_dead_books)
                if dead_books >= self.max_dead_books:
                    return TaskResult.blocked(
                        "从书籍介绍页进入正文失败",
                        dead_books=dead_books, pages=pages)
                timing.pause(2.0, 4.0)
                continue

            # ---- 频道页：读服务端进度 → 领奖 → 计算本次目标 → 开书 ----
            if not page.is_reader(screen):
                progress = page.settle_reading_progress(screen)
                for _ in range(3):
                    if not progress.claimable:
                        break
                    log.info("小说频道发现可领取的阅读奖励：%s",
                             "、".join(progress.claimable))
                    page.claim_ready_rewards()
                    screen = page.snapshot()
                    if not page.is_channel(screen):
                        break
                    progress = page.settle_reading_progress(screen)
                if not page.is_channel(screen):
                    continue
                if progress.claimable:
                    return TaskResult.blocked(
                        "阅读奖励点击后仍显示可领取",
                        claimable=list(progress.claimable),
                        pages=pages, books=books)

                if progress.seen:
                    ever_seen_progress = True
                    miss_cycles = 0
                    fallback_used = False
                    if session_completed:
                        if self._same_progress(last_progress, progress):
                            stalled_cycles += 1
                        else:
                            stalled_cycles = 0
                        if (stalled_cycles
                                >= config.NOVEL_PROGRESS_MAX_STALLED_CYCLES):
                            log.warning(
                                "连续 %d 轮阅读后服务端进度没有变化"
                                "（已看=%s，再看=%s），结束「%s」",
                                stalled_cycles,
                                progress.accumulated_minutes,
                                progress.remaining_minutes, self.name)
                            return TaskResult.limited(
                                "阅读进度连续多轮未推进",
                                accumulated=progress.accumulated_minutes,
                                remaining=progress.remaining_minutes,
                                pages=pages, books=books)
                    session_completed = False
                    last_progress = progress
                    if progress.done:
                        log.info("小说频道已无待领取阶段和下一阶段"
                                 "（已看 %s 分钟），今日阅读里程碑完成，"
                                 "结束「%s」",
                                 progress.accumulated_minutes, self.name)
                        return TaskResult.done(
                            "今日阅读里程碑已完成",
                            accumulated=progress.accumulated_minutes,
                            pages=pages, books=books)
                    if progress.remaining_minutes is None:
                        return TaskResult.blocked(
                            "阅读进度缺少剩余分钟",
                            accumulated=progress.accumulated_minutes,
                            claimable=list(progress.claimable),
                            pages=pages, books=books)
                    goal_seconds = (
                        progress.remaining_minutes * 60.0
                        + self.goal_buffer_minutes * 60.0)
                    log.info("服务端阅读进度：已看 %s 分钟，距下一阶段还差 "
                             "%d 分钟；本次阅读目标 %.1f 分钟",
                             progress.accumulated_minutes
                             if progress.accumulated_minutes is not None
                             else "?",
                             progress.remaining_minutes,
                             goal_seconds / 60.0)
                else:
                    if ever_seen_progress and session_completed:
                        log.info("阅读福利卡片已消失（此前进度已完成），"
                                 "视为今日阅读里程碑完成，结束「%s」", self.name)
                        return TaskResult.done(
                            "今日阅读里程碑已完成（福利卡片已消失）",
                            pages=pages, books=books)
                    miss_cycles += 1
                    if fallback_used and session_completed:
                        log.warning("仍读不到服务端阅读进度，按兜底时长结束"
                                    "「%s」", self.name)
                        return TaskResult.limited(
                            "读不到阅读进度，按兜底时长结束",
                            pages=pages, books=books)
                    if miss_cycles >= config.NOVEL_PROGRESS_MISS_CYCLES:
                        if not fallback_used:
                            fallback_used = True
                            log.info("连续 %d 轮未读到服务端阅读进度，"
                                     "按兜底 %.1f 分钟阅读",
                                     miss_cycles, self.fallback_minutes)
                        else:
                            log.info("兜底阅读期间仍读不到服务端阅读进度，"
                                     "继续按兜底 %.1f 分钟阅读",
                                     self.fallback_minutes)
                        goal_seconds = (self.fallback_minutes * 60.0
                                        if self.fallback_minutes else None)
                    else:
                        goal_seconds = (
                            config.NOVEL_PROGRESS_PROBE_MINUTES * 60.0)
                        log.info("未读到服务端阅读进度（连续 %d/%d 轮），"
                                 "先读 %.1f 分钟后再核对",
                                 miss_cycles,
                                 config.NOVEL_PROGRESS_MISS_CYCLES,
                                 config.NOVEL_PROGRESS_PROBE_MINUTES)

                if not self._open_book(page, screen):
                    dead_books += 1
                    log.warning("未能打开小说（连续 %d/%d）",
                                dead_books, self.max_dead_books)
                    if dead_books >= self.max_dead_books:
                        return TaskResult.blocked(
                            "连续未能打开小说", dead_books=dead_books,
                            pages=pages)
                    timing.pause(2.0, 4.0)
                    continue
                dead_books = 0
                books += 1
                last_coin = None
                no_progress = 0
                missing_coin = 0
                last_sig = None
                stall = 0
                session_completed = False
                session_started = time.monotonic()
                log.info("▶ 第 %d 本小说（已阅读 %.1f 分钟）",
                         books, elapsed / 60.0)
                continue

            # ---- 本次阅读目标达到：回频道核对服务端进度并领奖 ----
            if (goal_seconds and session_started is not None
                    and now - session_started >= goal_seconds):
                log.info("本次已阅读 %.1f 分钟，达到目标 %.1f 分钟，"
                         "回小说频道核对进度",
                         (now - session_started) / 60.0,
                         goal_seconds / 60.0)
                if not self._back_to_channel(ctx, page):
                    return TaskResult.blocked(
                        "阅读目标完成但无法回到小说频道",
                        pages=pages, books=books)
                session_completed = True
                session_started = None
                goal_seconds = None
                last_coin = None
                no_progress = 0
                missing_coin = 0
                last_sig = None
                stall = 0
                continue

            # ---- 翻页是否真的生效：正文指纹连续不变 → 被广告/覆盖层拦截 ----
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

            # ---- 阅读页：监测金币进度 ----
            coin, detail = page.coin_state(screen)
            if coin is None:
                missing_coin += 1
                if (missing_coin == 1
                        or missing_coin % config.NOVEL_COIN_MISSING_WARN_PAGES
                        == 0):
                    log.info("  未读取到金币进度（连续 %d 页），继续阅读",
                             missing_coin)
            else:
                missing_coin = 0
                if last_coin is None:
                    log.info("  初始金币进度：%s", detail or coin)
                    last_coin = coin
                elif coin > last_coin:
                    log.info("  金币进度 %s → %s（%s）", last_coin, coin, detail)
                    last_coin = coin
                    no_progress = 0
                elif coin == last_coin:
                    no_progress += 1
                else:
                    log.info("  金币进度重置 %s → %s（%s）",
                             last_coin, coin, detail)
                    last_coin = coin
                    no_progress = 0

            # ---- 随机 5~10 秒后翻一页 ----
            timing.pause(self.page_interval_min, self.page_interval_max,
                         "  %.1fs 后翻页")
            pages += 1
            action = page.turn_page(screen)
            # 留出翻页动画/新页面渲染时间，下一轮再判断正文指纹是否变化
            time.sleep(0.5)
            log.info("  翻第 %d 页（%s），今日已阅读 %.1f 分钟",
                     pages, action, (time.monotonic() - started) / 60.0)

            if no_progress >= self.no_progress_pages:
                log.warning("连续 %d 页金币进度没有变化，换一本小说", no_progress)
                if not self._switch_book(ctx, page):
                    dead_books += 1
                    log.warning("换书失败（连续 %d/%d）",
                                dead_books, self.max_dead_books)
                    if dead_books >= self.max_dead_books:
                        return TaskResult.blocked(
                            "连续换书失败", dead_books=dead_books,
                            pages=pages, books=books)
                else:
                    dead_books = 0
                    books += 1
                    no_progress = 0
                    last_coin = None
                    missing_coin = 0
                    last_sig = None
                    stall = 0
                    log.info("▶ 已换到第 %d 本小说", books)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.NOVEL)
        try:
            if page is not None and page.is_novel_page():
                for _ in range(3):
                    screen = page.snapshot()
                    if page.is_channel(screen):
                        page.claim_ready_rewards()
                        break
                    if not page.is_novel_page(screen):
                        log.warning("收尾时无法确认小说频道，跳过福利领取")
                        break
                    log.info("收尾：从阅读页返回小说频道")
                    ctx.nav.step_out(ModuleId.NOVEL)
                    time.sleep(1.2)
                else:
                    log.warning("多次返回后仍未到小说频道，跳过福利领取")
        finally:
            super().finish(ctx)

    # ---------- 选书 / 换书 ----------
    @staticmethod
    def _open_book(page, screen=None) -> bool:
        # 读进度时可能回顶/回滚过轮播，旧快照的坐标已不可信，这里重新抓一帧
        screen = page.snapshot()
        log.info("小说频道：从「最近阅读」或「推荐小说」选一本")
        return page.open_book(screen)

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

    def _switch_book(self, ctx, page) -> bool:
        """退出当前阅读页，回到频道后重新选一本。

        先对当前阅读页执行一步模块退出；如果一路退到了任务中心，
        再复用 ``start()`` 重新进入小说频道。
        """
        for _ in range(3):
            if not page.is_reader():
                break
            log.info("退出当前小说，返回频道换书")
            ctx.nav.step_out(ModuleId.NOVEL)
            time.sleep(1.5)

        if page.is_reader():
            return False
        if page.is_novel_page():
            return page.open_book()
        # 可能已经退回任务中心：重新进入小说频道后再选书
        if not self.start(ctx):
            return False
        if not page.is_novel_page():
            return False
        return page.open_book()
