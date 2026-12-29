# -*- coding: utf-8 -*-
"""小任务三：领取宝箱。

开始条件（任务中心）：
    右侧宝箱可领取（如「点击领176」），或正在冷却（如「19:55 领58」）。
    冷却期间每分钟复查，直到当天宝箱领完。

领取流程：
    1. 点击宝箱；
    2. 出现奖励选择时选「看视频领更多」，否则直接进入奖励弹窗；
    3. 视频奖励进入 HomeActivity 视频流，右侧任务挂件
       ``pendant_task_status`` 显示 ``mm:ss`` 倒计时；倒计时停滞时上滑
       保持播放，结束后挂件变成「已完成」；
    4. 点「已完成」挂件回到任务中心，再次点宝箱，此时不再有奖励选择，
       直接弹出「开宝箱奖励已到账」；
    5. 点 X 关闭奖励弹窗，继续领下一个宝箱。

结束条件：
    没有可领取宝箱和冷却倒计时。

注意：奖励弹窗不能用返回键关闭（实测会直接退出任务中心到首页），必须点 X。
"""
import logging
import time

from .. import spec as config
from ..modules.ids import ModuleId
from .... import timing
from ....tasks.base import (BaseTask, TaskBlockedError, TaskResult,
                           task_progress)

log = logging.getLogger(__name__)


