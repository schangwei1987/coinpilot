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
import json
import random
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .tasks.base import BaseTask
from .tasks.registry import TASK_SPECS, build_task, resolve_task_key

# 顶层允许的键；出现其它键通常意味着拼写错误，加载时报错而不是静默忽略
_TOP_LEVEL_KEYS = {
    "version", "name", "description",
    "rounds", "round_interval", "task_interval", "tasks",
}
_ITEM_KEYS = {"task", "enabled", "params"}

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
@dataclass
class PlanItem:
    """配置中的一项任务。"""

    key: str
    params: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def resolved_params(self) -> dict[str, Any]:
        return {name: resolve_value(value) for name, value in self.params.items()}

    def build(self) -> BaseTask:
        return build_task(self.key, self.resolved_params())


@dataclass
class TaskPlan:
    """一次编排配置。任务参数在每轮执行时才抽样。"""

    source: str
    items: list[PlanItem]
    rounds: int = 1
    round_interval: Any = 0
    task_interval: Any = 0
    name: str = ""

    def enabled_items(self) -> list[PlanItem]:
        return [item for item in self.items if item.enabled]

    def round_pause_seconds(self) -> float:
        return _as_seconds(resolve_value(self.round_interval), "round_interval")

    def task_pause_seconds(self) -> float:
        return _as_seconds(resolve_value(self.task_interval), "task_interval")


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


def _parse_item(raw: Mapping, index: int) -> PlanItem:
    where = f"tasks[{index}]"
    if not isinstance(raw, Mapping):
        raise PlanError(f"{where} 必须是对象/表，得到: {type(raw).__name__}")

    unknown = sorted(set(raw) - _ITEM_KEYS)
    if unknown:
        raise PlanError(
            f"{where} 包含未知键 {', '.join(unknown)}；"
            f"可用键: {', '.join(sorted(_ITEM_KEYS))}")

    task_name = raw.get("task")
    if not isinstance(task_name, str) or not task_name.strip():
        raise PlanError(f"{where}.task 必须是非空字符串")
    key = resolve_task_key(task_name)
    if key is None:
        raise PlanError(
            f"{where}.task 未知任务 {task_name!r}；"
            f"可用任务: {', '.join(TASK_SPECS)}")

    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise PlanError(f"{where}.enabled 必须是 true/false")

    params = raw.get("params", {})
    if not isinstance(params, Mapping):
        raise PlanError(f"{where}.params 必须是对象/表")

    allowed = TASK_SPECS[key].param_names()
    unknown = sorted(set(params) - set(allowed))
    if unknown:
        raise PlanError(
            f"{where} 任务 {key} 不支持参数 {', '.join(unknown)}；"
            f"可用参数: {', '.join(allowed) if allowed else '（无）'}")

    # 加载阶段就把每个表达式抽样一次：语法错误、区间写反能尽早暴露
    item = PlanItem(key=key, params=dict(params), enabled=enabled)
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
    if version != 1:
        raise PlanError(f"不支持的配置版本 {version!r}（当前只支持 version = 1）")

    try:
        rounds = _as_rounds(resolve_value(raw.get("rounds", 1)))
    except PlanError as e:
        raise PlanError(f"配置错误: {e}") from e

    for field_name in ("round_interval", "task_interval"):
        try:
            _as_seconds(resolve_value(raw.get(field_name, 0)), field_name)
        except PlanError as e:
            raise PlanError(f"配置错误: {e}") from e

    tasks_raw = raw.get("tasks")
    if not isinstance(tasks_raw, (list, tuple)) or not tasks_raw:
        raise PlanError("tasks 必须是非空数组/表列表，例如 [[tasks]]")

    items = [_parse_item(item, i) for i, item in enumerate(tasks_raw)]

    return TaskPlan(
        source=source,
        items=items,
        rounds=rounds,
        round_interval=raw.get("round_interval", 0),
        task_interval=raw.get("task_interval", 0),
        name=str(raw.get("name", "") or ""),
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
    lines.append("")
    if plan.rounds == 0:
        lines.append("以下为 1 轮示例（参数每轮重新抽样）：")
    elif plan.rounds > sample_rounds:
        lines.append(f"以下为前 {sample_rounds} 轮示例（参数每轮重新抽样）：")

    total = plan.rounds or "∞"
    for round_no in range(1, sample_rounds + 1):
        lines.append(f"第 {round_no}/{total} 轮:")
        for index, item in enumerate(plan.items, 1):
            spec = TASK_SPECS[item.key]
            prefix = f"  {index}. [{item.key}] {spec.label}"
            if not item.enabled:
                lines.append(f"{prefix}  （已禁用，跳过）")
                continue
            params = item.resolved_params()
            try:
                build_task(item.key, params)
            except Exception as e:
                lines.append(f"{prefix}  （参数错误: {e}）")
                continue
            if params:
                lines.append(f"{prefix}  {render_params(params)}")
            else:
                lines.append(prefix)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
