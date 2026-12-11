# -*- coding: utf-8 -*-
"""timing.wait_until / pause 测试。"""
import unittest

from coinpilot import timing


class TimingTest(unittest.TestCase):
    def test_wait_until_reaches_condition(self):
        state = {"n": 0}

        def cond():
            state["n"] += 1
            return state["n"] >= 3

        self.assertTrue(timing.wait_until(cond, timeout=1.0, interval=0.001))
        self.assertEqual(state["n"], 3)

    def test_wait_until_timeout(self):
        self.assertFalse(timing.wait_until(lambda: False, timeout=0.01,
                                          interval=0.001))

    def test_wait_until_swallows_condition_exception(self):
        state = {"n": 0}

        def cond():
            state["n"] += 1
            if state["n"] < 2:
                raise RuntimeError("transition")
            return True

        self.assertTrue(timing.wait_until(cond, timeout=1.0, interval=0.001))

    def test_poll_returns_first_non_none(self):
        values = iter([None, None, "done"])

        def step():
            return next(values)

        self.assertEqual(timing.poll(step, timeout=1.0, interval=0.001), "done")

    def test_poll_timeout(self):
        self.assertIsNone(timing.poll(lambda: None, timeout=0.01, interval=0.001))

    def test_pause_returns_delay_and_swaps_bounds(self):
        self.assertEqual(timing.pause(0, 0), 0.0)
        delay = timing.pause(0.2, 0.1)
        self.assertGreaterEqual(delay, 0.1)
        self.assertLessEqual(delay, 0.2)


if __name__ == "__main__":
    unittest.main()
