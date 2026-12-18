# -*- coding: utf-8 -*-
"""事故现场采集测试（不需要真实设备）。"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from coinpilot.runtime.incident import IncidentRecorder


class FakeDevice:
    def __init__(self, screenshot_error=False):
        self.screenshot_error = screenshot_error

    def screenshot(self):
        if self.screenshot_error:
            raise RuntimeError("截图黑屏")
        return Image.new("RGB", (12, 8), (255, 0, 0))

    def dump(self):
        return "<hierarchy><node text=\"demo\" /></hierarchy>"

    def app_current(self):
        return "com.demo", "com.demo.HomeActivity"


class IncidentRecorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_capture_writes_bundle(self):
        recorder = IncidentRecorder(
            FakeDevice(), root=self.root, device_label="dev:1",
            app="kuaishou", log_tail=lambda n: ["line-1", "line-2"])
        out = recorder.capture("progress_timeout", task="watch-ad",
                               item_id="ks-ad", suffix="before",
                               extra={"module": {"module": "ad_video"}})
        self.assertTrue(out.exists())
        self.assertTrue((out / "screen_before.png").exists())
        self.assertTrue((out / "ui_before.xml").exists())
        self.assertTrue((out / "log_tail.txt").exists())
        data = json.loads((out / "incident.json").read_text(encoding="utf-8"))
        self.assertEqual(data["device"], "dev:1")
        self.assertEqual(data["reason"], "progress_timeout")
        self.assertEqual(data["task"], "watch-ad")
        self.assertEqual(data["item_id"], "ks-ad")
        self.assertEqual(data["current"]["package"], "com.demo")
        self.assertEqual(data["module"]["module"], "ad_video")
        self.assertNotIn("screenshot_error", data)

    def test_capture_writes_structured_result_fields(self):
        recorder = IncidentRecorder(
            FakeDevice(), root=self.root, device_label="dev:1",
            app="kuaishou")
        out = recorder.capture(
            "弹窗挡路", task="watch-ad", item_id="ks-ad", suffix="before",
            status="blocked", attempt=2, recoveries=1,
            evidence={"popup": "new-popup", "rounds": 3},
            task_key="watch-ad")
        data = json.loads((out / "incident.json").read_text(encoding="utf-8"))
        self.assertEqual(data["phase"], "before")
        self.assertEqual(data["status"], "blocked")
        self.assertEqual(data["attempt"], 2)
        self.assertEqual(data["recoveries"], 1)
        self.assertEqual(data["task_key"], "watch-ad")
        self.assertEqual(data["evidence"],
                         {"popup": "new-popup", "rounds": 3})

    def test_capture_without_app_uses_unknown_label(self):
        recorder = IncidentRecorder(FakeDevice(), root=self.root)
        out = recorder.capture("stuck")

        data = json.loads((out / "incident.json").read_text(encoding="utf-8"))
        self.assertEqual(data["app"], "unknown")

    def test_screenshot_failure_keeps_dump(self):
        recorder = IncidentRecorder(
            FakeDevice(screenshot_error=True), root=self.root,
            device_label="dev", app="kuaishou")
        out = recorder.capture("stuck", task="watch-novel")
        data = json.loads((out / "incident.json").read_text(encoding="utf-8"))
        self.assertIn("screenshot_error", data)
        self.assertTrue((out / "ui_before.xml").exists())

    def test_duplicate_captures_get_unique_dirs(self):
        recorder = IncidentRecorder(FakeDevice(), root=self.root,
                                    device_label="dev", app="kuaishou")
        first = recorder.capture("stuck", task="watch-ad")
        second = recorder.capture("stuck", task="watch-ad")
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_cleanup_removes_old_dirs(self):
        old = self.root / "old"
        new = self.root / "new"
        old.mkdir()
        new.mkdir()
        old_time = time.time() - 3 * 86400
        os.utime(old, (old_time, old_time))

        recorder = IncidentRecorder(FakeDevice(), root=self.root)
        removed = recorder.cleanup(keep_days=1)
        self.assertEqual(removed, 1)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


if __name__ == "__main__":
    unittest.main()
