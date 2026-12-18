# -*- coding: utf-8 -*-
"""任务编排配置：加载、随机参数解析与执行计划。

配置文件支持 ``.toml``（推荐，可写注释）与 ``.json``。示例见
``configs/daily.toml``。

参数值除普通字面量外，还支持随机表达式（每轮开始重新抽样）：

====================  ==========================================
``random(10, 20)``    10~20 的随机整数（含端点）；含小数则为浮点
``random(10-20)``     同上，连字符写法
``randint(10, 20)``   强制随机整数
``uniform(1.5, 2.5)`` 随机浮点数
``choice(1, 2, 3)``   从候选值中随机选一个（支持中文字符串）
``{random = [10, 20]}`` 表达式对象写法（JSON/TOML 均可）
====================  ==========================================

设计要点：

- 配置里的参数原样保存，**每轮执行时重新解析**，所以 ``max_videos`` 这类
  数量参数每轮都会重新抽取，避免每轮动作完全一致；
- 加载阶段会校验任务键、参数名与表达式语法/区间，错误在连设备之前暴露；
- 轮数 ``rounds = 0`` 表示无限循环，Ctrl+C 停止。
"""
from __future__ import annotations

import ast
import hashlib
import json
import random
import re
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .apps.registry import DEFAULT_APP_KEY, UnknownAppError, get_app
from .runtime.recovery import RecoverySettings
from .tasks.base import BaseTask
from .tasks.registry import build_task, resolve_task_key

# 顶层允许的键；出现其它键通常意味着拼写错误，加载时报错而不是静默忽略
_TOP_LEVEL_KEYS = {
    "version", "name", "description",
    "rounds", "round_interval", "task_interval", "tasks",
    "default_app", "app_grouping", "app_switch_interval",
    "state_key", "day_reset_hour", "resume", "logging", "recovery",
}
_ITEM_KEYS = {"task", "enabled", "params", "app", "id"}
_APP_GROUPINGS = ("consecutive", "by_app", "none")
_RESUME_KEYS = {"enabled", "state_dir", "verify_done", "max_attempts"}
_LOGGING_KEYS = {
    "dir", "level", "console", "file", "jsonl",
    "max_bytes", "backup_count", "keep_days", "log_tail_lines",
    "screenshot_on_error",
}
_RECOVERY_KEYS = {
    "io_timeout", "progress_timeout", "max_recoveries", "incident_dir",
    "capture_on_start_end", "screenshot_on_error", "keep_days",
    "restart_first",
}
_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

_FUNC_RE = re.compile(r"^\s*([A-Za-z_][\w]*)\s*\((.*)\)\s*$", re.S)
_EXPR_PREFIX_RE = re.compile(r"^\s*(random|randint|uniform|choice)\s*\(",
                             re.I)
_RANGE_RE = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*[-~]\s*(-?\d+(?:\.\d+)?)\s*$")
_INT_RE = re.compile(r"^-?\d+$")
_EXPR_TYPES = ("random", "randint", "uniform", "choice")


class PlanError(ValueError):
    """配置文件格式或参数错误。"""


# ---------------------------------------------------------------- 随机表达式
def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _number(token: Any) -> int | float:
    """把表达式参数转成数字；保留 int/float 区别。"""
    if _is_number(token):
        return token
    if isinstance(token, str):
        text = token.strip()
        if _INT_RE.match(text):
            return int(text)
        try:
            return float(text)
        except ValueError:
            pass
    raise PlanError(f"需要数字，得到: {token!r}")


def _split_args(text: str) -> list[str]:
    """按顶层逗号拆分函数参数，忽略引号与括号内的逗号。"""
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    depth = 0
    for ch in text:
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if quote is not None or depth != 0:
        raise PlanError(f"表达式括号/引号不匹配: {text!r}")
    if buf or text.strip():
        parts.append("".join(buf))
    return [p.strip() for p in parts]


def _parse_arg(token: str) -> Any:
    """优先按 Python 字面量解析；否则当作未加引号的字符串。"""
    token = token.strip()
    if not token:
        raise PlanError("表达式参数不能为空")
    try:
        return ast.literal_eval(token)
    except (ValueError, SyntaxError):
        return token


