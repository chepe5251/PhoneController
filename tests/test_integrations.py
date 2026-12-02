"""Integraciones: webhooks de salida y de entrada, agenda .ics y radio (todo con datos sinteticos)."""
import datetime as dt
import json
import threading
import time
import unittest
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from phonecontroller import actions, agent as agent_mod, calendar_ics, config, radio
from phonecontroller.events import EventBus


class _Hook(BaseHTTPRequestHandler):
    received = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        _Hook.received.append((self.path, self.headers.get("Content-Type"), body))
        if self.path == "/fail":
            self.send_response(500)
        elif self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "file:///C:/Windows/win.ini")
        else:
            self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()


class WebhookActionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Hook)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Hook.received.clear()

    def test_json_body(self):
        self.assertEqual(actions.post_webhook(self.base + "/ok", '{"accion": "luces"}'), 204)
        path, ctype, body = _Hook.received[-1]
        self.assertEqual(ctype, "application/json")
        self.assertEqual(json.loads(body), {"accion": "luces"})

    def test_text_and_empty_body(self):
        actions.post_webhook(self.base + "/ok", "hola mundo")
        self.assertEqual(_Hook.received[-1][1:], ("text/plain; charset=utf-8", b"hola mundo"))
        actions.post_webhook(self.base + "/ok", "")
        self.assertEqual(_Hook.received[-1][2], b"")

    def test_error_status(self):
        with self.assertRaises(actions.ActionError) as ctx:
            actions.post_webhook(self.base + "/fail")
        self.assertIn("500", str(ctx.exception))

    def test_redirects_are_not_followed(self):
        with self.assertRaises(actions.ActionError) as ctx:
            actions.post_webhook(self.base + "/moved")
        self.assertIn("302", str(ctx.exception))

    def test_unreachable(self):
        with self.assertRaises(actions.ActionError):
            actions.post_webhook("http://127.0.0.1:1/x", timeout=2)

    def test_runner_uses_saved_shortcut(self):
        item = config.validate_shortcut({"label": "Luces", "type": "webhook", "value": self.base + "/luces",
                                         "args": '{"on": true}'}, 0, set())

        class Cfg:
            def shortcut(self, sid):
                return dict(item) if sid == item["id"] else None

        self.assertEqual(actions.ActionRunner(Cfg(), None).run_shortcut(item["id"]), "Luces")
        self.assertEqual(_Hook.received[-1][0], "/luces")


