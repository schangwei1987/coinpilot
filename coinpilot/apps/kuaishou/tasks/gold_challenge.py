"""金币大挑战：识别并完成当前可执行环节。"""
import logging
import random
import re
import time

from .. import spec as config
from ..modules.ad_video import AdSession, AdVideoView, is_live_ad_screen
from ..modules.ids import ModuleId
from ..overlays.daily_task_entry import DailyTaskEntryOverlay
from .base import search_task_entry
from ....tasks.base import (BaseTask, TaskBlockedError, TaskFailedError,
                           TaskResult, TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)
_PROGRESS_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
_VIDEO_PROGRESS_RE = re.compile(config.GOLD_CHALLENGE_VIDEO_PROGRESS_RE)
_VIDEO_COUNTDOWN_RE = re.compile(config.GOLD_CHALLENGE_VIDEO_COUNTDOWN_RE)
_CLAIM_POPUP_RE = re.compile(config.GOLD_CHALLENGE_CLAIM_POPUP_RE)
_CLAIM_COST_RE = re.compile(config.GOLD_CHALLENGE_CLAIM_POPUP_COST_RE)
_CLAIM_RENEWED_RE = re.compile(config.GOLD_CHALLENGE_CLAIM_RENEWED_RE)
_CLAIM_RENEWED_BUTTON_RE = re.compile(
    config.GOLD_CHALLENGE_CLAIM_RENEWED_BUTTON_RE)
_CLAIM_BUTTON_TEXTS = (
    config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS
    + config.GOLD_CHALLENGE_CLAIM_POPUP_TEXTS
)
_ENTRY_ACTIONS = (
    ("complete", config.GOLD_CHALLENGE_COMPLETE_ENTRY_TEXTS),
    ("claim", config.GOLD_CHALLENGE_CLAIM_ENTRY_TEXTS),
    ("signup", (config.GOLD_CHALLENGE_SIGNUP_TEXT,)),
    ("daily", (config.GOLD_CHALLENGE_DAILY_OPEN_TEXT,)),
)
# 活动页「今日任务」子任务：按 (环节, 行标题, 待完成按钮文案) 精确匹配。
# 打卡任务放最前：只需一次点击，先完成它再处理需要跳转的视频/广告子任务。
_DAILY_SUBTASK_SPECS = (
    ("daily", config.GOLD_CHALLENGE_DAILY_TASK_TITLE,
     config.GOLD_CHALLENGE_DAILY_CLAIM_TEXTS),
    ("video", config.GOLD_CHALLENGE_VIDEO_TASK_TITLE,
     config.GOLD_CHALLENGE_VIDEO_OPEN_TEXTS),
    ("ad", config.GOLD_CHALLENGE_AD_TASK_TITLE,
     config.GOLD_CHALLENGE_AD_OPEN_TEXTS),
)
# 报名/领奖/打卡不可重复执行；看视频/看广告进度可累计，允许有限重试。
# video 的计数表示“连续未推进进度的进入次数”，进度增长后会在 run() 中重置；
# 2026-12-20 201 实测单次进入最多推进 1 分钟甚至不推进，原 3 次硬上限会在
# 第 3 次已推进 0/2→1/2 时仍判失败。
_STAGE_ATTEMPT_LIMITS = {
    "signup": 1,
    "claim": 1,
    "daily": 1,
    "video": 4,
    "ad": 2,
}
_MAX_STEPS = 16


class GoldChallengeStageError(TaskFailedError):
    """当前挑战阶段无法被安全识别或完成（业务性终态失败）。

    阶段动作不可重复执行，抛出后由框架统一采证并直接判定失败，不做
    重启重试；任务规格同时保留 max_recoveries=0 作为双保险。
    """


class GoldChallengeBlockedError(TaskBlockedError):
    """视频/广告子任务导航或等待卡住（可重复进入，交由框架恢复重试）。"""


