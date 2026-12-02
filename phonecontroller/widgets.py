"""Catalogo de widgets, plantillas y validacion del diseno del panel.

El panel tiene paginas "de widgets" que el usuario compone desde la configuracion del PC
(cuadricula de 6 columnas en horizontal y 2 en vertical) y paginas integradas (Control,
Mando, Sistema, Claude, Enfoque, Bandeja) que se pueden ocultar o reordenar.
"""
import copy
import re
import secrets

from . import catalog

# tipo -> (nombre, icono, tamanos "AnchoxAlto" permitidos, parametros {nombre: tipo})
WIDGETS = {
    "clock": ("Reloj", "clock", ("2x1", "2x2", "3x2", "4x2", "6x2", "6x3"), {}),
    "date": ("Fecha", "clock", ("1x1", "2x1"), {}),
    "worldclock": ("Relojes del mundo", "globe", ("2x1", "3x1", "2x2"), {"zones": "zones"}),
    "cpu": ("CPU", "cpu", ("1x1", "1x2", "2x1", "2x2"), {}),
    "ram": ("Memoria RAM", "memory", ("1x1", "1x2", "2x1", "2x2"), {}),
    "gpu": ("GPU", "gpu", ("1x1", "1x2", "2x1", "2x2"), {}),
    "disk": ("Disco", "drive", ("1x1", "1x2", "2x1", "2x2"), {}),
    "cores": ("Nucleos de la CPU", "cpu", ("2x1", "3x1", "4x1", "2x2", "3x2"), {}),
    "net": ("Red", "globe", ("2x1", "3x1", "2x2", "3x2"), {}),
    "procs": ("Procesos", "activity", ("3x1", "4x1", "2x2", "2x3", "3x2", "3x3"), {}),
    "drives": ("Discos", "drive", ("2x1", "2x2", "3x1"), {}),
    "battery": ("Bateria del PC", "battery", ("1x1", "2x1"), {}),
    "uptime": ("Tiempo encendido", "clock", ("1x1", "2x1"), {}),
    "pc": ("Estado del PC", "desktop", ("1x1", "2x1"), {}),
    "weather": ("Clima", "sun", ("1x1", "2x1", "3x1", "2x2"), {}),
    "media": ("Musica y video", "music", ("2x1", "3x1", "4x1", "2x2", "3x2"), {}),
    "volume": ("Volumen", "volume", ("2x1", "3x1", "4x1", "6x1"), {}),
    "mixer": ("Volumen por app", "sliders", ("2x2", "3x2", "4x2", "2x3", "3x3", "6x2"), {}),
    "radio": ("Radio", "radio", ("2x1", "3x1", "4x1", "2x2", "3x2"), {}),
    "mic": ("Microfono", "mic", ("1x1",), {}),
    "brightness": ("Brillo", "sun", ("2x1", "3x1", "4x1"), {}),
    "shortcuts": ("Accesos directos", "app", ("2x2", "3x2", "4x2", "6x1", "6x2", "6x3"), {}),
    "button": ("Boton de un acceso", "star", ("1x1", "2x1", "2x2"), {"shortcut": "shortcut"}),
    "claude": ("Claude Code (resumen)", "sparkle", ("2x1", "3x1", "4x1", "6x1"), {}),
    "sessions": ("Sesiones de IA", "sparkle", ("2x2", "3x2", "4x2", "3x3"), {}),
    "aiusage": ("Uso de IA", "activity", ("2x2", "3x2", "4x2", "3x1", "4x1", "6x1"), {}),
    "approvals": ("Permisos de Claude", "check", ("1x1", "2x1"), {}),
    "github": ("GitHub", "pr", ("2x2", "3x2", "3x3"), {}),
    "usage": ("Hoy en el PC", "clock", ("2x2", "2x3", "3x2"), {}),
    "calendar": ("Agenda", "calendar", ("2x1", "3x1", "2x2", "3x2", "4x2", "2x3", "3x3"), {}),
    "focus": ("Temporizador", "timer", ("1x1", "2x1", "2x2"), {}),
    "notes": ("Notas rapidas", "file", ("2x2", "3x2"), {}),
    "alerts": ("Ultimos avisos", "bell", ("2x1", "2x2", "3x2"), {}),
    "screen": ("Pantalla del PC", "desktop", ("2x2", "3x2", "4x3"), {}),
    "phonebat": ("Bateria del movil", "phone", ("1x1",), {}),
    "label": ("Texto", "file", ("1x1", "2x1", "3x1", "6x1"), {"text": "text"}),
}

