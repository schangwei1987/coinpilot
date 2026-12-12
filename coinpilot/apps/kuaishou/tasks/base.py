"""快手视频任务共用逻辑。"""
import logging

from .... import timing
from ....interact import VideoInteractor
from ....tasks.base import BaseTask, TaskContext

log = logging.getLogger(__name__)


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
