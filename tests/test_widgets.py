import json
import re
import unittest
from pathlib import Path

from phonecontroller import catalog, config, widgets

ROOT = Path(__file__).resolve().parent.parent


class TemplatesTest(unittest.TestCase):
    def test_every_template_validates(self):
        for key in widgets.TEMPLATES:
            with self.subTest(template=key):
                layout = widgets.template_layout(key)
                self.assertEqual(layout["template"], key)
                self.assertEqual(layout["builtin"], list(widgets.BUILTIN_PAGES))
                self.assertLessEqual(len(layout["pages"]), widgets.MAX_PAGES)
                for page in layout["pages"]:
                    self.assertTrue(page["widgets"])

    def test_default_is_classic_home(self):
        layout = widgets.default_dashboard()
        self.assertEqual(layout["template"], "clasico")
        types = [w["type"] for w in layout["pages"][0]["widgets"]]
        self.assertEqual(types[:5], ["clock", "cpu", "ram", "gpu", "disk"])

    def test_ids_are_unique_and_valid(self):
        layout = widgets.template_layout("desarrollo")
        ids = [p["id"] for p in layout["pages"]] + [w["id"] for p in layout["pages"] for w in p["widgets"]]
        self.assertEqual(len(ids), len(set(ids)))
        for sid in ids:
            self.assertRegex(sid, r"^[a-zA-Z0-9_-]{1,32}$")

    def test_unknown_template(self):
        with self.assertRaises(widgets.LayoutError):
            widgets.template_layout("nope")

    def test_catalog_payload_is_json(self):
        payload = widgets.catalog_payload()
        json.dumps(payload)
        self.assertGreaterEqual(len(payload["widgets"]), 30)
        self.assertEqual(set(payload["builtin_info"]), set(widgets.BUILTIN_PAGES))

    def test_widget_icons_exist(self):
        js = (ROOT / "web" / "icons.js").read_text(encoding="utf-8")
        names = set(re.findall(r"^\s*([a-z_]+):", js, re.M))
        used = {v[1] for v in widgets.WIDGETS.values()} | set(widgets.PAGE_ICONS) | {v[1] for v in widgets.BUILTIN_INFO.values()}
        self.assertEqual(used - names, set())

    def test_every_widget_has_a_renderer(self):
        js = (ROOT / "web" / "widgets.js").read_text(encoding="utf-8")
        for kind in widgets.WIDGETS:
            with self.subTest(widget=kind):
                self.assertRegex(js, r"\n\s+" + kind + r": (\{|gauge\()")


