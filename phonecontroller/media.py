"""Lo que suena ahora en el PC (titulo, artista, caratula y progreso).

Lanza helpers/nowplaying.ps1 con Windows PowerShell (firmado por Microsoft) y lee
una linea JSON por segundo. Si el ayudante se cae, se reinicia con espera creciente.
"""
import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time

from . import paths

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
STALE_AFTER = 6  # segundos sin noticias del ayudante -> se considera sin datos

_KNOWN_APPS = {
    "spotify": "Spotify", "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox",
    "opera": "Opera", "brave": "Brave", "vlc": "VLC", "zunemusic": "Reproductor multimedia",
    "zunevideo": "Peliculas y TV", "wmplayer": "Windows Media Player", "itunes": "iTunes",
    "applemusic": "Apple Music", "deezer": "Deezer", "tidal": "TIDAL", "discord": "Discord",
    "foobar2000": "foobar2000", "musicbee": "MusicBee", "aimp": "AIMP",
}


def app_display_name(aumid):
    """'Spotify.exe' -> 'Spotify'; 'Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic' -> nombre conocido."""
    if not aumid:
        return ""
    text = aumid.split("!")[-1]
    text = re.sub(r"\.exe$", "", text, flags=re.I)
    text = text.split("_")[0].split(".")[-1]
    return _KNOWN_APPS.get(text.lower(), text)


def powershell_path():
    root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return candidate if os.path.exists(candidate) else shutil.which("powershell.exe")


class NowPlaying:
    def __init__(self):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc = None
        self._data = None
        self._data_at = 0.0
        self._key = None
        self._art = None  # (bytes, content_type, hash)
        self.available = powershell_path() is not None

    def start(self):
        if not self.available:
            log.warning("PowerShell no encontrado: el widget de musica queda desactivado")
            return
        threading.Thread(target=self._supervise, name="now-playing", daemon=True).start()

    def stop(self):
        self._stop.set()
        proc = self._proc
        if proc and proc.poll() is None:
            proc.kill()

    def _supervise(self):
        delay = 2
        script = str(paths.HELPERS_DIR / "nowplaying.ps1")
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self._proc = subprocess.Popen(
                    [powershell_path(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-File", script],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                for raw in self._proc.stdout:
                    if self._stop.is_set():
                        break
                    self._handle_line(raw)
            except OSError:
                log.exception("no se pudo lanzar el ayudante de musica")
            finally:
                if self._proc and self._proc.poll() is None:
                    self._proc.kill()
            if self._stop.is_set():
                break
            delay = 2 if time.monotonic() - started > 60 else min(delay * 2, 120)
            log.info("el ayudante de musica termino; se reinicia en %ss", delay)
            self._stop.wait(delay)

    def _handle_line(self, raw):
        try:
            msg = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return
        now = time.time()
        with self._lock:
            self._data_at = now
            if not msg.get("ok"):
                self._data = None
                return
            if not msg.get("title"):
                self._data = None
                self._key = None
                self._art = None
                return
            key = (msg.get("app"), msg.get("title"), msg.get("artist"), msg.get("album"))
            if key != self._key:
                self._key = key
                self._art = None
            art = msg.get("art")
            if art:
                try:
                    data = base64.b64decode(art)
                    ctype = msg.get("artType") or "image/png"
                    if not ctype.startswith("image/"):
                        ctype = "image/png"
                    self._art = (data, ctype, hashlib.sha1(data).hexdigest()[:12])
                except ValueError:
                    pass
            self._data = {
                "title": msg.get("title") or "",
                "artist": msg.get("artist") or "",
                "album": msg.get("album") or "",
                "app": app_display_name(msg.get("app")),
                "status": (msg.get("status") or "").lower(),
                "position": msg.get("position") or 0,
                "duration": msg.get("duration") or 0,
                "updated": msg.get("updated") or 0,
            }

    def snapshot(self):
        with self._lock:
            if not self._data or time.time() - self._data_at > STALE_AFTER:
                return None
            out = dict(self._data)
            out["art"] = self._art[2] if self._art else None
            return out

    def art(self):
        with self._lock:
            return self._art
