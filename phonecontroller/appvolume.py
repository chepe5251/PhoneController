"""Volumen por aplicacion (el mezclador de volumen de Windows).

Recorre las sesiones de audio del altavoz por defecto con IAudioSessionManager2 y
ajusta cada una con ISimpleAudioVolume. Llamadas COM directas por la tabla virtual,
igual que audio.py, sin paquetes externos.
"""
import ctypes
import logging
import ntpath
import threading
from contextlib import contextmanager
from ctypes import POINTER, byref, c_float, c_int, c_void_p, wintypes

from .audio import (CLSCTX_ALL, CLSID_MMDeviceEnumerator, COINIT_MULTITHREADED, E_CONSOLE, E_RENDER,
                    GUID, IID_IMMDeviceEnumerator, _DEVICE_ACTIVATE, _ENUM_GET_DEFAULT, _call, _check,
                    _ole32, _release)

log = logging.getLogger(__name__)

IID_IAudioSessionManager2 = GUID.from_str("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = GUID.from_str("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
IID_ISimpleAudioVolume = GUID.from_str("87CE5498-68D6-44E5-9215-6DA47EF883D8")

AUDIO_SESSION_STATE_EXPIRED = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYSTEM_KEY = "system"
SYSTEM_NAME = "Sonidos del sistema"

# Indices de la tabla virtual (IUnknown ocupa 0-2), comprobados en este equipo
_QUERY_INTERFACE = 0
_MGR_GET_SESSION_ENUMERATOR = 5      # IAudioSessionManager2 (3-4 son de IAudioSessionManager)
_SENUM_GET_COUNT = 3                 # IAudioSessionEnumerator
_SENUM_GET_SESSION = 4
_CTL_GET_STATE = 3                   # IAudioSessionControl
_CTL2_GET_SESSION_IDENTIFIER = 12    # IAudioSessionControl2 (hereda 3-11)
_CTL2_GET_PROCESS_ID = 14
_CTL2_IS_SYSTEM_SOUNDS = 15
_SAV_SET_MASTER = 3                  # ISimpleAudioVolume
_SAV_GET_MASTER = 4
_SAV_SET_MUTE = 5
_SAV_GET_MUTE = 6

# Nombres legibles para los ejecutables mas comunes (clave = nombre del exe en minusculas)
FRIENDLY_NAMES = {
    "chrome": "Chrome",
    "msedge": "Edge",
    "msedgewebview2": "Edge WebView",
    "firefox": "Firefox",
    "brave": "Brave",
    "opera": "Opera",
    "spotify": "Spotify",
    "discord": "Discord",
    "vlc": "VLC",
    "ms-teams": "Teams",
    "teams": "Teams",
    "zoom": "Zoom",
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
}

# Instancias propias para no tocar los prototipos de otros modulos
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                            POINTER(wintypes.DWORD))
_k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_k32.CloseHandle.restype = wintypes.BOOL
_ole = ctypes.WinDLL("ole32")
_ole.CoTaskMemFree.argtypes = (c_void_p,)
_ole.CoTaskMemFree.restype = None

_lock = threading.Lock()


# --- Agrupacion (pura, sin COM) ---

def _exe_stem(exe):
    """'C:\\...\\Chrome.EXE' -> 'Chrome'; cadena vacia si no hay ejecutable."""
    base = ntpath.basename((exe or "").strip())
    if base.lower().endswith(".exe"):
        base = base[:-4]
    return base


def session_key(raw):
    """Clave y nombre de una sesion cruda. La misma clave sirve para listar y para ajustar."""
    if raw.get("system"):
        return SYSTEM_KEY, SYSTEM_NAME
    stem = _exe_stem(raw.get("exe"))
    if stem:
        key = stem.lower()
        name = FRIENDLY_NAMES.get(key) or (stem[:1].upper() + stem[1:] if stem.islower() else stem)
        return key, name
    pid = int(raw.get("pid") or 0)
    if pid > 0:
        return f"pid{pid}", f"Proceso {pid}"
    return "desconocido", "Desconocido"


