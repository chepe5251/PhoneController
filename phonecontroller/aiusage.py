"""Uso de IA en este PC: cuota oficial de Codex, tokens de Claude Code y sesiones de Codex y WSL.

- Codex escribe en ~/.codex/sessions los limites que le devuelve el servidor (porcentaje usado de
  la ventana de 5 horas y de la semanal, con la hora de reinicio). Se muestra el ultimo dato
  conocido con su fecha; si la ventana ya se reinicio, no se inventa un 0 %.
- De Claude Code solo se cuentan los tokens registrados en las transcripciones de este PC
  (~/.claude/projects, incluidas las de subagentes). Sin las credenciales no hay porcentaje
  oficial, asi que se muestran tokens de las ultimas 5 horas y 7 dias.
- De WSL solo se listan las distribuciones que ya estan en marcha (wsl -l --running), sin
  tocar nunca una que este parada (abrir \\\\wsl$ la arrancaria).

Nunca se lee ni se envia el contenido de los mensajes.
"""
import copy
import json
import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import claude as claude_mod

log = logging.getLogger(__name__)

WEEK = 7 * 86400
FIVE_HOURS = 5 * 3600
CODEX_TAIL = 512 * 1024
CODEX_HEAD = 256 * 1024
STALE_WORKING = 10 * 60
CREATE_NO_WINDOW = 0x08000000
TOKENS_EVERY = 60
WSL_EVERY = 30


def codex_dir():
    override = os.environ.get("PHONECONTROLLER_CODEX_DIR")
    return Path(override) if override else Path.home() / ".codex" / "sessions"


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


# ------------------------------------------------------------------ Codex
def _codex_files(root):
    try:
        files = [(p.stat().st_mtime, p) for p in root.rglob("rollout-*.jsonl")]
    except OSError:
        return []
    files.sort(key=lambda x: x[0], reverse=True)
    return files


def _limits_from(rec):
    payload = rec.get("payload")
    if rec.get("type") != "event_msg" or not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    limits = payload.get("rate_limits")
    if not isinstance(limits, dict):
        return None
    windows = []
    for key in ("primary", "secondary"):
        win = limits.get(key)
        if not isinstance(win, dict) or not isinstance(win.get("used_percent"), (int, float)):
            continue
        windows.append({
            "key": key,
            "used": max(0.0, min(100.0, float(win["used_percent"]))),
            "minutes": int(_num(win.get("window_minutes"))),
            "resets_at": int(_num(win.get("resets_at"))) or None,
        })
    if not windows:
        return None
    credits = limits.get("credits") if isinstance(limits.get("credits"), dict) else {}
    return {
        "plan": str(limits.get("plan_type") or "")[:20] or None,
        "windows": windows,
        "unlimited": bool(credits.get("unlimited")),
        "reached": str(limits.get("rate_limit_reached_type") or "")[:30] or None,
    }


def codex_limits(files, now=None, scan=3):
    """Ultimos limites conocidos de Codex (el evento mas reciente entre los archivos mas nuevos)."""
    now = now or time.time()
    best, best_ts = None, None
    for _, path in files[:scan]:
        try:
            lines = claude_mod._read_tail(path, CODEX_TAIL)
        except OSError:
            continue
        for rec in claude_mod._records(lines):
            found = _limits_from(rec)
            if found is None:
                continue
            ts = claude_mod._parse_ts(rec.get("timestamp"))
            if ts is not None and (best_ts is None or ts > best_ts):
                best, best_ts = found, ts
            break
    if best is None:
        return None
    for win in best["windows"]:
        win["expired"] = bool(win["resets_at"] and win["resets_at"] <= now)
    best["as_of"] = int(best_ts) if best_ts else None
    return best


