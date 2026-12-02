"""Volumen por aplicacion: agrupacion pura y una lectura real que no cambia nada."""
import sys
import unittest
from unittest import mock

if sys.platform != "win32":  # pragma: no cover
    raise unittest.SkipTest("solo Windows")

from phonecontroller import appvolume  # noqa: E402


def raw(pid, exe, volume=1.0, muted=False, system=False):
    return {"pid": pid, "exe": exe, "volume": volume, "muted": muted, "system": system}


class AggregateTests(unittest.TestCase):
    def test_groups_by_exe(self):
        out = appvolume.aggregate([
            raw(30, r"C:\Program Files\Google\Chrome\Application\chrome.exe", 0.5),
            raw(10, r"\Device\HarddiskVolume3\Program Files\Google\Chrome\Application\CHROME.EXE", 0.8),
            raw(10, "chrome.exe", 0.2),
        ])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0], {"key": "chrome", "name": "Chrome", "pids": [10, 30], "volume": 80, "muted": False})

    def test_system_sounds(self):
        out = appvolume.aggregate([raw(0, None, 0.25, system=True)])
        self.assertEqual(out, [{"key": "system", "name": "Sonidos del sistema", "pids": [], "volume": 25, "muted": False}])

    def test_volume_is_max_and_rounded(self):
        out = appvolume.aggregate([raw(1, "spotify.exe", 0.374), raw(2, "Spotify.exe", 0.126)])
        self.assertEqual(out[0]["volume"], 37)
        self.assertEqual(out[0]["name"], "Spotify")
        out = appvolume.aggregate([raw(1, "vlc.exe", 1.5), raw(2, "x.exe", -0.2)])
        self.assertEqual({e["key"]: e["volume"] for e in out}, {"vlc": 100, "x": 0})

    def test_muted_only_when_all_muted(self):
        out = appvolume.aggregate([raw(1, "discord.exe", muted=True), raw(2, "discord.exe", muted=False)])
        self.assertFalse(out[0]["muted"])
        out = appvolume.aggregate([raw(1, "discord.exe", muted=True), raw(2, "discord.exe", muted=True)])
        self.assertTrue(out[0]["muted"])
        self.assertEqual(out[0]["name"], "Discord")

    def test_sorted_by_name_system_last(self):
        out = appvolume.aggregate([
            raw(0, None, system=True),
            raw(5, "spotify.exe"),
            raw(6, "zzz.exe"),
            raw(7, "msedge.exe"),
            raw(8, "firefox.exe"),
            raw(9, "Audacity.exe"),
        ])
        self.assertEqual([e["name"] for e in out], ["Audacity", "Edge", "Firefox", "Spotify", "Zzz", "Sonidos del sistema"])
        self.assertEqual(out[-1]["key"], "system")

    def test_names_and_fallbacks(self):
        out = {e["key"]: e["name"] for e in appvolume.aggregate([
            raw(1, "WindowsTerminal.exe"),
            raw(2, "obs64"),
            raw(3, ""),
            raw(0, None),
        ])}
        self.assertEqual(out, {"windowsterminal": "WindowsTerminal", "obs64": "Obs64",
                               "pid3": "Proceso 3", "desconocido": "Desconocido"})

    def test_empty(self):
        self.assertEqual(appvolume.aggregate([]), [])


class FakeSessions:
    """Sustituye el recorrido COM: entrega sesiones crudas con un objeto de volumen falso."""

    def __init__(self, raws):
        self.raws = raws

    def __call__(self, visit):
        for i, r in enumerate(self.raws):
            visit(r, "sav%d" % i)


class SetterTests(unittest.TestCase):
    def setUp(self):
        sessions = FakeSessions([
            raw(1, "chrome.exe", 0.3, muted=True),
            raw(2, r"C:\x\chrome.exe", 0.9),
            raw(3, "spotify.exe"),
            raw(0, None, system=True),
        ])
        patches = [mock.patch.object(appvolume, "_each_session", sessions),
                   mock.patch.object(appvolume, "_set_master"),
                   mock.patch.object(appvolume, "_set_session_mute")]
        self.master, self.mute = [p.start() for p in patches][1:]
        for p in patches:
            self.addCleanup(p.stop)

    def test_set_volume_every_session_and_unmute(self):
        self.assertEqual(appvolume.set_volume("chrome", 40), 2)
        self.assertEqual(self.master.call_args_list, [mock.call("sav0", 0.4), mock.call("sav1", 0.4)])
        self.assertEqual(self.mute.call_args_list, [mock.call("sav0", False), mock.call("sav1", False)])

    def test_set_volume_zero_keeps_mute_and_clamps(self):
        self.assertEqual(appvolume.set_volume("system", -5), 1)
        self.master.assert_called_once_with("sav3", 0.0)
        self.mute.assert_not_called()
        appvolume.set_volume("spotify", 150)
        self.master.assert_called_with("sav2", 1.0)

    def test_set_mute(self):
        self.assertEqual(appvolume.set_mute("chrome", True), 2)
        self.assertEqual(self.mute.call_args_list, [mock.call("sav0", True), mock.call("sav1", True)])
        self.master.assert_not_called()

    def test_unknown_key(self):
        with self.assertRaises(ValueError):
            appvolume.set_volume("nada", 50)
        with self.assertRaises(ValueError):
            appvolume.set_mute("nada", True)
        self.master.assert_not_called()
        self.mute.assert_not_called()


class LiveReadTests(unittest.TestCase):
    """Lee el mezclador real. No cambia ningun volumen ni silencio."""

    def test_list_sessions_well_formed(self):
        try:
            sessions = appvolume.list_sessions()
        except OSError as exc:
            self.skipTest(f"sin altavoz por defecto: {exc}")
        self.assertIsInstance(sessions, list)
        keys = [s["key"] for s in sessions]
        self.assertEqual(len(keys), len(set(keys)))
        for s in sessions:
            self.assertEqual(set(s), {"key", "name", "pids", "volume", "muted"})
            self.assertIsInstance(s["key"], str)
            self.assertTrue(s["key"])
            self.assertIsInstance(s["name"], str)
            self.assertIsInstance(s["pids"], list)
            self.assertTrue(all(isinstance(p, int) and p > 0 for p in s["pids"]))
            self.assertIsInstance(s["volume"], int)
            self.assertTrue(0 <= s["volume"] <= 100)
            self.assertIsInstance(s["muted"], bool)
        if "system" in keys:
            self.assertEqual(keys[-1], "system")

    def test_unknown_key_changes_nothing(self):
        try:
            with self.assertRaises(ValueError):
                appvolume.set_volume("clave-que-no-existe-xyz", 50)
        except OSError as exc:
            self.skipTest(f"sin altavoz por defecto: {exc}")


if __name__ == "__main__":
    unittest.main()
