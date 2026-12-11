# -*- coding: utf-8 -*-
"""任务注册表：任务键、别名、构造与参数校验的唯一来源。

命令行 ``--tasks`` 与任务编排配置（``--config``）都通过这里查找/构造任务，
避免同一批 if/elif 在两处重复。新增任务只需：

1. 在 ``coinpilot/tasks/`` 添加任务类（构造函数参数即配置参数）；
2. 在下面的 ``TASK_SPECS`` 注册一行 ``TaskSpec``。

参数白名单由构造函数签名自动推导，配置文件里写错参数名会在加载阶段报错。
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .base import BaseTask
from .checkin_phone import CheckinPhoneTask
from .claim_chest import ClaimChestTask
from .watch_ad import WatchAdTask
from .watch_ad_video import WatchAdVideoTask
from .watch_continuous_ad import WatchContinuousAdTask
from .watch_hot_drama import WatchHotDramaTask
from .watch_novel import WatchNovelTask
from .watch_short_drama import WatchShortDramaTask
from .watch_video import WatchVideoTask


class TaskRegistryError(ValueError):
    """任务键未知、参数名未知等配置错误。"""


@dataclass(frozen=True)
class TaskSpec:
    key: str                       # 规范任务键，如 watch-video
    label: str                     # 中文名称（日志 / --list-tasks）
    factory: Callable[..., BaseTask]
    aliases: tuple[str, ...] = ()  # 额外别名（大小写不敏感）
    resume_policy: str = "auto"    # auto / checkpoint / always

    def __post_init__(self):
        if self.resume_policy not in ("auto", "checkpoint", "always"):
            raise TaskRegistryError(
                f"任务 {self.key} 的 resume_policy 非法: {self.resume_policy!r}；"
                f"可用值: auto / checkpoint / always")

    def param_names(self) -> tuple[str, ...]:
        """构造函数的参数名（不含 self），即配置文件可配置的参数。"""
        sig = inspect.signature(self.factory)
        return tuple(name for name in sig.parameters if name != "self")

    def build(self, params: Mapping[str, Any] | None = None) -> BaseTask:
        params = dict(params or {})
        allowed = self.param_names()
        unknown = sorted(set(params) - set(allowed))
        if unknown:
            raise TaskRegistryError(
                f"任务 {self.key} 不支持参数 {', '.join(unknown)}；"
                f"可用参数: {', '.join(allowed) if allowed else '（无）'}")
        return self.factory(**params)


TASK_SPECS: dict[str, TaskSpec] = {
    spec.key: spec for spec in (
        TaskSpec("watch-video", "看视频任务", WatchVideoTask,
                 aliases=("watch_video", "video", "看视频", "看视频任务"),
                 resume_policy="checkpoint"),
        TaskSpec("watch-ad", "看广告得金币", WatchAdTask,
                 aliases=("watch_ad", "ad", "看广告", "看广告得金币")),
        TaskSpec("watch-ad-video", "刷广告视频赚金币", WatchAdVideoTask,
                 aliases=("watch_ad_video", "ad-video", "刷广告视频",
                          "刷广告视频赚金币")),
        TaskSpec("watch-continuous-ad", "连续刷广告得金币", WatchContinuousAdTask,
                 aliases=("watch_continuous_ad", "continuous-ad", "连续刷广告",
                          "连续刷广告得金币")),
        TaskSpec("watch-short-drama", "看短剧领金币", WatchShortDramaTask,
                 aliases=("watch_short_drama", "short-drama", "短剧",
                          "看短剧", "看短剧领金币")),
        TaskSpec("watch-hot-drama", "看热门短剧得海量金币", WatchHotDramaTask,
                 aliases=("watch_hot_drama", "hot-drama", "热门短剧",
                          "看热门短剧", "看热门短剧得海量金币")),
        TaskSpec("checkin-phone", "连续打卡白拿新款手机", CheckinPhoneTask,
                 aliases=("checkin_phone", "checkin", "打卡",
                          "连续打卡", "打卡白拿新款手机",
                          "连续打卡白拿新款手机")),
        TaskSpec("watch-novel", "看小说领金币", WatchNovelTask,
                 aliases=("watch_novel", "novel", "小说", "看小说",
                          "看小说领金币")),
        TaskSpec("claim-chest", "领取宝箱", ClaimChestTask,
                 aliases=("claim_chest", "chest", "宝箱", "领取宝箱"),
                 resume_policy="always"),
    )
}

TASK_LABELS = {key: spec.label for key, spec in TASK_SPECS.items()}


def build_aliases(specs: Mapping[str, TaskSpec]) -> dict[str, str]:
    """把任务键 / 中文名 / 别名统一映射到规范键。"""
    aliases: dict[str, str] = {}
    for key, spec in specs.items():
        for name in (key, spec.label, *spec.aliases):
            aliases[name.lower()] = key
    return aliases


TASK_ALIASES = build_aliases(TASK_SPECS)


def resolve_task_key(name: str,
                     specs: Mapping[str, TaskSpec] | None = None) -> str | None:
    """把任务键或别名解析成规范任务键；未知返回 None。"""
    if not isinstance(name, str):
        return None
    key = name.strip()
    if not key:
        return None
    table = TASK_ALIASES if specs is None else build_aliases(specs)
    return table.get(key.lower()) or table.get(key)


def parse_task_list(spec: str | None,
                    specs: Mapping[str, TaskSpec] | None = None) -> list[str]:
    """解析 ``--tasks``：逗号分隔的键/中文名；空或 all 表示全部。"""
    table = TASK_SPECS if specs is None else specs
    spec = (spec or "").strip()
    if not spec or spec.lower() == "all":
        return list(table)

    selected: list[str] = []
    for part in spec.replace("，", ",").split(","):
        raw = part.strip()
        if not raw:
            continue
        key = resolve_task_key(raw, table)
        if key is None:
            raise TaskRegistryError(
                f"未知任务: {raw}\n可用任务: {', '.join(table)}（或 all）")
        if key not in selected:
            selected.append(key)
    return selected


def build_task(key: str, params: Mapping[str, Any] | None = None,
               specs: Mapping[str, TaskSpec] | None = None) -> BaseTask:
    """按规范键构造任务实例；``specs`` 用于指定应用的任务表。"""
    table = TASK_SPECS if specs is None else specs
    spec = table.get(key)
    if spec is None:
        raise TaskRegistryError(
            f"未知任务: {key}；可用任务: {', '.join(table)}")
    return spec.build(params)
