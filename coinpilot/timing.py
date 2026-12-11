# -*- coding: utf-8 -*-
"""统一的时间原语：条件轮询与随机停顿。

重构前有 17 处手写 ``deadline = time.time() + timeout`` 循环、7 处
``random.uniform + time.sleep`` 散落在页面和任务里。集中到这里后：

- ``wait_until``：轮询某个条件，超时返回 False；
- ``poll``：轮询一个带返回值的步骤，返回首个非 None 结果（用于点关闭按钮等）；
- ``pause``：随机停顿，可选在停顿前打印一条带延时的日志。

三者都保持原有节奏参数，只做等价替换。
"""
from __future__ import annotations

import logging
import random
import time
from typing import Callable

log = logging.getLogger(__name__)


def wait_until(cond: Callable[[], bool], timeout: float,
               interval: float = 0.5, desc: str = "",
               timeout_level: int = logging.DEBUG) -> bool:
    """轮询 ``cond()`` 直到为真或超时。

    与原来各处手写循环等价：先判断一次，再等待 ``interval`` 秒。
    条件抛异常时按「未满足」继续等待，避免转场期间误中断。
    """
    deadline = time.time() + timeout
    while True:
        try:
            if cond():
                return True
        except Exception as e:  # 条件里通常是 dump/查询，转场时的异常不应中断
            log.debug("wait_until(%s) 条件异常（忽略）: %s", desc or "?", e)

        if time.time() >= deadline:
            if desc:
                log.log(timeout_level, "等待超时: %s（%.1fs）", desc, timeout)
            return False
        time.sleep(interval)


def poll(step: Callable[[], object], timeout: float,
         interval: float = 0.5, desc: str = ""):
    """重复调用 ``step()``，返回第一个非 None 的结果；超时返回 None。

    与 ``wait_until`` 的区别：``step`` 可以产生一个有意义的返回值
    （例如关闭按钮的 bounds、直播关闭结果），也可以自己执行动作。
    若 ``step`` 内部已经有节奏睡眠，``interval`` 传 0。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = step()
        if result is not None:
            return result
        if interval:
            time.sleep(interval)
    if desc:
        log.debug("poll 超时: %s（%.1fs）", desc, timeout)
    return None


def pause(min_seconds: float, max_seconds: float,
          log_msg: str = None) -> float:
    """随机停顿并返回实际延时。

    ``log_msg`` 若提供，必须只包含一个 ``%.1f`` 占位符（延时秒数），
    例如 ``"  %.1fs 后返回"``。上下限写反会自动交换。
    """
    lo, hi = min_seconds, max_seconds
    if lo > hi:
        lo, hi = hi, lo

    delay = random.uniform(lo, hi)
    if log_msg:
        log.info(log_msg, delay)
    time.sleep(delay)
    return delay