class ConfigIntegrationsTest(unittest.TestCase):
    def test_validate_web_url(self):
        self.assertEqual(config.validate_web_url(" https://a.example/x ", "u"), "https://a.example/x")
        self.assertEqual(config.validate_web_url("webcal://a.example/c.ics", "u", ("https", "webcal")), "webcal://a.example/c.ics")
        self.assertEqual(config.validate_web_url("", "u", allow_empty=True), "")
        for bad in ("", "ftp://a.example", "javascript:alert(1)", "https://", "https:/a.example", "https://a b.example",
                    "file:///C:/x", "https://a.example/\x00"):
            with self.subTest(url=bad), self.assertRaises(config.ValidationError):
                config.validate_web_url(bad, "u")
        with self.assertRaises(config.ValidationError):
            config.validate_web_url("webcal://a.example", "u")

    def test_webhook_shortcut(self):
        out = config.validate_shortcut({"label": "HA", "type": "webhook", "value": "https://ha.example/api/webhook/x",
                                        "args": '  {"a": 1}\r\n  '}, 0, set())
        self.assertEqual(out["type"], "webhook")
        self.assertEqual(out["args"], '{"a": 1}')
        out = config.validate_shortcut({"label": "HA", "type": "webhook", "value": "https://ha.example/x"}, 0, set())
        self.assertNotIn("args", out)
        for item in ({"value": "file:///C:/x"}, {"value": "ms-settings:"}, {"value": "https://x.example", "args": "a" * 2001},
                     {"value": "https://x.example", "args": "a\x07b"}, {"value": "https://x.example", "args": 5}):
            with self.subTest(item=str(item)[:50]), self.assertRaises(config.ValidationError):
                config.validate_shortcut({"label": "HA", "type": "webhook", **item}, 0, set())

    def test_public_shortcuts_hide_webhook_details(self):
        item = config.validate_shortcut({"label": "HA", "type": "webhook", "value": "https://ha.example/secret",
                                         "args": "x"}, 0, set())
        cfg = config.Config.__new__(config.Config)
        cfg._lock = threading.RLock()
        cfg.data = {"shortcuts": [item]}
        public = cfg.public_shortcuts()
        self.assertNotIn("secret", json.dumps(public))
        self.assertEqual(set(public[0]), {"id", "label", "icon", "confirm"})

    def test_calendar_section(self):
        cur = config.DEFAULTS["calendar"]
        out = config.validate_section("calendar", {"enabled": True, "url": "webcal://c.example/a.ics", "days": 14}, cur)
        self.assertEqual(out, {"enabled": True, "url": "webcal://c.example/a.ics", "days": 14})
        self.assertFalse(config.validate_section("calendar", {"url": ""}, cur)["enabled"])
        for bad in ({"enabled": True, "url": ""}, {"days": 0}, {"days": 31}, {"url": "ftp://c.example/a.ics"}, {"enabled": "si"}):
            with self.subTest(value=bad), self.assertRaises(config.ValidationError):
                config.validate_section("calendar", bad, cur)

    def test_radio_section(self):
        cur = config.DEFAULTS["radio"]
        out = config.validate_section("radio", {"stations": [
            {"name": " Jazz ", "url": "https://r.example/jazz"}, {"name": "Otra", "url": "https://r.example/jazz"},
            {"name": "Rock", "url": "http://r.example/rock", "extra": 1}]}, cur)
        self.assertEqual(out["stations"], [{"name": "Jazz", "url": "https://r.example/jazz"},
                                           {"name": "Rock", "url": "http://r.example/rock"}])
        too_many = [{"name": f"r{i}", "url": f"https://r.example/{i}"} for i in range(config.MAX_STATIONS + 1)]
        for bad in ({"stations": too_many}, {"stations": "x"}, {"stations": ["x"]}, {"stations": [{"name": "", "url": "https://r.example"}]},
                    {"stations": [{"name": "a", "url": "javascript:alert(1)"}]}, {"stations": [{"name": "x" * 61, "url": "https://r.example"}]}):
            with self.subTest(value=str(bad)[:60]), self.assertRaises(config.ValidationError):
                config.validate_section("radio", bad, cur)

    def test_webhooks_section(self):
        self.assertEqual(config.validate_section("webhooks", {"enabled": True}, config.DEFAULTS["webhooks"]), {"enabled": True})
        with self.assertRaises(config.ValidationError):
            config.validate_section("webhooks", {"enabled": 1}, config.DEFAULTS["webhooks"])

    def test_notify_token_is_created(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            cfg = config.Config(Path(tmp) / "config.json")
            first = cfg.notify_token
            self.assertGreaterEqual(len(first), 24)
            self.assertNotIn(first, (cfg.panel_token, cfg.admin_token, cfg.hook_token))
            second = cfg.rotate_notify_token()
            self.assertNotEqual(first, second)
            self.assertEqual(config.Config(Path(tmp) / "config.json").notify_token, second)


class MixerInputTest(unittest.TestCase):
    def test_rejects_bad_values_before_touching_audio(self):
        with mock.patch.object(agent_mod.appvolume, "set_volume") as set_volume,                 mock.patch.object(agent_mod.appvolume, "set_mute") as set_mute:
            for body in ({"key": "x", "volume": float("inf")}, {"key": "x", "volume": float("nan")}, {"key": "x", "volume": True},
                         {"key": "x", "volume": "50"}, {"key": "", "volume": 5}, {"key": 3, "volume": 5}, {"key": "x"},
                         {"key": "x", "muted": "si"}):
                with self.subTest(body=str(body)):
                    ok, _ = agent_mod.Agent.mixer_set(mock.Mock(), body)
                    self.assertFalse(ok)
        set_volume.assert_not_called()
        set_mute.assert_not_called()

    def test_unknown_app(self):
        with mock.patch.object(agent_mod.appvolume, "set_volume", side_effect=ValueError("no")):
            ok, msg = agent_mod.Agent.mixer_set(mock.Mock(), {"key": "x", "volume": 20})
        self.assertFalse(ok)
        self.assertIn("ya no esta sonando", msg)


class _Cfg:
    def __init__(self, **sections):
        self.sections = sections

    def section(self, name):
        return dict(self.sections.get(name, {}))

    def on_change(self, callback):
        pass


class NotifyTest(unittest.TestCase):
    def make(self, enabled=True):
        stub = mock.Mock()
        stub.config = _Cfg(webhooks={"enabled": enabled})
        stub.events = EventBus()
        stub._notify_times = deque()
        stub._notify_lock = threading.Lock()
        return stub

    def notify(self, stub, body):
        return agent_mod.Agent.notify(stub, body)

    def test_disabled(self):
        stub = self.make(enabled=False)
        self.assertEqual(self.notify(stub, {"title": "x"})[0], 403)
        self.assertEqual(stub.events.since(0), [])

    def test_emits_clean_event(self):
        stub = self.make()
        status, eid = self.notify(stub, {"title": "Copia\nterminada", "message": "  todo\tbien ", "level": "success"})
        self.assertEqual(status, 200)
        ev = stub.events.since(0)[0]
        self.assertEqual((ev["id"], ev["kind"], ev["title"], ev["body"], ev["level"]), (eid, "notify", "Copia terminada", "todo bien", "success"))

    def test_validation(self):
        stub = self.make()
        for body in ({}, {"title": ""}, {"title": "  "}, {"title": "x" * 81}, {"title": 5}, {"title": "x", "message": "m" * 301},
                     {"title": "x", "message": 3}, {"title": "x", "level": "claude"}):
            with self.subTest(body=str(body)[:50]):
                self.assertEqual(self.notify(stub, body)[0], 400)
        self.assertEqual(stub.events.since(0), [])

    def test_rate_limit(self):
        stub = self.make()
        limit = agent_mod.NOTIFY_RATE[0]
        for _ in range(limit):
            self.assertEqual(self.notify(stub, {"title": "x"})[0], 200)
        self.assertEqual(self.notify(stub, {"title": "x"})[0], 429)
        stub._notify_times = deque(t - agent_mod.NOTIFY_RATE[1] - 1 for t in stub._notify_times)
        self.assertEqual(self.notify(stub, {"title": "x"})[0], 200)


ICS = """BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VEVENT\r
UID:a@example\r
DTSTART:{start}\r
DTEND:{end}\r
SUMMARY:Reunion de prueba\r
LOCATION:Sala 1\r
END:VEVENT\r
END:VCALENDAR\r
"""


def _ics_in(hours):
    start = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=hours)).replace(microsecond=0)
    fmt = "%Y%m%dT%H%M%SZ"
    return ICS.format(start=start.strftime(fmt), end=(start + dt.timedelta(hours=1)).strftime(fmt))


