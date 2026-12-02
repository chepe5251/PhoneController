import http.client
import json
import threading
import unittest

from phonecontroller import security
from phonecontroller.server import PanelServer


class FakeConfig:
    panel_token = "panel-token-0123456789abcdef"
    admin_token = "admin-token-0123456789abcdef"
    hook_token = "hook-token-0123456789abcdef"
    notify_token = "notify-token-0123456789abcdef"
    port = 0
    sections = {"panel": {"language": "auto"}}

    def section(self, name):
        return dict(self.sections.get(name, {}))


class FakeApprovals:
    def __init__(self):
        self.acked = []

    def ack(self, rid):
        self.acked.append(rid)
        return rid == "r1"


class FakeMedia:
    def art(self):
        return None


class FakeAdb:
    def open_panel(self):
        return True, "panel abierto"


class FakeInbox:
    def __init__(self, folder):
        self.folder = folder

    def resolve(self, name):
        from phonecontroller import files
        if files.safe_name(name) != name:
            return None
        path = self.folder / name
        return path if path.is_file() else None


class FakeNotes:
    path = "notas.md"

    def recent(self):
        return [{"time": "2026-12-01 10:00", "text": "idea"}]


class FakeAgent:
    def __init__(self):
        import tempfile
        from pathlib import Path
        self._tmp = tempfile.TemporaryDirectory()
        self.inbox = FakeInbox(Path(self._tmp.name))
        self.notes = FakeNotes()
        self.uploads = []
        self.rang = 0
        self.config = FakeConfig()
        self.admin = security.AdminSessions()
        self.media = FakeMedia()
        self.adb = FakeAdb()
        self.actions = []
        self.panel_marks = 0
        self.features = {"remote": True, "screen": True, "clipboard": True, "files": True}
        self.saved = None
        self.approvals = FakeApprovals()
        self.hook_calls = []
        self.last_after = None

    def snapshot(self, after=-1):
        self.last_after = after
        return {"ok": True}

    def hook_permission(self, body):
        self.hook_calls.append(("permission", body))
        return {"decision": "deny", "message": "no"}

    def hook_event(self, body):
        self.hook_calls.append(("event", body))

    def approval_decide(self, body, device=""):
        self.last_device = device
        return True, "permitida"

    def claude_hooks(self, action):
        return True, {"installed": action == "install"}

    def mark_panel(self):
        self.panel_marks += 1

    def run_action(self, body):
        self.actions.append(body)
        return True, "hecho"

    def set_audio(self, body):
        return True, {"volume": 10}

    def feature(self, name):
        return self.features.get(name, False)

    def remote(self, body):
        self.actions.append(("remote", body))
        return True, "ok"

    def screen_png(self):
        return b"\x89PNG", 1, 1, (0.5, 0.5)

    def clipboard_get(self):
        return True, "texto"

    def clipboard_set(self, body):
        return True, "copiado"

    def settings_payload(self):
        return {"ok": True, "settings": {}}

    def update_settings(self, body):
        self.saved = body
        return True, {}

    def geocode(self, q):
        return [{"name": q}]

    def test_shortcut(self, body):
        return True, "probado"

    def request_shutdown(self):
        pass

    def files_list(self):
        return {"folder": str(self.inbox.folder), "files": []}

    def file_upload(self, name, stream, length):
        data = stream.read(length)
        self.uploads.append((name, data))
        return {"name": name, "size": len(data)}

    def file_command(self, action, body):
        return True, action

    def watch(self, body):
        return True, "vigilando"

    def unwatch(self, body):
        return True, "ok"

    def set_brightness(self, body):
        return True, 50

    def notes_add(self, body):
        return True, {"text": body.get("text")}

    def ring(self):
        self.rang += 1

    def mixer_list(self):
        return True, [{"key": "chrome", "name": "Chrome", "volume": 80, "muted": False}]

    def mixer_set(self, body):
        self.actions.append(("mixer", body))
        return True, [{"key": "chrome", "name": "Chrome", "volume": body.get("volume", 80), "muted": False}]

    def notify(self, body):
        self.actions.append(("notify", body))
        if not body.get("title"):
            return 400, "title debe ser texto"
        return 200, 7

    def rotate_notify_token(self):
        return "nuevo-token"

    def calendar_test(self, body):
        return True, [{"title": "Reunion"}]

    def radio_search(self, query):
        return True, [{"name": query, "url": "https://radio.example/stream"}]


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = FakeAgent()
        cls.server = PanelServer(cls.agent, 0)
        cls.port = cls.server.port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, method, path, body=None, headers=None, conn=None):
        own = conn is None
        conn = conn or http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = {"Host": f"127.0.0.1:{self.port}"}
        hdrs.update(headers or {})
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        payload = resp.read()
        if own:
            conn.close()
        return resp, payload

    def panel(self):
        return {security.TOKEN_HEADER: FakeConfig.panel_token}

    def admin(self):
        return {security.TOKEN_HEADER: FakeConfig.admin_token}

    # --- paginas
    def test_index_injects_token_and_csp(self):
        resp, body = self.request("GET", "/")
        self.assertEqual(resp.status, 200)
        self.assertIn(FakeConfig.panel_token.encode(), body)
        self.assertNotIn(FakeConfig.admin_token.encode(), body)
        self.assertIn("script-src 'self'", resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Frame-Options"), "DENY")

    def test_pages_carry_the_language(self):
        self.addCleanup(setattr, FakeConfig, "sections", FakeConfig.sections)
        for lang, expected in (("en", "en"), ("es", "es"), ("auto", "auto"), ("<script>", "auto"), (None, "auto")):
            FakeConfig.sections = {"panel": {"language": lang}}
            for path in ("/", "/settings"):
                _, body = self.request("GET", path)
                self.assertIn(f'<meta name="pc-lang" content="{expected}">'.encode(), body, (lang, path))
                self.assertNotIn(b"{{LANG}}", body)

    def test_settings_page_has_no_tokens(self):
        _, body = self.request("GET", "/settings")
        self.assertNotIn(FakeConfig.panel_token.encode(), body)
        self.assertNotIn(FakeConfig.admin_token.encode(), body)

    def test_static_and_etag(self):
        resp, _ = self.request("GET", "/app.js")
        self.assertEqual(resp.status, 200)
        etag = resp.getheader("ETag")
        resp2, body2 = self.request("GET", "/app.js", headers={"If-None-Match": etag})
        self.assertEqual(resp2.status, 304)
        self.assertEqual(body2, b"")

    def test_manifest_and_icons(self):
        resp, body = self.request("GET", "/manifest.webmanifest")
        self.assertEqual(json.loads(body)["display"], "fullscreen")
        resp, body = self.request("GET", "/icon-192.png")
        self.assertTrue(body.startswith(b"\x89PNG"))

    def test_unknown_and_traversal(self):
        for path in ("/nada", "/../phonecontroller/config.py", "/%2e%2e/launcher.pyw", "/web/app.js", "/config.json"):
            resp, _ = self.request("GET", path)
            self.assertEqual(resp.status, 404, path)

    # --- seguridad
    def test_bad_host_rejected(self):
        resp, _ = self.request("GET", "/", headers={"Host": "evil.com"})
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("GET", "/api/state", headers={"Host": f"rebind.evil:{self.port}", **self.panel()})
        self.assertEqual(resp.status, 403)

    def test_state_needs_token(self):
        self.assertEqual(self.request("GET", "/api/state")[0].status, 403)
        self.assertEqual(self.request("GET", "/api/state", headers={security.TOKEN_HEADER: "x"})[0].status, 403)
        before = self.agent.panel_marks
        resp, body = self.request("GET", "/api/state", headers={**self.panel(), "X-PC-Client": "panel"})
        self.assertEqual(resp.status, 200)
        self.assertEqual(self.agent.panel_marks, before + 1)

    def test_cross_origin_post_rejected(self):
        for extra in ({"Origin": "https://evil.com"}, {"Sec-Fetch-Site": "cross-site"}):
            resp, _ = self.request("POST", "/api/action", {"builtin": "lock"}, headers={**self.panel(), **extra})
            self.assertEqual(resp.status, 403)

    def test_post_requires_json(self):
        resp, _ = self.request("POST", "/api/action", b"id=x", headers={**self.panel(), "Content-Type": "text/plain"})
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("POST", "/api/action", b"{roto", headers=self.panel())
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("POST", "/api/action", b"[]", headers=self.panel())
        self.assertEqual(resp.status, 400)

    def test_body_too_large(self):
        resp, _ = self.request("POST", "/api/action", b"{" + b" " * 70000 + b"}", headers=self.panel())
        self.assertEqual(resp.status, 400)

    def test_rejected_post_does_not_desync_connection(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            resp, _ = self.request("POST", "/api/action", {"builtin": "lock"},
                                   headers={**self.panel(), "Origin": "https://evil.com"}, conn=conn)
            self.assertEqual(resp.status, 403)
            self.assertEqual(resp.getheader("Connection"), "close")
            # http.client vuelve a conectar; la siguiente peticion debe ser valida
            resp, body = self.request("GET", "/api/ping", conn=conn)
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(body)["app"], "PhoneController")
        finally:
            conn.close()

    def test_keep_alive_after_valid_post(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            for _ in range(3):
                resp, _ = self.request("POST", "/api/action", {"id": "s1"}, headers=self.panel(), conn=conn)
                self.assertEqual(resp.status, 200)
                self.assertNotEqual(resp.getheader("Connection"), "close")
        finally:
            conn.close()

    # --- acciones del panel
    def test_action_dispatch(self):
        resp, body = self.request("POST", "/api/action", {"id": "abc"}, headers=self.panel())
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(body)["message"], "hecho")
        self.assertIn({"id": "abc"}, self.agent.actions)

    def test_panel_token_cannot_change_settings(self):
        for method, path, body in (("GET", "/api/settings", None), ("POST", "/api/settings", {"settings": {}}),
                                   ("POST", "/api/shutdown", {}), ("POST", "/api/login-code", {}),
                                   ("POST", "/api/test-action", {}), ("GET", "/api/geocode?q=x", None)):
            resp, _ = self.request(method, path, body, headers=self.panel())
            self.assertEqual(resp.status, 403, path)

    def test_feature_flags(self):
        self.agent.features["screen"] = False
        try:
            resp, _ = self.request("GET", "/api/screen", headers=self.panel())
            self.assertEqual(resp.status, 403)
        finally:
            self.agent.features["screen"] = True
        resp, body = self.request("GET", "/api/screen", headers=self.panel())
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("X-Screen-Cursor"), "0.5000,0.5000")
        resp, body = self.request("GET", "/api/clipboard", headers=self.panel())
        self.assertEqual(json.loads(body)["text"], "texto")

    # --- Claude Code: separacion de permisos entre hook, panel y administrador
    def test_hook_routes_accept_only_hook_token(self):
        for headers in ({}, self.panel(), self.admin(), {security.TOKEN_HEADER: "x"}):
            resp, _ = self.request("POST", "/api/hook/permission", {"tool_name": "Bash"}, headers=headers)
            self.assertEqual(resp.status, 403)
        hook = {security.TOKEN_HEADER: FakeConfig.hook_token}
        resp, body = self.request("POST", "/api/hook/permission", {"tool_name": "Bash"}, headers=hook)
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(body)["decision"], "deny")
        resp, _ = self.request("POST", "/api/hook/event", {"mode": "stop"}, headers=hook)
        self.assertEqual(resp.status, 200)

    def test_hook_token_cannot_decide_or_read(self):
        hook = {security.TOKEN_HEADER: FakeConfig.hook_token}
        self.assertEqual(self.request("POST", "/api/approval", {"id": "r1", "action": "allow"}, headers=hook)[0].status, 403)
        self.assertEqual(self.request("POST", "/api/approval/ack", {"id": "r1"}, headers=hook)[0].status, 403)
        self.assertEqual(self.request("GET", "/api/state", headers=hook)[0].status, 403)
        self.assertEqual(self.request("POST", "/api/action", {"id": "s1"}, headers=hook)[0].status, 403)
        self.assertEqual(self.request("POST", "/api/claude-hooks", {"action": "install"}, headers=hook)[0].status, 403)

    def test_panel_can_ack_and_decide(self):
        resp, _ = self.request("POST", "/api/approval/ack", {"id": "r1"}, headers=self.panel())
        self.assertEqual(resp.status, 200)
        resp, _ = self.request("POST", "/api/approval/ack", {"id": "nada"}, headers=self.panel())
        self.assertEqual(resp.status, 404)
        resp, body = self.request("POST", "/api/approval", {"id": "r1", "action": "allow"}, headers=self.panel())
        self.assertEqual(json.loads(body)["message"], "permitida")

    def test_claude_hooks_needs_admin(self):
        self.assertEqual(self.request("POST", "/api/claude-hooks", {"action": "install"}, headers=self.panel())[0].status, 403)
        resp, body = self.request("POST", "/api/claude-hooks", {"action": "install"}, headers=self.admin())
        self.assertTrue(json.loads(body)["hooks"]["installed"])

    def test_state_after_param(self):
        self.request("GET", "/api/state?after=42", headers=self.panel())
        self.assertEqual(self.agent.last_after, 42)
        self.request("GET", "/api/state?after=basura", headers=self.panel())
        self.assertEqual(self.agent.last_after, -1)

    # --- bandeja, notas, alertas
    def test_upload(self):
        body = b"\x00\x01binario"
        headers = {**self.panel(), "Content-Type": "application/octet-stream", "X-File-Name": "foto%20%C3%B1.jpg"}
        resp, out = self.request("POST", "/api/files", body, headers=headers)
        self.assertEqual(resp.status, 200)
        self.assertEqual(self.agent.uploads[-1], ("foto ñ.jpg", body))
        resp, _ = self.request("POST", "/api/files", body, headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(resp.status, 403)
        self.assertEqual(resp.getheader("Connection"), "close")
        resp, _ = self.request("POST", "/api/files", body, headers={**headers, "Origin": "https://evil.com"})
        self.assertEqual(resp.status, 403)

    def test_download_is_attachment(self):
        (self.agent.inbox.folder / "pagina.html").write_text("<script>alert(1)</script>", encoding="utf-8")
        resp, body = self.request("GET", "/api/files/pagina.html", headers=self.panel())
        self.assertEqual(resp.status, 200)
        self.assertIn("attachment", resp.getheader("Content-Disposition"))
        self.assertEqual(resp.getheader("Content-Type"), "application/octet-stream")
        self.assertIn("sandbox", resp.getheader("Content-Security-Policy"))
        for evil in ("/api/files/..%5Cconfig.json", "/api/files/..%2F..%2Fx", "/api/files/nada.txt"):
            self.assertEqual(self.request("GET", evil, headers=self.panel())[0].status, 404, evil)
        self.assertEqual(self.request("GET", "/api/files/pagina.html")[0].status, 403)

    def test_files_feature_flag(self):
        self.agent.features["files"] = False
        try:
            self.assertEqual(self.request("GET", "/api/files", headers=self.panel())[0].status, 403)
            resp, _ = self.request("POST", "/api/files", b"x", headers={**self.panel(), "Content-Type": "application/octet-stream"})
            self.assertEqual(resp.status, 403)
        finally:
            self.agent.features["files"] = True

    def test_notes_watch_brightness(self):
        resp, body = self.request("GET", "/api/notes", headers=self.panel())
        self.assertEqual(json.loads(body)["notes"][0]["text"], "idea")
        for path, payload in (("/api/notes", {"text": "x"}), ("/api/watch", {"name": "build"}),
                              ("/api/unwatch", {"name": "build"}), ("/api/brightness", {"level": 50}),
                              ("/api/files/delete", {"name": "a"}), ("/api/files/reveal", {"name": "a"})):
            self.assertEqual(self.request("POST", path, payload, headers=self.panel())[0].status, 200, path)
            self.assertEqual(self.request("POST", path, payload)[0].status, 403, path)

    def test_ring_needs_admin(self):
        self.assertEqual(self.request("POST", "/api/ring", {}, headers=self.panel())[0].status, 403)
        self.assertEqual(self.request("POST", "/api/ring", {}, headers=self.admin())[0].status, 200)
        self.assertEqual(self.agent.rang, 1)

    # --- administrador
    def test_admin_login_flow(self):
        resp, body = self.request("POST", "/api/login-code", {}, headers=self.admin())
        code = json.loads(body)["code"]
        resp, body = self.request("POST", "/api/login", {"code": code})
        self.assertEqual(resp.status, 200)
        session = json.loads(body)["token"]
        resp, _ = self.request("GET", "/api/settings", headers={security.TOKEN_HEADER: session})
        self.assertEqual(resp.status, 200)
        resp, _ = self.request("POST", "/api/settings", {"settings": {"panel": {}}}, headers={security.TOKEN_HEADER: session})
        self.assertEqual(resp.status, 200)
        # el codigo es de un solo uso
        resp, _ = self.request("POST", "/api/login", {"code": code})
        self.assertEqual(resp.status, 403)


    # --- integraciones
    def test_csp_allows_remote_audio_only(self):
        resp, _ = self.request("GET", "/")
        csp = resp.getheader("Content-Security-Policy")
        self.assertIn("media-src 'self' https: http:", csp)
        self.assertIn("connect-src 'self';", csp)
        self.assertIn("script-src 'self';", csp)

    def test_notify_needs_its_own_token(self):
        body = {"title": "Copia terminada"}
        for headers in ({}, self.panel(), self.admin(), {security.TOKEN_HEADER: FakeConfig.hook_token}):
            resp, _ = self.request("POST", "/api/notify", body, headers=headers)
            self.assertEqual(resp.status, 403, headers)
        token = {security.TOKEN_HEADER: FakeConfig.notify_token}
        resp, payload = self.request("POST", "/api/notify", body, headers=token)
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(payload), {"ok": True, "id": 7})
        self.assertIn(("notify", body), self.agent.actions)
        resp, payload = self.request("POST", "/api/notify", {"title": ""}, headers=token)
        self.assertEqual(resp.status, 400)
        self.assertFalse(json.loads(payload)["ok"])

    def test_notify_rejects_foreign_pages(self):
        headers = {security.TOKEN_HEADER: FakeConfig.notify_token, "Origin": "https://evil.example"}
        resp, _ = self.request("POST", "/api/notify", {"title": "x"}, headers=headers)
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("POST", "/api/notify", b"title=x", headers={security.TOKEN_HEADER: FakeConfig.notify_token,
                                                                        "Content-Type": "text/plain"})
        self.assertEqual(resp.status, 400)

    def test_mixer_needs_panel_token(self):
        resp, _ = self.request("GET", "/api/mixer")
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("GET", "/api/mixer", headers={security.TOKEN_HEADER: FakeConfig.notify_token})
        self.assertEqual(resp.status, 403)
        resp, payload = self.request("GET", "/api/mixer", headers=self.panel())
        self.assertEqual(json.loads(payload)["apps"][0]["key"], "chrome")
        resp, payload = self.request("POST", "/api/mixer", {"key": "chrome", "volume": 30}, headers=self.panel())
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(payload)["apps"][0]["volume"], 30)

    def test_calendar_radio_and_rotate_are_admin_only(self):
        for method, path, body in (("POST", "/api/calendar/test", {"url": "https://x.example/a.ics"}),
                                   ("GET", "/api/radio/search?q=jazz", None),
                                   ("POST", "/api/notify/rotate", {})):
            resp, _ = self.request(method, path, body, headers=self.panel())
            self.assertEqual(resp.status, 403, path)
            resp, payload = self.request(method, path, body, headers=self.admin())
            self.assertEqual(resp.status, 200, path)
            self.assertTrue(json.loads(payload)["ok"])
        _, payload = self.request("GET", "/api/radio/search?q=jazz", headers=self.admin())
        self.assertEqual(json.loads(payload)["results"][0]["name"], "jazz")


if __name__ == "__main__":
    unittest.main()