class GoldChallengeTask(BaseTask):
    """单一金币大挑战任务；根据活动页识别报名、打卡或领奖阶段。"""

    name = "金币大挑战"
    title = config.GOLD_CHALLENGE_TASK_TITLE

    def __init__(self, video_default_seconds: float = None,
                 video_per_entry_seconds: float = None,
                 video_extra_buffer: float = None,
                 video_max_wait: float = None,
                 video_swipe_min: float = None,
                 video_swipe_max: float = None,
                 video_stall_polls: int = None):
        """
        video_default_seconds: 读不到「已观看X分钟/Y分钟」进度时的兜底观看秒数
        video_per_entry_seconds: 单次进入视频页最多等待的观看秒数；0 = 按剩余时长
        video_extra_buffer: 单次等待在观看时长外额外给的缓冲秒数
        video_max_wait: 单次进入视频页的绝对等待上限（秒）
        video_swipe_min / video_swipe_max: 读不到倒计时时两次上滑的随机间隔（秒）
        video_stall_polls: 倒计时连续多少次采样不变就认为视频停住并上滑
        """
        self.video_default_seconds = (
            config.GOLD_CHALLENGE_VIDEO_DEFAULT_SECONDS
            if video_default_seconds is None else video_default_seconds)
        self.video_per_entry_seconds = (
            config.GOLD_CHALLENGE_VIDEO_PER_ENTRY_SECONDS
            if video_per_entry_seconds is None else video_per_entry_seconds)
        self.video_extra_buffer = (
            config.GOLD_CHALLENGE_VIDEO_EXTRA_BUFFER
            if video_extra_buffer is None else video_extra_buffer)
        self.video_max_wait = (
            config.GOLD_CHALLENGE_VIDEO_MAX_WAIT
            if video_max_wait is None else video_max_wait)
        self.video_swipe_min = (
            config.GOLD_CHALLENGE_VIDEO_SWIPE_MIN
            if video_swipe_min is None else video_swipe_min)
        self.video_swipe_max = (
            config.GOLD_CHALLENGE_VIDEO_SWIPE_MAX
            if video_swipe_max is None else video_swipe_max)
        self.video_stall_polls = (
            config.GOLD_CHALLENGE_VIDEO_STALL_POLLS
            if video_stall_polls is None else video_stall_polls)
        self._entry_attempted = False
        self._entry_stage = None
        self._stage_attempts = {}
        self._video_watched = None

    def can_start(self, ctx) -> bool:
        return (not self._entry_attempted
                and ctx.center.is_task_center())

    def start(self, ctx) -> bool:
        if self._entry_attempted or not ctx.center.is_task_center():
            return False

        close_button = ctx.nav.overlays.close_button
        candidate = close_button.find(kinds=("label",))
        if candidate is not None:
            close_button.click(candidate)
            time.sleep(config.CLOSE_TAP_WAIT)
            if close_button.find(kinds=("label",)) is not None:
                raise GoldChallengeStageError(
                    "任务入口仍被弹窗遮挡，停止且不点击背景任务")
            log.info("已关闭遮挡金币大挑战入口的弹窗")

        entry = self._find_entry(ctx)
        if entry is None:
            log.warning("未找到任务入口「%s」", self.title)
            raise TaskUnavailableError(
                "未找到任务入口", {"task": self.title})
        stage, button_text, bounds, screen, row = entry
        self._entry_attempted = True
        self._entry_stage = stage
        ctx.task_entry = row
        if stage == "complete":
            log.info("金币大挑战入口显示「%s」，今天已完成，不点击进入",
                     button_text)
            return True

        # 入口点击范围取同一行标题左侧区域，避开右侧遮挡。
        click_bounds = bounds

        log.info("识别到金币大挑战「%s」环节，点击「%s」入口 @ %s",
                 stage, button_text, click_bounds)
        ctx.device.click_bounds(click_bounds)
        return True

    def run(self, ctx) -> TaskResult:
        if self._entry_stage == "complete":
            log.info("金币大挑战今日任务已完成，跳过")
            return TaskResult.done("今日已完成", code="done.already_done",
                                   stage="complete")
        screen = self._event_screen(ctx)
        screen = self._ensure_daily_card(ctx, screen)
        for _ in range(_MAX_STEPS):
            stage, payload = self._event_action(ctx, screen)
            if stage is None:
                screen = self._wait_stage_ready(ctx, screen)
                stage, payload = self._event_action(ctx, screen)
            if stage == "complete":
                log.info("金币大挑战当前可见环节已完成或暂无待领奖项")
                return TaskResult.done(
                    "当前可见环节已完成或暂无待领奖项",
                    entry_stage=self._entry_stage)
            if stage is None:
                raise GoldChallengeStageError(
                    "无法安全识别金币大挑战当前环节，停止操作")
            if stage == "video":
                self._note_video_progress(payload)
            attempts = self._stage_attempts.get(stage, 0)
            limit = _STAGE_ATTEMPT_LIMITS.get(stage, 1)
            if attempts >= limit:
                if stage in ("video", "ad"):
                    evidence = {"stage": stage, "attempts": attempts,
                                "limit": limit}
                    if stage == "video" and payload is not None:
                        progress = _video_progress(
                            getattr(payload, "description", ""))
                        if progress is not None:
                            evidence["video_progress"] = list(progress)
                    raise GoldChallengeBlockedError(
                        f"金币大挑战「{stage}」已尝试 {limit} 次仍未完成，"
                        "交由框架恢复", evidence=evidence)
                raise GoldChallengeStageError(
                    f"「{stage}」动作已尝试过，不重复点击")
            self._stage_attempts[stage] = attempts + 1

            if stage == "signup":
                self._submit_signup(ctx, payload)
                screen = self._event_screen(ctx)
            elif stage == "daily":
                outcome = self._submit_daily_checkin(ctx, screen, payload)
                if isinstance(outcome, TaskResult):
                    return outcome
                screen = outcome or self._event_screen(ctx)
            elif stage == "video":
                outcome = self._submit_watch_video(ctx, screen, payload)
                if isinstance(outcome, TaskResult):
                    return outcome
                screen = outcome or self._event_screen(ctx)
            elif stage == "ad":
                outcome = self._submit_watch_ad(ctx, screen, payload)
                if isinstance(outcome, TaskResult):
                    return outcome
                screen = outcome or self._event_screen(ctx)
            elif stage == "claim":
                self._submit_claim(ctx, payload)
                return TaskResult.done("领奖完成", stage=stage)
            else:
                raise GoldChallengeStageError(
                    f"未知的金币大挑战环节：{stage}")
            screen = self._ensure_daily_card(ctx, screen)
        raise GoldChallengeStageError(
            "金币大挑战环节发生变化过多，停止本次执行")

    def finish(self, ctx) -> None:
        # 执行结束（含失败后的恢复）要清空入口/环节状态：恢复重试会再次
        # 调用 start，必须允许重新进入活动页，否则重试只会得到
        # 「start returned False」。start 自身抛异常时不会走到 finish，
        # 入口点击仍然只发生一次。
        self._entry_attempted = False
        self._entry_stage = None
        self._stage_attempts.clear()
        self._video_watched = None
        if not ctx.nav.ensure(ModuleId.TASK_CENTER):
            log.warning("金币大挑战结束后未能返回任务中心")

    def _note_video_progress(self, row) -> None:
        """看视频打卡进度推进时重置连续未推进计数。"""
        progress = _video_progress(getattr(row, "description", ""))
        if progress is None:
            return
        watched, required = progress
        if self._video_watched is None:
            self._video_watched = watched
            self._stage_attempts["video"] = 0
        elif watched > self._video_watched:
            log.info("「看视频打卡」进度推进：%d/%d → %d/%d，重置尝试计数",
                     self._video_watched, required, watched, required)
            self._video_watched = watched
            self._stage_attempts["video"] = 0

    def _find_entry(self, ctx):
        """统一入口查找：当前屏 → 回顶到顶 → 逐屏下滑。"""
        return search_task_entry(
            ctx, lambda screen: self._entry_on_screen(ctx, screen),
            scrolls=config.GOLD_CHALLENGE_ENTRY_SCROLLS, label=self.name)

    def _entry_on_screen(self, ctx, screen):
        # 标题用于确认任务身份；按钮只用于确定当前挑战环节。
        rows = ctx.center.find_task_rows("gold-challenge", screen=screen)
        if not rows:
            return None
        if len(rows) > 1:
            log.warning("金币大挑战标题命中多行，拒绝选择入口")
            raise GoldChallengeStageError(
                "金币大挑战标题命中多行，无法安全选择入口",
                evidence={"rows": [row.title for row in rows]})
        row = rows[0]
        screen, row = self._settle_entry_row(ctx, screen, row)
        if row is None:
            return None
        for stage, button_texts in _ENTRY_ACTIONS:
            if row.button_text in button_texts:
                return (stage, row.button_text, row.title_click_bounds,
                        screen, row)
        log.error("金币大挑战入口按钮未定义：%r（标题=%r 描述=%r）",
                  row.button_text, row.title, row.description)
        raise GoldChallengeStageError(
            f"金币大挑战入口按钮未定义：{row.button_text!r}",
            evidence={"title": row.title, "description": row.description,
                      "button": row.button_text})

    def _settle_entry_row(self, ctx, screen, row):
        """命中入口后把标题滚到屏幕中部再重新解析按钮。

        任务中心列表滚到底部时，行可能只露出半截并被底部导航栏覆盖；
        先滚动居中再读按钮，避免把底栏节点（如「我」）误当成行按钮。
        """
        settle = getattr(ctx.center, "settle_title_screen", None)
        if not callable(settle):
            return screen, row
        settled = settle(row.title, screen)
        if settled is None or settled is screen:
            return screen, row
        rows = ctx.center.find_task_rows("gold-challenge", screen=settled)
        if len(rows) != 1:
            log.warning("金币大挑战标题居中滚动后命中 %d 行，重新查找入口",
                        len(rows))
            return settled, None
        return settled, rows[0]

    def _event_screen(self, ctx):
        deadline = time.monotonic() + config.GOLD_CHALLENGE_PAGE_WAIT
        screen = None
        while True:
            screen = ctx.nav.snapshot()
            if _is_gold_challenge_page(screen):
                return screen
            if _screen_has_any(screen, config.GOLD_CHALLENGE_INELIGIBLE_HINTS):
                # 实测 202：点「去报名」后 KwaiRnActivity 弹出「不符合活动规则，
                # 不能参与活动」。这是账号不具备参与资格，不是页面卡死或
                # 业务失败：按 UNAVAILABLE 结束，不等待超时也不触发恢复重试。
                log.info("金币大挑战页面提示「不符合活动规则/不能参与活动」，"
                         "当前账号不符合参与资格，跳过")
                raise TaskUnavailableError(
                    "不符合活动参与规则",
                    {"stage": self._entry_stage or "signup",
                     "title": self.title})
            if _is_foreign_challenge_page(screen):
                # 进了别的活动页（如「投币瓜分百亿金币」3 天挑战 H5），
                # 立刻停止并说明原因，不要干等超时，更不要在新页面上操作。
                raise GoldChallengeStageError(
                    "进入了「%s」活动页，不是金币大挑战，停止当前阶段 (%s/%s)"
                    % (config.GOLD_CHALLENGE_FOREIGN_TITLE,
                       screen.pkg, screen.activity))
            if time.monotonic() >= deadline:
                raise GoldChallengeStageError(
                    "等待金币大挑战活动页超时，停止当前阶段 "
                    f"({screen.pkg}/{screen.activity})")
            task_progress(ctx, "等待金币大挑战活动页")
            time.sleep(config.GOLD_CHALLENGE_PAGE_POLL_INTERVAL)

    def _wait_stage_ready(self, ctx, screen):
        """活动页已识别但环节未出现时短暂等待 RN 浮层渲染。

        实测 0.201：进入领奖活动页时主页面文案先可见，领奖浮层晚 1~2 秒
        才渲染；期间既无领奖按钮也无今日任务，若立刻判失败会错过浮层。
        """
        if not _is_gold_challenge_page(screen):
            return screen
        deadline = (time.monotonic()
                    + config.GOLD_CHALLENGE_STAGE_SETTLE_TIMEOUT)
        while time.monotonic() < deadline:
            task_progress(ctx, "等待金币大挑战页面加载")
            time.sleep(config.GOLD_CHALLENGE_STAGE_SETTLE_POLL_INTERVAL)
            screen = ctx.nav.snapshot()
            if not _is_gold_challenge_page(screen):
                continue
            stage, _ = self._event_action(ctx, screen)
            if stage is not None:
                return screen
        return screen

    def _event_action(self, ctx, screen):
        claim_bounds = _claim_button_bounds(screen)
        if claim_bounds is not None:
            return "claim", claim_bounds

        if _screen_has_any(
                screen, config.GOLD_CHALLENGE_CLAIMED_HINTS):
            return "complete", None

        if _claim_page_done(screen):
            return "complete", None

        if _daily_completed(screen):
            # 今日任务全部完成且完成弹窗已关闭后，活动页会替换成
            # 「已完成全部任务，明日来瓜分奖池」状态，不再显示今日任务进度。
            return "complete", None

        if _claim_popup_visible(screen):
            raise GoldChallengeStageError(
                "已识别金币大挑战领奖浮层，但未找到明确的领奖按钮")

        signup_done = _screen_has_any(
            screen, config.GOLD_CHALLENGE_SIGNUP_DONE_HINTS)
        if (not signup_done
                and self._entry_stage != "claim"
                and (self._entry_stage == "signup"
                     or _screen_has_any(
                         screen, config.GOLD_CHALLENGE_SIGNUP_HINTS))):
            signup_bounds = _signup_button_bounds(
                screen.ensure_image(ctx.device))
            if signup_bounds is not None:
                return "signup", signup_bounds

        progress = _today_progress(screen)
        if progress is not None:
            current, total = progress
            if current >= total:
                return "complete", None
            return self._daily_action(screen)

        if signup_done:
            return "complete", None
        return None, None

    def _daily_action(self, screen):
        """从「今日任务」子任务行里选一个待完成项。"""
        rows = _daily_subtask_rows(screen)
        pending = []
        unknown = []
        for key, title, open_texts, row in rows:
            if row.button_text in open_texts:
                pending.append((key, row))
            elif row.button_text == config.GOLD_CHALLENGE_SUBTASK_DONE_TEXT:
                continue
            else:
                unknown.append((title, row))
        if unknown:
            title, row = unknown[0]
            log.error("金币大挑战子任务「%s」按钮未定义：%r（描述=%r）",
                      title, row.button_text, row.description)
            raise GoldChallengeStageError(
                f"金币大挑战子任务「{title}」按钮未定义：{row.button_text!r}",
                evidence={"title": row.title, "description": row.description,
                          "button": row.button_text})
        if pending:
            return pending[0][0], pending[0][1]
        raise GoldChallengeStageError(
            "今日任务未完成，但未找到可执行的子任务按钮")

    def _ensure_daily_card(self, ctx, screen):
        """把活动页滚动到能完整看到「今日任务」子任务区。

        活动页是 RN ScrollView，小屏或刚进入时下方子任务行可能在屏幕外
        （uiautomator 给 offscreen 节点 bounds 为 [0,0][0,0]）。只有在
        已确认处于今日任务阶段、但找不到可执行子任务行时才上滑。
        """
        if not _is_gold_challenge_page(screen):
            return screen
        if self._entry_stage == "claim":
            return screen
        if (self._entry_stage == "signup"
                and _today_progress(screen) is None):
            return screen
        if _claim_popup_visible(screen) or _claim_page_done(screen):
            return screen
        try:
            if _claim_button_bounds(screen) is not None:
                return screen
        except GoldChallengeStageError:
            return screen
        if (_screen_has_any(screen, config.GOLD_CHALLENGE_SIGNUP_HINTS)
                or _screen_has_any(
                    screen, config.GOLD_CHALLENGE_SIGNUP_DONE_HINTS)):
            return screen

        for _ in range(config.GOLD_CHALLENGE_DAILY_SCROLLS):
            progress = _today_progress(screen)
            if progress is not None:
                if progress[0] >= progress[1]:
                    return screen
                if _has_actionable_subtask(screen):
                    return screen
            swipe = getattr(ctx.device, "swipe_up", None)
            if not callable(swipe):
                break
            log.info("金币大挑战今日任务区未完整显示，上滑查找子任务")
            swipe()
            time.sleep(config.GOLD_CHALLENGE_SCROLL_WAIT)
            screen = ctx.nav.snapshot()
        return screen

    def _submit_signup(self, ctx, bounds) -> None:
        if bounds is None:
            raise GoldChallengeStageError("未识别到 1000 金币报名按钮")
        log.info("已确认报名活动页及 1000 金币按钮，按授权提交一次")
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)

        result = ctx.nav.snapshot()
        if _screen_has_any(result, config.GOLD_CHALLENGE_INELIGIBLE_HINTS):
            log.info("提交报名后页面提示「不符合活动规则/不能参与活动」，"
                     "当前账号不符合参与资格")
            raise TaskUnavailableError(
                "不符合活动参与规则",
                {"stage": "signup", "title": self.title})
        if _screen_has_any(result, config.GOLD_CHALLENGE_SIGNUP_DONE_HINTS):
            log.info("活动页显示报名成功")
            return
        if (result.pkg == config.APP_PACKAGE
                and "KwaiRnActivity" in result.activity
                and _signup_button_bounds(
                    result.ensure_image(ctx.device)) is None):
            log.info("报名按钮已消失，活动状态已变化")
            return
        raise GoldChallengeStageError(
            "已提交一次报名，但页面未显示成功状态；不重试")

    def _submit_daily_checkin(self, ctx, screen, row):
        progress = _today_progress(screen)
        if progress is None:
            raise GoldChallengeStageError(
                "无法读取金币大挑战今日任务进度，停止且不打卡")
        current, total = progress
        if current >= total:
            log.info("金币大挑战今日任务已完成 %d/%d", current, total)
            return TaskResult.done(
                "今日任务已完成", stage="daily", progress=[current, total])
        bounds = row.button_bounds if row is not None else None
        if bounds is None:
            raise GoldChallengeStageError("今日打卡入口不存在，停止且不重试")

        log.info("今日任务进度 %d/%d，点击子任务「%s」按钮「%s」一次",
                 current, total, row.title, row.button_text)
        ctx.device.click_bounds(bounds)

        deadline = time.monotonic() + config.GOLD_CHALLENGE_DAILY_POLL_TIMEOUT
        while True:
            task_progress(ctx, "金币大挑战每日打卡")
            result = ctx.nav.snapshot()
            if _daily_completed(result):
                log.info("金币大挑战今日打卡完成（页面提示已完成）")
                self._dismiss_daily_done_popup(ctx, result)
                return TaskResult.done("每日打卡完成", stage="daily")
            progress = _today_progress(result)
            if progress is not None and progress[0] > current:
                if progress[0] >= progress[1]:
                    log.info("金币大挑战今日打卡完成 %d/%d", *progress)
                    return TaskResult.done(
                        "每日打卡完成", stage="daily",
                        progress=list(progress))
                log.info("金币大挑战「%s」完成，今日任务进度 %d/%d，"
                         "继续其余子任务", row.title, *progress)
                return result
            if time.monotonic() >= deadline:
                break
            time.sleep(config.GOLD_CHALLENGE_DAILY_POLL_INTERVAL)
        raise GoldChallengeStageError(
            "打卡按钮已点击一次，但未观察到今日任务完成；不重试")

    # ---------- 看视频打卡 / 看1个广告子任务 ----------
    def _submit_watch_video(self, ctx, screen, row):
        """点「去完成」进入视频页观看：倒计时停滞或读不到时上滑换视频。"""
        before = _today_progress(screen)
        before_current = before[0] if before else None
        video_progress = _video_progress(row.description)
        if video_progress is not None:
            watched, required = video_progress
            remaining = max(0, required - watched) * 60.0
            log.info("今日任务「%s」进度 %d/%d 分钟，点击「%s」一次 @ %s",
                     row.title, watched, required, row.button_text,
                     row.button_bounds)
        else:
            remaining = self.video_default_seconds
            log.info("今日任务「%s」进度未知（%r），点击「%s」一次 @ %s",
                     row.title, row.description, row.button_text,
                     row.button_bounds)
        ctx.device.click_bounds(row.button_bounds)

        if not self._wait_leave_event_page(ctx, "看视频打卡"):
            raise GoldChallengeStageError(
                "点击「去完成」后未进入视频页；不重试")
        budget = _video_wait_budget(
            remaining, per_entry=self.video_per_entry_seconds,
            extra_buffer=self.video_extra_buffer,
            max_wait=self.video_max_wait)
        log.info("已进入视频页，等待看视频打卡完成"
                 "（剩余约 %.0fs，本次最多等待 %.0fs；"
                 "倒计时连续 %d 次不变或读不到倒计时 %.0f~%.0fs 后上滑）",
                 remaining, budget, self.video_stall_polls,
                 self.video_swipe_min, self.video_swipe_max)

        start = time.monotonic()
        deadline = start + budget
        zero_since = None
        back_sent = False
        last_seconds = None
        stall_polls = 0
        next_fallback_swipe = start + self._next_swipe_delay()
        while True:
            task_progress(ctx, "金币大挑战看视频打卡")
            snap = ctx.nav.snapshot()
            if _is_gold_challenge_page(snap):
                break
            if snap.pkg != config.APP_PACKAGE:
                raise GoldChallengeBlockedError(
                    "看视频打卡期间离开快手"
                    f"（{snap.pkg}/{snap.activity}），交由框架恢复")
            now = time.monotonic()
            seconds = _video_countdown_seconds(snap)
            poll_interval = config.GOLD_CHALLENGE_VIDEO_POLL_INTERVAL
            if seconds is not None:
                poll_interval = (
                    config.GOLD_CHALLENGE_VIDEO_COUNTDOWN_POLL_INTERVAL)
                # 能读到倒计时时只按倒计时停滞判断，暂停无倒计时兜底计时。
                next_fallback_swipe = now + self._next_swipe_delay()
                if seconds == 0:
                    last_seconds = None
                    stall_polls = 0
                    if zero_since is None:
                        zero_since = now
                    elif (not back_sent and now - zero_since
                          >= config.GOLD_CHALLENGE_VIDEO_RETURN_GRACE):
                        log.info("看视频倒计时归零但未自动返回，按一次返回校验进度")
                        ctx.device.press_back()
                        back_sent = True
                        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
                        continue
                else:
                    zero_since = None
                    if last_seconds is not None and seconds == last_seconds:
                        stall_polls += 1
                    else:
                        if last_seconds is not None:
                            log.info("看视频倒计时变化：%s → %s",
                                     _format_countdown(last_seconds),
                                     _format_countdown(seconds))
                        stall_polls = 0
                    last_seconds = seconds
                    if stall_polls >= self.video_stall_polls:
                        self._swipe_video(
                            ctx, "看视频倒计时停滞 %s（连续 %d 次未变化）"
                            % (_format_countdown(seconds), stall_polls))
                        last_seconds = None
                        stall_polls = 0
                        next_fallback_swipe = (
                            time.monotonic() + self._next_swipe_delay())
                        continue
            else:
                zero_since = None
                last_seconds = None
                stall_polls = 0
                if now >= next_fallback_swipe:
                    self._swipe_video(
                        ctx, "读不到视频倒计时，按 %.0f~%.0fs 随机间隔上滑换视频"
                        % (self.video_swipe_min, self.video_swipe_max))
                    next_fallback_swipe = (
                        time.monotonic() + self._next_swipe_delay())
                    continue
            if now >= deadline:
                log.warning("等待看视频打卡完成超时（约 %.0fs），"
                            "按一次返回校验进度", budget)
                ctx.device.press_back()
                time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
                snap = ctx.nav.snapshot()
                if _is_gold_challenge_page(snap):
                    break
                raise GoldChallengeBlockedError(
                    "看视频打卡超时且未能回到金币大挑战活动页，"
                    "交由框架恢复")
            time.sleep(poll_interval)

        return self._settle_subtask(
            ctx, snap, row, before_current, "看视频打卡")

    def _next_swipe_delay(self) -> float:
        low = min(self.video_swipe_min, self.video_swipe_max)
        high = max(self.video_swipe_min, self.video_swipe_max)
        return random.uniform(low, high)

    def _swipe_video(self, ctx, reason: str) -> None:
        log.info("%s", reason)
        ctx.device.swipe_up()
        time.sleep(config.GOLD_CHALLENGE_VIDEO_SWIPE_WAIT)

    def _submit_watch_ad(self, ctx, screen, row):
        """点「去观看」进入奖励视频页，看完一个广告后返回活动页。"""
        before = _today_progress(screen)
        before_current = before[0] if before else None
        log.info("今日任务「%s」进度（%s），点击「%s」一次 @ %s",
                 row.title, row.description or "未知", row.button_text,
                 row.button_bounds)
        ctx.device.click_bounds(row.button_bounds)

        ad = _ad_view(ctx)
        ad_kind = self._wait_ad_page(ctx, ad)
        if not ad_kind:
            raise GoldChallengeBlockedError(
                "点击「去观看」后未进入广告页，交由框架恢复")
        live = ad_kind == "live"
        if live:
            log.info("识别到直播形式广告，默认观看 %.0fs 后退出并检查进度",
                     config.AD_LIVE_WAIT)
        else:
            log.info("已进入广告页，等待领取奖励")
        session = AdSession(ad)
        # 直播广告关闭后回到的是金币大挑战活动页（不是任务中心），
        # 用活动页识别作为「已离开广告」的判断。
        result = session.watch_one(
            live_left=lambda: _is_gold_challenge_page(ctx.nav.snapshot()),
            known_live=live)
        log.info("广告观看结果：%s（%s）", result.kind,
                 result.text or "无文案")
        if result.kind not in ("claimed", "live_closed", "unclaimed"):
            raise GoldChallengeBlockedError(
                f"广告未完成（{result.kind}），交由框架恢复")

        snap = self._return_to_event_page(ctx)
        if snap is None:
            raise GoldChallengeBlockedError(
                "看完广告后未能回到金币大挑战活动页，交由框架恢复")
        return self._settle_subtask(ctx, snap, row, before_current, "看1个广告")

    def _wait_leave_event_page(self, ctx, label) -> bool:
        """点击子任务按钮后等待离开活动页（进入视频/广告等原生页）。"""
        deadline = (time.monotonic()
                    + config.GOLD_CHALLENGE_VIDEO_ENTER_TIMEOUT)
        while True:
            task_progress(ctx, f"金币大挑战进入{label}")
            snap = ctx.nav.snapshot()
            if not _is_gold_challenge_page(snap):
                if snap.pkg != config.APP_PACKAGE:
                    raise GoldChallengeBlockedError(
                        f"点击子任务后离开快手（{snap.pkg}/{snap.activity}），"
                        "交由框架恢复")
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(config.GOLD_CHALLENGE_PAGE_POLL_INTERVAL)

    def _wait_ad_page(self, ctx, ad):
        """等待进入广告页，返回 "ad" / "live"；超时返回 None。"""
        deadline = (time.monotonic()
                    + config.GOLD_CHALLENGE_AD_ENTER_TIMEOUT)
        while True:
            task_progress(ctx, "金币大挑战看广告")
            snap = ctx.nav.snapshot()
            if is_live_ad_screen(snap):
                return "live"
            if config.AD_ACTIVITY_HINT in snap.activity:
                return "ad"
            if ad is not None and ad.is_visible():
                return "ad"
            if snap.pkg != config.APP_PACKAGE:
                raise GoldChallengeBlockedError(
                    f"点击「去观看」后离开快手（{snap.pkg}/{snap.activity}），"
                    "交由框架恢复")
            if time.monotonic() >= deadline:
                return False
            time.sleep(config.GOLD_CHALLENGE_PAGE_POLL_INTERVAL)

    def _return_to_event_page(self, ctx):
        """退出广告页并回到金币大挑战活动页。"""
        deadline = (time.monotonic()
                    + config.GOLD_CHALLENGE_AD_RETURN_TIMEOUT)
        close_button = getattr(
            getattr(ctx.nav, "overlays", None), "close_button", None)
        pressed = False
        while True:
            task_progress(ctx, "返回金币大挑战活动页")
            snap = ctx.nav.snapshot()
            if _is_gold_challenge_page(snap):
                return snap
            if _is_foreign_challenge_page(snap):
                log.warning("看完广告后进入其他活动页 (%s/%s)",
                            snap.pkg, snap.activity)
                return None
            if snap.pkg != config.APP_PACKAGE:
                log.warning("看完广告后离开快手 (%s/%s)",
                            snap.pkg, snap.activity)
                return None
            cand = (close_button.find(kinds=("close_view",))
                    if close_button is not None else None)
            if cand is not None:
                close_button.click(cand)
                time.sleep(config.CLOSE_TAP_WAIT)
                if time.monotonic() >= deadline:
                    return None
                continue
            if not pressed:
                ctx.device.press_back()
                pressed = True
                time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
                continue
            if time.monotonic() >= deadline:
                return None
            time.sleep(config.GOLD_CHALLENGE_PAGE_POLL_INTERVAL)

    def _settle_subtask(self, ctx, screen, row, before_current, label):
        """返回活动页后关掉可能的完成弹窗，并确认进度有推进。"""
        deadline = (time.monotonic()
                    + config.GOLD_CHALLENGE_PROGRESS_POLL_TIMEOUT)
        while True:
            if _daily_completed(screen):
                if self._dismiss_daily_done_popup(ctx, screen):
                    screen = ctx.nav.snapshot()
                    continue
            progress = _today_progress(screen)
            row_after = _find_subtask_row(screen, row.title)
            if (progress is not None and before_current is not None
                    and progress[0] > before_current):
                log.info("「%s」完成，今日任务进度 %d/%d",
                         label, *progress)
                return screen
            if (row_after is not None
                    and row_after.button_text
                    == config.GOLD_CHALLENGE_SUBTASK_DONE_TEXT):
                log.info("「%s」完成（子任务显示已完成）", label)
                return screen
            if (row_after is not None and row_after.description
                    and row_after.description != row.description):
                log.info("「%s」进度变化：%s -> %s，继续补做",
                         label, row.description, row_after.description)
                return screen
            if time.monotonic() >= deadline:
                log.warning("「%s」已返回活动页但进度未变化，稍后重试",
                            label)
                return screen
            task_progress(ctx, "等待金币大挑战今日任务进度更新")
            time.sleep(config.GOLD_CHALLENGE_DAILY_POLL_INTERVAL)
            screen = ctx.nav.snapshot()

    def _dismiss_daily_done_popup(self, ctx, screen) -> bool:
        """点掉「完成今日任务」浮层的「我知道了」按钮。"""
        node, label = _popup_dismiss_node(screen)
        if node is None:
            return False
        bounds = _clickable_target_bounds(screen, node)
        log.info("关闭打卡完成弹窗「%s」@ %s", label, bounds)
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
        return True

    def _submit_claim(self, ctx, bounds) -> None:
        if bounds is None:
            raise GoldChallengeStageError("未识别到明确的领奖按钮")
        log.info("已确认金币大挑战领奖按钮，点击一次")
        ctx.device.click_bounds(bounds)
        time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)

        deadline = time.monotonic() + config.GOLD_CHALLENGE_CLAIM_POLL_TIMEOUT
        while True:
            result = ctx.nav.snapshot()
            if _claim_succeeded(result):
                log.info("金币大挑战领奖/续期成功")
                self._dismiss_claim_popup(ctx, result)
                return
            if time.monotonic() >= deadline:
                break
            task_progress(ctx, "金币大挑战领奖确认")
            time.sleep(config.GOLD_CHALLENGE_CLAIM_POLL_INTERVAL)
        raise GoldChallengeStageError(
            "已点击一次领奖，但页面未显示成功状态；不重试")

    def _dismiss_claim_popup(self, ctx, screen) -> bool:
        """点掉领奖续期后的「报名成功 / 记得N日来打卡」浮层。"""
        for node, label in _claim_dismiss_candidates(screen):
            bounds = _clickable_target_bounds(screen, node)
            log.info("关闭领奖续期弹窗「%s」@ %s", label, bounds)
            ctx.device.click_bounds(bounds)
            time.sleep(config.GOLD_CHALLENGE_POST_ACTION_WAIT)
            return True
        return False


