# -*- coding: utf-8 -*-
"""作业模式的结构化事件和结果文件输出。"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from ..contracts.job import EVENT_SCHEMA_VERSION
from .observer import StepRef, may_have_side_effects

MAX_EVIDENCE_BYTES = 4096


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _safe_evidence(evidence) -> dict[str, Any]:
    """任务声明的证据只保留 JSON 可序列化且体积受控的部分。"""
    if not isinstance(evidence, dict) or not evidence:
        return {}
    try:
        data = json.loads(json.dumps(evidence, ensure_ascii=False,
                                     default=str))
    except (TypeError, ValueError):
        return {"truncated": True, "reason": "证据无法序列化"}
    encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_EVIDENCE_BYTES:
        return {
            "truncated": True,
            "bytes": len(encoded),
            "keys": sorted(str(key) for key in data)[:20],
        }
    return data


class JobEventWriter:
    """把执行回调写成机器可读的 JSONL 事件，并收集步骤结果。

    文件以独占模式创建，每次写入后立即刷新，进程被强杀时已发生的事件仍可读。
    """

    def __init__(self, path: str | Path, job_id: str, attempt_id: str,
                 resumable: bool = False):
        self.path = Path(path)
        self.job_id = job_id
        self.attempt_id = attempt_id
        self.resumable = bool(resumable)
        self._seq = 0
        self._steps: list[dict[str, Any]] = []
        self._stream = open(self.path, "x", encoding="utf-8")

    @property
    def steps(self) -> list[dict[str, Any]]:
        return [dict(step) for step in self._steps]

    def _write(self, event: str, **fields) -> None:
        self._seq += 1
        data = {
            "schema": EVENT_SCHEMA_VERSION,
            "seq": self._seq,
            "ts": _now_iso(),
            "event": event,
            "job_id": self.job_id,
            "attempt_id": self.attempt_id,
            **fields,
        }
        self._stream.write(json.dumps(data, ensure_ascii=False) + "\n")
        self._stream.flush()

    @staticmethod
    def _step_fields(step: StepRef) -> dict[str, Any]:
        return {
            "app": step.app,
            "task": step.task,
            "name": step.name,
            "item_id": step.item_id,
            "round_no": step.round_no,
        }

    def job_started(self, resume: str) -> None:
        self._write("job_started", resume=resume)

    def on_round_start(self, round_no: int, total: int | None) -> None:
        self._write("round_started", round_no=round_no, total=total)

    def on_round_end(self, round_no: int, ok: bool,
                     reason: str = "") -> None:
        self._write("round_finished", round_no=round_no, ok=bool(ok),
                    reason=reason)

    def on_step_begin(self, step: StepRef) -> None:
        self._write("step_started", **self._step_fields(step))

    def on_step_end(self, step: StepRef, outcome: str, *,
                    attempted: bool = False, entered: bool | None = None,
                    reason: str = "", error: str = "",
                    evidence: dict | None = None, recoveries: int = 0,
                    incidents=None, code: str = "") -> None:
        entered_flag = bool(attempted) if entered is None else bool(entered)
        record = {
            **self._step_fields(step),
            "outcome": outcome,
            "attempted": entered_flag,
            "entered": entered_flag,
            "may_have_side_effects": may_have_side_effects(
                outcome, entered_flag),
            "resumable": self.resumable,
            "reason": reason or "",
            "reason_code": code or "",
            "error": error or "",
            "evidence": _safe_evidence(evidence),
            "recoveries": int(recoveries or 0),
            "incidents": list(incidents or []),
        }
        self._steps.append(record)
        self._write("step_finished", **record)

    def job_finished(self, status: str, error: str = "") -> None:
        self._write("job_finished", status=status, error=error or "")

    def close(self) -> None:
        if not self._stream.closed:
            self._stream.close()


def write_json_atomic(path: str | Path, data: dict[str, Any]) -> None:
    """先写临时文件再替换；失败时不留下完整形状的结果文件。"""
    target = Path(path)
    temp = target.with_name(
        f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        with open(temp, "x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, target)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
