# -*- coding: utf-8 -*-
"""小任务二：看广告得金币。

开始条件（任务中心「日常任务」）：
    找到「看广告得金币」行右侧的「领福利」按钮并点击，进入奖励视频页
    （AwardVideoPlayActivity）。

结束条件（广告页）：
    左上角 video_countdown 文案从「Xs后可领取XXX金币」变成「已成功领取XXX金币」。

单轮流程：
    点「领福利」→ 连续观看当前广告组；完成后点击「领取奖励/继续看广告」进入
    下一条。整组结束或奖励低于阈值时，直接关闭广告页退出。

进入后抓不到有效广告（倒计时读不到 / 页面没加载出来）：
    1. 「惊喜活动 金币不停」页：点右上角「广告 | ✕」→ 点确认弹窗的
       close_view，活动页直接退出回任务中心，不重启应用；
    2. 直播形式广告：没有 video_countdown，等待 AD_LIVE_WAIT（默认 30s）
       后点右上角关闭按钮，按完成处理；关不掉就强制退出应用重新进入；
    3. 都不是：立即退出（有弹窗就关闭），继续下一轮。

结束条件：
    广告组结束、广告奖励低于阈值、入口消失（当日次数用尽），或连续
    AD_MAX_FAILURES 次没抓到有效广告。
"""
import logging
import re
import time

from .. import spec as config
from .... import timing
from ..modules.ad_video import AdSession
from ..modules.ids import ModuleId
from .base import require_task_entry
from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)