def _valid_bounds(bounds) -> bool:
    return bool(bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1])


def _find_subtask_row(screen, title):
    row = DailyTaskEntryOverlay(None).find_row(
        title, screen=screen, partial=False)
    if row is None:
        return None
    if not (_valid_bounds(row.title_bounds)
            and _valid_bounds(row.button_bounds)):
        return None
    return row


def _daily_subtask_rows(screen):
    """活动页「今日任务」中可见且已完整布局的子任务行。"""
    rows = []
    for key, title, open_texts in _DAILY_SUBTASK_SPECS:
        row = _find_subtask_row(screen, title)
        if row is not None:
            rows.append((key, title, open_texts, row))
    return rows


def _has_actionable_subtask(screen) -> bool:
    return any(
        row.button_text != config.GOLD_CHALLENGE_SUBTASK_DONE_TEXT
        for _, _, _, row in _daily_subtask_rows(screen))


def _video_progress(description):
    match = _VIDEO_PROGRESS_RE.search(description or "")
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def _video_wait_budget(remaining: float, *, per_entry=None,
                       extra_buffer=None, max_wait=None) -> float:
    """单次进入视频页的等待预算：按剩余分钟计，但单次最多 1 分钟 + 缓冲。

    2026-12-20 201 实测：进入视频详情页停留 90~150s 往往只推进 1 分钟，
    甚至返回时尚未到账；按“剩余全量时长”一次等待既浪费又容易撞上尝试
    上限，改为每次最多等待 1 分钟（+30s 缓冲），返回活动页后按实际进度
    决定是否继续进入。参数缺省取 spec 常量，任务实例可传可配置值。
    """
    if per_entry is None:
        per_entry = getattr(
            config, "GOLD_CHALLENGE_VIDEO_PER_ENTRY_SECONDS", 60.0)
    if extra_buffer is None:
        extra_buffer = config.GOLD_CHALLENGE_VIDEO_EXTRA_BUFFER
    if max_wait is None:
        max_wait = config.GOLD_CHALLENGE_VIDEO_MAX_WAIT
    wait = remaining if per_entry <= 0 else min(remaining, per_entry)
    return min(max_wait, wait + extra_buffer)


