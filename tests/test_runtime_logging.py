# -*- coding: utf-8 -*-
"""运行日志与事件输出测试（不需要设备）。"""
import json
import logging
import tempfile
import unittest
from pathlib import Path

from coinpilot.runtime.context import task_context
from coinpilot.runtime.logging import setup_logging


class LoggingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _setup(self, **kwargs):
        options = dict(device="dev:5555", root_dir=self.root, plan_key="daily",
                       level=logging.INFO, console=False, file=True,
                       jsonl=True, force=True)
        options.update(kwargs)
        return setup_logging(**options)

    def test_run_log_events_and_summary(self):
        run_log = self._setup()
        try:
            with task_context(device="dev:5555", app="kuaishou", round=1,
                              item_id="ks-ad", task="watch-ad"):
                logging.getLogger("test").info("等待广告倒计时")
        finally:
            run_log.finish(0)

        run_dir = run_log.run_dir
        self.assertIsNotNone(run_dir)
        self.assertTrue((run_dir / "run.log").exists())
        self.assertTrue((run_dir / "events.jsonl").exists())
        self.assertTrue((run_dir / "summary.json").exists())

        log_text = (run_dir / "run.log").read_text(encoding="utf-8")
        self.assertIn("等待广告倒计时", log_text)
        self.assertIn("watch-ad", log_text)

        lines = (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines if line.strip()]
        hit = [e for e in events if e["message"] == "等待广告倒计时"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["app"], "kuaishou")
        self.assertEqual(hit[0]["item_id"], "ks-ad")
        self.assertEqual(hit[0]["task"], "watch-ad")
        self.assertEqual(hit[0]["round"], 1)

        summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["exit_code"], 0)
        self.assertEqual(summary["plan_key"], "daily")
        self.assertTrue(summary["run_id"])

    def test_ring_buffer_keeps_recent_lines(self):
        run_log = self._setup(ring_size=2)
        try:
            logger = logging.getLogger("test.ring")
            logger.info("one")
            logger.info("two")
            logger.info("three")
            recent = run_log.recent(2)
        finally:
            run_log.close()
        self.assertEqual(len(recent), 2)
        self.assertIn("two", recent[0])
        self.assertIn("three", recent[1])

    def test_no_file_mode(self):
        run_log = self._setup(file=False, jsonl=False)
        try:
            logging.getLogger("test").info("仅控制台")
            run_log.finish(0)
        finally:
            run_log.close()
        self.assertIsNone(run_log.run_dir)
        self.assertFalse(list(self.root.rglob("run.log")))
        self.assertFalse(list(self.root.rglob("events.jsonl")))

    def test_safe_device_directory(self):
        run_log = self._setup(device="192.168.1.10:5555")
        try:
            logging.getLogger("test").info("hello")
        finally:
            run_log.finish(0)
        self.assertIn("192.168.1.10_5555", str(run_log.run_dir))

    def test_console_context_prefix(self):
        import contextlib
        import io
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            run_log = self._setup(console=True)
            try:
                logging.getLogger("test.ctx").info("准备开始")
                with task_context(device="dev:5555", app="kuaishou",
                                  round=1, item_id="ks-ad",
                                  task="watch-ad"):
                    logging.getLogger("test.ctx").info("等待广告倒计时")
            finally:
                run_log.close()
        text = buffer.getvalue()
        self.assertIn("[kuaishou/watch-ad] 等待广告倒计时", text)
        self.assertIn("准备开始", text)
        self.assertNotIn("[-/-]", text)


if __name__ == "__main__":
    unittest.main()