def _random_number(name: str, lo: Any, hi: Any) -> int | float:
    lo, hi = _number(lo), _number(hi)
    if lo > hi:
        raise PlanError(f"{name}({lo}, {hi}) 区间下限大于上限")
    if name == "randint":
        if not (isinstance(lo, int) and isinstance(hi, int)):
            raise PlanError(f"randint 需要整数区间，得到 ({lo}, {hi})")
        return random.randint(lo, hi)
    if name == "uniform":
        return random.uniform(float(lo), float(hi))
    # random：两端都是整数时返回整数（含端点），否则返回浮点数
    if isinstance(lo, int) and isinstance(hi, int):
        return random.randint(lo, hi)
    return random.uniform(float(lo), float(hi))


def _call_expression(name: str, args_text: str, source: str) -> Any:
    name = name.lower()
    if name not in _EXPR_TYPES:
        raise PlanError(
            f"未知随机表达式 {source!r}；支持 random / randint / uniform / choice")

    args = [_parse_arg(p) for p in _split_args(args_text)]

    if name == "choice":
        if not args:
            raise PlanError(f"choice(...) 至少需要一个候选值: {source!r}")
        return random.choice(args)

    # 支持 random(10-20) / random(1.5~2.5)
    if len(args) == 1:
        m = _RANGE_RE.match(str(args[0]))
        if not m:
            raise PlanError(
                f"{name} 需要两个参数或区间写法，例如 {name}(10, 20) / "
                f"{name}(10-20)，得到: {source!r}")
        args = [m.group(1), m.group(2)]
    if len(args) != 2:
        raise PlanError(f"{name} 需要两个参数，得到: {source!r}")
    return _random_number(name, args[0], args[1])


def _mapping_expression(value: Mapping, source: str) -> Any:
    if len(value) != 1:
        raise PlanError(
            f"表达式对象必须只有一个键，例如 {{random = [10, 20]}}，"
            f"得到: {dict(value)!r}")
    name, arg = next(iter(value.items()))
    name = str(name).lower()
    if name not in _EXPR_TYPES:
        raise PlanError(
            f"未知表达式键 {name!r}（{source}）；"
            f"支持 random / randint / uniform / choice")
    if name == "choice":
        if not isinstance(arg, (list, tuple)) or not arg:
            raise PlanError(f"choice 需要非空数组，例如 {{choice = [1, 2]}}")
        return random.choice(list(arg))
    if isinstance(arg, Mapping):
        if "min" not in arg or "max" not in arg:
            raise PlanError(f"{name} 对象需要 min/max，例如 "
                            f"{{random = {{min = 10, max = 20}}}}")
        lo, hi = arg["min"], arg["max"]
    elif isinstance(arg, (list, tuple)) and len(arg) == 2:
        lo, hi = arg
    else:
        raise PlanError(f"{name} 需要 [min, max] 或 {{min=..., max=...}}")
    return _random_number(name, lo, hi)


def resolve_value(value: Any) -> Any:
    """解析一个字面量或随机表达式，返回本次抽样结果。

    字符串若不是函数形式则原样返回；列表会逐项解析，便于将来扩展
    列表参数里的随机元素。
    """
    if isinstance(value, Mapping):
        return _mapping_expression(value, repr(dict(value)))
    if isinstance(value, str):
        m = _FUNC_RE.match(value)
        if m:
            return _call_expression(m.group(1), m.group(2), value)
        if _EXPR_PREFIX_RE.match(value):
            raise PlanError(f"随机表达式格式错误（括号不匹配？）: {value!r}")
        return value
    if isinstance(value, list):
        return [resolve_value(item) for item in value]
    return value


# ---------------------------------------------------------------- 执行计划
@dataclass(frozen=True)
class ResumeSettings:
    enabled: bool = True
    state_dir: str = "state"
    verify_done: bool = True
    max_attempts: int = 2


@dataclass(frozen=True)
class LoggingSettings:
    dir: str = "logs"
    level: str = "INFO"
    console: bool = True
    file: bool = True
    jsonl: bool = True
    max_bytes: int = 10_000_000
    backup_count: int = 10
    keep_days: int = 14
    log_tail_lines: int = 500
    screenshot_on_error: bool = True


@dataclass
class PlanItem:
    """配置中的一项任务。"""

    key: str
    params: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    app: str = DEFAULT_APP_KEY
    item_id: str = ""         # 稳定断点键；未写 id 时自动生成
    index: int = 0            # 在原配置中的 1-based 序号（日志用）

    def resolved_params(self) -> dict[str, Any]:
        return {name: resolve_value(value) for name, value in self.params.items()}

    def build(self) -> BaseTask:
        return build_task(self.key, self.resolved_params(),
                          specs=get_app(self.app).tasks)


