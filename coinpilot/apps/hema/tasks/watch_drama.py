# -*- coding: utf-8 -*-
"""河马剧场「看剧任务」：首页/播放页看剧，监测金币控件环形动画。

实测金币控件外圈的黄色圆弧是一段**快速填充/重置**的动画（视觉上像在转圈），
不是从 12 点线性增长的长期进度条。金币在正常观看时持续到账，圆弧一直在动；
暂停/广告/风控拦截时圆弧停在原地。因此本任务不做“首尾角度差”，而是在
30~45 秒窗口内多次采样，看环角度是否发生变化：

- 环角度最大-最小 >= epsilon → 本集有产出；
- 连续 5 个剧集环角度都不变 → 记录异常并结束；
- 首页信息流（无 ``tv_chapter_index``）找到「点击查看全集」（``tvFullChapter``）
  → 先点它进入播放页（``NewPlayDetailActivity``）再上滑切集；信息流上滑只会
  换到下一部剧的第 1 集，播放页上滑才会推进同一部剧的集数；
- 金币控件丢失 → 先等它回来；宽限期后只恢复页面，绝不上滑；
- 出现广告/看视频页 → 只等待广告结束，不滑、不点；
- 被广告带到其它应用 → 立刻把河马拉回前台；累计 5 次才异常结束。

恢复职责
    恢复由本任务内部预算主导（``max_app_restarts`` / ``max_app_jumps`` /
    ``max_ad_backs``）；异常统一抛 ``TaskBlockedError`` + 标准证据字段
    （title/description/button/state）。注册表为该任务声明
    ``max_recoveries=0``，框架只采证一次后终态结束，不再追加重启恢复，
    避免与任务内重启叠加。控件 ``welfare_ring`` 缺失属于确定性失配，
    ``start()`` 抛 ``TaskFailedError``（不重启）。

结果语义
    - 达到调试上限 ``max_episodes`` / ``max_minutes`` → ``TaskResult.limited``；
    - 满环后连续领取没有可领奖励 → ``TaskResult.done("看剧任务已完成")``；
    - 异常（连续停滞/连续丢失/连续跳走/重启预算耗尽）→ ``TaskBlockedError``。

不点击金币控件、不领奖、不点广告。
"""
from __future__ import annotations

import logging
import random
import re
import time

from .. import spec as config
from ..modules.ad import looks_like_ad_screen
from ..modules.ids import ModuleId
from ..modules import welfare as welfare_module
from ..modules.welfare import (enter_welfare, h5_ready, in_welfare,
                               leave_welfare, scroll_welfare_down)
from .... import timing
from ....tasks.base import (BaseTask, TaskBlockedError, TaskFailedError,
                            TaskResult, task_progress)

log = logging.getLogger(__name__)

_POPUP_RESTART_REASON = "blocked_by_popup"


def _teen_mode_popup(screen):
    """返回看剧页「青少年模式」弹窗的「我知道了」节点；没有返回 None。"""
    if screen is None:
        return None
    nodes = getattr(screen, "nodes", None)
    if not nodes:
        return None
    xml = getattr(screen, "xml", "") or ""
    title = config.TEEN_MODE_POPUP_TITLE
    has_title = title in xml or any(
        title in (node.text or "") for node in nodes)
    if not has_title:
        return None
    for node in nodes:
        if ((node.text or "").strip() == config.TEEN_MODE_CONFIRM_TEXT
                or (node.desc or "").strip()
                == config.TEEN_MODE_CONFIRM_TEXT):
            if node.bounds:
                return node
    return None


_EPISODE_RE = re.compile(r"第\s*(\d+)\s*集")


def _node_text(nodes, rid: str) -> str:
    short = rid.rsplit("/", 1)[-1]
    for node in nodes:
        node_rid = getattr(node, "rid", "") or ""
        if node_rid == rid or node_rid.endswith(":id/" + short):
            return (node.text or "").strip()
    return ""


def _page_signature(screen):
    """看剧页的 (剧名, 集数) 签名，用于判断上滑是否真的换集。

    只取剧名和集数：``seekBar`` 的文本是播放秒数、一直在变，参与比较会让
    签名永远不相等，“上滑后剧集未变化”就永远检测不到。
    信息流（MainActivity）用 ``tv_name_new`` + ``tvCollapseContent`` 开头的
    「第N集」；播放页（NewPlayDetailActivity）用 ``tv_name`` +
    ``tv_chapter_index``。
    """
    nodes = getattr(screen, "nodes", None)
    if not nodes:
        return None
    name = (_node_text(nodes, config.DRAMA_NAME_NEW_RID)
            or _node_text(nodes, config.DRAMA_NAME_RID))
    episode = _node_text(nodes, config.EPISODE_RID)
    if not episode:
        match = _EPISODE_RE.search(
            _node_text(nodes, config.DRAMA_COLLAPSE_RID))
        if match:
            episode = f"第{match.group(1)}集"
    if not name and not episode:
        return None
    return (name, episode)


def _format_signature(signature) -> str:
    if not signature:
        return "未知剧集"
    name, episode = signature
    return " ".join(part for part in (name, episode) if part) or "未知剧集"


def _is_player_page(screen) -> bool:
    """播放页（NewPlayDetailActivity）有「第N集」tv_chapter_index。"""
    nodes = getattr(screen, "nodes", None)
    if not nodes:
        return False
    return bool(_node_text(nodes, config.EPISODE_RID))


