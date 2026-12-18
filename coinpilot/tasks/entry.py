"""A parsed task entry observed in an app's UI."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TaskEntry:
    task_key: str
    display_name: str
    title: str
    title_bounds: tuple
    title_click_bounds: tuple
    description: str = ""
    button_text: str = ""
    button_bounds: tuple | None = None
    button_clickable: bool | None = None
    source: str = ""                 # 定位来源（a11y / ocr），用于证据记录
    row_bounds: tuple | None = None  # 整行 bounds（标题+描述+按钮）

    @property
    def text(self) -> str:
        return " ".join(part for part in (
            self.title, self.description, self.button_text) if part)
