"""Alertas de recursos y "avisame cuando termine este proceso"."""
import ctypes
import logging
import threading
import time
from ctypes import wintypes

log = logging.getLogger(__name__)

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE = ctypes.c_void_p(-1).value
COOLDOWN = 30 * 60          # s entre dos alertas iguales
MAX_WATCHES = 10


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
_k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
_k32.Process32FirstW.argtypes = (ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W))
_k32.Process32NextW.argtypes = (ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W))
_k32.CloseHandle.argtypes = (ctypes.c_void_p,)


def process_counts():
    """{nombre_sin_exe_en_minusculas: numero de procesos}."""
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE:
        return {}
    counts = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            name = entry.szExeFile.lower()
            if name.endswith(".exe"):
                name = name[:-4]
            counts[name] = counts.get(name, 0) + 1
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return counts


def _fmt_minutes(seconds):
    m = int(seconds // 60)
    if m < 1:
        return "menos de un minuto"
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h {m % 60} min"


class AlertMonitor:
    def __init__(self, config, monitor, events):
        self.config = config
        self.monitor = monitor
        self.events = events
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._since = {}       # alerta -> instante en que empezo la condicion
        self._fired = {}       # alerta -> instante del ultimo aviso
        self._watches = {}     # nombre -> {"label", "since", "seen"}

    def start(self):
        threading.Thread(target=self._run, name="alerts", daemon=True).start()

    def stop(self):
        self._stop.set()

    # -- procesos vigilados -----------------------------------------------------
    def watch(self, name):
        key = str(name or "").strip().lower()
        if key.endswith(".exe"):
            key = key[:-4]
        if not key or len(key) > 80 or any(c in key for c in '\\/:*?"<>|'):
            raise ValueError("nombre de proceso no valido")
        counts = process_counts()
        if not counts.get(key):
            raise ValueError(f"no hay ningun proceso '{name}' en marcha")
        with self._lock:
            if key not in self._watches and len(self._watches) >= MAX_WATCHES:
                raise ValueError(f"maximo {MAX_WATCHES} procesos vigilados")
            self._watches[key] = {"label": str(name).strip()[:80], "since": time.time(), "count": counts[key]}
        return key

    def unwatch(self, name):
        with self._lock:
            return self._watches.pop(str(name or "").strip().lower(), None) is not None

    def watches(self):
        with self._lock:
            return [{"name": k, "label": v["label"], "since": int(v["since"])} for k, v in self._watches.items()]

    # -- ciclo --------------------------------------------------------------------
    def _run(self):
        while not self._stop.wait(5):
            try:
                self._check_watches()
                self._check_resources()
            except Exception:  # noqa: BLE001
                log.exception("error comprobando alertas")

    def _check_watches(self):
        with self._lock:
            if not self._watches:
                return
        counts = process_counts()
        finished = []
        with self._lock:
            for key, info in list(self._watches.items()):
                if not counts.get(key):
                    finished.append((key, info))
                    del self._watches[key]
        for key, info in finished:
            took = _fmt_minutes(time.time() - info["since"])
            self.events.emit("process", f"{info['label']} ha terminado", f"Lo vigilabas desde hace {took}.",
                             level="success", name=key)

    def _fire(self, key, title, body, level="warning"):
        now = time.time()
        last = self._fired.get(key)
        if last is not None and now - last < COOLDOWN:
            return
        self._fired[key] = now
        self.events.emit("alert", title, body, level=level, alert=key)

    def _condition(self, key, active, hold):
        """True cuando la condicion lleva `hold` segundos seguidos activa."""
        now = time.time()
        if not active:
            self._since.pop(key, None)
            return False
        start = self._since.setdefault(key, now)
        return now - start >= hold

    def _check_resources(self):
        cfg = self.config.section("alerts")
        snap = self.monitor.snapshot()
        hold = cfg["minutes"] * 60
        cpu = snap.get("cpu")
        if cfg["cpu"] and self._condition("cpu", cpu is not None and cpu >= cfg["cpu_threshold"], hold):
            self._fire("cpu", f"CPU al {round(cpu)} %", f"Lleva mas de {cfg['minutes']} min por encima del {cfg['cpu_threshold']} %.")
        mem = (snap.get("mem") or {}).get("pct")
        if cfg["ram"] and self._condition("ram", mem is not None and mem >= cfg["ram_threshold"], hold):
            self._fire("ram", f"Memoria al {mem} %", "Cierra algo si el PC va lento.")
        if cfg["disk"]:
            for drive in snap.get("drives") or []:
                free_gb = drive["free"] / 2**30
                if self._condition("disk" + drive["name"], free_gb < cfg["disk_free_gb"], 0):
                    self._fire("disk" + drive["name"], f"Poco espacio en {drive['name']}",
                               f"Quedan {free_gb:.1f} GB libres.")
        bat = snap.get("battery")
        if cfg["battery"] and bat:
            low = not bat["ac"] and bat["pct"] <= cfg["battery_pct"]
            if self._condition("battery", low, 0):
                self._fire("battery", f"Bateria del PC al {bat['pct']} %", "Conecta el cargador.", level="danger")
