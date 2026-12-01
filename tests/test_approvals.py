import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from phonecontroller import approvals, claude_setup, paths
from phonecontroller.events import EventBus


class FakeConfig:
    def __init__(self, enabled=True, timeout=20):
        self.approvals = {"enabled": enabled, "timeout": timeout}

    def section(self, name):
        return dict(self.approvals)


PAYLOAD = {
    "hook_event_name": "PermissionRequest",
    "session_id": "abc",
    "transcript_path": "",
    "cwd": r"C:\Dev\Proyecto",
    "tool_name": "Bash",
    "tool_input": {"command": "npm run lint", "description": "Revisar el codigo"},
    "permission_suggestions": [
        {"type": "addRules", "rules": [{"toolName": "Bash", "ruleContent": "npm run lint"}],
         "behavior": "allow", "destination": "localSettings"},
        {"type": "setMode", "mode": "bypassPermissions", "destination": "session"},
        {"type": "addDirectories", "directories": ["C:\\"], "destination": "session"},
    ],
}


class DescribeTests(unittest.TestCase):
    def test_bash(self):
        title, fields, cut = approvals.describe("Bash", {"command": "ls", "description": "x"})
        self.assertEqual(title, "Ejecutar un comando")
        self.assertEqual(fields[0]["text"], "ls")
        self.assertFalse(cut)

    def test_edit_shows_old_and_new(self):
        _, fields, _ = approvals.describe("Edit", {"file_path": "a.py", "old_string": "x = 1", "new_string": "x = 2"})
        kinds = [f["kind"] for f in fields]
        self.assertEqual(kinds, ["path", "old", "new"])

    def test_long_input_is_flagged(self):
        _, fields, cut = approvals.describe("Write", {"file_path": "a", "content": "x" * (approvals.MAX_FIELD + 1)})
        self.assertTrue(cut)
        self.assertEqual(len(fields[1]["text"]), approvals.MAX_FIELD)

    def test_mcp_and_unknown(self):
        title, fields, _ = approvals.describe("mcp__github__create_issue", {"title": "t"})
        self.assertIn("create_issue", title)
        self.assertIn('"title"', fields[0]["text"])
        title, _, _ = approvals.describe("Rara", "texto")
        self.assertEqual(title, "Usar Rara")

    def test_session_rules_only_allow_addrules_in_session(self):
        rules = approvals.session_rules(PAYLOAD["permission_suggestions"])
        self.assertEqual(rules, [{"toolName": "Bash", "ruleContent": "npm run lint"}])
        self.assertEqual(approvals.session_rules(None), [])
        self.assertEqual(approvals.session_rules([{"type": "addRules", "behavior": "deny",
                                                   "rules": [{"toolName": "Bash"}]}]), [])