@dataclass
class TaskPlan:
    """一次编排配置。任务参数在每轮执行时才抽样。"""

    source: str
    items: list[PlanItem]
    rounds: int = 1
    round_interval: Any = 0
    task_interval: Any = 0
    name: str = ""
    default_app: str = DEFAULT_APP_KEY
    app_grouping: str = "consecutive"
    app_switch_interval: Any = 0
    state_key: str = ""
    day_reset_hour: int = 0
    resume: ResumeSettings = field(default_factory=ResumeSettings)
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    recovery: RecoverySettings = field(default_factory=RecoverySettings)

    def enabled_items(self) -> list[PlanItem]:
        return [item for item in self.items if item.enabled]

    def filter_apps(self, apps) -> None:
        """只保留指定应用的条目（多设备的 apps 过滤）。"""
        allowed = set(apps)
        self.items = [item for item in self.items if item.app in allowed]

    def round_pause_seconds(self) -> float:
        return _as_seconds(resolve_value(self.round_interval), "round_interval")

    def task_pause_seconds(self) -> float:
        return _as_seconds(resolve_value(self.task_interval), "task_interval")

    def app_switch_pause_seconds(self) -> float:
        return _as_seconds(resolve_value(self.app_switch_interval),
                           "app_switch_interval")

    def app_blocks(self) -> list[tuple[str, list[PlanItem]]]:
        """按 app_grouping 把启用的任务分成应用块。

        - consecutive：相邻同应用合并（默认，尊重配置顺序）；
        - by_app：同一应用聚在一起，块顺序按首次出现；
        - none：每项单独一块（调试用，会频繁切换应用）。
        """
        items = self.enabled_items()
        if self.app_grouping == "none":
            return [(item.app, [item]) for item in items]

        if self.app_grouping == "by_app":
            order: list[str] = []
            for item in items:
                if item.app not in order:
                    order.append(item.app)
            return [(app, [item for item in items if item.app == app])
                    for app in order]

        blocks: list[tuple[str, list[PlanItem]]] = []
        for item in items:
            if blocks and blocks[-1][0] == item.app:
                blocks[-1][1].append(item)
            else:
                blocks.append((item.app, [item]))
        return blocks


def _as_seconds(value: Any, field_name: str) -> float:
    if not _is_number(value):
        raise PlanError(f"{field_name} 必须是数字或随机表达式，得到: {value!r}")
    seconds = float(value)
    if seconds < 0:
        raise PlanError(f"{field_name} 不能为负数: {seconds}")
    return seconds


