"""Puente USB con el movil mediante adb (Android Platform Tools).

Cada pocos segundos mira los moviles conectados. Para cada uno autorizado:
  * crea el tunel `adb reverse tcp:PUERTO tcp:PUERTO` (el movil llega al PC por el cable),
  * mantiene la pantalla encendida mientras esta enchufado (opcional),
  * abre el panel si no hay ningun panel abierto.
El servidor del PC solo escucha en 127.0.0.1: sin cable no hay acceso por la red.
"""
import glob
import logging
import os
import re
import shutil
import subprocess
import threading
import time

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
POLL = 3
_SERIAL_RE = re.compile(r"^[A-Za-z0-9._:\-]+$")


def candidate_paths(configured=""):
    if configured:
        yield configured
    found = shutil.which("adb")
    if found:
        yield found
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        yield os.path.join(local, "Microsoft", "WinGet", "Links", "adb.exe")
        yield from sorted(glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages",
                                                 "Google.PlatformTools*", "platform-tools", "adb.exe")))
        yield os.path.join(local, "Android", "Sdk", "platform-tools", "adb.exe")
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(var):
            yield os.path.join(os.environ[var], "platform-tools", "adb.exe")
    home = os.path.expanduser("~")
    yield os.path.join(home, "scoop", "apps", "adb", "current", "platform-tools", "adb.exe")
    yield os.path.join(home, "scoop", "shims", "adb.exe")


def find_adb(configured=""):
    for path in candidate_paths(configured):
        if path and os.path.isfile(path):
            return path
    return None


def parse_devices(text):
    """Salida de `adb devices -l` -> lista de dispositivos."""
    devices = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2 or not _SERIAL_RE.match(parts[0]):
            continue
        info = {"serial": parts[0], "state": parts[1], "model": None, "product": None}
        for extra in parts[2:]:
            if ":" in extra:
                key, _, value = extra.partition(":")
                if key in ("model", "product", "device", "transport_id"):
                    info[key] = value
        if info["model"]:
            info["model"] = info["model"].replace("_", " ")
        devices.append(info)
    return devices


