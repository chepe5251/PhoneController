"""Servidor HTTP local (solo 127.0.0.1) del panel y de la configuracion."""
import hashlib
import json
import logging
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, icons, paths, security
from .config import LANGUAGES

log = logging.getLogger(__name__)

MAX_BODY = 64 * 1024
MAX_HOOK_BODY = 8 * 1024 * 1024

# Lista cerrada de archivos: no se sirve nada fuera de esta tabla.
STATIC = {
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/icons.js": ("icons.js", "text/javascript; charset=utf-8"),
    "/widgets.js": ("widgets.js", "text/javascript; charset=utf-8"),
    "/i18n.js": ("i18n.js", "text/javascript; charset=utf-8"),
    "/lang-en.js": ("lang-en.js", "text/javascript; charset=utf-8"),
    "/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
    "/settings.css": ("settings.css", "text/css; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
}
PAGES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/settings": "settings.html",
}
# media-src abierto: la radio reproduce emisoras de cualquier servidor (solo audio, nunca scripts)
PAGE_CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; media-src 'self' https: http:; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'; object-src 'none'")

MANIFEST = {
    "name": "PhoneController",
    "short_name": "PhoneController",
    "description": "Panel de control del PC",
    "id": "/",
    "start_url": "/?source=app",
    "scope": "/",
    "display": "fullscreen",
    "display_override": ["fullscreen", "standalone"],
    "orientation": "any",
    "background_color": "#06070b",
    "theme_color": "#06070b",
    "lang": "es",
    "icons": [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/icon-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}


class _Cache:
    def __init__(self):
        self._lock = threading.Lock()
        self._files = {}
        self._icons = {}

    def file(self, name):
        path = paths.WEB_DIR / name
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            hit = self._files.get(name)
            if hit and hit[0] == key:
                return hit[1], hit[2]
        data = path.read_bytes()
        etag = '"' + hashlib.sha1(data).hexdigest()[:16] + '"'
        with self._lock:
            self._files[name] = (key, data, etag)
        return data, etag

    def icon(self, name):
        with self._lock:
            if name in self._icons:
                return self._icons[name]
        if name == "icon-192.png":
            data = icons.make_png(192)
        elif name == "icon-512.png":
            data = icons.make_png(512)
        else:
            data = icons.make_png(512, maskable=True)
        with self._lock:
            self._icons[name] = data
        return data


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PhoneController"
    sys_version = ""
    timeout = 30

    @property
    def agent(self):
        return self.server.agent

    def log_message(self, fmt, *args):  # noqa: D401 - silenciar el registro por peticion
        log.debug("%s %s", self.address_string(), fmt % args)

    # -- respuesta ------------------------------------------------------------
    def _send(self, status, body=b"", ctype="application/json; charset=utf-8", headers=None, cache="no-store"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        if self.command == "POST" and not getattr(self, "_body_read", False):
            # Si se rechaza un POST sin leer su cuerpo, ese cuerpo quedaria en la conexion
            # y se confundiria con la siguiente peticion: se cierra la conexion.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    def _error(self, status, message):
        self._json(status, {"ok": False, "error": message})

    def _read_json(self, limit=MAX_BODY):
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ValueError("se esperaba application/json")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Content-Length no valido") from None
        if length < 0 or length > limit:
            raise ValueError("cuerpo demasiado grande")
        raw = self.rfile.read(length) if length else b"{}"
        self._body_read = True
        try:
            data = json.loads(raw.decode("utf-8"))
        except UnicodeDecodeError:
            raise ValueError("el cuerpo no es UTF-8") from None
        if not isinstance(data, dict):
            raise ValueError("se esperaba un objeto JSON")
        return data

    # -- autorizacion -----------------------------------------------------------
    def _host_ok(self):
        if security.host_ok(self.headers.get("Host"), self.server.port):
            return True
        self._error(403, "host no permitido")
        return False

    def _token(self):
        return self.headers.get(security.TOKEN_HEADER, "")

    def _is_admin(self):
        token = self._token()
        return security.token_equal(token, self.agent.config.admin_token) or self.agent.admin.valid(token)

    def _is_panel(self):
        return security.token_equal(self._token(), self.agent.config.panel_token) or self._is_admin()

    def _is_notify(self):
        # Token propio de los avisos externos: no sirve para nada mas
        return security.token_equal(self._token(), self.agent.config.notify_token)

    def _is_hook(self):
        # Solo el token del hook: ni el panel ni la configuracion pueden hacerse pasar por Claude Code
        return security.token_equal(self._token(), self.agent.config.hook_token)

    def _write_ok(self):
        if not security.origin_ok(self.headers, self.server.port):
            self._error(403, "origen no permitido")
            return False
        return True

    # -- metodos ----------------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self._host_ok():
                return
            url = urllib.parse.urlsplit(self.path)
            route = url.path
            if route in PAGES:
                return self._page(PAGES[route])
            if route in STATIC:
                return self._static(*STATIC[route])
            if route == "/manifest.webmanifest":
                return self._send(200, json.dumps(MANIFEST).encode(), "application/manifest+json", cache="no-cache")
            if route in ("/icon-192.png", "/icon-512.png", "/icon-maskable.png", "/favicon.ico"):
                name = "icon-192.png" if route == "/favicon.ico" else route[1:]
                return self._send(200, self.server.cache.icon(name), "image/png", cache="max-age=86400")
            if route == "/api/ping":
                return self._json(200, {"app": "PhoneController", "version": __version__})
            if route == "/api/media/art":
                art = self.agent.media.art()
                if not art:
                    return self._error(404, "sin caratula")
                return self._send(200, art[0], art[1], cache="max-age=3600")
            if route == "/api/state":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if self.headers.get("X-PC-Client") == "panel":
                    self.agent.mark_panel()
                try:
                    after = int(urllib.parse.parse_qs(url.query).get("after", ["-1"])[0])
                except ValueError:
                    after = -1
                return self._json(200, self.agent.snapshot(after))
            if route == "/api/screen":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if not self.agent.feature("screen"):
                    return self._error(403, "ver la pantalla esta desactivado en la configuracion del PC")
                png, width, height, cursor = self.agent.screen_png()
                headers = {"X-Screen-Size": f"{width}x{height}"}
                if cursor:
                    headers["X-Screen-Cursor"] = f"{cursor[0]:.4f},{cursor[1]:.4f}"
                return self._send(200, png, "image/png", headers=headers)
            if route == "/api/clipboard":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if not self.agent.feature("clipboard"):
                    return self._error(403, "el portapapeles esta desactivado en la configuracion del PC")
                ok, text = self.agent.clipboard_get()
                return self._json(200 if ok else 409, {"ok": ok, "text" if ok else "error": text})
            if route == "/api/files" or route.startswith("/api/files/") or route == "/api/notes":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if route == "/api/notes":
                    return self._json(200, {"ok": True, "notes": self.agent.notes.recent(), "path": str(self.agent.notes.path)})
                if not self.agent.feature("files"):
                    return self._error(403, "la bandeja esta desactivada en la configuracion del PC")
                if route == "/api/files":
                    return self._json(200, {"ok": True, **self.agent.files_list()})
                return self._download(urllib.parse.unquote(route[len("/api/files/"):]))
            if route == "/api/mixer":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                ok, result = self.agent.mixer_list()
                return self._json(200 if ok else 409, {"ok": ok, "apps" if ok else "error": result})
            if route == "/api/settings":
                if not self._is_admin():
                    return self._error(403, "se necesita acceso de administrador")
                return self._json(200, self.agent.settings_payload())
            if route == "/api/radio/search":
                if not self._is_admin():
                    return self._error(403, "se necesita acceso de administrador")
                query = urllib.parse.parse_qs(url.query).get("q", [""])[0]
                ok, result = self.agent.radio_search(query)
                return self._json(200 if ok else 502, {"ok": ok, "results" if ok else "error": result})
            if route == "/api/geocode":
                if not self._is_admin():
                    return self._error(403, "se necesita acceso de administrador")
                query = urllib.parse.parse_qs(url.query).get("q", [""])[0]
                return self._json(200, {"ok": True, "results": self.agent.geocode(query)})
            return self._error(404, "no existe")
        except (ConnectionError, TimeoutError):
            pass
        except Exception:  # noqa: BLE001
            log.exception("error en GET %s", self.path)
            self._safe_500()

    def do_POST(self):
        self._body_read = False
        try:
            if not self._host_ok() or not self._write_ok():
                return
            route = urllib.parse.urlsplit(self.path).path
            if route == "/api/files":
                return self._upload()
            try:
                # Las peticiones del hook pueden traer el contenido de un archivo entero
                body = self._read_json(MAX_HOOK_BODY if route.startswith("/api/hook/") else MAX_BODY)
            except ValueError as exc:
                return self._error(400, str(exc))
            if route.startswith("/api/hook/"):
                if not self._is_hook():
                    return self._error(403, "token no valido")
                if route == "/api/hook/permission":
                    result = self.agent.hook_permission(body) or {"decision": None}
                    return self._json(200, result)
                if route == "/api/hook/event":
                    self.agent.hook_event(body)
                    return self._json(200, {"ok": True})
                return self._error(404, "no existe")
            if route in ("/api/approval", "/api/approval/ack"):
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if route == "/api/approval/ack":
                    ok = self.agent.approvals.ack(str(body.get("id", "")))
                    return self._json(200 if ok else 404, {"ok": ok})
                ua = self.headers.get("User-Agent") or ""
                device = "movil" if "Android" in ua or "iPhone" in ua else "PC" if "Windows" in ua else "navegador"
                ok, msg = self.agent.approval_decide(body, device=device)
                return self._json(200 if ok else 409, {"ok": ok, "message" if ok else "error": msg})
            if route == "/api/login":
                session = self.agent.admin.redeem(body.get("code", ""))
                if not session:
                    return self._error(403, "codigo caducado o no valido; abre de nuevo la configuracion desde el PC")
                return self._json(200, {"ok": True, "token": session})
            if route == "/api/notify":
                if not self._is_notify():
                    return self._error(403, "token no valido")
                status, result = self.agent.notify(body)
                return self._json(status, {"ok": True, "id": result} if status == 200 else {"ok": False, "error": result})
            if route == "/api/mixer":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                ok, result = self.agent.mixer_set(body)
                return self._json(200 if ok else 400, {"ok": ok, "apps" if ok else "error": result})
            if route == "/api/action":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                ok, msg = self.agent.run_action(body)
                return self._json(200 if ok else 400, {"ok": ok, "message" if ok else "error": msg})
            if route == "/api/audio":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                ok, result = self.agent.set_audio(body)
                return self._json(200 if ok else 400, {"ok": ok, "audio" if ok else "error": result})
            if route in ("/api/watch", "/api/unwatch", "/api/brightness", "/api/notes",
                         "/api/files/delete", "/api/files/reveal"):
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if route == "/api/watch":
                    ok, msg = self.agent.watch(body)
                elif route == "/api/unwatch":
                    ok, msg = self.agent.unwatch(body)
                elif route == "/api/brightness":
                    ok, msg = self.agent.set_brightness(body)
                elif route == "/api/notes":
                    ok, msg = self.agent.notes_add(body)
                else:
                    if not self.agent.feature("files"):
                        return self._error(403, "la bandeja esta desactivada en la configuracion del PC")
                    ok, msg = self.agent.file_command(route.rsplit("/", 1)[1], body)
                return self._json(200 if ok else 400, {"ok": ok, "message" if ok else "error": msg})
            if route == "/api/remote":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if not self.agent.feature("remote"):
                    return self._error(403, "el mando esta desactivado en la configuracion del PC")
                ok, msg = self.agent.remote(body)
                return self._json(200 if ok else 400, {"ok": ok, "message" if ok else "error": msg})
            if route == "/api/clipboard":
                if not self._is_panel():
                    return self._error(403, "token no valido")
                if not self.agent.feature("clipboard"):
                    return self._error(403, "el portapapeles esta desactivado en la configuracion del PC")
                ok, msg = self.agent.clipboard_set(body)
                return self._json(200 if ok else 409, {"ok": ok, "message" if ok else "error": msg})
            if not self._is_admin():
                return self._error(403, "se necesita acceso de administrador")
            if route == "/api/settings":
                ok, result = self.agent.update_settings(body)
                return self._json(200 if ok else 400, {"ok": ok, "settings" if ok else "error": result})
            if route == "/api/login-code":
                return self._json(200, {"ok": True, "code": self.agent.admin.new_code()})
            if route == "/api/phone/open":
                ok, msg = self.agent.adb.open_panel()
                return self._json(200 if ok else 400, {"ok": ok, "message" if ok else "error": msg})
            if route == "/api/ring":
                self.agent.ring()
                return self._json(200, {"ok": True})
            if route == "/api/claude-hooks":
                ok, result = self.agent.claude_hooks(body.get("action", "status"))
                return self._json(200 if ok else 409, {"ok": ok, "hooks" if ok else "error": result})
            if route == "/api/calendar/test":
                ok, result = self.agent.calendar_test(body)
                return self._json(200 if ok else 400, {"ok": ok, "events" if ok else "error": result})
            if route == "/api/notify/rotate":
                return self._json(200, {"ok": True, "token": self.agent.rotate_notify_token()})
            if route == "/api/test-action":
                ok, msg = self.agent.test_shortcut(body)
                return self._json(200 if ok else 400, {"ok": ok, "message" if ok else "error": msg})
            if route == "/api/shutdown":
                self._json(200, {"ok": True})
                threading.Thread(target=self.agent.request_shutdown, daemon=True).start()
                return None
            return self._error(404, "no existe")
        except (ConnectionError, TimeoutError):
            pass
        except Exception:  # noqa: BLE001
            log.exception("error en POST %s", self.path)
            self._safe_500()

    # -- bandeja de archivos ------------------------------------------------------------
    def _upload(self):
        """Subida desde el movil: cuerpo binario con el nombre en X-File-Name (codificado)."""
        if not self._is_panel():
            return self._error(403, "token no valido")
        if not self.agent.feature("files"):
            return self._error(403, "la bandeja esta desactivada en la configuracion del PC")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._error(400, "Content-Length no valido")
        name = urllib.parse.unquote(self.headers.get("X-File-Name") or "archivo")
        try:
            info = self.agent.file_upload(name, self.rfile, length)
        except ValueError as exc:
            return self._error(400, str(exc))
        except OSError as exc:
            log.warning("no se pudo guardar la subida: %s", exc)
            return self._error(500, "no se pudo guardar el archivo en el PC")
        self._body_read = True
        return self._json(200, {"ok": True, "file": info})

    def _download(self, name):
        path = self.agent.inbox.resolve(name)
        if not path:
            return self._error(404, "ese archivo no esta en la bandeja")
        quoted = urllib.parse.quote(path.name)
        size = path.stat().st_size
        # Siempre como adjunto: nunca se muestra dentro del panel (un .html no podria leer el token)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
        self.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            # Por partes: no se carga el archivo entero en memoria
            with open(path, "rb") as fh:
                while True:
                    chunk = fh.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        return None

    def _safe_500(self):
        try:
            self._error(500, "error interno (mira el registro del agente)")
        except OSError:
            pass

    # -- paginas y estaticos ------------------------------------------------------
    def _page(self, name):
        data, _ = self.server.cache.file(name)
        text = data.decode("utf-8")
        text = text.replace("{{VERSION}}", __version__)
        lang = self.agent.config.section("panel").get("language")
        text = text.replace("{{LANG}}", lang if lang in LANGUAGES else "auto")
        if name == "index.html":
            text = text.replace("{{PANEL_TOKEN}}", self.agent.config.panel_token)
        self._send(200, text.encode("utf-8"), "text/html; charset=utf-8",
                   headers={"Content-Security-Policy": PAGE_CSP, "X-Frame-Options": "DENY"})

    def _static(self, name, ctype):
        data, etag = self.server.cache.file(name)
        if self.headers.get("If-None-Match") == etag:
            return self._send(304, b"", ctype, headers={"ETag": etag}, cache="no-cache")
        extra = {"ETag": etag}
        if name == "sw.js":
            extra["Service-Worker-Allowed"] = "/"
        return self._send(200, data, ctype, headers=extra, cache="no-cache")


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # en Windows SO_REUSEADDR permitiria secuestrar el puerto
    request_queue_size = 32

    def __init__(self, agent, port, host="127.0.0.1"):
        self.agent = agent
        self.cache = _Cache()
        super().__init__((host, port), Handler)
        self.port = self.server_address[1]  # puerto real (util con port=0 en las pruebas)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
