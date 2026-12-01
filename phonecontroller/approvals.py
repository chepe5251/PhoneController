"""Aprobaciones de permisos de Claude Code desde el movil.

Flujo (hook PermissionRequest de Claude Code):
  1. helpers/claude_hook.py recibe la peticion de Claude Code y la envia al agente.
  2. El agente la publica en el estado; el panel la muestra y confirma que la ve ("ack").
  3. El usuario decide en el movil: permitir, permitir en esta sesion, denegar o
     "responder en el PC".

Todo fallo acaba en "sin decision": Claude Code muestra su aviso normal. Nunca se
permite nada por defecto. Si nadie confirma que ve la peticion en unos segundos
(panel cerrado, pantalla apagada...), se devuelve el control al PC al momento.
"""
import json
import logging
import secrets
import threading
import time
from collections import deque
from pathlib import Path

log = logging.getLogger(__name__)

ACK_TIMEOUT = 4.0      # s para que un panel visible confirme que muestra la peticion
PANEL_FRESH = 8.0      # s desde la ultima consulta del panel para considerarlo abierto
MAX_PENDING = 5
MAX_FIELD = 20000      # caracteres por campo; si se supera, no se puede aprobar desde el movil
MAX_RULES = 10


def _text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2)


def describe(tool, tool_input):
    """Titulo y campos legibles de lo que Claude quiere hacer. Devuelve (titulo, campos, truncado)."""
    inp = tool_input if isinstance(tool_input, dict) else {"entrada": tool_input}
    fields = []

    def add(label, value, kind="text"):
        text = _text(value)
        if text == "":
            return
        fields.append({"label": label, "text": text[:MAX_FIELD], "kind": kind, "cut": len(text) > MAX_FIELD})

    if tool == "Bash":
        title = "Ejecutar un comando"
        add("Comando", inp.get("command"), "code")
        add("Descripcion", inp.get("description"))
    elif tool == "PowerShell":
        title = "Ejecutar un comando de PowerShell"
        add("Comando", inp.get("command"), "code")
        add("Descripcion", inp.get("description"))
    elif tool == "Edit":
        title = "Editar un archivo"
        add("Archivo", inp.get("file_path"), "path")
        add("Quitar", inp.get("old_string"), "old")
        add("Poner", inp.get("new_string"), "new")
        if inp.get("replace_all"):
            add("Modo", "Reemplazar todas las apariciones")
    elif tool == "MultiEdit":
        title = "Editar un archivo (varios cambios)"
        add("Archivo", inp.get("file_path"), "path")
        for i, edit in enumerate((inp.get("edits") or [])[:30], 1):
            if isinstance(edit, dict):
                add(f"Cambio {i}: quitar", edit.get("old_string"), "old")
                add(f"Cambio {i}: poner", edit.get("new_string"), "new")
        if len(inp.get("edits") or []) > 30:
            fields.append({"label": "Aviso", "text": "Hay mas de 30 cambios", "kind": "text", "cut": True})
    elif tool == "Write":
        title = "Crear o sobrescribir un archivo"
        add("Archivo", inp.get("file_path"), "path")
        add("Contenido", inp.get("content"), "new")
    elif tool == "NotebookEdit":
        title = "Editar un cuaderno"
        add("Cuaderno", inp.get("notebook_path"), "path")
        add("Contenido", inp.get("new_source"), "new")
    elif tool in ("Read", "Glob", "Grep", "LS"):
        title = {"Read": "Leer un archivo", "Glob": "Buscar archivos", "Grep": "Buscar en archivos", "LS": "Listar carpeta"}[tool]
        add("Ruta", inp.get("file_path") or inp.get("path"), "path")
        add("Patron", inp.get("pattern"), "code")
    elif tool == "WebFetch":
        title = "Abrir una pagina web"
        add("URL", inp.get("url"), "path")
        add("Para", inp.get("prompt"))
    elif tool == "WebSearch":
        title = "Buscar en internet"
        add("Busqueda", inp.get("query"))
    elif isinstance(tool, str) and tool.startswith("mcp__"):
        parts = tool.split("__")
        title = f"Herramienta {parts[2] if len(parts) > 2 else tool} del conector {parts[1] if len(parts) > 1 else '?'}"
        add("Datos", inp, "code")
    else:
        title = f"Usar {tool}"
        add("Datos", inp, "code")
    truncated = any(f["cut"] for f in fields)
    return title, fields, truncated


def session_rules(suggestions):
    """Solo reglas 'addRules' de permitir, siempre con destino 'session'. Nada mas."""
    rules = []
    for s in suggestions if isinstance(suggestions, list) else []:
        if not isinstance(s, dict) or s.get("type") != "addRules" or s.get("behavior") != "allow":
            continue
        for r in s.get("rules") or []:
            if isinstance(r, dict) and isinstance(r.get("toolName"), str) and r["toolName"]:
                clean = {"toolName": r["toolName"][:200]}
                if isinstance(r.get("ruleContent"), str) and r["ruleContent"]:
                    clean["ruleContent"] = r["ruleContent"][:2000]
                if clean not in rules:
                    rules.append(clean)
    return rules[:MAX_RULES]