def _format_countdown(seconds) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _video_countdown_seconds(screen):
    node = screen.find_rid(config.GOLD_CHALLENGE_VIDEO_COUNTDOWN_RID)
    text = (node.text or "").strip() if node is not None else ""
    if not text:
        for candidate in screen.nodes:
            if "倒计时" in (candidate.text or ""):
                text = candidate.text
                break
    match = _VIDEO_COUNTDOWN_RE.search(text or "")
    if match is None:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


def _ad_view(ctx):
    nav = getattr(ctx, "nav", None)
    view = getattr(nav, "view", None)
    if callable(view):
        ad = view(ModuleId.AD_VIDEO)
        if ad is not None:
            return ad
    return AdVideoView(ctx.device)


def _is_gold_challenge_page(screen) -> bool:
    """金币大挑战活动页：5 日挑战 RN 页（KwaiRnActivity）。

    顶部标题「金币大挑战」真机上是图片 logo，无障碍树读不到，因此按
    Activity + 活动页稳定文案识别（奖池标题、阶段条、报名前后副标题）。
    任务中心列表也有同名标题，但不在 KwaiRnActivity 中，用 Activity 区分。
    """
    return (screen.pkg == config.APP_PACKAGE
            and "KwaiRnActivity" in screen.activity
            and screen.contains_text(*config.GOLD_CHALLENGE_EVENT_HINTS))


