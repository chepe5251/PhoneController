"""Conecta y desconecta PhoneController de Claude Code (hooks en ~/.claude/settings.json).

- Nunca sobrescribe un settings.json que no se puede leer: se detiene con un error.
- Antes de escribir guarda una copia (settings.json.phonecontroller.bak).
- Solo anade o quita sus propias entradas (las que llaman a claude_hook.py).
- Es idempotente: instalar dos veces deja una sola entrada por evento.
"""
import copy
import json
import os
import shutil
import sys
from pathlib import Path

from . import paths

HOOK_SCRIPT_NAME = "claude_hook.py"
EVENTS = {
    # evento -> (modo del script, timeout en s, asincrono, matcher)
    # Misma forma minima (type, command, timeout, sin matcher) que otros hooks que ya
    # funcionan en Claude Code 2.1.x; el script de avisos responde en menos de 3 s.
    "PermissionRequest": ("permission", 330, False, None),
    "Notification": ("notify", 10, False, None),
    "Stop": ("stop", 10, False, None),
}


class SetupError(Exception):
    pass


def settings_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "settings.json"


def hook_script():
    return paths.HELPERS_DIR / HOOK_SCRIPT_NAME


def console_python():
    """python.exe (no pythonw.exe): el hook necesita salida estandar."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return exe.parent / "python.exe"
    return exe


def _is_ours(handler):
    if not isinstance(handler, dict):
        return False
    text = str(handler.get("command", "")) + " " + " ".join(str(a) for a in handler.get("args") or [])
    return HOOK_SCRIPT_NAME in text and "phonecontroller" in text.lower()


def _handler(python, script, mode, timeout, is_async):
    py, sc = str(python), str(script)
    if " " in py or " " in sc:
        # rutas con espacios: forma ejecutable (sin shell), cada argumento tal cual
        handler = {"type": "command", "command": py, "args": ["-I", sc, mode]}
    else:
        # sin espacios: orden simple con barras normales, valida en bash y en PowerShell
        handler = {"type": "command", "command": f"{py.replace(chr(92), '/')} -I {sc.replace(chr(92), '/')} {mode}"}
    handler["timeout"] = timeout
    if is_async:
        handler["async"] = True
    return handler


def _load(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SetupError(f"No se pudo leer {path} ({exc}). No se ha tocado.") from None
    if not isinstance(data, dict):
        raise SetupError(f"{path} no tiene el formato esperado. No se ha tocado.")
    return data


def _strip_ours(data):
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return data
    for event in list(hooks):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        kept = []
        for entry in entries:
            if not isinstance(entry, dict):
                kept.append(entry)
                continue
            handlers = [h for h in entry.get("hooks") or [] if not _is_ours(h)]
            if handlers:
                new = dict(entry)
                new["hooks"] = handlers
                kept.append(new)
            elif not entry.get("hooks"):
                kept.append(entry)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        data.pop("hooks", None)
    return data


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_name(path.name + ".phonecontroller.bak")
    if path.exists() and not backup.exists():
        # Se conserva la primera copia: la de antes de que PhoneController tocara el archivo
        shutil.copy2(path, backup)
    tmp = path.with_name(path.name + ".phonecontroller.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def status(path=None):
    path = path or settings_path()
    try:
        data = _load(path)
    except SetupError as exc:
        return {"installed": False, "error": str(exc), "path": str(path), "others": 0}
    hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    installed, others = {}, 0
    for event in EVENTS:
        found = False
        for entry in hooks.get(event) or []:
            for h in (entry.get("hooks") or []) if isinstance(entry, dict) else []:
                if _is_ours(h):
                    found = True
                elif event == "PermissionRequest":
                    others += 1
        installed[event] = found
    return {"installed": all(installed.values()), "events": installed, "others": others,
            "disabled": bool(data.get("disableAllHooks")), "path": str(path), "error": None}


def install(path=None, python=None, script=None):
    path = path or settings_path()
    data = _strip_ours(copy.deepcopy(_load(path)))
    python = python or console_python()
    script = script or hook_script()
    if not Path(script).exists():
        raise SetupError(f"No existe {script}")
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SetupError("La seccion 'hooks' de settings.json no tiene el formato esperado. No se ha tocado.")
    for event, (mode, timeout, is_async, matcher) in EVENTS.items():
        entry = {"hooks": [_handler(python, script, mode, timeout, is_async)]}
        if matcher is not None:
            entry = {"matcher": matcher, **entry}
        hooks.setdefault(event, []).append(entry)
    _write(path, data)
    return status(path)


def uninstall(path=None):
    path = path or settings_path()
    if not path.exists():
        return status(path)
    data = _load(path)
    before = json.dumps(data, sort_keys=True)
    data = _strip_ours(data)
    if json.dumps(data, sort_keys=True) != before:
        _write(path, data)
    return status(path)
