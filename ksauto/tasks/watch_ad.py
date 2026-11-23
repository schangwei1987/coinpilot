# -*- coding: utf-8 -*-
"""小任务二：看广告得金币。

开始条件（任务中心「日常任务」）：
    找到「看广告得金币」行右侧的「领福利」按钮并点击，进入奖励视频页
    （AwardVideoPlayActivity）。

结束条件（广告页）：
    左上角 video_countdown 文案从「Xs后可领取XXX金币」变成「已成功领取XXX金币」。

单轮流程：
    点「领福利」→ 进入后先确认能抓到有效倒计时（如「24s后可领取327金币」）→
    每 AD_SAMPLE_INTERVAL 秒读一次 → 领取完成 → 随机停留 → 按返回键 →
    「再看1个」弹窗点 X 关闭 → 回到任务中心 → 继续下一轮。

进入后抓不到有效广告（倒计时读不到 / 页面没加载出来）：
    1. 「惊喜活动 金币不停」页：点右上角「广告 | ✕」→ 点确认弹窗的
       close_view，活动页直接退出回任务中心，不重启应用；
    2. 直播形式广告：没有 video_countdown，等待 AD_LIVE_WAIT（默认 30s）
       后点右上角关闭按钮，按完成处理；关不掉就强制退出应用重新进入；
    3. 都不是：立即退出（有弹窗就关闭），继续下一轮。

结束条件：
    入口消失（当日次数用尽）或连续 AD_MAX_FAILURES 次没抓到有效广告。
"""
import logging
import time

from .. import config, timing
from .base import BaseTask

log = logging.getLogger(__name__)


