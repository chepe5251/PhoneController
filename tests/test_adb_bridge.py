import unittest
from unittest import mock

from phonecontroller import adb


class FakeConfig:
    port = 8790

    def __init__(self):
        self.adb = {"enabled": True, "path": "", "serial": "", "open_panel": True, "stay_awake": True}

    def section(self, name):
        return dict(self.adb)


class BridgeTests(unittest.TestCase):
    def make(self, devices_output, panel_seen=0.0):
        bridge = adb.AdbBridge(FakeConfig(), lambda: panel_seen)
        calls = []
        state = {"devices": devices_output, "reverse": ""}

        def run(adb_path, *args, timeout=10):
            calls.append(args)
            if args == ("devices", "-l"):
                return 0, state["devices"]
            if args[-2:] == ("reverse", "--list"):
                return 0, state["reverse"]
            if len(args) >= 3 and args[2] == "reverse":
                state["reverse"] = f"UsbFfs tcp:{args[3][4:]} {args[4]}"
                return 0, ""
            if "query-activities" in args:
                return 0, ""
            return 0, "Starting: Intent"
        bridge._run = run
        return bridge, calls, state

    def cycle(self, bridge, now):
        with mock.patch("phonecontroller.adb.find_adb", return_value="adb.exe"), \
                mock.patch("phonecontroller.adb.time.time", return_value=now):
            bridge._cycle()

    def test_connect_sets_reverse_and_opens_panel_once(self):
        bridge, calls, state = self.make("List of devices attached\nabc123 device model:Pixel_8\n")
        self.cycle(bridge, 1000)
        self.assertIn(("-s", "abc123", "reverse", "tcp:8790", "tcp:8790"), calls)
        self.assertIn(("-s", "abc123", "shell", "svc", "power", "stayon", "usb"), calls)
        self.assertFalse(any("am" in c for c in calls))
        self.cycle(bridge, 1007)  # pasan 6 s sin que el panel consulte -> se abre
        opens = [c for c in calls if "am" in c]
        self.assertEqual(len(opens), 1)
        self.assertIn("http://127.0.0.1:8790/", opens[0])
        self.cycle(bridge, 1020)
        self.assertEqual(len([c for c in calls if "am" in c]), 1)
        status = bridge.status()
        self.assertTrue(status["devices"][0]["ready"])
        self.assertEqual(status["devices"][0]["model"], "Pixel 8")

    def test_panel_already_open_is_not_reopened(self):
        bridge, calls, _ = self.make("abc123 device\n", panel_seen=10_000)
        self.cycle(bridge, 10_001)
        self.cycle(bridge, 10_007)
        self.assertFalse(any("am" in c for c in calls))

    def test_unauthorized_device_is_not_touched(self):
        bridge, calls, _ = self.make("abc123 unauthorized\n")
        self.cycle(bridge, 1000)
        self.assertEqual(calls, [("devices", "-l")])
        self.assertFalse(bridge.status()["devices"][0]["ready"])

    def test_restarts_adb_server_once_if_phone_does_not_return(self):
        bridge, calls, state = self.make("abc123 device\n")
        self.cycle(bridge, 1000)
        state["devices"] = "List of devices attached\n"
        self.cycle(bridge, 1003)
        self.cycle(bridge, 1010)
        self.assertNotIn(("kill-server",), calls)
        self.cycle(bridge, 1030)
        self.assertIn(("kill-server",), calls)
        self.cycle(bridge, 1060)
        self.assertEqual(calls.count(("kill-server",)), 1)

    def test_serial_filter(self):
        bridge, calls, _ = self.make("abc123 device\nzzz999 device\n")
        bridge.config.adb["serial"] = "zzz999"
        self.cycle(bridge, 1000)
        self.assertFalse(any(c[:2] == ("-s", "abc123") for c in calls))
        devices = {d["serial"]: d for d in bridge.status()["devices"]}
        self.assertTrue(devices["abc123"].get("ignored"))
        self.assertTrue(devices["zzz999"]["ready"])


if __name__ == "__main__":
    unittest.main()
