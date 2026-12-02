"""Configuracion persistente (config.json en %APPDATA%\\PhoneController).

Los accesos directos solo se pueden cambiar desde la pagina de configuracion
del PC (token de administrador). El movil solo puede pedir que se ejecute un
acceso directo existente por su id.
"""
import copy
import json
import logging
import os
import re
import secrets
import threading

from . import catalog, keys, paths, widgets

log = logging.getLogger(__name__)

DEFAULT_PORT = 8790
MAX_SHORTCUTS = 48

DEFAULT_SHORTCUTS = [
    {"label": "Escritorio", "icon": "desktop", "type": "builtin", "value": "show_desktop"},
    {"label": "Bloquear", "icon": "lock", "type": "builtin", "value": "lock"},
    {"label": "Recorte", "icon": "screenshot", "type": "builtin", "value": "screenshot"},
    {"label": "Tareas", "icon": "activity", "type": "builtin", "value": "task_manager"},
    {"label": "Explorador", "icon": "folder", "type": "builtin", "value": "explorer"},
    {"label": "Navegador", "icon": "globe", "type": "url", "value": "https://www.google.com"},
    {"label": "Terminal", "icon": "terminal", "type": "app", "value": "wt.exe"},
    {"label": "Calculadora", "icon": "calc", "type": "app", "value": "calc.exe"},
    {"label": "Ajustes", "icon": "settings", "type": "builtin", "value": "windows_settings"},
    {"label": "Apagar pantalla", "icon": "moon", "type": "builtin", "value": "display_off"},
    {"label": "Copiar", "icon": "clipboard", "type": "keys", "value": "ctrl+c"},
    {"label": "Pegar", "icon": "file", "type": "keys", "value": "ctrl+v"},
]

DEFAULTS = {
    "port": DEFAULT_PORT,
    "adb": {"enabled": True, "path": "", "serial": "", "open_panel": True, "stay_awake": True},
    "weather": {"enabled": False, "name": "", "latitude": None, "longitude": None, "units": "celsius"},
    "claude": {"enabled": True, "recent_minutes": 60},
    "features": {"remote": True, "screen": True, "clipboard": True, "usage": True, "claude_alerts": True,
                 "files": True, "github": False, "ai_usage": True},
    "approvals": {"enabled": False, "timeout": 90},
    "alerts": {"cpu": True, "cpu_threshold": 90, "ram": True, "ram_threshold": 92, "disk": True,
               "disk_free_gb": 10, "battery": True, "battery_pct": 20, "minutes": 3},
    "panel": {
        "night_dim": True, "dim_start": "23:00", "dim_end": "07:00", "dim_level": 60,
        "pixel_shift": True, "clock_seconds": False, "ambient": True, "ambient_minutes": 5,
        "language": "auto",
    },
    "shortcuts": DEFAULT_SHORTCUTS,
    "dashboard": widgets.default_dashboard(),
    "calendar": {"enabled": False, "url": "", "days": 7},
    "radio": {"stations": []},
    "webhooks": {"enabled": False},
}

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):")
_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")


class ValidationError(ValueError):
    pass


def _bool(value, name):
    if isinstance(value, bool):
        return value
    raise ValidationError(f"{name}: debe ser verdadero o falso")


