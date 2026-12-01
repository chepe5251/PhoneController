import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from phonecontroller import alerts, catalog, config as cfg, files, github
from phonecontroller.agent import Agent
from phonecontroller.events import EventBus


class MacroTests(unittest.TestCase):
    def test_parse(self):
        steps = cfg.parse_macro("# abrir bloc\nkeys win+r\nwait 300\ntext notepad\nkeys enter\n\napp notepad.exe | --x\nurl https://a.b\nbuiltin lock")
        self.assertEqual([s[0] for s in steps], ["keys", "wait", "text", "keys", "app", "url", "builtin"])
        self.assertEqual(steps[4], ("app", "notepad.exe", "--x"))

    def test_invalid(self):
        bad = ["", "# solo comentario", "rm -rf /", "keys ctrl+banana", "wait 5", "wait 20000", "url file:///c:/x",
               "builtin shutdown", "builtin nada", "text " + "x" * 501, "\n".join(["wait 9000"] * 7),
               "\n".join(["keys a"] * 41), "app "]
        for text in bad:
            with self.assertRaises(ValueError, msg=text[:30]):
                cfg.parse_macro(text)

    def test_shortcut_validation(self):
        clean = cfg.validate_shortcut({"label": "M", "type": "macro", "value": "keys win+d\r\nwait 100"}, 0, set())
        self.assertEqual(clean["value"], "keys win+d\nwait 100")
        with self.assertRaises(cfg.ValidationError):
            cfg.validate_shortcut({"label": "M", "type": "macro", "value": "format c:"}, 0, set())


class ConfigExtrasTests(unittest.TestCase):
    def test_alerts_and_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = cfg.Config(Path(tmp) / "config.json")
            c.update({"alerts": {"cpu_threshold": 80, "minutes": 2}, "panel": {"ambient_minutes": 10},
                      "features": {"github": True, "files": False}})
            self.assertEqual(c.section("alerts")["cpu_threshold"], 80)
            self.assertEqual(c.section("panel")["ambient_minutes"], 10)
            self.assertTrue(c.section("features")["github"])
            for bad in ({"alerts": {"cpu_threshold": 10}}, {"alerts": {"battery_pct": 99}}, {"panel": {"ambient_minutes": 0}}):
                with self.assertRaises(cfg.ValidationError):
                    c.update(bad)

    def test_confirm_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = cfg.Config(Path(tmp) / "config.json")
            c.update({"shortcuts": [{"label": "Apagar", "icon": "power", "type": "builtin", "value": "shutdown"},
                                    {"label": "Bloquear", "icon": "lock", "type": "builtin", "value": "lock"}]})
            flags = [s["confirm"] for s in c.public_shortcuts()]
            self.assertEqual(flags, [True, False])


class ConfirmEnforcementTests(unittest.TestCase):
    """El agente exige la confirmacion aunque el movil no la pida."""

    def setUp(self):
        self.fake = mock.Mock()
        self.fake.config.shortcut.side_effect = lambda sid: {"id": sid, "type": "builtin", "value": "shutdown"} if sid == "off" else None
        self.fake.actions.run_shortcut.return_value = "Apagar"
        self.fake.actions.run_builtin.return_value = "Apagar"

    def test_requires_confirmed(self):
        ok, msg = Agent.run_action(self.fake, {"id": "off"})
        self.assertFalse(ok)
        self.assertIn("Manten", msg)
        self.fake.actions.run_shortcut.assert_not_called()
        ok, _ = Agent.run_action(self.fake, {"builtin": "restart"})
        self.assertFalse(ok)
        ok, _ = Agent.run_action(self.fake, {"id": "off", "confirmed": True})
        self.assertTrue(ok)
        self.fake.actions.run_shortcut.assert_called_once_with("off")

    def test_every_confirm_builtin_exists(self):
        for name in catalog.CONFIRM_BUILTINS:
            self.assertIn(name, catalog.BUILTIN_ACTIONS)


class FilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["PHONECONTROLLER_HOME"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("PHONECONTROLLER_HOME", None)
        self.tmp.cleanup()

    def test_safe_name(self):
        self.assertEqual(files.safe_name("foto.jpg"), "foto.jpg")
        self.assertEqual(files.safe_name("..\\..\\Windows\\system32\\evil.dll"), "evil.dll")
        self.assertEqual(files.safe_name("a/b/c:d?.txt"), "c_d_.txt")
        self.assertEqual(files.safe_name("CON.txt"), "_CON.txt")
        self.assertEqual(files.safe_name("..."), "archivo")
        self.assertEqual(files.safe_name(""), "archivo")

    def test_save_list_resolve_delete(self):
        inbox = files.Inbox()
        info = inbox.save("hola.txt", io.BytesIO(b"hola"), 4)
        self.assertEqual(info, {"name": "hola.txt", "size": 4})
        second = inbox.save("hola.txt", io.BytesIO(b"adios"), 5)
        self.assertEqual(second["name"], "hola (2).txt")
        names = [f["name"] for f in inbox.list()]
        self.assertCountEqual(names, ["hola.txt", "hola (2).txt"])
        self.assertIsNotNone(inbox.resolve("hola.txt"))
        for evil in ("..\\config.json", "../notas.md", "C:\\Windows\\win.ini", "nada.txt"):
            self.assertIsNone(inbox.resolve(evil), evil)
        self.assertTrue(inbox.delete("hola.txt"))
        self.assertFalse(inbox.delete("hola.txt"))

    def test_upload_limits_and_cut(self):
        inbox = files.Inbox()
        with self.assertRaises(ValueError):
            inbox.save("x", io.BytesIO(b""), 0)
        with self.assertRaises(ValueError):
            inbox.save("x", io.BytesIO(b""), files.MAX_UPLOAD + 1)
        with self.assertRaises(ValueError):  # la subida se corta antes de tiempo
            inbox.save("cortado.bin", io.BytesIO(b"abc"), 10)
        self.assertEqual(inbox.list(), [])

    def test_notes(self):
        notes = files.Notes()
        notes.add("primera idea")
        notes.add("segunda\ncon dos lineas")
        recent = notes.recent()
        self.assertEqual([n["text"] for n in recent], ["segunda\ncon dos lineas", "primera idea"])
        with self.assertRaises(ValueError):
            notes.add("   ")
        self.assertTrue(notes.path.read_text(encoding="utf-8").startswith("# Notas de PhoneController"))


class AlertTests(unittest.TestCase):
    def make(self, snap, **overrides):
        conf = dict(cfg.DEFAULTS["alerts"], **overrides)
        config = mock.Mock()
        config.section.return_value = conf
        monitor = mock.Mock()
        monitor.snapshot.return_value = snap
        bus = EventBus()
        return alerts.AlertMonitor(config, monitor, bus), bus

    def test_cpu_needs_sustained_load_and_cooldown(self):
        mon, bus = self.make({"cpu": 97, "mem": {"pct": 40}, "drives": [], "battery": None}, minutes=1)
        with mock.patch("phonecontroller.alerts.time.time", return_value=1000):
            mon._check_resources()
        self.assertEqual(bus.since(0), [])
        with mock.patch("phonecontroller.alerts.time.time", return_value=1061):
            mon._check_resources()
        self.assertEqual(len(bus.since(0)), 1)
        with mock.patch("phonecontroller.alerts.time.time", return_value=1200):
            mon._check_resources()
        self.assertEqual(len(bus.since(0)), 1)  # enfriamiento de 30 min

    def test_disk_and_battery(self):
        snap = {"cpu": 5, "mem": {"pct": 40}, "drives": [{"name": "C:", "free": 3 * 2**30}],
                "battery": {"pct": 10, "ac": False}}
        mon, bus = self.make(snap)
        mon._check_resources()
        kinds = sorted(e["data"]["alert"] for e in bus.since(0))
        self.assertEqual(kinds, ["battery", "diskC:"])

    def test_watch(self):
        mon, bus = self.make({})
        with self.assertRaises(ValueError):
            mon.watch("no-existe-este-proceso-xyz")
        with self.assertRaises(ValueError):
            mon.watch("..\\evil")
        with mock.patch("phonecontroller.alerts.process_counts", return_value={"build": 2}):
            self.assertEqual(mon.watch("build.exe"), "build")
        self.assertEqual([w["name"] for w in mon.watches()], ["build"])
        with mock.patch("phonecontroller.alerts.process_counts", return_value={"build": 1}):
            mon._check_watches()
        self.assertEqual(bus.since(0), [])
        with mock.patch("phonecontroller.alerts.process_counts", return_value={}):
            mon._check_watches()
        events = bus.since(0)
        self.assertEqual(events[0]["kind"], "process")
        self.assertEqual(mon.watches(), [])

    def test_process_counts_sees_python(self):
        counts = alerts.process_counts()
        self.assertTrue(counts.get("python") or counts.get("pythonw"))


class GitHubTests(unittest.TestCase):
    def test_parse(self):
        data = {"data": {"viewer": {"login": "yo", "pullRequests": {"nodes": [
            {"number": 7, "title": "Arreglo", "url": "u", "isDraft": False, "reviewDecision": "APPROVED",
             "repository": {"nameWithOwner": "yo/repo"},
             "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE"}}}]}},
            {"number": 8, "title": "Sin CI", "url": "u2", "repository": {"nameWithOwner": "yo/repo"},
             "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}}]}},
            "search": {"issueCount": 1, "nodes": [{"number": 3, "title": "Revisame", "url": "u3",
                                                   "repository": {"nameWithOwner": "otro/repo"}, "author": {"login": "ana"}}]}}}
        out = github.parse(data)
        self.assertEqual(out["login"], "yo")
        self.assertEqual([p["ci"] for p in out["mine"]], ["FAILURE", None])
        self.assertEqual(out["review"][0]["author"], "ana")
        self.assertEqual(out["review_count"], 1)
        self.assertEqual(github.parse({})["mine"], [])

    def test_ci_change_emits_event(self):
        config = mock.Mock()
        config.section.return_value = {"github": True}
        bus = EventBus()
        gh = github.GitHub(config, bus)
        pr = {"number": 1, "title": "t", "url": "u", "repository": {"nameWithOwner": "a/b"}}

        def answer(state):
            node = dict(pr, commits={"nodes": [{"commit": {"statusCheckRollup": {"state": state}}}]})
            payload = json.dumps({"data": {"viewer": {"login": "x", "pullRequests": {"nodes": [node]}}, "search": {}}})
            return mock.Mock(returncode=0, stdout=payload.encode(), stderr=b"")

        with mock.patch("phonecontroller.github.gh_path", return_value="gh"), \
                mock.patch("phonecontroller.github.subprocess.run", side_effect=[answer("PENDING"), answer("SUCCESS")]):
            gh._refresh()
            self.assertEqual(bus.since(0), [])
            gh._refresh()
        events = bus.since(0)
        self.assertEqual(len(events), 1)
        self.assertIn("paso", events[0]["title"])


if __name__ == "__main__":
    unittest.main()
