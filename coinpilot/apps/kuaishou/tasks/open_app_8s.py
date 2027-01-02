# -*- coding: utf-8 -*-
"""小任务：打开 xx 应用 8 秒必得金币（open-app-8s）。

入口
    任务中心「日常任务」行，标题形如 ``打开京东8秒必得金币`` /
    ``打开美团8秒必得金币`` / ``打开千问8秒必得金币``；``xx`` 是外部 APP
    名称，完成后任务行会刷新成另一个 APP，也可能同时存在多行。点击行右侧
    按钮（失败再点标题）跳转到对应外部 APP。

行状态（标题规则见 ``spec.OPEN_APP_TASK_TITLE_RULE``，按钮只做状态/动作）
    - ``pending``：按钮为 ``OPEN_APP_PENDING_BUTTONS``（去打开 / 去完成 / …）；
    - ``done``：按钮为 ``OPEN_APP_DONE_BUTTONS``（已完成 / 明日再来 / …）
      或描述命中 ``OPEN_APP_DONE_HINTS``（已完成 / 已领取 / 明日再来）；
    - ``unsupported``：行完整（标题 + 配对按钮）但按钮不在任何白名单 →
      终态 ``TaskFailedError``，不点击；
    - ``unknown``：行不完整（按钮未配对）或过渡态 → 重抓快照有限次，仍不明确
      按瞬态处理（``start`` 返回 False / ``run`` 返回 blocked），不能当作已完成。

流程
    1. 在任务中心回顶后逐屏下滑，找到第一条 ``pending`` 的「打开xx8秒必得
       金币」任务行；
    2. 点击后等待离开快手（外部 APP 进入前台）；
    3. 在外部 APP 停留 ``stay_seconds_min``~``stay_seconds_max`` 秒
       （默认 9~10 秒，凑足 8 秒任务时长）；
    4. 统一走 ``tasks.base.bring_app_back`` 拉起快手并回到任务中心；
    5. 完成后任务行刷新（xx 变成别的 APP，位置也可能变化），回到任务中心
       后重新从顶部逐屏查找下一条待执行行；找不到待执行行即结束；
    6. ``max_rounds`` > 0 时达到轮次上限按 ``limit.cap`` 结束。

结果语义
    - 待执行行全部处理完（再次查找没有待执行行）→ ``done.completed``；
    - 只找到已完成行（``start`` 阶段）→ ``done.already_done``；
    - 未找到任何匹配行 → ``TaskUnavailableError``（``unavailable.entry_missing``）；
    - 行完整但按钮未定义 → ``TaskFailedError``（``failed.unsupported``），不点击；
    - 点击后未跳转到外部 APP / 拉回快手失败 → 瞬态 ``blocked``（恢复耗尽 → F）；
    - 行不完整/过渡态无法确认 → 瞬态 ``blocked``；
    - 达到 ``max_rounds`` 上限且仍有待执行行 → ``limited(code="limit.cap")``。
"""
from __future__ import annotations

import logging
import time

from .. import spec as config
from .base import bring_app_back, search_task_entry
from .... import timing
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                            TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)

TASK_KEY = "open-app-8s"

STATE_PENDING = "pending"
STATE_DONE = "done"
STATE_UNSUPPORTED = "unsupported"
STATE_UNKNOWN = "unknown"


