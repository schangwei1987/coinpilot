# -*- coding: utf-8 -*-
"""更新日志解析、维护与格式校验测试。"""
import tempfile
import unittest
from pathlib import Path

from coinpilot.changelog import (CHANGELOG_PATH, add_entry, load_changelog,
                                 parse_changelog, validate_changelog)

SAMPLE = """# 更新日志

## 2026-12-20
- 新增「关于本站」页面
- 河马剧场看剧支持自动切集

## 2026-12-19
- 新增金币大挑战任务
"""


class ChangelogParseTest(unittest.TestCase):
    def test_parse_by_day(self):
        entries = parse_changelog(SAMPLE)
        self.assertEqual(entries, [
            {"date": "2026-12-20",
             "items": ["新增「关于本站」页面", "河马剧场看剧支持自动切集"]},
            {"date": "2026-12-19", "items": ["新增金币大挑战任务"]},
        ])

    def test_validate_sample(self):
        self.assertEqual(validate_changelog(SAMPLE), [])

    def test_validate_errors(self):
        bad = (
            "# 更新日志\n\n"
            "## 2026-12-19\n- 旧\n\n"
            "## 2026-12-20\n- 新\n\n"
            "## 2026-12-20\n- 重复\n\n"
            "## 2026-12-21\n"
        )
        errors = validate_changelog(bad)
        joined = "\n".join(errors)
        self.assertIn("倒序", joined)
        self.assertIn("重复日期", joined)
        self.assertIn("没有任何条目", joined)

    def test_repo_changelog_is_valid(self):
        self.assertTrue(CHANGELOG_PATH.is_file())
        text = CHANGELOG_PATH.read_text(encoding="utf-8")
        self.assertEqual(validate_changelog(text), [])
        self.assertTrue(load_changelog())


class ChangelogAddTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "CHANGELOG.md"

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_creates_file_and_section(self):
        self.assertTrue(add_entry("新增能力 A", date="2026-12-20",
                                  path=self.path))
        self.assertEqual(parse_changelog(
            self.path.read_text(encoding="utf-8")), [
            {"date": "2026-12-20", "items": ["新增能力 A"]}])

    def test_add_same_day_appends_and_dedupes(self):
        add_entry("第一条", date="2026-12-20", path=self.path)
        self.assertTrue(add_entry("第二条", date="2026-12-20", path=self.path))
        self.assertFalse(add_entry("第一条", date="2026-12-20", path=self.path))
        entries = parse_changelog(self.path.read_text(encoding="utf-8"))
        self.assertEqual(entries[0]["items"], ["第一条", "第二条"])

    def test_new_day_inserted_newest_first(self):
        add_entry("旧条目", date="2026-12-19", path=self.path)
        add_entry("新条目", date="2026-12-20", path=self.path)
        entries = parse_changelog(self.path.read_text(encoding="utf-8"))
        self.assertEqual([e["date"] for e in entries],
                         ["2026-12-20", "2026-12-19"])
        self.assertEqual(entries[0]["items"], ["新条目"])
        self.assertEqual(entries[1]["items"], ["旧条目"])
        self.assertEqual(
            validate_changelog(self.path.read_text(encoding="utf-8")), [])

    def test_empty_item_rejected(self):
        with self.assertRaises(ValueError):
            add_entry("   ", path=self.path)

    def test_invalid_date_rejected(self):
        with self.assertRaises(ValueError):
            add_entry("条目", date="2026-13-40", path=self.path)


if __name__ == "__main__":
    unittest.main()
