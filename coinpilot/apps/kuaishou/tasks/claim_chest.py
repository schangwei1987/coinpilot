# -*- coding: utf-8 -*-
"""小任务三：领取宝箱。

开始条件（任务中心）：
    右侧宝箱挂件处于可领取状态，文案形如「点击领176」且 clickable=true。
    倒计时中（如「19:55 领58」）或没有宝箱 → 开始条件不满足，直接退出。

结束条件：
    点击后出现「开宝箱奖励已到账」弹窗即领取完成 → 点右上角 X 关闭弹窗。

注意：奖励弹窗不能用返回键关闭（实测会直接退出任务中心到首页），必须点 X。
"""
import logging

from .. import spec as config
from ....tasks.base import BaseTask, task_progress

log = logging.getLogger(__name__)


class ClaimChestTask(BaseTask):
    name = "领取宝箱"

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        if not ctx.center.is_task_center():
            return False
        if ctx.nav.overlay("chest").find_claim() is not None:
            return True
        log.info("任务中心没有可领取的宝箱（倒计时中或已领完），跳过")
        return False

    def start(self, ctx) -> bool:
        chest = ctx.nav.overlay("chest")
        if not ctx.center.ensure():
            return False

        bounds = chest.find_claim()
        if bounds is None:
            log.info("没有可领取的宝箱（倒计时中或已领完）")
            return False

        text = chest.claim_text()
        log.info("点击宝箱「%s」@ %s", text or "点击领", bounds)
        ctx.device.click_bounds(bounds)

        if chest.wait_reward():
            log.info("宝箱奖励已到账")
            return True
        log.warning("点击后未出现「%s」弹窗", config.CHEST_REWARD_TITLE)
        return False

    def run(self, ctx) -> None:
        # 结束条件：完成一次宝箱领取。奖励在点击时已到账，这里只负责关闭弹窗。
        task_progress(ctx, "关闭宝箱奖励弹窗")
        if ctx.nav.overlay("chest").close_reward():
            log.info("已关闭奖励弹窗，宝箱领取完成")
        else:
            log.warning("未能关闭奖励弹窗（可能已自动消失）")

    def finish(self, ctx) -> None:
        # 确保弹窗已关闭，否则会挡住后续任务
        chest = ctx.nav.overlay("chest")
        if chest.reward_visible():
            log.info("收尾：关闭残留的宝箱奖励弹窗")
            chest.close_reward()
        super().finish(ctx)