def aggregate(raw_sessions):
    """Agrupa las sesiones crudas por proceso.

    Cada sesion cruda es {"pid", "exe", "volume" (0.0-1.0), "muted", "system"}. Varias sesiones
    del mismo ejecutable quedan en una entrada: volumen = el mayor, silenciada = todas silenciadas.
    El orden es por nombre, con los sonidos del sistema al final.
    """
    groups = {}
    for raw in raw_sessions:
        key, name = session_key(raw)
        level = max(0, min(100, round(float(raw.get("volume") or 0.0) * 100)))
        muted = bool(raw.get("muted"))
        pid = int(raw.get("pid") or 0)
        entry = groups.get(key)
        if entry is None:
            entry = groups[key] = {"key": key, "name": name, "pids": [], "volume": level, "muted": muted}
        else:
            entry["volume"] = max(entry["volume"], level)
            entry["muted"] = entry["muted"] and muted
        if pid > 0 and pid not in entry["pids"]:  # el pid 0 (sonidos del sistema) no es un proceso real
            entry["pids"].append(pid)
    for entry in groups.values():
        entry["pids"].sort()
    return sorted(groups.values(), key=lambda e: (e["key"] == SYSTEM_KEY, e["name"].casefold(), e["key"]))


# --- COM ---

def _query(obj, iid, what):
    out = c_void_p()
    _call(obj, _QUERY_INTERFACE, (POINTER(GUID), POINTER(c_void_p)), byref(iid), byref(out), what=what)
    return out


def _process_image(pid):
    """Ruta del ejecutable de un proceso, o None si no se puede abrir."""
    handle = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _k32.QueryFullProcessImageNameW(handle, 0, buf, byref(size)):
            return None
        return buf.value
    finally:
        _k32.CloseHandle(handle)


def _image_from_identifier(ctl2):
    """Ruta del exe sacada del identificador de sesion ('...|\\Device\\...\\app.exe%b{...}').

    Sirve cuando el proceso no se deja abrir o la sesion no tiene un unico proceso.
    """
    text = c_void_p()
    try:
        _call(ctl2, _CTL2_GET_SESSION_IDENTIFIER, (POINTER(c_void_p),), byref(text),
              what="GetSessionIdentifier")
        ident = ctypes.wstring_at(text.value) if text.value else ""
    except OSError:
        return None
    finally:
        if text.value:
            _ole.CoTaskMemFree(text)
    _, _, rest = ident.partition("|")
    path = rest.split("%b", 1)[0]
    return path if path.lower().endswith(".exe") else None


def _read_session(ctl2, sav):
    """Datos crudos de una sesion viva."""
    system = _call(ctl2, _CTL2_IS_SYSTEM_SOUNDS, (), what="IsSystemSoundsSession") == 0  # S_OK; S_FALSE = 1
    pid = wintypes.DWORD()
    # La sesion de sistema (o una de varios procesos) devuelve AUDCLNT_S_NO_SINGLE_PROCESS y pid 0
    _call(ctl2, _CTL2_GET_PROCESS_ID, (POINTER(wintypes.DWORD),), byref(pid), what="GetProcessId")
    exe = None
    if not system:
        exe = (_process_image(pid.value) if pid.value else None) or _image_from_identifier(ctl2)
    level = c_float()
    muted = wintypes.BOOL()
    _call(sav, _SAV_GET_MASTER, (POINTER(c_float),), byref(level), what="GetMasterVolume")
    _call(sav, _SAV_GET_MUTE, (POINTER(wintypes.BOOL),), byref(muted), what="GetMute")
    return {"pid": pid.value, "exe": exe, "volume": level.value, "muted": bool(muted.value), "system": system}


