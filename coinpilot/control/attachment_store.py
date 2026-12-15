# -*- coding: utf-8 -*-
"""控制面失败附件存储：按执行尝试归档事故现场文件。

附件正文写入控制面日志文件卷，与日志共用执行尝试目录，因此保留清理
可以一起删除；主库只保存归属、路径、大小、摘要和接收时间。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from .log_store import _key
from .store import ControlError

MAX_ATTACHMENT_BYTES = 2 * 1024 * 1024

_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".xml": "application/xml",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
}


def content_type_for(name: str) -> str:
    suffix = Path(name).suffix.lower()
    return _CONTENT_TYPES.get(suffix, "application/octet-stream")


def _clean_relative_path(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ControlError("relative_path 不能为空")
    text = value.strip().replace("\\", "/")
    if len(text) > 500 or "\x00" in text or text.startswith("/"):
        raise ControlError("relative_path 非法")
    parts = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == ".." or ":" in part:
            raise ControlError("relative_path 不能包含路径穿越")
        parts.append(part)
    if not parts:
        raise ControlError("relative_path 不能为空")
    return "/".join(parts)


def _clean_incident_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ControlError("incident_id 不能为空")
    text = value.strip()
    if (len(text) > 200 or "/" in text or "\\" in text
            or text in (".", "..") or "\x00" in text):
        raise ControlError("incident_id 非法")
    return text


class AttachmentStore:
    def __init__(self, log_root: str | Path, store):
        self.root = Path(log_root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = store
        self._lock = threading.RLock()

    def _attempt_dir(self, agent_id: str, attempt_id: str) -> Path:
        return self.root / _key(agent_id) / _key(attempt_id)

    def _content_path(self, agent_id: str, attempt_id: str,
                      incident_id: str, relative_path: str) -> Path:
        return (self._attempt_dir(agent_id, attempt_id)
                / "attachments" / _key(incident_id)
                / _key(relative_path))

    def accept(self, agent_id: str, payload: dict[str, Any]
               ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ControlError("附件必须是对象")
        attempt_id = payload.get("attempt_id")
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise ControlError("attempt_id 不能为空")
        attempt_id = attempt_id.strip()
        incident_id = _clean_incident_id(payload.get("incident_id"))
        relative_path = _clean_relative_path(payload.get("relative_path"))
        encoded = payload.get("content_base64")
        if not isinstance(encoded, str) or not encoded:
            raise ControlError("content_base64 不能为空")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as e:
            raise ControlError(f"附件内容不是合法 base64: {e}") from e
        if len(content) > MAX_ATTACHMENT_BYTES:
            raise ControlError(
                f"附件超过单文件上限 {MAX_ATTACHMENT_BYTES} 字节")
        file_name = payload.get("file_name")
        if not isinstance(file_name, str) or not file_name.strip():
            file_name = relative_path.rsplit("/", 1)[-1]
        file_name = file_name.strip()[:200]
        content_type = payload.get("content_type")
        if not isinstance(content_type, str) or not content_type.strip():
            content_type = content_type_for(file_name)
        else:
            content_type = content_type.strip()[:100]
        sha256 = hashlib.sha256(content).hexdigest()

        with self._lock:
            # 先校验归属，避免未授权内容写入文件卷。
            attempt = self.store.get_attempt(attempt_id)
            if attempt["agent_id"] != agent_id:
                raise ControlError("执行尝试不属于该代理")
            path = self._content_path(
                agent_id, attempt_id, incident_id, relative_path)
            resolved_root = self.root
            resolved = path.resolve()
            if resolved_root not in resolved.parents:
                raise ControlError("附件路径越界")
            if not path.exists() or path.stat().st_size != len(content):
                path.parent.mkdir(parents=True, exist_ok=True)
                temp = path.with_name(
                    f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
                with open(temp, "xb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, path)
            row = self.store.add_attachment(
                attempt_id=attempt_id, agent_id=agent_id,
                incident_id=incident_id, relative_path=relative_path,
                file_name=file_name, content_type=content_type,
                size_bytes=len(content), sha256=sha256)
            return {
                "accepted": True, "id": row["id"],
                "attempt_id": attempt_id, "incident_id": incident_id,
                "relative_path": relative_path,
                "size_bytes": row["size_bytes"],
            }

    def read_content(self, attachment: dict[str, Any]) -> bytes:
        path = self._content_path(
            attachment["agent_id"], attachment["attempt_id"],
            attachment["incident_id"], attachment["relative_path"])
        resolved_root = self.root
        resolved = path.resolve()
        if resolved_root not in resolved.parents:
            raise ControlError("附件路径越界")
        try:
            return path.read_bytes()
        except OSError as e:
            raise ControlError(f"附件文件不存在或无法读取: {e}") from e
