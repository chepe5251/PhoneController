import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from phonecontroller import aiusage

NOW = 1_800_000_000.0


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def token_count(ts, primary=10.0, secondary=40.0, resets_p=NOW + 3600, resets_s=NOW + 86400, limits=True):
    payload = {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 5}}}
    payload["rate_limits"] = {
        "limit_id": "codex", "plan_type": "plus",
        "primary": {"used_percent": primary, "window_minutes": 300, "resets_at": int(resets_p)},
        "secondary": {"used_percent": secondary, "window_minutes": 10080, "resets_at": int(resets_s)},
        "credits": {"has_credits": False, "unlimited": False, "balance": "0"},
        "rate_limit_reached_type": None,
    } if limits else None
    return {"timestamp": iso(ts), "type": "event_msg", "payload": payload}


def event(ts, kind):
    return {"timestamp": iso(ts), "type": "event_msg", "payload": {"type": kind}}


def meta(cwd):
    return {"timestamp": iso(NOW - 600), "type": "session_meta", "payload": {"id": "x", "cwd": cwd, "base_instructions": {"text": "y" * 3000}}}


def assistant(ts, rid, out=100, inp=5, cw=1000, cr=20000, model="claude-test-1", block=0):
    return {"type": "assistant", "timestamp": iso(ts), "requestId": rid, "apiBlockIndex": block,
            "message": {"id": "msg_" + rid, "model": model, "role": "assistant", "content": [{"type": "text", "text": "hola"}],
                        "usage": {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": cw,
                                  "cache_read_input_tokens": cr, "iterations": [{"input_tokens": inp, "output_tokens": out}]}}}