class ClaimChestTask(BaseTask):
    name = "领取宝箱"

    # ---------- 生命周期 ----------
    def _daily_index(self, ctx) -> int:
        """读取当日已开到的最大宝箱序号（跨运行持久化）。"""
        day_state = getattr(ctx, "day_state", None)
        if day_state is None:
            return 0
        try:
            return int(day_state.get("claim-chest", "chest_index", 0) or 0)
        except Exception:
            return 0

    def _save_progress(self, ctx, progress: dict) -> None:
        index = int(progress.get("index") or 0)
        total = int(progress.get("total") or config.CHEST_DAILY_TOTAL)
        if index <= 0:
            return
        day_state = getattr(ctx, "day_state", None)
        if day_state is not None:
            try:
                day_state.update("claim-chest", chest_index=index,
                                 chest_total=total)
            except Exception as e:
                log.warning("保存宝箱当日进度失败（忽略）: %s", e)

    def _completion_result(self, ctx, progress: dict | None = None,
                           rounds: int = 0) -> TaskResult:
        progress = progress or {}
        index = max(int(progress.get("index") or 0), self._daily_index(ctx))
        total = int(progress.get("total") or config.CHEST_DAILY_TOTAL)
        evidence = {"chest_index": index, "chest_total": total,
                    "rounds": rounds, "confirmed": index > 0}
        if index >= total:
            return TaskResult.done("今日已领满全部宝箱",
                                   code="done.completed", **evidence)
        return TaskResult.limited("今日宝箱未领满", code="limit.incomplete",
                                  **evidence)

    def can_start(self, ctx) -> bool | TaskResult:
        if not ctx.center.is_task_center():
            return False
        chest = ctx.nav.overlay("chest")
        if (chest.find_video_choice() is not None
                or chest.find_claim() is not None
                or chest.find_countdown()):
            return True
        log.info("任务中心没有可领取宝箱或冷却倒计时，结束宝箱任务")
        return self._completion_result(ctx, rounds=0)

    def start(self, ctx) -> bool | TaskResult:
        chest = ctx.nav.overlay("chest")
        if not ctx.center.ensure():
            return False
        if (chest.find_video_choice() is not None
                or chest.find_claim() is not None
                or bool(chest.find_countdown())):
            return True
        return self._completion_result(ctx, rounds=0)

    def run(self, ctx) -> TaskResult:
        chest = ctx.nav.overlay("chest")
        rounds = 0
        progress = {"index": self._daily_index(ctx)}
        while True:
            task_progress(ctx, "检查宝箱状态")
            if not ctx.center.is_task_center() and not ctx.center.ensure():
                log.error("无法回到任务中心，停止领取宝箱")
                return TaskResult.blocked("无法回到任务中心",
                                          rounds=rounds)

            if chest.find_video_choice() is not None:
                status = self._claim_one(ctx, chest, progress=progress)
                rounds += 1
                if status == "failed":
                    raise TaskBlockedError(
                        "未能完成待处理的宝箱视频奖励",
                        evidence={"stage": "video_reward", "rounds": rounds})
                if status == "cooling":
                    time.sleep(config.CHEST_POLL_INTERVAL)
                continue

            bounds = chest.find_claim()
            if bounds is not None:
                status = self._claim_one(ctx, chest, bounds,
                                         progress=progress)
                rounds += 1
                if status == "failed":
                    raise TaskBlockedError(
                        "宝箱领取未能确认奖励到账",
                        evidence={"stage": "claim",
                                  "bounds": list(bounds),
                                  "rounds": rounds})
                if status == "cooling":
                    time.sleep(config.CHEST_POLL_INTERVAL)
                continue

            countdown = chest.find_countdown()
            if not countdown:
                log.info("没有可领取宝箱或冷却倒计时，结束宝箱任务")
                return self._completion_result(ctx, progress,
                                               rounds=rounds)

            log.info("宝箱冷却中（%s），60 秒后重新检查", countdown)
            time.sleep(config.CHEST_POLL_INTERVAL)

    def _capture_progress(self, ctx, chest, progress) -> None:
        """领取成功弹窗出现时读取「今天共有N个 / 第M个」并持久化。"""
        fn = getattr(chest, "reward_progress", None)
        if not callable(fn):
            return
        info = fn()
        if not info:
            return
        if progress is None:
            progress = {}
        progress["index"] = max(int(progress.get("index") or 0),
                                int(info.get("index") or 0))
        progress["total"] = int(info.get("total")
                                or config.CHEST_DAILY_TOTAL)
        log.info("宝箱当日进度：第 %d 个 / 共 %d 个",
                 progress["index"], progress["total"])
        self._save_progress(ctx, progress)

    def _claim_one(self, ctx, chest, bounds=None, progress=None) -> str:
        """领取或探测一个宝箱。

        返回 ``claimed``（已领取）、``cooling``（冷却中，稍后重试）、
        ``failed``（无法确认，交给恢复流程）。
        """
        response = "video" if chest.find_video_choice() is not None else ""
        if not response:
            if bounds is None:
                bounds = chest.find_claim()
            if bounds is None:
                log.warning("未找到待领取宝箱")
                return "failed"
            text = chest.claim_text()
            log.info("点击宝箱「%s」@ %s", text or "宝箱挂件", bounds)
            ctx.device.click_bounds(bounds)
            response = chest.wait_claim_response()

        if response == "video":
            choice = chest.find_video_choice()
            if choice is None:
                log.error("检测到宝箱视频奖励选项后，选项已消失")
                return "failed"
            log.info("选择高奖励视频选项 @ %s", choice)
            ctx.device.click_bounds(choice)

            if not self._watch_video_reward(ctx):
                return "failed"
            # 点「已完成」回到任务中心后，奖励选择消失；下一次循环再点
            # 宝箱才会弹出「开宝箱奖励已到账」。有些版本会直接弹奖励，
            # 这里先顺手关掉，避免挡住后面的操作。
            if chest.reward_visible():
                self._capture_progress(ctx, chest, progress)
                log.info("视频奖励已到账")
                if not chest.close_reward():
                    log.warning("未能关闭宝箱奖励弹窗")
            return "claimed"

        if response == "cooling":
            countdown = chest.find_countdown()
            log.info("宝箱冷却中（%s），关闭提示后 %d 秒再试",
                     countdown or "未知", int(config.CHEST_POLL_INTERVAL))
            if not chest.close_reward():
                log.warning("未能关闭宝箱冷却提示")
            return "cooling"

        if response == "reward":
            self._capture_progress(ctx, chest, progress)
            log.info("宝箱奖励已到账")
            if chest.close_reward():
                log.info("已关闭奖励弹窗，宝箱领取完成")
            else:
                log.warning("未能关闭奖励弹窗（可能已自动消失）")
            return "claimed"

        log.warning("点击后未出现宝箱奖励、视频选择或冷却提示")
        return "failed"

    # ---------- 视频奖励 ----------
    def _watch_video_reward(self, ctx) -> bool:
        """观看「看视频领更多」奖励视频，直到挂件变成「已完成」。

        选择视频奖励后进入 HomeActivity 视频流（不是奖励视频 Activity），
        右侧任务挂件里显示 ``mm:ss`` 倒计时。倒计时结束后点「已完成」挂件
        回到任务中心。倒计时中途停滞时上滑换视频（待真机验证）。
        """
        feed = ctx.nav.view(ModuleId.VIDEO_FEED)
        if not timing.wait_until(
                lambda: bool(feed.task_pendant_text()),
                config.CHEST_VIDEO_ENTER_TIMEOUT, interval=0.5,
                desc="等待宝箱视频倒计时"):
            log.warning("选择视频奖励后未检测到宝箱视频倒计时")
            return False

        first = feed.task_pendant_seconds()
        deadline = time.time() + min(
            config.CHEST_VIDEO_MAX_WAIT,
            (first or 0) + config.CHEST_VIDEO_EXTRA_BUFFER)
        log.info("开始观看宝箱奖励视频，剩余 %s", self._format_seconds(first))

        last = None
        stall = 0
        while time.time() < deadline:
            task_progress(ctx, "观看宝箱视频")
            screen = ctx.nav.snapshot()

            if feed.task_pendant_done(screen):
                log.info("宝箱奖励视频已完成")
                return self._tap_video_done(ctx, feed, screen)

            seconds = feed.task_pendant_seconds(screen)
            if seconds is None:
                # 挂件消失：可能视频结束后已自动回到任务中心。
                if ctx.center.is_task_center():
                    log.info("已自动回到任务中心")
                    return True
                time.sleep(config.CHEST_VIDEO_SAMPLE_INTERVAL)
                continue

            if seconds <= 0:
                log.info("宝箱视频倒计时归零，等待「已完成」")
            elif seconds == last:
                stall += 1
                if stall >= config.CHEST_VIDEO_STALL_POLLS:
                    log.info("宝箱视频倒计时停滞（%s），上滑保持播放",
                             self._format_seconds(seconds))
                    if not feed.swipe_next():
                        log.warning("上滑后未能回到视频流")
                    stall = 0
                    time.sleep(1.5)
                    continue
            else:
                stall = 0

            last = seconds
            time.sleep(config.CHEST_VIDEO_SAMPLE_INTERVAL)

        log.warning("观看宝箱奖励视频超时（%.0fs），仍未完成",
                    config.CHEST_VIDEO_MAX_WAIT)
        return False

    def _tap_video_done(self, ctx, feed, screen=None) -> bool:
        """点「已完成」挂件回任务中心。"""
        bounds = feed.task_pendant_bounds(screen)
        if bounds is None:
            log.warning("宝箱视频「已完成」挂件不可点击")
            return False
        log.info("点击宝箱视频「已完成」挂件 @ %s", bounds)
        ctx.device.click_bounds(bounds)
        if timing.wait_until(lambda: ctx.center.is_task_center(),
                             config.CHEST_VIDEO_RETURN_TIMEOUT, interval=0.5,
                             desc="等待回到任务中心"):
            return True
        log.warning("点击「已完成」后未回到任务中心，尝试重新进入")
        return bool(ctx.center.ensure())

    @staticmethod
    def _format_seconds(seconds) -> str:
        if seconds is None:
            return "未知"
        return f"{seconds // 60}:{seconds % 60:02d}"

    def finish(self, ctx) -> None:
        # 确保弹窗已关闭，否则会挡住后续任务
        chest = ctx.nav.overlay("chest")
        if chest.reward_visible():
            log.info("收尾：关闭残留的宝箱奖励弹窗")
            chest.close_reward()
        super().finish(ctx)
