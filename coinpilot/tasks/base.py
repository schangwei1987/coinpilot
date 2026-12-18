# -*- coding: utf-8 -*-
"""应用无关的任务基类与上下文。

一个任务的生命周期：

    can_start(ctx)  开始条件是否满足（只检查，无副作用）
    start(ctx)      执行开始动作，成功返回 True
    run(ctx)        任务主体，内部根据结束条件自行退出
    finish(ctx)     收尾：回到起点「去赚钱」页

任务内部约定：结束条件满足时直接 return，由 runner 调用 finish() 回到起点。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum

from .entry import TaskEntry


class TaskStatus(str, Enum):
    """任务执行结果；由框架统一决定恢复与采证。"""

    DONE = "done"                # 正常完成 / 达到业务结束条件
    UNAVAILABLE = "unavailable"  # 今日已完成 / 入口本不存在
    LIMIT = "limit"              # 调试上限
    BLOCKED = "blocked"          # 卡住/页面异常/未识别 → 触发框架恢复
    FAILED = "failed"            # 业务性终态失败（默认不重试）


@dataclass
class TaskResult:
    """任务主体返回的结构化结果。"""

    status: TaskStatus = TaskStatus.DONE
    reason: str = ""
    evidence: dict = field(default_factory=dict)

    @classmethod
    def done(cls, reason: str = "", **evidence) -> "TaskResult":
        return cls(TaskStatus.DONE, reason, dict(evidence))

    @classmethod
    def blocked(cls, reason: str = "", **evidence) -> "TaskResult":
        return cls(TaskStatus.BLOCKED, reason, dict(evidence))

    @classmethod
    def failed(cls, reason: str = "", **evidence) -> "TaskResult":
        return cls(TaskStatus.FAILED, reason, dict(evidence))

    @classmethod
    def unavailable(cls, reason: str = "", **evidence) -> "TaskResult":
        return cls(TaskStatus.UNAVAILABLE, reason, dict(evidence))

    @classmethod
    def limited(cls, reason: str = "", **evidence) -> "TaskResult":
        return cls(TaskStatus.LIMIT, reason, dict(evidence))


class TaskError(RuntimeError):
    """任务主动报告的结构化失败；继承 RuntimeError 兼容旧调用方。"""

    status = TaskStatus.FAILED

    def __init__(self, reason: str = "", evidence: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.evidence = dict(evidence or {})


class TaskBlockedError(TaskError):
    """任务卡住/页面异常，希望框架重启应用后重试。"""

    status = TaskStatus.BLOCKED


class TaskFailedError(TaskError):
    """业务性终态失败。"""

    status = TaskStatus.FAILED


class TaskUnavailableError(TaskError):
    """任务今日已完成或入口本就不存在。"""

    status = TaskStatus.UNAVAILABLE


def normalize_task_result(value) -> TaskResult:
    """把任务 run() 返回值统一为 TaskResult；None 视为正常完成。"""
    if value is None:
        return TaskResult()
    if isinstance(value, TaskResult):
        return value
    if isinstance(value, TaskStatus):
        return TaskResult(value)
    if isinstance(value, str):
        try:
            return TaskResult(TaskStatus(value))
        except ValueError:
            pass
    raise TypeError(
        f"任务 run() 返回类型非法: {type(value).__name__}；"
        "应为 None / TaskStatus / TaskResult")


def resolve_home_module(ctx):
    """从应用档案或导航器解析起始模块；缺少应用装配时明确报错。"""
    profile = getattr(ctx, "app", None)
    if profile is None:
        profile = getattr(getattr(ctx, "nav", None), "app", None)
    home_module = getattr(profile, "home_module", None)
    if home_module is None:
        raise ValueError("任务上下文未提供应用 home_module")
    return home_module


def task_progress(ctx, label: str = "") -> None:
    """刷新任务进度时钟；ctx 没有 progress（测试假对象）时静默跳过。"""
    fn = getattr(ctx, "progress", None)
    if fn is not None:
        fn(label)


@dataclass
class TaskContext:
    device: object              # Device
    nav: object                 # Navigator（识别 + 退出 + 重启 + 页面门面）
    center: object = None       # TaskCenter 操作门面（默认取 nav.center）
    app: object = None          # AppProfile（包名 / 常量 / 任务注册表）
    session: object = None      # AppSession（应用会话）
    watchdog: object = None     # Watchdog（任务执行器挂载）
    incident: object = None     # IncidentRecorder（任务执行器挂载）
    recovery: object = None     # RecoverySettings
    task_entry: TaskEntry | None = None  # 当前任务匹配到的 UI 行

    def __post_init__(self):
        if self.center is None and self.nav is not None:
            self.center = self.nav.center

    @property
    def home_module(self):
        return resolve_home_module(self)

    def progress(self, label: str = "") -> None:
        """任务推进点：刷新 Watchdog 的业务进度时钟。"""
        watchdog = self.watchdog
        if watchdog is not None:
            watchdog.touch_progress(label)


class BaseTask(ABC):
    name = "未命名任务"

    @abstractmethod
    def can_start(self, ctx: TaskContext) -> bool:
        """开始条件。只做检查，不改变界面状态。"""

    @abstractmethod
    def start(self, ctx: TaskContext) -> bool:
        """执行开始动作并确认进入任务页面。"""

    @abstractmethod
    def run(self, ctx: TaskContext):
        """任务主体；满足结束条件后 return。

        可以返回 None（视为 DONE）、TaskStatus 或 TaskResult。异常路径应优先
        返回 BLOCKED/FAILED 结果，而不是静默 return None。
        """

    def is_done(self, ctx: TaskContext) -> bool | None:
        """只读探测服务端/界面是否已完成；None 表示无法判断。

        断点续跑时在任务中心调用；实现方不得改变界面状态、不得导航。
        返回 False 表示仍需要执行；返回 None 时由状态文件决定。
        """
        return None

    def finish(self, ctx: TaskContext) -> None:
        """默认收尾：回到起点页。"""
        if ctx.nav is not None:
            ctx.nav.ensure(resolve_home_module(ctx))
        else:
            ctx.center.ensure()