class CalendarFeedTest(unittest.TestCase):
    def feed(self, **cal):
        return calendar_ics.CalendarFeed(_Cfg(calendar={"enabled": True, "url": "https://c.example/secret.ics", "days": 7, **cal}))

    def test_disabled_gives_nothing(self):
        feed = self.feed(enabled=False)
        with mock.patch.object(calendar_ics, "fetch") as fetch:
            feed._step(time.time())
        fetch.assert_not_called()
        self.assertIsNone(feed.snapshot())

    def test_fetch_once_then_reuse(self):
        feed = self.feed()
        now = time.time()
        with mock.patch.object(calendar_ics, "fetch", return_value=_ics_in(2)) as fetch:
            feed._step(now)
            feed._step(now + 60)
            self.assertEqual(fetch.call_count, 1)
            feed._step(now + feed.REFRESH + 1)
            self.assertEqual(fetch.call_count, 2)
        snap = feed.snapshot()
        self.assertEqual(snap["events"][0]["title"], "Reunion de prueba")
        self.assertIsNone(snap["error"])
        self.assertNotIn("secret", json.dumps(snap))

    def test_error_keeps_old_events_and_hides_url(self):
        feed = self.feed()
        now = time.time()
        with mock.patch.object(calendar_ics, "fetch", return_value=_ics_in(3)):
            feed._step(now)
        err = calendar_ics.urllib.error.URLError("getaddrinfo failed")
        with mock.patch.object(calendar_ics, "fetch", side_effect=err) as fetch:
            feed._step(now + feed.REFRESH + 1)
            feed._step(now + feed.REFRESH + 61)
            self.assertEqual(fetch.call_count, 1)   # espera RETRY antes de reintentar
        snap = feed.snapshot()
        self.assertEqual(len(snap["events"]), 1)
        self.assertIn("no se pudo conectar", snap["error"])
        self.assertNotIn("secret", json.dumps(snap))

    def test_url_change_refetches(self):
        feed = self.feed()
        with mock.patch.object(calendar_ics, "fetch", return_value=_ics_in(2)) as fetch:
            feed._step(time.time())
            feed.config.sections["calendar"]["url"] = "https://c.example/other.ics"
            feed._step(time.time())
        self.assertEqual(fetch.call_count, 2)

    def test_describe_error(self):
        err = calendar_ics.urllib.error.HTTPError("https://c.example/secret.ics", 404, "Not Found", {}, None)
        self.assertEqual(calendar_ics.describe_error(err), "el servidor respondio 404")
        self.assertEqual(calendar_ics.describe_error(TimeoutError()), "el servidor no respondio a tiempo")
        self.assertNotIn("secret", calendar_ics.describe_error(RuntimeError("https://c.example/secret.ics")))


