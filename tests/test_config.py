import json
import tempfile
import unittest
from pathlib import Path

from phonecontroller import config as cfg


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_defaults_and_tokens(self):
        c = cfg.Config(self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["port"], cfg.DEFAULT_PORT)
        self.assertGreaterEqual(len(c.panel_token), 24)
        self.assertGreaterEqual(len(c.admin_token), 24)
        self.assertNotEqual(c.panel_token, c.admin_token)
        self.assertEqual(len(c.data["shortcuts"]), len(cfg.DEFAULT_SHORTCUTS))
        ids = [s["id"] for s in c.data["shortcuts"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_tokens_persist(self):
        first = cfg.Config(self.path)
        second = cfg.Config(self.path)
        self.assertEqual(first.panel_token, second.panel_token)
        self.assertEqual(first.admin_token, second.admin_token)

    def test_corrupt_file_is_backed_up(self):
        self.path.write_text("{no es json", encoding="utf-8")
        c = cfg.Config(self.path)
        self.assertTrue(self.path.with_suffix(".broken.json").exists())
        self.assertEqual(c.port, cfg.DEFAULT_PORT)

    def test_public_shortcuts_hide_values(self):
        c = cfg.Config(self.path)
        for item in c.public_shortcuts():
            self.assertEqual(set(item), {"id", "label", "icon", "confirm"})

    def test_settings_view_has_no_tokens(self):
        view = cfg.Config(self.path).settings_view()
        self.assertNotIn("panel_token", view)
        self.assertNotIn("admin_token", view)

    def test_update_and_listeners(self):
        c = cfg.Config(self.path)
        seen = []
        c.on_change(seen.append)
        changed = c.update({"panel": {"dim_level": 40, "clock_seconds": True}})
        self.assertEqual(changed, ["panel"])
        self.assertEqual(seen, [{"panel"}])
        again = cfg.Config(self.path)
        self.assertEqual(again.section("panel")["dim_level"], 40)
        self.assertTrue(again.section("panel")["clock_seconds"])

    def test_update_rejects_unknown_section(self):
        c = cfg.Config(self.path)
        with self.assertRaises(cfg.ValidationError):
            c.update({"tokens": {}})
        with self.assertRaises(cfg.ValidationError):
            c.update({"port": 9999})

    def test_weather_needs_coordinates(self):
        c = cfg.Config(self.path)
        with self.assertRaises(cfg.ValidationError):
            c.update({"weather": {"enabled": True}})
        c.update({"weather": {"enabled": True, "name": "Madrid", "latitude": 40.4168, "longitude": -3.7038}})
        self.assertTrue(c.section("weather")["enabled"])

    def test_panel_time_format(self):
        c = cfg.Config(self.path)
        with self.assertRaises(cfg.ValidationError):
            c.update({"panel": {"dim_start": "25:00"}})
        with self.assertRaises(cfg.ValidationError):
            c.update({"panel": {"dim_level": 5}})

    def test_panel_language(self):
        c = cfg.Config(self.path)
        self.assertEqual(c.section("panel")["language"], "auto")
        c.update({"panel": {"language": "en"}})
        self.assertEqual(cfg.Config(self.path).section("panel")["language"], "en")
        for bad in ("fr", "", None, 1, "EN"):
            with self.assertRaises(cfg.ValidationError):
                c.update({"panel": {"language": bad}})

    def test_features_bools(self):
        c = cfg.Config(self.path)
        c.update({"features": {"screen": False}})
        self.assertFalse(c.section("features")["screen"])
        with self.assertRaises(cfg.ValidationError):
            c.update({"features": {"remote": "si"}})

    def test_invalid_sections_in_file_fall_back(self):
        self.path.write_text(json.dumps({"panel": {"dim_level": 999}, "shortcuts": "x", "port": 80}), encoding="utf-8")
        c = cfg.Config(self.path)
        self.assertEqual(c.section("panel")["dim_level"], cfg.DEFAULTS["panel"]["dim_level"])
        self.assertEqual(len(c.data["shortcuts"]), len(cfg.DEFAULT_SHORTCUTS))
        self.assertEqual(c.port, cfg.DEFAULT_PORT)


class ShortcutValidationTests(unittest.TestCase):
    def check(self, item):
        return cfg.validate_shortcut(item, 0, set())

    def test_valid_types(self):
        self.assertEqual(self.check({"label": "A", "icon": "lock", "type": "builtin", "value": "lock"})["type"], "builtin")
        self.assertEqual(self.check({"label": "A", "type": "url", "value": "https://example.com"})["icon"], "app")
        self.assertEqual(self.check({"label": "A", "type": "keys", "value": "Ctrl + Shift + Esc"})["value"], "ctrl+shift+esc")
        app = self.check({"label": "A", "type": "app", "value": "notepad.exe", "args": "--x"})
        self.assertEqual(app["args"], "--x")
        self.assertEqual(self.check({"label": "A", "type": "text", "value": "hola\nmundo"})["value"], "hola\nmundo")

    def test_rejects_dangerous_urls(self):
        for url in ("file:///C:/Windows/System32/cmd.exe", "javascript:alert(1)", "ms-msdt:x", "search-ms:x", "sin-esquema"):
            with self.assertRaises(cfg.ValidationError, msg=url):
                self.check({"label": "A", "type": "url", "value": url})

    def test_rejects_bad_values(self):
        bad = [
            {"label": "", "type": "url", "value": "https://x"},
            {"label": "A", "type": "nope", "value": "x"},
            {"label": "A", "icon": "nope", "type": "url", "value": "https://x"},
            {"label": "A", "type": "builtin", "value": "format_c"},
            {"label": "A", "type": "keys", "value": "ctrl+banana"},
            {"label": "A", "type": "text", "value": "x" * 2001},
            {"label": "A\x07", "type": "url", "value": "https://x"},
            "no es un objeto",
        ]
        for item in bad:
            with self.assertRaises(cfg.ValidationError, msg=str(item)[:40]):
                self.check(item)

    def test_duplicate_ids_are_replaced(self):
        items = [{"id": "s1", "label": "A", "type": "url", "value": "https://a"},
                 {"id": "s1", "label": "B", "type": "url", "value": "https://b"}]
        clean = cfg.validate_shortcuts(items)
        self.assertEqual(clean[0]["id"], "s1")
        self.assertNotEqual(clean[1]["id"], "s1")

    def test_limit(self):
        items = [{"label": "A", "type": "url", "value": "https://a"}] * (cfg.MAX_SHORTCUTS + 1)
        with self.assertRaises(cfg.ValidationError):
            cfg.validate_shortcuts(items)


if __name__ == "__main__":
    unittest.main()
