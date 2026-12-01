"""Comprobaciones de seguridad de las peticiones HTTP.

Modelo de amenaza:
  * El servidor solo escucha en 127.0.0.1; el movil llega por el tunel USB de adb.
  * Cualquier pagina web abierta en el navegador del PC puede intentar hablar con
    127.0.0.1. Por eso se valida la cabecera Host (contra DNS rebinding), el
    Origin / Sec-Fetch-Site en peticiones que cambian algo, se exige JSON (fuerza
    una comprobacion CORS previa que nunca se aprueba) y un token propio.
  * El panel del movil tiene un token que solo permite ejecutar accesos ya
    configurados. Cambiar la configuracion exige una sesion de administrador que
    solo se obtiene desde el propio PC (lanzador "Configuracion").
"""
import hmac
import secrets
import threading
import time

TOKEN_HEADER = "X-PC-Token"
LOGIN_CODE_TTL = 120
SESSION_TTL = 12 * 3600


def allowed_hosts(port):
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}


def allowed_origins(port):
    return {f"http://{h}" for h in allowed_hosts(port)}


def host_ok(host, port):
    return bool(host) and host.strip().lower() in allowed_hosts(port)


def origin_ok(headers, port):
    origin = headers.get("Origin")
    if origin is not None and origin.strip().lower() not in allowed_origins(port):
        return False
    site = headers.get("Sec-Fetch-Site")
    if site is not None and site.strip().lower() not in ("same-origin", "none"):
        return False
    return True


def token_equal(given, expected):
    if not isinstance(given, str) or not isinstance(expected, str) or not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


class AdminSessions:
    """Codigos de un solo uso y sesiones de administrador en memoria."""

    def __init__(self):
        self._lock = threading.Lock()
        self._codes = {}
        self._sessions = {}

    def _purge(self, now):
        self._codes = {c: t for c, t in self._codes.items() if t > now}
        self._sessions = {s: t for s, t in self._sessions.items() if t > now}

    def new_code(self):
        code = secrets.token_urlsafe(18)
        with self._lock:
            now = time.time()
            self._purge(now)
            self._codes[code] = now + LOGIN_CODE_TTL
        return code

    def redeem(self, code):
        with self._lock:
            now = time.time()
            self._purge(now)
            for known in list(self._codes):
                if token_equal(code, known):
                    del self._codes[known]
                    session = secrets.token_urlsafe(32)
                    self._sessions[session] = now + SESSION_TTL
                    return session
        return None

    def valid(self, session):
        with self._lock:
            now = time.time()
            self._purge(now)
            return any(token_equal(session, known) for known in self._sessions)
