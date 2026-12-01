"""Tiempo de uso por aplicacion (ventana en primer plano). Todo se queda en este PC.

Cada 2 s mira que programa tiene el foco. Si no se ha tocado el teclado ni el
raton en 2 minutos no se cuenta. Guarda un archivo por dia en
%LOCALAPPDATA%\\PhoneController\\usage y borra los de mas de 14 dias.
Solo se guarda el nombre del programa, nunca titulos de ventanas ni contenido.
"""
import ctypes
import json
import logging
import os
import threading
import time
from datetime import date, timedelta
from ctypes import wintypes

from . import paths

log = logging.getLogger(__name__)

INTERVAL = 2.0
IDLE_LIMIT = 120          # s sin teclado ni raton -> no se cuenta
KEEP_DAYS = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

FRIENDLY = {
    "code": "VS Code", "cursor": "Cursor", "devenv": "Visual Studio", "idea64": "IntelliJ IDEA",
    "pycharm64": "PyCharm", "webstorm64": "WebStorm", "rider64": "Rider", "sublime_text": "Sublime Text",
    "notepad++": "Notepad++", "notepad": "Bloc de notas", "chrome": "Chrome", "msedge": "Edge",
    "firefox": "Firefox", "brave": "Brave", "opera": "Opera", "vivaldi": "Vivaldi", "arc": "Arc",
    "explorer": "Explorador", "windowsterminal": "Terminal", "wt": "Terminal", "powershell": "PowerShell",
    "pwsh": "PowerShell", "cmd": "Simbolo del sistema", "spotify": "Spotify", "discord": "Discord",
    "slack": "Slack", "ms-teams": "Teams", "teams": "Teams", "outlook": "Outlook", "olk": "Outlook",
    "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "onenote": "OneNote", "obs64": "OBS",
    "steam": "Steam", "steamwebhelper": "Steam", "claude": "Claude", "chatgpt": "ChatGPT",
    "whatsapp": "WhatsApp", "telegram": "Telegram", "vlc": "VLC", "figma": "Figma", "notion": "Notion",
    "obsidian": "Obsidian", "zoom": "Zoom", "githubdesktop": "GitHub Desktop", "postman": "Postman",
    "dbeaver": "DBeaver", "blender": "Blender", "photoshop": "Photoshop", "illustrator": "Illustrator",
    "afterfx": "After Effects", "premiere pro": "Premiere Pro", "taskmgr": "Administrador de tareas",
    "systemsettings": "Configuracion", "calculatorapp": "Calculadora", "mspaint": "Paint",
    "photos": "Fotos", "snippingtool": "Recortes",
}
IGNORED = {"lockapp", "searchhost", "searchapp", "shellexperiencehost", "startmenuexperiencehost",
           "textinputhost", "lockscreen", "logonui", "pythonw", "python"}


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD))
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_k32.GetTickCount.restype = wintypes.DWORD


def idle_seconds():
    info = LASTINPUTINFO(cbSize=ctypes.sizeof(LASTINPUTINFO))
    if not _user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return ((_k32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0


def is_locked():
    """True si la sesion esta bloqueada (pantalla de bloqueo o escritorio seguro)."""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return True
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return False
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return False
        return os.path.basename(buf.value).lower() in ("lockapp.exe", "logonui.exe")
    finally:
        _k32.CloseHandle(handle)


def friendly_name(exe):
    base = os.path.splitext(os.path.basename(exe))[0].lower()
    if base in FRIENDLY:
        return FRIENDLY[base]
    return os.path.splitext(os.path.basename(exe))[0][:40] or "Desconocido"


def foreground_app():
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    handle = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        exe = buf.value
    finally:
        _k32.CloseHandle(handle)
    base = os.path.splitext(os.path.basename(exe))[0].lower()
    if base in IGNORED:
        return None
    if base == "applicationframehost":
        # Apps de la tienda: el host es comun; el nombre de la app es el titulo de la ventana
        title = ctypes.create_unicode_buffer(256)
        _user32.GetWindowTextW(hwnd, title, 256)
        name = title.value.split(" - ")[-1].strip()[:40]
        return name or None
    return friendly_name(exe)


class UsageTracker:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._day = date.today().isoformat()
        self._totals = self._load(self._day)
        self._current = None
        self._dirty = False

    def _file(self, day):
        return paths.data_dir() / "usage" / f"{day}.json"

    def _load(self, day):
        try:
            data = json.loads(self._file(day).read_text(encoding="utf-8"))
            return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float))}
        except (OSError, ValueError):
            return {}

    def _save(self):
        with self._lock:
            if not self._dirty:
                return
            data = dict(self._totals)
            day = self._day
            self._dirty = False
        path = self._file(day)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            log.exception("no se pudo guardar el tiempo de uso")

    def _prune(self):
        folder = paths.data_dir() / "usage"
        limit = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
        try:
            for f in folder.glob("*.json"):
                if f.stem < limit:
                    f.unlink()
        except OSError:
            pass

    def start(self):
        self._prune()
        threading.Thread(target=self._run, name="usage", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._save()

    def _run(self):
        last = time.monotonic()
        last_save = last
        while not self._stop.wait(INTERVAL):
            now = time.monotonic()
            elapsed = min(now - last, INTERVAL * 2.5)
            last = now
            if not self.config.section("features")["usage"]:
                with self._lock:
                    self._current = None
                continue
            try:
                app = None if idle_seconds() > IDLE_LIMIT else foreground_app()
            except OSError:
                app = None
            today = date.today().isoformat()
            if today != self._day:
                self._save()
                with self._lock:
                    self._day, self._totals = today, {}
            with self._lock:
                self._current = app
                if app:
                    self._totals[app] = self._totals.get(app, 0.0) + elapsed
                    self._dirty = True
            if now - last_save > 60:
                self._save()
                last_save = now

    def snapshot(self):
        if not self.config.section("features")["usage"]:
            return {"enabled": False}
        with self._lock:
            items = sorted(self._totals.items(), key=lambda kv: kv[1], reverse=True)
            total = sum(v for _, v in items)
            return {"enabled": True, "current": self._current, "total": int(total),
                    "apps": [{"name": n, "seconds": int(v)} for n, v in items[:8] if v >= 30]}
