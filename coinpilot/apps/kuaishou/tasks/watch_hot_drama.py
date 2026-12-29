# -*- coding: utf-8 -*-
"""小任务：看热门短剧得海量金币。

入口
    任务中心「日常任务」行 ``看热门短剧得海量金币`` + 右侧 ``去观看``，
    行描述形如 ``看20分钟必得600金币 0 /5``。点击后有时直接进入
    ``PhotoDetailActivity`` 短剧信息流，有时先播一条奖励视频
    （``AwardVideoPlayActivity``）；任务会等广告领取完成后重试入口。

计时与进度
    - 左上角是 ``mm:ss`` 倒计时控件（没有「看短剧」文案，那是另一个
      任务的控件）；金币奖励周期**不是固定 5 分钟**，实测依次出现过
      05:00、05:00、09:56 的重置，因此不能按「重置次数」算进度；
    - 任务行 ``X/5`` 是「累计观看 20 分钟 +1、每日 5 次」的进度；
      20 分钟进度是服务端跨会话累计的，中途离开不会丢；
    - 20 分钟累计完成后，左上角倒计时会变成「已完成」；任务据此退出到
      任务中心核对 ``X/5``，未满则重新进入做下一次。

页面行为
    - 短剧单集约 1 分半~2 分钟，播完会自动切下一集，倒计时跨集连续；
    - 播到「已是最后一集」后画面停帧、倒计时暂停；上滑换一条短剧后
      倒计时继续，且**不会清零**；
    - 5 分钟周期的倒计时逐秒走；10 分钟周期可能一分钟才跳一次，所以
      普通停帧阈值放宽到 90 秒，最后一集由「已是最后一集」快速确认。

结束条件
    1. 任务行 ``X/Y`` 达到 ``X >= Y``（主结束条件）；
    2. 今日已完成但任务行不再显示 ``X/Y``（描述变成「明日再来必得金币」）：
       - ``_verify()`` 找不到 ``X/Y`` 但命中完成提示 → 视为今日已完成；
       - 点击标题进不去短剧页且 ``X/Y`` 已消失 → 抛
         ``TaskUnavailableError("今日已完成")``，框架按 UNAVAILABLE 收尾，
         不再走恢复重启；
    3. 调试参数 ``max_minutes`` / ``max_points`` 达到上限；
    4. 连续 ``max_dead`` 次停帧/恢复失败（安全阀）。
"""
import logging
import time

from .. import spec as config
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                           task_progress)

log = logging.getLogger(__name__)