def _as_rounds(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PlanError(f"rounds 必须是 >= 0 的整数（0 = 无限循环），得到: {value!r}")
    return value


def _as_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise PlanError(f"{name} 必须是 true/false，得到: {value!r}")
    return value


def _as_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PlanError(f"{name} 必须是非空字符串，得到: {value!r}")
    return value.strip()


def _as_int(value: Any, name: str, minimum: int | None = None,
            maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PlanError(f"{name} 必须是整数，得到: {value!r}")
    if minimum is not None and value < minimum:
        raise PlanError(f"{name} 不能小于 {minimum}，得到: {value}")
    if maximum is not None and value > maximum:
        raise PlanError(f"{name} 不能大于 {maximum}，得到: {value}")
    return value


def _parse_resume(raw: Any) -> ResumeSettings:
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise PlanError("resume 必须是对象/表")
    unknown = sorted(set(raw) - _RESUME_KEYS)
    if unknown:
        raise PlanError(
            f"resume 包含未知键 {', '.join(unknown)}；"
            f"可用键: {', '.join(sorted(_RESUME_KEYS))}")
    return ResumeSettings(
        enabled=_as_bool(raw.get("enabled", True), "resume.enabled"),
        state_dir=_as_text(raw.get("state_dir", "state"), "resume.state_dir"),
        verify_done=_as_bool(raw.get("verify_done", True),
                             "resume.verify_done"),
        max_attempts=_as_int(raw.get("max_attempts", 2),
                             "resume.max_attempts", minimum=1),
    )


def _parse_logging(raw: Any) -> LoggingSettings:
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise PlanError("logging 必须是对象/表")
    unknown = sorted(set(raw) - _LOGGING_KEYS)
    if unknown:
        raise PlanError(
            f"logging 包含未知键 {', '.join(unknown)}；"
            f"可用键: {', '.join(sorted(_LOGGING_KEYS))}")

    level = raw.get("level", "INFO")
    if not isinstance(level, str) or level.upper() not in _LOG_LEVELS:
        raise PlanError(
            f"logging.level 必须是 {' / '.join(_LOG_LEVELS)}，"
            f"得到: {level!r}")

    return LoggingSettings(
        dir=_as_text(raw.get("dir", "logs"), "logging.dir"),
        level=level.upper(),
        console=_as_bool(raw.get("console", True), "logging.console"),
        file=_as_bool(raw.get("file", True), "logging.file"),
        jsonl=_as_bool(raw.get("jsonl", True), "logging.jsonl"),
        max_bytes=_as_int(raw.get("max_bytes", 10_000_000),
                          "logging.max_bytes", minimum=0),
        backup_count=_as_int(raw.get("backup_count", 10),
                             "logging.backup_count", minimum=0),
        keep_days=_as_int(raw.get("keep_days", 14),
                          "logging.keep_days", minimum=0),
        log_tail_lines=_as_int(raw.get("log_tail_lines", 500),
                               "logging.log_tail_lines", minimum=1),
        screenshot_on_error=_as_bool(
            raw.get("screenshot_on_error", True),
            "logging.screenshot_on_error"),
    )


def _as_float(value: Any, name: str, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanError(f"{name} 必须是数字，得到: {value!r}")
    result = float(value)
    if minimum is not None and result < minimum:
        raise PlanError(f"{name} 不能小于 {minimum}，得到: {result}")
    return result


def _parse_recovery(raw: Any) -> RecoverySettings:
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise PlanError("recovery 必须是对象/表")
    unknown = sorted(set(raw) - _RECOVERY_KEYS)
    if unknown:
        raise PlanError(
            f"recovery 包含未知键 {', '.join(unknown)}；"
            f"可用键: {', '.join(sorted(_RECOVERY_KEYS))}")
    return RecoverySettings(
        io_timeout=_as_float(raw.get("io_timeout", 120.0),
                             "recovery.io_timeout", minimum=0.1),
        progress_timeout=_as_float(raw.get("progress_timeout", 600.0),
                                   "recovery.progress_timeout", minimum=0.1),
        max_recoveries=_as_int(raw.get("max_recoveries", 3),
                               "recovery.max_recoveries", minimum=0),
        incident_dir=_as_text(raw.get("incident_dir", "debug/incidents"),
                              "recovery.incident_dir"),
        capture_on_start_end=_as_bool(
            raw.get("capture_on_start_end", False),
            "recovery.capture_on_start_end"),
        screenshot_on_error=_as_bool(
            raw.get("screenshot_on_error", True),
            "recovery.screenshot_on_error"),
        keep_days=_as_int(raw.get("keep_days", 14),
                          "recovery.keep_days", minimum=0),
        restart_first=_as_bool(raw.get("restart_first", True),
                               "recovery.restart_first"),
    )


def _parse_item(raw: Mapping, index: int, default_app: str) -> PlanItem:
    where = f"tasks[{index}]"
    if not isinstance(raw, Mapping):
        raise PlanError(f"{where} 必须是对象/表，得到: {type(raw).__name__}")

    unknown = sorted(set(raw) - _ITEM_KEYS)
    if unknown:
        raise PlanError(
            f"{where} 包含未知键 {', '.join(unknown)}；"
            f"可用键: {', '.join(sorted(_ITEM_KEYS))}")

    app_name = raw.get("app", default_app)
    if not isinstance(app_name, str) or not app_name.strip():
        raise PlanError(f"{where}.app 必须是非空字符串")
    try:
        app = get_app(app_name)
    except UnknownAppError as e:
        raise PlanError(f"{where}.app {e}") from e

    task_name = raw.get("task")
    if not isinstance(task_name, str) or not task_name.strip():
        raise PlanError(f"{where}.task 必须是非空字符串")
    key = resolve_task_key(task_name, app.tasks)
    if key is None:
        raise PlanError(
            f"{where}.task 应用 {app.key} 未知任务 {task_name!r}；"
            f"可用任务: {', '.join(app.tasks)}")

    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise PlanError(f"{where}.enabled 必须是 true/false")

    raw_id = raw.get("id", "")
    if raw_id is None:
        raw_id = ""
    if not isinstance(raw_id, str):
        raise PlanError(f"{where}.id 必须是字符串")
    raw_id = raw_id.strip()
    item_id = raw_id or f"{app.key}:{key}:{index + 1}"

    params = raw.get("params", {})
    if not isinstance(params, Mapping):
        raise PlanError(f"{where}.params 必须是对象/表")

    allowed = app.tasks[key].param_names()
    unknown = sorted(set(params) - set(allowed))
    if unknown:
        raise PlanError(
            f"{where} 任务 {key} 不支持参数 {', '.join(unknown)}；"
            f"可用参数: {', '.join(allowed) if allowed else '（无）'}")

    # 加载阶段就把每个表达式抽样一次：语法错误、区间写反能尽早暴露
    item = PlanItem(key=key, params=dict(params), enabled=enabled,
                    app=app.key, item_id=item_id, index=index + 1)
    try:
        item.resolved_params()
    except PlanError as e:
        raise PlanError(f"{where} 参数错误: {e}") from e
    return item


def plan_from_dict(raw: Mapping, source: str = "<memory>") -> TaskPlan:
    """从已解析的配置字典构建 TaskPlan（供文件加载和测试使用）。"""
    if not isinstance(raw, Mapping):
        raise PlanError(f"配置文件顶层必须是对象/表，得到: {type(raw).__name__}")

    unknown = sorted(set(raw) - _TOP_LEVEL_KEYS)
    if unknown:
        raise PlanError(
            f"未知顶层配置 {', '.join(unknown)}；"
            f"可用配置: {', '.join(sorted(_TOP_LEVEL_KEYS))}")

    version = raw.get("version", 1)
    if (isinstance(version, bool) or not isinstance(version, int)
            or version not in (1, 2)):
        raise PlanError(f"不支持的配置版本 {version!r}（当前支持 1 和 2）")

    default_app_name = raw.get("default_app", DEFAULT_APP_KEY)
    if not isinstance(default_app_name, str) or not default_app_name.strip():
        raise PlanError("default_app 必须是非空字符串")
    try:
        default_app = get_app(default_app_name)
    except UnknownAppError as e:
        raise PlanError(f"配置错误 default_app: {e}") from e

    app_grouping = raw.get("app_grouping", "consecutive")
    if app_grouping not in _APP_GROUPINGS:
        raise PlanError(
            f"app_grouping 必须是 {' / '.join(_APP_GROUPINGS)}，"
            f"得到: {app_grouping!r}")

    state_key = raw.get("state_key", "")
    if state_key is None:
        state_key = ""
    if not isinstance(state_key, str):
        raise PlanError("state_key 必须是字符串")
    state_key = (state_key.strip()
                 or str(raw.get("name", "") or "").strip()
                 or Path(source).stem)
    if not state_key:
        raise PlanError("state_key 不能为空（可设置 name 或 state_key）")

    day_reset_hour = _as_int(raw.get("day_reset_hour", 0),
                             "day_reset_hour", minimum=0, maximum=23)
    try:
        resume = _parse_resume(raw.get("resume", {}))
        logging_cfg = _parse_logging(raw.get("logging", {}))
        recovery = _parse_recovery(raw.get("recovery", {}))
    except PlanError as e:
        raise PlanError(f"配置错误: {e}") from e

    try:
        rounds = _as_rounds(resolve_value(raw.get("rounds", 1)))
    except PlanError as e:
        raise PlanError(f"配置错误: {e}") from e

    for field_name in ("round_interval", "task_interval",
                       "app_switch_interval"):
        try:
            _as_seconds(resolve_value(raw.get(field_name, 0)), field_name)
        except PlanError as e:
            raise PlanError(f"配置错误: {e}") from e

    tasks_raw = raw.get("tasks")
    if not isinstance(tasks_raw, (list, tuple)) or not tasks_raw:
        raise PlanError("tasks 必须是非空数组/表列表，例如 [[tasks]]")

    items = [_parse_item(item, i, default_app.key)
             for i, item in enumerate(tasks_raw)]

    duplicates = sorted(key for key, count in
                        Counter(item.item_id for item in items).items()
                        if count > 1)
    if duplicates:
        raise PlanError(f"tasks 中 id 重复: {', '.join(duplicates)}")

    return TaskPlan(
        source=source,
        items=items,
        rounds=rounds,
        round_interval=raw.get("round_interval", 0),
        task_interval=raw.get("task_interval", 0),
        name=str(raw.get("name", "") or ""),
        default_app=default_app.key,
        app_grouping=app_grouping,
        app_switch_interval=raw.get("app_switch_interval", 0),
        state_key=state_key,
        day_reset_hour=day_reset_hour,
        resume=resume,
        logging=logging_cfg,
        recovery=recovery,
    )


def load_plan(path: str | Path) -> TaskPlan:
    """读取 .toml / .json 配置文件并校验，返回 TaskPlan。"""
    plan_path = Path(path)
    try:
        text = plan_path.read_text(encoding="utf-8-sig")
    except OSError as e:
        raise PlanError(f"无法读取配置文件 {plan_path}: {e}") from e

    suffix = plan_path.suffix.lower()
    try:
        if suffix == ".toml":
            raw = tomllib.loads(text)
        elif suffix == ".json":
            raw = json.loads(text)
        else:
            raise PlanError(
                f"不支持的配置文件类型 {suffix or '(无扩展名)'}；"
                f"请使用 .toml 或 .json")
    except PlanError:
        raise
    except (tomllib.TOMLDecodeError, json.JSONDecodeError) as e:
        raise PlanError(f"配置文件 {plan_path} 解析失败: {e}") from e

    return plan_from_dict(raw, source=str(plan_path))


def plan_fingerprint(path: str | Path) -> str:
    """配置文件的 SHA-256；文件读不到时返回空串。"""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""


def render_params(params: Mapping[str, Any]) -> str:
    """把抽样后的参数渲染成一行日志；浮点只保留 4 位有效数字。"""
    def fmt(value: Any) -> str:
        if isinstance(value, float):
            return f"{value:.4g}"
        return repr(value)

    return ", ".join(f"{key}={fmt(value)}" for key, value in params.items())


def format_plan(plan: TaskPlan, max_sample_rounds: int = 5) -> str:
    """把计划渲染成适合 --dry-run 查看的文本（会实际抽样一次作展示）。"""
    lines = [f"配置文件: {plan.source}"]
    if plan.name:
        lines.append(f"方案名称: {plan.name}")
    if plan.rounds == 0:
        lines.append("循环轮数: 无限（Ctrl+C 停止）")
        sample_rounds = 1
    else:
        lines.append(f"循环轮数: {plan.rounds}")
        sample_rounds = min(plan.rounds, max_sample_rounds)

    lines.append(f"轮次间隔: {plan.round_interval!r} 秒")
    lines.append(f"任务间隔: {plan.task_interval!r} 秒")
    lines.append(f"默认应用: {plan.default_app}")
    if plan.app_grouping != "consecutive":
        lines.append(f"应用分组: {plan.app_grouping}")
    if plan.app_switch_interval:
        lines.append(f"应用切换间隔: {plan.app_switch_interval!r} 秒")
    lines.append(f"断点续跑: {'开' if plan.resume.enabled else '关'}"
                 f"（state_key={plan.state_key}，按自然日）")
    lines.append(f"日志目录: {plan.logging.dir}（{plan.logging.level}）")
    lines.append(f"卡死恢复: io={plan.recovery.io_timeout:g}s, "
                 f"progress={plan.recovery.progress_timeout:g}s, "
                 f"max={plan.recovery.max_recoveries}")
    lines.append("")
    if plan.rounds == 0:
        lines.append("以下为 1 轮示例（参数每轮重新抽样）：")
    elif plan.rounds > sample_rounds:
        lines.append(f"以下为前 {sample_rounds} 轮示例（参数每轮重新抽样）：")

    total = plan.rounds or "∞"
    for round_no in range(1, sample_rounds + 1):
        lines.append(f"第 {round_no}/{total} 轮:")
        for index, item in enumerate(plan.items, 1):
            app = get_app(item.app)
            spec = app.tasks[item.key]
            prefix = (f"  {index}. [{app.key}/{item.key}] {spec.label}"
                      f"  id={item.item_id}")
            if not item.enabled:
                lines.append(f"{prefix}  （已禁用，跳过）")
                continue
            params = item.resolved_params()
            try:
                build_task(item.key, params, specs=app.tasks)
            except Exception as e:
                lines.append(f"{prefix}  （参数错误: {e}）")
                continue
            if params:
                lines.append(f"{prefix}  {render_params(params)}")
            else:
                lines.append(prefix)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
