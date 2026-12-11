# -*- coding: utf-8 -*-
"""按编排配置循环执行任务列表。

每轮的流程：

    解析本轮参数（随机表达式重新抽样）→ 构造任务
    → TaskRunner 逐项执行（含随机任务间隔）
    → 轮次间隔 → 下一轮

轮数来自配置 ``rounds``，``0`` 表示无限循环（Ctrl+C 停止）。
每轮都重新构造任务实例，所以 ``max_videos = "random(10, 20)"`` 这类
参数每轮会重新抽取，不是整场固定。
"""
from __future__ import annotations

import logging

from . import timing
from .plan import PlanError, TaskPlan, render_params
from .runner import TaskRunner
from .tasks.registry import TASK_SPECS, build_task

log = logging.getLogger(__name__)


class PlanRunner:
    def __init__(self, ctx, plan: TaskPlan, runner_cls=None):
        self.ctx = ctx
        self.plan = plan
        self.runner_cls = runner_cls or TaskRunner

    def run(self) -> bool:
        round_no = 0
        total = self.plan.rounds

        while True:
            round_no += 1
            log.info("=" * 56)
            if total:
                log.info("编排「%s」第 %d/%d 轮", self._name(), round_no, total)
            else:
                log.info("编排「%s」第 %d 轮（无限循环，Ctrl+C 停止）",
                         self._name(), round_no)

            if not self._run_round(round_no):
                return False

            if total and round_no >= total:
                log.info("=" * 56)
                log.info("编排「%s」全部 %d 轮执行完毕", self._name(), total)
                return True

            self._pause_round()

    # ---------- 单轮 ----------
    def _run_round(self, round_no: int) -> bool:
        tasks = []
        build_failed = False

        for index, item in enumerate(self.plan.items, 1):
            spec = TASK_SPECS[item.key]
            if not item.enabled:
                log.info("  %d. [%s] %s（已禁用，跳过）",
                         index, item.key, spec.label)
                continue

            try:
                params = item.resolved_params()
                task = build_task(item.key, params)
            except Exception as e:
                log.error("  %d. [%s] %s 构造失败: %s",
                          index, item.key, spec.label, e)
                build_failed = True
                continue

            log.info("  %d. [%s] %s  参数: %s",
                     index, item.key, spec.label,
                     render_params(params) or "（无）")
            tasks.append(task)

        if not tasks:
            log.warning("第 %d 轮没有可执行任务", round_no)
            return not build_failed

        ok = self.runner_cls(
            self.ctx, tasks, between_tasks=self._pause_between_tasks).run()
        if not ok:
            log.error("第 %d 轮未能正常完成，停止后续轮次", round_no)
            return False
        return not build_failed

    # ---------- 间隔 ----------
    def _pause_between_tasks(self) -> None:
        try:
            delay = self.plan.task_pause_seconds()
        except PlanError as e:
            log.error("任务间隔解析失败（忽略本次间隔）: %s", e)
            return
        if delay > 0:
            timing.pause(delay, delay, "  %.1fs 后执行下一个任务")

    def _pause_round(self) -> None:
        try:
            delay = self.plan.round_pause_seconds()
        except PlanError as e:
            log.error("轮次间隔解析失败（忽略本次间隔）: %s", e)
            return
        if delay > 0:
            timing.pause(delay, delay, "  %.1fs 后开始下一轮")

    def _name(self) -> str:
        return self.plan.name or self.plan.source