def write_jsonl(path, records, mtime=None, trailing=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
        fh.write(trailing)
    if mtime:
        os.utime(path, (mtime, mtime))


class CodexLimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def files(self):
        return aiusage._codex_files(self.root)

    def test_reads_latest_event(self):
        write_jsonl(self.root / "2026/01/01/rollout-a.jsonl", [meta("C:/x/proj"), token_count(NOW - 500, 5), token_count(NOW - 100, 12)], NOW - 100)
        lim = aiusage.codex_limits(self.files(), NOW)
        self.assertEqual(lim["plan"], "plus")
        self.assertEqual([w["used"] for w in lim["windows"]], [12.0, 40.0])
        self.assertEqual([w["minutes"] for w in lim["windows"]], [300, 10080])
        self.assertFalse(any(w["expired"] for w in lim["windows"]))
        self.assertEqual(lim["as_of"], int(NOW - 100))

    def test_newest_by_timestamp_across_files(self):
        # el archivo mas reciente por fecha de modificacion tiene un evento mas antiguo
        write_jsonl(self.root / "a/rollout-old.jsonl", [token_count(NOW - 50, 33)], NOW - 1000)
        write_jsonl(self.root / "b/rollout-new.jsonl", [token_count(NOW - 900, 7)], NOW - 10)
        lim = aiusage.codex_limits(self.files(), NOW)
        self.assertEqual(lim["windows"][0]["used"], 33.0)

    def test_expired_windows_are_flagged_not_zeroed(self):
        write_jsonl(self.root / "rollout-a.jsonl", [token_count(NOW - 20 * 86400, 3, 65, NOW - 19 * 86400, NOW - 14 * 86400)], NOW - 20 * 86400)
        lim = aiusage.codex_limits(self.files(), NOW)
        self.assertTrue(all(w["expired"] for w in lim["windows"]))
        self.assertEqual(lim["windows"][1]["used"], 65.0)

    def test_null_limits_and_garbage_are_tolerated(self):
        write_jsonl(self.root / "rollout-a.jsonl", [token_count(NOW - 300, 9), token_count(NOW - 100, limits=False)],
                    NOW - 100, trailing='{"broken": ')
        lim = aiusage.codex_limits(self.files(), NOW)
        self.assertEqual(lim["windows"][0]["used"], 9.0)

    def test_no_data(self):
        self.assertIsNone(aiusage.codex_limits(self.files(), NOW))
        write_jsonl(self.root / "rollout-a.jsonl", [meta("C:/x/p"), event(NOW - 10, "task_started")], NOW - 10)
        self.assertIsNone(aiusage.codex_limits(self.files(), NOW))

    def test_percent_is_clamped(self):
        write_jsonl(self.root / "rollout-a.jsonl", [token_count(NOW - 10, 140, -5)], NOW - 10)
        lim = aiusage.codex_limits(self.files(), NOW)
        self.assertEqual([w["used"] for w in lim["windows"]], [100.0, 0.0])


class CodexSessionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_states_and_titles(self):
        write_jsonl(self.root / "rollout-work.jsonl", [meta("C:/dev/alpha"), event(NOW - 30, "task_started")], NOW - 20)
        write_jsonl(self.root / "rollout-done.jsonl", [meta("/home/u/beta"), event(NOW - 90, "task_started"), event(NOW - 60, "task_complete")], NOW - 60)
        write_jsonl(self.root / "rollout-old.jsonl", [meta("C:/dev/gamma"), event(NOW - 9000, "task_started")], NOW - 9000)
        sessions = aiusage.codex_sessions(aiusage._codex_files(self.root), NOW, window=1800)
        by_title = {s["title"]: s for s in sessions}
        self.assertEqual(set(by_title), {"alpha", "beta"})
        self.assertEqual(by_title["alpha"]["state"], "working")
        self.assertEqual(by_title["beta"]["state"], "waiting")
        self.assertEqual(by_title["beta"]["age"], 60)

    def test_stale_working_becomes_idle(self):
        write_jsonl(self.root / "rollout-s.jsonl", [meta("C:/dev/x"), event(NOW - 1200, "task_started")], NOW - 1200)
        sessions = aiusage.codex_sessions(aiusage._codex_files(self.root), NOW, window=1800)
        self.assertEqual(sessions[0]["state"], "idle")


class ClaudeTokensTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.tokens = aiusage.ClaudeTokens(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dedupes_blocks_and_includes_subagents(self):
        main = self.root / "proj" / "s1.jsonl"
        sub = self.root / "proj" / "s1" / "subagents" / "agent-1.jsonl"
        write_jsonl(main, [
            {"type": "user", "timestamp": iso(NOW - 100), "message": {"role": "user", "content": "x"}},
            assistant(NOW - 90, "r1", out=100, block=0), assistant(NOW - 90, "r1", out=100, block=1),
            assistant(NOW - 6 * 3600, "r2", out=50),
        ], NOW - 10)
        write_jsonl(sub, [assistant(NOW - 80, "r3", out=7, model="claude-other")], NOW - 10)
        self.tokens.update(NOW)
        tot = self.tokens.totals(NOW)
        self.assertEqual(tot["h5"]["requests"], 2)
        self.assertEqual(tot["h5"]["output"], 107)
        self.assertEqual(tot["d7"]["requests"], 3)
        self.assertEqual(tot["d7"]["output"], 157)
        self.assertEqual(tot["d7"]["cache_read"], 60000)
        self.assertEqual(tot["models"][0], {"model": "claude-test-1", "output": 150})

    def test_skips_non_claude_and_old(self):
        write_jsonl(self.root / "p" / "s.jsonl", [
            assistant(NOW - 50, "a", model="<synthetic>"), assistant(NOW - 8 * 86400, "b"), assistant(NOW - 50, "c"),
        ], NOW - 10)
        self.tokens.update(NOW)
        self.assertEqual(self.tokens.totals(NOW)["d7"]["requests"], 1)

    def test_incremental_and_partial_line(self):
        path = self.root / "p" / "s.jsonl"
        partial = json.dumps(assistant(NOW - 40, "r2", out=9))
        write_jsonl(path, [assistant(NOW - 50, "r1", out=5)], NOW - 10, trailing=partial[:30])
        self.tokens.update(NOW)
        self.assertEqual(self.tokens.totals(NOW)["d7"]["output"], 5)
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(partial[30:] + "\n")
        os.utime(path, (NOW - 5, NOW - 5))
        self.tokens.update(NOW)
        self.assertEqual(self.tokens.totals(NOW)["d7"]["output"], 14)
        self.tokens.update(NOW)  # sin cambios: no se cuenta dos veces
        self.assertEqual(self.tokens.totals(NOW)["d7"]["requests"], 2)

    def test_rewritten_file_is_reread_without_double_count(self):
        path = self.root / "p" / "s.jsonl"
        write_jsonl(path, [assistant(NOW - 50, "r1"), assistant(NOW - 40, "r2")], NOW - 10)
        self.tokens.update(NOW)
        write_jsonl(path, [assistant(NOW - 50, "r1")], NOW - 5)
        self.tokens.update(NOW)
        self.assertEqual(self.tokens.totals(NOW)["d7"]["requests"], 2)

    def test_old_requests_are_pruned(self):
        write_jsonl(self.root / "p" / "s.jsonl", [assistant(NOW - 100, "r1")], NOW - 10)
        self.tokens.update(NOW)
        later = NOW + 8 * 86400
        os.utime(self.root / "p" / "s.jsonl", (later - 10, later - 10))
        self.tokens.update(later)
        self.assertEqual(self.tokens.totals(later)["d7"]["requests"], 0)

    def test_missing_root(self):
        tokens = aiusage.ClaudeTokens(self.root / "nope")
        tokens.update(NOW)
        self.assertEqual(tokens.totals(NOW)["h5"]["requests"], 0)


class WslTest(unittest.TestCase):
    def test_parse_utf16(self):
        raw = "Ubuntu\r\nteam-claude\r\n".encode("utf-16-le")
        self.assertEqual(aiusage.parse_wsl_list(raw), ["Ubuntu", "team-claude"])

    def test_parse_empty_and_messages(self):
        self.assertEqual(aiusage.parse_wsl_list(b""), [])
        self.assertEqual(aiusage.parse_wsl_list("No hay distribuciones en ejecucion.\r\n".encode("utf-16-le")), [])

    def test_running_uses_only_list_command(self):
        fake = mock.Mock(returncode=0, stdout="Ubuntu\r\n".encode("utf-16-le"))
        with mock.patch.object(aiusage, "_wsl_exe", return_value="wsl.exe"), \
                mock.patch.object(aiusage.subprocess, "run", return_value=fake) as run:
            self.assertEqual(aiusage.wsl_running(), ["Ubuntu"])
        args = run.call_args[0][0]
        self.assertEqual(args[1:], ["-l", "--running", "-q"])

    def test_running_failure(self):
        with mock.patch.object(aiusage, "_wsl_exe", return_value=None):
            self.assertEqual(aiusage.wsl_running(), [])
        with mock.patch.object(aiusage, "_wsl_exe", return_value="wsl.exe"), \
                mock.patch.object(aiusage.subprocess, "run", side_effect=OSError):
            self.assertEqual(aiusage.wsl_running(), [])


class ServiceTest(unittest.TestCase):
    def test_disabled_and_enabled(self):
        sections = {"features": {"ai_usage": False}, "claude": {"recent_minutes": 30}}
        cfg = mock.Mock()
        cfg.section.side_effect = lambda name: sections[name]
        svc = aiusage.AIUsage(cfg)
        self.assertEqual(svc.scan(NOW), {"enabled": False})
        sections["features"]["ai_usage"] = True
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"PHONECONTROLLER_CODEX_DIR": tmp, "PHONECONTROLLER_CLAUDE_DIR": tmp}), \
                mock.patch.object(aiusage, "wsl_running", return_value=[]):
            out = svc.scan(time.time())
        self.assertTrue(out["enabled"])
        self.assertIsNone(out["codex"]["limits"])
        self.assertEqual(out["codex"]["sessions"], [])
        self.assertEqual(out["wsl"], [])
        json.dumps(out)


if __name__ == "__main__":
    unittest.main()
