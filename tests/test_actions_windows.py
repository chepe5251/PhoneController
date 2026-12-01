"""Pruebas que usan la API de Windows sin cambiar nada del equipo."""
import sys
import time
import unittest
from unittest import mock

if sys.platform != "win32":  # pragma: no cover
    raise unittest.SkipTest("solo Windows")

from phonecontroller import actions, catalog, remote, system  # noqa: E402


class FakeConfig:
    def __init__(self, items):
        self.items = {i["id"]: i for i in items}

    def shortcut(self, sid):
        return dict(self.items[sid]) if sid in self.items else None


class ActionRunnerTests(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig([
            {"id": "k", "label": "Copiar", "icon": "clipboard", "type": "keys", "value": "ctrl+c"},
            {"id": "t", "label": "Texto", "icon": "file", "type": "text", "value": "hola"},
            {"id": "b", "label": "Bloquear", "icon": "lock", "type": "builtin", "value": "lock"},
        ])
        self.runner = actions.ActionRunner(self.cfg, audio=mock.Mock())

    def test_unknown_shortcut(self):
        with self.assertRaises(actions.ActionError):
            self.runner.run_shortcut("nada")
        with self.assertRaises(actions.ActionError):
            self.runner.run_builtin("format_c")

    def test_dispatch_without_touching_windows(self):
        with mock.patch("phonecontroller.keys.send_combo") as combo, mock.patch("phonecontroller.keys.type_text") as text, \
                mock.patch.object(actions.ActionRunner, "_b_lock") as lock:
            self.assertEqual(self.runner.run_shortcut("k"), "Copiar")
            combo.assert_called_once_with("ctrl+c")
            self.runner.run_shortcut("t")
            text.assert_called_once_with("hola")
            self.runner.run_shortcut("b")
            lock.assert_called_once()

    def test_debounce(self):
        with mock.patch("phonecontroller.keys.send_combo") as combo:
            self.runner.run_shortcut("k")
            self.runner.run_shortcut("k")
            self.assertEqual(combo.call_count, 1)
            time.sleep(actions.ActionRunner.MIN_INTERVAL + 0.05)
            self.runner.run_shortcut("k")
            self.assertEqual(combo.call_count, 2)

    def test_every_builtin_has_handler(self):
        for name in catalog.BUILTIN_ACTIONS:
            self.assertTrue(hasattr(actions.ActionRunner, "_b_" + name), name)


class RemoteTests(unittest.TestCase):
    def test_key_allowlist(self):
        with self.assertRaises(ValueError):
            remote.key("win+r")
        with mock.patch("phonecontroller.keys.send_combo") as combo:
            remote.key("alt+tab")
            combo.assert_called_once_with("alt+tab")

    def test_every_remote_key_parses(self):
        from phonecontroller import keys
        for name in remote.REMOTE_KEYS:
            keys.parse_combo(name)

    def test_virtual_screen(self):
        x, y, w, h = remote.virtual_screen()
        self.assertGreater(w, 0)
        self.assertGreater(h, 0)


class SystemTests(unittest.TestCase):
    def test_static_readers(self):
        self.assertGreater(system.memory()["total"], 0)
        self.assertTrue(system.drives())
        self.assertGreater(system.uptime(), 0)

    def test_monitor_samples(self):
        mon = system.SystemMonitor(interval=0.3)
        mon.start()
        # Crear los contadores de Windows puede tardar con el PC ocupado: esperar a la primera muestra
        deadline = time.time() + 6
        snap = mon.snapshot()
        while "cpu" not in snap and time.time() < deadline:
            time.sleep(0.2)
            snap = mon.snapshot()
        mon.stop()
        for key in ("cpu", "mem", "drives", "history", "procs", "host", "threads"):
            self.assertIn(key, snap)
        self.assertTrue(snap["history"]["cpu"])


if __name__ == "__main__":
    unittest.main()
