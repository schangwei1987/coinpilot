# -*- coding: utf-8 -*-
"""任务调度器。

职责很薄：确保在起点页 → 依次执行任务；每个任务开始前检查开始条件，
结束后无论成功失败都回到起点页。
"""
import logging

from .modules import ModuleId

log = logging.getLogger(__name__)


class TaskRunner:
    def __init__(self, ctx, tasks):
        self.ctx = ctx
        self.tasks = list(tasks)

    def _ensure_start(self) -> bool:
        if self.ctx.nav is not None:
            return self.ctx.nav.ensure(ModuleId.TASK_CENTER)
        return self.ctx.start_page.ensure()

    def run(self) -> bool:
        if not self._ensure_start():
            log.error("无法回到起点页，任务终止")
            return False

        for task in self.tasks:
            log.info("=" * 56)
            log.info("检查任务：%s", task.name)
            if not task.can_start(self.ctx):
                log.info("开始条件不满足，跳过：%s", task.name)
                continue

            log.info("开始条件满足，执行：%s", task.name)
            if not task.start(self.ctx):
                log.warning("任务启动失败：%s", task.name)
                self._ensure_start()
                continue

            try:
                task.run(self.ctx)
            except KeyboardInterrupt:
                log.info("用户中断")
                raise
            except Exception:
                log.exception("任务执行异常：%s", task.name)
            finally:
                log.info("收尾：回到起点页")
                task.finish(self.ctx)
                log.info("任务结束：%s", task.name)

        log.info("=" * 56)
        log.info("全部任务执行完毕")
        return True
