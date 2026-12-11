# -*- coding: utf-8 -*-
"""运行上下文：日志、事件、事故包共用的结构化字段。

任务执行时由 TaskRunner 绑定 ``device/app/round/item_id/task``，
日志 Filter 与 JSONL handler 从 contextvars 读取，避免逐层传参。
"""
from __future__ import annotations

import contextvars
import logging
from contextlib import contextmanager

_CTX: contextvars.ContextVar[dict] = contextvars.ContextVar(
    "coinpilot_context", default={})

_DEFAULT_FIELDS = {
    "device": "-",
    "app": "-",
    "round": "-",
    "item_id": "-",
    "task": "-",
}


def bind_context(**fields) -> contextvars.Token:
    """在当前上下文中绑定字段，返回可用于 ``reset_context`` 的 token。"""
    data = dict(_CTX.get())
    data.update({key: value for key, value in fields.items() if value is not None})
    return _CTX.set(data)


def reset_context(token: contextvars.Token) -> None:
    _CTX.reset(token)


def update_context(**fields) -> None:
    """在当前上下文中更新字段（不需要恢复）。"""
    bind_context(**fields)


def current_context() -> dict:
    return dict(_CTX.get())


@contextmanager
def task_context(**fields):
    """with task_context(task="watch-ad"): ... 离开时自动恢复。"""
    token = bind_context(**fields)
    try:
        yield
    finally:
        reset_context(token)


class ContextFilter(logging.Filter):
    """把 contextvars 中的字段挂到 LogRecord 上，供 formatter 使用。"""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _CTX.get()
        for key, default in _DEFAULT_FIELDS.items():
            if not hasattr(record, key):
                setattr(record, key, ctx.get(key, default))
        return True