def _is_foreign_challenge_page(screen) -> bool:
    """任务中心另一个活动「投币瓜分百亿金币」（3 天挑战 H5 页）。"""
    if screen.pkg != config.APP_PACKAGE:
        return False
    if screen.contains_text(*config.GOLD_CHALLENGE_FOREIGN_PAGE_HINTS):
        return True
    return "KwaiYodaWebViewActivity" in screen.activity


def _claim_button_bounds(screen):
    matches = set()
    for node in screen.nodes:
        if node.bounds is None:
            continue
        if (node.text.strip() not in _CLAIM_BUTTON_TEXTS
                and node.desc.strip() not in _CLAIM_BUTTON_TEXTS):
            continue
        # 页面顶部阶段进度条里的「领奖」只是阶段名（不可点击、也没有可点击
        # 容器），不能当成领奖按钮；否则打卡阶段一进活动页就会误点阶段标签。
        if not _has_clickable_target(screen, node):
            continue
        matches.add(node.bounds)
    if len(matches) > 1:
        raise GoldChallengeStageError(
            "活动页出现多个领奖控件，无法安全确定目标")
    if matches:
        return next(iter(matches))
    if _claim_popup_visible(screen):
        return _claim_popup_button_bounds(screen)
    return None


def _claim_popup_button_bounds(screen):
    """按结构定位领奖浮层的「再来一轮」按钮（真机上是纯图片按钮）。

    浮层按钮无可读文案，内部只有「1000金币」副标题和下方「审核成功后立刻
    到账」说明；浮层底下活动主页面还有一个可点击的「1000金币」按钮，所以
    必须选紧挨浮层说明文案（在说明正上方最近）的那个可点击容器。
    """
    below = _text_node_containing(
        screen, config.GOLD_CHALLENGE_CLAIM_POPUP_BELOW_HINT)
    above = None
    if below is None:
        above = _text_node_containing(
            screen, config.GOLD_CHALLENGE_CLAIM_POPUP_ABOVE_HINT)
    if below is None and above is None:
        return None

    candidates = set()
    for node in screen.nodes:
        if not node.bounds:
            continue
        if _CLAIM_COST_RE.fullmatch((node.text or "").strip()) is None:
            continue
        bounds = _enclosing_clickable_bounds(screen, node)
        if bounds is not None:
            candidates.add(bounds)
    if not candidates:
        return None

    if below is not None:
        anchor_y = below.bounds[1]
        eligible = [b for b in candidates if b[3] <= anchor_y]
        if not eligible:
            return None
        closest = max(b[3] for b in eligible)
        chosen = [b for b in eligible if b[3] == closest]
    else:
        anchor_y = above.bounds[3]
        eligible = [b for b in candidates if b[1] >= anchor_y]
        if not eligible:
            return None
        closest = min(b[1] for b in eligible)
        chosen = [b for b in eligible if b[1] == closest]
    if len(chosen) > 1:
        raise GoldChallengeStageError(
            "领奖浮层出现多个候选按钮，无法安全确定目标",
            evidence={"candidates": [list(b) for b in chosen]})
    return chosen[0]


