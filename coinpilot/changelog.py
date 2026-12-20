# -*- coding: utf-8 -*-
"""更新日志（CHANGELOG.md）解析与维护。

文件按天聚合、最新在上：

    # 更新日志

    ## 2026-12-20
    - 新增「关于本站」页面，可查看当前版本与历次更新
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from .version import SHANGHAI

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG_PATH = ROOT / "CHANGELOG.md"

_DATE_RE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\s*$")
_ITEM_RE = re.compile(r"^[-*]\s+(.*\S)\s*$")


def today() -> str:
    return datetime.now(SHANGHAI).strftime("%Y-%m-%d")


def parse_changelog(text: str) -> list[dict]:
    """解析更新日志文本，返回 ``[{"date": "YYYY-MM-DD", "items": [...]}]``。"""
    entries: list[dict] = []
    current: dict | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        date_match = _DATE_RE.match(line)
        if date_match:
            current = {"date": date_match.group(1), "items": []}
            entries.append(current)
            continue
        if line.lstrip().startswith("#"):
            current = None
            continue
        if current is None:
            continue
        item_match = _ITEM_RE.match(line.strip())
        if item_match:
            current["items"].append(item_match.group(1))
    return entries


def load_changelog(path: Path | None = None) -> list[dict]:
    """读取并解析更新日志；文件不存在时返回空列表。"""
    path = CHANGELOG_PATH if path is None else Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    return parse_changelog(text)


def validate_changelog(text: str) -> list[str]:
    """校验格式，返回错误列表；空列表表示合法。"""
    errors: list[str] = []
    entries = parse_changelog(text)
    seen: set[str] = set()
    previous: str | None = None
    for entry in entries:
        date = entry["date"]
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            errors.append(f"非法日期: {date}")
        if date in seen:
            errors.append(f"重复日期: {date}")
        seen.add(date)
        if previous is not None and date > previous:
            errors.append(f"日期未按倒序排列: {date} 在 {previous} 之后")
        previous = date
        if not entry["items"]:
            errors.append(f"{date} 没有任何条目")
        for item in entry["items"]:
            if not item.strip():
                errors.append(f"{date} 存在空条目")
    return errors


def add_entry(item: str, date: str | None = None,
              path: Path | None = None) -> bool:
    """把一条更新追加到指定日期（默认今天）的段落；已存在时不重复写入。

    返回是否写入了文件。
    """
    item = " ".join(str(item).split())
    if not item:
        raise ValueError("更新内容不能为空")
    date = date or today()
    datetime.strptime(date, "%Y-%m-%d")

    path = CHANGELOG_PATH if path is None else Path(path)
    if path.is_file():
        text = path.read_text(encoding="utf-8")
    else:
        text = "# 更新日志\n"
    lines = text.splitlines()

    start = None
    for index, line in enumerate(lines):
        match = _DATE_RE.match(line.rstrip())
        if match and match.group(1) == date:
            start = index
            break

    if start is not None:
        end = len(lines)
        for index in range(start + 1, len(lines)):
            if lines[index].lstrip().startswith("#"):
                end = index
                break
        for line in lines[start + 1:end]:
            match = _ITEM_RE.match(line.strip())
            if match and match.group(1) == item:
                return False
        insert_at = start + 1
        for index in range(start + 1, end):
            if _ITEM_RE.match(lines[index].strip()):
                insert_at = index + 1
        lines.insert(insert_at, f"- {item}")
    else:
        section = [f"## {date}", f"- {item}"]
        position = None
        for index, line in enumerate(lines):
            match = _DATE_RE.match(line.rstrip())
            if match and match.group(1) < date:
                position = index
                break
        if position is None:
            while lines and not lines[-1].strip():
                lines.pop()
            if lines:
                lines.append("")
            lines.extend(section)
        else:
            lines[position:position] = section + [""]

    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return True