class WatchAdTask(BaseTask):
    name = "看广告得金币"

    def __init__(self, sample_interval: float = None, max_wait: float = None,
                 max_rounds: int = None, max_failures: int = None,
                 probe_timeout: float = None, probe_interval: float = None,
                 back_delay_min: float = None, back_delay_max: float = None,
                 round_delay_min: float = None, round_delay_max: float = None,
                 live_wait: float = None,
                 min_reward_coins: int = None):
        """
        sample_interval: 读取倒计时文案的间隔（秒）
        max_wait: 单次广告最长等待时间（安全阀）
        max_rounds: 调试用，最多看多少个广告后结束（0 = 直到入口消失）
        max_failures: 连续多少次没抓到有效广告后结束任务
        probe_timeout: 进入广告页后等待有效倒计时文案的时间
        probe_interval: 抓取有效文案的轮询间隔
        back_delay_min / back_delay_max: 领取完成后到退出广告页的随机延时
        round_delay_min / round_delay_max: 两轮之间的随机间隔
        live_wait: 直播形式广告（无倒计时）等待关闭按钮出现的秒数
        min_reward_coins: 广告奖励低于该值时结束本组广告
        """
        self.sample_interval = (config.AD_SAMPLE_INTERVAL if sample_interval is None
                                else sample_interval)
        self.max_wait = config.AD_MAX_WAIT if max_wait is None else max_wait
        self.max_rounds = config.AD_MAX_ROUNDS if max_rounds is None else max_rounds
        self.max_failures = config.AD_MAX_FAILURES if max_failures is None else max_failures
        self.probe_timeout = (config.AD_PROBE_TIMEOUT if probe_timeout is None
                              else probe_timeout)
        self.probe_interval = (config.AD_PROBE_INTERVAL if probe_interval is None
                               else probe_interval)
        self.live_wait = config.AD_LIVE_WAIT if live_wait is None else live_wait
        self.min_reward_coins = (
            config.AD_MIN_REWARD_COINS if min_reward_coins is None
            else min_reward_coins)
        self.back_delay_min = (config.AD_BACK_DELAY_MIN if back_delay_min is None
                               else back_delay_min)
        self.back_delay_max = (config.AD_BACK_DELAY_MAX if back_delay_max is None
                               else back_delay_max)
        self.round_delay_min = (config.AD_ROUND_DELAY_MIN if round_delay_min is None
                                else round_delay_min)
        self.round_delay_max = (config.AD_ROUND_DELAY_MAX if round_delay_max is None
                                else round_delay_max)
        if self.back_delay_min > self.back_delay_max:
            self.back_delay_min, self.back_delay_max = (
                self.back_delay_max, self.back_delay_min)
        if self.round_delay_min > self.round_delay_max:
            self.round_delay_min, self.round_delay_max = (
                self.round_delay_max, self.round_delay_min)

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        if ad.is_visible():
            return True
        if not ctx.center.is_task_center():
            return False
        # 任务中心列表懒加载，入口可能不在当前屏；交给 start() 回顶逐屏
        # 查找，确实找不到再按「未找到任务入口」处理。
        return True

    def is_done(self, ctx) -> bool | None:
        """任务中心行进度达到 X/Y 时视为今天已完成。"""
        if not ctx.center.is_task_center():
            return None
        progress = ctx.center.daily_task_progress(config.AD_TASK_TITLE)
        if progress is None:
            return None
        return progress[0] >= progress[1]

    def start(self, ctx) -> bool:
        """点击「领福利」进入广告页；点不进去时继续重试。

        连续 self.max_failures 次都没进入广告页才返回 False。
        """
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        invalid = 0
        while invalid < self.max_failures:
            if ad.is_visible():
                return True
            entry = require_task_entry(
                ctx, "watch-ad", config.AD_TASK_TITLE,
                scrolls=config.AD_ENTRY_SCROLLS)
            if entry is None:
                return False
            log.info("点击「%s」标题（按钮=%r）@ %s",
                     entry.display_name, entry.button_text,
                     entry.title_click_bounds)
            ctx.device.click_bounds(entry.title_click_bounds)
            if ad.wait_visible():
                log.info("已进入广告页")
                return True
            if ad.is_live_form():
                log.info("已进入直播形式广告")
                return True

            invalid += 1
            log.warning("点击后未进入广告页（连续未抓到有效广告 %d/%d）",
                        invalid, self.max_failures)
            self._leave_ad(ctx)
            if invalid < self.max_failures:
                self._recover_task_center(ctx)

        log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
        return False

    def run(self, ctx) -> TaskResult:
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        session = AdSession(
            ad,
            sample_interval=self.sample_interval,
            max_wait=self.max_wait,
            probe_timeout=self.probe_timeout,
            probe_interval=self.probe_interval,
            live_wait=self.live_wait,
        )
        rounds = 0
        invalid = 0  # 连续没抓到有效广告的次数
        next_countdown_text = None

        while True:
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 个广告，结束「%s」", self.max_rounds, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", rounds=rounds)

            rounds += 1
            task_progress(ctx, f"第 {rounds} 个广告")
            log.info("▶ 第 %d 个广告（连续未抓到有效广告 %d/%d）",
                     rounds, invalid, self.max_failures)

            # 第一轮由 start() 打开广告页；后续轮次在这里点「领福利」。
            # 直播广告的 Activity 不是 AwardVideoPlayActivity，is_visible()
            # 为 False，但 is_live_form() 为 True——此时要直接消费当前广告，
            # 不能再调 _open_entry()（ensure() 会把直播广告页导航走）。
            if not (ad.is_visible() or ad.is_live_form()) \
                    and not self._open_entry(ctx):
                invalid += 1
                log.warning("点击领福利后未进入广告页（连续未抓到有效广告 %d/%d）",
                            invalid, self.max_failures)
                self._leave_ad(ctx, session)
                if invalid >= self.max_failures:
                    log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
                    return TaskResult.blocked(
                        "连续未抓到有效广告", invalid=invalid, rounds=rounds)
                self._recover_task_center(ctx)
                continue

            # 奖励在倒计时文案里可提前读取；奖励低于阈值就直接关闭广告组。
            countdown_text = next_countdown_text or ad.countdown_text()
            next_countdown_text = None
            if not ad.is_valid_ad_text(countdown_text):
                countdown_text = None
            if countdown_text:
                reward = self._reward_coins(countdown_text)
                if reward is not None and reward < self.min_reward_coins:
                    log.info("本条广告奖励 %d 金币，低于阈值 %d，结束广告组",
                             reward, self.min_reward_coins)
                    return TaskResult.limited("奖励低于阈值",
                                              code="limit.incomplete",
                                              reward=reward, rounds=rounds)

            # 读广告形态、等待领取的公共流程在 AdSession 里，打卡子任务共用。
            result = session.watch_one(countdown_text=countdown_text)

            if result.kind == "claimed":
                invalid = 0  # 抓到有效广告，失败计数清零
                reward = self._reward_coins(result.text)
                if reward is not None and reward < self.min_reward_coins:
                    log.info("本条广告奖励 %d 金币，低于阈值 %d，结束广告组",
                             reward, self.min_reward_coins)
                    return TaskResult.limited("奖励低于阈值",
                                              code="limit.incomplete",
                                              reward=reward, rounds=rounds)

                if self.max_rounds and rounds >= self.max_rounds:
                    log.info("达到调试上限 %d 个广告，结束「%s」",
                             self.max_rounds, self.name)
                    return TaskResult.limited("达到调试上限",
                                              code="limit.cap", rounds=rounds)

                next_state = self._continue_after_claim(ctx, ad)
                if next_state is None or next_state[0] != "next":
                    log.info("广告组已全部看完或没有后续广告，结束「%s」",
                             self.name)
                    return self._completion_result(ctx, "广告组已结束",
                                                   rounds=rounds)

                next_countdown_text = next_state[1]
                continue
            elif result.kind == "unclaimed":
                invalid = 0
                log.warning("本轮未确认领取成功")
            elif result.kind == "live_closed":
                invalid = 0  # 直播广告已关闭，按完成处理
                log.info("直播形式广告已关闭，视为完成本轮")
            elif result.kind == "surprise":
                invalid += 1  # 跳过了活动页，本轮没有看到有效广告
                log.info("检测到「惊喜活动」页面（无倒计时），直接关闭跳过"
                         "（连续未抓到有效广告 %d/%d）", invalid, self.max_failures)
                if invalid >= self.max_failures:
                    log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
                    return TaskResult.blocked(
                        "连续未抓到有效广告", invalid=invalid, rounds=rounds)
            elif result.kind == "live_failed":
                invalid += 1
                log.warning("直播形式广告未能关闭（连续未抓到有效广告 %d/%d），"
                            "交由框架重启恢复", invalid, self.max_failures)
                return TaskResult.blocked(
                    "直播形式广告未能关闭", invalid=invalid, rounds=rounds)
            else:  # no_ad
                invalid += 1
                log.warning("未抓到有效广告倒计时（连续未抓到有效广告 %d/%d），退出",
                            invalid, self.max_failures)
                ok = self._leave_ad(ctx, session)
                if not ok:
                    log.warning("未能回到任务中心，结束「%s」", self.name)
                    return TaskResult.blocked(
                        "未能回到任务中心", invalid=invalid, rounds=rounds)
                if invalid >= self.max_failures:
                    log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
                    return TaskResult.blocked(
                        "连续未抓到有效广告", invalid=invalid, rounds=rounds)
                self._recover_task_center(ctx)
                continue

            # 无论是否确认成功，都按识别到的模块退出，避免卡在广告页。
            # 直播 / 惊喜活动页的退出策略由各自模块定义（不按返回）；
            # 退不出去时返回 BLOCKED，由框架统一重启重进。
            back_ok = self._leave_ad(ctx, session)
            if not back_ok:
                log.warning("未能回到任务中心，结束「%s」", self.name)
                return TaskResult.blocked(
                    "未能回到任务中心", rounds=rounds, invalid=invalid)

            if ctx.center.find_task_row(
                    "watch-ad", scrolls=config.AD_ENTRY_SCROLLS) is None:
                log.info("「%s」入口已消失（可能已达当日上限），结束",
                         config.AD_TASK_TITLE)
                return self._completion_result(ctx, "任务入口已消失",
                                               rounds=rounds)

            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 个广告，结束「%s」", self.max_rounds, self.name)
                return TaskResult.limited("达到调试上限",
                                          code="limit.cap", rounds=rounds)

            timing.pause(self.round_delay_min, self.round_delay_max,
                         "  %.1fs 后开始下一个广告")

    def _completion_result(self, ctx, reason: str, **evidence) -> TaskResult:
        """结束前按任务行 X/Y 进度判定 D 或 L。"""
        try:
            done = bool(self.is_done(ctx))
        except Exception:
            done = False
        if done:
            return TaskResult.done("看广告任务已完成（X/Y 满）",
                                   code="done.completed", **evidence)
        return TaskResult.limited(reason, code="limit.incomplete", **evidence)

    # ---------- 工具 ----------
    @staticmethod
    def _continue_after_claim(ctx, ad):
        state = ad.wait_continue_state(timeout=1.5)
        if state is None:
            log.info("广告页没有直接继续入口，打开退出提示检查广告组按钮")
            ctx.device.press_back()
            time.sleep(1.0)
            state = ad.wait_continue_state(timeout=config.AD_POPUP_TIMEOUT)

        if state is None or state[0] != "continue":
            return state

        log.info("点击广告组继续/领奖入口 @ %s", state[1])
        ctx.device.click_bounds(state[1])
        return ad.wait_next_countdown()

    @staticmethod
    def _reward_coins(text: str):
        match = re.search(config.AD_REWARD_RE, text or "")
        return int(match.group(1)) if match else None

    def _open_entry(self, ctx) -> bool:
        if not ctx.center.ensure():
            return False
        entry = ctx.center.find_task_row(
            "watch-ad", scrolls=config.AD_ENTRY_SCROLLS)
        if entry is None:
            return False

        ctx.task_entry = entry
        log.info("点击「%s」标题（按钮=%r）@ %s",
                 entry.display_name, entry.button_text,
                 entry.title_click_bounds)
        ctx.device.click_bounds(entry.title_click_bounds)
        ad = ctx.nav.view(ModuleId.AD_VIDEO)
        if ad.wait_visible():
            log.info("已进入广告页，开始等待领取")
            return True
        if ad.is_live_form():
            log.info("已进入直播形式广告，开始等待领取")
            return True
        return False

    def _leave_ad(self, ctx, session=None) -> bool:
        """按当前识别到的模块退出广告页，直到回到任务中心。

        退出动作由模块的 ``leave_step()`` 定义：普通广告点 close_view/返回、
        直播只点右上角 X、惊喜活动点「广告 | ✕」。退不出去时返回 False，
        由任务结果 BLOCKED 交给框架重启恢复。
        """
        if ctx.nav is not None:
            ad = ctx.nav.view(ModuleId.AD_VIDEO)
            if ad.is_visible() or ad.is_live_form():
                log.info("  按模块策略退出广告页 ...")
            if session is not None:
                if session.leave_to(ctx.nav, ModuleId.TASK_CENTER):
                    return True
            elif ctx.nav.leave(ModuleId.TASK_CENTER):
                return True
            return False

        # 没有 Navigator 的退化路径：交给起点页导航（无弹窗处理）
        log.info("  回到任务中心 ...")
        return ctx.center.ensure()

    def _recover_task_center(self, ctx) -> bool:
        """失败一轮后确保回到任务中心，再继续领取福利。"""
        if ctx.center.is_task_center():
            return True
        log.info("  回到任务中心 ...")
        if ctx.nav is not None:
            return ctx.nav.ensure(ModuleId.TASK_CENTER)
        return ctx.center.ensure()