def _text_node_containing(screen, hint):
    for node in screen.nodes:
        if node.bounds and hint in (node.text or ""):
            return node
    return None


def _has_clickable_target(screen, node) -> bool:
    """节点本身可点击，或被一个按钮级可点击容器包住。"""
    return _enclosing_clickable_bounds(screen, node) is not None


def _enclosing_clickable_bounds(screen, node):
    """节点本身或其最小按钮级可点击容器的 bounds；没有返回 None。

    按钮文案常放在不可点击的 TextView 里，所以要向上找可点击容器。但弹窗
    遮罩、页面根容器同样 ``clickable=true`` 且覆盖整屏，此时按坐标包含关系
    会把页面里的普通标签也算成按钮；按钮容器只占屏幕一小部分，用面积排除。
    """
    if not node.bounds:
        return None
    if node.clickable:
        return node.bounds
    x1, y1, x2, y2 = node.bounds
    screen_area = _screen_area(screen)
    best = None
    for other in screen.nodes:
        if not other.clickable or not other.bounds:
            continue
        if (screen_area and other.area > screen_area * 0.25):
            continue
        ox1, oy1, ox2, oy2 = other.bounds
        if ox1 <= x1 and oy1 <= y1 and x2 <= ox2 and y2 <= oy2:
            if best is None or other.area < best.area:
                best = other
    return best.bounds if best is not None else None


