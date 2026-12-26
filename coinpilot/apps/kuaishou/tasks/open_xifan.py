# -*- coding: utf-8 -*-
"""小任务：打开喜番看剧1分钟。

入口
    任务中心「日常任务」行 ``打开喜番看剧1分钟``（描述 ``看1分钟立领888金币``，
    右侧按钮 ``去看剧``）。点击按钮跳转到外部 APP 喜番短剧
    （``com.kwai.theater``）。完成后任务行会改名为 ``看喜番短剧赚金币``
    （描述 ``继续看短剧赚更多``），按钮变为 ``已完成``。

外部 APP 倒计时
    跳转后外部 APP 左侧出现倒计时控件 ``reward_count_info``，文案形如
    ``再看 00 : 59``。读到倒计时后等待归零，归零即拉回快手；如果一直读不到
    倒计时，兜底等待 ``fallback_seconds``（默认 90 秒）后拉回快手。

拉回与校验
    拉回统一走 ``tasks.base.bring_app_back``（拉起快手并回到任务中心），
    随后在任务中心确认任务行变为已完成。任务行完成态由标题规则匹配
    （兼容 ``打开喜番看剧N分钟`` 与完成后的 ``看喜番短剧…``）。

结果语义
    - 正常完成 → ``TaskResult.done``（证据含 countdown / fallback / package）；
    - 入口缺失或今日已完成 → ``TaskUnavailableError``；
    - 行完整但按钮未定义 → ``TaskFailedError``；
    - 点击未跳转 → ``start()`` 返回 ``False``（瞬态 BLOCKED）；
    - 拉回失败或返回后未确认完成 → ``TaskResult.blocked``。
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata

from .. import spec as config
from .base import bring_app_back, require_task_entry
from .... import timing
from ....screen import Screen
from ....tasks.base import (BaseTask, TaskFailedError, TaskResult,
                           TaskUnavailableError, task_progress)

log = logging.getLogger(__name__)

STATE_PENDING = "pending"
STATE_DONE = "done"
STATE_UNSUPPORTED = "unsupported"


def find_countdown_node(screen):
    """外部 APP 倒计时控件节点；没有返回 None。"""
    if screen is None:
        return None
    for node in screen.nodes:
        rid = node.rid or ""
        if (rid == config.XIFAN_COUNTDOWN_RID
                or rid.endswith(":id/reward_count_info")):
            return node
    return None


def parse_countdown_text(text: str):
    """解析 ``再看 00 : 59`` 为剩余秒数；格式不对返回 None。"""
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = re.sub(r"\s+", "", normalized)
    match = re.search(config.XIFAN_COUNTDOWN_RE, normalized)
    if not match:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


def parse_countdown_state(screen):
    """解析外部 APP 倒计时状态。

    返回 ``("countdown", 剩余秒数)`` / ``("done", None)`` /
    ``("missing", None)``。
    """
    node = find_countdown_node(screen)
    if node is None:
        return "missing", None
    text = (node.text or node.desc or "").strip()
    if any(hint in text for hint in config.XIFAN_COUNTDOWN_DONE_HINTS):
        return "done", None
    seconds = parse_countdown_text(text)
    if seconds is not None:
        return "countdown", seconds
    return "missing", None


class OpenXifanTask(BaseTask):
    name = "打开喜番看剧1分钟"

    def __init__(self, entry_scrolls: int = None,
                 launch_timeout: float = None,
                 fallback_seconds: float = None,
                 sample_interval: float = None,
                 action_timeout: float = None,
                 poll_interval: float = None):
        """
        entry_scrolls: 任务中心入口最多下滑查找多少屏
        launch_timeout: 点击后等待跳转外部 APP 的秒数
        fallback_seconds: 读不到倒计时时的兜底等待秒数
        sample_interval: 外部 APP 倒计时采样间隔（秒）
        action_timeout: 返回后等待任务行变为已完成的秒数
        poll_interval: 校验任务行状态的轮询间隔（秒）
        """
        self.entry_scrolls = (config.XIFAN_ENTRY_SCROLLS
                              if entry_scrolls is None else entry_scrolls)
        self.launch_timeout = (config.XIFAN_LAUNCH_TIMEOUT
                               if launch_timeout is None else launch_timeout)
        self.fallback_seconds = (config.XIFAN_FALLBACK_SECONDS
                                 if fallback_seconds is None
                                 else fallback_seconds)
        self.sample_interval = (config.XIFAN_SAMPLE_INTERVAL
                                if sample_interval is None else sample_interval)
        self.action_timeout = (config.XIFAN_ACTION_TIMEOUT
                               if action_timeout is None else action_timeout)
        self.poll_interval = (config.XIFAN_POLL_INTERVAL
                              if poll_interval is None else poll_interval)

    # ---------- 行状态 ----------
    @staticmethod
    def _row_state(entry) -> str:
        button = (entry.button_text or "").strip()
        description = (entry.description or "").strip()
        if any(mark in button for mark in config.XIFAN_DONE_BUTTONS):
            return STATE_DONE
        if any(hint in description for hint in config.XIFAN_DONE_HINTS):
            return STATE_DONE
        if button in config.XIFAN_PENDING_BUTTONS:
            return STATE_PENDING
        return STATE_UNSUPPORTED

    @staticmethod
    def _app_current(ctx):
        try:
            pkg, activity = ctx.device.app_current()
            return pkg or "", activity or ""
        except Exception:
            return "", ""

    def _row_on_screen(self, ctx):
        """当前屏的喜番任务行（不滚动）；有多行时优先已完成行。"""
        try:
            screen = ctx.nav.snapshot() if ctx.nav is not None else None
            rows = ctx.center.find_task_rows("open-xifan", screen=screen)
        except Exception as e:
            log.debug("读取喜番任务行失败（忽略）: %s", e)
            return None
        if not rows:
            return None
        for row in rows:
            if self._row_state(row) == STATE_DONE:
                return row
        return rows[0]

    # ---------- 生命周期 ----------
    def can_start(self, ctx) -> bool | TaskResult:
        if ctx.center is None or not ctx.center.is_task_center():
            return False
        row = self._row_on_screen(ctx)
        if row is not None and self._row_state(row) == STATE_DONE:
            log.info("「%s」今日已完成（按钮=%r），跳过「%s」",
                     row.title, row.button_text, self.name)
            return TaskResult.done(
                "今日已完成", code="done.already_done",
                title=row.title, description=row.description,
                button=row.button_text, state=STATE_DONE)
        return True

    def is_done(self, ctx) -> bool | None:
        if ctx.center is None or not ctx.center.is_task_center():
            return None
        row = self._row_on_screen(ctx)
        if row is None:
            return None
        state = self._row_state(row)
        if state == STATE_DONE:
            return True
        if state == STATE_PENDING:
            return False
        return None

    def start(self, ctx) -> bool | TaskResult:
        entry = require_task_entry(
            ctx, "open-xifan", config.XIFAN_TASK_TITLE,
            scrolls=self.entry_scrolls)
        if entry is None:
            return False
        state = self._row_state(entry)
        evidence = {"title": entry.title, "description": entry.description,
                    "button": entry.button_text, "state": state}
        if state == STATE_DONE:
            log.info("「%s」今日已完成（按钮=%r），跳过",
                     entry.title, entry.button_text)
            try:
                ctx.center.scroll_to_top()
            except Exception:
                pass
            return TaskResult.done("今日已完成", code="done.already_done",
                                   **evidence)
        if state == STATE_UNSUPPORTED:
            log.warning("「%s」按钮未定义（%r），不点击",
                        entry.title, entry.button_text)
            raise TaskFailedError("未定义任务按钮", evidence)

        target = entry.button_bounds or entry.title_click_bounds
        log.info("点击「%s」按钮「%s」@ %s", entry.display_name,
                 entry.button_text, target)
        ctx.device.click_bounds(target)
        if self._wait_left_app(ctx):
            pkg, activity = self._app_current(ctx)
            log.info("已跳转到外部 APP：%s/%s", pkg, activity)
            return True

        # 按钮点击未跳转时再尝试点击标题区域
        if entry.title_click_bounds and entry.title_click_bounds != target:
            log.info("按钮点击后未跳转，改点标题 @ %s",
                     entry.title_click_bounds)
            ctx.device.click_bounds(entry.title_click_bounds)
            if self._wait_left_app(ctx):
                pkg, activity = self._app_current(ctx)
                log.info("已跳转到外部 APP：%s/%s", pkg, activity)
                return True

        log.warning("点击「%s」后未跳转到外部 APP", entry.display_name)
        return False

    def _wait_left_app(self, ctx) -> bool:
        def left():
            pkg, _ = self._app_current(ctx)
            return bool(pkg) and pkg != config.APP_PACKAGE

        return timing.wait_until(left, self.launch_timeout, interval=0.5,
                                 desc="等待跳转外部 APP")

    def run(self, ctx) -> TaskResult:
        started = time.monotonic()
        package = self._app_current(ctx)[0]
        countdown_seen = False
        last_seconds = None
        missing = 0
        fallback_deadline = started + self.fallback_seconds
        finish_deadline = None
        fallback_used = False
        reason = "countdown"

        while True:
            task_progress(ctx, "喜番看剧倒计时")
            now = time.monotonic()
            pkg, _ = self._app_current(ctx)
            if pkg and pkg != config.APP_PACKAGE:
                package = pkg
            elif pkg == config.APP_PACKAGE:
                log.info("已回到快手前台，结束等待")
                reason = "auto_returned"
                break

            screen = None
            if pkg and pkg != config.APP_PACKAGE:
                try:
                    screen = Screen.capture(ctx.device)
                except Exception as e:
                    log.debug("读取外部 APP 界面失败（忽略）: %s", e)

            state, seconds = ("missing", None)
            if screen is not None:
                state, seconds = parse_countdown_state(screen)

            if state == "done":
                log.info("外部 APP 显示看剧完成")
                reason = "completed"
                break
            if state == "countdown" and seconds is not None:
                countdown_seen = True
                missing = 0
                if seconds <= 0:
                    log.info("喜番倒计时归零")
                    reason = "countdown_zero"
                    break
                if seconds != last_seconds:
                    log.info("  喜番倒计时: %d 秒", seconds)
                    last_seconds = seconds
                finish_deadline = now + seconds + config.XIFAN_COUNTDOWN_GRACE
            elif countdown_seen:
                missing += 1
                if missing >= config.XIFAN_LEFT_CONFIRM:
                    log.info("连续 %d 次读不到倒计时控件，视为看剧完成",
                             missing)
                    reason = "countdown_gone"
                    break

            if now - started >= config.XIFAN_MAX_WAIT:
                log.warning("等待喜番看剧超过 %.0f 秒，拉回快手",
                            config.XIFAN_MAX_WAIT)
                reason = "max_wait"
                break
            if countdown_seen and finish_deadline is not None:
                if now >= finish_deadline:
                    log.warning("倒计时超过预期时间仍未结束，拉回快手")
                    reason = "countdown_timeout"
                    break
            elif not countdown_seen and now >= fallback_deadline:
                log.info("未读到喜番倒计时，等待兜底 %.0f 秒后拉回快手",
                         self.fallback_seconds)
                reason = "fallback"
                fallback_used = True
                break
            time.sleep(self.sample_interval)

        log.info("等待结束（%s），拉回快手", reason)
        if not bring_app_back(ctx):
            log.warning("拉回快手失败")
            return TaskResult.blocked(
                "拉回快手失败", wait_reason=reason, package=package,
                countdown=countdown_seen, fallback=fallback_used)

        verified = self._verify_completed(ctx)
        if verified is None:
            return TaskResult.blocked(
                "返回快手后未确认任务完成", wait_reason=reason, package=package,
                countdown=countdown_seen, fallback=fallback_used)
        return TaskResult.done(
            "喜番看剧完成", wait_reason=reason, package=package,
            countdown=countdown_seen, fallback=fallback_used, **verified)

    def _verify_completed(self, ctx):
        """返回任务中心后确认任务行变为已完成，返回行证据或 None。"""
        row = ctx.center.find_task_row("open-xifan",
                                       scrolls=self.entry_scrolls)
        deadline = time.monotonic() + self.action_timeout
        while True:
            task_progress(ctx, "校验喜番看剧任务状态")
            if row is not None:
                state = self._row_state(row)
                if state == STATE_DONE:
                    log.info("任务行已变为已完成（标题=%r 按钮=%r）",
                             row.title, row.button_text)
                    return {"title": row.title,
                            "description": row.description,
                            "button": row.button_text,
                            "state": state}
                if state == STATE_UNSUPPORTED:
                    log.warning("任务行按钮未定义（标题=%r 按钮=%r）",
                                row.title, row.button_text)
                    return None
            if time.monotonic() >= deadline:
                break
            time.sleep(self.poll_interval)
            row = self._row_on_screen(ctx) or row
        if row is not None:
            log.warning("任务行未变为已完成（标题=%r 按钮=%r 描述=%r）",
                        row.title, row.button_text, row.description)
        else:
            log.warning("返回后未找到喜番看剧任务行")
        return None

    def finish(self, ctx) -> None:
        log.info("收尾：回到任务中心")
        super().finish(ctx)