def _codex_title(path):
    """Carpeta de trabajo de la sesion (primera linea, session_meta)."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(CODEX_HEAD)
    except OSError:
        return None
    first = head.split(b"\n", 1)[0]
    try:
        rec = json.loads(first)
    except ValueError:
        return None
    payload = rec.get("payload") if isinstance(rec, dict) else None
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    return Path(cwd).name if isinstance(cwd, str) and cwd else None


def codex_state(lines, now=None, mtime=None):
    now = now or time.time()
    state, last = "idle", mtime
    for rec in claude_mod._records(lines):
        payload = rec.get("payload")
        kind = payload.get("type") if isinstance(payload, dict) else None
        if rec.get("type") != "event_msg" or kind is None:
            continue
        if kind in ("task_complete", "turn_aborted"):
            state = "waiting"
        elif kind == "task_started":
            state = "working"
        else:
            continue
        last = claude_mod._parse_ts(rec.get("timestamp")) or mtime
        break
    if state == "working" and mtime and now - mtime > STALE_WORKING:
        state = "idle"
    return state, last


def codex_sessions(files, now=None, window=1800, titles=None):
    now = now or time.time()
    titles = titles if titles is not None else {}
    out = []
    for mtime, path in files:
        if now - mtime > window:
            break
        try:
            state, last = codex_state(claude_mod._read_tail(path, 64 * 1024), now=now, mtime=mtime)
        except OSError:
            continue
        key = str(path)
        if key not in titles:
            titles[key] = _codex_title(path)
        out.append({"id": "cx" + path.stem[-8:], "title": titles[key] or "Codex", "state": state,
                    "age": max(0, int(now - (last or mtime)))})
    return out[:10]


# ------------------------------------------------------------------ Claude Code
class ClaudeTokens:
    """Cuenta los tokens de las transcripciones leyendo solo lo nuevo de cada archivo."""

    def __init__(self, root=None):
        self.root = root
        self._offsets = {}   # ruta -> bytes ya leidos (hasta el ultimo salto de linea)
        self._reqs = {}      # requestId -> (ts, modelo, entrada, salida, escritura cache, lectura cache)

    def _root(self):
        return self.root or claude_mod.projects_dir()

    def update(self, now=None):
        now = now or time.time()
        root = self._root()
        if not root.is_dir():
            return
        seen = set()
        for path in root.rglob("*.jsonl"):
            try:
                st = path.stat()
            except OSError:
                continue
            if now - st.st_mtime > WEEK:
                continue
            key = str(path)
            seen.add(key)
            offset = self._offsets.get(key, 0)
            if st.st_size < offset:      # archivo reescrito o recortado
                offset = 0
            if st.st_size == offset:
                continue
            self._offsets[key] = offset + self._read(path, offset, now)
        for key in list(self._offsets):
            if key not in seen:
                del self._offsets[key]
        cutoff = now - WEEK
        for rid in [r for r, v in self._reqs.items() if v[0] < cutoff]:
            del self._reqs[rid]

    def _read(self, path, offset, now):
        """Procesa las lineas completas desde offset; devuelve los bytes consumidos."""
        consumed = 0
        cutoff = now - WEEK
        with open(path, "rb") as fh:
            fh.seek(offset)
            pending = b""
            while True:
                chunk = fh.read(1 << 20)
                if not chunk:
                    break
                data = pending + chunk
                cut = data.rfind(b"\n")
                if cut < 0:
                    pending = data
                    continue
                for raw in data[:cut].split(b"\n"):
                    self._line(raw, cutoff)
                consumed += cut + 1
                pending = data[cut + 1:]
        return consumed

    def _line(self, raw, cutoff):
        if b'"output_tokens"' not in raw or b'"assistant"' not in raw:
            return
        try:
            rec = json.loads(raw)
        except ValueError:
            return
        if not isinstance(rec, dict) or rec.get("type") != "assistant":
            return
        msg = rec.get("message")
        if not isinstance(msg, dict):
            return
        usage = msg.get("usage")
        model = msg.get("model") or rec.get("requestedModel") or ""
        if not isinstance(usage, dict) or not isinstance(model, str) or not model.startswith("claude"):
            return
        rid = rec.get("requestId") or msg.get("id")
        ts = claude_mod._parse_ts(rec.get("timestamp"))
        if not rid or ts is None or ts < cutoff or rid in self._reqs:
            return
        # Los bloques de un mismo mensaje repiten el mismo uso: se cuenta una vez por peticion
        self._reqs[rid] = (ts, model[:40], int(_num(usage.get("input_tokens"))), int(_num(usage.get("output_tokens"))),
                           int(_num(usage.get("cache_creation_input_tokens"))), int(_num(usage.get("cache_read_input_tokens"))))

    def totals(self, now=None):
        now = now or time.time()
        windows = {"h5": now - FIVE_HOURS, "d7": now - WEEK}
        out = {k: {"requests": 0, "input": 0, "output": 0, "cache_write": 0, "cache_read": 0} for k in windows}
        models = {}
        last = None
        for ts, model, inp, outp, cw, cr in self._reqs.values():
            last = ts if last is None or ts > last else last
            for key, start in windows.items():
                if ts >= start:
                    w = out[key]
                    w["requests"] += 1
                    w["input"] += inp
                    w["output"] += outp
                    w["cache_write"] += cw
                    w["cache_read"] += cr
            models[model] = models.get(model, 0) + outp
        top = sorted(models.items(), key=lambda x: x[1], reverse=True)[:3]
        out["models"] = [{"model": m, "output": o} for m, o in top]
        out["last"] = int(last) if last else None
        return out


# ------------------------------------------------------------------ WSL
def _wsl_exe():
    found = shutil.which("wsl.exe")
    if found:
        return found
    candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe"
    return str(candidate) if candidate.is_file() else None


def parse_wsl_list(raw):
    if not raw:
        return []
    text = raw.decode("utf-16-le", errors="ignore") if b"\x00" in raw else raw.decode("utf-8", errors="ignore")
    names = []
    for line in text.replace("\ufeff", "").splitlines():
        name = line.strip().strip("\x00")
        if name and len(name) <= 64 and " " not in name and name not in names:
            names.append(name)
    return names[:8]


def wsl_running():
    exe = _wsl_exe()
    if not exe:
        return []
    try:
        res = subprocess.run([exe, "-l", "--running", "-q"], capture_output=True, timeout=10,
                             creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError):
        return []
    if res.returncode != 0:
        return []
    return parse_wsl_list(res.stdout)


# ------------------------------------------------------------------ servicio
class AIUsage:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._tokens = ClaudeTokens()
        self._titles = {}
        self._result = {"enabled": False}
        self._wsl = []
        self._next_tokens = 0
        self._next_wsl = 0
        self._limits_sig = None
        self._limits = None

    def start(self):
        threading.Thread(target=self._run, name="ai-usage", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _enabled(self):
        return bool(self.config.section("features").get("ai_usage", True))

    def _run(self):
        while not self._stop.is_set():
            try:
                result = self.scan()
            except Exception:  # noqa: BLE001
                log.exception("error leyendo el uso de IA")
                result = {"enabled": True, "error": True}
            with self._lock:
                self._result = result
            self._stop.wait(5)

    def scan(self, now=None):
        if not self._enabled():
            return {"enabled": False}
        now = now or time.time()
        files = _codex_files(codex_dir())
        window = self.config.section("claude").get("recent_minutes", 30) * 60
        if now >= self._next_tokens:
            self._next_tokens = now + TOKENS_EVERY
            started = time.perf_counter()
            self._tokens.update(now)
            took = time.perf_counter() - started
            if took > 2:
                log.info("tokens de Claude Code leidos en %.1f s", took)
        if now >= self._next_wsl:
            self._next_wsl = now + WSL_EVERY
            self._wsl = wsl_running()
        sig = tuple((m, str(p)) for m, p in files[:3])
        if sig != self._limits_sig:
            self._limits_sig = sig
            self._limits = codex_limits(files, now)
        elif self._limits:
            for win in self._limits["windows"]:
                win["expired"] = bool(win["resets_at"] and win["resets_at"] <= now)
        return {
            "enabled": True,
            "codex": {"limits": copy.deepcopy(self._limits), "sessions": codex_sessions(files, now, window, self._titles)},
            "claude": self._tokens.totals(now),
            "wsl": list(self._wsl),
        }

    def snapshot(self):
        with self._lock:
            return dict(self._result)