def rule_label(rule):
    return f"{rule['toolName']}({rule['ruleContent']})" if rule.get("ruleContent") else rule["toolName"]


class _Request:
    def __init__(self, payload, title_lookup):
        self.id = secrets.token_urlsafe(9)
        self.created = time.time()
        self.tool = str(payload.get("tool_name") or "?")[:120]
        self.title, self.fields, self.truncated = describe(self.tool, payload.get("tool_input"))
        cwd = payload.get("cwd")
        self.project = Path(cwd).name if isinstance(cwd, str) and cwd else ""
        self.cwd = cwd[:400] if isinstance(cwd, str) else ""
        mode = payload.get("permission_mode")
        self.mode = mode[:40] if isinstance(mode, str) else ""
        self.session = title_lookup(payload.get("transcript_path")) or self.project or "Claude Code"
        self.rules = session_rules(payload.get("permission_suggestions"))
        self.acked = threading.Event()
        self.done = threading.Event()
        self.result = None
        self.outcome = "sin respuesta"
        self.device = ""
        self.expires = None

    def public(self):
        return {
            "id": self.id, "tool": self.tool, "title": self.title, "fields": self.fields,
            "truncated": self.truncated, "session": self.session, "project": self.project,
            "cwd": self.cwd, "mode": self.mode,
            "rules": [rule_label(r) for r in self.rules] if not self.truncated else [],
            "created": int(self.created * 1000), "expires": int((self.expires or self.created) * 1000),
        }


class ApprovalCenter:
    def __init__(self, config, events, panel_seen, title_lookup):
        self.config = config
        self.events = events
        self.panel_seen = panel_seen
        self.title_lookup = title_lookup
        self._lock = threading.Lock()
        self._pending = {}
        self._history = deque(maxlen=20)

    def enabled(self):
        return bool(self.config.section("approvals")["enabled"])

    # -- lado del hook ----------------------------------------------------------
    def submit(self, payload):
        """Bloquea hasta que el movil decide o vence el plazo. Devuelve dict o None (sin decision)."""
        if not isinstance(payload, dict) or payload.get("hook_event_name", "PermissionRequest") != "PermissionRequest":
            return None
        if not self.enabled():
            log.info("permiso de Claude recibido (%s); aprobaciones desactivadas: se responde en el PC",
                     payload.get("tool_name"))
            return None
        if time.time() - self.panel_seen() > PANEL_FRESH:
            log.info("permiso de Claude: panel cerrado; se responde en el PC")
            return None
        timeout = self.config.section("approvals")["timeout"]
        req = _Request(payload, self.title_lookup)
        req.expires = time.time() + ACK_TIMEOUT + timeout
        with self._lock:
            if len(self._pending) >= MAX_PENDING:
                return None
            self._pending[req.id] = req
        log.info("permiso de Claude pendiente: %s (%s)", req.tool, req.session)
        try:
            if not req.acked.wait(ACK_TIMEOUT):
                req.outcome = "sin panel visible"
                log.info("ningun panel visible confirmo la peticion; se responde en el PC")
                return None
            req.expires = time.time() + timeout
            if not req.done.wait(timeout):
                req.outcome = "caducada"
                return None
            return req.result
        finally:
            with self._lock:
                self._pending.pop(req.id, None)
                self._history.appendleft({"tool": req.tool, "title": req.title, "session": req.session,
                                          "outcome": req.outcome, "device": req.device,
                                          "t": int(time.time() * 1000)})

    # -- lado del panel ---------------------------------------------------------
    def pending(self):
        with self._lock:
            return [r.public() for r in sorted(self._pending.values(), key=lambda r: r.created)
                    if not r.done.is_set()]

    def history(self):
        with self._lock:
            return list(self._history)

    def ack(self, rid):
        with self._lock:
            req = self._pending.get(rid)
        if not req:
            return False
        req.acked.set()
        return True

    def decide(self, rid, action, message="", device=""):
        if action not in ("allow", "always", "deny", "pc"):
            raise ValueError("decision no valida")
        with self._lock:
            req = self._pending.get(rid)
            if not req or req.done.is_set():
                raise ValueError("esa peticion ya no esta pendiente")
            if action in ("allow", "always") and req.truncated:
                raise ValueError("es demasiado larga para revisarla en el movil; respondela en el PC")
            if action == "always" and not req.rules:
                raise ValueError("Claude no ofrecio una regla para esta peticion")
            if action == "allow":
                req.result, req.outcome = {"decision": "allow"}, "permitida"
            elif action == "always":
                req.result = {"decision": "allow", "updatedPermissions": [
                    {"type": "addRules", "rules": req.rules, "behavior": "allow", "destination": "session"}]}
                req.outcome = "permitida en la sesion"
            elif action == "deny":
                msg = (message or "").strip()[:500] or "El usuario lo denego desde el movil."
                req.result, req.outcome = {"decision": "deny", "message": msg}, "denegada"
            else:
                req.result, req.outcome = None, "respondida en el PC"
            req.device = device
            req.acked.set()
            req.done.set()
        log.info("permiso de Claude: %s (%s) desde %s", req.outcome, req.tool, device or "?")
        return req.outcome
