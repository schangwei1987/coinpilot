# -*- coding: utf-8 -*-
"""读取抖音极速版账户金币余额（内部任务，供收益统计快照使用）。

只读任务：停在赚钱任务面板第一屏，读取顶部「金币收益 >」下方的大号数字
并写入 ``evidence.coins``。不点击、不领取；**绝不读取现金余额**
（「现金收益」是与金币独立的余额）。

面板是自绘 View（标题/金额都不进无障碍树），余额只能走 OCR：
「金币收益」标题行下方最近、且与标题同列（横向重叠）的纯数字行。
「现金收益」在右半屏，横向不与标题重叠，天然被排除；``6.58`` 这类带
小数点的现金金额也过不了「纯数字」校验。

连续两次读到同一个数才采信（OCR 偶发漏读、发奖动画会让数字跳动）；
读满尝试次数仍不一致时采纳最后一次读到的值，避免一直读不到两次一致。
"""
from __future__ import annotations

import logging
import re
import time

from .. import spec as config
from .base import can_start_from_app, earn_view, evidence
from ....tasks.base import BaseTask, TaskFailedError, TaskResult, task_progress

log = logging.getLogger(__name__)

# 余额数字：纯数字（允许 OCR 插入的千分位逗号/空格）；带小数点的现金金额
# （6.58）与带前缀的文案（最高20000、已签4天）都不会命中。
_VALUE_RE = re.compile(r"^[\d,\s]+$")
# 兜底：标题与数字被 OCR 合并成一行（「金币收益>28593」）时取行尾数字。
_TRAILING_DIGITS_RE = re.compile(r"(\d[\d,]*)\s*$")


def _to_int(text: str):
    raw = re.sub(r"[\s,]", "", text or "")
    return int(raw) if raw.isdigit() else None


def _balance_evidence(state: str, **extra) -> dict:
    """统一证据字段：title/description/button/state + 业务字段。"""
    return evidence(title=config.BALANCE_LABEL, state=state, **extra)


def window_size(view):
    """取设备窗口尺寸；取不到返回 None（不启用顶部区域约束）。"""
    try:
        size = view.device.window_size()
        if size and len(size) == 2 and int(size[0]) > 0 and int(size[1]) > 0:
            return int(size[0]), int(size[1])
    except Exception:
        pass
    return None


def find_balance_label(lines):
    """「金币收益」标题 OCR 行；没有返回 None。"""
    for line in lines or ():
        if config.BALANCE_LABEL in (line.text or ""):
            return line
    return None


def parse_coin_balance(lines, window_size=None):
    """从面板第一屏 OCR 行解析金币余额，返回 (coins, 原始文案) 或 (None, "")。

    ``lines`` 是整屏 OCR 行；``window_size`` 为 (宽, 高)，用于限定余额只在
    面板顶部区域（滚到中部时列表里的金币数字不能误读）。
    """
    header = find_balance_label(lines)
    if header is None:
        return None, ""
    height = window_size[1] if window_size else 0
    hb = header.bounds
    if height and hb and hb[1] > height * config.BALANCE_TOP_Y_RATIO:
        return None, ""
    max_dy = height * config.BALANCE_VALUE_MAX_DY_RATIO if height else 300
    candidates = []
    for line in lines or ():
        if line is header:
            continue
        text = (line.text or "").strip()
        if not text or not _VALUE_RE.match(text):
            continue
        value = _to_int(text)
        if value is None:
            continue
        bounds = line.bounds
        if not bounds or not hb:
            candidates.append((0, value, text))
            continue
        # 同列：与标题横向重叠，排除右半屏的「现金收益」金额
        if bounds[2] <= hb[0] or bounds[0] >= hb[2]:
            continue
        # 在标题下方最近处（间距上限内）
        if bounds[1] < hb[3] - 4 or bounds[1] - hb[3] > max_dy:
            continue
        candidates.append((bounds[1] - hb[3], value, text))
    if candidates:
        candidates.sort(key=lambda item: item[0])
        _, value, raw = candidates[0]
        return value, raw
    # 兜底：标题与数字被 OCR 合并成一行
    match = _TRAILING_DIGITS_RE.search((header.text or "").strip())
    if match:
        value = _to_int(match.group(1))
        if value is not None:
            return value, match.group(1)
    return None, ""


class CoinBalanceTask(BaseTask):
    """赚钱任务面板顶部的金币余额（只读）。"""

    name = "读取金币余额"

    def can_start(self, ctx) -> bool:
        return can_start_from_app(ctx)

    def start(self, ctx) -> bool:
        """回到赚钱任务面板第一屏（余额只在第一屏顶部）。"""
        view = earn_view(ctx)
        if view is None:
            log.error("抖音极速版缺少赚钱任务页面门面，无法读取金币余额")
            return False
        if not view.ensure(timeout=config.EARN_PANEL_ENTER_TIMEOUT, restarts=0):
            log.warning("未能回到「赚钱任务」面板第一屏")
            return False
        return True

    @staticmethod
    def _done(coins: int, raw: str) -> TaskResult:
        log.info("读取到金币余额：%d（%s）", coins, raw)
        return TaskResult.done(
            "已读取金币余额",
            **_balance_evidence("read", coins=coins, source=raw))

    def run(self, ctx) -> TaskResult:
        task_progress(ctx, "读取金币余额")
        view = earn_view(ctx)
        if view is None:
            return TaskResult.blocked("赚钱任务页面门面缺失",
                                      **_balance_evidence("no_view"))
        if not view.is_visible():
            if not self.start(ctx):
                return TaskResult.blocked("无法回到赚钱任务面板第一屏",
                                          **_balance_evidence("open_failed"))
        else:
            # 余额只在面板第一屏：面板已打开但被滚动过时也要先回顶
            view.scroll_to_top()
        size = window_size(view)
        pending = None
        for attempt in range(config.BALANCE_READ_ATTEMPTS):
            screen = view.snapshot()
            if not view.is_visible(screen):
                return TaskResult.blocked("读取金币余额时离开赚钱任务面板",
                                          **_balance_evidence("left"))
            lines = view.ocr_lines(screen)
            if lines is None:
                raise TaskFailedError(
                    "缺少 OCR 依赖（rapidocr_onnxruntime），无法读取金币收益",
                    evidence=_balance_evidence("no_ocr"), code="failed.env")
            coins, raw = parse_coin_balance(lines, size)
            if coins is None:
                pending = None
            elif pending is not None and pending[0] == coins:
                return self._done(coins, raw)
            else:
                pending = (coins, raw)
            if attempt < config.BALANCE_READ_ATTEMPTS - 1:
                time.sleep(config.BALANCE_READ_INTERVAL)
                task_progress(ctx, "等待金币收益渲染")
        if pending is not None:
            return self._done(*pending)
        log.warning("未找到金币收益余额")
        return TaskResult.blocked("未找到金币收益余额",
                                  **_balance_evidence("missing"))