def _int(value, name, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{name}: debe ser un numero")
    value = int(value)
    if not lo <= value <= hi:
        raise ValidationError(f"{name}: debe estar entre {lo} y {hi}")
    return value


def _str(value, name, max_len, allow_empty=True):
    if not isinstance(value, str):
        raise ValidationError(f"{name}: debe ser texto")
    value = value.strip()
    if not allow_empty and not value:
        raise ValidationError(f"{name}: no puede estar vacio")
    if len(value) > max_len:
        raise ValidationError(f"{name}: maximo {max_len} caracteres")
    if any(ord(c) < 32 for c in value):
        raise ValidationError(f"{name}: contiene caracteres de control")
    return value


def validate_url(value: str) -> str:
    value = _str(value, "URL", 2000, allow_empty=False)
    m = _SCHEME_RE.match(value)
    if not m:
        raise ValidationError("URL: debe empezar por un esquema, por ejemplo https://")
    scheme = m.group(1).lower()
    if scheme in catalog.BLOCKED_URL_SCHEMES:
        raise ValidationError(f"URL: el esquema '{scheme}:' no esta permitido")
    return value


MAX_WEBHOOK_BODY = 2000
MAX_STATIONS = 24
LANGUAGES = ("auto", "es", "en")


def validate_web_url(value, what, schemes=("http", "https"), allow_empty=False):
    """URL de red (http/https y, si se pide, webcal) sin espacios ni caracteres de control."""
    value = _str(value, what, 2000, allow_empty=allow_empty).strip()
    if not value and allow_empty:
        return ""
    if any(c.isspace() or ord(c) < 32 for c in value):
        raise ValidationError(f"{what}: la direccion no puede tener espacios")
    m = _SCHEME_RE.match(value)
    rest = value[len(m.group(0)):] if m else ""
    if not m or m.group(1).lower() not in schemes or not rest.startswith("//") or len(rest) <= 2:
        raise ValidationError(f"{what}: debe empezar por " + " o ".join(s + "://" for s in schemes))
    return value


def validate_shortcut(item, index, used_ids):
    name = f"Acceso {index + 1}"
    if not isinstance(item, dict):
        raise ValidationError(f"{name}: formato no valido")
    label = _str(item.get("label", ""), f"{name} (nombre)", 40, allow_empty=False)
    icon = item.get("icon") or "app"
    if icon not in catalog.ICONS:
        raise ValidationError(f"{name}: icono desconocido '{icon}'")
    kind = item.get("type")
    if kind not in catalog.SHORTCUT_TYPES:
        raise ValidationError(f"{name}: tipo desconocido '{kind}'")
    value = item.get("value", "")
    args = ""
    if kind == "builtin":
        if value not in catalog.BUILTIN_ACTIONS:
            raise ValidationError(f"{name}: accion integrada desconocida '{value}'")
    elif kind == "url":
        value = validate_url(value)
    elif kind == "app":
        value = _str(value, f"{name} (programa)", 400, allow_empty=False)
        args = _str(item.get("args", ""), f"{name} (argumentos)", 400)
    elif kind == "keys":
        value = _str(value, f"{name} (teclas)", 80, allow_empty=False)
        try:
            keys.parse_combo(value)
        except ValueError as exc:
            raise ValidationError(f"{name}: {exc}") from None
        value = value.lower().replace(" ", "")
    elif kind == "text":
        if not isinstance(value, str) or not value:
            raise ValidationError(f"{name}: el texto no puede estar vacio")
        if len(value) > keys.MAX_TEXT:
            raise ValidationError(f"{name}: maximo {keys.MAX_TEXT} caracteres")
    elif kind == "webhook":
        value = validate_web_url(value, f"{name} (webhook)")
        args = item.get("args", "")
        if not isinstance(args, str) or len(args) > MAX_WEBHOOK_BODY or any(ord(c) < 32 and c not in "\n\r\t" for c in args):
            raise ValidationError(f"{name}: el cuerpo debe ser texto de hasta {MAX_WEBHOOK_BODY} caracteres")
        args = args.replace("\r\n", "\n").strip()
    elif kind == "macro":
        try:
            parse_macro(value)
        except ValueError as exc:
            raise ValidationError(f"{name}: {exc}") from None
        value = value.replace("\r\n", "\n").strip()
    sid = item.get("id")
    if not isinstance(sid, str) or not _ID_RE.match(sid) or sid in used_ids:
        sid = _new_id(used_ids)
    used_ids.add(sid)
    clean = {"id": sid, "label": label, "icon": icon, "type": kind, "value": value}
    if kind in ("app", "webhook") and args:
        clean["args"] = args
    return clean


MAX_MACRO_STEPS = 40
MAX_MACRO_WAIT = 60_000


def parse_macro(text):
    """Una macro es una lista de pasos, uno por linea: 'tipo valor'.

        keys ctrl+c       text hola         wait 500 (ms)
        app notepad.exe | argumentos        url https://...   builtin lock
    Las lineas vacias y las que empiezan por # se ignoran. Devuelve [(tipo, valor, args)].
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("la macro esta vacia")
    steps, total_wait = [], 0
    for n, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        kind, _, arg = line.partition(" ")
        kind, arg = kind.lower(), arg.strip()
        if kind not in catalog.MACRO_STEPS:
            raise ValueError(f"linea {n}: paso desconocido '{kind}' (usa {', '.join(catalog.MACRO_STEPS)})")
        args = ""
        if kind == "keys":
            try:
                keys.parse_combo(arg)
            except ValueError as exc:
                raise ValueError(f"linea {n}: {exc}") from None
        elif kind == "text":
            if not arg or len(arg) > 500:
                raise ValueError(f"linea {n}: el texto debe tener entre 1 y 500 caracteres")
        elif kind == "wait":
            if not arg.isdigit() or not 10 <= int(arg) <= 10_000:
                raise ValueError(f"linea {n}: wait necesita milisegundos entre 10 y 10000")
            total_wait += int(arg)
        elif kind == "app":
            arg, _, args = arg.partition("|")
            arg, args = arg.strip(), args.strip()
            if not arg:
                raise ValueError(f"linea {n}: falta el programa")
        elif kind == "url":
            try:
                arg = validate_url(arg)
            except ValidationError as exc:
                raise ValueError(f"linea {n}: {exc}") from None
        elif kind == "builtin":
            if arg not in catalog.BUILTIN_ACTIONS or arg in catalog.CONFIRM_BUILTINS:
                raise ValueError(f"linea {n}: accion integrada no valida en una macro '{arg}'")
        steps.append((kind, arg, args))
    if not steps:
        raise ValueError("la macro no tiene pasos")
    if len(steps) > MAX_MACRO_STEPS:
        raise ValueError(f"maximo {MAX_MACRO_STEPS} pasos")
    if total_wait > MAX_MACRO_WAIT:
        raise ValueError("las esperas suman mas de 60 segundos")
    return steps


def _new_id(used):
    while True:
        sid = "s" + secrets.token_hex(3)
        if sid not in used:
            return sid


def validate_shortcuts(items):
    if not isinstance(items, list):
        raise ValidationError("accesos directos: formato no valido")
    if len(items) > MAX_SHORTCUTS:
        raise ValidationError(f"maximo {MAX_SHORTCUTS} accesos directos")
    used = set()
    return [validate_shortcut(item, i, used) for i, item in enumerate(items)]


def validate_section(section, value, current):
    """Valida una seccion de ajustes y devuelve la version limpia."""
    if not isinstance(value, dict) and section != "shortcuts":
        raise ValidationError(f"{section}: formato no valido")
    if section == "shortcuts":
        return validate_shortcuts(value)
    if section == "dashboard":
        try:
            return widgets.validate_dashboard(value)
        except widgets.LayoutError as exc:
            raise ValidationError(f"Paginas: {exc}") from None
    out = copy.deepcopy(current)
    if section == "adb":
        for key in ("enabled", "open_panel", "stay_awake"):
            if key in value:
                out[key] = _bool(value[key], f"adb.{key}")
        if "path" in value:
            out["path"] = _str(value["path"], "Ruta de adb", 400)
        if "serial" in value:
            serial = _str(value["serial"], "Numero de serie", 64)
            if serial and not re.match(r"^[A-Za-z0-9._:\-]+$", serial):
                raise ValidationError("Numero de serie: caracteres no validos")
            out["serial"] = serial
    elif section == "weather":
        if "enabled" in value:
            out["enabled"] = _bool(value["enabled"], "clima.activado")
        if "name" in value:
            out["name"] = _str(value["name"], "Ciudad", 120)
        for key, lo, hi in (("latitude", -90, 90), ("longitude", -180, 180)):
            if key in value:
                v = value[key]
                if v is None:
                    out[key] = None
                elif isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                    raise ValidationError(f"clima.{key}: valor no valido")
                else:
                    out[key] = round(float(v), 4)
        if "units" in value:
            if value["units"] not in ("celsius", "fahrenheit"):
                raise ValidationError("clima.unidades: usa celsius o fahrenheit")
            out["units"] = value["units"]
        if out["enabled"] and (out["latitude"] is None or out["longitude"] is None):
            raise ValidationError("Clima: elige una ciudad antes de activarlo")
    elif section == "claude":
        if "enabled" in value:
            out["enabled"] = _bool(value["enabled"], "claude.activado")
        if "recent_minutes" in value:
            out["recent_minutes"] = _int(value["recent_minutes"], "claude.minutos", 5, 1440)
    elif section == "approvals":
        if "enabled" in value:
            out["enabled"] = _bool(value["enabled"], "aprobaciones.activado")
        if "timeout" in value:
            out["timeout"] = _int(value["timeout"], "aprobaciones.espera", 20, 300)
    elif section == "features":
        for key in ("remote", "screen", "clipboard", "usage", "claude_alerts", "files", "github", "ai_usage"):
            if key in value:
                out[key] = _bool(value[key], f"funciones.{key}")
    elif section == "calendar":
        if "enabled" in value:
            out["enabled"] = _bool(value["enabled"], "calendario.activado")
        if "url" in value:
            out["url"] = validate_web_url(value["url"], "Calendario", ("https", "http", "webcal"), allow_empty=True)
        if "days" in value:
            out["days"] = _int(value["days"], "calendario.dias", 1, 30)
        if out["enabled"] and not out["url"]:
            raise ValidationError("Calendario: pega el enlace .ics para activarlo")
    elif section == "radio":
        stations = value.get("stations", [])
        if not isinstance(stations, list) or len(stations) > MAX_STATIONS:
            raise ValidationError(f"Radio: hasta {MAX_STATIONS} emisoras")
        clean, seen = [], set()
        for n, item in enumerate(stations, 1):
            if not isinstance(item, dict):
                raise ValidationError(f"Radio: emisora {n} no valida")
            name = _str(item.get("name", ""), f"Radio: nombre de la emisora {n}", 60, allow_empty=False).strip()
            url = validate_web_url(item.get("url", ""), f"Radio: emisora {n}")
            if url in seen:
                continue
            seen.add(url)
            clean.append({"name": name, "url": url})
        out = {"stations": clean}
    elif section == "webhooks":
        if "enabled" in value:
            out["enabled"] = _bool(value["enabled"], "avisos.activado")
    elif section == "alerts":
        for key in ("cpu", "ram", "disk", "battery"):
            if key in value:
                out[key] = _bool(value[key], f"alertas.{key}")
        for key, lo, hi in (("cpu_threshold", 50, 100), ("ram_threshold", 50, 100), ("disk_free_gb", 1, 500),
                            ("battery_pct", 5, 80), ("minutes", 1, 60)):
            if key in value:
                out[key] = _int(value[key], f"alertas.{key}", lo, hi)
    elif section == "panel":
        for key in ("night_dim", "pixel_shift", "clock_seconds", "ambient"):
            if key in value:
                out[key] = _bool(value[key], f"panel.{key}")
        if "ambient_minutes" in value:
            out["ambient_minutes"] = _int(value["ambient_minutes"], "panel.reposo", 1, 120)
        for key in ("dim_start", "dim_end"):
            if key in value:
                v = value[key]
                if not isinstance(v, str) or not _TIME_RE.match(v):
                    raise ValidationError(f"panel.{key}: usa el formato HH:MM")
                out[key] = v
        if "dim_level" in value:
            out["dim_level"] = _int(value["dim_level"], "panel.atenuacion", 10, 90)
        if "language" in value:
            if value["language"] not in LANGUAGES:
                raise ValidationError("Idioma: elige automatico, espanol o ingles")
            out["language"] = value["language"]
    else:
        raise ValidationError(f"seccion desconocida: {section}")
    return out


def _merge(defaults, data):
    out = copy.deepcopy(defaults)
    if not isinstance(data, dict):
        return out
    for key, value in data.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            for sub, subval in value.items():
                if sub in out[key]:
                    out[key][sub] = subval
        else:
            out[key] = value
    return out


class Config:
    SECTIONS = ("adb", "weather", "claude", "features", "approvals", "alerts", "panel", "shortcuts", "dashboard",
                "calendar", "radio", "webhooks")

    def __init__(self, path=None):
        self.path = path or paths.config_file()
        self._lock = threading.RLock()
        self._listeners = []
        self.data = {}
        self.load()

    # -- persistencia -------------------------------------------------------
    def load(self):
        raw = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                backup = self.path.with_suffix(".broken.json")
                log.error("config.json no se pudo leer (%s); se guarda copia en %s", exc, backup)
                try:
                    os.replace(self.path, backup)
                except OSError:
                    pass
                raw = {}
        data = _merge(DEFAULTS, raw)
        try:
            data["shortcuts"] = validate_shortcuts(data.get("shortcuts", []))
        except ValidationError as exc:
            log.error("accesos directos no validos (%s); se usan los de fabrica", exc)
            data["shortcuts"] = validate_shortcuts(DEFAULT_SHORTCUTS)
        for section in ("adb", "weather", "claude", "features", "approvals", "alerts", "panel", "dashboard",
                        "calendar", "radio", "webhooks"):
            try:
                data[section] = validate_section(section, data[section], DEFAULTS[section])
            except ValidationError as exc:
                log.error("seccion %s no valida (%s); se usan valores de fabrica", section, exc)
                data[section] = copy.deepcopy(DEFAULTS[section])
        try:
            data["port"] = _int(data.get("port", DEFAULT_PORT), "port", 1024, 65535)
        except ValidationError:
            data["port"] = DEFAULT_PORT
        for key in ("panel_token", "admin_token", "hook_token", "notify_token"):
            token = data.get(key)
            if not isinstance(token, str) or len(token) < 24:
                data[key] = secrets.token_urlsafe(32)
        with self._lock:
            self.data = data
        self.save()

    def save(self):
        with self._lock:
            text = json.dumps(self.data, indent=2, ensure_ascii=False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.path)

    # -- acceso -------------------------------------------------------------
    @property
    def port(self):
        return self.data["port"]

    @property
    def panel_token(self):
        return self.data["panel_token"]

    @property
    def admin_token(self):
        return self.data["admin_token"]

    @property
    def hook_token(self):
        return self.data["hook_token"]

    @property
    def notify_token(self):
        return self.data["notify_token"]

    def rotate_notify_token(self):
        with self._lock:
            self.data["notify_token"] = secrets.token_urlsafe(32)
        self.save()
        return self.data["notify_token"]

    def section(self, name):
        with self._lock:
            return copy.deepcopy(self.data[name])

    def shortcut(self, sid):
        with self._lock:
            for item in self.data["shortcuts"]:
                if item["id"] == sid:
                    return dict(item)
        return None

    def public_shortcuts(self):
        """Lo que ve el movil: nunca rutas, argumentos ni texto."""
        with self._lock:
            return [{"id": s["id"], "label": s["label"], "icon": s["icon"],
                     "confirm": s["type"] == "builtin" and s["value"] in catalog.CONFIRM_BUILTINS}
                    for s in self.data["shortcuts"]]

    def settings_view(self):
        with self._lock:
            return {key: copy.deepcopy(self.data[key]) for key in self.SECTIONS}

    def on_change(self, callback):
        self._listeners.append(callback)

    def update(self, changes):
        """Valida y guarda. Devuelve la lista de secciones cambiadas."""
        if not isinstance(changes, dict):
            raise ValidationError("formato no valido")
        unknown = set(changes) - set(self.SECTIONS)
        if unknown:
            raise ValidationError(f"secciones desconocidas: {', '.join(sorted(unknown))}")
        with self._lock:
            clean = {s: validate_section(s, v, self.data[s]) for s, v in changes.items()}
            self.data.update(clean)
            self.save()
        for callback in self._listeners:
            try:
                callback(set(clean))
            except Exception:  # noqa: BLE001 - un oyente roto no debe tumbar el guardado
                log.exception("error en oyente de configuracion")
        return sorted(clean)
