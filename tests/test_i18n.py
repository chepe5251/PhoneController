"""Idioma del panel: el diccionario ingles cubre los textos del codigo y el motor de traduccion funciona."""
import json
import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser

from phonecontroller import paths

NODE = shutil.which("node")
WEB = paths.WEB_DIR

# Textos que se quedan igual en ingles (nombres propios, siglas, unidades)
SAME = {"PhoneController", "GitHub", "Claude Code", "Claude", "Codex", "CPU", "GPU", "RAM", "Dev", "IA", "Radio", "Webhook",
        "Webhooks", "VRAM", "Terminal", "Wi-Fi", "USB", "adb", "PC", "Spotify", "Esc", "Enter", "Tab", "Alt+Tab", "OK", "GHz", "MB", "KB", "GB",
        "Celsius (°C)", "Fahrenheit (°F)", "Idioma · Language", "Español", "English", "Multimedia", "Token", "iCal"}


def load_dictionary():
    raw = (WEB / "lang-en.js").read_text(encoding="utf-8")
    return json.loads(raw[raw.index("{"):raw.rindex("}") + 1])


def has_entry(d, patterns, text):
    core = " ".join(text.split())
    return core in d["exact"] or any(p.match(core) for p in patterns)


class VisibleText(HTMLParser):
    """Textos y atributos visibles de una pagina, sin lo marcado translate="no" ni el codigo."""
    SKIP_TAGS = {"script", "style", "code", "pre", "textarea"}
    VOID = {"meta", "link", "input", "img", "br", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.stack, self.found = [], set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        no = (self.stack and self.stack[-1][1]) or attrs.get("translate") == "no"
        if not no:
            for a in ("placeholder", "title", "aria-label", "alt"):
                if attrs.get(a):
                    self.found.add(attrs[a])
        if tag not in self.VOID:
            self.stack.append((tag, no, (self.stack and self.stack[-1][2]) or tag in self.SKIP_TAGS))

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        if self.stack and (self.stack[-1][1] or self.stack[-1][2]):
            return
        self.found.add(data)


class DictionaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = load_dictionary()
        cls.patterns = [re.compile(p["re"]) for p in cls.d["patterns"]]

    def test_entries_are_text(self):
        self.assertGreater(len(self.d["exact"]), 500)
        for es, en in self.d["exact"].items():
            self.assertIsInstance(en, str, es)
            self.assertTrue(en.strip(), es)
            self.assertEqual(es, " ".join(es.split()), f"clave con espacios de sobra: {es!r}")

    def test_patterns_keep_their_slots(self):
        for p in self.d["patterns"]:
            groups = re.compile(p["re"]).groups
            used = {int(n) for n in re.findall(r"\$(\d)", p["en"])}
            self.assertEqual(used, set(range(1, groups + 1)), p)
            self.assertTrue(p["re"].startswith("^") and p["re"].endswith("$"), p)

    def test_every_tr_call_is_translated(self):
        lit = re.compile(r'(?:\btr\(|\?\s*|:\s*|\(\s*)(?:"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\')')
        call = re.compile(r"\btr\(([^()]*(?:\([^()]*\)[^()]*)*)\)")
        missing = []
        for name in ("app.js", "widgets.js", "settings.js"):
            for m in call.finditer((WEB / name).read_text(encoding="utf-8")):
                for lm in lit.finditer("tr(" + m.group(1)):
                    text = lm.group(1) if lm.group(1) is not None else lm.group(2)
                    if re.search("[A-Za-z]", text) and not has_entry(self.d, self.patterns, text):
                        missing.append(f"{name}: {text!r}")
        self.assertEqual(missing, [])

    def test_pages_are_translated(self):
        missing = []
        for name in ("index.html", "settings.html"):
            parser = VisibleText()
            parser.feed((WEB / name).read_text(encoding="utf-8"))
            for text in parser.found:
                core = " ".join(text.split())
                if (not re.search("[A-Za-zÁÉÍÓÚáéíóúñÑ]{2}", core) or "{{" in core or core in SAME or core.startswith("https://")
                        or re.fullmatch(r"\d+ (?:s|min|h|d)", core)
                        or has_entry(self.d, self.patterns, core)):
                    continue
                missing.append(f"{name}: {core!r}")
        self.assertEqual(sorted(missing), [])

    def test_default_names_are_translated(self):
        from phonecontroller import catalog, config, widgets
        names = [s["label"] for s in config.DEFAULT_SHORTCUTS]
        names += [v[0] for v in catalog.BUILTIN_ACTIONS.values()] + [v[0] for v in widgets.WIDGETS.values()]
        names += [x for v in widgets.BUILTIN_INFO.values() for x in (v[0], v[2])]
        names += [x for t in widgets.TEMPLATES.values() for x in [t[0], t[1]] + [p["name"] for p in t[2]]]
        missing = [n for n in names if n not in SAME and not has_entry(self.d, self.patterns, n)]
        self.assertEqual(missing, [])

    def test_claude_requests_are_shown_verbatim(self):
        # Lo que pide Claude (comandos, rutas, textos) nunca pasa por el traductor
        lines = [ln for ln in (WEB / "app.js").read_text(encoding="utf-8").splitlines() if "esc(f.text)" in ln]
        self.assertGreaterEqual(len(lines), 3)
        for ln in lines:
            self.assertTrue('translate="no"' in ln or "<pre" in ln, ln.strip())

    def test_markup_built_in_js_is_translated(self):
        attr = re.compile(r'(?:title|aria-label|placeholder|alt)="([^"\'+<>]*[A-Za-z][^"\'+<>]*)"')
        text = re.compile(r'>([^<>"\'+{}]*[A-Za-zÁÉÍÓÚáéíóúñ]{2}[^<>"\'+{}]*)<')
        missing = []
        for name in ("app.js", "widgets.js", "settings.js"):
            source = (WEB / name).read_text(encoding="utf-8")
            for m in list(attr.finditer(source)) + list(text.finditer(source)):
                core = " ".join(m.group(1).split())
                if (not core or core in SAME or re.search(r"[=&|()]", core)
                        or has_entry(self.d, self.patterns, core)):
                    continue
                missing.append(f"{name}: {core!r}")
        self.assertEqual(sorted(set(missing)), [])


@unittest.skipUnless(NODE, "Node no esta instalado")
class EngineTests(unittest.TestCase):
    def run_tr(self, lang, texts):
        script = """
const fs = require("fs");
globalThis.window = globalThis;
globalThis.document = { readyState: "loading", addEventListener() {}, documentElement: {},
  querySelector: () => ({ content: process.argv[1] }) };
eval(fs.readFileSync(process.argv[2], "utf8"));
eval(fs.readFileSync(process.argv[3], "utf8"));
const out = JSON.parse(process.argv[4]).map((t) => window.PCI18N.tr(t));
process.stdout.write(JSON.stringify({ lang: window.PCI18N.lang, pref: window.PCI18N.pref, out: out }));
"""
        proc = subprocess.run([NODE, "-e", script, lang, str(WEB / "lang-en.js"), str(WEB / "i18n.js"), json.dumps(texts)],
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace")[:400])
        return json.loads(proc.stdout.decode("utf-8"))

    def test_english(self):
        r = self.run_tr("en", ["Pegar", "  Pegar ", "Esto no esta en el diccionario", "12:30", "",
                               "el webhook respondio 503", " libres de "])
        self.assertEqual((r["lang"], r["pref"]), ("en", "en"))
        self.assertEqual(r["out"], ["Paste", "  Paste ", "Esto no esta en el diccionario", "12:30", "",
                                    "the webhook responded 503", " free of "])

    def test_spanish_and_bad_preference(self):
        self.assertEqual(self.run_tr("es", ["Pegar"])["out"], ["Pegar"])
        r = self.run_tr("<b>", ["Pegar"])
        self.assertEqual(r["pref"], "auto")


if __name__ == "__main__":
    unittest.main()
