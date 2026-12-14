# -*- coding: utf-8 -*-
"""控制面实时屏幕会话：按需启动、编码数据扇出、最后一个观看者离开后清理。"""
from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field

from .agent_server import AgentOffline, AgentRemoteError
from .store import ControlError, NotFoundError

log = logging.getLogger(__name__)


class ScreenUnavailable(ControlError):
    """无法启动实时屏幕会话。"""


@dataclass(eq=False)
class ScreenSubscriber:
    id: str
    queue: "queue.Queue[dict]"
    ready: bool = False
    last_seen: float = field(default_factory=time.monotonic)


@dataclass
class _ScreenSession:
    device_id: str
    agent_id: str
    meta: dict | None = None
    subscribers: set[ScreenSubscriber] = field(default_factory=set)
    latest_keyframe: dict | None = None
    ending: bool = False
    last_activity: float = field(default_factory=time.monotonic)


class ScreenHub:
    def __init__(self, store, server, *, max_queue: int = 12,
                 idle_timeout: float = 30.0, max_size: int = 1280,
                 max_fps: int = 15, bitrate: int = 2_000_000,
                 start_timeout: float = 12.0, reaper: bool = True):
        self.store = store
        self.server = server
        self.max_queue = max(1, int(max_queue))
        self.idle_timeout = float(idle_timeout)
        self.max_size = int(max_size)
        self.max_fps = int(max_fps)
        self.bitrate = int(bitrate)
        self.start_timeout = float(start_timeout)
        self._cond = threading.Condition(threading.RLock())
        self._sessions: dict[str, _ScreenSession] = {}
        self._starting: set[str] = set()
        self._errors: dict[str, tuple[float, str]] = {}
        self._stop = threading.Event()
        server.screen_handler = self._on_agent_event
        self._reaper_thread = None
        if reaper:
            self._reaper_thread = threading.Thread(
                target=self._reaper_loop, name="screen-reaper", daemon=True)
            self._reaper_thread.start()

    # ------------------------------------------------------------ 观看者
    def subscribe(self, device_id: str, *, timeout: float | None = None
                  ) -> tuple[dict, ScreenSubscriber]:
        try:
            device = self.store.get_device(device_id)
        except NotFoundError:
            raise
        timeout = self.start_timeout if timeout is None else float(timeout)
        started_at = time.monotonic()
        deadline = started_at + timeout
        while True:
            with self._cond:
                session = self._sessions.get(device_id)
                if session is not None and session.meta is not None:
                    subscriber = self._add_subscriber(session)
                    return dict(session.meta), subscriber
                if device_id in self._starting:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ScreenUnavailable("实时画面启动超时")
                    self._cond.wait(min(remaining, 0.5))
                    error = self._errors.get(device_id)
                    if (error is not None and error[0] >= started_at
                            and device_id not in self._sessions):
                        raise ScreenUnavailable(error[1])
                    continue
                recent = self._recent_error(device_id, started_at)
                if recent:
                    raise ScreenUnavailable(recent)
                self._starting.add(device_id)
                session = _ScreenSession(
                    device_id=device_id, agent_id=device["agent_id"])
                self._sessions[device_id] = session
            self._start_session(device, session, timeout=max(
                0.5, deadline - time.monotonic()))

    def _recent_error(self, device_id: str, started_at: float) -> str:
        error = self._errors.get(device_id)
        if error is None:
            return ""
        if error[0] < started_at:
            return ""
        if time.monotonic() - error[0] > 1.0:
            self._errors.pop(device_id, None)
            return ""
        return error[1]

    def _start_session(self, device: dict, session: _ScreenSession,
                       timeout: float) -> None:
        device_id = session.device_id
        payload = {
            "device_id": device_id,
            "address": device["address"],
            "max_size": self.max_size,
            "max_fps": self.max_fps,
            "bitrate": self.bitrate,
        }
        try:
            meta = self.server.start_screen(
                session.agent_id, payload, timeout=max(1.0, timeout))
        except (AgentOffline, AgentRemoteError, TimeoutError,
                ConnectionError, OSError, ControlError) as e:
            message = str(e) or type(e).__name__
            with self._cond:
                self._starting.discard(device_id)
                if self._sessions.get(device_id) is session:
                    self._sessions.pop(device_id, None)
                self._errors[device_id] = (time.monotonic(), message)
                self._cond.notify_all()
            raise ScreenUnavailable(message) from e
        except Exception as e:
            message = f"{type(e).__name__}: {e}"
            with self._cond:
                self._starting.discard(device_id)
                if self._sessions.get(device_id) is session:
                    self._sessions.pop(device_id, None)
                self._errors[device_id] = (time.monotonic(), message)
                self._cond.notify_all()
            raise ScreenUnavailable(message) from e
        meta = dict(meta or {})
        normalized = {
            "device_id": device_id,
            "codec": str(meta.get("codec") or "avc1.42E01E"),
            "width": int(meta.get("width") or 0),
            "height": int(meta.get("height") or 0),
            "fps": meta.get("fps", self.max_fps),
        }
        with self._cond:
            session.meta = normalized
            session.last_activity = time.monotonic()
            self._starting.discard(device_id)
            self._cond.notify_all()

    def _add_subscriber(self, session: _ScreenSession) -> ScreenSubscriber:
        subscriber = ScreenSubscriber(
            id=uuid.uuid4().hex,
            queue=queue.Queue(maxsize=self.max_queue))
        session.subscribers.add(subscriber)
        session.last_activity = time.monotonic()
        if session.latest_keyframe is not None:
            subscriber.ready = True
            self._enqueue(subscriber, dict(session.latest_keyframe))
        return subscriber

    def _enqueue(self, subscriber: ScreenSubscriber, item: dict) -> None:
        try:
            subscriber.queue.put_nowait(item)
        except queue.Full:
            try:
                subscriber.queue.get_nowait()
            except queue.Empty:
                pass
            try:
                subscriber.queue.put_nowait(item)
            except queue.Full:
                pass

    def touch(self, subscriber: ScreenSubscriber) -> None:
        subscriber.last_seen = time.monotonic()

    def unsubscribe(self, device_id: str, subscriber: ScreenSubscriber
                    ) -> None:
        stop_info = None
        with self._cond:
            session = self._sessions.get(device_id)
            if session is None:
                return
            session.subscribers.discard(subscriber)
            if not session.subscribers and not session.ending:
                session.ending = True
                self._sessions.pop(device_id, None)
                stop_info = (session.agent_id, device_id)
                self._cond.notify_all()
        if stop_info is not None:
            agent_id, target_id = stop_info
            self._stop_agent_session(agent_id, target_id)

    def _stop_agent_session(self, agent_id: str, device_id: str) -> None:
        try:
            if self.server.is_connected(agent_id):
                self.server.stop_screen(agent_id, device_id, timeout=4.0)
        except Exception as e:
            log.debug("停止实时屏幕会话失败: %s", e)

    # ------------------------------------------------------------ 代理事件
    def _on_agent_event(self, agent_id: str, kind: str, payload: dict) -> None:
        device_id = payload.get("device_id")
        if not isinstance(device_id, str):
            return
        with self._cond:
            session = self._sessions.get(device_id)
            if session is None or session.agent_id != agent_id:
                return
            now = time.monotonic()
            session.last_activity = now
            if kind == "screen_frame":
                frame = {
                    "type": "frame",
                    "keyframe": bool(payload.get("keyframe")),
                    "pts": payload.get("pts", 0),
                    "data": payload.get("data", ""),
                }
                if frame["keyframe"]:
                    session.latest_keyframe = frame
                for subscriber in list(session.subscribers):
                    if subscriber.ready:
                        self._enqueue(subscriber, dict(frame))
                    elif frame["keyframe"]:
                        subscriber.ready = True
                        self._enqueue(subscriber, dict(frame))
            elif kind == "screen_end":
                error = str(payload.get("error") or "")
                end = {"type": "end", "error": error}
                for subscriber in list(session.subscribers):
                    self._enqueue(subscriber, dict(end))
                session.ending = True
                self._sessions.pop(device_id, None)
                self._cond.notify_all()

    # ------------------------------------------------------------ 空闲清理
    def reap_idle(self, now: float | None = None) -> int:
        current = time.monotonic() if now is None else float(now)
        to_stop: list[tuple[str, str]] = []
        with self._cond:
            for device_id, session in list(self._sessions.items()):
                if session.meta is None:
                    continue
                if session.subscribers:
                    last = max(sub.last_seen for sub in session.subscribers)
                else:
                    last = session.last_activity
                if current - last <= self.idle_timeout:
                    continue
                session.ending = True
                for subscriber in list(session.subscribers):
                    self._enqueue(subscriber, {
                        "type": "end", "error": "观看会话空闲超时"})
                self._sessions.pop(device_id, None)
                to_stop.append((session.agent_id, device_id))
        for agent_id, device_id in to_stop:
            self._stop_agent_session(agent_id, device_id)
        return len(to_stop)

    def _reaper_loop(self) -> None:
        interval = max(0.2, min(1.0, self.idle_timeout / 4.0))
        while not self._stop.wait(interval):
            try:
                self.reap_idle()
            except Exception:
                log.exception("实时屏幕空闲检查异常")

    def shutdown(self) -> None:
        self._stop.set()
        with self._cond:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            for session in sessions:
                session.ending = True
                for subscriber in list(session.subscribers):
                    self._enqueue(subscriber, {
                        "type": "end", "error": "控制面正在停止"})
            self._cond.notify_all()
        for session in sessions:
            self._stop_agent_session(session.agent_id, session.device_id)

    def active_sessions(self) -> list[str]:
        with self._cond:
            return [device for device, session in self._sessions.items()
                    if session.meta is not None]
