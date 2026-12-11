# -*- coding: utf-8 -*-
"""应用档案 / 注册表 / 应用会话测试（不需要设备）。"""
import unittest
from unittest import mock

from coinpilot.apps import (APP_PROFILES, AppProfile, AppSession,
                            UnknownAppError, format_app_list, get_app)
from coinpilot.apps.kuaishou import KUAISHOU


class AppRegistryTest(unittest.TestCase):
    def test_default_and_aliases(self):
        self.assertIs(get_app(), KUAISHOU)
        self.assertIs(get_app("kuaishou"), KUAISHOU)
        self.assertIs(get_app("ks"), KUAISHOU)
        self.assertIs(get_app("快手"), KUAISHOU)
        self.assertIs(get_app("快手极速版"), KUAISHOU)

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


if __name__ == "__main__":
    unittest.main()
