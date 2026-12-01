"""Monitor del sistema: CPU, memoria, GPU, red, discos, bateria y procesos."""
import ctypes
import logging
import os
import re
import threading
import time
import winreg
from collections import deque
from ctypes import wintypes

from . import pdh

log = logging.getLogger(__name__)

HISTORY_LEN = 120
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.GetTickCount64.restype = ctypes.c_ulonglong

_VIRTUAL_NIC = re.compile(
    r"virtual|hyper-v|loopback|isatap|teredo|6to4|miniport|vmware|virtualbox|"
    r"tap-|wintun|wireguard|tailscale|zerotier|bluetooth|kernel debug", re.I)
_ENGTYPE = re.compile(r"engtype_([A-Za-z0-9]+)")
_PROC_SUFFIX = re.compile(r"#\d+$")


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


def memory():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not _k32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    used = m.ullTotalPhys - m.ullAvailPhys
    return {"pct": int(m.dwMemoryLoad), "used": used, "total": m.ullTotalPhys}


def battery():
    s = SYSTEM_POWER_STATUS()
    if not _k32.GetSystemPowerStatus(ctypes.byref(s)):
        return None
    if s.BatteryFlag == 128 or s.BatteryLifePercent == 255:
        return None  # sin bateria (PC de sobremesa)
    return {"pct": int(s.BatteryLifePercent), "ac": s.ACLineStatus == 1,
            "charging": bool(s.BatteryFlag & 8)}