def _full_chapter_entry(screen):
    """信息流卡片上的「点击查看全集」入口节点；没有返回 None。"""
    nodes = getattr(screen, "nodes", None)
    if not nodes:
        return None
    short = config.DRAMA_FULL_CHAPTER_RID.rsplit("/", 1)[-1]
    for node in nodes:
        rid = getattr(node, "rid", "") or ""
        if rid == config.DRAMA_FULL_CHAPTER_RID or rid.endswith(
                ":id/" + short):
            if node.bounds:
                return node
    for node in nodes:
        text = (node.text or "").strip()
        if (any(hint in text for hint in config.FULL_CHAPTER_TEXT_HINTS)
                and node.bounds):
            return node
    return None


class WatchDramaTask(BaseTask):
    """默认首页看剧：只上滑和测量金币控件，异常即停。"""

    name = "看剧任务"

    def __init__(self,
                 min_watch_seconds: float = config.WATCH_MIN_SECONDS,
                 max_watch_seconds: float = config.WATCH_MAX_SECONDS,
                 sample_interval_min: float = config.SAMPLE_INTERVAL_MIN,
                 sample_interval_max: float = config.SAMPLE_INTERVAL_MAX,
                 min_samples: int = config.MIN_SAMPLES,
                 max_samples: int = config.MAX_SAMPLES,
                 max_dead_videos: int = config.MAX_DEAD_VIDEOS,
                 max_missing_videos: int = config.MAX_MISSING_VIDEOS,
                 epsilon: float = config.PROGRESS_EPSILON,
                 max_episodes: int = config.MAX_EPISODES,
                 max_minutes: float = config.MAX_MINUTES,
                 post_swipe_min: float = config.POST_SWIPE_MIN,
                 post_swipe_max: float = config.POST_SWIPE_MAX,
                 outside_wait: float = config.OUTSIDE_WAIT,
                 settle_seconds: float = config.P0_SETTLE_SECONDS,
                 missing_grace: float = config.MISSING_GRACE,
                 ad_wait: float = config.AD_WAIT,
                 max_app_jumps: int = config.MAX_APP_JUMPS,
                 max_app_restarts: int = config.MAX_APP_RESTARTS,
                 full_ring_episodes: int = config.FULL_RING_EPISODES,
                 max_claim_steps: int = config.MAX_CLAIM_STEPS,
                 grace_interval: float = config.GRACE_INTERVAL,
                 ad_settle: float = config.AD_SETTLE,
                 ad_back_interval: float = config.AD_BACK_INTERVAL,
                 max_ad_backs: int = config.MAX_AD_BACKS,
                 full_enter_timeout: float = config.FULL_CHAPTER_ENTER_TIMEOUT):
        if min_watch_seconds < 0 or max_watch_seconds < min_watch_seconds:
            raise ValueError("观看时长需满足 0 <= min <= max")
        if (sample_interval_min < 0
                or sample_interval_max < sample_interval_min):
            raise ValueError("采样间隔需满足 0 <= min <= max")
        if min_samples < 2 or max_samples < min_samples:
            raise ValueError("采样数需满足 2 <= min_samples <= max_samples")
        if max_dead_videos < 1 or max_missing_videos < 1:
            raise ValueError("max_dead_videos / max_missing_videos 必须 >= 1")
        if epsilon < 0:
            raise ValueError("epsilon 不能为负数")
        if max_episodes < 0 or max_minutes < 0:
            raise ValueError("max_episodes / max_minutes 不能为负数")
        if settle_seconds < 0:
            raise ValueError("settle_seconds 不能为负数")
        if missing_grace < 0 or ad_wait < 0:
            raise ValueError("missing_grace / ad_wait 不能为负数")
        if grace_interval < 0 or ad_settle < 0 or ad_back_interval < 0:
            raise ValueError("grace_interval / ad_settle / ad_back_interval "
                             "不能为负数")
        if max_app_jumps < 1 or max_ad_backs < 1:
            raise ValueError("max_app_jumps / max_ad_backs 必须 >= 1")
        if max_app_restarts < 0:
            raise ValueError("max_app_restarts 不能为负数")
        if full_ring_episodes < 1:
            raise ValueError("full_ring_episodes 必须 >= 1")
        if max_claim_steps < 1:
            raise ValueError("max_claim_steps 必须 >= 1")
        if full_enter_timeout < 0:
            raise ValueError("full_enter_timeout 不能为负数")

        self.min_watch_seconds = min_watch_seconds
        self.max_watch_seconds = max_watch_seconds
        self.sample_interval_min = sample_interval_min
        self.sample_interval_max = sample_interval_max
        self.min_samples = min_samples
        self.max_samples = max_samples
        self.max_dead_videos = max_dead_videos
        self.max_missing_videos = max_missing_videos
        self.epsilon = epsilon
        self.max_episodes = max_episodes
        self.max_minutes = max_minutes
        self.post_swipe_min = post_swipe_min
        self.post_swipe_max = post_swipe_max
        self.outside_wait = outside_wait
        self.settle_seconds = settle_seconds
        self.missing_grace = missing_grace
        self.ad_wait = ad_wait
        self.max_app_jumps = max_app_jumps
        self.max_app_restarts = max_app_restarts
        self.full_ring_episodes = full_ring_episodes
        self.max_claim_steps = max_claim_steps
        self.grace_interval = grace_interval
        self.ad_settle = ad_settle
        self.ad_back_interval = ad_back_interval
        self.max_ad_backs = max_ad_backs
        self.full_enter_timeout = full_enter_timeout

        self._dead = 0
        self._missing = 0
        self._episodes = 0
        self._jumps = 0
        self._restarts = 0
        self._full_ring = 0
        self._claims = 0
        self._skip_swipe = False
        self._full_enter_failed = None
        self._started = 0.0
        self._end_result = None

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在起点页（福利中心）或看剧页都允许启动；真正进入在 start()。"""
        if self._at_drama(ctx):
            return True
        try:
            screen = ctx.nav.snapshot()
            if getattr(screen, "pkg", None) != config.APP_PACKAGE:
                return False
            return (ctx.nav.identify_screen(screen).module
                    is ModuleId.WELFARE)
        except Exception:
            return False

    def start(self, ctx) -> bool:
        if self._ring_or_none(ctx) is None:
            # 控件装配/版本失配属于确定性失败：FAILED 终态，不触发重启恢复。
            reason = "河马剧场未提供 welfare_ring 控件，无法执行看剧任务"
            log.error(reason)
            raise TaskFailedError(reason, {
                "title": config.WELFARE_DRAMA_ROW_TEXT,
                "description": "",
                "button": "",
                "state": "no_widget",
                "task_key": "watch-drama",
            })
        if not self._at_drama(ctx):
            if not ctx.nav.ensure(ModuleId.DRAMA,
                                  timeout=config.ENTRY_TIMEOUT,
                                  restarts=0):
                log.warning("未能进入河马剧场看剧页，跳过看剧任务")
                return False
        if not self._wait_widget(ctx):
            log.warning("进入看剧页但未等待到金币控件，任务循环中按丢失处理")
        return True

    def run(self, ctx) -> TaskResult:
        self._dead = 0
        self._missing = 0
        self._episodes = 0
        self._jumps = 0
        self._restarts = 0
        self._full_ring = 0
        self._claims = 0
        self._skip_swipe = False
        self._full_enter_failed = None
        self._started = time.monotonic()
        self._end_result = None

        while True:
            if self._caps_reached():
                return self._limit_result()
            task_progress(ctx, "看剧")

            screen = ctx.nav.snapshot()
            if screen.pkg != config.APP_PACKAGE:
                if not self._recover_from_jump(ctx, screen):
                    return self._final_result()
                continue

            module = ctx.nav.identify_screen(screen).module
            if module is ModuleId.AD or self._screen_ad_like(screen):
                if not self._handle_ad(ctx, screen):
                    return self._final_result()
                continue
            if module is not ModuleId.DRAMA:
                if not self._recover_page(ctx, screen, "离开看剧页"):
                    return self._final_result()
                continue

            if self._dismiss_teen_mode(ctx, screen):
                continue

            ring = self._ring(ctx)
            widget = ring.find(screen)
            if widget is None:
                if not self._recover_missing_ring(ctx, ring, screen):
                    return self._final_result()
                continue
            self._missing = 0
            if self._enter_full_series(ctx, screen):
                continue
            if self.settle_seconds > 0:
                # 刚切集/刚跳过广告时画面还在转场，先等稳定再取基线。
                time.sleep(self.settle_seconds)
                screen = ctx.nav.snapshot()
                if screen.pkg != config.APP_PACKAGE:
                    if not self._recover_from_jump(ctx, screen):
                        return self._final_result()
                    continue
                module = ctx.nav.identify_screen(screen).module
                if module is ModuleId.AD or self._screen_ad_like(screen):
                    if not self._handle_ad(ctx, screen):
                        return self._final_result()
                    continue
                if (module is not ModuleId.DRAMA
                        or ring.find(screen) is None):
                    if not self._recover_missing_ring(
                            ctx, ring, screen, "取基线前控件消失"):
                        return self._final_result()
                    continue

            values, uncertain, reason = self._sample_window(ctx, ring, screen)
            if values is None:
                if reason == _POPUP_RESTART_REASON:
                    continue
                if not self._recover_after_sample(ctx, ring, reason):
                    return self._final_result()
                continue

            spread = max(values) - min(values)
            if not self._judge(ctx, values, spread, uncertain, screen):
                return self._final_result()

            self._episodes += 1
            # 成功看完一集说明页面已恢复正常：重置连续跳转/重启计数，
            # 避免数小时运行里偶发切走或广告重启累积到上限导致任务中断。
            self._jumps = 0
            self._restarts = 0
            if self._caps_reached():
                return self._limit_result()
            if self._skip_swipe:
                self._skip_swipe = False
                continue
            if not self._swipe_next(ctx):
                return self._final_result()

    def _final_result(self) -> TaskResult:
        """正常结束时的结果（满环领取完无可领等）；默认按完成收尾。"""
        result = self._end_result
        self._end_result = None
        if result is not None:
            return result
        return TaskResult.done("看剧任务结束", **self._stats_evidence())

    def _limit_result(self) -> TaskResult:
        reason = self._limit_reason()
        log.info("%s，结束看剧任务", reason)
        evidence = self._stats_evidence()
        evidence.update(state="limit", title=config.WELFARE_DRAMA_ROW_TEXT,
                        description="", button=config.WELFARE_CLAIM_TEXT)
        return TaskResult.limited(reason, **evidence)

    def _stats_evidence(self) -> dict:
        return {
            "episodes": self._episodes,
            "completed_episodes": self._episodes,
            "dead": self._dead,
            "missing": self._missing,
            "jumps": self._jumps,
            "restarts": self._restarts,
            "claims": self._claims,
        }

    # ---------- 进入看全集 ----------
    def _enter_full_series(self, ctx, screen) -> bool:
        """信息流页点击「点击查看全集」进入播放页；已点击返回 True。

        信息流上滑只会换到下一部剧的第 1 集，进入播放页（有
        ``tv_chapter_index``）后上滑才会推进同一部剧的集数。已在播放页、
        页面没有全集入口、或同一页面刚点过没反应时返回 False，按原流程
        在当前页采样/上滑。
        """
        if _is_player_page(screen):
            return False
        entry = _full_chapter_entry(screen)
        if entry is None:
            return False
        signature = _page_signature(screen)
        if signature is not None and signature == self._full_enter_failed:
            return False
        text = (entry.text or "").strip() or config.DRAMA_FULL_CHAPTER_RID
        log.info("信息流点击「%s」进入看全集 @ %s", text, entry.bounds)
        ctx.device.click_bounds(entry.bounds)
        snap = self._wait_player_page(ctx)
        if snap is not None:
            self._full_enter_failed = None
            log.info("已进入看全集播放页：%s",
                     _format_signature(_page_signature(snap)))
        else:
            self._full_enter_failed = signature
            log.warning("点击「%s」后未进入播放页（%s），继续按当前页处理",
                        text, _format_signature(signature))
        # 已点击：交给主循环重新识别页面（播放页 / 广告 / 仍在信息流）。
        return True

    def _wait_player_page(self, ctx):
        """等待进入播放页（有 tv_chapter_index 且识别为 DRAMA），返回快照或 None。"""
        deadline = time.monotonic() + self.full_enter_timeout
        while time.monotonic() < deadline:
            task_progress(ctx, "进入看全集")
            time.sleep(config.FULL_CHAPTER_POLL_INTERVAL)
            snap = ctx.nav.snapshot()
            if snap.pkg != config.APP_PACKAGE:
                return None
            if self._screen_ad_like(snap):
                # 点全集后落到广告：立即交回主循环按广告处理，不干等超时。
                return None
            if (_is_player_page(snap)
                    and ctx.nav.identify_screen(snap).module
                    is ModuleId.DRAMA):
                return snap
        return None

    # ---------- 判定 ----------
    def _sample_window(self, ctx, ring, screen):
        """在随机观看窗口内多次采样环角度。

        返回 ``(values, uncertain, reason)``；``values is None`` 表示控件丢失/
        页面离开/有效样本不足，调用方按当前页面状态恢复（广告/缺控件时
        带保护地上滑），不会在别的应用里上滑。
        """
        if _teen_mode_popup(screen) is not None:
            self._dismiss_teen_mode(ctx, screen)
            return None, False, _POPUP_RESTART_REASON

        values = []
        uncertain = False
        visible = False

        first = self._measure(ctx, ring, screen)
        if first is None:
            return None, False, "金币环无法测量"
        values.append(first.degrees)
        uncertain |= first.uncertain
        visible |= bool(getattr(first, "visible", True))

        duration = random.uniform(self.min_watch_seconds,
                                  self.max_watch_seconds)
        deadline = time.monotonic() + duration
        log.info("第 %d 集采样窗口 %.1fs（最多 %d 次）｜%s",
                 self._episodes + 1, duration, self.max_samples,
                 _format_signature(_page_signature(screen)))

        while len(values) < self.max_samples:
            remaining = deadline - time.monotonic()
            if remaining <= 0 and len(values) >= self.min_samples:
                break
            interval = random.uniform(self.sample_interval_min,
                                      self.sample_interval_max)
            delay = interval if remaining <= 0 else min(interval, remaining)
            if delay > 0:
                time.sleep(delay)
            task_progress(ctx, "采样剧集")

            snap = ctx.nav.snapshot()
            if snap.pkg != config.APP_PACKAGE:
                return None, uncertain, "采样期间离开本应用"
            if _teen_mode_popup(snap) is not None:
                self._dismiss_teen_mode(ctx, snap)
                return None, uncertain, _POPUP_RESTART_REASON
            if ctx.nav.identify_screen(snap).module is not ModuleId.DRAMA:
                return None, uncertain, "采样期间离开看剧页"
            if ring.find(snap) is None:
                return None, uncertain, "采样期间金币控件丢失"

            sample = self._measure(ctx, ring, snap)
            if sample is None:
                # 单次截图失败不立刻判丢失；继续采样，样本不足时再退出。
                log.debug("第 %d 集单次环采样失败，跳过", self._episodes + 1)
                continue
            values.append(sample.degrees)
            uncertain |= sample.uncertain
            visible |= bool(getattr(sample, "visible", True))

        if len(values) < self.min_samples:
            return None, uncertain, "有效采样不足"
        if not visible:
            return None, uncertain, "金币环测不到黄色（可能被遮挡）"
        return values, uncertain, ""

    def _judge(self, ctx, values, spread, uncertain, screen) -> bool:
        """返回 True 继续，False 表示已正常完成/异常结束。"""
        if spread >= self.epsilon:
            self._dead = 0
            self._full_ring = 0
            log.info("第 %d 集金币环采样 %d 次，角度 %d°~%d°（跨度 %d°）",
                     self._episodes + 1, len(values),
                     min(values), max(values), spread)
            return True

        # 满环且整段窗口都不动：奖励攒满，等待领取（不是动画卡死）。
        if min(values) >= config.FULL_RING_MIN_DEG:
            self._full_ring += 1
            log.info("第 %d 集金币环已满（待领取）连续 %d/%d",
                     self._episodes + 1, self._full_ring,
                     self.full_ring_episodes)
            if self._full_ring >= self.full_ring_episodes:
                return self._on_full_ring(ctx, screen)
            return True

        self._full_ring = 0
        self._dead += 1
        suffix = "（末端位于礼包遮挡区，测量不确定）" if uncertain else ""
        log.warning("第 %d 集金币环角度不变 %d°~%d°（跨度 %d°）"
                    "连续 %d/%d%s",
                    self._episodes + 1, min(values), max(values), spread,
                    self._dead, self.max_dead_videos, suffix)
        if self._dead >= self.max_dead_videos:
            self._record_anomaly(
                ctx,
                f"连续 {self.max_dead_videos} 个剧集金币环角度不变",
                screen=screen,
                ring={"samples": values, "spread": spread,
                      "uncertain": uncertain},
            )
            return False
        return True

    def _on_full_ring(self, ctx, screen) -> bool:
        """金币环已满：连续领取「看剧领金币」，直到没有可领的步骤。

        一次也领不到（已领完）按“今日已完成”正常结束，不记录异常。
        """
        self._full_ring = 0
        log.info("金币环已满，开始连续领取「看剧领金币」...")
        claimed = self._claim_rewards(ctx)
        self._claims += claimed
        if claimed == 0:
            log.info("没有可领取的「看剧领金币」，今日看剧任务已完成")
            evidence = self._stats_evidence()
            evidence.update(state="done", title=config.WELFARE_DRAMA_ROW_TEXT,
                            description="", button=config.WELFARE_CLAIM_TEXT,
                            claim_steps=claimed)
            self._end_result = TaskResult.done("看剧任务已完成", **evidence)
            return False
        log.info("本轮连续领取 %d 步（累计 %d），继续看剧",
                 claimed, self._claims)
        self._dead = 0
        self._missing = 0
        self._skip_swipe = True
        return True

    # ---------- 自动领取 ----------
    def _claim_rewards(self, ctx) -> int:
        """连续领取「看剧领金币」，直到找不到「去领取」或金额不再变化。

        每领一次重新进入福利中心（领取弹窗用返回键退出整个页面），
        不依赖弹窗关闭按钮；金额连续 ``WELFARE_CLAIM_FAIL_LIMIT`` 次
        不变即认为今日已领完。
        """
        claimed = 0
        fails = 0
        prev = self._widget_amount(ctx)
        for _ in range(self.max_claim_steps):
            task_progress(ctx, "领取金币")
            if not self._enter_welfare(ctx):
                break
            time.sleep(config.WELFARE_RENDER_WAIT)
            screen = self._wait_welfare_ready(ctx)
            claim, screen = self._locate_drama_claim(ctx, screen)
            if claim is None:
                if not self._h5_visible(screen):
                    log.warning("福利中心未识别到 H5 任务文本，"
                                "可能 WebView 未暴露页面控件")
                log.info("福利中心没有更多「看剧领金币」可领")
                self._leave_welfare(ctx)
                break
            log.info("点击「看剧领金币」领取按钮 @ %s（第 %d 步）",
                     claim.bounds, claimed + 1)
            ctx.device.click_bounds(claim.bounds)
            time.sleep(config.WELFARE_CLAIM_WAIT)
            self._leave_welfare(ctx)
            claimed += 1
            time.sleep(config.WELFARE_CLAIM_INTERVAL)
            after = self._widget_amount(ctx)
            if prev is not None and after is not None and after >= prev:
                fails += 1
                if fails >= config.WELFARE_CLAIM_FAIL_LIMIT:
                    log.info("金币数量连续 %d 次未变化，认为已领完", fails)
                    break
            else:
                fails = 0
            if after is not None:
                prev = after
        return claimed

    def _locate_drama_claim(self, ctx, screen):
        """定位「看剧领金币」的「去领取」按钮（统一定位，方案 A）。

        当前屏优先；未命中时交给 ``WelfareTaskLocator``：先回顶，再小步
        向下扫描，H5 无障碍节点缺失时自动走 OCR 兜底。不同账号按钮行
        位置/文案会变化，因此不依赖固定滚动次数。
        """
        claim = self._visible_claim(ctx, screen)
        if claim is not None or not hasattr(screen, "nodes"):
            return claim, screen
        locator = welfare_module.WelfareTaskLocator(
            ctx.device, snapshot=ctx.nav.snapshot)
        if not h5_ready(screen) and locator.ocr_engine is None:
            return None, screen
        row = locator.locate(
            welfare_module.DRAMA_CLAIM_QUERY, screen=screen,
            max_scrolls=config.WELFARE_CLAIM_SCAN_SCROLLS,
            ensure_top=True)
        final_screen = locator.last_screen or screen
        return row, final_screen

    def _visible_claim(self, ctx, screen):
        claim = self._find_drama_claim(screen)
        if claim is None:
            return None
        bounds = getattr(claim, "bounds", None)
        if bounds is None:
            return None
        win = getattr(ctx.device, "window_size", None)
        if win is not None:
            w, h = win()
            x1, y1, x2, y2 = bounds
            if x2 <= 0 or y2 <= 0 or x1 >= w or y1 >= h:
                return None
        return claim

    def _wait_welfare_ready(self, ctx):
        """等 H5 日常任务文本渲染出来再滚动/找领取按钮。"""
        deadline = time.monotonic() + config.WELFARE_CONTENT_WAIT
        screen = ctx.nav.snapshot()
        while not self._h5_visible(screen):
            if time.monotonic() >= deadline:
                break
            time.sleep(config.WELFARE_CONTENT_POLL)
            screen = ctx.nav.snapshot()
        return screen

    @staticmethod
    def _h5_visible(screen) -> bool:
        # 测试桩可能只有 pkg/activity 属性，没有节点列表。
        if not hasattr(screen, "nodes"):
            return True
        return h5_ready(screen)

    def _enter_welfare(self, ctx) -> bool:
        ok = enter_welfare(ctx, self._ring(ctx),
                           timeout=config.WELFARE_ENTER_WAIT)
        if not ok:
            self._leave_welfare(ctx)
        return ok

    def _widget_amount(self, ctx):
        screen = ctx.nav.snapshot()
        widget = self._ring(ctx).find(screen)
        if widget is None or not widget.text:
            return None
        match = re.search(r"(\d+)", widget.text)
        return int(match.group(1)) if match else None

    @staticmethod
    def _in_welfare(ctx) -> bool:
        return in_welfare(ctx)

    def _scroll_welfare(self, ctx) -> None:
        scroll_welfare_down(ctx)

    @staticmethod
    def _find_drama_claim(screen):
        """找「看剧领金币」同一行的「去领取」按钮（复用统一定位解析）。"""
        return welfare_module.find_task_row(
            screen, welfare_module.DRAMA_CLAIM_QUERY, allow_ocr=False)

    def _leave_welfare(self, ctx) -> None:
        leave_welfare(ctx)

    # ---------- 恢复 ----------
    def _restart_app(self, ctx, reason: str, screen=None) -> bool:
        """恢复失败时强制关闭河马并重新进入，尽量让任务继续。

        广告落地页这类页面可能对返回键完全无响应；``force-stop`` 能清掉
        整个 Activity/WebView 状态。重启后由主循环重新识别页面。
        """
        if self._restarts >= self.max_app_restarts:
            self._record_anomaly(
                ctx,
                f"重启 {self._restarts} 次后仍无法恢复：{reason}",
                screen=screen,
                restarts=self._restarts,
            )
            return False
        self._restarts += 1
        log.warning("恢复失败（%s），关闭并重启 %s（第 %d/%d 次）",
                    reason, config.APP_NAME,
                    self._restarts, self.max_app_restarts)
        try:
            ok = ctx.nav.restart(ModuleId.DRAMA,
                                 timeout=config.ENTRY_TIMEOUT)
        except Exception as e:
            log.exception("重启 %s 失败: %s", config.APP_NAME, e)
            ok = False
        if ok:
            log.info("重启后已回到看剧页，继续看剧")
            self._missing = 0
            return True
        log.error("重启后仍未回到看剧页（%s），预算 %d/%d",
                  reason, self._restarts, self.max_app_restarts)
        return True

    def _note_jump(self, ctx, screen=None, pkg: str = None,
                   activity: str = None) -> bool:
        """记一次「被切到其它应用」；连续超过上限则保存现场并结束。

        只统计当前前台确实不是河马剧场的情况；同包名站内广告落地页
        （如 BeiZiLandingPageActivity）不计入跳转次数。
        """
        if pkg is None:
            pkg = getattr(screen, "pkg", "?")
        if activity is None:
            activity = getattr(screen, "activity", "?")
        if pkg == config.APP_PACKAGE:
            log.warning("当前仍在河马剧场内（%s/%s），不计为切到其它应用",
                        pkg, activity)
            return True
        self._jumps += 1
        log.warning("河马剧场不在前台（当前 %s/%s），连续第 %d/%d 次被切走",
                    pkg, activity, self._jumps, self.max_app_jumps)
        if self._jumps < self.max_app_jumps:
            return True
        self._record_anomaly(
            ctx,
            f"连续 {self._jumps} 次被切换到其它应用",
            screen=screen,
            jumps=self._jumps,
        )
        return False

    def _recover_from_jump(self, ctx, screen) -> bool:
        """其它应用跑到前台（广告落地页等）：把河马拉回来。

        只做 ``launch``，不等页面识别：拉回后由主循环重新判断当前是
        广告、看剧页还是别的页面，避免在系统选择器/广告页上干等 25 秒。
        """
        if not self._note_jump(ctx, screen):
            return False
        if ctx.device.launch(config.APP_PACKAGE, name=config.APP_NAME):
            log.info("已拉回河马剧场前台，继续看剧")
            self._missing = 0
            return True
        log.error("拉回河马剧场失败（%s/%s）",
                  screen.pkg, screen.activity)
        return self._restart_app(ctx, "拉回河马剧场失败", screen=screen)

    def _relaunch_after_back(self, ctx, screen) -> bool:
        """处理广告时按返回退出 App：重新拉起但不计为「被切走」。"""
        if ctx.device.launch(config.APP_PACKAGE, name=config.APP_NAME):
            log.info("返回后已重新拉起河马剧场前台，继续关闭广告")
            self._missing = 0
            return True
        log.error("重新拉起河马剧场失败（%s/%s）",
                  screen.pkg, screen.activity)
        return self._restart_app(ctx, "重新拉起河马剧场失败", screen=screen)

    def _recover_page(self, ctx, screen, reason: str) -> bool:
        """河马在前台但不在看剧页（福利中心/H5/转场）：交给导航退出。"""
        if ctx.nav.ensure(ModuleId.DRAMA,
                          timeout=config.OUTSIDE_WAIT,
                          restarts=0):
            self._missing = 0
            return True
        return self._restart_app(ctx, reason, screen=screen)

    def _recover_missing_ring(self, ctx, ring, screen,
                              reason: str = "金币控件丢失") -> bool:
        """控件暂时消失时先等它回来；宽限期后计一次丢失并上滑一次。

        宽限期结束仍缺控件时，先重新确认一次页面：外部应用/广告/非看剧页
        一律走对应恢复，只有干净的看剧页才允许上滑，避免在广告页上上滑
        触发广告深链跳出应用。
        """
        deadline = time.monotonic() + self.missing_grace
        snap = screen
        while time.monotonic() < deadline:
            task_progress(ctx, "等待金币控件")
            time.sleep(self.grace_interval)
            snap = ctx.nav.snapshot()
            if snap.pkg != config.APP_PACKAGE:
                return self._recover_from_jump(ctx, snap)
            module = ctx.nav.identify_screen(snap).module
            if module is ModuleId.AD or self._screen_ad_like(snap):
                return self._handle_ad(ctx, snap)
            if module is not ModuleId.DRAMA:
                return self._recover_page(ctx, snap, "等待期间离开看剧页")
            if ring.find(snap) is not None:
                log.info("金币控件恢复显示，继续观看")
                self._missing = 0
                return True

        # 宽限期到：上滑前再确认一次当前页面，绝不在广告/非看剧页上上滑。
        snap = ctx.nav.snapshot()
        if snap.pkg != config.APP_PACKAGE:
            return self._recover_from_jump(ctx, snap)
        module = ctx.nav.identify_screen(snap).module
        if module is ModuleId.AD or self._screen_ad_like(snap):
            return self._handle_ad(ctx, snap)
        if module is not ModuleId.DRAMA:
            return self._recover_page(ctx, snap, "控件丢失后离开看剧页")

        restarts = self._restarts
        if not self._on_missing(ctx, reason, screen=snap):
            return False
        if self._restarts != restarts:
            # 刚刚尝试过重启，页面状态未知，交给主循环重新识别，不再上滑。
            return True
        # 控件一直没回来：带保护地上滑，尝试切到下一集。
        return self._swipe_next(ctx)

    def _dismiss_teen_mode(self, ctx, screen) -> bool:
        """看剧页「青少年模式」弹窗：只点「我知道了」，确认消失后返回 True。"""
        node = _teen_mode_popup(screen)
        if node is None:
            return False
        log.warning("检测到「%s」弹窗，点击「%s」关闭 @ %s",
                    config.TEEN_MODE_POPUP_TITLE,
                    config.TEEN_MODE_CONFIRM_TEXT, node.bounds)
        ctx.device.click_bounds(node.bounds)
        time.sleep(config.TEEN_MODE_DISMISS_WAIT)
        snap = ctx.nav.snapshot()
        if _teen_mode_popup(snap) is None:
            log.info("「%s」弹窗已关闭，继续看剧",
                     config.TEEN_MODE_POPUP_TITLE)
            return True
        self._record_anomaly(
            ctx, f"「{config.TEEN_MODE_POPUP_TITLE}」弹窗无法关闭",
            screen=snap)
        return False

    def _handle_ad(self, ctx, screen) -> bool:
        """广告/看视频页：按返回键关闭。

        整屏广告会把上滑当成「打开详情」（实测 75%/60% 起滑都会打开
        闲鱼/BeiZi 落地页），返回键才可靠：落地页 → 插屏广告 → 信息流，
        一般按两次返回；返回后若退出 App，主循环会重新拉起河马。
        """
        log.info("检测到广告/看视频页（%s/%s），按返回关闭",
                 screen.pkg, screen.activity)
        started = time.monotonic()
        deadline = started + self.ad_wait
        backs = 0
        snap = screen
        while time.monotonic() < deadline:
            task_progress(ctx, "关闭广告")
            time.sleep(self.ad_settle if backs == 0
                       else self.ad_back_interval)
            snap = ctx.nav.snapshot()
            if snap.pkg != config.APP_PACKAGE:
                # 返回键退出 App 属于广告关闭链路，不计入「被切到其它应用」。
                if not self._relaunch_after_back(ctx, snap):
                    return False
                continue
            module = ctx.nav.identify_screen(snap).module
            ad_like = self._screen_ad_like(snap)
            if (module is ModuleId.DRAMA and not ad_like
                    and self._ring(ctx).find(snap) is not None):
                log.info("广告已关闭，回到看剧页")
                self._missing = 0
                return True
            if module is not ModuleId.AD and not ad_like:
                return self._recover_page(ctx, snap, "广告后离开看剧页")
            if backs >= self.max_ad_backs:
                break
            backs += 1
            ctx.device.press_back()
        elapsed = time.monotonic() - started
        log.warning("广告/看视频页处理 %.1fs 仍未关闭（已按返回 %d 次）",
                    elapsed, backs)
        return self._restart_app(ctx, "广告/看视频页无法关闭", screen=snap)

    def _recover_after_sample(self, ctx, ring, reason) -> bool:
        """采样中断后按当前页面状态恢复；未知页面不直接上滑。"""
        screen = ctx.nav.snapshot()
        if screen.pkg != config.APP_PACKAGE:
            return self._recover_from_jump(ctx, screen)
        module = ctx.nav.identify_screen(screen).module
        if module is ModuleId.AD or self._screen_ad_like(screen):
            return self._handle_ad(ctx, screen)
        if module is not ModuleId.DRAMA:
            return self._recover_page(ctx, screen, reason or "离开看剧页")
        if ring.find(screen) is None:
            return self._recover_missing_ring(ctx, ring, screen,
                                              reason or "金币控件丢失")
        # 控件还在，只是截图失败/有效样本不足：稍等再重采，不滑动。
        time.sleep(config.PROGRESS_RETRY_WAIT)
        return self._on_missing(ctx, reason or "有效采样不足", screen=screen)

    # ---------- 辅助 ----------
    @staticmethod
    def _screen_ad_like(screen) -> bool:
        """页面是否命中广告容器/文案（无金币控件）；伪快照按否处理。"""
        try:
            return looks_like_ad_screen(screen)
        except Exception:
            return False

    def _at_drama(self, ctx) -> bool:
        try:
            return ctx.nav.identify().module is ModuleId.DRAMA
        except Exception:
            return False

    def _wait_widget(self, ctx) -> bool:
        ring = self._ring_or_none(ctx)
        if ring is None:
            return False
        return timing.wait_until(
            lambda: ring.find(ctx.nav.snapshot()) is not None,
            config.WIDGET_WAIT, interval=0.5, desc="等待金币控件")

    @staticmethod
    def _ring(ctx):
        ring = WatchDramaTask._ring_or_none(ctx)
        if ring is None:
            raise RuntimeError("河马剧场缺少 welfare_ring 控件")
        return ring

    @staticmethod
    def _ring_or_none(ctx):
        try:
            return ctx.nav.overlay("welfare_ring")
        except Exception:
            center = getattr(ctx, "center", None)
            return getattr(center, "ring", None)

    def _measure(self, ctx, ring, screen):
        result = ring.progress(screen)
        if result is not None:
            return result
        time.sleep(config.PROGRESS_RETRY_WAIT)
        screen = ctx.nav.snapshot()
        if ctx.nav.identify_screen(screen).module is not ModuleId.DRAMA:
            return None
        return ring.progress(screen)

    def _on_missing(self, ctx, reason: str, screen=None) -> bool:
        self._missing += 1
        log.warning("%s（连续失败 %d/%d）",
                    reason, self._missing, self.max_missing_videos)
        if self._missing < self.max_missing_videos:
            return True
        log.warning("连续 %d 次恢复失败，尝试重启河马", self._missing)
        return self._restart_app(
            ctx,
            f"连续 {self.max_missing_videos} 次恢复失败：{reason}",
            screen=screen,
        )

    def _swipe_next(self, ctx) -> bool:
        before = _page_signature(ctx.nav.snapshot())
        log.info("上滑下一集")
        if not ctx.nav.swipe_up_in_app(
                start_ratio=config.SWIPE_START_RANGE,
                end_ratio=config.SWIPE_END_RANGE,
                x_range=config.SWIPE_X_RANGE,
                duration_range=config.SWIPE_DURATION_RANGE):
            log.warning("上滑时离开看剧页，已拉回；本次不再重复上滑")
            # swipe_up_in_app 已把河马拉回，不能再拿拉回后的快照判断是否
            # 「在外应用」；优先使用它记录的真实跳转目标。
            jump = getattr(ctx.nav, "last_swipe_jump", None)
            if jump is not None:
                pkg, activity = jump
                return self._note_jump(ctx, pkg=pkg, activity=activity)
            snap = ctx.nav.snapshot()
            if getattr(snap, "pkg", None) == config.APP_PACKAGE:
                log.warning("上滑后已回到河马剧场内，本次不计为切到其它应用")
                return True
            return self._note_jump(ctx, snap)
        timing.pause(self.post_swipe_min, self.post_swipe_max)
        after_screen = ctx.nav.snapshot()
        if self._dismiss_teen_mode(ctx, after_screen):
            return True
        after = _page_signature(after_screen)
        if before is not None and after is not None:
            if before == after:
                log.warning("上滑后剧集未变化（%s），可能被弹窗/遮挡层拦截",
                            _format_signature(before))
            else:
                log.info("上滑后已切集：%s → %s",
                         _format_signature(before),
                         _format_signature(after))
        return True

    def _limit_reason(self) -> str:
        """命中调试上限时返回原因（空串表示未命中）。"""
        if self.max_episodes and self._episodes >= self.max_episodes:
            return f"达到调试上限 max_episodes={self.max_episodes}"
        if (self.max_minutes
                and time.monotonic() - self._started >= self.max_minutes * 60):
            return f"达到调试上限 max_minutes={self.max_minutes:.0f}"
        return ""

    def _caps_reached(self) -> bool:
        return bool(self._limit_reason())

    def _record_anomaly(self, ctx, reason: str, screen=None, **extra) -> None:
        data = {
            "reason": reason,
            "title": config.WELFARE_DRAMA_ROW_TEXT,
            "description": "",
            "button": config.WELFARE_CLAIM_TEXT,
            "state": "blocked",
            "episode": self._episodes + 1,
            "completed_episodes": self._episodes,
            "dead": self._dead,
            "missing": self._missing,
            "jumps": self._jumps,
            "restarts": self._restarts,
            "claims": self._claims,
            "params": {
                "min_watch_seconds": self.min_watch_seconds,
                "max_watch_seconds": self.max_watch_seconds,
                "sample_interval_min": self.sample_interval_min,
                "sample_interval_max": self.sample_interval_max,
                "min_samples": self.min_samples,
                "max_samples": self.max_samples,
                "max_dead_videos": self.max_dead_videos,
                "max_missing_videos": self.max_missing_videos,
                "epsilon": self.epsilon,
                "missing_grace": self.missing_grace,
                "ad_wait": self.ad_wait,
                "max_app_jumps": self.max_app_jumps,
                "max_app_restarts": self.max_app_restarts,
                "full_ring_episodes": self.full_ring_episodes,
                "max_claim_steps": self.max_claim_steps,
            },
            **extra,
        }
        log.error("看剧任务异常结束：%s | %s", reason, data)
        # 采证与恢复由框架统一处理：抛 BLOCKED 结果，TaskExecutor 采集
        # 现场（含 evidence）并决定是否重启重试。
        raise TaskBlockedError(reason, evidence=data)
