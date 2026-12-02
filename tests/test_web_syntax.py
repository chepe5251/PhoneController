"""Comprueba la sintaxis de los scripts del panel con Node (si esta instalado)."""
import shutil
import subprocess
import unittest

from phonecontroller import paths

NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node no esta instalado")
class WebSyntaxTests(unittest.TestCase):
    def test_scripts_parse(self):
        for name in ("app.js", "settings.js", "widgets.js", "icons.js", "sw.js", "i18n.js", "lang-en.js"):
            proc = subprocess.run([NODE, "--check", str(paths.WEB_DIR / name)], capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr.decode(errors='replace')[:400]}")

    def test_static_files_exist(self):
        from phonecontroller.server import PAGES, STATIC
        for name in list(PAGES.values()) + [v[0] for v in STATIC.values()]:
            self.assertTrue((paths.WEB_DIR / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