def uptime():
    return int(_k32.GetTickCount64() // 1000)


def drives():
    out = []
    buf = ctypes.create_unicode_buffer(512)
    n = _k32.GetLogicalDriveStringsW(len(buf), buf)
    for root in buf[:n].split("\x00"):
        if not root or _k32.GetDriveTypeW(root) != 3:  # 3 = DRIVE_FIXED
            continue
        free = ctypes.c_ulonglong()
        total = ctypes.c_ulonglong()
        if not _k32.GetDiskFreeSpaceExW(root, None, ctypes.byref(total), ctypes.byref(free)):
            continue
        if not total.value:
            continue
        label = ctypes.create_unicode_buffer(261)
        _k32.GetVolumeInformationW(root, label, len(label), None, None, None, None, 0)
        used = total.value - free.value
        out.append({"name": root.rstrip("\\"), "label": label.value, "free": free.value,
                    "total": total.value, "pct": round(100 * used / total.value)})
    return out


def _reg_value(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def cpu_name():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            name = _reg_value(k, "ProcessorNameString")
            return " ".join(str(name).split()) if name else None
    except OSError:
        return None


def gpu_info():
    """Nombre y memoria dedicada de la GPU con mas memoria (la dedicada si hay dos)."""
    best = None
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            for i in range(32):
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub) as k:
                        name = _reg_value(k, "DriverDesc")
                        mem = _reg_value(k, "HardwareInformation.qwMemorySize")
                        if mem is None:
                            mem = _reg_value(k, "HardwareInformation.MemorySize")
                        if isinstance(mem, bytes):
                            mem = int.from_bytes(mem[:8], "little")
                        mem = int(mem) if isinstance(mem, int) else 0
                        if not name or "Basic" in str(name):
                            continue
                        if best is None or mem > best[1]:
                            best = (str(name), mem)
                except OSError:
                    continue
    except OSError:
        return None, None
    return (best[0], best[1] or None) if best else (None, None)


class SystemMonitor:
    def __init__(self, interval=1.0):
        self.interval = interval
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._snapshot = {}
        self._procs = []
        self._history = {k: deque(maxlen=HISTORY_LEN) for k in ("cpu", "mem", "gpu", "disk", "rx", "tx")}
        gname, vram = gpu_info()
        self.static = {
            "host": os.environ.get("COMPUTERNAME", "PC"),
            "cpu_name": cpu_name(),
            "threads": os.cpu_count() or 1,
            "gpu_name": gname,
            "vram_total": vram,
        }
        self._drives = []
        self._drives_at = 0.0

    # -- ciclo --------------------------------------------------------------
    def start(self):
        self._thread = threading.Thread(target=self._run, name="system-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _build_queries(self):
        q = pdh.Query()
        if not q.add("cpu", r"\Processor Information(_Total)\% Processor Utility"):
            q.add("cpu", r"\Processor(_Total)\% Processor Time")
        if not q.add("cores", r"\Processor Information(*)\% Processor Utility"):
            q.add("cores", r"\Processor(*)\% Processor Time")
        q.add("freq", r"\Processor Information(_Total)\Processor Frequency")
        q.add("perf", r"\Processor Information(_Total)\% Processor Performance")
        q.add("rx", r"\Network Interface(*)\Bytes Received/sec")
        q.add("tx", r"\Network Interface(*)\Bytes Sent/sec")
        q.add("dread", r"\PhysicalDisk(_Total)\Disk Read Bytes/sec")
        q.add("dwrite", r"\PhysicalDisk(_Total)\Disk Write Bytes/sec")
        q.add("didle", r"\PhysicalDisk(_Total)\% Idle Time")
        q.add("gpu", r"\GPU Engine(*)\Utilization Percentage")
        q.add("vram", r"\GPU Adapter Memory(*)\Dedicated Usage")
        pq = pdh.Query()
        pq.add("pcpu", r"\Process(*)\% Processor Time")
        pq.add("pmem", r"\Process(*)\Working Set - Private")
        return q, pq

    def _run(self):
        try:
            q, pq = self._build_queries()
        except OSError:
            log.exception("PDH no disponible; el monitor del sistema queda limitado")
            q = pq = None
        if q:
            q.collect()
            pq.collect()
        tick = 0
        next_at = time.monotonic() + self.interval
        while not self._stop.wait(max(0.05, next_at - time.monotonic())):
            next_at += self.interval
            if next_at < time.monotonic():
                next_at = time.monotonic() + self.interval
            try:
                self._sample(q)
                if pq and tick % 2 == 0:
                    pq.collect()
                    procs = self._processes(pq)
                    with self._lock:
                        self._procs = procs
            except Exception:  # noqa: BLE001 - el monitor nunca debe morir
                log.exception("error al muestrear el sistema")
            tick += 1

    def _sample(self, q):
        snap = {"t": time.time(), "uptime": uptime(), "battery": battery(), "mem": memory()}
        now = time.monotonic()
        if now - self._drives_at > 10:
            try:
                self._drives = drives()
            except OSError:
                log.exception("no se pudieron leer los discos")
            self._drives_at = now
        snap["drives"] = self._drives
        if q and q.collect():
            cpu = q.value("cpu")
            snap["cpu"] = round(min(100.0, cpu), 1) if cpu is not None else None
            cores = []
            for name, val in q.items("cores"):
                if "_Total" in name:
                    continue
                key = tuple(int(p) if p.isdigit() else 0 for p in name.split(","))
                cores.append((key, round(min(100.0, val))))
            snap["cores"] = [v for _, v in sorted(cores)]
            freq, perf = q.value("freq"), q.value("perf", nocap=True)
            snap["ghz"] = round(freq * perf / 100 / 1000, 2) if freq and perf else None
            snap["net"] = {
                "rx": sum(v for n, v in q.items("rx") if not _VIRTUAL_NIC.search(n)),
                "tx": sum(v for n, v in q.items("tx") if not _VIRTUAL_NIC.search(n)),
            }
            idle = q.value("didle")
            snap["disk_io"] = {
                "read": q.value("dread") or 0.0,
                "write": q.value("dwrite") or 0.0,
                "active": round(max(0.0, 100.0 - idle)) if idle is not None else None,
            }
            snap["gpu"] = self._gpu(q)
        else:
            snap.update(cpu=None, cores=[], ghz=None, net=None, disk_io=None, gpu=None)
        with self._lock:
            self._snapshot = snap
            h = self._history
            h["cpu"].append(snap["cpu"] or 0)
            h["mem"].append(snap["mem"]["pct"] if snap["mem"] else 0)
            h["gpu"].append((snap["gpu"] or {}).get("pct") or 0)
            h["disk"].append((snap["disk_io"] or {}).get("active") or 0)
            net = snap["net"] or {"rx": 0, "tx": 0}
            h["rx"].append(round(net["rx"]))
            h["tx"].append(round(net["tx"]))

    def _gpu(self, q):
        if not q.has("gpu"):
            return None
        per_type = {}
        for name, val in q.items("gpu"):
            m = _ENGTYPE.search(name)
            if m:
                per_type[m.group(1)] = per_type.get(m.group(1), 0.0) + val
        pct = round(min(100.0, max(per_type.values()))) if per_type else 0
        vram = sum(q.values("vram").values()) if q.has("vram") else None
        return {"pct": pct, "vram_used": vram, "vram_total": self.static["vram_total"]}

    def _processes(self, pq):
        threads = self.static["threads"]
        agg = {}
        for name, val in pq.items("pcpu", nocap=True):
            base = _PROC_SUFFIX.sub("", name)
            if base in ("_Total", "Idle"):
                continue
            agg.setdefault(base, [0.0, 0.0])[0] += val / threads
        for name, val in pq.items("pmem"):
            base = _PROC_SUFFIX.sub("", name)
            if base in agg:
                agg[base][1] += val
        top = sorted(agg.items(), key=lambda kv: (kv[1][0], kv[1][1]), reverse=True)[:8]
        return [{"name": n, "cpu": round(c, 1), "mem": int(m)} for n, (c, m) in top]

    # -- lectura ------------------------------------------------------------
    def snapshot(self):
        with self._lock:
            snap = dict(self._snapshot)
            snap["procs"] = list(self._procs)
            snap["history"] = {k: list(v) for k, v in self._history.items()}
        snap.update(self.static)
        return snap