@contextmanager
def _session_enumerator():
    """Enumerador de sesiones del altavoz por defecto; todo se libera al salir."""
    hr = _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    must_uninit = hr in (0, 1)  # S_OK o S_FALSE; si el hilo ya tenia otro modo, se usa tal cual
    enum, device, manager, sessions = c_void_p(), c_void_p(), c_void_p(), c_void_p()
    try:
        _check(_ole32.CoCreateInstance(byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                                       byref(IID_IMMDeviceEnumerator), byref(enum)), "CoCreateInstance")
        _call(enum, _ENUM_GET_DEFAULT, (c_int, c_int, POINTER(c_void_p)),
              E_RENDER, E_CONSOLE, byref(device), what="GetDefaultAudioEndpoint")
        _call(device, _DEVICE_ACTIVATE, (POINTER(GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)),
              byref(IID_IAudioSessionManager2), CLSCTX_ALL, None, byref(manager), what="Activate")
        _call(manager, _MGR_GET_SESSION_ENUMERATOR, (POINTER(c_void_p),), byref(sessions),
              what="GetSessionEnumerator")
        yield sessions
    finally:
        _release(sessions)
        _release(manager)
        _release(device)
        _release(enum)
        if must_uninit:
            _ole32.CoUninitialize()


def _each_session(visit):
    """Llama visit(raw, sav) por cada sesion viva (no caducada) del altavoz por defecto.

    Una sesion que no se deja leer se salta; los errores de visit se propagan. Los punteros
    solo viven durante la llamada a visit.
    """
    with _session_enumerator() as sessions:
        count = c_int()
        _call(sessions, _SENUM_GET_COUNT, (POINTER(c_int),), byref(count), what="GetCount")
        for index in range(count.value):
            ctl, ctl2, sav = c_void_p(), c_void_p(), c_void_p()
            try:
                try:
                    _call(sessions, _SENUM_GET_SESSION, (c_int, POINTER(c_void_p)), index, byref(ctl),
                          what="GetSession")
                    state = c_int()
                    _call(ctl, _CTL_GET_STATE, (POINTER(c_int),), byref(state), what="GetState")
                    if state.value == AUDIO_SESSION_STATE_EXPIRED:
                        continue
                    ctl2 = _query(ctl, IID_IAudioSessionControl2, "QueryInterface(IAudioSessionControl2)")
                    sav = _query(ctl, IID_ISimpleAudioVolume, "QueryInterface(ISimpleAudioVolume)")
                    raw = _read_session(ctl2, sav)
                except OSError as exc:
                    log.debug("sesion de audio %d ilegible: %s", index, exc)
                    continue
                visit(raw, sav)
            finally:
                _release(sav)
                _release(ctl2)
                _release(ctl)


def _set_master(sav, level):
    _call(sav, _SAV_SET_MASTER, (c_float, c_void_p), c_float(level), None, what="SetMasterVolume")


def _set_session_mute(sav, muted):
    _call(sav, _SAV_SET_MUTE, (wintypes.BOOL, c_void_p), 1 if muted else 0, None, what="SetMute")


# --- API ---

def raw_sessions():
    """Sesiones vivas sin agrupar (una por sesion de audio)."""
    out = []
    with _lock:
        _each_session(lambda raw, sav: out.append(raw))
    return out


def list_sessions():
    """Sesiones del altavoz por defecto agrupadas por aplicacion.

    Devuelve [{"key", "name", "pids", "volume" 0-100, "muted"}]. Lanza OSError si no hay altavoz.
    """
    return aggregate(raw_sessions())


def set_volume(key, percent):
    """Pone el volumen (0-100) de todas las sesiones de una aplicacion; si es mayor que 0, quita
    el silencio. Devuelve cuantas sesiones cambio; ValueError si no hay ninguna con esa clave."""
    percent = max(0, min(100, int(percent)))
    changed = 0

    def visit(raw, sav):
        nonlocal changed
        if session_key(raw)[0] != key:
            return
        _set_master(sav, percent / 100.0)
        if percent > 0:
            _set_session_mute(sav, False)
        changed += 1

    with _lock:
        _each_session(visit)
    if not changed:
        raise ValueError(f"no hay sesion de audio para {key!r}")
    return changed


def set_mute(key, muted):
    """Silencia o no todas las sesiones de una aplicacion. Devuelve cuantas sesiones cambio;
    ValueError si no hay ninguna con esa clave."""
    changed = 0

    def visit(raw, sav):
        nonlocal changed
        if session_key(raw)[0] != key:
            return
        _set_session_mute(sav, bool(muted))
        changed += 1

    with _lock:
        _each_session(visit)
    if not changed:
        raise ValueError(f"no hay sesion de audio para {key!r}")
    return changed