def _clickable_target_bounds(screen, node):
    """点击文字按钮时优先用它的可点击容器，退回到文字自身 bounds。"""
    return _enclosing_clickable_bounds(screen, node) or node.bounds


def _daily_completed(screen) -> bool:
    """活动页出现「完成今日任务 / 明日记得来瓜分」等完成提示。"""
    return _screen_has_any(screen, config.GOLD_CHALLENGE_DAILY_DONE_HINTS)


def _claim_popup_visible(screen) -> bool:
    """活动页出现「第N期挑战成功 / 成功获得瓜分奖励」领奖浮层。"""
    return (_screen_has_regex(screen, _CLAIM_POPUP_RE)
            or _screen_has_any(
                screen, config.GOLD_CHALLENGE_CLAIM_POPUP_HINTS))


def _claim_page_done(screen) -> bool:
    """领奖续期已完成：页面显示「已报名N期」或「记得…来打卡」。"""
    return (_screen_has_regex(screen, _CLAIM_RENEWED_RE)
            or _screen_has_regex(screen, _CLAIM_RENEWED_BUTTON_RE))


def _claim_succeeded(screen) -> bool:
    """点击领奖/再来一轮后出现成功状态。"""
    return (_screen_has_any(screen, config.GOLD_CHALLENGE_CLAIMED_HINTS)
            or _screen_has_any(screen, ("报名成功", "名成功"))
            or _screen_has_regex(screen, _CLAIM_RENEWED_RE)
            or _screen_has_regex(screen, _CLAIM_RENEWED_BUTTON_RE))


