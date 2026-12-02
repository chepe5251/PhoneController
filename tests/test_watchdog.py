import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from phonecontroller import __main__ as cli


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["PHONECONTROLLER_HOME"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("PHONECONTROLLER_HOME", None)
        self.tmp.cleanup()

    def test_watchdog_respects_manual_stop(self):
        marker = Path(self.tmp.name) / "data" / "detenido"
        marker.parent.mkdir(parents=True)
        marker.write_text("x", encoding="utf-8")
        with mock.patch("ctypes.WinDLL") as windll:
            code = cli.cmd_run(argparse.Namespace(watchdog=True, port=None))
        self.assertEqual(code, 0)
        windll.assert_not_called()  # ni siquiera intenta crear el mutex ni arrancar
        self.assertTrue(marker.exists())

    def test_stop_creates_marker_unless_kept(self):
        args = argparse.Namespace(keep_watchdog=False)
        with mock.patch.object(cli, "_running", side_effect=[True, False]), \
                mock.patch.object(cli, "_api"), mock.patch.object(cli, "_load_config") as cfg:
            cfg.return_value.port = 1
            self.assertEqual(cli.cmd_stop(args), 0)
        self.assertTrue((Path(self.tmp.name) / "data" / "detenido").exists())
        (Path(self.tmp.name) / "data" / "detenido").unlink()
        args = argparse.Namespace(keep_watchdog=True)
        with mock.patch.object(cli, "_running", side_effect=[True, False]), \
                mock.patch.object(cli, "_api"), mock.patch.object(cli, "_load_config") as cfg:
            cfg.return_value.port = 1
            cli.cmd_stop(args)
        self.assertFalse((Path(self.tmp.name) / "data" / "detenido").exists())


if __name__ == "__main__":
    unittest.main()