class AdbBridge:
    def __init__(self, config, panel_seen):
        """`panel_seen()` devuelve el instante (time.time) de la ultima consulta del panel."""
        self.config = config
        self.port = config.port
        self.panel_seen = panel_seen
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._ready = {}        # serial -> instante en que se preparo
        self._pending_open = {}  # serial -> instante a partir del cual abrir el panel si nadie lo usa
        self._status = {"enabled": True, "adb": None, "devices": [], "error": None}
        self._tick = 0
        self._lost_at = None   # cuando desaparecio el ultimo movil preparado
        self._healed = False   # ya se reinicio el servidor de adb por esta desconexion

    # -- utilidades -----------------------------------------------------------
    def _run(self, adb, *args, timeout=10):
        proc = subprocess.run([adb, *args], capture_output=True, timeout=timeout,
                              creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
        out = proc.stdout.decode("utf-8", "replace") + proc.stderr.decode("utf-8", "replace")
        return proc.returncode, out

    def _shell(self, adb, serial, *args, timeout=10):
        return self._run(adb, "-s", serial, "shell", *args, timeout=timeout)

    # -- ciclo ------------------------------------------------------------------
    def start(self):
        threading.Thread(target=self._loop, name="adb-bridge", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def poke(self):
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._cycle()
            except subprocess.TimeoutExpired:
                log.warning("adb no respondio a tiempo")
                with self._lock:
                    self._status["error"] = "adb no responde"
            except Exception:  # noqa: BLE001
                log.exception("error en el puente adb")
            self._wake.wait(POLL)
            self._wake.clear()
            self._tick += 1

    def _cycle(self):
        cfg = self.config.section("adb")
        if not cfg["enabled"]:
            with self._lock:
                self._status = {"enabled": False, "adb": None, "devices": [], "error": None}
                self._ready.clear()
            return
        adb = find_adb(cfg["path"])
        if not adb:
            with self._lock:
                self._status = {"enabled": True, "adb": None, "devices": [],
                                "error": "No encuentro adb. Instala Android Platform Tools (winget install Google.PlatformTools)."}
            return
        code, out = self._run(adb, "devices", "-l")
        devices = parse_devices(out) if code == 0 else []
        wanted = cfg["serial"]
        now = time.time()
        connected = set()
        for dev in devices:
            dev["ready"] = False
            if wanted and dev["serial"] != wanted:
                dev["ignored"] = True
                continue
            if dev["state"] != "device":
                continue
            serial = dev["serial"]
            connected.add(serial)
            first = serial not in self._ready
            if first or self._tick % 10 == 0:
                if self._ensure_reverse(adb, serial):
                    if first:
                        self._on_connected(adb, serial, cfg, now)
                    self._ready[serial] = self._ready.get(serial, now)
                else:
                    self._ready.pop(serial, None)
            dev["ready"] = serial in self._ready
            self._maybe_open(adb, serial, now)
        for serial in list(self._ready):
            if serial not in connected:
                log.info("movil %s desconectado", serial)
                self._ready.pop(serial, None)
                self._pending_open.pop(serial, None)
                if self._lost_at is None:
                    self._lost_at = now
        if connected:
            self._lost_at, self._healed = None, False
        elif self._lost_at and not self._healed and now - self._lost_at > 20:
            # A veces el servidor de adb no vuelve a ver el movil tras una reconexion:
            # se reinicia una sola vez por desconexion.
            self._healed = True
            log.info("el movil no ha vuelto; se reinicia el servidor de adb")
            self._run(adb, "kill-server")
            self._run(adb, "start-server", timeout=20)
        with self._lock:
            self._status = {"enabled": True, "adb": adb, "devices": devices,
                            "error": None if code == 0 else out.strip()[:200]}

    def _ensure_reverse(self, adb, serial):
        rule = f"tcp:{self.port} tcp:{self.port}"
        code, out = self._run(adb, "-s", serial, "reverse", "--list")
        if code == 0 and rule in out:
            return True
        code, out = self._run(adb, "-s", serial, "reverse", f"tcp:{self.port}", f"tcp:{self.port}")
        if code != 0:
            log.warning("adb reverse fallo en %s: %s", serial, out.strip()[:200])
            return False
        log.info("tunel USB listo en %s (puerto %s)", serial, self.port)
        return True

    def _on_connected(self, adb, serial, cfg, now):
        log.info("movil %s conectado", serial)
        if cfg["stay_awake"]:
            self._shell(adb, serial, "svc", "power", "stayon", "usb")
        if cfg["open_panel"]:
            # Si el panel ya estaba abierto volvera a consultar en unos segundos;
            # solo se abre si nadie lo hace.
            self._pending_open[serial] = now + 6

    def _maybe_open(self, adb, serial, now):
        due = self._pending_open.get(serial)
        if due is None or now < due:
            return
        self._pending_open.pop(serial, None)
        if now - self.panel_seen() < 8:
            log.info("el panel ya esta abierto en el movil; no se reabre")
            return
        self.open_panel(serial, adb=adb)

    # -- acciones -------------------------------------------------------------
    def open_panel(self, serial=None, adb=None):
        adb = adb or find_adb(self.config.section("adb")["path"])
        if not adb:
            return False, "adb no encontrado"
        targets = [serial] if serial else list(self._ready)
        if not targets:
            return False, "no hay ningun movil conectado y autorizado"
        url = f"http://127.0.0.1:{self.port}/"
        ok_any = False
        for target in targets:
            self._shell(adb, target, "input", "keyevent", "KEYCODE_WAKEUP")  # puede estar bloqueado; da igual
            component = self._installed_app(adb, target, url)
            args = ["am", "start", "-a", "android.intent.action.VIEW", "-d", url]
            if component:
                args += ["-n", component]
            code, out = self._shell(adb, target, *args)
            ok = code == 0 and "Error" not in out
            ok_any = ok_any or ok
            log.info("abrir panel en %s (%s): %s", target, component or "navegador", out.strip()[:160])
        return ok_any, "panel abierto" if ok_any else "no se pudo abrir el panel"

    def _installed_app(self, adb, serial, url):
        """Si el panel esta instalado como app (WebAPK), devuelve su actividad."""
        code, out = self._shell(adb, serial, "cmd", "package", "query-activities", "--brief",
                                "-a", "android.intent.action.VIEW", "-d", url)
        if code != 0:
            return None
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("org.chromium.webapk") and "/" in line:
                return line
        return None

    def status(self):
        with self._lock:
            return {**self._status, "devices": [dict(d) for d in self._status["devices"]]}
