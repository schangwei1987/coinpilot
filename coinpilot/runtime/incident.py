# -*- coding: utf-8 -*-
"""事故现场采集：截图 + UI dump + 日志尾部 + incident.json。

P0 先提供可测试的骨架；P4 在卡死/异常/恢复失败时调用 ``capture()``。
每次采集生成一个独立目录，便于后续升级程序时复盘。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

_SAFE_RE = re.compile(r"[^\w.-]+", re.UNICODE)


def _safe(text: str, max_len: int = 60) -> str:
    value = _SAFE_RE.sub("_", str(text or "")).strip("._") or "unknown"
    return value[:max_len]


class IncidentRecorder:
    """把当前设备现场保存到 ``debug/incidents/<时间>_<设备>_<应用>_<任务>/``。"""

    def __init__(self, device, root: str | Path = "debug/incidents",
                 device_label: str = "auto", app: str = "unknown",
                 log_tail: Callable[[int], Iterable[str]] | None = None):
        self.device = device
        self.root = Path(root)
        self.device_label = device_label
        self.app = app
        self.log_tail = log_tail
        self.count = 0

    def capture(self, reason: str, task: str = "", item_id: str = "",
                extra: dict | None = None, suffix: str = "before",
                log_lines: int = 200, *, status: str | None = None,
                attempt: int | None = None, recoveries: int | None = None,
                evidence: dict | None = None,
                task_key: str | None = None) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = (f"{stamp}_{_safe(self.device_label)}_"
                f"{_safe(self.app)}_{_safe(task or 'unknown')}_"
                f"{os.getpid()}")
        out = self.root / base
        index = 1
        while out.exists():
            out = self.root / f"{base}-{index}"
            index += 1
        out.mkdir(parents=True, exist_ok=True)

        data = {
            "schema": 1,
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "device": self.device_label,
            "app": self.app,
            "task": task,
            "item_id": item_id,
            "reason": reason,
            "suffix": suffix,
            "phase": suffix,
        }
        if task_key:
            data["task_key"] = task_key
        if status is not None:
            data["status"] = status
        if attempt is not None:
            data["attempt"] = attempt
        if recoveries is not None:
            data["recoveries"] = recoveries
        if evidence:
            data["evidence"] = dict(evidence)
        if extra:
            data.update(extra)

        image_path = out / f"screen_{suffix}.png"
        try:
            image = self.device.screenshot()
            image.save(image_path)
            data["screenshot"] = image_path.name
        except Exception as e:
            data["screenshot_error"] = f"{type(e).__name__}: {e}"

        dump_path = out / f"ui_{suffix}.xml"
        try:
            xml = self.device.dump()
            dump_path.write_text(xml or "", encoding="utf-8")
            data["ui_dump"] = dump_path.name
        except Exception as e:
            data["dump_error"] = f"{type(e).__name__}: {e}"

        try:
            pkg, activity = self.device.app_current()
            data["current"] = {"package": pkg, "activity": activity}
        except Exception as e:
            data["current_error"] = f"{type(e).__name__}: {e}"

        try:
            data["window"] = list(self.device.window_size())
        except Exception as e:
            data["window_error"] = f"{type(e).__name__}: {e}"

        if self.log_tail is not None:
            try:
                lines = list(self.log_tail(log_lines))
                (out / "log_tail.txt").write_text(
                    "\n".join(lines) + "\n", encoding="utf-8")
                data["log_tail"] = "log_tail.txt"
            except Exception as e:
                data["log_tail_error"] = f"{type(e).__name__}: {e}"

        tmp = out / "incident.json.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, out / "incident.json")
        self.count += 1
        return out

    def cleanup(self, keep_days: int) -> int:
        """删除超过 keep_days 的历史事故目录；返回删除数量。"""
        if keep_days <= 0 or not self.root.exists():
            return 0
        cutoff = time.time() - keep_days * 86400
        removed = 0
        for child in self.root.iterdir():
            if not child.is_dir():
                continue
            try:
                if child.stat().st_mtime < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
                    removed += 1
            except OSError:
                pass
        if removed:
            self.count = max(0, self.count - removed)
        return removed
