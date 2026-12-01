"""Estado de las sesiones de Claude Code en este PC.

Lee solo el final de cada archivo de sesion (~/.claude/projects/*/*.jsonl) para
saber si la sesion esta trabajando, usando una herramienta, esperando permiso o
esperando al usuario. Nunca lee ni envia el contenido de los mensajes; solo el
titulo de la sesion, la carpeta, la rama, el modelo y el nombre de la herramienta.
"""
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

TAIL_BYTES = 256 * 1024
TITLE_SCAN_BYTES = 4 * 1024 * 1024
TOOL_GRACE = 45          # s usando una herramienta antes de sospechar que espera permiso
STALE_WORKING = 10 * 60  # s sin escribir nada a mitad de turno -> se da por inactiva
END_STOP_REASONS = {"end_turn", "stop_sequence", "max_tokens", "refusal"}
TURN_END_SUBTYPES = {"turn_duration", "stop_hook_summary"}


def projects_dir():
    override = os.environ.get("PHONECONTROLLER_CLAUDE_DIR")
    return Path(override) if override else Path.home() / ".claude" / "projects"


def _parse_ts(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _read_tail(path, size):
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        end = fh.tell()
        start = max(0, end - size)
        fh.seek(start)
        data = fh.read()
    lines = data.split(b"\n")
    if start > 0:
        lines = lines[1:]  # la primera linea esta cortada
    return lines


def _records(lines):
    """Registros JSON desde el final hacia el principio."""
    for raw in reversed(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if isinstance(rec, dict):
            yield rec


def _blocks(rec):
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return msg, []
    content = msg.get("content")
    return msg, content if isinstance(content, list) else []


def analyze(lines, now=None, mtime=None):
    """Devuelve el estado de una sesion a partir de las ultimas lineas del archivo."""
    now = now or time.time()
    info = {"title": None, "cwd": None, "branch": None, "model": None,
            "state": "idle", "tool": None, "last": mtime}
    decided = False
    for rec in _records(lines):
        kind = rec.get("type")
        if info["title"] is None:
            if kind == "custom-title" and rec.get("customTitle"):
                info["title"] = str(rec["customTitle"])[:120]
            elif kind == "ai-title" and rec.get("aiTitle"):
                info["title"] = str(rec["aiTitle"])[:120]
        if rec.get("isSidechain"):
            continue
        if info["cwd"] is None and rec.get("cwd"):
            info["cwd"] = rec.get("cwd")
        if info["branch"] is None and rec.get("gitBranch"):
            info["branch"] = rec.get("gitBranch")
        if info["model"] is None and kind == "assistant":
            msg, _ = _blocks(rec)
            model = rec.get("requestedModel") or (msg or {}).get("model")
            if isinstance(model, str) and model.startswith("claude"):
                info["model"] = model
        if decided:
            if info["title"] and info["cwd"] and info["branch"] and info["model"]:
                break
            continue
        ts = _parse_ts(rec.get("timestamp"))
        if kind == "system" and rec.get("subtype") in TURN_END_SUBTYPES:
            info["state"], info["last"] = "waiting", ts or mtime
            decided = True
        elif kind == "assistant":
            msg, blocks = _blocks(rec)
            tool = next((b.get("name") for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"), None)
            stop = (msg or {}).get("stop_reason")
            info["last"] = ts or mtime
            if tool:
                age = now - (ts or mtime or now)
                info["tool"] = tool
                info["state"] = "tool" if age < TOOL_GRACE else "blocked"
            elif stop in END_STOP_REASONS:
                info["state"] = "waiting"
            else:
                info["state"] = "working"
            decided = True
        elif kind == "user":
            info["last"] = ts or mtime
            info["state"] = "working"
            decided = True
    if info["state"] in ("working", "tool") and mtime and now - mtime > STALE_WORKING:
        info["state"] = "idle"
    return info


class ClaudeSessions:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._result = {"enabled": False, "sessions": [], "active": 0}
        self._titles = {}

    def start(self):
        threading.Thread(target=self._run, name="claude-sessions", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                result = self.scan()
            except Exception:  # noqa: BLE001
                log.exception("error leyendo sesiones de Claude Code")
                result = {"enabled": True, "sessions": [], "active": 0, "error": True}
            with self._lock:
                self._result = result
            self._stop.wait(3)

    def scan(self, now=None):
        cfg = self.config.section("claude")
        if not cfg["enabled"]:
            return {"enabled": False, "sessions": [], "active": 0}
        now = now or time.time()
        window = cfg["recent_minutes"] * 60
        root = projects_dir()
        sessions = []
        if root.is_dir():
            for path in root.glob("*/*.jsonl"):
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                if now - mtime > window:
                    continue
                try:
                    info = analyze(_read_tail(path, TAIL_BYTES), now=now, mtime=mtime)
                except OSError:
                    continue
                if info["title"]:
                    self._titles[str(path)] = info["title"]
                else:
                    info["title"] = self._find_title(path)
                cwd = info.pop("cwd")
                project = Path(cwd).name if cwd else path.parent.name
                sessions.append({
                    "id": path.stem[:8],
                    "title": info["title"] or project,
                    "project": project,
                    "branch": info["branch"],
                    "model": info["model"],
                    "state": info["state"],
                    "tool": info["tool"],
                    "age": max(0, int(now - (info["last"] or mtime))),
                })
        order = {"blocked": 0, "tool": 1, "working": 2, "waiting": 3, "idle": 4}
        sessions.sort(key=lambda s: (order.get(s["state"], 9), s["age"]))
        active = sum(1 for s in sessions if s["state"] in ("blocked", "tool", "working"))
        return {"enabled": True, "sessions": sessions[:20], "active": active,
                "attention": sum(1 for s in sessions if s["state"] in ("blocked", "waiting"))}

    def _find_title(self, path):
        key = str(path)
        if key in self._titles:
            return self._titles[key]
        title = None
        try:
            for rec in _records(_read_tail(path, TITLE_SCAN_BYTES)):
                if rec.get("type") == "custom-title" and rec.get("customTitle"):
                    title = str(rec["customTitle"])[:120]
                    break
                if rec.get("type") == "ai-title" and rec.get("aiTitle"):
                    title = str(rec["aiTitle"])[:120]
                    break
        except OSError:
            pass
        self._titles[key] = title
        return title

    def title_for(self, transcript_path):
        """Titulo de la sesion a partir de la ruta de su archivo (para avisos y permisos)."""
        if not isinstance(transcript_path, str) or not transcript_path.endswith(".jsonl"):
            return None
        path = Path(transcript_path)
        try:
            path.resolve().relative_to(projects_dir().resolve())
        except (ValueError, OSError):
            return None
        if not path.is_file():
            return None
        return self._find_title(path)

    def snapshot(self):
        with self._lock:
            return dict(self._result)
