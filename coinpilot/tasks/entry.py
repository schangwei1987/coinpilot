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

    @property
    def text(self) -> str:
        return " ".join(part for part in (
            self.title, self.description, self.button_text) if part)