BUILTIN_PAGES = ("control", "remote", "system", "claude", "focus", "inbox")
# pagina integrada -> (nombre, icono, descripcion)
BUILTIN_INFO = {
    "control": ("Control", "settings", "Musica, volumen, brillo y accesos directos"),
    "remote": ("Mando", "mouse", "Raton tactil, teclado y presentaciones"),
    "system": ("Sistema", "cpu", "CPU, red, procesos, GPU y discos en detalle"),
    "claude": ("Claude", "sparkle", "Sesiones de Claude Code y permisos pendientes"),
    "focus": ("Enfoque", "timer", "Temporizador Pomodoro y uso del PC de hoy"),
    "inbox": ("Bandeja", "tray", "Enviar y recibir archivos, notas rapidas"),
}
PAGE_ICONS = ("home", "star", "sparkle", "cpu", "music", "code", "desktop", "game", "heart", "bolt",
              "sun", "moon", "globe", "timer", "settings", "app", "activity", "clock")
MAX_PAGES = 5
MAX_WIDGETS = 24

_ZONES_RE = re.compile(r"^[A-Za-z0-9_+\-/, ]{0,240}$")
_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")


def _w(kind, size, **params):
    return {"type": kind, "size": size, **({"params": params} if params else {})}


TEMPLATES = {
    "clasico": ("Clasico", "El Inicio de siempre: reloj, medidores, Claude y musica", [
        {"name": "Inicio", "icon": "home", "widgets": [
            _w("clock", "2x2"), _w("cpu", "1x2"), _w("ram", "1x2"), _w("gpu", "1x2"), _w("disk", "1x2"),
            _w("claude", "4x1"), _w("media", "2x1")]},
    ]),
    "desarrollo": ("Desarrollo", "Claude Code, permisos, uso de IA, GitHub y procesos a la vista", [
        {"name": "Dev", "icon": "code", "widgets": [
            _w("claude", "4x1"), _w("approvals", "2x1"), _w("sessions", "2x2"), _w("aiusage", "2x2"), _w("github", "2x2")]},
        {"name": "PC", "icon": "cpu", "widgets": [
            _w("cpu", "1x1"), _w("ram", "1x1"), _w("gpu", "1x1"), _w("disk", "1x1"), _w("clock", "2x1"),
            _w("procs", "3x2"), _w("net", "3x1"), _w("cores", "3x1")]},
    ]),
    "musica": ("Musica", "Reproductor grande, volumen y accesos", [
        {"name": "Musica", "icon": "music", "widgets": [
            _w("media", "3x2"), _w("clock", "3x2"), _w("volume", "6x1")]},
    ]),
    "sistema": ("Sistema", "Todo el rendimiento del PC en una pantalla", [
        {"name": "Sistema", "icon": "activity", "widgets": [
            _w("cpu", "1x1"), _w("ram", "1x1"), _w("gpu", "1x1"), _w("disk", "1x1"), _w("uptime", "1x1"),
            _w("battery", "1x1"), _w("cores", "3x1"), _w("net", "3x1"), _w("procs", "3x1"), _w("drives", "3x1")]},
    ]),
    "botonera": ("Botonera", "Estilo Stream Deck: botones grandes con tus accesos", [
        {"name": "Botones", "icon": "app", "widgets": [_w("shortcuts", "6x3")]},
    ]),
    "reloj": ("Reloj de mesa", "Un reloj enorme con fecha, clima y musica", [
        {"name": "Reloj", "icon": "clock", "widgets": [_w("clock", "6x2"), _w("weather", "3x1"), _w("media", "3x1")]},
    ]),
    "enfoque": ("Concentracion", "Temporizador, notas y uso del PC", [
        {"name": "Foco", "icon": "timer", "widgets": [
            _w("focus", "2x2"), _w("notes", "2x2"), _w("usage", "2x2"), _w("clock", "2x1"), _w("alerts", "2x1"),
            _w("label", "2x1", text="Sin distracciones")]},
    ]),
    "minimo": ("Minimo", "Reloj y lo justo, ideal para pantallas OLED", [
        {"name": "Inicio", "icon": "home", "widgets": [_w("clock", "4x2"), _w("cpu", "1x1"), _w("ram", "1x1"),
                                                       _w("weather", "1x1"), _w("battery", "1x1"), _w("claude", "6x1")]},
    ]),
}

DEFAULT_TEMPLATE = "clasico"