class WatchHotDramaTask(BaseTask):
    name = "看热门短剧得海量金币"

    def __init__(self, max_minutes: float = None, max_points: int = 0,
                 sample_interval: float = None,
                 stall_seconds: float = None,
                 max_dead: int = None,
                 entry_scrolls: int = None,
                 entry_attempts: int = None,
                 minutes_per_point: float = None,
                 ad_skip_wait: float = None):
        """
        max_minutes: 调试用累计观看上限（分钟，0 = 不限，直到 X/Y 满）
        max_points: 调试用，最多完成几次 20 分钟进度（0 = 按结束条件）
        sample_interval: 倒计时采样间隔（秒）
        stall_seconds: 倒计时多少秒不动判定停帧
        max_dead: 连续停帧/恢复失败多少次后结束
        entry_scrolls: 任务中心入口最多下滑查找屏数
        entry_attempts: 入口先播奖励视频时最多重试几次
        minutes_per_point: 每累计观看多少分钟计 1 次进度（默认 20）
        ad_skip_wait: 倒计时消失且命中广告时等待秒数
        """
        self.max_minutes = (config.HOT_DRAMA_MAX_MINUTES
                            if max_minutes is None else max_minutes)
        self.max_points = max_points
        self.sample_interval = (
            config.HOT_DRAMA_SAMPLE_INTERVAL
            if sample_interval is None else sample_interval)
        self.stall_seconds = (config.HOT_DRAMA_STALL_SECONDS
                              if stall_seconds is None else stall_seconds)
        self.max_dead = (config.HOT_DRAMA_MAX_DEAD
                         if max_dead is None else max_dead)
        self.entry_scrolls = (config.HOT_DRAMA_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.entry_attempts = (config.HOT_DRAMA_ENTRY_ATTEMPTS
                               if entry_attempts is None else entry_attempts)
        self.minutes_per_point = (
            config.HOT_DRAMA_MINUTES_PER_POINT
            if minutes_per_point is None else minutes_per_point)
        self.ad_skip_wait = (config.HOT_DRAMA_AD_SKIP_WAIT
                             if ad_skip_wait is None else ad_skip_wait)
        # start() 读到的进入前进度；run() 直接用，避免重复读任务中心
        self._initial_progress = None
        self._stop_result = None

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.is_hot_page() or page.hot_completed():
            return True
        if not ctx.center.is_task_center():
            return False

        progress = ctx.center.daily_task_progress(config.HOT_DRAMA_TASK_TITLE)
        if progress is not None and progress[0] >= progress[1]:
            log.info("「%s」今日已完成 %d/%d，跳过",
                     config.HOT_DRAMA_TASK_TITLE, *progress)
            return TaskResult.done(
                "今日已完成", code="done.already_done",
                progress=list(progress))
        if self._row_done(ctx, scrolls=0):
            log.info("「%s」任务行显示已完成（进度消失/明日再来），跳过",
                     config.HOT_DRAMA_TASK_TITLE)
            return TaskResult.done(
                "今日已完成", code="done.already_done",
                title=config.HOT_DRAMA_TASK_TITLE)

        rows = ctx.center.find_task_rows(
            "watch-hot-drama", screen=ctx.nav.snapshot())
        if rows:
            return True

        # 列表懒加载，入口可能在屏幕外；交给 start() 回顶后查找
        return True

    def is_done(self, ctx) -> bool | None:
        """任务中心行 X/Y 满或显示完成提示时视为今天已完成。"""
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.daily_task_progress(config.HOT_DRAMA_TASK_TITLE)
        if progress is not None:
            return progress[0] >= progress[1]
        done = self._row_done(ctx, scrolls=0)
        if done:
            return True
        return None

    def start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        for attempt in range(1, self.entry_attempts + 1):
            if page.is_hot_page() or page.hot_completed():
                return True
            if not ctx.center.ensure():
                return False
            # 任务中心可能被「请选择宝箱奖励」等弹窗挡住（关闭按钮是
            # 「关闭弹窗」），先关掉再找入口。
            self._dismiss_blockers(ctx)

            try:
                entry = self._require_entry(ctx)
            except TaskUnavailableError as e:
                if e.reason == "今日已完成":
                    return TaskResult.done(
                        e.reason, code="done.already_done", **e.evidence)
                raise
            if entry is None:
                return False

            # 找到入口后重新读一次进度：可能刚好已完成
            self._initial_progress = ctx.center.daily_task_progress(
                config.HOT_DRAMA_TASK_TITLE)
            if (self._initial_progress is not None
                    and self._initial_progress[0] >= self._initial_progress[1]):
                log.info("「%s」今日已完成 %d/%d，跳过",
                         config.HOT_DRAMA_TASK_TITLE, *self._initial_progress)
                ctx.center.scroll_to_top()
                return TaskResult.done(
                    "今日已完成", code="done.already_done",
                    title=config.HOT_DRAMA_TASK_TITLE,
                    progress=list(self._initial_progress))
            row_total = (self._initial_progress[1]
                         if self._initial_progress is not None
                         else config.HOT_DRAMA_DEFAULT_TOTAL)

            log.info("点击「%s」标题（按钮=%r）@ %s（第 %d/%d 次）",
                     entry.display_name, entry.button_text,
                     entry.title_click_bounds,
                     attempt, self.entry_attempts)
            ctx.device.click_bounds(entry.title_click_bounds)

            outcome = self._wait_entry(ctx, page)
            if outcome == "page":
                log.info("已进入热门短剧页（左上角倒计时 %.0f 秒）",
                         page.hot_countdown() or 0)
                return True
            if outcome == "left":
                log.warning("未识别到倒计时，但已离开任务中心，交由任务主循环处理")
                return True
            # outcome == "ad" 或 "timeout"：继续下一次尝试
            if outcome == "ad":
                self._consume_entry_ad(ctx)
                continue

            # 点击标题进不去且行 X/Y 已消失：任务完成后快手把描述改成
            # 「明日再来必得金币」（无 X/Y），按钮虽可点击但点了不进页面。
            # 有完成提示立即判定完成；没有提示时重试到上限再判定。
            if outcome == "timeout" and ctx.center.is_task_center():
                progress_now = ctx.center.daily_task_progress(
                    config.HOT_DRAMA_TASK_TITLE)
                if progress_now is not None:
                    continue
                if self._row_done(ctx, scrolls=0) or attempt >= self.entry_attempts:
                    log.info("「%s」点击 %d 次未进入且任务行 X/Y 消失，"
                             "视为今日已完成", config.HOT_DRAMA_TASK_TITLE,
                             attempt)
                    ctx.center.scroll_to_top()
                    return TaskResult.done(
                        "今日已完成", code="done.already_done",
                        title=config.HOT_DRAMA_TASK_TITLE,
                        progress=[row_total, row_total])

        log.warning("连续 %d 次入口都未进入热门短剧页，结束启动",
                    self.entry_attempts)
        return False

    def _require_entry(self, ctx):
        """定位任务入口；入口行缺失但进度已满时按「今日已完成」处理。

        任务完成后快手可能把任务行改名或从列表移除，标题规则匹配不到；
        此时再用宽松的进度解析兜底确认 X/Y，避免把已完成误报成
        「未找到任务入口」。
        """
        try:
            return require_task_entry(
                ctx, "watch-hot-drama", config.HOT_DRAMA_TASK_TITLE,
                scrolls=self.entry_scrolls)
        except TaskUnavailableError:
            progress = ctx.center.find_task_progress(
                config.HOT_DRAMA_TASK_TITLE, scrolls=self.entry_scrolls)
            if progress is not None and progress[0] >= progress[1]:
                log.info("「%s」今日已完成 %d/%d，跳过",
                         config.HOT_DRAMA_TASK_TITLE, *progress)
                raise TaskUnavailableError(
                    "今日已完成",
                    {"title": config.HOT_DRAMA_TASK_TITLE,
                     "progress": list(progress)}) from None
            if progress is None and self._row_done(
                    ctx, scrolls=self.entry_scrolls):
                log.info("「%s」任务行进度消失且显示完成提示，视为今日已完成",
                         config.HOT_DRAMA_TASK_TITLE)
                raise TaskUnavailableError(
                    "今日已完成",
                    {"title": config.HOT_DRAMA_TASK_TITLE}) from None
            raise

    def _wait_entry(self, ctx, page) -> str:
        """点击后等待：page / left / ad / timeout。"""
        deadline = time.monotonic() + config.HOT_DRAMA_ENTER_TIMEOUT
        while time.monotonic() < deadline:
            screen = page.snapshot()
            if page.is_hot_page(screen) or page.hot_completed(screen):
                return "page"
            pkg, activity = ctx.device.app_current()
            if config.AD_ACTIVITY_HINT in activity:
                log.info("入口先播放奖励视频（%s）", activity.split(".")[-1])
                return "ad"
            time.sleep(0.5)
        if not ctx.center.is_task_center():
            return "left"
        return "timeout"

    def _consume_entry_ad(self, ctx) -> None:
        """等入口奖励视频领取完成，退出广告，回到任务中心。"""
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        log.info("等待入口奖励视频领取完成（最多 %.0f 秒）",
                 config.HOT_DRAMA_ENTRY_AD_WAIT)
        ad.countdown.wait_claimed(timeout=config.HOT_DRAMA_ENTRY_AD_WAIT,
                                  interval=2.0)
        # 返回 + 「再看1个」close_view；再确保回到任务中心
        ctx.nav.step_out(ModuleId.AD_VIDEO)
        time.sleep(1.0)
        ctx.nav.ensure(ModuleId.TASK_CENTER)

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        done, row_total = self._initial_progress or (
            0, config.HOT_DRAMA_DEFAULT_TOTAL)
        target_points = (min(row_total, done + self.max_points)
                         if self.max_points else row_total)
        if done >= target_points:
            log.info("「%s」今日已完成 %d/%d，无需观看",
                     config.HOT_DRAMA_TASK_TITLE, done, row_total)
            return TaskResult.done("今日已完成", code="done.already_done",
                                   done=done, total=row_total)

        started = time.monotonic()
        limit = self.max_minutes * 60.0 if self.max_minutes else 0.0

        while done < target_points:
            if limit and time.monotonic() - started >= limit:
                log.info("累计观看 %.1f 分钟，达到调试上限 %.1f 分钟，结束「%s」",
                         (time.monotonic() - started) / 60.0,
                         self.max_minutes, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", done=done,
                                          total=row_total)
            self._stop_result = None
            remaining = target_points - done
            target_seconds = remaining * self.minutes_per_point * 60.0
            if not self._watch_one_point(ctx, page, target_seconds, limit,
                                         started):
                return self._stop_result or TaskResult.blocked(
                    "热门短剧观看中断", done=done, total=row_total)

            progress = self._verify(ctx)
            if progress is None:
                # X/Y 读不到且行描述没有明确完成提示：点击入口兜底验证。
                # 进不去且 X/Y 消失时 start() 抛 TaskUnavailableError(今日已完成)，
                # 由框架按 UNAVAILABLE 收尾（不触发恢复）；进得去则继续看。
                log.info("任务中心未读到进度，点击入口确认任务状态")
                started = self.start(ctx)
                if isinstance(started, TaskResult):
                    return started
                if started:
                    done, row_total = self._initial_progress or (done, row_total)
                    log.info("仍能进入热门短剧页，当前 %d/%d，继续观看",
                             done, row_total)
                    continue
                log.warning("无法读取「%s」进度，结束「%s」",
                            config.HOT_DRAMA_TASK_TITLE, self.name)
                return TaskResult.blocked(
                    "无法读取热门短剧任务进度", done=done, total=row_total)
            done, row_total = progress
            if done >= target_points or done >= row_total:
                log.info("「%s」进度 %d/%d，任务完成，结束「%s」",
                         config.HOT_DRAMA_TASK_TITLE, done, row_total, self.name)
                return TaskResult.done("热门短剧任务完成",
                                       code="done.completed",
                                       done=done, total=row_total)
            # 未达到目标：重新进入任务页做下一次
            self._initial_progress = (done, row_total)
            log.info("当前 %d/%d，继续下一次 %s 分钟",
                     done, row_total, self.minutes_per_point)
            started = self.start(ctx)
            if isinstance(started, TaskResult):
                return started
            if not started:
                log.warning("重新进入热门短剧页失败，结束「%s」", self.name)
                return TaskResult.blocked(
                    "重新进入热门短剧页失败", done=done, total=row_total)

    def _watch_one_point(self, ctx, page, target_seconds, limit,
                         started) -> bool:
        """观看直到累计 target_seconds（或出现「已完成」）；返回是否正常结束。"""
        watched = 0.0
        resets = 0
        last = None
        last_tick = None
        last_change = time.monotonic()
        missing = 0
        dead = 0
        log.info("本次目标：累计观看 %.1f 分钟", target_seconds / 60.0)

        while True:
            task_progress(ctx, "热门短剧倒计时")
            if limit and time.monotonic() - started >= limit:
                log.info("累计观看 %.1f 分钟，达到调试上限 %.1f 分钟，结束",
                         (time.monotonic() - started) / 60.0, self.max_minutes)
                self._stop_result = TaskResult.limited(
                    "达到调试上限", code="limit.cap")
                return False

            screen = page.snapshot()
            if page.hot_completed(screen):
                log.info("左上角显示「已完成」，本次 20 分钟进度完成")
                return True

            rem = page.hot_countdown(screen)
            if rem is None:
                missing += 1
                if missing < config.HOT_DRAMA_LEFT_CONFIRM:
                    time.sleep(1.0)
                    continue
                log.info("连续 %d 次读不到倒计时，尝试恢复", missing)
                recovered = self._recover(ctx, page, screen)
                if isinstance(recovered, TaskResult):
                    self._stop_result = recovered
                    return False
                if recovered:
                    missing = 0
                    dead = 0
                    last = None
                    last_tick = None
                    last_change = time.monotonic()
                else:
                    dead += 1
                    log.warning("恢复失败（连续 %d/%d）", dead, self.max_dead)
                    if dead >= self.max_dead:
                        log.info("连续 %d 次恢复失败，结束「%s」",
                                 dead, self.name)
                        self._stop_result = TaskResult.blocked(
                            "连续恢复失败", dead=dead)
                        return False
                    time.sleep(1.0)
                continue
            missing = 0

            now = time.monotonic()
            reset = self._is_reset(last, rem)
            if last_tick is not None and (reset or (last is not None and rem < last)):
                # 只在倒计时真正在走时累计观看时长；停帧/页面缺失不计
                watched += min(now - last_tick, self.sample_interval * 3)
            last_tick = now

            if reset:
                resets += 1
                log.info("▶ 第 %d 次金币周期重置（倒计时 %02d:%02d，"
                         "累计观看 %.1f 分钟）", resets, rem // 60, rem % 60,
                         watched / 60.0)
            if last != rem:
                last_change = now
            if last is not None and rem < last:
                dead = 0
            last = rem

            if watched >= target_seconds:
                log.info("累计观看 %.1f 分钟，核对任务行进度",
                         watched / 60.0)
                return True

            # 00:00 附近即将重置，不要误判成停帧去上滑
            stalled = (rem > 2
                       and now - last_change >= self.stall_seconds)
            last_episode = page.last_episode(screen)
            if stalled or (rem > 2 and last_episode and
                           now - last_change >= config.HOT_DRAMA_STALL_CONFIRM):
                reason = "最后一集停帧" if last_episode else "倒计时停滞"
                log.info("  %s（倒计时 %02d:%02d），上滑换一条短剧",
                         reason, rem // 60, rem % 60)
                if page.has_share_panel(screen):
                    page.dismiss_share_panel()
                ctx.device.swipe_up()
                time.sleep(1.5)
                last = None
                last_tick = None
                last_change = time.monotonic()
                dead += 1
                if dead >= self.max_dead:
                    log.info("连续 %d 次停帧且无法恢复，结束「%s」",
                             dead, self.name)
                    self._stop_result = TaskResult.blocked(
                        "倒计时长时间停帧且无法恢复", dead=dead)
                    return False
                continue

            time.sleep(self.sample_interval)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page is not None and page.is_hot_page():
            log.info("收尾：从热门短剧页退出")
        super().finish(ctx)

    # ---------- 判定 ----------
    @staticmethod
    def _is_reset(last, rem) -> bool:
        """倒计时是否刚归零并重置（而不是正常的逐秒下降）。"""
        if last is None:
            return False
        # 实测 00:0x → 04:5x/09:5x；也兼容跳变较大的情况
        return (last <= 60 and rem >= 240) or rem > last + 120

    def _dismiss_blockers(self, ctx) -> None:
        """关掉任务中心上挡路的弹窗（规则表优先，未命中再按关闭文案兜底）。"""
        overlays = getattr(ctx.nav, "overlays", None)
        guard = (getattr(overlays, "task_center_popups", None)
                 if overlays is not None else None)
        if guard is not None:
            try:
                guard.clear(settle=0.0, visual=False)
                if guard.last_cleared_count:
                    log.info("已按规则关闭任务中心挡路弹窗（%s）",
                             guard.last_cleared[0])
                    return
            except Exception as e:
                log.debug("按规则关闭任务中心弹窗失败（忽略）: %s", e)
        try:
            ctx.nav.overlays.close_button.dismiss(
                kinds=("label",), timeout=2.0)
        except Exception as e:
            log.debug("关闭任务中心弹窗失败（忽略）: %s", e)

    def _row_done(self, ctx, *, scrolls: int = 0) -> bool:
        """读取任务行是否显示完成提示（X/Y 消失 + 明日再来等）。"""
        title = config.HOT_DRAMA_TASK_TITLE
        center = ctx.center
        find_done = getattr(center, "find_task_done", None)
        if find_done is not None and scrolls > 0:
            try:
                return bool(find_done(title, scrolls=scrolls))
            except Exception as e:
                log.debug("滚动查找任务完成提示失败（忽略）: %s", e)
                return False
        read_done = getattr(center, "daily_task_done", None)
        if read_done is not None:
            try:
                return bool(read_done(title))
            except Exception as e:
                log.debug("读取任务完成提示失败（忽略）: %s", e)
        return False

    def _verify(self, ctx):
        """退出到任务中心，滚动查找任务行并读取 X/Y。

        找不到 X/Y 时，若行描述含「明日再来」等完成提示，返回
        ``(total, total)`` 视为今日已完成；否则返回 None。
        """
        log.info("本轮结束，退出到任务中心核对进度")
        if not ctx.nav.ensure(ModuleId.TASK_CENTER):
            return None
        self._dismiss_blockers(ctx)
        progress = ctx.center.find_task_progress(
            config.HOT_DRAMA_TASK_TITLE, scrolls=self.entry_scrolls)
        if progress is not None:
            return progress

        # X/Y 消失且行描述含完成提示 → 今日已完成
        if self._row_done(ctx, scrolls=self.entry_scrolls):
            total = (self._initial_progress[1] if self._initial_progress
                     else config.HOT_DRAMA_DEFAULT_TOTAL)
            log.info("任务行已无 X/Y 且显示完成提示，「%s」今日已完成 %d/%d",
                     config.HOT_DRAMA_TASK_TITLE, total, total)
            return (total, total)

        log.warning("任务中心未读到「%s」的进度",
                    config.HOT_DRAMA_TASK_TITLE)
        return None

    # ---------- 恢复 ----------
    def _recover(self, ctx, page, screen):
        """倒计时不见了：关闭分享浮层 / 跳过广告 / 重新进入任务。

        返回 bool；重新进入时若 start() 判定今日已完成，返回该 TaskResult。
        """
        if page.has_share_panel(screen):
            log.info("  关闭「分享给朋友」浮层")
            page.dismiss_share_panel()
            return True

        if page.is_ad(screen):
            log.info("  检测到广告，等待 %.0f 秒后尝试上滑跳过",
                     self.ad_skip_wait)
            time.sleep(self.ad_skip_wait)
            if config.AD_ACTIVITY_HINT in getattr(screen, "activity", ""):
                ctx.nav.step_out(ModuleId.AD_VIDEO)
            else:
                ctx.device.swipe_up()
            time.sleep(1.5)
            return True

        if ctx.center.is_task_center():
            log.info("  已回到任务中心，重新进入")
            result = self.start(ctx)
            return result if isinstance(result, TaskResult) else bool(result)

        log.info("  不在热门短剧页（%s），回任务中心后重新进入",
                 getattr(screen, "activity", "").split(".")[-1] or "?")
        if not ctx.nav.ensure(ModuleId.TASK_CENTER):
            return False
        result = self.start(ctx)
        return result if isinstance(result, TaskResult) else bool(result)