class RadioTest(unittest.TestCase):
    def test_parse_results(self):
        data = [
            {"name": "  Jazz   FM ", "url_resolved": "https://r.example/jazz", "countrycode": "ES", "codec": "MP3", "bitrate": 128},
            {"name": "Duplicada", "url": "https://r.example/jazz"},
            {"name": "Mala", "url_resolved": "javascript:alert(1)"},
            {"name": "", "url": "http://r.example:8000/live", "bitrate": "x", "hls": 1},
            "basura",
        ]
        out = radio.parse_results(data)
        self.assertEqual([r["url"] for r in out], ["https://r.example/jazz", "http://r.example:8000/live"])
        self.assertEqual(out[0]["name"], "Jazz FM")
        self.assertEqual(out[1]["name"], "r.example:8000")
        self.assertEqual((out[1]["bitrate"], out[1]["hls"]), (0, True))
        self.assertEqual(radio.parse_results({"no": "lista"}), [])

    def test_short_query_does_not_hit_the_network(self):
        with mock.patch.object(radio.urllib.request, "urlopen") as urlopen:
            self.assertEqual(radio.search(" a "), [])
        urlopen.assert_not_called()

    def test_tries_next_mirror(self):
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return json.dumps([{"name": "Uno", "url": "https://r.example/1"}]).encode()

        calls = []

        def fake(req, timeout):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise OSError("caido")
            return Resp()

        with mock.patch.object(radio.urllib.request, "urlopen", side_effect=fake):
            out = radio.search("uno")
        self.assertEqual(len(calls), 2)
        self.assertIn("name=uno", calls[0])
        self.assertEqual(out[0]["name"], "Uno")
        with mock.patch.object(radio.urllib.request, "urlopen", side_effect=OSError("caido")):
            with self.assertRaises(OSError):
                radio.search("uno")


if __name__ == "__main__":
    unittest.main()