class CenterTests(unittest.TestCase):
    def make(self, enabled=True, timeout=20, panel_age=0.0):
        seen = time.time() - panel_age
        return approvals.ApprovalCenter(FakeConfig(enabled, timeout), EventBus(), lambda: seen, lambda p: "Mi sesion")

    def run_submit(self, center, payload=PAYLOAD):
        box = {}
        t = threading.Thread(target=lambda: box.setdefault("r", center.submit(dict(payload))))
        t.start()
        for _ in range(100):
            if center.pending():
                break
            time.sleep(0.02)
        return t, box

    def test_disabled_or_panel_closed_gives_no_decision_immediately(self):
        start = time.time()
        self.assertIsNone(self.make(enabled=False).submit(dict(PAYLOAD)))
        self.assertIsNone(self.make(panel_age=60).submit(dict(PAYLOAD)))
        self.assertLess(time.time() - start, 0.5)

    def test_no_ack_releases_to_pc(self):
        center = self.make()
        old = approvals.ACK_TIMEOUT
        approvals.ACK_TIMEOUT = 0.3
        try:
            self.assertIsNone(center.submit(dict(PAYLOAD)))
        finally:
            approvals.ACK_TIMEOUT = old
        self.assertEqual(center.history()[0]["outcome"], "sin panel visible")

    def test_allow(self):
        center = self.make()
        t, box = self.run_submit(center)
        req = center.pending()[0]
        self.assertEqual(req["session"], "Mi sesion")
        self.assertEqual(req["rules"], ["Bash(npm run lint)"])
        self.assertTrue(center.ack(req["id"]))
        self.assertEqual(center.decide(req["id"], "allow"), "permitida")
        t.join(2)
        self.assertEqual(box["r"], {"decision": "allow"})
        with self.assertRaises(ValueError):  # la primera decision gana
            center.decide(req["id"], "deny")

    def test_always_is_session_scoped(self):
        center = self.make()
        t, box = self.run_submit(center)
        rid = center.pending()[0]["id"]
        center.ack(rid)
        center.decide(rid, "always")
        t.join(2)
        update = box["r"]["updatedPermissions"]
        self.assertEqual(len(update), 1)
        self.assertEqual(update[0]["destination"], "session")
        self.assertEqual(update[0]["type"], "addRules")
        self.assertEqual(update[0]["behavior"], "allow")

    def test_deny_with_message_and_pc(self):
        center = self.make()
        t, box = self.run_submit(center)
        rid = center.pending()[0]["id"]
        center.ack(rid)
        center.decide(rid, "deny", "  usa yarn  ")
        t.join(2)
        self.assertEqual(box["r"], {"decision": "deny", "message": "usa yarn"})
        t, box = self.run_submit(center)
        rid = center.pending()[0]["id"]
        center.ack(rid)
        center.decide(rid, "pc")
        t.join(2)
        self.assertIsNone(box["r"])

    def test_truncated_cannot_be_allowed(self):
        center = self.make()
        big = dict(PAYLOAD, tool_name="Write", tool_input={"file_path": "a", "content": "x" * (approvals.MAX_FIELD + 5)})
        t, box = self.run_submit(center, big)
        req = center.pending()[0]
        self.assertTrue(req["truncated"])
        self.assertEqual(req["rules"], [])
        center.ack(req["id"])
        with self.assertRaises(ValueError):
            center.decide(req["id"], "allow")
        center.decide(req["id"], "deny")
        t.join(2)

    def test_timeout_and_bad_ids(self):
        center = self.make(timeout=0.3)
        t, box = self.run_submit(center)
        center.ack(center.pending()[0]["id"])
        t.join(3)
        self.assertIsNone(box["r"])
        self.assertEqual(center.history()[0]["outcome"], "caducada")
        with self.assertRaises(ValueError):
            center.decide("inventado", "allow")
        with self.assertRaises(ValueError):
            center.decide("x", "bypass")
        self.assertFalse(center.ack("inventado"))

    def test_wrong_event_ignored(self):
        self.assertIsNone(self.make().submit(dict(PAYLOAD, hook_event_name="PreToolUse")))
        self.assertIsNone(self.make().submit("no es un dict"))


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"
        self.other = {"type": "command", "command": "node other-hook.js", "timeout": 5}
        self.path.write_text(json.dumps({
            "model": "opus", "env": {"X": "1"},
            "hooks": {"PermissionRequest": [{"hooks": [self.other]}], "PreToolUse": [{"matcher": "Bash", "hooks": [self.other]}]},
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_install_is_idempotent_and_keeps_other_settings(self):
        st = claude_setup.install(self.path, python=r"C:\Python314\python.exe")
        self.assertTrue(st["installed"])
        self.assertEqual(st["others"], 1)
        claude_setup.install(self.path, python=r"C:\Python314\python.exe")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["model"], "opus")
        self.assertEqual(data["env"], {"X": "1"})
        perm = data["hooks"]["PermissionRequest"]
        ours = [h for e in perm for h in e["hooks"] if "claude_hook.py" in json.dumps(h)]
        self.assertEqual(len(ours), 1)
        self.assertIn(self.other, [h for e in perm for h in e["hooks"]])
        # misma forma minima que los hooks que ya funcionan: sin matcher ni async
        for event in ("PermissionRequest", "Notification", "Stop"):
            for entry in data["hooks"][event]:
                for h in entry["hooks"]:
                    if "claude_hook.py" in json.dumps(h):
                        self.assertNotIn("matcher", entry)
                        self.assertEqual(set(h), {"type", "command", "timeout"})
        backup = self.path.with_name("settings.json.phonecontroller.bak")
        self.assertTrue(backup.exists())
        # la copia es la original (sin PhoneController), aunque se instale dos veces
        self.assertNotIn("claude_hook.py", backup.read_text(encoding="utf-8"))

    def test_uninstall_removes_only_ours(self):
        claude_setup.install(self.path, python=r"C:\Python314\python.exe")
        st = claude_setup.uninstall(self.path)
        self.assertFalse(st["installed"])
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["hooks"]["PermissionRequest"], [{"hooks": [self.other]}])
        self.assertNotIn("Notification", data["hooks"])
        self.assertNotIn("Stop", data["hooks"])

    def test_invalid_json_is_never_overwritten(self):
        self.path.write_text("{roto", encoding="utf-8")
        with self.assertRaises(claude_setup.SetupError):
            claude_setup.install(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{roto")
        self.assertTrue(claude_setup.status(self.path)["error"])

    def test_missing_file_is_created(self):
        self.path.unlink()
        st = claude_setup.install(self.path, python=r"C:\Python314\python.exe")
        self.assertTrue(st["installed"])

    def test_command_forms(self):
        h = claude_setup._handler(r"C:\Python314\python.exe", r"C:\app\phonecontroller\helpers\claude_hook.py", "permission", 330, False)
        self.assertEqual(h["command"], "C:/Python314/python.exe -I C:/app/phonecontroller/helpers/claude_hook.py permission")
        h = claude_setup._handler(r"C:\Program Files\Python\python.exe", r"C:\app\phonecontroller\helpers\claude_hook.py", "stop", 10, True)
        self.assertEqual(h["command"], r"C:\Program Files\Python\python.exe")
        self.assertEqual(h["args"][-1], "stop")
        self.assertTrue(h["async"])


class HookScriptTests(unittest.TestCase):
    """El script del hook nunca debe bloquear a Claude Code ni permitir nada por su cuenta."""

    def run_hook(self, mode, stdin, home):
        env = dict(os.environ, PHONECONTROLLER_HOME=home)
        proc = subprocess.run([sys.executable, "-I", str(paths.HELPERS_DIR / "claude_hook.py"), mode],
                              input=stdin, capture_output=True, timeout=30, env=env)
        return proc.returncode, proc.stdout.decode()

    def _fake_agent(self, answer):
        import http.server

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.server.got = (self.path, self.headers.get("X-PC-Token"), json.loads(self.rfile.read(length)))
                body = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.handle_request, daemon=True).start()
        return srv

    def _with_agent(self, answer, mode="permission", payload=PAYLOAD):
        srv = self._fake_agent(answer)
        with tempfile.TemporaryDirectory() as home:
            Path(home, "config.json").write_text(json.dumps({"port": srv.server_address[1], "hook_token": "tok",
                                                             "approvals": {"timeout": 20}}), encoding="utf-8")
            code, out = self.run_hook(mode, json.dumps(payload).encode(), home)
        srv.server_close()
        return code, out, getattr(srv, "got", None)

    def test_deny_output(self):
        code, out, got = self._with_agent({"decision": "deny", "message": "usa yarn"})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                                  "decision": {"behavior": "deny", "message": "usa yarn"}}})
        self.assertEqual(got[0], "/api/hook/permission")
        self.assertEqual(got[1], "tok")

    def test_always_output_passes_session_rules(self):
        rules = [{"type": "addRules", "rules": [{"toolName": "Bash", "ruleContent": "npm run lint"}],
                  "behavior": "allow", "destination": "session"}]
        code, out, _ = self._with_agent({"decision": "allow", "updatedPermissions": rules})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["decision"], {"behavior": "allow", "updatedPermissions": rules})

    def test_no_decision_means_no_output(self):
        self.assertEqual(self._with_agent({"decision": None})[:2], (0, ""))

    def test_events_send_only_metadata(self):
        payload = {"hook_event_name": "Stop", "session_id": "s", "transcript_path": "t.jsonl", "cwd": "C:\\x",
                   "last_assistant_message": "secreto", "message": "secreto"}
        code, out, got = self._with_agent({"ok": True}, mode="stop", payload=payload)
        self.assertEqual((code, out), (0, ""))
        self.assertEqual(got[0], "/api/hook/event")
        self.assertNotIn("secreto", json.dumps(got[2]))
        self.assertEqual(got[2]["mode"], "stop")

    def test_fails_open_without_agent_or_config(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.run_hook("permission", json.dumps(PAYLOAD).encode(), home), (0, ""))
            Path(home, "config.json").write_text(json.dumps({"port": 1, "hook_token": "x"}), encoding="utf-8")
            self.assertEqual(self.run_hook("permission", json.dumps(PAYLOAD).encode(), home), (0, ""))
            self.assertEqual(self.run_hook("permission", b"no es json", home), (0, ""))
            self.assertEqual(self.run_hook("stop", b"{}", home), (0, ""))


if __name__ == "__main__":
    unittest.main()
