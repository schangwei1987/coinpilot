# -*- coding: utf-8 -*-
"""读取快手账户金币余额（内部任务，供收益统计快照使用）。

只读任务：停在任务中心，从左上角「金币: N」控件（content-desc 形如
「金币 10924」）读取当前余额并写入 ``evidence.coins``。不点击、不领取。
"""
from __future__ import annotations

import logging
import re
import time

from ....tasks.base import BaseTask, TaskResult, task_progress

log = logging.getLogger(__name__)

# content-desc 实测为「金币 10924」；兼容 text 形式「金币: 10924」。
_BALANCE_RE = re.compile(r"^金币[\s:：]*([\d,]+)$")
# 兜底：节点文案以「金币」开头并紧跟数字（避免匹配任务标题/商城入口）。
_BALANCE_FALLBACK_RE = re.compile(r"^金币[\s:：]*([\d,]+)(?:\s|$)")


def _digits(raw: str):
    text = (raw or "").strip().replace(",", "")
    return int(text) if text and text.isdigit() else None


def _parse_balance_section(screen):
    """解析「我的金币」区块：标题下方同列的数字节点（新版本任务中心）。

    实测新版本任务中心不再显示左上角「金币 N」，而是在「我的金币」标题下方
    显示余额数字（content-desc / text 为纯数字，如 ``10133``），旁边另有
    「我的现金」区块需要排除。
    """
    for header in screen.nodes:
        labels = ((header.text or "").strip(), (header.desc or "").strip())
        if "我的金币" not in labels:
            continue
        hb = header.bounds
        candidates = []
        for node in screen.nodes:
            if node is header:
                continue
            value = _digits(node.desc)
            if value is None:
                value = _digits(node.text)
            if value is None:
                continue
            nb = node.bounds
            if hb and nb:
                if nb[2] <= hb[0] or nb[0] >= hb[2]:
                    continue
                if nb[1] < hb[1] - 4 or nb[1] > hb[3] + 180:
                    continue
                distance = abs(nb[1] - hb[3])
            else:
                distance = 0
            candidates.append((distance, value, (node.desc or node.text).strip()))
        if candidates:
            candidates.sort(key=lambda item: item[0])
            _, value, raw = candidates[0]
            return value, raw
    return None, ""


def parse_coin_balance(screen):
    """从任务中心快照解析金币余额，返回 (coins, 原始文案) 或 (None, "")。"""
    if screen is None:
        return None, ""
    for node in screen.nodes:
        for raw in (node.desc, node.text):
            text = (raw or "").strip()
            if not text:
                continue
            match = _BALANCE_RE.match(text) or _BALANCE_FALLBACK_RE.match(text)
            if not match:
                continue
            digits = match.group(1).replace(",", "")
            if digits.isdigit():
                return int(digits), text
    value, raw = _parse_balance_section(screen)
    if value is not None:
        return value, raw
    return None, ""


class CoinBalanceTask(BaseTask):
    name = "读取金币余额"

    def can_start(self, ctx) -> bool:
        return ctx.center.is_task_center()

    def start(self, ctx) -> bool:
        if ctx.center.is_task_center():
            return True
        return bool(ctx.center.ensure(timeout=8.0))

    def run(self, ctx) -> TaskResult:
        task_progress(ctx, "读取金币余额")
        if not ctx.center.is_task_center():
            return TaskResult.blocked("当前不在任务中心", state="not_task_center")
        coins, raw = None, ""
        for attempt in range(2):
            screen = ctx.nav.snapshot()
            coins, raw = parse_coin_balance(screen)
            if coins is not None:
                break
            if attempt == 0:
                time.sleep(0.8)
                task_progress(ctx, "等待金币余额渲染")
        if coins is None:
            log.warning("未找到金币余额控件")
            return TaskResult.blocked("未找到金币余额", state="missing")
        log.info("读取到金币余额：%d（%s）", coins, raw)
        return TaskResult.done("已读取金币余额", coins=coins, source=raw)

    def finish(self, ctx) -> None:
        super().finish(ctx)