class ValidateDashboardTest(unittest.TestCase):
    def page(self, **kw):
        base = {"name": "Mia", "icon": "home", "widgets": [{"type": "clock", "size": "2x2"}]}
        base.update(kw)
        return base

    def test_minimal(self):
        out = widgets.validate_dashboard({"pages": [self.page()]})
        self.assertEqual(out["builtin"], list(widgets.BUILTIN_PAGES))
        self.assertEqual(out["pages"][0]["widgets"][0]["size"], "2x2")
        self.assertTrue(out["pages"][0]["id"].startswith("p"))
        self.assertTrue(out["pages"][0]["widgets"][0]["id"].startswith("w"))

    def test_keeps_valid_ids_and_regenerates_duplicates(self):
        value = {"pages": [self.page(id="pA", widgets=[{"id": "w1", "type": "cpu"}, {"id": "w1", "type": "ram"}])]}
        out = widgets.validate_dashboard(value)
        page = out["pages"][0]
        self.assertEqual(page["id"], "pA")
        self.assertEqual(page["widgets"][0]["id"], "w1")
        self.assertNotEqual(page["widgets"][1]["id"], "w1")

    def test_bad_id_is_replaced(self):
        out = widgets.validate_dashboard({"pages": [self.page(id="<script>")]})
        self.assertRegex(out["pages"][0]["id"], r"^p[0-9a-f]{6}$")

    def test_default_size(self):
        out = widgets.validate_dashboard({"pages": [self.page(widgets=[{"type": "media"}])]})
        self.assertEqual(out["pages"][0]["widgets"][0]["size"], widgets.WIDGETS["media"][2][0])

    def test_rejections(self):
        cases = [
            None,
            {"pages": []},
            {"pages": [self.page()] * (widgets.MAX_PAGES + 1)},
            {"pages": ["x"]},
            {"pages": [self.page(name="")]},
            {"pages": [self.page(name="x" * 21)]},
            {"pages": [self.page(icon="nope")]},
            {"pages": [self.page(widgets="clock")]},
            {"pages": [self.page(widgets=[{"type": "cpu"}] * (widgets.MAX_WIDGETS + 1))]},
            {"pages": [self.page(widgets=[{"type": "evil"}])]},
            {"pages": [self.page(widgets=[{"type": "clock", "size": "9x9"}])]},
            {"pages": [self.page(widgets=["clock"])]},
            {"pages": [self.page(widgets=[{"type": "label", "params": {"text": "x" * 81}}])]},
            {"pages": [self.page(widgets=[{"type": "label", "params": {"text": "a\nb"}}])]},
            {"pages": [self.page(widgets=[{"type": "label", "params": {"text": 5}}])]},
            {"pages": [self.page(widgets=[{"type": "worldclock", "params": {"zones": "<b>"}}])]},
            {"pages": [self.page(widgets=[{"type": "button", "params": {"shortcut": "../x"}}])]},
            {"pages": [self.page()], "builtin": ["control", "control"]},
            {"pages": [self.page()], "builtin": ["settings"]},
            {"pages": [self.page()], "builtin": "control"},
        ]
        for value in cases:
            with self.subTest(value=str(value)[:80]):
                with self.assertRaises(widgets.LayoutError):
                    widgets.validate_dashboard(value)

    def test_params(self):
        value = {"pages": [self.page(widgets=[
            {"type": "label", "params": {"text": "  Hola  ", "extra": "ignored"}},
            {"type": "worldclock", "size": "3x1", "params": {"zones": "Europe/Madrid, America/New_York"}},
            {"type": "button", "size": "1x1", "params": {"shortcut": "sc_1"}},
            {"type": "cpu", "params": {"x": 1}},
        ])]}
        out = widgets.validate_dashboard(value)["pages"][0]["widgets"]
        self.assertEqual(out[0]["params"], {"text": "Hola"})
        self.assertEqual(out[1]["params"]["zones"], "Europe/Madrid, America/New_York")
        self.assertEqual(out[2]["params"], {"shortcut": "sc_1"})
        self.assertNotIn("params", out[3])

    def test_builtin_subset_and_order(self):
        out = widgets.validate_dashboard({"pages": [self.page()], "builtin": ["claude", "control"]})
        self.assertEqual(out["builtin"], ["claude", "control"])
        out = widgets.validate_dashboard({"pages": [self.page()], "builtin": []})
        self.assertEqual(out["builtin"], [])

    def test_shortcut_icons_allowed_for_pages(self):
        icon = next(i for i in catalog.ICONS if i not in widgets.PAGE_ICONS)
        widgets.validate_dashboard({"pages": [self.page(icon=icon)]})


class ConfigDashboardTest(unittest.TestCase):
    def test_default_section(self):
        self.assertEqual(config.DEFAULTS["dashboard"]["template"], "clasico")

    def test_validate_section_wraps_errors(self):
        with self.assertRaises(config.ValidationError) as ctx:
            config.validate_section("dashboard", {"pages": []}, config.DEFAULTS["dashboard"])
        self.assertIn("Paginas", str(ctx.exception))

    def test_validate_section_ok(self):
        out = config.validate_section("dashboard", widgets.template_layout("musica"), config.DEFAULTS["dashboard"])
        self.assertEqual(out["template"], "musica")


if __name__ == "__main__":
    unittest.main()
