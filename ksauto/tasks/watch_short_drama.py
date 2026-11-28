# -*- coding: utf-8 -*-
"""小任务：看短剧领金币。

两部短剧之间的单位
    以**一部短剧**为单位，而不是以信息流里的一个视频为单位：
    进入短剧频道/信息流 → 点左下角「看全集」进入当前短剧详情页 →
    看完这部剧（集数到达「全M集」并等待最后一集播完）→ 退出详情页 →
    上滑到下一部短剧 → 再点「看全集」→ 循环。

两条入口
    - 任务入口：任务中心「看短剧领金币」+「去领取」。只有这条路径的
      频道/详情页有左上角「看短剧」领金币控件（胶囊外圈黄色进度弧）。
    - 全局入口：任意信息流左下角「看全集」。没有领金币控件，本任务用
      「第N集」变化判断播放进度，仍然可以正常观看。

进度弧判定（有「看短剧」控件时）
    每 ``sample_interval``（默认 5s）测一次胶囊外圈角度：

    - Δ ≥ 阈值 → 正在播放，继续看；
    - Δ < -90° → 进度归零（切集/奖励周期结束），**不切换视频**：
      归零后进度还会继续增长，重置基线并重新计算安全阀；
    - 连续 ``stall_confirm`` 次无进展 → 当前片段卡住：先点「完整短剧」
      浮层，再点视频中间尝试恢复；仍无进展才放弃本剧；
    - 单段进度弧连续增长超过 ``max_watch_per_episode`` → 继续看（安全阀
      只用于避免无限等待，不主动切下一个视频）。

结束条件
    1. **左上角红包控件从「看短剧」变成「查看收益」→ 任务已完成**，立即结束；
    2. 累计观看时长达到 ``max_minutes``（默认 150 分钟，0 = 不限）；
    3. 连续 ``max_dead``（默认 5）部视频都没有「看全集」入口；
    4. 调试参数 ``max_dramas`` / ``max_episodes`` 达到上限。
"""
import logging
import time

from .. import config, timing
from ..modules import ModuleId
from ..sampler import FeedSampler, Probe
from .base import BaseTask

log = logging.getLogger(__name__)


class _DramaState:
    """一部短剧的观看状态：标题/集数/最后切换时间。"""

    def __init__(self, title=None, current=None, total=None):
        self.title = title
        self.current = current
        self.total = total
        self.episodes = 0
        self.last_change = time.monotonic()
        self.last_episode_since = None
        self.last_cta = 0.0
        self.no_screenshot = False


