import base64
import json
import os
import struct
import tempfile
import time
import unittest
import zlib

from phonecontroller import adb, icons, media, usage, weather


class AdbParseTests(unittest.TestCase):
    def test_parse_devices(self):
        out = (
            "* daemon not running; starting now at tcp:5037\n"
            "* daemon started successfully\n"
            "List of devices attached\n"
            "1f2e3d4c               device product:sunfish model:Pixel_4a device:sunfish transport_id:1\n"
            "R58M123ABC             unauthorized usb:1-1 transport_id:2\n"
            "emulator-5554          offline\n"
            "bad;serial device\n"
            "\n"
        )
        devs = adb.parse_devices(out)
        self.assertEqual([d["serial"] for d in devs], ["1f2e3d4c", "R58M123ABC", "emulator-5554"])
        self.assertEqual(devs[0]["state"], "device")
        self.assertEqual(devs[0]["model"], "Pixel 4a")
        self.assertEqual(devs[1]["state"], "unauthorized")
        self.assertIsNone(devs[1]["model"])

    def test_find_adb_prefers_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "adb.exe")
            open(fake, "wb").close()
            self.assertEqual(adb.find_adb(fake), fake)


class MediaTests(unittest.TestCase):
    def test_app_names(self):
        self.assertEqual(media.app_display_name("Spotify.exe"), "Spotify")
        self.assertEqual(media.app_display_name("chrome.exe"), "Chrome")
        self.assertEqual(media.app_display_name("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"),
                         "Reproductor multimedia")
        self.assertEqual(media.app_display_name(""), "")

    def test_lines(self):
        np = media.NowPlaying()
        art = base64.b64encode(b"\x89PNGfake").decode()
        np._handle_line(json.dumps({"ok": True, "title": "Cancion", "artist": "Grupo", "app": "Spotify.exe",
                                    "status": "Playing", "position": 10, "duration": 200, "updated": 1,
                                    "art": art, "artType": "image/png"}).encode())
        snap = np.snapshot()
        self.assertEqual(snap["title"], "Cancion")
        self.assertEqual(snap["status"], "playing")
        self.assertEqual(snap["app"], "Spotify")
        self.assertTrue(snap["art"])
        self.assertEqual(np.art()[0], b"\x89PNGfake")
        # mismo tema sin caratula en el mensaje: se conserva
        np._handle_line(json.dumps({"ok": True, "title": "Cancion", "artist": "Grupo", "app": "Spotify.exe",
                                    "status": "Paused", "art": ""}).encode())
        self.assertTrue(np.snapshot()["art"])
        # tema nuevo: la caratula anterior se descarta
        np._handle_line(json.dumps({"ok": True, "title": "Otra", "artist": "Grupo", "app": "Spotify.exe"}).encode())
        self.assertIsNone(np.snapshot()["art"])
        # sin sesion
        np._handle_line(b'{"ok": true}')
        self.assertIsNone(np.snapshot())
        np._handle_line(b"basura")

    def test_stale(self):
        np = media.NowPlaying()
        np._handle_line(json.dumps({"ok": True, "title": "X"}).encode())
        np._data_at = time.time() - media.STALE_AFTER - 1
        self.assertIsNone(np.snapshot())


class WeatherTests(unittest.TestCase):
    def test_parse(self):
        data = {"current": {"temperature_2m": 21.4, "apparent_temperature": 20, "relative_humidity_2m": 60,
                            "weather_code": 2, "wind_speed_10m": 11, "is_day": 0},
                "daily": {"time": ["2026-12-01", "2026-12-02"], "weather_code": [2, 61],
                          "temperature_2m_max": [23, 19], "temperature_2m_min": [12, 11],
                          "precipitation_probability_max": [10]}}
        out = weather.parse_forecast(data)
        self.assertEqual(out["temp"], 21.4)
        self.assertFalse(out["is_day"])
        self.assertEqual(len(out["days"]), 2)
        self.assertEqual(out["days"][1]["code"], 61)
        self.assertIsNone(out["days"][1]["rain"])
        self.assertEqual(weather.parse_forecast({})["days"], [])


class UsageTests(unittest.TestCase):
    def test_friendly(self):
        self.assertEqual(usage.friendly_name(r"C:\Programs\Microsoft VS Code\Code.exe"), "VS Code")
        self.assertEqual(usage.friendly_name(r"C:\x\MiApp.exe"), "MiApp")

    def test_save_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["PHONECONTROLLER_HOME"] = tmp
            try:
                class C:
                    def section(self, name):
                        return {"usage": True}
                tracker = usage.UsageTracker(C())
                tracker._totals = {"Chrome": 4000.0, "VS Code": 9000.0, "Corto": 10.0}
                tracker._dirty = True
                tracker._save()
                again = usage.UsageTracker(C())
                snap = again.snapshot()
                self.assertEqual([a["name"] for a in snap["apps"]], ["VS Code", "Chrome"])
                self.assertEqual(snap["total"], 13010)
            finally:
                os.environ.pop("PHONECONTROLLER_HOME", None)


class IconTests(unittest.TestCase):
    def test_png(self):
        data = icons.make_png(48)
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (48, 48))
        idat = data[data.index(b"IDAT") + 4:]
        raw = zlib.decompress(idat[:idat.index(b"IEND") - 8])
        self.assertEqual(len(raw), 48 * (48 * 4 + 1))

    def test_ico(self):
        data = icons.make_ico(sizes=(32, 16))
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 2))


if __name__ == "__main__":
    unittest.main()
