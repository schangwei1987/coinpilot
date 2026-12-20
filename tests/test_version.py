# -*- coding: utf-8 -*-
"""版本号格式、推导与命令行展示测试。"""
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from coinpilot.version import (APP_VERSION, DEV_VERSION, VERSION, git_version,
                               is_newer, parse_version, resolve_version,
                               version_key)
from coinpilot.cli import main as cli_main


def _git_available() -> bool:
    return shutil.which("git") is not None


def _run_git(root: Path, *args: str, date: str = "") -> None:
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "tester",
        "GIT_AUTHOR_EMAIL": "tester@example.com",
        "GIT_COMMITTER_NAME": "tester",
        "GIT_COMMITTER_EMAIL": "tester@example.com",
    })
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    if result.returncode != 0:
        raise AssertionError(result.stderr)


@unittest.skipUnless(_git_available(), "需要 git")
class GitVersionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _run_git(self.root, "init", "-q")
        (self.root / "a.txt").write_text("one", encoding="utf-8")
        _run_git(self.root, "add", "a.txt")
        _run_git(self.root, "commit", "-q", "-m", "first",
                 date="2026-12-20T09:00:00+08:00")

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_commit_of_day_is_01(self):
        version = git_version(self.root)
        self.assertRegex(version, r"^20261220\.01-[0-9a-f]{7}$")

    def test_same_day_commits_increment_sequence(self):
        (self.root / "a.txt").write_text("two", encoding="utf-8")
        _run_git(self.root, "add", "a.txt")
        _run_git(self.root, "commit", "-q", "-m", "second",
                 date="2026-12-20T10:30:00+08:00")
        version = git_version(self.root)
        self.assertRegex(version, r"^20261220\.02-[0-9a-f]{7}$")
        head = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True).stdout.strip()
        self.assertTrue(version.endswith("-" + head[:7]))

    def test_next_day_resets_sequence(self):
        (self.root / "a.txt").write_text("two", encoding="utf-8")
        _run_git(self.root, "add", "a.txt")
        _run_git(self.root, "commit", "-q", "-m", "next day",
                 date="2026-12-21T00:30:00+08:00")
        version = git_version(self.root)
        self.assertRegex(version, r"^20261221\.01-[0-9a-f]{7}$")

    def test_utc_evening_commit_uses_shanghai_date(self):
        # 2026-12-20 17:00 UTC = 2026-12-21 01:00 北京时间
        (self.root / "a.txt").write_text("two", encoding="utf-8")
        _run_git(self.root, "add", "a.txt")
        _run_git(self.root, "commit", "-q", "-m", "late utc",
                 date="2026-12-20T17:00:00+00:00")
        self.assertRegex(git_version(self.root), r"^20261221\.01-")

    def test_dirty_worktree_suffix(self):
        (self.root / "a.txt").write_text("changed", encoding="utf-8")
        self.assertTrue(git_version(self.root).endswith("-dirty"))
        self.assertFalse(
            git_version(self.root, include_dirty=False).endswith("-dirty"))

    def test_resolve_priority_env_then_build_then_git(self):
        build_info = self.root / "_build_info.py"
        build_info.write_text(
            'BUILD_VERSION = "20261219.03-abcdef0"\n'
            'BUILD_TIME = "2026-12-19T12:00:00Z"\n', encoding="utf-8")
        version, source, built_at = resolve_version(
            root=self.root, env={}, build_info_path=build_info)
        self.assertEqual((version, source, built_at),
                         ("20261219.03-abcdef0", "build",
                          "2026-12-19T12:00:00Z"))
        version, source, _ = resolve_version(
            root=self.root, env={"COINPILOT_VERSION": "20261218.05-1234567"},
            build_info_path=build_info)
        self.assertEqual((version, source), ("20261218.05-1234567", "env"))
        version, source, _ = resolve_version(
            root=self.root, env={}, use_build_info=False)
        self.assertEqual(source, "git")
        self.assertTrue(version.startswith("20261220.01-"))

    def test_fallback_without_git(self):
        with tempfile.TemporaryDirectory() as other:
            empty = Path(other) / "not-a-repo"
            empty.mkdir()
            version, source, _ = resolve_version(
                root=empty, env={}, build_info_path=empty / "missing.py")
            self.assertEqual((version, source), (DEV_VERSION, "dev"))


class VersionFormatTest(unittest.TestCase):
    def test_parse_and_key(self):
        info = parse_version("20261220.01-7f326cc")
        self.assertEqual(info, {
            "version": "20261220.01-7f326cc",
            "date": "2026-12-20", "seq": 1, "commit": "7f326cc",
            "dirty": False})
        self.assertEqual(version_key("20261220.01-7f326cc"), (20261220, 1))
        self.assertTrue(is_newer("20261220.02-aaaaaaa", "20261220.01-zzzzzzz"))
        self.assertTrue(is_newer("20261221.01-aaaaaaa", "20261220.99-zzzzzzz"))
        self.assertFalse(is_newer("20261220.01-aaaaaaa", "20261220.01-bbbbbbb"))

    def test_parse_invalid(self):
        for text in ("", "0.12.0", "20261220-01-abcdef0",
                     "20261340.01-abcdef0", "20261220.01", None):
            self.assertIsNone(parse_version(text), text)

    def test_module_constants(self):
        self.assertEqual(APP_VERSION, VERSION)
        self.assertTrue(VERSION)

    def test_cli_version_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli_main(["--version"])
        self.assertEqual(code, 0)
        self.assertIn(VERSION, out.getvalue())


if __name__ == "__main__":
    unittest.main()
