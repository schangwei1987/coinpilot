# -*- coding: utf-8 -*-
"""Task-center row identity engine for Kuaishou.

Per-task title rules are declared in :mod:`..spec` (``TASK_TITLE_RULES``).
This module only compiles those declarations and evaluates them.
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
    """Normalize harmless typography differences without fuzzy matching."""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    return "".join(text.split())


def _exact_title(value: str) -> str:
    return "^" + re.escape(normalize_match_text(value)) + "$"


@dataclass(frozen=True)
class TaskTitleRule:
    key: str
    title_patterns: tuple[str, ...]
    fallback_pattern: str = ""
    fallback_requires_button: bool = False
    button_patterns: tuple[str, ...] = ()
    description_patterns: tuple[str, ...] = ()

    def matches(self, title: str, button_text: str = "",
                description: str = "") -> bool:
        normalized_title = normalize_match_text(title)
        if not any(re.fullmatch(pattern, normalized_title)
                   for pattern in self.title_patterns):
            fallback = bool(
                self.fallback_pattern
                and re.fullmatch(self.fallback_pattern, normalized_title)
                and (not self.fallback_requires_button or button_text.strip())
            )
            if not fallback:
                return False

        normalized_button = normalize_match_text(button_text)
        normalized_description = normalize_match_text(description)
        if self.button_patterns and not any(
                re.fullmatch(pattern, normalized_button)
                for pattern in self.button_patterns):
            return False
        if self.description_patterns and not any(
                re.search(pattern, normalized_description)
                for pattern in self.description_patterns):
            return False
        return True


def _compile_rule(key: str, raw: dict) -> TaskTitleRule:
    unknown = set(raw) - _RULE_FIELDS
    if unknown:
        raise ValueError(f"任务 {key!r} 的标题规则含未知字段: {sorted(unknown)}")
    titles = tuple(raw.get("titles", ()))
    patterns = tuple(raw.get("patterns", ()))
    rule = TaskTitleRule(
        key=key,
        title_patterns=tuple(_exact_title(t) for t in titles) + patterns,
        fallback_pattern=raw.get("fallback_pattern", ""),
        fallback_requires_button=bool(
            raw.get("fallback_requires_button", False)),
        button_patterns=tuple(raw.get("button_patterns", ())),
        description_patterns=tuple(raw.get("description_patterns", ())),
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
        raise ValueError(f"任务 {key!r} 没有任务中心标题匹配规则") from exc
