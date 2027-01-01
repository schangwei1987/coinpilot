# -*- coding: utf-8 -*-
"""应用档案 / 注册表 / 应用会话测试（不需要设备）。"""
import unittest
from unittest import mock

from coinpilot.apps import (APP_PROFILES, AppProfile, AppSession,
                            UnknownAppError, format_app_list, get_app)
from coinpilot.apps.douyin import DOUYIN
from coinpilot.apps.hema import HEMA
from coinpilot.apps.kuaishou import KUAISHOU
from coinpilot.apps.kuaishou import spec as kuaishou_spec
from coinpilot.apps.kuaishou.modules.ids import ModuleId
from coinpilot.apps.kuaishou.modules.ad_video import (
    AdVideoModule as AppAdVideoModule,
)
from coinpilot.runtime.recognizer import Recognizer as AppRecognizer


class AppRegistryTest(unittest.TestCase):
    def test_default_and_aliases(self):
        self.assertIs(get_app(), KUAISHOU)
        self.assertIs(get_app("kuaishou"), KUAISHOU)
        self.assertIs(get_app("ks"), KUAISHOU)
        self.assertIs(get_app("快手"), KUAISHOU)
        self.assertIs(get_app("快手极速版"), KUAISHOU)

    def test_kuaishou_spec_is_profile_source(self):
        self.assertIs(KUAISHOU.spec, kuaishou_spec)
        self.assertEqual(KUAISHOU.package, kuaishou_spec.APP_PACKAGE)

    def test_kuaishou_implementations_are_app_owned(self):
        modules = KUAISHOU.build_modules()

        self.assertTrue(all(
            type(module).__module__.startswith(
                "coinpilot.apps.kuaishou.modules")
            for module in modules))
        self.assertEqual(AppAdVideoModule.__module__,
                         "coinpilot.apps.kuaishou.modules.ad_video")
        self.assertEqual(KUAISHOU.vision.__name__,
                         "coinpilot.apps.kuaishou.vision")
        self.assertEqual(KUAISHOU.detect_overlays.__module__,
                         "coinpilot.apps.kuaishou.overlays.detection")

    def test_douyin_key_and_aliases(self):
        self.assertIs(get_app("douyin"), DOUYIN)
        self.assertIs(get_app("dy"), DOUYIN)
        self.assertIs(get_app("抖音"), DOUYIN)
        self.assertIs(get_app("抖音极速版"), DOUYIN)
        self.assertEqual(DOUYIN.package, "com.ss.android.ugc.aweme.lite")
        self.assertEqual(DOUYIN.coins_per_yuan, 10000)

    def test_douyin_modules_and_views_are_app_owned(self):
        modules = DOUYIN.build_modules()
        self.assertTrue(modules)
        self.assertTrue(all(
            type(module).__module__.startswith(
                "coinpilot.apps.douyin.modules")
            for module in modules))
        views = DOUYIN.build_views(mock.Mock(), mock.Mock(), mock.Mock())
        self.assertIn(DOUYIN.home_module, views)
        self.assertEqual(DOUYIN.detect_overlays.__module__,
                         "coinpilot.apps.douyin.overlays.detection")
        session = AppSession(object(), DOUYIN)
        self.assertIs(session.nav.app, DOUYIN)
        self.assertIs(session.center, session.nav.view(DOUYIN.home_module))

    def test_unknown_app(self):
        with self.assertRaises(UnknownAppError):
            get_app("no-such-app")

    def test_format_app_list(self):
        text = format_app_list()
        self.assertIn("kuaishou", text)
        self.assertIn(KUAISHOU.label, text)

    def test_extra_profile_is_resolvable(self):
        fake = AppProfile(key="fake", label="假应用", package="com.fake",
                          aliases=("fk",))
        with mock.patch.dict(APP_PROFILES, {"fake": fake}):
            self.assertIs(get_app("fake"), fake)
            self.assertIs(get_app("fk"), fake)
            self.assertIs(get_app("假应用"), fake)


class AppSessionTest(unittest.TestCase):
    def test_hema_ensure_home_enables_webview_accessibility(self):
        device = mock.Mock()
        session = AppSession(device, HEMA)
        session.nav.ensure = mock.Mock(return_value=True)

        self.assertTrue(session.ensure_home())
        device.ensure_webview_accessibility.assert_called_once_with(
            packages=(HEMA.package,))
        session.nav.ensure.assert_called_once()

    def test_session_rejects_missing_runtime_factories(self):
        profile = AppProfile(key="fake", label="假应用", package="com.fake")

        with self.assertRaisesRegex(ValueError, "build_modules"):
            AppSession(object(), profile)

    def test_kuaishou_session_wires_profile(self):
        session = AppSession(object(), KUAISHOU)
        self.assertIs(session.profile, KUAISHOU)
        self.assertEqual(session.package, KUAISHOU.package)
        self.assertIs(session.nav.app, KUAISHOU)
        self.assertIs(session.center, session.nav.center)

        ctx = session.make_context()
        self.assertIs(ctx.app, KUAISHOU)
        self.assertIs(ctx.session, session)
        self.assertIs(ctx.nav, session.nav)
        self.assertIs(ctx.center, session.center)

    def test_session_uses_profile_page_view_factory(self):
        center = object()
        feed = object()
        home_module = "fake_home"
        profile = AppProfile(
            key="fake",
            label="假应用",
            package="com.fake",
            home_module=home_module,
            build_modules=lambda: [],
            build_overlays=lambda device: object(),
            build_views=lambda device, nav, overlays: {
                home_module: center,
                ModuleId.VIDEO_FEED: feed,
            },
            detect_overlays=lambda screen: {"fake_overlay"},
        )

        session = AppSession(object(), profile)

        self.assertIs(session.center, center)
        self.assertEqual(session.nav.home_module, home_module)
        self.assertIs(session.nav.view(home_module), center)
        self.assertIs(session.nav.view(ModuleId.VIDEO_FEED), feed)
        self.assertIsInstance(session.recognizer, AppRecognizer)
        self.assertEqual(
            session.recognizer.overlay_detector(None), {"fake_overlay"})

    def test_session_requires_task_center_view(self):
        profile = AppProfile(
            key="fake",
            label="假应用",
            package="com.fake",
            home_module=ModuleId.TASK_CENTER,
            build_modules=lambda: [],
            build_overlays=lambda device: object(),
            build_views=lambda device, nav, overlays: {},
            detect_overlays=lambda screen: set(),
        )

        with self.assertRaisesRegex(ValueError, "未提供 home_module"):
            AppSession(object(), profile)

    def test_generic_recognizer_requires_app_implementations(self):
        with self.assertRaises(ValueError):
            AppRecognizer(object(), None, lambda screen: set())
        with self.assertRaises(ValueError):
            AppRecognizer(object(), [], None)


if __name__ == "__main__":
    unittest.main()
