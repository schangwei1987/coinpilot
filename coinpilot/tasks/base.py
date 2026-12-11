# -*- coding: utf-8 -*-
"""任务基类与上下文。

一个任务的生命周期：

    can_start(ctx)  开始条件是否满足（只检查，无副作用）
    start(ctx)      执行开始动作，成功返回 True
    run(ctx)        任务主体，内部根据结束条件自行退出
    finish(ctx)     收尾：回到起点「去赚钱」页

任务内部约定：结束条件满足时直接 return，由 runner 调用 finish() 回到起点。
"""
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .. import timing
from ..interact import VideoInteractor
from ..modules import ModuleId

log = logging.getLogger(__name__)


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

    def __post_init__(self):
        if self.center is None and self.nav is not None:
            self.center = self.nav.center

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
    def run(self, ctx: TaskContext) -> None:
        """任务主体；满足结束条件后 return。"""

    def is_done(self, ctx: TaskContext) -> bool | None:
        """只读探测服务端/界面是否已完成；None 表示无法判断。

        断点续跑时在任务中心调用；实现方不得改变界面状态、不得导航。
        返回 False 表示仍需要执行；返回 None 时由状态文件决定。
        """
        return None

    def finish(self, ctx: TaskContext) -> None:
        """默认收尾：回到起点页。"""
        if ctx.nav is not None:
            ctx.nav.ensure(ModuleId.TASK_CENTER)
        else:
            ctx.center.ensure()


class VideoTaskBase(BaseTask):
    """看视频类任务共用：按概率执行随机互动。

    子类提供 like_prob / comment_prob / favorite_prob 三个属性即可；
    实际动作封装在 VideoInteractor（点赞 / 收藏 / 评论）。
    """

    _interactor = None

    def interact(self, ctx: TaskContext) -> list:
        """按配置概率点赞/收藏/评论；失败只记录，不影响主流程。"""
        if self._interactor is None:
            self._interactor = VideoInteractor(
                ctx.device, self.like_prob, self.comment_prob, self.favorite_prob)
        try:
            actions = self._interactor.interact_if_needed()
        except Exception as e:
            log.warning("  互动失败（忽略）: %s", e)
            return []
        if actions:
            log.info("  互动完成: %s", "、".join(actions))
            timing.pause(0.5, 1.5)
        return actions