def _popup_dismiss_node(screen):
    """「完成今日任务」等浮层的通用关闭按钮节点。"""
    for text in config.GOLD_CHALLENGE_DAILY_DONE_OK_TEXTS:
        node = screen.find_text(text)
        if node is not None and node.bounds:
            return node, text
    return None, None


def _claim_dismiss_candidates(screen):
    """领奖续期「报名成功」浮层上可关闭弹窗的按钮。"""
    for node in screen.nodes:
        if not node.bounds:
            continue
        label = _node_label(node)
        if label and _CLAIM_RENEWED_BUTTON_RE.fullmatch(label):
            yield node, label
    if not (_screen_has_any(screen, ("报名成功", "名成功"))
            or _claim_popup_visible(screen)):
        return
    for text in ("我知道了", "知道了", "好的"):
        node = screen.find_text(text)
        if node is not None and node.bounds:
            yield node, text


def _node_label(node) -> str:
    return (node.text or "").strip() or (node.desc or "").strip()


def _screen_has_regex(screen, pattern) -> bool:
    if pattern.search(screen.joined_text()):
        return True
    for node in screen.nodes:
        for value in (node.text, node.desc):
            if value and pattern.search(value):
                return True
    return False


def _screen_area(screen) -> int:
    width = max((n.bounds[2] for n in screen.nodes if n.bounds), default=0)
    height = max((n.bounds[3] for n in screen.nodes if n.bounds), default=0)
    return width * height


def _screen_has_any(screen, hints):
    text = screen.joined_text()
    if any(hint in text for hint in hints):
        return True
    return any(
        hint in node.text or hint in node.desc
        for node in screen.nodes for hint in hints)


def _signup_button_bounds(image):
    """只在已识别活动页的固定橙色报名区域匹配按钮，未知布局则跳过。"""
    width, height = image.size
    if width < 800 or height < 1700:
        return None

    x1, x2 = int(width * 0.14), int(width * 0.86)
    y1, y2 = int(height * 0.585), int(height * 0.65)
    orange = total = 0
    rgb_image = image.convert("RGB")
    for y in range(y1, y2, 4):
        for x in range(x1, x2, 4):
            red, green, blue = rgb_image.getpixel((x, y))
            total += 1
            if (red > 210 and 75 < green < 195 and blue < 100
                    and red - green > 55):
                orange += 1
    if not total or orange / total < 0.40:
        return None

    return (int(width * 0.30), int(height * 0.575),
            int(width * 0.70), int(height * 0.65))


def _today_progress(screen):
    """从「今日任务」标题右侧读取同一行的 X/Y。"""
    title = screen.find_text("今日任务", exact=False)
    if title is None or title.bounds is None:
        return None

    tx1, ty1, tx2, ty2 = title.bounds
    best = None
    for node in screen.nodes:
        if node.bounds is None:
            continue
        match = _PROGRESS_RE.fullmatch(node.text.strip())
        if match is None:
            continue
        x1, y1, x2, y2 = node.bounds
        overlap = min(ty2, y2) - max(ty1, y1)
        if overlap <= 0 or x1 < tx1 or x2 <= tx2:
            continue
        if best is None or x1 < best[0]:
            best = (x1, int(match.group(1)), int(match.group(2)))
    return (best[1], best[2]) if best else None
