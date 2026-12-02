"""El agente: reune monitor, audio, musica, Claude Code, clima, adb y acciones."""
import logging
import math
import secrets
import threading
import time
from collections import deque

from . import __version__, appvolume, calendar_ics, catalog, claude_setup, clipboard, config as config_mod, files, keys
from . import radio as radio_mod
from . import remote, screen, security
from . import usage as usage_mod
from . import weather as weather_mod
from . import widgets as widgets_mod
from .actions import ActionError, ActionRunner
from .adb import AdbBridge
from .alerts import AlertMonitor
from .approvals import ApprovalCenter
from .aiusage import AIUsage
from .brightness import Brightness
from .calendar_ics import CalendarFeed
from .events import EventBus
from .github import GitHub
from .audio import AudioController
from .claude import ClaudeSessions
from .media import NowPlaying
from .system import SystemMonitor
from .usage import UsageTracker
from .weather import Weather

log = logging.getLogger(__name__)

NOTIFY_LEVELS = ("info", "success", "warning", "danger")
NOTIFY_RATE = (20, 60)  # como mucho 20 avisos por minuto
SYSTEM_KEYS = ("cpu", "cores", "ghz", "mem", "gpu", "net", "disk_io", "drives", "battery",
               "uptime", "cpu_name", "threads", "gpu_name")


