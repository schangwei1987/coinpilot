# -*- coding: utf-8 -*-
"""组合任务：连续打卡白拿好礼。

入口
    任务中心列表任务行标题，点击标题区域后进入 H5 打卡活动页
    （``KwaiYodaWebViewActivity``，标题「完成365天打卡任务 白拿好礼」）。
    任务行会改名：2026-12 起是「连续打卡 白拿好礼」+「去打卡」，旧版是
    「连续打卡白拿新款手机」+「去领取」；入口按标题规则匹配，旧版标题也在
    ``config.CHECKIN_TASK_TITLES`` 中兼容，按钮文案作为行状态信息传递。

组合结构
    这个任务由多个「今日打卡子任务」组成：观看精彩视频、每日签到、
    观看广告……本文件只实现**入口 + 今日子任务循环**，具体子任务的
    识别与点击交给 ``CheckinView``：

    - 子任务进度：「今日打卡任务 X/Y」；
    - 子任务按钮：``android.widget.Button``，待完成时文案以「去」开头
      （实测两个跳转子任务都叫「去观看」），完成后变成「已完成」；
    - 两个「去观看」靠**同一行的标题**区分（观看精彩视频 / 观看广告）。

    子任务分流（``_run_pending``）：

    - 每日签到等：点按钮 → 等这一行变「已完成」；
    - 观看精彩视频：弹窗「去看视频」→ 原生视频流 + 倒计时挂件，
      持续上滑保持播放，倒计时结束回 H5 校验；
    - 观看广告：弹窗「去看广告」→ ``AwardVideoPlayActivity``，每看完
      一个返回 H5，行内「（n/10）」递增，循环到该子任务完成；
    - 下载并体验XXX：点行按钮 → 弹窗「去下载」→ 跳到外部应用商店，
      等待 ``download_wait`` 秒后拉回快手并关闭弹窗。该子任务不会立即
      变成「已完成」，本次运行直接跳过它，继续处理下一个子任务。

    未来新增子任务时：点一下就完成的自动走默认分支；需要跳转的再按
    标题关键字加一个 handler。

结束条件
    ``X == Y``：今日所有打卡任务都是「已完成」，任务结束并回到任务中心。
    普通子任务连续 ``max_attempts`` 次仍未完成时放弃它；视频/广告这类
    导航子任务用 ``nav_max_attempts``，单个子任务内部还有广告数/观看
    时长的安全上限，避免死循环。
"""
import logging
import time

from .. import spec as config
from .... import timing
from ..modules.ad_video import AdSession
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import BaseTask, TaskResult, TaskStatus, task_progress

log = logging.getLogger(__name__)


