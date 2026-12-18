"""快手视频任务共用逻辑。"""
import logging

from .... import timing
from ..interact import VideoInteractor
from ....tasks.base import BaseTask, TaskContext, TaskUnavailableError

log = logging.getLogger(__name__)


def require_task_entry(ctx, task_key: str, label: str, *, scrolls: int = 0):
    """在任务中心定位任务入口行（统一入口缺失语义）。

    - 确认进入任务中心的导航失败返回 None，交给调用方按瞬态 BLOCKED 恢复；
    - 回顶并逐屏查找后仍找不到入口行，抛 ``TaskUnavailableError``
      （框架输出 UNAVAILABLE，原因「未找到任务入口」），不再返回 False
      触发无意义的重启恢复；
    - 找到时写入 ``ctx.task_entry`` 并返回结构化 ``TaskEntry``。
    """
    if not ctx.center.ensure():
        return None
    entry = ctx.center.find_task_row(task_key, scrolls=scrolls)
    if entry is None:
        try:
            ctx.center.scroll_to_top(times=3)
        except Exception:
            pass
        log.warning("未找到任务入口「%s」（%s）", label, task_key)
        raise TaskUnavailableError(
            "未找到任务入口",
            {"task": label, "task_key": task_key},
        )
    ctx.task_entry = entry
    return entry


class VideoTaskBase(BaseTask):
    """看视频类任务共用：按概率执行随机互动。"""

    _interactor = None

    def interact(self, ctx: TaskContext) -> list:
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
