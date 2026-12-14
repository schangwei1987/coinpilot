# -*- coding: utf-8 -*-
"""IANA 时区解析。

优先使用系统 zoneinfo 数据库（Linux 镜像安装 tzdata）；Windows 或缺少
时区数据的环境提供常用时区的内置规则，其中美国/欧洲时区包含夏令时规则。
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone, tzinfo


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


class _RuleTZ(tzinfo):
    def __init__(self, name: str, std_hours: float, dst_delta_hours: float,
                 start_rule: str, end_rule: str):
        self._name = name
        self._std = timedelta(hours=std_hours)
        self._dst = self._std + timedelta(hours=dst_delta_hours)
        self._start_rule = start_rule
        self._end_rule = end_rule
        self._cache: dict[int, tuple[datetime, datetime]] = {}

    def _transition_utc(self, year: int, rule: str) -> datetime:
        if rule == "us_start":
            day = _nth_weekday(year, 3, 6, 2)
            return datetime(year, 3, day.day, 2, 0) - self._std
        if rule == "us_end":
            day = _nth_weekday(year, 11, 6, 1)
            return datetime(year, 11, day.day, 2, 0) - self._dst
        if rule == "eu_start":
            day = _last_weekday(year, 3, 6)
            return datetime(year, 3, day.day, 1, 0)
        if rule == "eu_end":
            day = _last_weekday(year, 10, 6)
            return datetime(year, 10, day.day, 1, 0)
        raise ValueError(f"未知夏令时规则: {rule}")

    def _transitions(self, year: int) -> tuple[datetime, datetime]:
        if year not in self._cache:
            self._cache[year] = (
                self._transition_utc(year, self._start_rule),
                self._transition_utc(year, self._end_rule),
            )
        return self._cache[year]

    def _offset_for_utc(self, utc_naive: datetime) -> timedelta:
        start, end = self._transitions(utc_naive.year)
        return self._dst if start <= utc_naive < end else self._std

    def fromutc(self, dt: datetime) -> datetime:
        utc_naive = dt.replace(tzinfo=None)
        offset = self._offset_for_utc(utc_naive)
        local = utc_naive + offset
        fold = 1 if self._is_ambiguous(local, offset) else 0
        return local.replace(tzinfo=self, fold=fold)

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        if dt is None:
            return None
        local = dt.replace(tzinfo=None)
        valid: list[tuple[datetime, timedelta]] = []
        for offset in (self._std, self._dst):
            candidate_utc = local - offset
            if self._offset_for_utc(candidate_utc) == offset:
                valid.append((candidate_utc, offset))
        if len(valid) == 1:
            return valid[0][1]
        if len(valid) == 2:
            valid.sort(key=lambda item: item[0])
            return valid[0][1] if getattr(dt, "fold", 0) == 0 else valid[1][1]
        # 不存在的本地时间（夏令时开始跳过的时段）：fold=0 用旧偏移。
        return self._std if getattr(dt, "fold", 0) == 0 else self._dst

    def _is_ambiguous(self, local: datetime, offset: timedelta) -> bool:
        count = 0
        for candidate in (self._std, self._dst):
            utc = local - candidate
            if self._offset_for_utc(utc) == candidate:
                count += 1
        return count > 1 and offset == self._std

    def dst(self, dt: datetime | None) -> timedelta | None:
        if dt is None:
            return None
        offset = self.utcoffset(dt)
        return None if offset is None else offset - self._std

    def tzname(self, dt: datetime | None) -> str:
        if dt is None:
            return self._name
        return self._name

    def __repr__(self) -> str:
        return f"_RuleTZ({self._name!r})"


_FIXED = {
    "UTC": 0, "Etc/UTC": 0, "GMT": 0,
    "Asia/Shanghai": 8, "Asia/Chongqing": 8, "Asia/Harbin": 8,
    "Asia/Hong_Kong": 8, "Asia/Taipei": 8, "Asia/Singapore": 8,
    "Asia/Tokyo": 9, "Asia/Seoul": 9,
    "Asia/Kolkata": 5.5, "Asia/Bangkok": 7, "Asia/Dubai": 4,
}
_RULES = {
    "America/New_York": (-5, 1, "us_start", "us_end"),
    "America/Chicago": (-6, 1, "us_start", "us_end"),
    "America/Los_Angeles": (-8, 1, "us_start", "us_end"),
    "Europe/London": (0, 1, "eu_start", "eu_end"),
    "Europe/Berlin": (1, 1, "eu_start", "eu_end"),
    "Europe/Paris": (1, 1, "eu_start", "eu_end"),
}


def get_timezone(name: str):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("时区不能为空")
    key = name.strip()
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(key)
    except Exception:
        pass
    if key in _FIXED:
        return timezone(timedelta(hours=_FIXED[key]), key)
    if key in _RULES:
        std, delta, start, end = _RULES[key]
        return _RuleTZ(key, std, delta, start, end)
    raise ValueError(f"未知或不支持的时区: {key}")


def supported_fallback_timezones() -> list[str]:
    return sorted(set(_FIXED) | set(_RULES))


def local_to_utc(local_naive: datetime, tz) -> datetime | None:
    """把本地墙上时间转成 UTC；不存在的本地时间返回 None。"""
    valid: list[datetime] = []
    for fold in (0, 1):
        aware = local_naive.replace(tzinfo=tz, fold=fold)
        utc = aware.astimezone(timezone.utc)
        back = utc.astimezone(tz).replace(tzinfo=None)
        if back == local_naive:
            valid.append(utc)
    if not valid:
        return None
    return min(valid)
