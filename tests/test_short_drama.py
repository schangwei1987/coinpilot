# -*- coding: utf-8 -*-
"""看短剧任务的主循环测试：结束条件与切集动作。"""
import unittest
from unittest import mock

from ksauto.modules import ModuleId
from ksauto.tasks.watch_short_drama import WatchShortDramaTask


class FakeDevice:
    def __init__(self):
        self.swipes = 0

    def swipe_up(self):
        self.swipes += 1


class FakePage:
    def __init__(self, visible=False, cta=False):
        self.visible = visible
        self.cta = cta

    def is_visible(self):
        return self.visible

    def has_cta(self):
        return self.cta

    def tap_cta(self):
        return self.cta

    def bounds(self):
        return (0, 0, 100, 100) if self.visible else None

    def progress(self, bounds=None, screen=None):
        return 0


class FakeNav:
    def __init__(self, page):
        self.page = page
        self.overlays = None

    def view(self, module_id):
        assert module_id is ModuleId.SHORT_DRAMA
        return self.page


class FakeCtx:
    def __init__(self, page):
        self.nav = FakeNav(page)
        self.device = FakeDevice()


def quiet():
    """把等待/休眠/随机停顿替换掉，避免测试跑真实时间。"""
    return (
        mock.patch("ksauto.tasks.watch_short_drama.time.sleep"),
        mock.patch("ksauto.sampler.time.sleep"),
        mock.patch("ksauto.tasks.watch_short_drama.timing.pause"),
        mock.patch("ksauto.tasks.watch_short_drama.timing.wait_until",
                   return_value=False),
    )


class WatchShortDramaRunTest(unittest.TestCase):
    def test_ends_after_consecutive_no_widget(self):
        task = WatchShortDramaTask(max_minutes=0, max_dead=3,
                                   swipe_delay_min=0, swipe_delay_max=0)
        ctx = FakeCtx(FakePage(visible=False))

        patches = quiet()
        for p in patches:
            p.start()
        try:
            task.run(ctx)
        finally:
            for p in patches:
                p.stop()

        # 第 1、2 次无控件后各上滑一次；第 3 次达到上限直接结束
        self.assertEqual(ctx.device.swipes, 2)

    def test_stops_at_debug_episode_limit(self):
        task = WatchShortDramaTask(max_minutes=0, max_episodes=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        ctx = FakeCtx(FakePage(visible=True))

        patches = quiet()
        for p in patches:
            p.start()
        try:
            task.run(ctx)
        finally:
            for p in patches:
                p.stop()

        # 当前集进度不增长 → stalled → 切下一集；达到 1 集上限后结束
        self.assertEqual(ctx.device.swipes, 1)

    def test_zero_minutes_means_unlimited(self):
        task = WatchShortDramaTask(max_minutes=0, max_episodes=1,
                                   swipe_delay_min=0, swipe_delay_max=0)
        self.assertEqual(task.max_minutes, 0)
        ctx = FakeCtx(FakePage(visible=True))
        patches = quiet()
        for p in patches:
            p.start()
        try:
            task.run(ctx)
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(ctx.device.swipes, 1)


if __name__ == "__main__":
    unittest.main()
