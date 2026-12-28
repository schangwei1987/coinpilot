# -*- coding: utf-8 -*-
"""AdSession.leave_to：默认超时不能被原样 None 传进 Navigator.wait_target。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from coinpilot.apps.kuaishou import spec as config
from coinpilot import runtime_defaults
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.ad_video import (
    AdSession, AdVideoView, is_live_ad_screen)
from coinpilot.apps.kuaishou.tasks.watch_ad import WatchAdTask
from coinpilot.screen import Node, Screen


class FakeScreenDevice:
    def __init__(self, xml):
        self.xml = xml

    def app_current(self):
        return config.APP_PACKAGE, config.AD_ACTIVITY_HINT

    def dump(self):
        return self.xml


class FakeAdPage:
    def __init__(self, countdown_text=""):
        self.text = countdown_text
        self.continue_states = []
        self.next_states = []

    def is_visible(self):
        return True

    def is_live_form(self):
        return False

    def countdown_text(self):
        return self.text

    def is_valid_ad_text(self, text):
        return any(hint in text for hint in config.AD_VALID_HINTS)

    def wait_continue_state(self, timeout=None):
        return self.continue_states.pop(0)

    def wait_next_countdown(self):
        return self.next_states.pop(0)


class FakeNav:
    """leave_to 只需要 identify / overlays / device / wait_target。"""

    def __init__(self, module):
        self._module = module
        self.overlays = SimpleNamespace(close_button=mock.Mock())
        self.overlays.close_button.find.return_value = None
        self.device = mock.Mock()
        # 第一次（按返回后 3s 快判）失败，第二次（正式等待）成功
        self.wait_target = mock.Mock(
            side_effect=lambda target, timeout: timeout != 3.0)

    def identify(self):
        return SimpleNamespace(module=self._module)


class LeaveToTest(unittest.TestCase):
    def test_default_timeout_is_resolved_before_wait_target(self):
        nav = FakeNav(ModuleId.VIDEO_FEED)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.ad_video.timing.poll",
                           return_value=None):
            self.assertTrue(AdSession(None).leave_to(nav, ModuleId.CHECKIN))

        timeouts = [c.kwargs["timeout"] for c in nav.wait_target.call_args_list]
        self.assertEqual(timeouts, [3.0, runtime_defaults.NAV_LEAVE_TIMEOUT])

    def test_explicit_timeout_is_passed_through(self):
        nav = FakeNav(ModuleId.VIDEO_FEED)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch("coinpilot.apps.kuaishou.modules.ad_video.timing.poll",
                           return_value=None):
            self.assertTrue(
                AdSession(None).leave_to(nav, ModuleId.CHECKIN, timeout=2.0))

        timeouts = [c.kwargs["timeout"] for c in nav.wait_target.call_args_list]
        self.assertEqual(timeouts, [3.0, 2.0])

    def test_already_on_target_returns_true_without_backing(self):
        nav = FakeNav(ModuleId.CHECKIN)
        self.assertTrue(AdSession(None).leave_to(nav, ModuleId.CHECKIN))
        nav.device.press_back.assert_not_called()
        nav.wait_target.assert_not_called()


class WatchAdContinuousTest(unittest.TestCase):
    def test_extracts_reward_coin_count(self):
        self.assertEqual(WatchAdTask._reward_coins("20s后可领取49金币"), 49)
        self.assertEqual(WatchAdTask._reward_coins("已成功领取50金币"), 50)

    def test_finds_continue_action(self):
        xml = ('<hierarchy><node text="领取奖励" resource-id="" '
               'class="android.widget.Button" content-desc="" '
               'clickable="true" bounds="[10,20][30,40]"/></hierarchy>')
        overlays = SimpleNamespace(countdown=mock.Mock(),
                                   close_button=mock.Mock())
        ad = AdVideoView(FakeScreenDevice(xml), overlays=overlays)
        self.assertEqual(ad.find_continue_action(), (10, 20, 30, 40))

    def test_reward_below_threshold_stops_without_watching(self):
        page = FakeAdPage("20s后可领取49金币")
        ctx = SimpleNamespace(
            nav=SimpleNamespace(view=lambda _: page),
            device=mock.Mock(),
        )
        session = mock.Mock()

        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.watch_ad.AdSession",
                return_value=session):
            WatchAdTask(min_reward_coins=50).run(ctx)

        session.watch_one.assert_not_called()

    def test_claim_action_starts_next_ad_without_leaving(self):
        page = FakeAdPage("20s后可领取80金币")
        page.continue_states = [
            ("continue", (10, 20, 30, 40)),
            ("finished", None),
        ]
        page.next_states = [("next", "20s后可领取60金币")]
        ctx = SimpleNamespace(
            nav=SimpleNamespace(view=lambda _: page),
            device=mock.Mock(),
        )
        session = mock.Mock()
        session.watch_one.side_effect = [
            SimpleNamespace(kind="claimed", text="已成功领取80金币"),
            SimpleNamespace(kind="claimed", text="已成功领取60金币"),
        ]

        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.watch_ad.AdSession",
                return_value=session):
            WatchAdTask(min_reward_coins=50).run(ctx)

        ctx.device.click_bounds.assert_called_once_with((10, 20, 30, 40))
        self.assertEqual(session.watch_one.call_count, 2)

    def test_checks_exit_prompt_for_continue_action(self):
        page = FakeAdPage()
        page.continue_states = [
            None,
            ("continue", (10, 20, 30, 40)),
        ]
        page.next_states = [("next", "20s后可领取80金币")]
        ctx = SimpleNamespace(device=mock.Mock())

        with mock.patch(
                "coinpilot.apps.kuaishou.tasks.watch_ad.time.sleep"):
            result = WatchAdTask._continue_after_claim(ctx, page)

        self.assertEqual(result, ("next", "20s后可领取80金币"))
        ctx.device.press_back.assert_called_once()
        ctx.device.click_bounds.assert_called_once_with((10, 20, 30, 40))


class LiveAdScreenTest(unittest.TestCase):
    def test_is_live_ad_screen_detects_live_room(self):
        live = Screen(
            config.APP_PACKAGE,
            "com.yxcorp.gifshow.detail.PhotoDetailActivity",
            '<hierarchy><node resource-id="com.kuaishou.nebula.'
            'live_audience_plugin:id/live_close" /></hierarchy>',
            (Node(rid=config.AD_LIVE_CLOSE_RIDS[0],
                  bounds=(978, 162, 1050, 234)),))
        self.assertTrue(is_live_ad_screen(live))
        self.assertFalse(is_live_ad_screen(Screen(
            config.APP_PACKAGE, config.AD_ACTIVITY_HINT,
            "<hierarchy>video_countdown</hierarchy>", ())))
        self.assertFalse(is_live_ad_screen(Screen(
            "com.other.app", "com.yxcorp.gifshow.detail.PhotoDetailActivity",
            "<hierarchy>live_audience_plugin</hierarchy>", ())))

    def test_known_live_skips_countdown_probe_and_waits_then_closes(self):
        class LiveAd:
            def is_surprise_form(self):
                return False

            def is_live_form(self):
                return True

            def wait_countdown(self, *args, **kwargs):
                raise AssertionError("known_live 不应等待常规倒计时")

            def wait_live_ad(self, wait=None, interval=None, left=None):
                self.called = (wait, interval, left)
                return "closed"

        ad = LiveAd()
        left = lambda: True  # noqa: E731
        result = AdSession(ad).watch_one(live_left=left, known_live=True)
        self.assertEqual(result.kind, "live_closed")
        self.assertEqual(ad.called[0], config.AD_LIVE_WAIT)
        self.assertIs(ad.called[2], left)

    def test_wait_live_ad_uses_custom_left_predicate(self):
        state = {"left": False, "clicks": 0}

        class Device:
            def click_bounds(self, bounds):
                state["clicks"] += 1
                state["left"] = True

            def app_current(self):
                return config.APP_PACKAGE, (
                    "com.yxcorp.gifshow.detail.PhotoDetailActivity")

            def dump(self):
                return "<hierarchy>live_audience_plugin</hierarchy>"

        close = SimpleNamespace(
            find=lambda kinds=None: SimpleNamespace(
                bounds=(978, 162, 1050, 234)),
            click=lambda cand: None)
        overlays = SimpleNamespace(
            countdown=SimpleNamespace(
                text=lambda: "",
                is_valid=lambda text: False),
            close_button=close)
        ad = AdVideoView(Device(), overlays=overlays)
        with mock.patch("coinpilot.apps.kuaishou.modules.ad_video.time.sleep"), \
                mock.patch.object(config, "AD_LIVE_CLOSE_TIMEOUT", 1.0):
            result = ad.wait_live_ad(wait=0.01, interval=0.0,
                                     left=lambda: state["left"])
        self.assertEqual(result, "closed")
        self.assertEqual(state["clicks"], 1)


if __name__ == "__main__":
    unittest.main()
