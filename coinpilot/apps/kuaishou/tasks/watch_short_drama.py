# -*- coding: utf-8 -*-
"""小任务：看短剧领金币。

进入剧集
    信息流左下角入口有两种文案，任务统一兼容：
    - 「看全集」；
    - 「观看完整短剧，继续领金币」（旧版「查看完整短剧继续计时」）。
    点击任意一个都进入当前短剧详情页（``PhotoDetailActivity``）。

观看节奏（2026-12 调整）
    - 进入详情页后，每集只看到 ``episode_seconds``（默认随机 30~45 秒）
      就上滑进入下一集，不等待整集自然播完；
    - 同一部短剧累计观看 ``rotate_minutes``（默认随机 30~40 分钟）后，
      退出详情页、上滑刷新到下一部短剧继续看，避免奖励计时衰减后的
      无效观看时间；
    - 播放中遇到广告，等待 ``ad_skip_wait``（默认 10 秒）后尝试上滑跳过。

切集与分享浮层
    上滑/点击都走 adb（``input swipe`` / ``input tap``）：uiautomator2 的
    注入式手势在播放页会变成长按并弹出「分享给朋友」浮层（见
    ``Device.tap`` / ``Device.swipe``）。浮层会盖住标题和集数锚点，
    识别后按返回关闭，不能当成离开详情页。

结束条件
    1. **左上角红包控件从「看短剧」变成「查看收益/查收益」→ 任务完成**，
       立即结束。这是唯一的正常结束条件；累计时长默认不限，不会因为
       「时间到了」提前退出；
    2. 识别不到详情页锚点（广告/推荐视频/转场等）时等 ``ad_skip_wait``
       （默认 10 秒）后上滑；连续 ``max_dead``（默认 5）次仍没有锚点，
       退出当前短剧换下一部（回任务中心重进最多 ``max_reentries`` 次），
       重进次数用尽仍无锚点才结束；
    3. 调试参数 ``max_minutes`` / ``max_dramas`` / ``max_episodes`` 达到上限。
"""
import logging
import random
import time

from .. import spec as config
from .... import timing
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                           task_progress)

log = logging.getLogger(__name__)


class _DramaState:
    """一个观看片段的状态：标题/当前集/总集数。"""

    def __init__(self, title=None, current=None, total=None):
        self.title = title
        self.current = current
        self.total = total
        self.episodes = 0
        # 连续读不到详情页锚点的次数：转场/浮层造成的瞬时缺失不算离开
        self.left_marks = 0


