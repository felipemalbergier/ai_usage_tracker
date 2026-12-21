"""Tests for collector/ai_usage_statusline.py (standard library only)."""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("statusline", os.path.join(ROOT, "collector", "ai_usage_statusline.py"))
s = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(s)


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "limits.json")

    def tearDown(self):
        self.tmp.cleanup()

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def test_saves_both_windows(self):
        d = s.record({"version": "2.1", "rate_limits": {
            "five_hour": {"used_percentage": 23.5, "resets_at": 2000},
            "seven_day": {"used_percentage": 41.2, "resets_at": 9000}}}, now=1000, path=self.path)
        self.assertEqual(d["windows"]["five_hour"], {"used_percentage": 23.5, "resets_at": 2000, "saved_at": 1000})
        self.assertEqual(json.loads(self.read())["windows"]["seven_day"]["used_percentage"], 41.2)

    def test_missing_window_keeps_last_saved_one(self):
        s.record({"rate_limits": {"five_hour": {"used_percentage": 10, "resets_at": 2000},
                                  "seven_day": {"used_percentage": 30, "resets_at": 9000}}}, now=1000, path=self.path)
        d = s.record({"rate_limits": {"seven_day": {"used_percentage": 31, "resets_at": 9000}}}, now=1100, path=self.path)
        self.assertEqual(d["windows"]["five_hour"]["saved_at"], 1000)
        self.assertEqual(d["windows"]["seven_day"]["used_percentage"], 31)

    def test_no_rate_limits_changes_nothing(self):
        s.record({"rate_limits": {"five_hour": {"used_percentage": 10, "resets_at": 2000}}}, now=1000, path=self.path)
        before = self.read()
        s.record({"model": {"display_name": "X"}}, now=1100, path=self.path)
        self.assertEqual(self.read(), before)

    def test_saves_only_numbers(self):
        s.record({"cwd": "/home/alice/secret", "transcript_path": "/x", "session_id": "abc",
                  "rate_limits": {"five_hour": {"used_percentage": 1, "resets_at": 2}}}, now=1, path=self.path)
        text = self.read()
        for leak in ("alice", "transcript", "abc"):
            self.assertNotIn(leak, text)


class Main(unittest.TestCase):
    def test_bad_input_never_fails(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(s, "LIMITS_PATH", os.path.join(tmp, "missing", "x.json")), \
                mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json"))), \
                mock.patch.object(sys, "stdout", io.StringIO()):
            s.main()  # must not raise

    def test_prints_short_line(self):
        line = s.own_line({"model": {"display_name": "Opus"}, "rate_limits": {
            "five_hour": {"used_percentage": 23.5}, "seven_day": {"used_percentage": 41}}})
        self.assertEqual(line, "Opus | 5h 24% 7d 41%")


class Install(unittest.TestCase):
    def test_keeps_previous_status_line_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = os.path.join(tmp, "settings.json")
            with open(settings, "w") as f:
                json.dump({"theme": "dark", "statusLine": {"type": "command", "command": "bash ~/old.sh"}}, f)
            limits = os.path.join(tmp, "limits.json")
            with mock.patch.object(s, "LIMITS_PATH", limits), mock.patch.object(sys, "stdout", io.StringIO()):
                s.install(settings, os.path.join(tmp, "sl.py"))
                s.install(settings, os.path.join(tmp, "sl.py"))
            with open(settings) as f:
                d = json.load(f)
            with open(limits) as f:
                self.assertEqual(json.load(f)["chain"], "bash ~/old.sh")
            self.assertEqual(d["theme"], "dark")
            self.assertIn("sl.py", d["statusLine"]["command"])
            self.assertNotIn("\\", d["statusLine"]["command"])  # Git Bash eats backslashes
            self.assertTrue(os.path.exists(os.path.join(tmp, "sl.py")))


if __name__ == "__main__":
    unittest.main()
