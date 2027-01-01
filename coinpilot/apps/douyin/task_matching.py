# -*- coding: utf-8 -*-
"""
抖音极速版赚钱任务行标题规则编译与匹配。

规则本体在 :mod:`..spec` 的 ``TASK_TITLE_RULES``；本模块只负责编译与求值
（NFKC + casefold + 去空白归一化，对齐快手/河马口径），不参与定位、滚动
或状态判定。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from . import spec

_RULE_FIELDS = frozenset({
    "titles",
    "patterns",
    "fallback_pattern",
    "fallback_requires_button",
    "button_patterns",
    "description_patterns",
})


def normalize_match_text(value: str) -> str:
    """归一化排版差异：NFKC + casefold + 去空白（兼容 OCR 空格/全半角）。"""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    return re.sub(r"\s+", "", text)


def _exact_title(value: str) -> str:
    return "^" + re.escape(normalize_match_text(value)) + "$"


def _compile_patterns(patterns, key: str, field: str) -> tuple[str, ...]:
    compiled = []
    for pattern in patterns or ():
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(
                f"任务 {key!r} 的 {field} 正则非法: {pattern!r} ({e})") from e
        compiled.append(pattern)
    return tuple(compiled)


@dataclass(frozen=True)
class TaskTitleRule:
    key: str
    title_patterns: tuple[str, ...]
    fallback_pattern: str = ""
    fallback_requires_button: bool = False
    button_patterns: tuple[str, ...] = ()
    description_patterns: tuple[str, ...] = ()

    def matches_title(self, title: str, has_button: bool = False) -> bool:
        normalized_title = normalize_match_text(title)
        if any(re.fullmatch(pattern, normalized_title)
               for pattern in self.title_patterns):
            return True
        return bool(
            self.fallback_pattern
            and re.fullmatch(self.fallback_pattern, normalized_title)
            and (not self.fallback_requires_button or has_button)
        )

    def matches_button(self, button_text: str) -> bool:
        if not self.button_patterns:
            return True
        normalized_button = normalize_match_text(button_text)
        return any(re.fullmatch(pattern, normalized_button)
                   for pattern in self.button_patterns)

    def matches_description(self, description: str) -> bool:
        if not self.description_patterns:
            return True
        normalized_description = normalize_match_text(description)
        return any(re.search(pattern, normalized_description)
                   for pattern in self.description_patterns)

    def matches(self, title: str, button_text: str = "",
                description: str = "") -> bool:
        if not self.matches_title(
                title, has_button=bool((button_text or "").strip())):
            return False
        if not self.matches_button(button_text):
            return False
        return self.matches_description(description)


def _compile_rule(key: str, raw: dict) -> TaskTitleRule:
    unknown = set(raw) - _RULE_FIELDS
    if unknown:
        raise ValueError(f"任务 {key!r} 的标题规则含未知字段: {sorted(unknown)}")
    titles = tuple(_exact_title(t) for t in raw.get("titles", ()))
    patterns = _compile_patterns(raw.get("patterns", ()), key, "patterns")
    fallback = raw.get("fallback_pattern", "")
    if fallback:
        _compile_patterns((fallback,), key, "fallback_pattern")
    rule = TaskTitleRule(
        key=key,
        title_patterns=titles + patterns,
        fallback_pattern=fallback,
        fallback_requires_button=bool(
            raw.get("fallback_requires_button", False)),
        button_patterns=_compile_patterns(
            raw.get("button_patterns", ()), key, "button_patterns"),
        description_patterns=_compile_patterns(
            raw.get("description_patterns", ()), key, "description_patterns"),
    )
    if not rule.title_patterns and not rule.fallback_pattern:
        raise ValueError(f"任务 {key!r} 的标题规则未配置标题或正则")
    return rule


_RULES: dict[str, TaskTitleRule] = {
    key: _compile_rule(key, raw)
    for key, raw in spec.TASK_TITLE_RULES.items()
}


def task_title_rule(key: str) -> TaskTitleRule:
    try:
        return _RULES[key]
    except KeyError as exc:
        raise ValueError(f"任务 {key!r} 没有赚钱任务标题匹配规则") from exc


def matched_task_key(text: str) -> str:
    """返回文本命中的任务键；未命中返回空串（仅供行聚合使用）。"""
    for key, rule in _RULES.items():
        if rule.matches_title(text):
            return key
    return ""