class WatchShortDramaTask(BaseTask):
    name = "看短剧领金币"

    def __init__(self, max_minutes: float = None, max_episodes: int = 0,
                 max_dramas: int = 0,
                 sample_interval: float = None,
                 max_dead: int = None,
                 episode_seconds_min: float = None,
                 episode_seconds_max: float = None,
                 rotate_minutes_min: float = None,
                 rotate_minutes_max: float = None,
                 ad_skip_wait: float = None,
                 entry_scrolls: int = None,
                 swipe_delay_min: float = None,
                 swipe_delay_max: float = None,
                 status_check_interval: float = None,
                 status_check_episodes: int = None,
                 max_reentries: int = None):
        """
        max_minutes: 调试用累计观看上限（分钟，0 = 不限，默认 0）
        max_episodes: 调试用，最多看多少集后结束（0 = 按结束条件）
        max_dramas: 调试用，最多看多少部短剧后结束（0 = 按结束条件）
        sample_interval: 集数/完成状态轮询间隔（秒）
        max_dead: 连续多少次找不到短剧入口后结束
        max_reentries: 连续无入口时回任务中心入口重进短剧频道的次数上限
        episode_seconds_min / episode_seconds_max: 每集观看多少秒后上滑下一集
        rotate_minutes_min / rotate_minutes_max: 一部短剧看多少分钟后换下一部
        ad_skip_wait: 看到广告多少秒后尝试上滑跳过
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        swipe_delay_min / swipe_delay_max: 上滑前的随机延时
        status_check_interval: 详情页内每隔多少秒回信息流确认红包控件（0 = 不检查）
        status_check_episodes: 每看多少集回信息流确认一次（0 = 不检查）
        """
        self.max_minutes = (config.SHORT_DRAMA_MAX_MINUTES
                            if max_minutes is None else max_minutes)
        self.max_episodes = max_episodes
        self.max_dramas = max_dramas
        self.sample_interval = (config.SHORT_DRAMA_SAMPLE_INTERVAL
                                if sample_interval is None else sample_interval)
        self.max_dead = (config.SHORT_DRAMA_MAX_DEAD
                         if max_dead is None else max_dead)
        self.max_reentries = (
            config.SHORT_DRAMA_MAX_REENTRIES
            if max_reentries is None else max_reentries)
        self.episode_seconds_min = (
            config.SHORT_DRAMA_EPISODE_SECONDS_MIN
            if episode_seconds_min is None else episode_seconds_min)
        self.episode_seconds_max = (
            config.SHORT_DRAMA_EPISODE_SECONDS_MAX
            if episode_seconds_max is None else episode_seconds_max)
        if self.episode_seconds_min > self.episode_seconds_max:
            self.episode_seconds_min, self.episode_seconds_max = (
                self.episode_seconds_max, self.episode_seconds_min)
        self.rotate_minutes_min = (
            config.SHORT_DRAMA_ROTATE_MINUTES_MIN
            if rotate_minutes_min is None else rotate_minutes_min)
        self.rotate_minutes_max = (
            config.SHORT_DRAMA_ROTATE_MINUTES_MAX
            if rotate_minutes_max is None else rotate_minutes_max)
        if self.rotate_minutes_min > self.rotate_minutes_max:
            self.rotate_minutes_min, self.rotate_minutes_max = (
                self.rotate_minutes_max, self.rotate_minutes_min)
        self.ad_skip_wait = (config.SHORT_DRAMA_AD_SKIP_WAIT
                             if ad_skip_wait is None else ad_skip_wait)
        self.entry_scrolls = (config.SHORT_DRAMA_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.swipe_delay_min = (config.SWIPE_DELAY_MIN
                                if swipe_delay_min is None else swipe_delay_min)
        self.swipe_delay_max = (config.SWIPE_DELAY_MAX
                                if swipe_delay_max is None else swipe_delay_max)
        if self.swipe_delay_min > self.swipe_delay_max:
            self.swipe_delay_min, self.swipe_delay_max = (
                self.swipe_delay_max, self.swipe_delay_min)
        self.status_check_interval = (
            config.SHORT_DRAMA_STATUS_CHECK_INTERVAL
            if status_check_interval is None else status_check_interval)
        self.status_check_episodes = (
            config.SHORT_DRAMA_STATUS_CHECK_EPISODES
            if status_check_episodes is None else status_check_episodes)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.reward_finished():
            log.info("红包已变成「%s」，今日短剧任务已完成，跳过「%s」",
                     config.SHORT_DRAMA_EARNINGS_TEXT, self.name)
            return TaskResult.done("今日已完成", code="done.already_done",
                                   state="reward_finished")
        if page.is_drama_page():
            return True
        # 全局入口兼容：信息流当前视频左下角有「看全集」或「…完整短剧…」
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if feed.is_visible() and page.has_entry():
            return True
        # 任务中心列表很长且懒加载，入口经常不在当前屏；这里只确认在任务
        # 中心，具体入口由 start() 回顶后逐屏查找（找不到会抛
        # TaskUnavailableError），避免瞬时看不到行就误判任务不可用。
        return ctx.center.is_task_center()

    def is_done(self, ctx) -> bool | None:
        """短剧页左上角变成「查看收益」= 已完成；任务中心行进度兜底。"""
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.is_drama_page():
            return page.reward_finished()
        if page.reward_finished():
            return True
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.daily_task_progress(config.SHORT_DRAMA_TASK_TITLE)
        if progress is None:
            return None
        return progress[0] >= progress[1]

    def start(self, ctx) -> bool | TaskResult:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page.reward_finished():
            log.info("红包已变成「%s」，今日短剧任务已完成，跳过「%s」",
                     config.SHORT_DRAMA_EARNINGS_TEXT, self.name)
            return TaskResult.done("今日已完成", code="done.already_done",
                                   state="reward_finished")
        if page.in_detail():
            log.info("已在短剧详情页")
            return True

        # 信息流/短剧频道当前视频有剧集入口：看全集或任务进行中的
        # 「观看完整短剧，继续领金币」，遇到哪个点哪个，直接进入剧集。
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if page.has_entry() and (feed.is_visible() or page.is_visible()):
            entry = page.entry()
            label = page.entry_label(entry) if entry is not None else ""
            log.info("当前信息流有短剧入口「%s」（%s），直接进入剧集",
                     label, page.entry_kind(entry))
            if page.enter_entry():
                return True
            log.warning("点击「%s」后未进入详情页，交由任务主循环重试", label)
            return True
        if page.is_visible():
            # 在短剧频道但当前视频没有入口：交给 run() 上滑找下一部
            log.info("已在短剧频道，当前视频没有剧集入口，交由主循环查找")
            return True

        entry = require_task_entry(
            ctx, "watch-short-drama", config.SHORT_DRAMA_TASK_TITLE,
            scrolls=self.entry_scrolls)
        if entry is None:
            return False
        log.info("点击「%s」标题（按钮=%r）@ %s", entry.display_name,
                 entry.button_text, entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)

        if self._wait_ready(page, config.SHORT_DRAMA_ENTER_TIMEOUT):
            log.info("已进入短剧页")
            return True

        # 点击可能先落到广告/非短剧内容（没有领金币控件）。只要已经
        # 离开任务中心，就交给 run() 按「找入口 → 没有就上滑」处理。
        if not ctx.center.is_task_center():
            log.warning("未识别到短剧控件，但已离开任务中心（可能是广告页），"
                        "交由任务主循环处理")
            return True
        log.warning("点击后仍在任务中心，未进入短剧频道")
        return False

    def run(self, ctx) -> TaskResult:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        watched = 0.0
        episodes = 0
        dramas = 0
        dead = 0
        total_hint = None
        current_title = None
        drama_watched = 0.0
        rotate_after = self._rotate_seconds()
        limit = self.max_minutes * 60.0 if self.max_minutes else 0.0
        checked_watched = 0.0
        checked_episodes = 0
        reentries = 0

        while True:
            task_progress(ctx, "短剧观看")
            if limit and watched >= limit:
                log.info("累计观看 %.1f 分钟，达到调试上限 %.1f 分钟，结束「%s」",
                         watched / 60.0, self.max_minutes, self.name)
                return TaskResult.limited(
                    "达到调试上限", code="limit.cap",
                    watched_seconds=round(watched, 1))
            if self.max_dramas and dramas >= self.max_dramas:
                log.info("达到调试上限 %d 部短剧，结束「%s」",
                         self.max_dramas, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap",
                                          dramas=dramas, episodes=episodes)
            if self.max_episodes and episodes >= self.max_episodes:
                log.info("达到调试上限 %d 集，结束「%s」",
                         self.max_episodes, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap",
                                          dramas=dramas, episodes=episodes)

            screen = page.snapshot()
            # ---- 统一弹窗守卫：关闭分享浮层/挽留弹窗等遮挡后再判定页面 ----
            if not self._clear_popups(ctx, page, screen, purpose="keep"):
                log.warning("短剧弹窗无法关闭，交由框架恢复")
                return TaskResult.blocked(
                    "短剧弹窗无法关闭", episodes=episodes, dramas=dramas)
            if page.popups_cleared() if hasattr(page, "popups_cleared") else False:
                screen = page.snapshot()

            # 红包控件变成「查看收益/查收益」= 任务完成，立即结束
            if page.reward_finished(screen):
                log.info("红包已变成「%s」，今日短剧任务完成，结束「%s」",
                         page.earnings_label(screen), self.name)
                return TaskResult.done("红包已变成查看收益",
                                       watched_seconds=round(watched, 1))

            # ---- 不在详情页：广告 / 入口 / 上滑 —---
            if not page.in_detail(screen):
                total_hint = page.episode(screen)[1] or total_hint

                if page.is_ad(screen):
                    if self._skip_ad(ctx, page):
                        dead = 0
                    else:
                        dead += 1
                        if dead >= self.max_dead:
                            log.info("连续 %d 次无法跳过广告，结束「%s」",
                                     self.max_dead, self.name)
                            return TaskResult.blocked(
                                "连续无法跳过广告", dead=dead,
                                episodes=episodes, dramas=dramas)
                    continue

                if page.has_continue_hint(screen):
                    # 剧集播完/上滑落到推荐视频：底部提示「上滑继续观看短剧」，
                    # 直接上滑继续，不计入「无入口」次数。
                    log.info("出现「%s」提示，上滑继续观看",
                             config.SHORT_DRAMA_CONTINUE_HINT)
                    if self._next_video(ctx, page):
                        dead = 0
                    continue

                entry = page.entry(screen)
                if entry is not None:
                    label = page.entry_label(entry)
                    log.info("点击「%s」（%s）进入剧集", label,
                             page.entry_kind(entry))
                    if page.enter_entry(screen):
                        dead = 0
                    else:
                        dead += 1
                        log.warning("点击「%s」后未进入详情页（连续 %d/%d）",
                                    label, dead, self.max_dead)
                        if dead >= self.max_dead:
                            log.info("连续 %d 次无法进入短剧详情页，结束「%s」",
                                     self.max_dead, self.name)
                            return TaskResult.blocked(
                                "连续无法进入短剧详情页", last_entry=label,
                                dead=dead, episodes=episodes,
                                dramas=dramas)
                        self._next_video(ctx, page)
                    continue

                # 离开详情后可能先落在任务中心（GrowthRnActivity）：
                # 优先点任务入口重新进入短剧频道，不把任务中心当信息流上滑。
                if ctx.center is not None and ctx.center.is_task_center():
                    if (reentries < self.max_reentries
                            and self._reenter_channel(ctx, page)):
                        reentries += 1
                        dead = 0
                        continue
                    dead += 1
                    if dead >= self.max_dead:
                        log.info("连续 %d 次停留在任务中心，结束「%s」",
                                 self.max_dead, self.name)
                        return TaskResult.blocked(
                            "停留在任务中心", dead=dead,
                            episodes=episodes, dramas=dramas)
                    log.info("当前在任务中心（连续 %d/%d），返回首页信息流",
                             dead, self.max_dead)
                    ctx.device.press_back()
                    time.sleep(1.5)
                    continue

                # 识别不到短剧详情页锚点（广告、继续观看提示、推荐视频、转场等）：
                # 先等 ad_skip_wait 秒再确认，仍没有锚点/入口才上滑继续；
                # 连续 max_dead 次仍没有锚点，退出当前短剧换下一部。
                log.info("未识别到短剧详情页，等待 %.0f 秒后上滑",
                         self.ad_skip_wait)
                time.sleep(self.ad_skip_wait)
                screen = page.snapshot()
                if (page.reward_finished(screen)
                        or page.in_detail(screen)
                        or page.has_entry(screen)):
                    dead = 0
                    continue
                dead += 1
                log.info("连续 %d/%d 次未识别到短剧详情页，上滑继续",
                         dead, self.max_dead)
                if dead >= self.max_dead:
                    # 连续无锚点：退出当前短剧换下一部；重进次数用尽才结束。
                    if reentries >= self.max_reentries:
                        log.info("连续 %d 次未识别到短剧详情页，且重进 %d 次"
                                 "仍失败，结束「%s」", dead, reentries, self.name)
                        return TaskResult.blocked(
                            "连续未识别到短剧详情页", dead=dead,
                            episodes=episodes, dramas=dramas)
                    reentries += 1
                    log.info("连续 %d 次未识别到短剧详情页，退出当前短剧换下一部",
                             dead)
                    self._leave_and_next(ctx, page)
                    dead = 0
                    continue
                self._next_video(ctx, page)
                continue

            # ---- 已在详情页 ----
            dead = 0
            title = page.title(screen)
            if title is not None and title != current_title:
                dramas += 1
                current_title = title
                drama_watched = 0.0
                rotate_after = self._rotate_seconds()
                log.info("▶ 第 %d 部短剧「%s」（累计观看 %.1f 分钟）",
                         dramas, title, watched / 60.0)
            else:
                log.info("▶ 继续观看「%s」（戏剧累计 %.1f 分钟，总累计 %.1f 分钟）",
                         current_title or "短剧", drama_watched / 60.0,
                         watched / 60.0)

            # 同一部短剧看够 30~40 分钟：退出并刷新到下一部，避免无效时长
            if drama_watched >= rotate_after:
                log.info("本剧「%s」累计观看 %.1f 分钟，跳出当前短剧，刷新下一部",
                         current_title or "短剧", drama_watched / 60.0)
                self._leave_and_next(ctx, page)
                current_title = None
                drama_watched = 0.0
                rotate_after = self._rotate_seconds()
                continue

            # 详情页没有左上角红包控件（「查看收益」只在信息流出现）：
            # 按时间/集数周期回信息流确认任务是否已完成。
            if self._status_check_due(watched, episodes, checked_watched,
                                      checked_episodes):
                checked_watched = watched
                checked_episodes = episodes
                log.info("回信息流确认任务状态（累计 %.1f 分钟，%d 集）",
                         watched / 60.0, episodes)
                if self._check_status_on_feed(ctx, page):
                    log.info("红包已变成「%s」，今日短剧任务完成，结束「%s」",
                             page.earnings_label(), self.name)
                    return TaskResult.done(
                        "红包已变成查看收益",
                        watched_seconds=round(watched, 1))
                continue

            state = _DramaState(title, *page.episode(screen))
            if state.total is None and total_hint:
                state.total = total_hint
            total_hint = None
            log.info("  当前：%s%s", state.title or "短剧",
                     f" 第{state.current}/{state.total}集"
                     if state.current else "")

            outcome, seconds = self._watch_episode(ctx, page, state)
            watched += seconds
            drama_watched += seconds

            if outcome == "reward_done":
                log.info("红包已变成「%s」，今日短剧任务完成，结束「%s」",
                         page.earnings_label(), self.name)
                return TaskResult.done("红包已变成查看收益",
                                       watched_seconds=round(watched, 1))
            if outcome == "ad":
                # 广告不计入「看了一集」
                if not self._skip_ad(ctx, page):
                    dead += 1
                    if dead >= self.max_dead:
                        log.info("连续 %d 次无法跳过广告，结束「%s」",
                                 self.max_dead, self.name)
                        return TaskResult.blocked(
                            "连续无法跳过广告", dead=dead,
                            episodes=episodes, dramas=dramas)
                continue

            episodes += 1
            if outcome == "left":
                # 详情页锚点读不到（广告/推荐视频/转场等），下一轮等待确认后
                # 上滑继续。
                log.info("详情页锚点消失（本段 %.1f 分钟，本剧 %.1f 分钟，"
                         "累计 %.1f 分钟）", seconds / 60.0,
                         drama_watched / 60.0, watched / 60.0)
                continue
            if outcome == "finished":
                log.info("本剧结束（本剧累计 %.1f 分钟），切换下一部短剧",
                         drama_watched / 60.0)
                self._leave_and_next(ctx, page)
                current_title = None
                drama_watched = 0.0
                rotate_after = self._rotate_seconds()
                continue
            # "advanced"：已成功上滑到下一集，继续看新的一集

    def finish(self, ctx) -> None:
        page = ctx.nav.view(ModuleId.SHORT_DRAMA)
        if page is not None and page.is_drama_page():
            log.info("收尾：按模块策略退出短剧页")
        super().finish(ctx)

    # ---------- 单集 ----------
    def _wait_ready(self, page, timeout: float) -> bool:
        """等待短剧页出现；若先出现「看全集/完整短剧」入口则点进去。"""

        def step():
            if page.in_detail():
                return "page"
            if page.has_entry():
                return "entry"
            if page.is_drama_page():
                return "page"
            return None

        result = timing.poll(step, timeout, interval=0.5,
                             desc="进入短剧频道")
        if result == "entry":
            entry = page.entry()
            label = page.entry_label(entry) if entry is not None else ""
            log.info("点击「%s」（%s）进入剧集", label,
                     page.entry_kind(entry))
            return page.enter_entry()
        return result == "page"

    def _episode_seconds(self) -> float:
        return random.uniform(self.episode_seconds_min,
                              self.episode_seconds_max)

    def _rotate_seconds(self) -> float:
        return random.uniform(self.rotate_minutes_min,
                              self.rotate_minutes_max) * 60.0

    def _watch_episode(self, ctx, page, state):
        """观看当前集直到：观看目标时长/广告/离开/任务完成/切换短剧。

        每集只看到 ``episode_seconds`` 就上滑下一集，不等待自然播完。
        返回 ``(outcome, watched_seconds)``；outcome 为 ``advanced`` /
        ``left`` / ``ad`` / ``finished`` / ``reward_done``。
        """
        target = self._episode_seconds()
        watched = 0.0
        since_episode = 0.0
        log.info("  本集最多看 %.0f 秒后上滑下一集", target)

        while True:
            step = max(0.1, min(self.sample_interval,
                                target - since_episode))
            time.sleep(step)
            watched += step
            since_episode += step

            screen = page.snapshot()
            stop = self._check(page, screen, state)
            if stop == "episode":
                # 已自然切到下一集：重新计时
                since_episode = 0.0
            elif stop is not None:
                return stop, watched

            if since_episode >= target:
                return self._advance_episode(ctx, page, state, watched,
                                             since_episode)

    # ---------- 状态判定 ----------
    def _check(self, page, screen, state) -> str | None:
        """检查页面状态；命中事件返回原因，否则 None。

        返回值：``reward_done`` / ``ad`` / ``left`` / ``finished`` /
        ``episode``（已切到下一集）/ None。
        """
        # 红包控件从「看短剧」变成「查看收益/查收益」= 任务完成
        if page.reward_finished(screen):
            return "reward_done"

        # 长按/注入式滑动可能弹出「分享给朋友」浮层：它盖住了详情页锚点，
        # 但不是离开详情页。关掉浮层继续看。
        if page.has_share_panel(screen):
            page.dismiss_share_panel()
            return None

        if not page.in_detail(screen):
            # 只有离开详情页后才检查广告：详情页常驻的广告容器/推荐容器
            # 不能当成「正在播放广告」，否则正常剧集会被反复跳过。
            if page.is_ad(screen):
                return "ad"
            # 底部出现「上滑继续观看短剧」：剧集播完/落到推荐视频，直接
            # 判定离开详情页，由主循环上滑继续，不再等连续 N 次确认。
            if page.has_continue_hint(screen):
                return "left"
            # 转场、切集、浮层都可能让锚点短暂消失；连续 N 次读不到
            # 才认定本集播完/页面已切换，避免把正常播放误判成离开。
            state.left_marks += 1
            if state.left_marks < config.SHORT_DRAMA_LEFT_CONFIRM:
                return None
            return "left"
        state.left_marks = 0

        title = page.title(screen)
        if title and state.title and title != state.title:
            log.info("  已自动切换到下一部短剧：%s → %s", state.title, title)
            return "finished"

        current, total = page.episode(screen)
        if total is not None:
            state.total = total
        if current is not None:
            if state.current is None:
                state.current = current
            elif current != state.current:
                state.episodes += 1
                log.info("  ▶ 第 %d 集", current)
                state.current = current
                return "episode"
        return None

    def _advance_episode(self, ctx, page, state, watched, since_episode):
        """上滑进入下一集，并确认集数已变化/页面已切换。"""
        if page.has_share_panel():
            page.dismiss_share_panel()
        log.info("  本集已看 %.0f 秒，上滑下一集", since_episode)
        ctx.device.swipe_up()
        time.sleep(1.5)

        deadline = time.monotonic() + config.SHORT_DRAMA_NEXT_TIMEOUT
        while time.monotonic() < deadline:
            screen = page.snapshot()
            stop = self._check(page, screen, state)
            if stop == "episode":
                return "advanced", watched
            if stop is not None:
                return stop, watched
            time.sleep(0.5)

        log.warning("  上滑后未确认集数变化，按下一集继续")
        return "advanced", watched

    # ---------- 广告 ----------
    @staticmethod
    def _ad_active(page) -> bool:
        """只有在详情页之外、且命中广告信号时才算「正在广告」。

        详情页常驻广告容器，不能作为广告依据。
        """
        return page.is_ad() and not page.in_detail()

    def _skip_ad(self, ctx, page) -> bool:
        """看到广告后等待一会再上滑跳过；上滑无效时按返回兜底。"""
        if not self._ad_active(page):
            return True
        log.info("  检测到广告，等待 %.0f 秒后尝试上滑跳过", self.ad_skip_wait)
        time.sleep(self.ad_skip_wait)
        ctx.device.swipe_up()
        time.sleep(1.5)
        if not self._ad_active(page):
            return True
        screen = page.snapshot()
        if config.AD_ACTIVITY_HINT in getattr(screen, "activity", ""):
            # 奖励视频 Activity 有专门的「再看1个」挽留框，交给广告模块退出
            log.info("  上滑后仍是奖励广告页，按广告模块策略退出")
            ctx.nav.step_out(ModuleId.AD_VIDEO)
            time.sleep(1.0)
            return not self._ad_active(page)
        log.info("  上滑后仍是广告，按返回退出")
        ctx.device.press_back()
        time.sleep(1.5)
        return not self._ad_active(page)

    # ---------- 切换 ----------
    def _status_check_due(self, watched, episodes, checked_watched,
                          checked_episodes) -> bool:
        if (self.status_check_interval
                and watched - checked_watched >= self.status_check_interval):
            return True
        if (self.status_check_episodes
                and episodes - checked_episodes >= self.status_check_episodes):
            return True
        return False

    def _check_status_on_feed(self, ctx, page) -> bool:
        """回短剧信息流读红包控件：已变成「查看收益」返回 True。

        未完成时重新点击当前出现的入口（看全集或完整短剧 CTA）回到详情页。
        """
        self._leave_detail(ctx, page)
        self._ensure_feed(ctx, page)
        screen = page.snapshot()
        if page.reward_finished(screen):
            return True
        entry = page.entry(screen)
        if entry is not None:
            label = page.entry_label(entry)
            log.info("任务未完成，点击「%s」（%s）继续观看", label,
                     page.entry_kind(entry))
            if not page.enter_entry(screen):
                log.warning("点击「%s」后未进入详情页，交由主循环重试", label)
        return False

    def _ensure_feed(self, ctx, page, max_steps: int = 4) -> bool:
        """离开详情后把设备带到短剧信息流/首页视频流。

        实测按返回有时直接回 HomeActivity 短剧信息流（入口还在），有时先
        落 GrowthRnActivity（任务中心），需要再返回一次。返回 True 表示
        已有入口或在普通信息流上，可以继续找入口/上滑。
        """
        for _ in range(max_steps):
            screen = page.snapshot()
            self._clear_popups(ctx, page, screen, purpose="leave")
            if page.in_detail(screen):
                ctx.device.press_back()
                time.sleep(1.5)
                continue
            if page.entry(screen) is not None:
                return True
            if ctx.center is not None and ctx.center.is_task_center():
                log.info("离开详情后落在任务中心，返回首页信息流")
                ctx.device.press_back()
                time.sleep(1.5)
                continue
            feed = ctx.nav.view(ModuleId.VIDEO_FEED)
            try:
                if feed is not None and feed.is_visible():
                    return True
            except Exception:
                pass
            return False
        return False

    @staticmethod
    def _clear_popups(ctx, page, screen=None, purpose: str = "keep") -> bool:
        """调用页面级短剧弹窗守卫（真实 ShortDramaView 提供）。

        测试替身若未实现 ``clear_popups`` 则直接放行，保留原行为。
        """
        clear = getattr(page, "clear_popups", None)
        if not callable(clear):
            return True
        try:
            return bool(clear(screen, purpose=purpose))
        except TypeError:
            return bool(clear(screen))

    def _leave_detail(self, ctx, page) -> bool:
        """退出短剧详情页，回到信息流/短剧频道。

        若「确定要离开吗」挽留框已经弹出，即使 ``in_detail`` 因锚点被遮挡
        而返回 False，也必须通过守卫（purpose="leave"）点「狠心离开」真正
        退出，不能带着弹窗去任务中心滚动查找。
        """
        screen = page.snapshot()
        self._clear_popups(ctx, page, screen, purpose="leave")
        if hasattr(page, "popups_cleared") and page.popups_cleared():
            screen = page.snapshot()

        for _ in range(2):
            if not page.in_detail(screen):
                return True
            log.info("退出短剧详情页")
            ctx.nav.step_out(ModuleId.SHORT_DRAMA)
            # 等转场完成再决定要不要再点一次；中途若弹出挽留框立即点离开
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                screen = page.snapshot()
                self._clear_popups(ctx, page, screen, purpose="leave")
                if not page.in_detail(screen):
                    return True
                time.sleep(0.5)
            if not page.in_detail(page.snapshot()):
                return True
        if page.in_detail(page.snapshot()):
            ctx.device.press_back()
            time.sleep(1.5)
        return page.wait_left_detail(config.SHORT_DRAMA_NEXT_TIMEOUT)

    def _next_video(self, ctx, page) -> bool:
        """上滑到下一条视频（下一集/下一部短剧），等待短剧页出现。"""
        # 详情页上的分享浮层会吃掉上滑手势，先关掉再滑。
        if page.has_share_panel():
            page.dismiss_share_panel()
        timing.pause(self.swipe_delay_min, self.swipe_delay_max,
                     "  %.1fs 后上滑下一个视频")
        ctx.device.swipe_up()
        time.sleep(1.5)
        return timing.wait_until(
            lambda: page.is_drama_page() or page.has_entry(),
            config.SHORT_DRAMA_NEXT_TIMEOUT, interval=0.5,
            desc="等待下一部短剧")

    def _reenter_channel(self, ctx, page) -> bool:
        """回任务中心「看短剧领金币」入口重新进入短剧频道。

        换剧后落到通用信息流，或连续多条信息流没有入口时，用任务入口
        重新进入短剧频道刷新到短剧内容，而不是在信息流里继续盲滑或直接
        放弃。入口缺失/进入失败返回 False，由调用方按原逻辑兜底。
        """
        center = getattr(ctx, "center", None)
        if center is None:
            return False
        try:
            entry = require_task_entry(
                ctx, "watch-short-drama", config.SHORT_DRAMA_TASK_TITLE,
                scrolls=self.entry_scrolls)
        except TaskUnavailableError as e:
            log.warning("重新进入短剧频道失败：%s", e.reason or e)
            return False
        if entry is None:
            log.warning("重新进入短剧频道失败：未能进入任务中心")
            return False
        log.info("重新进入短剧频道：点击「%s」标题（按钮=%r）",
                 entry.display_name, entry.button_text)
        ctx.device.click_bounds(entry.title_click_bounds)
        if self._wait_ready(page, config.SHORT_DRAMA_ENTER_TIMEOUT):
            log.info("已重新进入短剧页")
            return True
        log.warning("点击任务入口后未进入短剧页")
        return False

    def _leave_and_next(self, ctx, page) -> None:
        """退出当前详情页并刷新到下一部短剧。

        优先留在短剧频道信息流里上滑刷新；退出后落到任务中心或没有入口
        的通用信息流时，回任务中心入口重新进入短剧频道。
        """
        self._leave_detail(ctx, page)
        if ctx.center is not None and ctx.center.is_task_center():
            if self._reenter_channel(ctx, page):
                return
        self._ensure_feed(ctx, page)
        if page.is_channel() and page.entry() is not None:
            self._next_video(ctx, page)
            return
        if self._reenter_channel(ctx, page):
            return
        self._next_video(ctx, page)
