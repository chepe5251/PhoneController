"""Brillo de la pantalla: panel del portatil (WMI) y monitores externos (DDC/CI)."""
import ctypes
import logging
import subprocess
import threading
from ctypes import wintypes

from .media import powershell_path

log = logging.getLogger(__name__)
CREATE_NO_WINDOW = 0x08000000


class PHYSICAL_MONITOR(ctypes.Structure):
    _fields_ = [("hPhysicalMonitor", wintypes.HANDLE), ("szPhysicalMonitorDescription", ctypes.c_wchar * 128)]


_user32 = ctypes.WinDLL("user32")
try:
    _dxva2 = ctypes.WinDLL("dxva2")
except OSError:  # pragma: no cover - Windows sin dxva2
    _dxva2 = None
_MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)


def _ddc_monitors():
    """Lista de (array, n) de monitores fisicos; hay que liberarlos con _ddc_release."""
    if _dxva2 is None:
        return []
    handles = []
    _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(lambda h, dc, r, l: handles.append(h) or True), 0)
    out = []
    for h in handles:
        n = wintypes.DWORD()
        if not _dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(h, ctypes.byref(n)) or not n.value:
            continue
        arr = (PHYSICAL_MONITOR * n.value)()
        if _dxva2.GetPhysicalMonitorsFromHMONITOR(h, n.value, arr):
            out.append((arr, n.value))
    return out


def _ddc_release(monitors):
    for arr, n in monitors:
        _dxva2.DestroyPhysicalMonitors(n, arr)


def ddc_get():
    levels = []
    monitors = _ddc_monitors()
    try:
        for arr, n in monitors:
            for i in range(n):
                lo, cur, hi = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
                if _dxva2.GetMonitorBrightness(arr[i].hPhysicalMonitor, ctypes.byref(lo), ctypes.byref(cur), ctypes.byref(hi)) and hi.value > lo.value:
                    levels.append(round(100 * (cur.value - lo.value) / (hi.value - lo.value)))
    finally:
        _ddc_release(monitors)
    return levels


def ddc_set(pct):
    changed = 0
    monitors = _ddc_monitors()
    try:
        for arr, n in monitors:
            for i in range(n):
                lo, cur, hi = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
                handle = arr[i].hPhysicalMonitor
                if _dxva2.GetMonitorBrightness(handle, ctypes.byref(lo), ctypes.byref(cur), ctypes.byref(hi)) and hi.value > lo.value:
                    value = lo.value + round((hi.value - lo.value) * pct / 100)
                    if _dxva2.SetMonitorBrightness(handle, value):
                        changed += 1
    finally:
        _ddc_release(monitors)
    return changed


def _ps(script, timeout=10):
    exe = powershell_path()
    if not exe:
        return None
    proc = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                          timeout=timeout, creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
    return proc.stdout.decode("utf-8", "replace").strip() if proc.returncode == 0 else None


def wmi_get():
    out = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | "
              "Select-Object -First 1).CurrentBrightness")
    return int(out) if out and out.isdigit() else None


def wmi_set(pct):
    out = _ps("Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
              f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={int(pct)}}} | Out-Null; 'ok'")
    return out == "ok"


class Brightness:
    """Lectura bajo demanda (sin procesos permanentes) y escritura en todas las pantallas."""

    def __init__(self):
        self._lock = threading.Lock()
        self._level = None
        self._available = None

    def refresh(self):
        level = None
        try:
            level = wmi_get()
        except (OSError, subprocess.SubprocessError):
            level = None
        try:
            ddc = ddc_get()
        except OSError:
            ddc = []
        if level is None and ddc:
            level = ddc[0]
        with self._lock:
            self._level = level
            self._available = level is not None
        return level

    def set(self, pct):
        pct = max(0, min(100, int(pct)))
        with self._lock:
            ok = False
            try:
                ok = wmi_set(pct) or ok
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                ok = ddc_set(pct) > 0 or ok
            except OSError:
                pass
            if ok:
                self._level = pct
                self._available = True
        if not ok:
            raise OSError("ninguna pantalla permite cambiar el brillo")
        return pct

    def snapshot(self):
        with self._lock:
            return {"level": self._level, "available": bool(self._available)}