class Agent:
    def __init__(self, config):
        self.config = config
        self.started = time.time()
        self.admin = security.AdminSessions()
        self.monitor = SystemMonitor()
        self.audio = AudioController()
        self.media = NowPlaying()
        self.claude = ClaudeSessions(config)
        self.weather = Weather(config)
        self.usage = UsageTracker(config)
        self.actions = ActionRunner(config, self.audio)
        self._panel_seen = 0.0
        self.adb = AdbBridge(config, lambda: self._panel_seen)
        self.boot = secrets.token_hex(4)
        self.events = EventBus()
        self.approvals = ApprovalCenter(config, self.events, lambda: self._panel_seen, self.claude.title_for)
        self._hooks = claude_setup.status()
        self.alerts = AlertMonitor(config, self.monitor, self.events)
        self.inbox = files.Inbox()
        self.notes = files.Notes()
        self.brightness = Brightness()
        self.github = GitHub(config, self.events)
        self.ai = AIUsage(config)
        self.calendar = CalendarFeed(config)
        self._notify_times = deque()
        self._notify_lock = threading.Lock()
        self._audio_state = {"volume": None, "muted": None, "mic_muted": None}
        self._audio_lock = threading.Lock()
        self._stop = threading.Event()
        self.shutdown_event = threading.Event()
        config.on_change(lambda sections: "adb" in sections and self.adb.poke())

    # -- ciclo de vida ------------------------------------------------------------
    def start(self):
        self.monitor.start()
        self.media.start()
        self.claude.start()
        self.weather.start()
        self.usage.start()
        self.adb.start()
        self.alerts.start()
        self.github.start()
        self.ai.start()
        self.calendar.start()
        threading.Thread(target=self._audio_loop, name="audio-poll", daemon=True).start()
        threading.Thread(target=self._slow_loop, name="slow-poll", daemon=True).start()
        log.info("PhoneController %s iniciado", __version__)

    def stop(self):
        self._stop.set()
        for part in (self.monitor, self.media, self.claude, self.weather, self.usage, self.adb, self.alerts, self.github, self.ai,
                     self.calendar):
            try:
                part.stop()
            except Exception:  # noqa: BLE001
                log.exception("error al detener %s", part)

    def request_shutdown(self):
        time.sleep(0.2)  # deja salir la respuesta HTTP
        self.shutdown_event.set()

    def _audio_loop(self):
        while not self._stop.is_set():
            self._refresh_audio()
            self._stop.wait(1.0)

    def _slow_loop(self):
        tick = 0
        while not self._stop.is_set():
            if tick % 30 == 0:
                try:
                    self._hooks = claude_setup.status()
                except Exception:  # noqa: BLE001
                    log.exception("no se pudo leer el estado de los hooks de Claude Code")
            if tick % 120 == 0:
                try:
                    self.brightness.refresh()
                except Exception:  # noqa: BLE001
                    log.exception("no se pudo leer el brillo")
            tick += 1
            self._stop.wait(1.0)

    def _refresh_audio(self):
        try:
            state = self.audio.state()
        except Exception:  # noqa: BLE001
            log.exception("error leyendo el audio")
            return
        with self._audio_lock:
            self._audio_state = state

    def mark_panel(self):
        self._panel_seen = time.time()

    # -- estado -------------------------------------------------------------------
    def snapshot(self, after=-1):
        sysinfo = self.monitor.snapshot()
        adb = self.adb.status()
        with self._audio_lock:
            audio = dict(self._audio_state)
        return {
            "version": __version__,
            "boot": self.boot,
            "events_last": self.events.last_id(),
            "events": self.events.since(after) if after >= 0 else [],
            "approvals": self.approvals.pending(),
            "approvals_history": self.approvals.history()[:8],
            "claude_hooks": bool(self._hooks.get("installed")),
            "approvals_on": self.approvals.enabled(),
            "t": int(time.time() * 1000),
            "host": sysinfo.get("host"),
            "system": {k: sysinfo.get(k) for k in SYSTEM_KEYS},
            "history": sysinfo.get("history", {}),
            "procs": sysinfo.get("procs", []),
            "audio": audio,
            "media": self.media.snapshot(),
            "claude": self.claude.snapshot(),
            "weather": self.weather.snapshot(),
            "usage": self.usage.snapshot(),
            "watches": self.alerts.watches(),
            "brightness": self.brightness.snapshot(),
            "github": self.github.snapshot(),
            "ai": self.ai.snapshot(),
            "calendar": self.calendar.snapshot(),
            "radio": {"stations": self.config.section("radio")["stations"]},
            "pc": self._pc_presence(),
            "shortcuts": self.config.public_shortcuts(),
            "panel": self.config.section("panel"),
            "features": self.config.section("features"),
            "dashboard": self.config.section("dashboard"),
            "phone": {"adb": bool(adb.get("adb")),
                      "devices": sum(1 for d in adb.get("devices", []) if d.get("ready"))},
        }

    # -- acciones del panel -----------------------------------------------------------
    def run_action(self, body):
        if isinstance(body.get("id"), str):
            target = self.config.shortcut(body["id"]) or {}
        else:
            target = {"type": "builtin", "value": body.get("builtin")}
        if (target.get("type") == "builtin" and target.get("value") in catalog.CONFIRM_BUILTINS
                and body.get("confirmed") is not True):
            return False, "Manten pulsado el boton para confirmar"
        try:
            if isinstance(body.get("id"), str):
                label = self.actions.run_shortcut(body["id"])
            elif isinstance(body.get("builtin"), str):
                label = self.actions.run_builtin(body["builtin"])
            else:
                return False, "falta el id de la accion"
        except ActionError as exc:
            return False, str(exc)
        except (OSError, ValueError) as exc:
            log.warning("accion fallida: %s", exc)
            return False, f"no se pudo ejecutar: {exc}"
        if body.get("builtin") in ("volume_mute", "mic_toggle", "volume_up", "volume_down"):
            self._refresh_audio()
        return True, label

    def set_audio(self, body):
        try:
            if "volume" in body:
                value = body["volume"]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    return False, "volumen no valido"
                self.audio.set_volume(value)
            if "muted" in body:
                if not isinstance(body["muted"], bool):
                    return False, "valor no valido"
                self.audio.set_mute(body["muted"], microphone=False)
            if "mic_muted" in body:
                if not isinstance(body["mic_muted"], bool):
                    return False, "valor no valido"
                self.audio.set_mute(body["mic_muted"], microphone=True)
        except OSError as exc:
            log.warning("error de audio: %s", exc)
            return False, "no hay dispositivo de audio disponible"
        self._refresh_audio()
        with self._audio_lock:
            return True, dict(self._audio_state)

    # -- mezclador por aplicacion -----------------------------------------------------------
    def mixer_list(self):
        try:
            apps = appvolume.list_sessions()
        except OSError as exc:
            log.info("mezclador: %s", exc)
            return False, "no hay altavoz disponible"
        return True, [{"key": a["key"], "name": a["name"], "volume": a["volume"], "muted": a["muted"]} for a in apps]

    def mixer_set(self, body):
        key = body.get("key")
        if not isinstance(key, str) or not key or len(key) > 120:
            return False, "aplicacion no valida"
        try:
            if "volume" in body:
                value = body["volume"]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    return False, "volumen no valido"
                appvolume.set_volume(key, value)
            elif "muted" in body:
                if not isinstance(body["muted"], bool):
                    return False, "valor no valido"
                appvolume.set_mute(key, body["muted"])
            else:
                return False, "falta el volumen"
        except ValueError:
            return False, "esa aplicacion ya no esta sonando"
        except OSError as exc:
            log.info("mezclador: %s", exc)
            return False, "no hay altavoz disponible"
        return self.mixer_list()

    # -- avisos desde scripts del PC (webhook de entrada) -------------------------------------
    def notify(self, body):
        if not self.config.section("webhooks").get("enabled"):
            return 403, "los avisos externos estan desactivados en la configuracion del PC"
        title = body.get("title")
        message = body.get("message", "")
        level = body.get("level", "info")
        if not isinstance(title, str) or not title.strip() or len(title) > 80:
            return 400, "title debe ser texto de 1 a 80 caracteres"
        if not isinstance(message, str) or len(message) > 300:
            return 400, "message debe ser texto de hasta 300 caracteres"
        if level not in NOTIFY_LEVELS:
            return 400, "level debe ser info, success, warning o danger"
        now = time.monotonic()
        with self._notify_lock:
            while self._notify_times and now - self._notify_times[0] > NOTIFY_RATE[1]:
                self._notify_times.popleft()
            if len(self._notify_times) >= NOTIFY_RATE[0]:
                return 429, "demasiados avisos; espera un minuto"
            self._notify_times.append(now)
        clean = lambda text: " ".join(text.split())  # noqa: E731 - sin saltos de linea en el banner
        event = self.events.emit("notify", clean(title), clean(message), level=level)
        return 200, event["id"]

    def rotate_notify_token(self):
        return self.config.rotate_notify_token()

    # -- calendario y radio (configuracion) ---------------------------------------------------
    def calendar_test(self, body):
        url = body.get("url")
        days = body.get("days", 7)
        try:
            url = config_mod.validate_web_url(url, "el enlace", schemes=("http", "https", "webcal"))
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
                days = 7
            events = calendar_ics.fetch_upcoming(url, days=days, limit=CalendarFeed.LIMIT)
        except config_mod.ValidationError as exc:
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001 - se muestra al usuario sin la URL
            return False, calendar_ics.describe_error(exc)
        return True, events

    def radio_search(self, query):
        try:
            return True, radio_mod.search(query)
        except OSError as exc:
            return False, str(exc)

    def _pc_presence(self):
        try:
            return {"idle": int(usage_mod.idle_seconds()), "locked": usage_mod.is_locked()}
        except OSError:
            return {"idle": 0, "locked": False}

    # -- alertas, brillo, bandeja y notas -----------------------------------------------------
    def watch(self, body):
        try:
            key = self.alerts.watch(body.get("name"))
        except ValueError as exc:
            return False, str(exc)
        return True, f"Te avisare cuando termine {key}"

    def unwatch(self, body):
        return self.alerts.unwatch(body.get("name")), "ok"

    def set_brightness(self, body):
        level = body.get("level")
        if isinstance(level, bool) or not isinstance(level, (int, float)):
            return False, "brillo no valido"
        try:
            return True, self.brightness.set(level)
        except OSError as exc:
            return False, str(exc)

    def files_list(self):
        return {"folder": str(self.inbox.folder), "files": self.inbox.list()}

    def file_upload(self, name, stream, length):
        info = self.inbox.save(name, stream, length)
        log.info("archivo recibido del movil: %s (%s bytes)", info["name"], info["size"])
        return info

    def file_command(self, action, body):
        name = body.get("name")
        if not isinstance(name, str):
            return False, "falta el nombre"
        path = self.inbox.resolve(name)
        if not path:
            return False, "ese archivo ya no esta en la bandeja"
        if action == "delete":
            path.unlink()
            return True, "Archivo borrado"
        files.reveal(path)
        return True, "Mostrando el archivo en el PC"

    def notes_add(self, body):
        try:
            note = self.notes.add(body.get("text"))
        except (ValueError, OSError) as exc:
            return False, str(exc)
        return True, note

    def ring(self):
        self.events.emit("ring", "¡Aqui estoy!", "Toca la pantalla para parar", level="danger")
        return True

    # -- Claude Code (hooks) ----------------------------------------------------------------
    NOTIFY_TEXT = {
        "idle_prompt": ("Claude te espera", "Termino y espera tu respuesta", "info"),
        "permission_prompt": ("Claude pide permiso en el PC", "Respondelo en el PC", "warning"),
        "agent_needs_input": ("Claude te pregunta algo", "Necesita que respondas en el PC", "warning"),
        "elicitation_dialog": ("Claude te pregunta algo", "Necesita que respondas en el PC", "warning"),
        "elicitation_url_dialog": ("Claude te pide abrir un enlace", "Respondelo en el PC", "warning"),
    }

    def hook_permission(self, body):
        return self.approvals.submit(body)

    def hook_event(self, body):
        mode = body.get("mode")
        session = self.claude.title_for(body.get("transcript_path")) or "Claude Code"
        if mode == "stop":
            self.events.emit("claude", "Claude termino", session, level="success", state="waiting")
        elif mode == "notify":
            text = self.NOTIFY_TEXT.get(body.get("notification_type"))
            if text:
                self.events.emit("claude", text[0], f"{session} · {text[1]}", level=text[2], state="attention")
        return True

    def approval_decide(self, body, device=""):
        try:
            outcome = self.approvals.decide(str(body.get("id", "")), body.get("action"), body.get("message") or "",
                                            device=device)
        except ValueError as exc:
            return False, str(exc)
        return True, outcome

    def claude_hooks(self, action):
        try:
            if action == "install":
                self._hooks = claude_setup.install()
            elif action == "uninstall":
                self._hooks = claude_setup.uninstall()
            else:
                self._hooks = claude_setup.status()
        except claude_setup.SetupError as exc:
            return False, str(exc)
        log.info("hooks de Claude Code: %s", "conectados" if self._hooks.get("installed") else "desconectados")
        return True, self._hooks

    # -- mando, pantalla y portapapeles ---------------------------------------------------
    def feature(self, name):
        return bool(self.config.section("features").get(name))

    def remote(self, body):
        kind = body.get("type")

        def num(key, default=0.0):
            value = body.get(key, default)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} no valido")
            return float(value)

        button = body.get("button", "left")
        if button not in remote.BUTTONS:
            return False, "boton no valido"
        try:
            if kind == "move":
                remote.move(num("dx"), num("dy"))
            elif kind == "click":
                remote.click(button, double=body.get("double") is True)
            elif kind == "down":
                remote.press(button, True)
            elif kind == "up":
                remote.press(button, False)
            elif kind == "scroll":
                remote.scroll(num("dy"), num("dx"))
            elif kind == "tap":
                remote.tap(num("x"), num("y"), button)
            elif kind == "key":
                remote.key(body.get("key"))
            elif kind == "text":
                text = body.get("text")
                if not isinstance(text, str) or not text:
                    return False, "texto vacio"
                keys.type_text(text)
            else:
                return False, "orden desconocida"
        except ValueError as exc:
            return False, str(exc)
        except OSError as exc:
            log.warning("mando: %s", exc)
            return False, "Windows bloqueo la entrada (una ventana de administrador tiene el foco?)"
        return True, "ok"

    def screen_png(self):
        png, width, height = screen.capture()
        cursor = remote.cursor_relative()
        return png, width, height, cursor

    def clipboard_get(self):
        try:
            return True, clipboard.get_text()
        except OSError as exc:
            return False, str(exc)

    def clipboard_set(self, body):
        text = body.get("text")
        if not isinstance(text, str):
            return False, "texto no valido"
        try:
            n = clipboard.set_text(text)
        except OSError as exc:
            return False, str(exc)
        return True, f"{n} caracteres copiados en el PC"

    # -- configuracion (solo administrador) ---------------------------------------------
    def settings_payload(self):
        return {
            "ok": True,
            "version": __version__,
            "settings": self.config.settings_view(),
            "catalog": {
                "builtins": [{"id": k, "label": v[0], "icon": v[1]} for k, v in catalog.BUILTIN_ACTIONS.items()],
                "icons": list(catalog.ICONS),
                "types": list(catalog.SHORTCUT_TYPES),
                **widgets_mod.catalog_payload(),
            },
            "status": self.status(),
            "claude_hooks": self._hooks,
            "notify_token": self.config.notify_token,
        }

    def status(self):
        adb = self.adb.status()
        return {
            "uptime": int(time.time() - self.started),
            "port": self.config.port,
            "adb": adb,
            "panel_seen": int(time.time() - self._panel_seen) if self._panel_seen else None,
            "media": self.media.available,
            "config_path": str(self.config.path),
        }

    def update_settings(self, body):
        try:
            changed = self.config.update(body.get("settings", {}))
        except config_mod.ValidationError as exc:
            return False, str(exc)
        log.info("configuracion actualizada: %s", ", ".join(changed) or "nada")
        return True, self.config.settings_view()

    def test_shortcut(self, body):
        try:
            clean = config_mod.validate_shortcut(body.get("shortcut"), 0, set())
        except config_mod.ValidationError as exc:
            return False, str(exc)
        # Se ejecuta sin guardar, con un runner temporal sobre un unico acceso
        temp = _SingleShortcutConfig(clean)
        try:
            label = ActionRunner(temp, self.audio).run_shortcut(clean["id"])
        except ActionError as exc:
            return False, str(exc)
        except (OSError, ValueError) as exc:
            return False, f"no se pudo ejecutar: {exc}"
        return True, label

    def geocode(self, query):
        try:
            return weather_mod.geocode(query)
        except Exception as exc:  # noqa: BLE001
            log.info("busqueda de ciudad fallida: %s", exc)
            return []


class _SingleShortcutConfig:
    def __init__(self, item):
        self._item = item

    def shortcut(self, sid):
        return dict(self._item) if sid == self._item["id"] else None
