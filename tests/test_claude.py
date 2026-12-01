import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from phonecontroller import claude


def ts(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def lines(*records):
    return [json.dumps(r).encode() for r in records]


def assistant(epoch, blocks, stop="tool_use", model="claude-opus-5-5", sidechain=False):
    return {"type": "assistant", "timestamp": ts(epoch), "cwd": r"C:\Dev\Proyecto", "gitBranch": "main",
            "isSidechain": sidechain, "requestedModel": model,
            "message": {"role": "assistant", "stop_reason": stop, "content": blocks}}


class AnalyzeTests(unittest.TestCase):
    def setUp(self):
        self.now = 2_000_000_000.0

    def test_turn_end_means_waiting(self):
        info = claude.analyze(lines(
            assistant(self.now - 30, [{"type": "text", "text": "hecho"}], stop="end_turn"),
            {"type": "system", "subtype": "turn_duration", "timestamp": ts(self.now - 29), "cwd": "C:\\x"},
            {"type": "ai-title", "aiTitle": "Arreglar el login"},
        ), now=self.now, mtime=self.now - 29)
        self.assertEqual(info["state"], "waiting")
        self.assertEqual(info["title"], "Arreglar el login")
        self.assertEqual(info["model"], "claude-opus-5-5")
        self.assertEqual(info["branch"], "main")

    def test_recent_tool_use(self):
        info = claude.analyze(lines(
            assistant(self.now - 5, [{"type": "tool_use", "name": "Bash", "input": {"command": "secreto"}}]),
        ), now=self.now, mtime=self.now - 5)
        self.assertEqual(info["state"], "tool")
        self.assertEqual(info["tool"], "Bash")
        self.assertNotIn("secreto", json.dumps(info))

    def test_old_tool_use_may_need_permission(self):
        info = claude.analyze(lines(
            assistant(self.now - 120, [{"type": "tool_use", "name": "Edit"}]),
        ), now=self.now, mtime=self.now - 120)
        self.assertEqual(info["state"], "blocked")

    def test_user_message_means_working(self):
        info = claude.analyze(lines(
            {"type": "user", "timestamp": ts(self.now - 3), "cwd": "C:\\x",
             "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}},
        ), now=self.now, mtime=self.now - 3)
        self.assertEqual(info["state"], "working")

    def test_stale_working_is_idle(self):
        info = claude.analyze(lines(
            {"type": "user", "timestamp": ts(self.now - 3600), "message": {"content": "hola"}},
        ), now=self.now, mtime=self.now - 3600)
        self.assertEqual(info["state"], "idle")

    def test_custom_title_wins_and_sidechain_ignored(self):
        info = claude.analyze(lines(
            {"type": "ai-title", "aiTitle": "Titulo automatico"},
            assistant(self.now - 10, [{"type": "text"}], stop="end_turn"),
            {"type": "custom-title", "customTitle": "Mi titulo"},
            assistant(self.now - 2, [{"type": "tool_use", "name": "Task"}], sidechain=True),
        ), now=self.now, mtime=self.now - 2)
        self.assertEqual(info["title"], "Mi titulo")
        self.assertEqual(info["state"], "waiting")

    def test_garbage_lines_are_skipped(self):
        info = claude.analyze([b"", b"{roto", b"[]", json.dumps({"type": "user", "timestamp": ts(self.now)}).encode()],
                              now=self.now, mtime=self.now)
        self.assertEqual(info["state"], "working")


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["PHONECONTROLLER_CLAUDE_DIR"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("PHONECONTROLLER_CLAUDE_DIR", None)
        self.tmp.cleanup()

    def _cfg(self, enabled=True, minutes=60):
        class C:
            def section(self, name):
                return {"enabled": enabled, "recent_minutes": minutes}
        return C()

    def test_scan_orders_and_counts(self):
        now = time.time()
        proj = Path(self.tmp.name) / "C--Dev-Proyecto"
        proj.mkdir()
        (proj / "aaaa1111.jsonl").write_bytes(b"\n".join(lines(
            assistant(now - 5, [{"type": "tool_use", "name": "Read"}]))))
        (proj / "bbbb2222.jsonl").write_bytes(b"\n".join(lines(
            assistant(now - 50, [{"type": "text"}], stop="end_turn"), {"type": "ai-title", "aiTitle": "Otra"})))
        old = proj / "cccc3333.jsonl"
        old.write_bytes(b"\n".join(lines(assistant(now - 9000, [{"type": "text"}], stop="end_turn"))))
        os.utime(old, (now - 9000, now - 9000))
        result = claude.ClaudeSessions(self._cfg()).scan(now=now)
        self.assertEqual([s["state"] for s in result["sessions"]], ["tool", "waiting"])
        self.assertEqual(result["active"], 1)
        self.assertEqual(result["attention"], 1)
        self.assertEqual(result["sessions"][0]["project"], "Proyecto")
        self.assertEqual(result["sessions"][1]["title"], "Otra")

    def test_disabled(self):
        result = claude.ClaudeSessions(self._cfg(enabled=False)).scan()
        self.assertEqual(result, {"enabled": False, "sessions": [], "active": 0})


if __name__ == "__main__":
    unittest.main()
