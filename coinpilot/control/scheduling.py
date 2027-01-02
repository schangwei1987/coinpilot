# -*- coding: utf-8 -*-
"""Cron 计算、时区处理和定时调度器。"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from .store import ControlError, InvalidTransition, NotFoundError
from .tz import get_timezone, local_to_utc

log = logging.getLogger(__name__)

_FIELD_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_FIELD_RE = re.compile(r"^\*|\d")
_ON_TIME_TOLERANCE_SECONDS = 2.0
_MAX_DUE_PER_TICK = 500
# 一条定时规则最多包含的时间点数与单行长度上限：多行 cron 是纯文本，不设
# 上限时粘贴一大段会拖慢每 0.5 秒一次的调度 tick。
MAX_CRON_ENTRIES = 20
MAX_CRON_LINE = 120


class ScheduleRuleError(ControlError):
    """Cron 表达式或时区无效。"""


@dataclass(frozen=True)
class CronSpec:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    dom_wildcard: bool
    dow_wildcard: bool


def _parse_field(raw: str, low: int, high: int, *, is_dow: bool = False
                 ) -> set[int]:
    text = raw.strip()
    if not text:
        raise ScheduleRuleError("cron 字段不能为空")
    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ScheduleRuleError(f"cron 字段格式错误: {raw!r}")
        step = 1
        base = part
        if "/" in part:
            base, step_text = part.split("/", 1)
            if not step_text.isdigit() or int(step_text) <= 0:
                raise ScheduleRuleError(f"cron 步长无效: {part!r}")
            step = int(step_text)
        if base == "*":
            start, end = low, high
        elif "-" in base:
            start_text, end_text = base.split("-", 1)
            if not start_text.isdigit() or not end_text.isdigit():
                raise ScheduleRuleError(f"cron 范围无效: {part!r}")
            start, end = int(start_text), int(end_text)
            if "/" in part and start > end:
                raise ScheduleRuleError(f"cron 范围无效: {part!r}")
        elif base.isdigit():
            start = int(base)
            end = high if "/" in part else start
        else:
            raise ScheduleRuleError(f"cron 字段格式错误: {part!r}")
        if start < low or end > high or start > end:
            raise ScheduleRuleError(
                f"cron 数值超出范围 {low}-{high}: {part!r}")
        for value in range(start, end + 1, step):
            if is_dow and value == 7:
                values.add(0)
            else:
                values.add(value)
    return values


@lru_cache(maxsize=128)
def parse_cron(text: str) -> CronSpec:
    if not isinstance(text, str):
        raise ScheduleRuleError("cron 必须是字符串")
    fields = text.split()
    if len(fields) != 5:
        raise ScheduleRuleError("cron 必须包含 5 个字段：分 时 日 月 周")
    parts = []
    for index, field in enumerate(fields):
        low, high = _FIELD_BOUNDS[index]
        parts.append(_parse_field(field, low, high, is_dow=(index == 4)))
    return CronSpec(
        minutes=frozenset(parts[0]), hours=frozenset(parts[1]),
        days=frozenset(parts[2]), months=frozenset(parts[3]),
        weekdays=frozenset(parts[4]),
        dom_wildcard=fields[2].strip() in ("*", "*/1"),
        dow_wildcard=fields[4].strip() in ("*", "*/1"),
    )


def split_cron_entries(text) -> list[tuple[str, bool]]:
    """把多行 cron 文本拆成 ``(表达式, 是否启用)`` 列表。

    ``#`` 开头的行表示停用该时间点：一条规则的多个触发时间共用模板、目标和
    各项策略，但每个时间点可以单独停用。单行文本（旧数据）解析结果不变。
    """
    entries: list[tuple[str, bool]] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        enabled = True
        if line.startswith("#"):
            enabled = False
            line = line[1:].strip()
            if not line:
                continue
        entries.append((line, enabled))
    return entries


def serialize_cron_entries(entries) -> str:
    """把 ``(表达式, 是否启用)`` 或 ``{cron, enabled}`` 列表还原成多行文本。"""
    lines: list[str] = []
    for entry in entries or ():
        if isinstance(entry, dict):
            text = str(entry.get("cron") or "").strip()
            enabled = bool(entry.get("enabled", True))
        else:
            text, enabled = entry
            text = str(text or "").strip()
        if not text:
            continue
        lines.append(text if enabled else f"# {text}")
    return "\n".join(lines)


def validate_cron_entries(text) -> list[tuple[str, bool]]:
    """校验多行 cron：逐行解析，报错带行号；至少保留一个启用的时间点。"""
    entries = split_cron_entries(serialize_cron_entries(text)
                                 if isinstance(text, (list, tuple)) else text)
    if not entries:
        raise ScheduleRuleError("cron 不能为空")
    if len(entries) > MAX_CRON_ENTRIES:
        raise ScheduleRuleError(
            f"一条规则最多 {MAX_CRON_ENTRIES} 个时间点")
    multiple = len(entries) > 1
    enabled_count = 0
    for index, (line, enabled) in enumerate(entries, start=1):
        if len(line) > MAX_CRON_LINE:
            raise ScheduleRuleError(
                f"第 {index} 行 cron 过长（最多 {MAX_CRON_LINE} 字符）")
        try:
            parse_cron(line)
        except ScheduleRuleError as e:
            raise ScheduleRuleError(
                f"第 {index} 行 {e}" if multiple else str(e)) from e
        if enabled:
            enabled_count += 1
    if not enabled_count:
        raise ScheduleRuleError("至少需要启用一个时间点")
    return entries


def cron_specs(text) -> list[CronSpec]:
    """解析文本（或列表）中所有启用的表达式。"""
    entries = validate_cron_entries(text)
    return [parse_cron(line) for line, enabled in entries if enabled]


def _day_matches(spec: CronSpec, day) -> bool:
    dom_match = day.day in spec.days
    cron_dow = (day.weekday() + 1) % 7
    dow_match = cron_dow in spec.weekdays
    if spec.dom_wildcard and spec.dow_wildcard:
        return True
    if spec.dom_wildcard:
        return dow_match
    if spec.dow_wildcard:
        return dom_match
    return dom_match or dow_match


def _as_utc(value) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as e:
            raise ScheduleRuleError(f"时间格式错误: {value!r}") from e
    else:
        raise ScheduleRuleError(f"不支持的时间值: {value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def next_fire(cron: str | CronSpec, timezone_name: str, after=None
              ) -> datetime:
    """返回严格晚于 after 的下一次本地触发时间（带时区）。"""
    spec = cron if isinstance(cron, CronSpec) else parse_cron(cron)
    try:
        tz = get_timezone(timezone_name)
    except ValueError as e:
        raise ScheduleRuleError(str(e)) from e
    after_utc = _as_utc(after)
    local_after = after_utc.astimezone(tz)
    start = (local_after.replace(tzinfo=None, second=0, microsecond=0)
             + timedelta(minutes=1))
    start_date = start.date()
    for day_offset in range(0, 366 * 5 + 1):
        day = start_date + timedelta(days=day_offset)
        if day.month not in spec.months:
            continue
        if not _day_matches(spec, day):
            continue
        for hour in sorted(spec.hours):
            if day == start_date and hour < start.hour:
                continue
            for minute in sorted(spec.minutes):
                candidate = datetime(day.year, day.month, day.day, hour, minute)
                if candidate < start:
                    continue
                candidate_utc = local_to_utc(candidate, tz)
                if candidate_utc is None:
                    continue
                if candidate_utc > after_utc:
                    return candidate_utc.astimezone(tz)
    raise ScheduleRuleError("未来 5 年内没有符合 cron 的触发时间")


def _coerce_specs(crons) -> list[CronSpec]:
    """接受多行文本、``(表达式, 启用)`` 列表或已解析的 CronSpec 列表。"""
    if isinstance(crons, str):
        return cron_specs(crons)
    if not isinstance(crons, (list, tuple)):
        raise ScheduleRuleError("cron 必须是字符串或数组")
    if all(isinstance(item, CronSpec) for item in crons):
        if not crons:
            raise ScheduleRuleError("至少需要启用一个时间点")
        return list(crons)
    return cron_specs(crons)


def next_fire_many(crons, timezone_name: str, after=None) -> datetime:
    """返回所有启用时间点里最早的下一次触发（严格晚于 after）。"""
    return min(next_fire(spec, timezone_name, after)
               for spec in _coerce_specs(crons))


def preview_next(cron, timezone_name: str, count: int = 5,
                 after=None) -> list[datetime]:
    """按启用时间点合并后的后续 count 次触发（升序、同一时刻不重复）。"""
    count = max(1, min(20, int(count)))
    specs = _coerce_specs(cron)
    cursor = _as_utc(after)
    results: list[datetime] = []
    for _ in range(count):
        # next_fire 严格晚于游标，所以多个表达式命中同一时刻只返回一次。
        nxt = min(next_fire(spec, timezone_name, cursor) for spec in specs)
        results.append(nxt)
        cursor = nxt.astimezone(timezone.utc)
    return results


def validate_rule(cron, timezone_name: str, after=None) -> datetime:
    validate_cron_entries(cron)
    try:
        return next_fire_many(cron, timezone_name, after)
    except ScheduleRuleError:
        raise
    except Exception as e:
        raise ScheduleRuleError(str(e)) from e


def _utc_text(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _validate_target(store, target_type: str, target_id: str, *,
                     enabled: bool = True) -> None:
    if target_type == "device":
        if target_id:
            store.get_device(target_id)
    elif target_type == "group":
        if target_id:
            store.get_device_group(target_id)
    else:
        raise ControlError("target_type 只能是 device 或 group")
    if not target_id and enabled:
        raise ControlError("启用定时规则前请先选择目标设备或设备组")


def create_schedule(store, name: str, cron, timezone_name: str,
                    target_type: str, target_id: str, plan_snapshot,
                    *, now=None, **kwargs) -> dict:
    _validate_target(store, target_type, target_id,
                     enabled=bool(kwargs.get("enabled", True)))
    cron_text = serialize_cron_entries(validate_cron_entries(cron))
    following = validate_rule(cron_text, timezone_name, now)
    return store.create_schedule(
        name, cron_text, timezone_name, target_type, target_id, plan_snapshot,
        next_fire_at=_utc_text(following), now=now, **kwargs)


def update_schedule(store, schedule_id: str, *, now=None, **changes) -> dict:
    current = store.get_schedule(schedule_id)
    target_type = changes.get("target_type", current["target_type"])
    target_id = changes.get("target_id", current["target_id"])
    enabled = bool(changes.get("enabled", bool(current["enabled"])))
    _validate_target(store, target_type, target_id, enabled=enabled)
    cron = changes.get("cron", current["cron"])
    if "cron" in changes:
        cron = serialize_cron_entries(validate_cron_entries(cron))
        changes["cron"] = cron
    timezone_name = changes.get("timezone_name", current["timezone"])
    rule_changed = (
        cron != current["cron"]
        or timezone_name != current["timezone"]
        or bool(enabled) != bool(current["enabled"])
        or not current.get("next_fire_at")
    )
    if rule_changed:
        following = validate_rule(cron, timezone_name, now)
        changes["next_fire_at"] = _utc_text(following)
        changes["update_next_fire"] = True
    return store.update_schedule(
        schedule_id, now=now, **changes)


def preview_rule(cron: str, timezone_name: str, count: int = 5,
                 after=None) -> list[str]:
    return [item.isoformat() for item in
            preview_next(cron, timezone_name, count, after)]


class ScheduleScheduler:
    """周期计算到期触发并按规则写入触发记录和作业。"""

    def __init__(self, store, *, dispatcher=None, tick_interval: float = 0.5,
                 on_trigger=None):
        self.store = store
        self.dispatcher = dispatcher
        self.tick_interval = float(tick_interval)
        self.on_trigger = on_trigger
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> "ScheduleScheduler":
        if self._thread is not None and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="scheduler", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("定时调度循环异常")
            self._wake.wait(self.tick_interval)
            self._wake.clear()

    def _target_devices(self, schedule: dict) -> list[str]:
        if not schedule.get("target_id"):
            return []
        if schedule["target_type"] == "device":
            try:
                self.store.get_device(schedule["target_id"])
            except NotFoundError:
                return []
            return [schedule["target_id"]]
        return self.store.list_group_devices(schedule["target_id"])

    def _trigger(self, schedule: dict, due_utc: datetime, now: datetime,
                 *, skip_reason: str | None = None) -> int:
        devices = self._target_devices(schedule)
        if not devices:
            log.debug("定时规则 %s 没有目标设备", schedule["id"])
            return 0
        scheduled_for = due_utc.astimezone(timezone.utc).isoformat(
            timespec="milliseconds")
        try:
            results = self.store.trigger_schedule_for_devices(
                schedule["id"], scheduled_for, devices, now=now,
                skip_reason=skip_reason)
        except ControlError as e:
            log.warning("定时规则 %s 触发失败: %s", schedule["id"], e)
            return 0
        created = 0
        for result in results:
            if result.get("created"):
                created += 1
            if result.get("job") is not None and self.on_trigger is not None:
                try:
                    self.on_trigger(result["job"])
                except Exception:
                    log.exception("定时触发回调失败")
        return created

    def _process_schedule(self, schedule: dict, now_utc: datetime) -> int:
        specs = cron_specs(schedule["cron"])
        tz = get_timezone(schedule["timezone"])

        def following_after(after) -> datetime:
            return min(next_fire(spec, schedule["timezone"], after)
                       for spec in specs)

        next_fire_text = schedule.get("next_fire_at")
        if not next_fire_text:
            following = following_after(now_utc)
            self.store.set_schedule_next_fire(
                schedule["id"],
                following.astimezone(timezone.utc).isoformat(
                    timespec="milliseconds"),
                expected_updated_at=schedule["updated_at"])
            return 0
        cursor = _as_utc(next_fire_text)
        if cursor > now_utc:
            return 0

        due_list: list[datetime] = []
        while cursor <= now_utc and len(due_list) < _MAX_DUE_PER_TICK:
            due_list.append(cursor)
            cursor = following_after(cursor).astimezone(timezone.utc)

        actions: list[tuple[datetime, str | None]] = []
        missed: list[datetime] = []
        for due in due_list:
            late = (now_utc - due).total_seconds()
            if late <= _ON_TIME_TOLERANCE_SECONDS:
                actions.append((due, None))
            else:
                missed.append(due)
        if missed:
            policy = schedule["misfire_policy"]
            if policy == "latest":
                latest = missed[-1]
                grace = float(schedule["grace_seconds"] or 0)
                if grace > 0 and (now_utc - latest).total_seconds() <= grace:
                    for due in missed[:-1]:
                        actions.append((due, "misfire"))
                    actions.append((latest, None))
                else:
                    for due in missed:
                        actions.append((due, "misfire"))
            else:
                for due in missed:
                    actions.append((due, "misfire"))

        actions.sort(key=lambda item: item[0])
        created = 0
        for due, skip_reason in actions:
            created += self._trigger(
                schedule, due, now_utc, skip_reason=skip_reason)

        after = due_list[-1]
        following = following_after(after)
        next_text = following.astimezone(timezone.utc).isoformat(
            timespec="milliseconds")
        self.store.set_schedule_next_fire(
            schedule["id"], next_text,
            expected_updated_at=schedule["updated_at"])
        return created

    def tick(self, now=None) -> int:
        now_utc = _as_utc(now)
        triggered = 0
        schedules = self.store.list_schedules(enabled_only=True)
        for schedule in schedules:
            try:
                triggered += self._process_schedule(schedule, now_utc)
            except ScheduleRuleError as e:
                log.warning("定时规则 %s 无效: %s", schedule["id"], e)
            except Exception:
                log.exception("处理定时规则 %s 失败", schedule["id"])
        if triggered and self.dispatcher is not None:
            wake = getattr(self.dispatcher, "_wake", None)
            if wake is not None:
                wake.set()
        return triggered