class CheckinPhoneTask(BaseTask):
    name = "连续打卡白拿好礼"

    def __init__(self, max_rounds: int = None, action_timeout: float = None,
                 max_attempts: int = None,
                 nav_max_attempts: int = None,
                 ad_max_ads: int = None, ad_max_failures: int = None,
                 ad_progress_timeout: float = None,
                 video_poll_interval: float = None,
                 video_stall_polls: int = None,
                 video_max_seconds: float = None,
                 download_wait: float = None,
                 round_delay_min: float = None,
                 round_delay_max: float = None):
        """
        max_rounds: 调试用，最多处理多少个子任务后结束（0 = 直到全部完成）
        action_timeout: 点击「点一下就完成」的子任务后等待「已完成」的秒数
        max_attempts: 普通子任务最多尝试几次仍未完成则放弃
        nav_max_attempts: 需跳转页面的子任务（视频/广告）最多尝试几次
        ad_max_ads: 广告子任务单次进入后的安全上限（正常按行内 n/10）
        ad_max_failures: 连续多少个广告失败后放弃广告子任务
        ad_progress_timeout: 看完广告回 H5 后等行内进度增加的秒数
        video_poll_interval: 读取视频倒计时的间隔（秒）
        video_stall_polls: 倒计时连续几次不变就上滑换视频
        video_max_seconds: 单次视频子任务的固定安全上限（秒）；0 = 不启用
        download_wait: 跳到外部应用商店后等待多久再拉回快手（秒）
        round_delay_min / round_delay_max: 两个子任务之间的随机间隔
        """
        self.max_rounds = (config.CHECKIN_MAX_ROUNDS
                           if max_rounds is None else max_rounds)
        self.action_timeout = (config.CHECKIN_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.max_attempts = (config.CHECKIN_MAX_ATTEMPTS
                             if max_attempts is None else max_attempts)
        self.nav_max_attempts = (config.CHECKIN_NAV_MAX_ATTEMPTS
                                 if nav_max_attempts is None
                                 else nav_max_attempts)
        self.ad_max_ads = (config.CHECKIN_AD_MAX_ADS
                           if ad_max_ads is None else ad_max_ads)
        self.ad_max_failures = (config.CHECKIN_AD_MAX_FAILURES
                                if ad_max_failures is None else ad_max_failures)
        self.ad_progress_timeout = (config.CHECKIN_AD_PROGRESS_TIMEOUT
                                    if ad_progress_timeout is None
                                    else ad_progress_timeout)
        self.video_poll_interval = (config.CHECKIN_VIDEO_POLL_INTERVAL
                                    if video_poll_interval is None
                                    else video_poll_interval)
        self.video_stall_polls = (config.CHECKIN_VIDEO_STALL_POLLS
                                  if video_stall_polls is None
                                  else video_stall_polls)
        self.video_max_seconds = (config.CHECKIN_VIDEO_MAX_SECONDS
                                  if video_max_seconds is None
                                  else video_max_seconds)
        self.download_wait = (config.CHECKIN_DOWNLOAD_WAIT
                              if download_wait is None else download_wait)
        self.round_delay_min = (config.CHECKIN_ROUND_DELAY_MIN
                                if round_delay_min is None else round_delay_min)
        self.round_delay_max = (config.CHECKIN_ROUND_DELAY_MAX
                                if round_delay_max is None else round_delay_max)
        if self.round_delay_min > self.round_delay_max:
            self.round_delay_min, self.round_delay_max = (
                self.round_delay_max, self.round_delay_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page.is_checkin_page():
            if page.is_finished():
                log.info("今日打卡任务已完成，跳过「%s」", self.name)
                return TaskResult.done(
                    "今日打卡任务已完成", code="done.already_done",
                    state="checkin_finished")
            return True
        if not ctx.center.is_task_center():
            return False
        # 任务中心列表很长且懒加载，入口可能在屏幕外；这里只确认在任务中心，
        # 具体入口由 start() 回顶后逐屏查找（找不到会返回 False）。
        return True

    def is_done(self, ctx) -> bool | None:
        """活动页 X/Y 满，或任务中心行进度达到 X/Y。"""
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page.is_checkin_page():
            return page.is_finished()
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.find_task_progress_any(
            config.CHECKIN_TASK_TITLES)
        if progress is None:
            return None
        return progress[0] >= progress[1]

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page.is_checkin_page():
            return True

        entry = require_task_entry(
            ctx, "checkin-phone", self.name,
            scrolls=config.CHECKIN_ENTRY_SCROLLS)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s",
                 entry.display_name, entry.button_text,
                 entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)

        if page.wait_visible(config.CHECKIN_ENTER_TIMEOUT):
            log.info("已进入打卡活动页")
            return True
        log.warning("点击后未识别到打卡活动页")
        return False

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.CHECKIN)
        rounds = 0
        attempts = {}
        skipped = set()
        idle = 0

        while True:
            task_progress(ctx, "打卡任务")
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 次，结束「%s」", self.max_rounds, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", rounds=rounds)

            screen = page.snapshot()
            if not page.is_checkin_page(screen):
                idle += 1
                if idle >= 3:
                    log.warning("已离开打卡活动页，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "已离开打卡活动页", idle=idle, rounds=rounds)
                time.sleep(1.0)
                continue
            idle = 0

            progress = page.progress(screen)
            if page.is_finished(screen):
                done, total = progress
                log.info("今日打卡任务 %d/%d，所有任务已完成，结束「%s」",
                         done, total, self.name)
                return TaskResult.done("今日打卡任务已完成",
                                       progress=list(progress))

            pending = page.pending_subtasks(screen)
            if not pending:
                # 子任务区可能还在渲染（点击后动画约 1~2 秒；实测签到后
                # 按钮先短暂隐藏再变成「已完成」），留 5 秒观察，避免把
                # 动画中间的空白误判成「全部完成」
                idle += 1
                if idle >= 5:
                    log.info("没有待完成的打卡子任务（进度 %s），结束「%s」",
                             progress, self.name)
                    return TaskResult.blocked(
                        "没有待完成的打卡子任务", progress=list(progress))
                time.sleep(1.0)
                continue

            subtask = self._pick(pending, attempts, skipped)
            if subtask is None:
                remaining = [s for s in pending if s.key not in skipped]
                if not remaining:
                    log.info("剩余打卡子任务均为已跳过的下载体验任务，结束「%s」",
                             self.name)
                    return TaskResult.limited(
                        "仅剩已跳过的下载体验任务，未达完成条件",
                        code="limit.incomplete",
                        progress=list(progress) if progress else [])
                log.warning("剩余打卡子任务多次尝试仍未完成：%s，结束「%s」",
                            "、".join(s.title for s in remaining), self.name)
                return TaskResult.blocked(
                    "剩余打卡子任务多次尝试仍未完成",
                    remaining=[s.title for s in remaining],
                    attempts=dict(attempts), rounds=rounds)

            limit = self._attempt_limit(subtask)
            attempts[subtask.key] = attempts.get(subtask.key, 0) + 1
            rounds += 1
            if not self._run_pending(ctx, page, subtask):
                log.warning("子任务「%s」本次未完成（%d/%d）",
                            subtask.key, attempts[subtask.key], limit)
            elif self._is_download_subtask(subtask):
                # 下载体验类任务不会立即变成「已完成」，本次运行直接跳过
                skipped.add(subtask.key)
            timing.pause(self.round_delay_min, self.round_delay_max)

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.CHECKIN)
        if page is not None and page.is_checkin_page():
            log.info("收尾：从打卡活动页返回任务中心")
        super().finish(ctx)

    # ---------- 子任务调度 ----------
    @staticmethod
    def _is_video_subtask(subtask) -> bool:
        return config.CHECKIN_VIDEO_TITLE_HINT in subtask.title

    @staticmethod
    def _is_ad_subtask(subtask) -> bool:
        return config.CHECKIN_AD_TITLE_HINT in subtask.title

    @staticmethod
    def _is_download_subtask(subtask) -> bool:
        return subtask.title.strip().startswith(
            config.CHECKIN_DOWNLOAD_TITLE_PREFIX)

    def _attempt_limit(self, subtask) -> int:
        if (self._is_video_subtask(subtask)
                or self._is_ad_subtask(subtask)
                or self._is_download_subtask(subtask)):
            return self.nav_max_attempts
        return self.max_attempts

    def _pick(self, pending, attempts, skipped=None):
        """选一个还允许重试、且没被本次运行跳过的待完成子任务。"""
        skipped = skipped or ()
        for subtask in pending:
            if subtask.key in skipped:
                continue
            if attempts.get(subtask.key, 0) < self._attempt_limit(subtask):
                return subtask
        return None

    def _run_pending(self, ctx, page, subtask) -> bool:
        """按子任务行标题分流。

        视频/广告/下载体验需要跳到原生页面或外部应用驱动；其它子任务
        （如每日签到）保持「点一下按钮 → 等这一行变已完成」。未来出现
        新的子任务时，如果只是点一下完成，会自动走默认分支；需要额外
        步骤再在这里加。
        """
        if self._is_video_subtask(subtask):
            return self._run_video_subtask(ctx, page, subtask)
        if self._is_ad_subtask(subtask):
            return self._run_ad_subtask(ctx, page, subtask)
        if self._is_download_subtask(subtask):
            return self._run_download_subtask(ctx, page, subtask)
        return self._run_tap_subtask(page, subtask)

    # ---------- 下载并体验 ----------
    def _run_download_subtask(self, ctx, page, subtask) -> bool:
        """点「去下载」跳应用商店，等待后拉回快手；不要求该行立刻完成。"""
        if not self._ensure_popup(page, subtask,
                                  config.CHECKIN_POPUP_ACTION_DOWNLOAD):
            return False
        if not page.tap_popup_action():
            return False

        if not timing.wait_until(lambda: self._left_app(ctx),
                                 config.CHECKIN_DOWNLOAD_LAUNCH_TIMEOUT,
                                 interval=0.5, desc="等待跳转应用商店"):
            log.warning("点击「%s」后未离开快手",
                        config.CHECKIN_POPUP_ACTION_DOWNLOAD)
            page.close_popup()
            return False

        log.info("已跳转到应用商店，等待 %.0fs 后拉回快手", self.download_wait)
        time.sleep(self.download_wait)
        if not self._bring_back_app(ctx, page):
            return False

        if page.popup_open():
            page.close_popup()
        log.info("「%s」不会立即标记完成，跳过继续下一个子任务", subtask.key)
        return True

    @staticmethod
    def _left_app(ctx) -> bool:
        try:
            pkg, _ = ctx.device.app_current()
        except Exception:
            return False
        return bool(pkg) and pkg != config.APP_PACKAGE

    def _bring_back_app(self, ctx, page) -> bool:
        """把快手拉回前台并确认回到打卡 H5（导航/启动交给框架）。"""
        if ctx.nav is not None:
            ok = ctx.nav.ensure(ModuleId.TASK_CENTER)
            if not ok:
                log.warning("拉回快手失败")
                return False
        elif not ctx.center.ensure():
            log.warning("拉回快手失败")
            return False

        if not timing.wait_until(page.is_checkin_page,
                                 config.CHECKIN_DOWNLOAD_RETURN_TIMEOUT,
                                 interval=0.5,
                                 desc="等待回到打卡活动页"):
            log.warning("拉回快手后不在打卡活动页，尝试重新进入")
            return self._ensure_checkin(ctx, page)
        return True

    def _run_tap_subtask(self, page, subtask) -> bool:
        if not page.tap_subtask(subtask):
            return False
        return page.wait_subtask_done(subtask.key, self.action_timeout)

    # ---------- 观看广告 ----------
    def _run_ad_subtask(self, ctx, page, subtask) -> bool:
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        session = AdSession(ad)
        failures = 0
        rounds = 0
        limit = self._ad_round_limit(subtask)

        while True:
            task_progress(ctx, "打卡广告子任务")
            state = page.subtask(config.CHECKIN_AD_TITLE_HINT)
            if state is None:
                log.warning("找不到「%s」子任务行", config.CHECKIN_AD_TITLE_HINT)
                return False
            if state.is_done or self._progress_done(state):
                log.info("「%s」子任务已完成", config.CHECKIN_AD_TITLE_HINT)
                page.close_popup()
                return True
            if rounds >= limit:
                log.warning("广告子任务达到上限 %d 个仍未完成", limit)
                page.close_popup()
                return False

            before = state.progress
            if not self._ensure_popup(page, state,
                                      config.CHECKIN_POPUP_ACTION_AD):
                return False

            log.info("▶ 第 %d 个广告（连续失败 %d/%d，行内进度 %s）",
                     rounds + 1, failures, self.ad_max_failures,
                     self._format_progress(before))
            if not page.tap_popup_action():
                return False
            if not self._wait_ad_page(ctx, ad):
                failures += 1
                log.warning("点击「%s」后未进入广告页",
                            config.CHECKIN_POPUP_ACTION_AD)
                # 可能弹窗没打开/点到了别的页面：仍在 H5 就重试，
                # 已经离开就重新进入 H5。
                if not page.is_checkin_page() \
                        and not self._ensure_checkin(ctx, page):
                    return False
            else:
                result = session.watch_one()
                rounds += 1
                if result.kind == "claimed":
                    failures = 0
                    log.info("  第 %d 个广告已领取", rounds)
                elif result.kind == "unclaimed":
                    failures = 0
                    log.warning("  第 %d 个广告未确认领取", rounds)
                elif result.kind == "live_closed":
                    failures = 0
                    log.info("  直播形式广告已关闭，按完成处理")
                else:
                    failures += 1
                    log.warning("  广告未完成（%s，连续失败 %d/%d）",
                                result.kind, failures, self.ad_max_failures)
                if not session.leave_to(ctx.nav, ModuleId.CHECKIN):
                    log.warning("看完广告后未能回到打卡页，尝试重新进入")
                    if not self._ensure_checkin(ctx, page):
                        return False

            if failures >= self.ad_max_failures:
                log.warning("连续 %d 个广告失败，放弃广告子任务", failures)
                page.close_popup()
                return False

            # 回到 H5 后等行内进度增加；超时也继续下一轮（有安全上限兜底）
            page.wait_subtask_progress(config.CHECKIN_AD_TITLE_HINT, before,
                                       self.ad_progress_timeout)
            state = page.subtask(config.CHECKIN_AD_TITLE_HINT)
            if state is not None and (state.is_done
                                      or self._progress_done(state)):
                log.info("「%s」子任务已完成", config.CHECKIN_AD_TITLE_HINT)
                page.close_popup()
                return True

    def _ad_round_limit(self, subtask) -> int:
        total = subtask.progress[1] if subtask.progress else 0
        if not total:
            total = config.CHECKIN_AD_DEFAULT_TOTAL
        return min(self.ad_max_ads, total + self.ad_max_failures)

    @staticmethod
    def _progress_done(subtask) -> bool:
        progress = subtask.progress
        return bool(progress and progress[1] > 0
                    and progress[0] >= progress[1])

    @staticmethod
    def _format_progress(progress) -> str:
        return f"{progress[0]}/{progress[1]}" if progress else "未知"

    @staticmethod
    def _at_ad_page(ctx, ad) -> bool:
        """确认已经离开打卡 H5、进入广告页（含直播形态）。

        直播形态不能用 ``is_live_form()``（它只看「不在任务中心且无倒计时」，
        在视频流上也会为真）；这里要求模块识别为 LIVE 才算。
        """
        screen = ctx.nav.snapshot()
        if config.CHECKIN_ACTIVITY_HINT in screen.activity:
            return False
        if ad.is_visible():
            return True
        return ctx.nav.identify_screen(screen).module is ModuleId.LIVE

    def _wait_ad_page(self, ctx, ad) -> bool:
        return timing.wait_until(lambda: self._at_ad_page(ctx, ad),
                                 config.AD_ENTER_TIMEOUT, interval=0.5,
                                 desc="等待广告页")

    # ---------- 观看精彩视频 ----------
    def _run_video_subtask(self, ctx, page, subtask) -> bool:
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        state = page.subtask(config.CHECKIN_VIDEO_TITLE_HINT)
        if state is None:
            log.warning("找不到「%s」子任务行", config.CHECKIN_VIDEO_TITLE_HINT)
            return False
        if state.is_done:
            return True

        if not self._ensure_popup(page, state,
                                  config.CHECKIN_POPUP_ACTION_VIDEO):
            return False
        if not page.tap_popup_action():
            return False

        if not timing.wait_until(
                lambda: page.video_countdown_seconds() is not None,
                config.CHECKIN_VIDEO_ENTER_TIMEOUT, interval=0.5,
                desc="等待打卡视频倒计时"):
            log.warning("未检测到打卡视频倒计时")
            self._ensure_checkin(ctx, page)
            return False

        first = page.video_countdown_seconds()
        if first is None:
            log.warning("未能读取打卡视频倒计时")
            self._ensure_checkin(ctx, page)
            return False
        budget = first + config.CHECKIN_VIDEO_EXTRA_BUFFER
        if self.video_max_seconds and self.video_max_seconds > 0:
            budget = min(self.video_max_seconds, budget)
        deadline = time.time() + budget
        log.info("开始观看打卡视频，剩余 %s", self._format_seconds(first))

        last = None
        stall = 0
        missing = 0
        while time.time() < deadline:
            task_progress(ctx, "打卡视频子任务")
            screen = page.snapshot()
            seconds = page.video_countdown_seconds(screen)
            if seconds is None:
                missing += 1
                if missing >= 3:
                    log.info("视频倒计时已消失，视为观看结束")
                    break
                if (not feed.is_visible()
                        and screen.pkg == config.APP_PACKAGE
                        and "HomeActivity" not in screen.activity
                        and config.CHECKIN_ACTIVITY_HINT not in screen.activity):
                    # 可能滑进了详情/广告页：按一次返回，能回来就继续。
                    # 已经在首页/打卡 H5 时不要按返回。
                    ctx.device.press_back()
                time.sleep(self.video_poll_interval)
                continue

            missing = 0
            if seconds <= 0:
                log.info("视频倒计时归零")
                break

            if seconds == last:
                stall += 1
                replay = config.CHECKIN_VIDEO_REPLAY_HINT in screen.xml
                if stall >= self.video_stall_polls or replay:
                    log.info("倒计时停滞（%s），上滑换视频",
                             self._format_seconds(seconds))
                    if not feed.swipe_next():
                        log.warning("上滑后未能回到视频流")
                    stall = 0
                    time.sleep(1.5)
                    continue
            else:
                stall = 0

            last = seconds
            time.sleep(self.video_poll_interval)
        else:
            log.warning("达到视频观看上限 %.0fs，仍未完成", budget)

        log.info("视频子任务结束，回打卡页校验")
        self._dismiss_completion_dialog(ctx)
        if not self._ensure_checkin(ctx, page):
            return False
        done = page.wait_subtask_done(config.CHECKIN_VIDEO_TITLE_HINT,
                                      self.action_timeout * 2)
        if done:
            log.info("「%s」子任务已完成", config.CHECKIN_VIDEO_TITLE_HINT)
            page.close_popup()
        else:
            log.warning("回到打卡页后「%s」仍是待完成",
                        config.CHECKIN_VIDEO_TITLE_HINT)
        return done

    def _dismiss_completion_dialog(self, ctx) -> None:
        """视频结束后可能弹完成提示；有明确的确认按钮就点掉。"""
        try:
            screen = ctx.nav.snapshot()
        except Exception:
            return
        for text in ("开心收下", "知道了", "好的", "确定", "完成", "返回"):
            node = screen.find_text(text)
            if node is not None and node.clickable and node.bounds:
                log.info("关闭视频完成弹窗「%s」", text)
                ctx.device.click_bounds(node.bounds)
                time.sleep(1.0)
                return

    @staticmethod
    def _format_seconds(seconds) -> str:
        if seconds is None:
            return "未知"
        return f"{seconds // 60}:{seconds % 60:02d}"

    # ---------- 通用工具 ----------
    def _ensure_popup(self, page, subtask, expected_action: str) -> bool:
        """确保打开的是当前子任务对应的弹窗（视频/广告共用一个底部抽屉）。"""
        if page.popup_open():
            current = page.popup_action_text()
            if current and current != expected_action:
                log.info("当前弹窗按钮是「%s」，先关闭再打开「%s」",
                         current, expected_action)
                page.close_popup()
        if not page.popup_open():
            if not page.tap_subtask(subtask):
                return False
            if not page.wait_popup():
                log.warning("点击「%s」后未出现子任务弹窗", subtask.title)
                return False
        return True

    def _ensure_checkin(self, ctx, page) -> bool:
        """离开广告/视频页，回任务中心后重新进入打卡 H5。

        视频流的 ``leave_step`` 是点底部「去赚钱」，不能直接交给
        ``nav.leave(CHECKIN)``；所以先回任务中心，再复用 ``start()``。
        重启兜底已上移到框架：这里返回 False 后由任务结果触发 BLOCKED。
        """
        if page.is_checkin_page():
            return True
        log.info("返回打卡活动页 ...")
        if ctx.nav is not None:
            ctx.nav.leave(ModuleId.TASK_CENTER)
        else:
            ctx.center.ensure()

        if not ctx.center.is_task_center():
            log.warning("未回到任务中心，交由框架恢复")
            return False

        if self.start(ctx):
            return True
        log.warning("重新进入打卡活动页失败，交由框架恢复")
        return False