class OpenApp8sTask(BaseTask):
    name = config.OPEN_APP_TASK_TITLE

    def __init__(self,
                 max_rounds: int = config.OPEN_APP_MAX_ROUNDS,
                 entry_scrolls: int = config.OPEN_APP_ENTRY_SCROLLS,
                 launch_timeout: float = config.OPEN_APP_LAUNCH_TIMEOUT,
                 stay_seconds_min: float = config.OPEN_APP_STAY_SECONDS_MIN,
                 stay_seconds_max: float = config.OPEN_APP_STAY_SECONDS_MAX,
                 round_settle: float = config.OPEN_APP_ROUND_SETTLE,
                 state_retries: int = config.OPEN_APP_STATE_RETRIES,
                 poll_interval: float = config.OPEN_APP_POLL_INTERVAL):
        """
        max_rounds: 最多执行轮数；0 = 直到找不到待执行行
        entry_scrolls: 任务中心查找入口最多下滑屏数
        launch_timeout: 点击后等待跳转外部 APP 的秒数
        stay_seconds_min: 外部 APP 最短停留秒数
        stay_seconds_max: 外部 APP 最长停留秒数
        round_settle: 拉回任务中心后到下一轮查找前的等待秒数
        state_retries: 行不完整/过渡态时重抓快照的次数
        poll_interval: 重抓快照前的等待间隔（秒）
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
        if state_retries < 0:
            raise ValueError("state_retries 不能为负数")
        if poll_interval < 0:
            raise ValueError("poll_interval 不能为负数")
        self.max_rounds = max_rounds
        self.entry_scrolls = entry_scrolls
        self.launch_timeout = launch_timeout
        self.stay_seconds_min = stay_seconds_min
        self.stay_seconds_max = stay_seconds_max
        self.round_settle = round_settle
        self.state_retries = state_retries
        self.poll_interval = poll_interval
        self._done_rows = []
        self._unsupported_row = None
        self._unknown_row = None

    # ---------- 行状态 ----------
    @classmethod
    def _row_state(cls, entry) -> str:
        """返回 ``pending`` / ``done`` / ``unsupported`` / ``unknown``。"""
        button = (entry.button_text or "").strip()
        description = (entry.description or "").strip()
        if (button in config.OPEN_APP_DONE_BUTTONS
                or any(hint in description
                       for hint in config.OPEN_APP_DONE_HINTS)):
            return STATE_DONE
        if not button or entry.button_bounds is None:
            return STATE_UNKNOWN
        if button in config.OPEN_APP_PENDING_BUTTONS:
            return STATE_PENDING
        return STATE_UNSUPPORTED

    @staticmethod
    def _evidence(entry, state: str) -> dict:
        return {"title": entry.title, "description": entry.description,
                "button": entry.button_text, "state": state}

    @staticmethod
    def _unsupported_reason(entry) -> str:
        return (f"打开应用8秒动作未定义：按钮={entry.button_text!r}"
                f"（标题={entry.title!r}）")

    @classmethod
    def _raise_unsupported(cls, entry, where: str):
        log.error("%s：%s（描述=%r）", where, cls._unsupported_reason(entry),
                  entry.description)
        raise TaskFailedError(
            cls._unsupported_reason(entry),
            evidence=cls._evidence(entry, STATE_UNSUPPORTED),
            code="failed.unsupported",
        )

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
        row = self._find_pending_row(ctx)
        if row is None:
            if self._unsupported_row is not None:
                self._raise_unsupported(self._unsupported_row,
                                        "查找打开应用8秒入口")
            if self._unknown_row is not None:
                log.warning("「%s」行状态无法确认（标题=%r 按钮=%r），"
                            "不判定为已完成", self.name,
                            self._unknown_row.title,
                            self._unknown_row.button_text)
                return False
            if self._done_rows:
                first = self._done_rows[0]
                log.info("「%s」任务行均已完成（%s），跳过",
                         self.name, first.title)
                return TaskResult.done(
                    "今日已完成", code="done.already_done",
                    **self._evidence(first, STATE_DONE))
            log.warning("未找到任务入口「%s」", self.name)
            raise TaskUnavailableError(
                "未找到任务入口",
                {"task": self.name, "task_key": TASK_KEY},
                code="unavailable.entry_missing",
            )
        ctx.task_entry = row
        log.info("找到待执行任务行「%s」（按钮=%r 描述=%r）",
                 row.title, row.button_text, row.description)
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
                return self._finish_at_cap(ctx, rounds, opened, last_package,
                                           ctx.task_entry)
            if rounds > 0:
                row = self._find_pending_row(ctx)
                if row is None:
                    return self._finish_after_scan(
                        ctx, rounds, opened, last_package, ctx.task_entry)
                ctx.task_entry = row
                if not self._open_external_app(ctx, row):
                    return TaskResult.blocked(
                        "点击后未跳转到外部应用", rounds=rounds,
                        opened=list(opened), package=last_package,
                        **self._evidence(row, STATE_PENDING))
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
                    **(self._evidence(entry, STATE_PENDING)
                       if entry is not None else {}))
            if self.round_settle > 0:
                time.sleep(self.round_settle)

    def _finish_after_scan(self, ctx, rounds, opened, last_package,
                           last_entry=None) -> TaskResult:
        """再次扫描没有待执行行：按扫描结果给出 D / F / blocked。"""
        if self._unsupported_row is not None:
            row = self._unsupported_row
            log.error("查找打开应用8秒入口：%s（描述=%r）",
                      self._unsupported_reason(row), row.description)
            return TaskResult.failed(
                self._unsupported_reason(row), code="failed.unsupported",
                rounds=rounds, opened=list(opened), package=last_package,
                **self._evidence(row, STATE_UNSUPPORTED))
        if self._unknown_row is not None:
            row = self._unknown_row
            log.warning("「%s」行状态无法确认（标题=%r 按钮=%r），不判定为完成",
                        self.name, row.title, row.button_text)
            return TaskResult.blocked(
                "任务行状态无法确认", rounds=rounds, opened=list(opened),
                package=last_package,
                **self._evidence(row, STATE_UNKNOWN))
        if self._done_rows:
            row = self._done_rows[0]
            log.info("待执行的「%s」任务行已全部完成（%s），任务完成",
                     self.name, row.title)
            return TaskResult.done(
                "任务行已全部完成", code="done.completed",
                rounds=rounds, opened=list(opened), package=last_package,
                **self._evidence(row, STATE_DONE))
        log.info("未找到待执行的「%s」任务行，任务完成", self.name)
        evidence = ({"title": last_entry.title,
                     "description": last_entry.description,
                     "button": last_entry.button_text,
                     "state": "entry_gone"}
                    if last_entry is not None else {})
        return TaskResult.done(
            "任务行已全部完成或入口消失", code="done.completed",
            rounds=rounds, opened=list(opened), package=last_package,
            **evidence)

    def _finish_at_cap(self, ctx, rounds, opened, last_package,
                       last_entry=None) -> TaskResult:
        row = self._find_pending_row(ctx)
        if self._unsupported_row is not None:
            unsupported = self._unsupported_row
            log.error("查找打开应用8秒入口：%s（描述=%r）",
                      self._unsupported_reason(unsupported),
                      unsupported.description)
            return TaskResult.failed(
                self._unsupported_reason(unsupported),
                code="failed.unsupported", rounds=rounds,
                opened=list(opened), package=last_package,
                **self._evidence(unsupported, STATE_UNSUPPORTED))
        if row is None and self._unknown_row is not None:
            unknown = self._unknown_row
            log.info("达到轮次上限 %d，仍有状态未确认的任务行（%s）",
                     self.max_rounds, unknown.title)
            return TaskResult.limited(
                "达到轮次上限", code="limit.cap", rounds=rounds,
                opened=list(opened), package=last_package,
                **self._evidence(unknown, STATE_UNKNOWN))
        if row is None:
            done = self._done_rows[0] if self._done_rows else None
            log.info("达到轮次上限 %d，未找到待执行任务行，按完成结束",
                     self.max_rounds)
            if done is not None:
                extra = self._evidence(done, STATE_DONE)
            elif last_entry is not None:
                extra = {"title": last_entry.title,
                         "description": last_entry.description,
                         "button": last_entry.button_text,
                         "state": "entry_gone"}
            else:
                extra = {}
            return TaskResult.done(
                "任务行已全部完成或入口消失", code="done.completed",
                rounds=rounds, opened=list(opened), package=last_package,
                **extra)
        log.info("达到轮次上限 %d，仍有待执行任务行（%s）",
                 self.max_rounds, row.title)
        return TaskResult.limited(
            "达到轮次上限", code="limit.cap", rounds=rounds,
            opened=list(opened), package=last_package,
            **self._evidence(row, STATE_PENDING))

    # ---------- 入口查找 ----------
    def _classify(self, ctx, screen, rows):
        """对当前屏候选行分类；存在不完整行时重抓快照有限次。"""
        states = [(row, self._row_state(row)) for row in rows]
        for attempt in range(1, max(0, int(self.state_retries)) + 1):
            if not any(state == STATE_UNKNOWN for _, state in states):
                break
            log.debug("打开应用8秒行状态未识别，等待后重抓（%d/%d）",
                      attempt, self.state_retries)
            if self.poll_interval > 0:
                time.sleep(self.poll_interval)
            try:
                screen = ctx.nav.snapshot() if ctx.nav is not None else screen
                refreshed = ctx.center.find_task_rows(
                    TASK_KEY, screen=screen)
            except Exception as e:
                log.debug("重抓任务行失败（忽略）: %s", e)
                break
            if not refreshed:
                break
            rows = refreshed
            states = [(row, self._row_state(row)) for row in rows]
        return screen, states

    def _find_pending_row(self, ctx):
        """从任务中心顶部逐屏查找第一条待执行行。

        扫描期间记录所有命中的已完成 / 未定义按钮 / 状态未确认行，供
        ``start`` / ``run`` 区分「全部已完成」「动作未定义」「无入口」。
        """
        self._done_rows = []
        self._unsupported_row = None
        self._unknown_row = None

        def finder(screen):
            rows = ctx.center.find_task_rows(TASK_KEY, screen=screen)
            if not rows:
                return None
            screen, states = self._classify(ctx, screen, rows)
            pending = None
            for row, state in states:
                if state == STATE_PENDING:
                    if pending is None:
                        pending = row
                elif state == STATE_UNSUPPORTED:
                    if self._unsupported_row is None:
                        self._unsupported_row = row
                elif state == STATE_DONE:
                    if row not in self._done_rows:
                        self._done_rows.append(row)
                elif state == STATE_UNKNOWN:
                    if self._unknown_row is None:
                        self._unknown_row = row
            if pending is None:
                return None
            return self._settle_row(ctx, pending, screen)

        return search_task_entry(ctx, finder, scrolls=self.entry_scrolls,
                                 label=self.name)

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
            if (candidate.title == row.title
                    and self._row_state(candidate) == STATE_PENDING):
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
