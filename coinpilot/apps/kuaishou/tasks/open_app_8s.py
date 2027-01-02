# -*- coding: utf-8 -*-
"""小任务：打开 xx 应用 8 秒必得金币（open-app-8s）。

入口
    任务中心「日常任务」行，标题形如 ``打开京东8秒必得金币`` /
    ``打开美团8秒必得金币`` / ``打开千问8秒必得金币``；``xx`` 是外部 APP
    名称，完成后任务行会刷新成另一个 APP，也可能同时存在多行。点击行右侧
    按钮或标题跳转到对应外部 APP。

流程
    1. 在任务中心回顶后逐屏下滑，找到第一条未完成的「打开xx8秒必得金币」
       任务行；
    2. 点击后等待离开快手（外部 APP 进入前台）；
    3. 在外部 APP 停留 ``stay_seconds_min``~``stay_seconds_max`` 秒
       （默认 9~10 秒，凑足 8 秒任务时长）；
    4. 统一走 ``tasks.base.bring_app_back`` 拉起快手并回到任务中心；
    5. 完成后任务行刷新（xx 变成别的 APP，位置也可能变化），回到任务中心
       后重新从顶部逐屏查找下一条待执行行；找不到待执行行即结束；
    6. ``max_rounds`` > 0 时达到轮次上限按 ``limit.rounds`` 结束。

结果语义
    - 全部待执行行处理完（再次查找没有待执行行）→ ``TaskResult.done``；
    - 只找到已完成行 → ``TaskResult.done(code="done.already_done")``；
    - 未找到任何匹配行 → ``TaskUnavailableError("未找到任务入口")``；
    - 点击后未跳转到外部 APP / 拉回快手失败 → ``TaskResult.blocked``；
    - 达到 ``max_rounds`` 上限且仍有待执行行 → ``TaskResult.limited(code="limit.rounds")``。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .base import bring_app_back, search_task_entry
from .... import timing
from ....tasks.base import (BaseTask, TaskResult, TaskUnavailableError,
                            task_progress)

log = logging.getLogger(__name__)

TASK_KEY = "open-app-8s"


class OpenApp8sTask(BaseTask):
    name = config.OPEN_APP_TASK_TITLE

    def __init__(self,
                 max_rounds: int = config.OPEN_APP_MAX_ROUNDS,
                 entry_scrolls: int = config.OPEN_APP_ENTRY_SCROLLS,
                 launch_timeout: float = config.OPEN_APP_LAUNCH_TIMEOUT,
                 stay_seconds_min: float = config.OPEN_APP_STAY_SECONDS_MIN,
                 stay_seconds_max: float = config.OPEN_APP_STAY_SECONDS_MAX,
                 round_settle: float = config.OPEN_APP_ROUND_SETTLE):
        """
        max_rounds: 最多执行轮数；0 = 直到找不到待执行行
        entry_scrolls: 任务中心查找入口最多下滑屏数
        launch_timeout: 点击后等待跳转外部 APP 的秒数
        stay_seconds_min: 外部 APP 最短停留秒数
        stay_seconds_max: 外部 APP 最长停留秒数
        round_settle: 拉回任务中心后到下一轮查找前的等待秒数
        """
        if max_rounds < 0:
            raise ValueError("max_rounds 不能为负数")
        if entry_scrolls < 0:
            raise ValueError("entry_scrolls 不能为负数")
        if launch_timeout <= 0:
            raise ValueError("launch_timeout 必须大于 0")
        if stay_seconds_min < 0:
            raise ValueError("stay_seconds_min 不能为负数")
        if stay_seconds_max < 0:
            raise ValueError("stay_seconds_max 不能为负数")
        if stay_seconds_min > stay_seconds_max:
            raise ValueError("stay_seconds_min 不能大于 stay_seconds_max")
        if round_settle < 0:
            raise ValueError("round_settle 不能为负数")
        self.max_rounds = max_rounds
        self.entry_scrolls = entry_scrolls
        self.launch_timeout = launch_timeout
        self.stay_seconds_min = stay_seconds_min
        self.stay_seconds_max = stay_seconds_max
        self.round_settle = round_settle

    # ---------- 行状态 ----------
    @staticmethod
    def _row_done(entry) -> bool:
        button = (entry.button_text or "").strip()
        description = (entry.description or "").strip()
        if button in config.OPEN_APP_DONE_BUTTONS or button.startswith("已完成"):
            return True
        return any(hint in description for hint in config.OPEN_APP_DONE_HINTS)

    @staticmethod
    def _row_evidence(entry) -> dict:
        return {"title": entry.title, "description": entry.description,
                "button": entry.button_text}

    @staticmethod
    def _app_current(ctx):
        try:
            pkg, activity = ctx.device.app_current()
            return pkg or "", activity or ""
        except Exception:
            return "", ""

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool:
        return ctx.center is not None and ctx.center.is_task_center()

    def is_done(self, ctx) -> bool | None:
        # 多行/会刷新的任务行，是否全部完成必须滚动整页后才能判断
        return None

    def start(self, ctx) -> bool | TaskResult:
        if not ctx.center.ensure():
            log.warning("未能进入任务中心，打开应用8秒任务暂不执行")
            return False
        row, seen = self._scan_rows(ctx)
        if row is None:
            if seen:
                log.info("「%s」任务行均已完成（%s），跳过",
                         self.name, seen[0].title)
                return TaskResult.done(
                    "今日已完成", code="done.already_done",
                    **self._row_evidence(seen[0]))
            log.warning("未找到任务入口「%s」", self.name)
            raise TaskUnavailableError("未找到任务入口", {"task": self.name})
        ctx.task_entry = row
        if not self._open_external_app(ctx, row):
            log.warning("点击「%s」后未跳转到外部 APP", row.title)
            return False
        return True

    def run(self, ctx) -> TaskResult:
        rounds = 0
        opened = []
        last_package = ""
        while True:
            task_progress(ctx, "打开应用8秒")
            if self.max_rounds and rounds >= self.max_rounds:
                return self._finish_at_cap(ctx, rounds, opened)
            if rounds > 0:
                row, _ = self._scan_rows(ctx)
                if row is None:
                    log.info("未找到待执行的「%s」任务行，任务完成", self.name)
                    return TaskResult.done(
                        "任务行已全部完成或入口消失", code="done.completed",
                        rounds=rounds, opened=list(opened),
                        package=last_package)
                ctx.task_entry = row
                if not self._open_external_app(ctx, row):
                    return TaskResult.blocked(
                        "点击后未跳转到外部应用", rounds=rounds,
                        opened=list(opened), package=last_package,
                        **self._row_evidence(row))
            entry = ctx.task_entry
            title = entry.title if entry is not None else ""
            rounds += 1
            opened.append(title)
            log.info("========== 打开应用8秒 第 %d 轮：%s ==========",
                     rounds, title or "?")
            last_package = self._stay_in_external_app(ctx, entry)
            log.info("停留结束，拉回快手任务中心")
            if not bring_app_back(ctx):
                log.warning("拉回快手失败")
                return TaskResult.blocked(
                    "拉回快手失败", rounds=rounds, opened=list(opened),
                    package=last_package,
                    **(self._row_evidence(entry) if entry is not None else {}))
            if self.round_settle > 0:
                time.sleep(self.round_settle)

    def _finish_at_cap(self, ctx, rounds, opened) -> TaskResult:
        row, _ = self._scan_rows(ctx)
        if row is None:
            log.info("达到轮次上限 %d，未找到待执行任务行，按完成结束",
                     self.max_rounds)
            return TaskResult.done(
                "任务行已全部完成或入口消失", code="done.completed",
                rounds=rounds, opened=list(opened))
        log.info("达到轮次上限 %d，仍有待执行任务行（%s）",
                 self.max_rounds, row.title)
        return TaskResult.limited(
            "达到轮次上限", code="limit.rounds", rounds=rounds,
            opened=list(opened), **self._row_evidence(row))

    # ---------- 入口查找 ----------
    def _scan_rows(self, ctx):
        """从任务中心顶部逐屏查找第一条待执行行。

        返回 ``(row, seen)``：``row`` 为待执行行（没有则 None）；``seen`` 为
        本次扫描命中标题规则的所有行（用于区分「全部已完成」与「没有入口」）。
        """
        seen = []

        def finder(screen):
            rows = ctx.center.find_task_rows(TASK_KEY, screen=screen)
            if not rows:
                return None
            for row in rows:
                if row not in seen:
                    seen.append(row)
                if self._row_done(row):
                    continue
                return self._settle_row(ctx, row, screen)
            return None

        row = search_task_entry(ctx, finder, scrolls=self.entry_scrolls,
                                label=self.name)
        return row, seen

    def _settle_row(self, ctx, row, screen):
        """找到行后把标题滚到屏幕中部，避免行被底栏遮挡导致点击失效。"""
        settle = getattr(ctx.center, "settle_title_screen", None)
        if not callable(settle):
            return row
        try:
            settled = settle(row.title, screen)
            if settled is None or settled is screen:
                return row
            rows = ctx.center.find_task_rows(TASK_KEY, screen=settled)
        except Exception as e:
            log.debug("任务行标题居中失败（忽略）: %s", e)
            return row
        for candidate in rows:
            if candidate.title == row.title and not self._row_done(candidate):
                return candidate
        return row

    # ---------- 打开外部 APP 与停留 ----------
    def _open_external_app(self, ctx, row) -> bool:
        targets = []
        if row.button_bounds:
            targets.append(("按钮", row.button_text or "", row.button_bounds))
        title_target = row.title_click_bounds or row.title_bounds
        if title_target and all(bounds != title_target
                                for _, _, bounds in targets):
            targets.append(("标题", row.title, title_target))
        for kind, label, bounds in targets:
            log.info("▶ 点击「%s」%s「%s」@ %s",
                     row.title, kind, label, bounds)
            ctx.device.click_bounds(bounds)
            if self._wait_left_app(ctx):
                pkg, activity = self._app_current(ctx)
                log.info("已跳转到外部 APP：%s/%s（%s）",
                         pkg, activity, row.title)
                return True
            log.info("点击%s未跳转到外部 APP，尝试下一个点击目标", kind)
        return False

    def _wait_left_app(self, ctx) -> bool:
        def left():
            pkg, _ = self._app_current(ctx)
            return bool(pkg) and pkg != config.APP_PACKAGE

        return timing.wait_until(left, self.launch_timeout, interval=0.5,
                                 desc="等待跳转外部 APP")

    def _stay_in_external_app(self, ctx, entry) -> str:
        pkg, activity = self._app_current(ctx)
        title = entry.title if entry is not None else ""
        log.info("已进入外部 APP（%s/%s），停留 %.1f~%.1f 秒凑足 8 秒任务时长"
                 "（%s）", pkg, activity, self.stay_seconds_min,
                 self.stay_seconds_max, title)
        task_progress(ctx, "外部应用停留")
        timing.pause(self.stay_seconds_min, self.stay_seconds_max,
                     log_msg="  停留 %.1f 秒后拉回快手")
        return pkg

    def finish(self, ctx) -> None:
        log.info("收尾：回到任务中心")
        super().finish(ctx)