class WatchShortDramaTask(BaseTask):
    name = "看短剧领金币"

    def __init__(self, max_minutes: float = None, max_episodes: int = 0,
                 max_dramas: int = 0,
                 sample_interval: float = None, epsilon: float = None,
                 max_dead: int = None,
                 max_watch_per_episode: float = None,
                 swipe_delay_min: float = None,
                 swipe_delay_max: float = None):
        """
        max_minutes: 累计观看多少分钟后结束（0 = 不限）
        max_episodes: 调试用，最多看多少集后结束（0 = 按结束条件）
        max_dramas: 调试用，最多看多少部短剧后结束（0 = 按结束条件）
        sample_interval: 进度环采样间隔（秒）
        epsilon: 两次进度差小于该角度即判定当前片段无进展
        max_dead: 连续多少条信息流没有「看全集」后结束
        max_watch_per_episode: 单段进度弧最长观看时间（安全阀，秒）
        swipe_delay_min / swipe_delay_max: 上滑下一部短剧前的随机延时
        """
        self.max_minutes = (config.SHORT_DRAMA_MAX_MINUTES
                            if max_minutes is None else max_minutes)
        self.max_episodes = max_episodes
        self.max_dramas = max_dramas
        self.sample_interval = (config.SHORT_DRAMA_SAMPLE_INTERVAL
                                if sample_interval is None else sample_interval)
        self.epsilon = (config.SHORT_DRAMA_PROGRESS_EPSILON
                        if epsilon is None else epsilon)
        self.max_dead = (config.SHORT_DRAMA_MAX_DEAD
                         if max_dead is None else max_dead)
        self.max_watch_per_episode = (
            config.SHORT_DRAMA_MAX_WATCH_PER_EPISODE
            if max_watch_per_episode is None else max_watch_per_episode)
        self.swipe_delay_min = (config.SWIPE_DELAY_MIN
                                if swipe_delay_min is None else swipe_delay_min)
        self.swipe_delay_max = (config.SWIPE_DELAY_MAX
                                if swipe_delay_max is None else swipe_delay_max)
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = (
                self.swipe_delay_max, self.swipe_delay_min)

        self.sampler = FeedSampler(
            interval=self.sample_interval,
            epsilon=self.epsilon,
            max_watch=self.max_watch_per_episode,
            reset_watch_on_reset=True,
            stall_confirm=config.SHORT_DRAMA_STALL_CONFIRM,
        )

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.reward_finished():
            log.info("红包已变成「%s」，今日短剧任务已完成，跳过「%s」",
                     config.SHORT_DRAMA_EARNINGS_TEXT, self.name)
            return False
        if page.is_drama_page():
            return True
        # 全局入口兼容：信息流当前视频左下角有「看全集」
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if feed.is_visible() and page.has_full_series():
            return True
        if not ctx.center.is_task_center():
            return False
        if ctx.center.find_daily_task_action(config.SHORT_DRAMA_TASK_TITLE,
                                             config.SHORT_DRAMA_CLAIM_TEXT):
            return True
        log.info("任务中心未找到「%s」入口，跳过", config.SHORT_DRAMA_TASK_TITLE)
        return False

    def start(self, ctx) -> bool:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.reward_finished():
            log.info("红包已变成「%s」，今日短剧任务已完成，跳过「%s」",
                     config.SHORT_DRAMA_EARNINGS_TEXT, self.name)
            return False
        if page.is_drama_page():
            return True

        # 已经在信息流，且当前视频有「看全集」：直接进入详情页
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if feed.is_visible() and page.has_full_series():
            log.info("当前信息流有「%s」，直接进入短剧详情页",
                     config.SHORT_DRAMA_FULL_SERIES_TEXT)
            return page.enter_full_series()

        if not ctx.center.ensure():
            return False

        bounds = ctx.center.find_daily_task_action(
            config.SHORT_DRAMA_TASK_TITLE, config.SHORT_DRAMA_CLAIM_TEXT)
        if bounds is None:
            log.info("未找到「%s」的「%s」按钮",
                     config.SHORT_DRAMA_TASK_TITLE,
                     config.SHORT_DRAMA_CLAIM_TEXT)
            return False

        log.info("点击「%s」的「%s」@ %s", config.SHORT_DRAMA_TASK_TITLE,
                 config.SHORT_DRAMA_CLAIM_TEXT, bounds)
        ctx.device.click_bounds(bounds)

        if self._wait_ready(page, config.SHORT_DRAMA_ENTER_TIMEOUT):
            log.info("已进入短剧频道")
            return True

        # 点击可能先落到广告/非短剧内容（没有领金币控件）。只要已经
        # 离开任务中心，就交给 run() 按「找看全集 → 没有就上滑」处理。
        if not ctx.center.is_task_center():
            log.warning("未识别到短剧控件，但已离开任务中心（可能是广告页），"
                        "交由任务主循环处理")
            return True
        log.warning("点击后仍在任务中心，未进入短剧频道")
        return False

    def run(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        watched = 0.0
        episodes = 0
        dramas = 0
        dead = 0
        total_hint = None
        limit = self.max_minutes * 60.0 if self.max_minutes else 0.0

        while True:
            if limit and watched >= limit:
                log.info("累计观看 %.1f 分钟，达到 %.1f 分钟上限，结束「%s」",
                         watched / 60.0, self.max_minutes, self.name)
                return
            if self.max_dramas and dramas >= self.max_dramas:
                log.info("达到调试上限 %d 部短剧，结束「%s」",
                         self.max_dramas, self.name)
                return
            if self.max_episodes and episodes >= self.max_episodes:
                log.info("达到调试上限 %d 集，结束「%s」",
                         self.max_episodes, self.name)
                return

            # 红包控件变成「查看收益」= 任务已完成，不再进入下一部短剧
            if page.reward_finished():
                log.info("红包已变成「%s」，今日短剧任务完成，结束「%s」",
                         config.SHORT_DRAMA_EARNINGS_TEXT, self.name)
                return

            # ---- 当前短剧还没有进入详情页：优先点左下角「看全集」 ----
            if not page.in_detail():
                # 信息流底部也有「全M集」，先记下来，详情页没渲染时兜底
                total_hint = page.episode()[1] or total_hint
                if page.has_full_series():
                    log.info("左下角有「%s」，进入当前短剧全集",
                             config.SHORT_DRAMA_FULL_SERIES_TEXT)
                    if page.enter_full_series():
                        dead = 0
                    else:
                        dead += 1
                        log.warning("点击「%s」后未进入详情页（连续 %d/%d）",
                                    config.SHORT_DRAMA_FULL_SERIES_TEXT,
                                    dead, self.max_dead)
                        if dead >= self.max_dead:
                            return
                        self._next_drama(ctx)
                        continue
                elif page.has_cta():
                    # 计时上限浮层也是进入全集的入口
                    log.info("点击「%s」继续计时",
                             config.SHORT_DRAMA_CTA_HINT)
                    page.tap_cta()
                    if page.wait_detail():
                        dead = 0
                    else:
                        dead += 1
                        if dead >= self.max_dead:
                            return
                        self._next_drama(ctx)
                    continue
                else:
                    dead += 1
                    log.warning("当前信息流没有「%s」（连续 %d/%d）",
                                config.SHORT_DRAMA_FULL_SERIES_TEXT,
                                dead, self.max_dead)
                    if dead >= self.max_dead:
                        log.info("连续 %d 条信息流没有「%s」，结束「%s」",
                                 self.max_dead,
                                 config.SHORT_DRAMA_FULL_SERIES_TEXT,
                                 self.name)
                        return
                    self._next_drama(ctx)
                    continue

            dead = 0
            dramas += 1
            log.info("▶ 第 %d 部短剧（累计观看 %.1f 分钟）",
                     dramas, watched / 60.0)

            outcome, seconds, episodes_seen = self._watch_drama(
                ctx, page, limit - watched if limit else 0.0,
                total_hint=total_hint)
            total_hint = None
            watched += seconds
            episodes += episodes_seen
            log.info("本剧结束（%s），观看 %.1f 分钟，累计 %.1f 分钟%s",
                     outcome, seconds / 60.0, watched / 60.0,
                     f"，共 {episodes_seen} 集" if episodes_seen else "")

            if outcome == "limit":
                log.info("累计观看 %.1f 分钟，达到 %.1f 分钟上限，结束「%s」",
                         watched / 60.0, self.max_minutes, self.name)
                return
            if outcome == "reward_done":
                log.info("红包已变成「%s」，今日短剧任务完成，结束「%s」",
                         config.SHORT_DRAMA_EARNINGS_TEXT, self.name)
                return

            # 剧集看完/卡住/自动离开：退出详情页，上滑到下一部短剧
            if not self._leave_detail(ctx, page):
                dead += 1
                log.warning("退出短剧详情页失败（连续 %d/%d）",
                            dead, self.max_dead)
                if dead >= self.max_dead:
                    return
                continue
            if not self._next_drama(ctx):
                dead += 1
                if dead >= self.max_dead:
                    log.info("连续 %d 次找不到下一部短剧，结束「%s」",
                             self.max_dead, self.name)
                    return

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page is not None and page.is_drama_page():
            log.info("收尾：按模块策略退出短剧页")
        super().finish(ctx)

    # ---------- 单部短剧 ----------
    def _wait_ready(self, page, timeout: float) -> bool:
        """等待短剧页出现；若先出现「完整短剧」按钮则点击它。"""

        def step():
            if page.is_drama_page():
                return "page"
            if page.has_cta():
                return "cta"
            return None

        result = timing.poll(step, timeout, interval=0.5,
                             desc="进入短剧频道")
        if result == "cta":
            page.tap_cta()
            return timing.wait_until(page.is_drama_page,
                                     config.SHORT_DRAMA_ENTER_TIMEOUT,
                                     interval=0.5, desc="等待短剧页")
        return result == "page"

    def _watch_drama(self, ctx, page, remaining: float, total_hint=None):
        """观看当前短剧直到剧终/卡住/到达时长上限。

        返回 ``(outcome, watched_seconds, episodes_seen)``；outcome 为
        ``finished`` / ``limit`` / ``stalled`` / ``left_detail`` /
        ``series_timeout``。
        """
        watch_start = time.monotonic()
        watched = 0.0
        screen = page.snapshot()
        state = _DramaState(page.title(screen), *page.episode(screen))
        if state.total is None and total_hint:
            state.total = total_hint
        log.info("  当前：%s%s", state.title or "短剧",
                 f" 第{state.current}/{state.total}集"
                 if state.current else "")

        stalls = 0

        while True:
            if remaining and watched >= remaining:
                return "limit", watched, state.episodes
            if (config.SHORT_DRAMA_SERIES_MAX_WAIT
                    and time.monotonic() - watch_start
                    >= config.SHORT_DRAMA_SERIES_MAX_WAIT):
                log.warning("  单部短剧观看超过 %.0f 分钟，按安全阀结束本剧",
                            config.SHORT_DRAMA_SERIES_MAX_WAIT / 60.0)
                return "series_timeout", watched, state.episodes

            screen = page.snapshot()
            stop = self._check(page, screen, state)
            if stop == "finished":
                return "finished", watched, state.episodes
            if stop == "left_page":
                return "left_detail", watched, state.episodes
            if stop == "limit":
                return "limit", watched, state.episodes
            if stop == "reward_done":
                return "reward_done", watched, state.episodes
            if stop == "cta":
                log.info("  计时已达上限，点击「%s」继续计时",
                         config.SHORT_DRAMA_CTA_HINT)
                page.tap_cta(screen)
                stalls = 0
                continue

            bounds = page.bounds(screen)
            p0 = (page.progress(bounds, screen)
                  if bounds is not None and not state.no_screenshot else None)
            if p0 is None:
                # 两种走集数判断的情况：
                # 1) 全局入口：本来就没有领金币控件；
                # 2) 详情页禁止截屏（实测 PhotoDetailActivity 截图全黑），
                #    控件在但进度弧读不到。
                if bounds is not None and not state.no_screenshot:
                    log.info("  详情页截图不可用，改为按「第N集」判断进度")
                    state.no_screenshot = True
                time.sleep(config.SHORT_DRAMA_WATCH_INTERVAL)
                watched += config.SHORT_DRAMA_WATCH_INTERVAL
                screen = page.snapshot()
                stop = self._check(page, screen, state)
                if stop == "finished":
                    return "finished", watched, state.episodes
                if stop == "left_page":
                    return "left_detail", watched, state.episodes
                if stop == "limit":
                    return "limit", watched, state.episodes
                if stop == "reward_done":
                    return "reward_done", watched, state.episodes
                if stop == "cta":
                    page.tap_cta(screen)
                    stalls = 0
                    continue
                if self._episode_stuck(state):
                    stalls += 1
                    if stalls >= config.SHORT_DRAMA_MAX_STALL_ROUNDS:
                        log.warning("  连续 %d 次点按仍无新集，放弃本剧",
                                    stalls)
                        return "stalled", watched, state.episodes
                    log.info("  单集超过 %.0fs 未切换，点按视频中间尝试恢复",
                             config.SHORT_DRAMA_EPISODE_MAX_WAIT)
                    page.tap_center()
                    state.last_change = time.monotonic()
                continue

            sample_start = time.monotonic()

            def on_tick(p1, delta, prev):
                self._log_tick(p1, delta, prev)
                if delta < -90:
                    # 归零说明进入了新的片段/奖励周期，给播放器加载时间
                    state.last_change = time.monotonic()

            def probe():
                if (remaining and
                        watched + (time.monotonic() - sample_start) >= remaining):
                    return Probe(stop="watched")
                scr = page.snapshot()
                reason = self._check(page, scr, state)
                if reason == "finished":
                    return Probe(stop="finished")
                if reason == "left_page":
                    return Probe(stop="left_page")
                if reason == "cta":
                    return Probe(stop="cta")
                if reason == "reward_done":
                    return Probe(stop="reward_done")
                if reason == "limit":
                    return Probe(stop="watched")
                angle = page.progress(bounds, scr)
                if angle is None:
                    # 截图中途不可用（部分详情页会禁止截屏）
                    return Probe(stop="no_vision")
                return Probe(angle=angle, ring_visible=page.has_widget(scr))

            result = self.sampler.sample(p0, probe, on_tick=on_tick)
            watched += time.monotonic() - sample_start

            if result.reason == "watched":
                return "limit", watched, state.episodes
            if result.reason == "finished":
                return "finished", watched, state.episodes
            if result.reason == "left_page":
                return "left_detail", watched, state.episodes
            if result.reason == "reward_done":
                return "reward_done", watched, state.episodes
            if result.reason == "cta":
                page.tap_cta()
                stalls = 0
                continue
            if result.reason == "stalled":
                # 进度停滞不等于要切视频：先看是否有「完整短剧」浮层，
                # 再点视频中间尝试恢复；连续多次才放弃本剧。
                if (time.monotonic() - state.last_change
                        < self.sample_interval
                        + config.SHORT_DRAMA_VIDEO_LOAD_WAIT):
                    log.info("  刚切集/进度归零，继续等待新片段播放")
                    stalls = 0
                    continue
                if page.has_cta():
                    page.tap_cta()
                    stalls = 0
                    continue
                stalls += 1
                if stalls >= config.SHORT_DRAMA_MAX_STALL_ROUNDS:
                    log.warning("  连续 %d 次无进度，放弃本剧", stalls)
                    return "stalled", watched, state.episodes
                log.info("  进度停滞，点按视频中间尝试恢复播放（%d/%d）",
                         stalls, config.SHORT_DRAMA_MAX_STALL_ROUNDS)
                page.tap_center()
                state.last_change = time.monotonic()
                continue
            if result.reason == "no_vision":
                # 截图被系统拦截：下一轮改用「第N集」判断，不切视频
                state.no_screenshot = True
                log.info("  进度弧截图不可用，改为按「第N集」判断进度")
                stalls = 0
                continue
            if result.reason == "no_ring":
                # 控件可能被弹层/换肤短暂遮挡；确认页面还在就继续
                if not page.in_detail():
                    return "left_detail", watched, state.episodes
                stalls += 1
                if stalls >= config.SHORT_DRAMA_MAX_STALL_ROUNDS:
                    log.warning("  领金币控件多次消失，放弃本剧")
                    return "stalled", watched, state.episodes
                time.sleep(1.0)
                continue
            if result.reason == "timeout":
                # 进度弧一直在增长但还没归零：当前片段仍在播放，继续看，
                # 不切换下一个视频。
                log.info("  当前片段仍在播放（进度持续增长），继续观看")
                stalls = 0
                continue
            # 未知原因：保守继续
            stalls = 0

    # ---------- 状态判定 ----------
    @staticmethod
    def _is_last_episode(state) -> bool:
        return (state.total is not None and state.current is not None
                and state.current >= state.total)

    def _episode_stuck(self, state) -> bool:
        idle = time.monotonic() - state.last_change
        if state.current is None:
            # 连集数都读不到（换肤/弹层）：超过单集等待时间也按卡住处理
            return idle >= config.SHORT_DRAMA_EPISODE_MAX_WAIT
        return (not self._is_last_episode(state)
                and idle >= config.SHORT_DRAMA_EPISODE_MAX_WAIT)

    def _check(self, page, screen, state) -> str | None:
        """检查页面状态；命中结束/继续计时条件返回原因，否则 None。"""
        # 红包控件从「看短剧」变成「查看收益」= 任务完成，立即结束
        if page.reward_finished(screen):
            return "reward_done"
        if not page.in_detail(screen):
            return "left_page"

        title = page.title(screen)
        if title and state.title and title != state.title:
            log.info("  已自动切换到下一部短剧：%s → %s", state.title, title)
            return "finished"

        current, total = page.episode(screen)
        if current is not None:
            if state.current is None:
                state.current = current
                state.last_change = time.monotonic()
            elif current != state.current:
                state.episodes += 1
                log.info("  ▶ 第 %d 集", current)
                state.current = current
                state.last_change = time.monotonic()
                state.last_episode_since = None
        if total is not None:
            state.total = total

        if self.max_episodes and state.episodes >= self.max_episodes:
            return "limit"

        # 最后一集：等它自然播完，避免刚进入最后一集就退出
        if self._is_last_episode(state):
            if state.last_episode_since is None:
                state.last_episode_since = time.monotonic()
            elif (time.monotonic() - state.last_episode_since
                  >= config.SHORT_DRAMA_END_WAIT):
                log.info("  已到达最后一集（第 %d/%d 集），本剧看完",
                         state.current, state.total)
                return "finished"
        else:
            state.last_episode_since = None

        if page.end_hint(screen):
            log.info("  页面出现剧终提示，本剧看完")
            return "finished"

        if page.timer_capped(screen):
            # 同一浮层不要连续点；留出界面反应时间
            if time.monotonic() - state.last_cta < 5.0:
                return None
            state.last_cta = time.monotonic()
            return "cta"
        return None

    # ---------- 切下一部 ----------
    def _leave_detail(self, ctx, page) -> bool:
        """退出短剧详情页，回到信息流/短剧频道。"""
        for _ in range(2):
            if not page.in_detail():
                return True
            log.info("退出短剧详情页")
            ctx.nav.step_out(ModuleId.SHORT_DRAMA)
            # 等转场完成再决定要不要再点一次，避免把挽留框也点掉
            if page.wait_left_detail(3.0):
                return True
        if page.in_detail():
            ctx.device.press_back()
            time.sleep(1.5)
        return page.wait_left_detail(config.SHORT_DRAMA_NEXT_TIMEOUT)

    def _next_drama(self, ctx) -> bool:
        """上滑到下一部短剧，等待「看全集」或短剧频道出现。"""
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                     "  %.1fs 后上滑下一个视频")
        ctx.device.swipe_up()
        time.sleep(1.5)
        return timing.wait_until(
            lambda: page.is_drama_page() or page.has_full_series(),
            config.SHORT_DRAMA_NEXT_TIMEOUT, interval=0.5,
            desc="等待下一部短剧")

    # ---------- 日志 ----------
    @staticmethod
    def _log_tick(p1: int, delta: int, p0: int) -> None:
        log.info("  进度: %d° (Δ%+d°)", p1, delta)
        if delta < -90:
            log.info("  进度归零 %d° → %d°：仍在同一部短剧里继续播放，不切换",
                     p0, p1)

    def _log_result(self, result) -> None:
        if result.reason == "timeout":
            log.info("  进度弧持续增长 %.0fs，仍在观看同一片段",
                     self.max_watch_per_episode)
        elif result.reason == "no_ring":
            log.warning("  进度控件消失")
        elif result.reason == "stalled":
            log.info("  连续 %d 次采样无进度，尝试恢复播放",
                     config.SHORT_DRAMA_STALL_CONFIRM)