class LayoutError(ValueError):
    pass


def _new_id(prefix, used):
    while True:
        sid = prefix + secrets.token_hex(3)
        if sid not in used:
            used.add(sid)
            return sid


def _clean_widget(item, used):
    if not isinstance(item, dict):
        raise LayoutError("widget con formato no valido")
    kind = item.get("type")
    if kind not in WIDGETS:
        raise LayoutError(f"widget desconocido '{kind}'")
    name, _, sizes, params_def = WIDGETS[kind]
    size = item.get("size") or sizes[0]
    if size not in sizes:
        raise LayoutError(f"{name}: tamano {size} no permitido (usa {', '.join(sizes)})")
    params = {}
    given = item.get("params") if isinstance(item.get("params"), dict) else {}
    for key, kind_p in params_def.items():
        value = given.get(key, "")
        if not isinstance(value, str):
            raise LayoutError(f"{name}: parametro {key} no valido")
        value = value.strip()
        if kind_p == "text":
            if len(value) > 80 or any(ord(c) < 32 for c in value):
                raise LayoutError(f"{name}: el texto debe tener hasta 80 caracteres")
        elif kind_p == "zones":
            if not _ZONES_RE.match(value):
                raise LayoutError(f"{name}: zonas horarias no validas (ej.: Europe/Madrid, America/New_York)")
        elif kind_p == "shortcut":
            if value and not _ID_RE.match(value):
                raise LayoutError(f"{name}: acceso directo no valido")
        params[key] = value
    wid = item.get("id")
    if not isinstance(wid, str) or not _ID_RE.match(wid) or wid in used:
        wid = _new_id("w", used)
    used.add(wid)
    out = {"id": wid, "type": kind, "size": size}
    if params:
        out["params"] = params
    return out


def validate_dashboard(value):
    if not isinstance(value, dict):
        raise LayoutError("diseno con formato no valido")
    pages = value.get("pages")
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
        raise LayoutError(f"debe haber entre 1 y {MAX_PAGES} paginas de widgets")
    used = set()
    clean_pages = []
    for n, page in enumerate(pages, 1):
        if not isinstance(page, dict):
            raise LayoutError(f"pagina {n}: formato no valido")
        name = page.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 20:
            raise LayoutError(f"pagina {n}: el nombre debe tener entre 1 y 20 caracteres")
        icon = page.get("icon") or "home"
        if icon not in PAGE_ICONS and icon not in catalog.ICONS:
            raise LayoutError(f"pagina {n}: icono desconocido")
        widgets = page.get("widgets")
        if not isinstance(widgets, list) or len(widgets) > MAX_WIDGETS:
            raise LayoutError(f"pagina {n}: hasta {MAX_WIDGETS} widgets")
        pid = page.get("id")
        if not isinstance(pid, str) or not _ID_RE.match(pid) or pid in used:
            pid = _new_id("p", used)
        used.add(pid)
        clean_pages.append({"id": pid, "name": name.strip(), "icon": icon,
                            "widgets": [_clean_widget(w, used) for w in widgets]})
    builtin = value.get("builtin", list(BUILTIN_PAGES))
    if not isinstance(builtin, list) or any(b not in BUILTIN_PAGES for b in builtin) or len(set(builtin)) != len(builtin):
        raise LayoutError("paginas integradas no validas")
    return {"pages": clean_pages, "builtin": list(builtin), "template": str(value.get("template") or "")[:20]}


def template_layout(key):
    if key not in TEMPLATES:
        raise LayoutError("plantilla desconocida")
    return validate_dashboard({"pages": copy.deepcopy(TEMPLATES[key][2]), "builtin": list(BUILTIN_PAGES), "template": key})


def default_dashboard():
    return template_layout(DEFAULT_TEMPLATE)


def catalog_payload():
    return {
        "widgets": {k: {"name": v[0], "icon": v[1], "sizes": list(v[2]), "params": v[3]} for k, v in WIDGETS.items()},
        "templates": {k: {"name": v[0], "description": v[1], "pages": copy.deepcopy(v[2])} for k, v in TEMPLATES.items()},
        "builtin_pages": list(BUILTIN_PAGES),
        "builtin_info": {k: {"name": v[0], "icon": v[1], "description": v[2]} for k, v in BUILTIN_INFO.items()},
        "page_icons": list(PAGE_ICONS),
        "max_pages": MAX_PAGES,
        "max_widgets": MAX_WIDGETS,
    }
