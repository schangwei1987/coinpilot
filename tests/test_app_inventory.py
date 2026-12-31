# -*- coding: utf-8 -*-
"""已支持应用版本采集的解析与命令构造测试。"""
import unittest

from coinpilot.apps import inventory
from coinpilot.apps.registry import list_apps


class PackageDumpParseTest(unittest.TestCase):
    def test_parses_version_fields(self):
        info = inventory.parse_package_dump(
            "    versionCode=12202 minSdk=21 targetSdk=30\n"
            "    versionName=14.11.40.12202\n"
            "    lastUpdateTime=2026-12-25 08:19:42\n")
        self.assertEqual(info["version_name"], "14.11.40.12202")
        self.assertEqual(info["version_code"], 12202)
        self.assertEqual(info["updated_at"], "2026-12-25 08:19:42")

    def test_empty_output_means_not_installed(self):
        info = inventory.parse_package_dump("")
        self.assertEqual(info["version_name"], "")
        self.assertIsNone(info["version_code"])
        self.assertEqual(info["updated_at"], "")

    def test_garbage_output_is_tolerated(self):
        info = inventory.parse_package_dump(
            "Unable to find package: com.example.missing\n")
        self.assertEqual(info["version_name"], "")
        self.assertIsNone(info["version_code"])


class CollectTest(unittest.TestCase):
    def test_collect_uses_registered_apps_only(self):
        commands = []

        def shell(command):
            commands.append(command)
            if "com.kuaishou.nebula" in command:
                return ("    versionCode=12202 minSdk=21 targetSdk=30\n"
                        "    versionName=14.11.40.12202\n"
                        "    lastUpdateTime=2026-12-25 08:19:42\n")
            return ""

        apps = inventory.collect(shell)
        packages = [profile.package for profile in list_apps()]
        self.assertEqual([app["package"] for app in apps], packages)
        self.assertEqual(len(commands), len(packages))
        for command, package in zip(commands, packages):
            self.assertIn("dumpsys package " + package, command)
            # 43.1 实测：grep -m 提前关闭管道会让 dumpsys 报 Broken pipe。
            self.assertNotIn("grep -m", command)

        by_key = {app["key"]: app for app in apps}
        self.assertTrue(by_key["kuaishou"]["installed"])
        self.assertEqual(by_key["kuaishou"]["version_name"], "14.11.40.12202")
        self.assertEqual(by_key["kuaishou"]["version_code"], 12202)
        self.assertFalse(by_key["hema"]["installed"])
        self.assertEqual(by_key["hema"]["version_name"], "")

    def test_supported_apps_matches_registry(self):
        self.assertEqual(
            [app["key"] for app in inventory.supported_apps()],
            [profile.key for profile in list_apps()])


if __name__ == "__main__":
    unittest.main()