class WatchAdTask(BaseTask):
    name = "看广告得金币"

    def __init__(self, sample_interval: float = None, max_wait: float = None,
                 max_rounds: int = None, max_failures: int = None,
                 probe_timeout: float = None, probe_interval: float = None,
                 popup_timeout: float = None,
                 back_delay_min: float = None, back_delay_max: float = None,
                 round_delay_min: float = None, round_delay_max: float = None,
                 live_wait: float = None):
        """
        sample_interval: 读取倒计时文案的间隔（秒）
        max_wait: 单次广告最长等待时间（安全阀）
        max_rounds: 调试用，最多看多少个广告后结束（0 = 直到入口消失）
        max_failures: 连续多少次没抓到有效广告后结束任务
        probe_timeout: 进入广告页后等待有效倒计时文案的时间
        probe_interval: 抓取有效文案的轮询间隔
        popup_timeout: 回退后等待关闭弹窗 X 的秒数
        back_delay_min / back_delay_max: 领取完成后到按返回键的随机延时
        round_delay_min / round_delay_max: 两轮之间的随机间隔
        live_wait: 直播形式广告（无倒计时）等待关闭按钮出现的秒数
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
        self.popup_timeout = config.AD_POPUP_TIMEOUT if popup_timeout is None else popup_timeout
        self.live_wait = config.AD_LIVE_WAIT if live_wait is None else live_wait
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
        if ctx.ad_page.is_visible():
            return True
        if not ctx.start_page.is_task_center():
            return False
        if ctx.start_page.find_ad_entry() is not None:
            return True
        log.info("任务中心未找到「%s」入口，跳过", config.AD_TASK_TITLE)
        return False

    def start(self, ctx) -> bool:
        """点击「领福利」进入广告页；点不进去时继续重试。

        连续 self.max_failures 次都没进入广告页才返回 False。
        """
        invalid = 0
        while invalid < self.max_failures:
            if ctx.ad_page.is_visible():
                return True
            if not ctx.start_page.ensure():
                return False

            bounds = ctx.start_page.find_ad_entry()
            if bounds is None:
                log.info("未找到「%s」的「%s」按钮",
                         config.AD_TASK_TITLE, config.AD_CLAIM_TEXT)
                return False

            log.info("点击「%s」的「%s」@ %s",
                     config.AD_TASK_TITLE, config.AD_CLAIM_TEXT, bounds)
            ctx.device.click_bounds(bounds)
            if ctx.ad_page.wait_visible():
                log.info("已进入广告页")
                return True
            if ctx.ad_page.is_live_form():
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

    def run(self, ctx) -> None:
        rounds = 0
        invalid = 0  # 连续没抓到有效广告的次数

        while True:
            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 个广告，结束「%s」", self.max_rounds, self.name)
                return

            rounds += 1
            log.info("▶ 第 %d 个广告（连续未抓到有效广告 %d/%d）",
                     rounds, invalid, self.max_failures)

            # 第一轮由 start() 打开广告页；后续轮次在这里点「领福利」。
            # 直播广告的 Activity 不是 AwardVideoPlayActivity，is_visible()
            # 为 False，但 is_live_form() 为 True——此时要直接消费当前广告，
            # 不能再调 _open_entry()（ensure() 会把直播广告页导航走）。
            if not (ctx.ad_page.is_visible() or ctx.ad_page.is_live_form()) \
                    and not self._open_entry(ctx):
                invalid += 1
                log.warning("点击领福利后未进入广告页（连续未抓到有效广告 %d/%d）",
                            invalid, self.max_failures)
                self._leave_ad(ctx)
                if invalid >= self.max_failures:
                    log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
                    return
                self._recover_task_center(ctx)
                continue

            # 先快速识别「惊喜活动 金币不停」页：同样没有倒计时，但右上角
            # 「广告 | ✕」直接关闭即可，不用等探测超时，也不用重启应用。
            surprise = ctx.ad_page.is_surprise_form()
            text = "" if surprise else ctx.ad_page.wait_countdown(
                self.probe_timeout, self.probe_interval)
            if not text and not surprise:
                surprise = ctx.ad_page.is_surprise_form()

            entered_live = False
            live_result = ""
            surprise_skipped = False
            if surprise:
                log.info("检测到「惊喜活动」页面（无倒计时），直接关闭跳过")
                surprise_skipped = ctx.ad_page.close_surprise_ad()
            elif not text and ctx.ad_page.is_live_form():
                # 直播形式广告：没有 video_countdown，观看约 30s 后右上角才出现 X
                entered_live = True
                live_result = ctx.ad_page.wait_live_ad(self.live_wait,
                                                       self.probe_interval)

            if live_result in ("closed", "gone"):
                invalid = 0  # 直播广告已关闭，按完成处理
                log.info("直播形式广告已关闭，视为完成本轮")
            elif surprise_skipped:
                invalid += 1  # 跳过了活动页，本轮没有看到有效广告
                log.info("已跳过「惊喜活动」页面（连续未抓到有效广告 %d/%d）",
                         invalid, self.max_failures)
                if invalid >= self.max_failures:
                    log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
                    return
            elif text or live_result == "countdown":
                invalid = 0  # 抓到有效广告，失败计数清零
                claimed = ctx.ad_page.wait_claimed(self.max_wait, self.sample_interval)

                # 广告看完后不立刻关闭，随机停留 1~5 秒，模拟真实观看节奏
                if claimed:
                    timing.pause(self.back_delay_min, self.back_delay_max,
                                 "  %.1fs 后返回")
                else:
                    log.warning("本轮未确认领取成功")
            else:
                invalid += 1
                if entered_live:
                    # 直播广告按返回键通常退不出去，直接退出应用重进兜底
                    log.warning("直播形式广告未能关闭（连续未抓到有效广告 %d/%d），"
                                "重启应用兜底", invalid, self.max_failures)
                    ok = self._restart_recover(ctx)
                else:
                    log.warning("未抓到有效广告倒计时（连续未抓到有效广告 %d/%d），退出",
                                invalid, self.max_failures)
                    ok = self._leave_ad(ctx)
                if not ok:
                    log.warning("未能回到任务中心，结束「%s」", self.name)
                    return
                if invalid >= self.max_failures:
                    log.info("连续 %d 次没抓到有效广告，结束「%s」", invalid, self.name)
                    return
                self._recover_task_center(ctx)
                continue

            # 无论是否确认成功，都回退 + 关闭弹窗，避免卡在广告页。
            # 直播 / 惊喜活动页的返回键不可靠，只确认是否已回任务中心，
            # 退不出去再重启应用兜底。
            if (entered_live and live_result in ("closed", "gone")) or surprise_skipped:
                back_ok = self._back_on_task_center(ctx, press_back=False)
                if not back_ok:
                    back_ok = self._restart_recover(ctx)
            else:
                back_ok = self._leave_ad(ctx)
            if not back_ok:
                log.warning("未能回到任务中心，结束「%s」", self.name)
                return

            if ctx.start_page.find_ad_entry() is None:
                log.info("「%s」入口已消失（可能已达当日上限），结束",
                         config.AD_TASK_TITLE)
                return

            if self.max_rounds and rounds >= self.max_rounds:
                log.info("达到调试上限 %d 个广告，结束「%s」", self.max_rounds, self.name)
                return

            timing.pause(self.round_delay_min, self.round_delay_max,
                         "  %.1fs 后开始下一个广告")

    # ---------- 工具 ----------
    def _open_entry(self, ctx) -> bool:
        if not ctx.start_page.ensure():
            return False
        bounds = ctx.start_page.find_ad_entry()
        if bounds is None:
            return False

        log.info("点击「%s」的「%s」@ %s",
                 config.AD_TASK_TITLE, config.AD_CLAIM_TEXT, bounds)
        ctx.device.click_bounds(bounds)
        if ctx.ad_page.wait_visible():
            log.info("已进入广告页，开始等待领取")
            return True
        if ctx.ad_page.is_live_form():
            log.info("已进入直播形式广告，开始等待领取")
            return True
        return False

    def _leave_ad(self, ctx) -> bool:
        """退出广告页：按返回 + 关闭弹窗（如果有），回到任务中心。

        在任务中心**不要**再按返回键（可能退出应用），但仍然要检查
        是否有弹框（例如广告加载失败提示 / 「再看1个」），有就点 X。
        返回键也退不出去时（直播形式广告常见），强制退出应用重进兜底。
        """
        if ctx.ad_page.is_visible():
            log.info("  返回并关闭弹窗 ...")
            ctx.device.press_back()
            time.sleep(1.5)
            if ctx.ad_page.close_popup(self.popup_timeout):
                log.info("  已点 X 关闭弹窗")
            elif ctx.ad_page.is_visible():
                log.info("  未检测到弹窗，再按一次返回")
                ctx.device.press_back()
                time.sleep(1.5)
                ctx.ad_page.close_popup(3.0)
            if self._back_on_task_center(ctx):
                return True
            return self._restart_recover(ctx)

        # 不在广告页：可能已自行退出，或弹了提示框
        if ctx.ad_page.close_popup(2.0):
            log.info("  已关闭弹窗")
            time.sleep(0.8)
        if ctx.start_page.is_task_center():
            return True
        if self._recover_task_center(ctx):
            return True
        return self._restart_recover(ctx)

    def _recover_task_center(self, ctx) -> bool:
        """失败一轮后确保回到任务中心，再继续领取福利。"""
        if ctx.start_page.is_task_center():
            return True
        log.info("  回到任务中心 ...")
        return ctx.start_page.ensure()

    def _restart_recover(self, ctx) -> bool:
        """兜底：重启应用并回到任务中心。

        直播形式广告无法用返回键退出时使用。重启+恢复统一走
        StartPage.restart()，不在这里重复写 restart_app + ensure。
        """
        log.warning("  无法退出广告页，重启应用兜底")
        if not ctx.start_page.restart():
            log.warning("  重启后未能回到任务中心")
            return False
        return True

    def _back_on_task_center(self, ctx, press_back: bool = True) -> bool:
        def step():
            if ctx.start_page.is_task_center():
                return True
            if ctx.ad_page.is_visible():
                if ctx.ad_page.close_popup(2.0):
                    return None
                if press_back:
                    ctx.device.press_back()
                time.sleep(1.2)
                return None
            # 直播广告页 / 「再看1个」弹窗不在 is_visible() 里，也要尝试点 X
            if ctx.ad_page.close_popup(1.5):
                return None
            time.sleep(0.8)
            return None

        if timing.poll(step, config.AD_BACK_TIMEOUT, interval=0,
                       desc="回到任务中心"):
            return True
        return ctx.start_page.is_task_center()
