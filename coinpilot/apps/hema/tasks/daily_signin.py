# -*- coding: utf-8 -*-
"""河马剧场「今日签到」：福利中心 → 日常任务 → 去签到 → 立即签到。

入口
    看剧页点击右上角金币控件进入福利中心（``WelfareActivity``），
    「日常任务」第一行是「今日签到 N」+「去签到」。

流程
    1. 找到「今日签到」行右侧的「去签到」并点击；
    2. 等待「连续签到得金币」浮层，点击「立即签到 +N金币」；
    3. 浮层变成「明日签到可领」即视为成功，点右上角 X 关闭。

结束条件
    签到成功后「今日签到」整行会消失，因此：
    - 没有「去签到」按钮 → 今日已签到，正常结束（不记异常）；
    - 找不到「日常任务」列表 → 页面未渲染/离开，正常结束并记录日志。

不点「看小视频最高再领」、不领其它奖励、不进入外部应用。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from ..modules import welfare
from ..modules.ids import ModuleId
from ....tasks.base import BaseTask, task_progress

log = logging.getLogger(__name__)


class DailySignInTask(BaseTask):
    """福利中心「日常任务 · 今日签到」。"""

    name = "今日签到"

    def __init__(self,
                 enter_timeout: float = config.SIGNIN_ENTER_TIMEOUT,
                 modal_timeout: float = config.SIGNIN_MODAL_TIMEOUT,
                 confirm_timeout: float = config.SIGNIN_CONFIRM_TIMEOUT,
                 close_timeout: float = config.SIGNIN_CLOSE_TIMEOUT,
                 max_attempts: int = config.SIGNIN_MAX_ATTEMPTS,
                 max_scrolls: int = config.SIGNIN_MAX_SCROLLS,
                 scroll_interval: float = config.SIGNIN_SCROLL_WAIT):
        if enter_timeout < 0 or modal_timeout < 0 or confirm_timeout < 0:
            raise ValueError("签到超时参数不能为负数")
        if close_timeout < 0 or scroll_interval < 0:
            raise ValueError("close_timeout / scroll_interval 不能为负数")
        if max_attempts < 1:
            raise ValueError("max_attempts 必须 >= 1")
        if max_scrolls < 0:
            raise ValueError("max_scrolls 不能为负数")

        self.enter_timeout = enter_timeout
        self.modal_timeout = modal_timeout
        self.confirm_timeout = confirm_timeout
        self.close_timeout = close_timeout
        self.max_attempts = max_attempts
        self.max_scrolls = max_scrolls
        self.scroll_interval = scroll_interval

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        """在河马剧场里就可尝试；签到状态由 run 进入福利中心后判断。"""
        screen = ctx.nav.snapshot()
        if screen.pkg != config.APP_PACKAGE:
            return False
        if welfare.in_welfare_screen(screen):
            return True
        return (ctx.nav.identify_screen(screen).module
                is ModuleId.DRAMA)

    def is_done(self, ctx) -> bool | None:
        """只读探测：只在当前屏能确认「今日签到」行状态时给结论。

        - 看到「去签到」→ False；
        - 看到「今日签到」行但按钮已不是「去签到」→ True；
        - 只看到「日常任务」标题、没有该行 → None（交给 run 严格扫描全列表）。
        """
        screen = ctx.nav.snapshot()
        if not welfare.in_welfare_center_screen(screen):
            return None
        locator = welfare.WelfareTaskLocator(
            ctx.device, snapshot=lambda: screen, use_ocr=False)
        state, _ = welfare.signin_state_with_locator(locator, screen)
        if state == "pending":
            return False
        if state == "done":
            return True
        return None

    def start(self, ctx) -> bool:
        view = self._view(ctx)
        if view.is_visible():
            return True
        if not ctx.nav.ensure(ModuleId.DRAMA, timeout=self.enter_timeout,
                              restarts=0):
            log.warning("未能回到看剧页，无法进入福利中心签到")
            return False
        if not view.enter(timeout=self.enter_timeout):
            log.warning("进入福利中心失败，无法执行今日签到")
            return False
        log.info("已进入福利中心")
        return True

    def run(self, ctx) -> None:
        view = self._view(ctx)
        if not view.is_visible() and not self.start(ctx):
            return

        for attempt in range(1, self.max_attempts + 1):
            task_progress(ctx, "今日签到")
            if not view.is_visible():
                log.warning("签到过程中离开福利中心，尝试重新进入")
                if not self.start(ctx):
                    return

            button = self._locate_entry(ctx, view)
            if button is None:
                log.info("福利中心没有「%s」入口，今日已签到或任务不可用",
                         config.SIGNIN_ENTRY_TEXT)
                return

            log.info("点击「%s」的「%s」@ %s", config.SIGNIN_ROW_TEXT,
                     config.SIGNIN_ENTRY_TEXT, button.bounds)
            ctx.device.click_bounds(button.bounds)

            confirm = view.wait_signin_modal(self.modal_timeout)
            if confirm is None:
                screen = view.snapshot()
                if (config.SIGNIN_DONE_TEXT in (screen.xml or "")
                        and welfare.find_signin_confirm(screen) is None):
                    # 浮层已显示「明日签到可领」：今天已经签过。
                    log.info("签到浮层显示今日已签到")
                    view.close_modal(self.close_timeout)
                    return
                if welfare.signin_modal_open(screen):
                    log.warning("签到浮层状态异常（未找到「%s」），关闭后重试",
                                config.SIGNIN_CONFIRM_TEXT)
                    view.close_modal(self.close_timeout)
                    continue
                log.warning("点击「%s」后未出现签到浮层（第 %d/%d 次）",
                            config.SIGNIN_ENTRY_TEXT, attempt,
                            self.max_attempts)
                time.sleep(1.0)
                continue

            log.info("点击「%s」@ %s", confirm.text.strip(), confirm.bounds)
            ctx.device.click_bounds(confirm.bounds)

            if view.wait_signin_done(self.confirm_timeout):
                log.info("今日签到成功")
                view.close_modal(self.close_timeout)
                return
            log.warning("点击「%s」后未确认签到成功（第 %d/%d 次）",
                        config.SIGNIN_CONFIRM_TEXT, attempt, self.max_attempts)
            view.close_modal(self.close_timeout)
            time.sleep(1.0)

        log.warning("今日签到尝试 %d 次仍未完成", self.max_attempts)

    def finish(self, ctx) -> None:
        """收尾前先关掉签到浮层，再由基类导航回看剧页。"""
        try:
            self._view(ctx).close_modal(self.close_timeout)
        except Exception:
            log.debug("收尾关闭签到浮层失败（忽略）", exc_info=True)
        super().finish(ctx)

    # ---------- 定位 ----------
    def _locate_entry(self, ctx, view):
        """严格定位「去签到」入口：当前屏没有时，从顶部扫描到列表底部。

        步骤：
        1. 轮询等待 H5 文本进入无障碍树（超时可走 OCR）；
        2. 当前屏若直接看到「今日签到」行，按行状态返回 pending/done；
        3. 否则用 ``WelfareTaskLocator.scan_query`` 逐屏小步下滑，
           H5 节点缺失时用 OCR 兜底，并用截图对比/「活动规则」确认到底；
        4. 只有真正到达列表底部仍未发现「今日签到」行，才判定今日已完成
           （日志会记录扫描屏数、可读/不可读屏数）。
        """
        locator = welfare.WelfareTaskLocator(ctx.device, view=view)
        screen = view.snapshot()
        if welfare.in_welfare_center_screen(screen):
            screen = locator.wait_ready(
                timeout=config.WELFARE_CONTENT_WAIT,
                poll=config.WELFARE_CONTENT_POLL,
                screen=screen)
        if not welfare.in_welfare_center_screen(screen):
            log.warning("已离开福利中心，停止定位签到入口")
            return None
        state, node = welfare.signin_state_with_locator(locator, screen)
        if state == "pending":
            return node
        if state == "done":
            log.info("当前屏「%s」行按钮已不是「%s」，今日已签到",
                     config.SIGNIN_ROW_TEXT, config.SIGNIN_ENTRY_TEXT)
            return None

        report = locator.scan_query(
            welfare.SIGNIN_ROW_QUERY,
            max_swipes=self.max_scrolls,
            settle=self.scroll_interval if self.scroll_interval > 0
            else config.WELFARE_SCAN_SETTLE,
            allow_ocr=True,
            ensure_top=True)
        if report.row is not None:
            row = report.row
            if row.button_text.strip() == config.SIGNIN_ENTRY_TEXT:
                return row
            log.info("列表中找到「%s」行，但按钮是「%s」，今日已签到",
                     row.title, row.button_text)
            return None
        if report.reached_bottom:
            log.info("已遍历福利中心任务列表到底部：共扫描 %d 屏"
                     "（可读 %d 屏，不可读 %d 屏），未发现「%s」入口",
                     report.pages, report.readable_pages,
                     report.unreadable_pages, config.SIGNIN_ENTRY_TEXT)
            if report.unreadable_pages:
                log.warning("其中 %d 屏 H5 节点缺失且未启用 OCR，"
                            "未能逐行核对文字", report.unreadable_pages)
            return None
        log.warning("福利中心任务列表未扫描到底部（已扫描 %d 屏，上限 %d），"
                    "无法确认「%s」入口",
                    report.pages, self.max_scrolls, config.SIGNIN_ENTRY_TEXT)
        return None

    @staticmethod
    def _view(ctx):
        view = ctx.nav.view(ModuleId.WELFARE)
        if view is None:
            raise RuntimeError("河马剧场缺少福利中心页面门面")
        return view
