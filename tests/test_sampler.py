# -*- coding: utf-8 -*-
"""FeedSampler 判定逻辑测试（用假 probe，不需要设备）。"""
import unittest
from unittest import mock

from coinpilot.sampler import FeedSampler, Probe


class FakeClock:
    """可推进的 monotonic 时钟，配合 patch(time.sleep) 跑真实时间之外的采样。"""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FeedSamplerTest(unittest.TestCase):
    def sampler(self, interval=0.001, max_watch=10.0):
        return FeedSampler(interval=interval, epsilon=1.0, max_watch=max_watch)

    def test_growth_then_stall(self):
        values = iter([20, 20])
        result = self.sampler().sample(
            10, lambda: Probe(angle=next(values), ring_visible=True))
        self.assertTrue(result.productive)
        self.assertEqual(result.reason, "stalled")
        self.assertEqual(result.samples, 2)

    def test_reset_from_full_counts_as_productive(self):
        values = iter([5, 15, 15])
        result = self.sampler().sample(
            350, lambda: Probe(angle=next(values), ring_visible=True))
        self.assertTrue(result.productive)
        self.assertEqual(result.reason, "stalled")

    def test_reset_not_full_is_not_productive(self):
        values = iter([5, 5])
        result = self.sampler().sample(
            100, lambda: Probe(angle=next(values), ring_visible=True))
        self.assertFalse(result.productive)
        self.assertEqual(result.reason, "stalled")

    def test_ring_disappeared(self):
        result = self.sampler().sample(
            10, lambda: Probe(ring_visible=False))
        self.assertFalse(result.productive)
        self.assertEqual(result.reason, "no_ring")

    def test_page_requests_stop(self):
        result = self.sampler().sample(
            10, lambda: Probe(stop="finished"))
        self.assertEqual(result.reason, "finished")

    def test_timeout_before_first_probe(self):
        called = []
        result = self.sampler(interval=0.05, max_watch=0.01).sample(
            10, lambda: called.append(1) or Probe(angle=20))
        self.assertEqual(result.reason, "timeout")
        self.assertEqual(called, [])

    def test_unreadable_angle_treated_as_zero(self):
        values = iter([10, None])
        result = self.sampler().sample(
            10, lambda: Probe(angle=next(values), ring_visible=True))
        # 第一次 10→10 停滞；None 未走到
        self.assertEqual(result.reason, "stalled")
        self.assertFalse(result.productive)

    def test_reset_restarts_watch_timer(self):
        """进度归零后应重新计时，不能把仍在播放的新一段切走。"""
        clock = FakeClock()
        values = iter([20, 60, 60, 60])
        sampler = FeedSampler(interval=5, epsilon=1, max_watch=20,
                              reset_watch_on_reset=True, stall_confirm=2)
        with mock.patch("coinpilot.sampler.time.sleep",
                        side_effect=clock.sleep):
            result = sampler.sample(
                350, lambda: Probe(angle=next(values)), clock=clock)
        # t=5 归零 → 重新计时；t=10/15/20 两次停滞后返回 stalled，
        # 而不是在 t=20 返回 timeout。
        self.assertEqual(result.reason, "stalled")
        self.assertEqual(result.resets, 1)
        self.assertEqual(result.samples, 4)

    def test_reset_does_not_restart_watch_timer_by_default(self):
        clock = FakeClock()
        values = iter([20, 60, 60, 60])
        sampler = FeedSampler(interval=5, epsilon=1, max_watch=20,
                              stall_confirm=2)
        with mock.patch("coinpilot.sampler.time.sleep",
                        side_effect=clock.sleep):
            result = sampler.sample(
                350, lambda: Probe(angle=next(values)), clock=clock)
        # 默认行为保持原样：整段采样共用一个 max_watch 计时
        self.assertEqual(result.reason, "timeout")


if __name__ == "__main__":
    unittest.main()
