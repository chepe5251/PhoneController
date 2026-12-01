"""Bandeja de archivos entre el movil y el PC, y notas rapidas.

Los archivos van a Descargas\\PhoneController. Las notas se anaden a
Documentos\\PhoneController\\notas.md. Nada sale del PC.
"""
import ctypes
import os
import re
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

MAX_UPLOAD = 1024 * 1024 * 1024  # 1 GB
CHUNK = 1024 * 1024
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _known_folder(guid, fallback):
    """Ruta real de Descargas / Documentos (pueden estar movidas, p. ej. a OneDrive)."""
    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]
    import uuid
    u = uuid.UUID(guid)
    g = GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    path = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(path)) == 0:
            result = path.value
            ctypes.windll.ole32.CoTaskMemFree(path)
            return Path(result)
    except (AttributeError, OSError):
        pass
    return Path.home() / fallback


def downloads_dir():
    override = os.environ.get("PHONECONTROLLER_HOME")
    if override:
        return Path(override) / "inbox"
    return _known_folder("374DE290-123F-4565-9164-39C4925E467B", "Downloads") / "PhoneController"


def notes_file():
    override = os.environ.get("PHONECONTROLLER_HOME")
    if override:
        return Path(override) / "notas.md"
    return _known_folder("FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Documents") / "PhoneController" / "notas.md"


def safe_name(name):
    """Nombre de archivo seguro: sin rutas, sin caracteres prohibidos ni nombres reservados."""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if not name:
        name = "archivo"
    stem, ext = os.path.splitext(name)
    if stem.lower() in _RESERVED:
        stem = "_" + stem
    return (stem[:120] + ext[:16]) or "archivo"


class Inbox:
    def __init__(self):
        self._lock = threading.Lock()

    @property
    def folder(self):
        return downloads_dir()

    def list(self, limit=40):
        folder = self.folder
        if not folder.is_dir():
            return []
        items = []
        for entry in os.scandir(folder):
            if entry.is_file() and not entry.name.endswith(".part"):
                st = entry.stat()
                items.append({"name": entry.name, "size": st.st_size, "mtime": int(st.st_mtime)})
        items.sort(key=lambda i: i["mtime"], reverse=True)
        return items[:limit]

    def resolve(self, name):
        """Ruta de un archivo de la bandeja, o None si no existe o se sale de la carpeta."""
        clean = safe_name(name)
        if clean != name:
            return None
        path = (self.folder / clean).resolve()
        try:
            path.relative_to(self.folder.resolve())
        except ValueError:
            return None
        return path if path.is_file() else None

    def save(self, name, stream, length):
        if length <= 0:
            raise ValueError("archivo vacio")
        if length > MAX_UPLOAD:
            raise ValueError("archivo demasiado grande (maximo 1 GB)")
        folder = self.folder
        folder.mkdir(parents=True, exist_ok=True)
        clean = safe_name(name)
        stem, ext = os.path.splitext(clean)
        with self._lock:
            target = folder / clean
            n = 1
            while target.exists() or target.with_name(target.name + ".part").exists():
                n += 1
                target = folder / f"{stem} ({n}){ext}"
            part = target.with_name(target.name + ".part")
            part.touch()
        remaining = length
        try:
            with open(part, "wb") as fh:
                while remaining > 0:
                    chunk = stream.read(min(CHUNK, remaining))
                    if not chunk:
                        raise ValueError("la subida se corto")
                    fh.write(chunk)
                    remaining -= len(chunk)
            os.replace(part, target)
        except BaseException:
            try:
                part.unlink()
            except OSError:
                pass
            raise
        return {"name": target.name, "size": length}

    def delete(self, name):
        path = self.resolve(name)
        if not path:
            return False
        path.unlink()
        return True


_NOTE_HEAD = re.compile(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*$")


class Notes:
    MAX_NOTE = 4000

    def __init__(self):
        self._lock = threading.Lock()

    @property
    def path(self):
        return notes_file()

    def add(self, text):
        text = (text or "").strip()
        if not text:
            raise ValueError("la nota esta vacia")
        if len(text) > self.MAX_NOTE:
            raise ValueError(f"maximo {self.MAX_NOTE} caracteres")
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.path.exists()
            with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
                if new:
                    fh.write("# Notas de PhoneController\n")
                fh.write(f"\n## {stamp}\n\n{text}\n")
        return {"time": stamp, "text": text}

    def recent(self, limit=15):
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        notes, current = [], None
        for line in lines:
            m = _NOTE_HEAD.match(line)
            if m:
                current = {"time": m.group(1), "text": []}
                notes.append(current)
            elif current is not None:
                current["text"].append(line)
        out = [{"time": n["time"], "text": "\n".join(n["text"]).strip()} for n in notes]
        return [n for n in out if n["text"]][-limit:][::-1]


def reveal(path):
    """Muestra el archivo seleccionado en el Explorador (nunca lo ejecuta)."""
    import subprocess
    subprocess.Popen(["explorer.exe", "/select,", str(path)], close_fds=True)
    time.sleep(0.05)
