"""Hook de Claude Code para PhoneController.

Uso (lo registra PhoneController en ~/.claude/settings.json):
    python -I claude_hook.py permission   (evento PermissionRequest)
    python -I claude_hook.py notify       (evento Notification)
    python -I claude_hook.py stop         (evento Stop)

Regla de oro: ante cualquier fallo sale con codigo 0 y sin escribir nada, asi
Claude Code sigue con su flujo normal (muestra su propio aviso). Nunca permite
nada por su cuenta. Solo usa la biblioteca estandar.
"""
import json
import os
import sys
import urllib.request


def _config():
    home = os.environ.get("PHONECONTROLLER_HOME")
    base = home if home else os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "PhoneController")
    with open(os.path.join(base, "config.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _post(port, path, token, body, timeout):
    req = urllib.request.Request(f"http://127.0.0.1:{int(port)}{path}", method="POST",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "X-PC-Token": token})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - solo 127.0.0.1
        return json.loads(resp.read().decode("utf-8"))


def main(argv):
    mode = argv[1] if len(argv) > 1 else "permission"
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        if not isinstance(payload, dict):
            return 0
        cfg = _config()
        token = cfg.get("hook_token")
        port = cfg.get("port", 8790)
        if not token:
            return 0
        if mode == "permission":
            wait = int((cfg.get("approvals") or {}).get("timeout", 90)) + 15
            answer = _post(port, "/api/hook/permission", token, payload, timeout=wait)
            decision = answer.get("decision")
            if decision == "allow":
                out = {"behavior": "allow"}
                if isinstance(answer.get("updatedPermissions"), list):
                    out["updatedPermissions"] = answer["updatedPermissions"]
            elif decision == "deny":
                out = {"behavior": "deny", "message": str(answer.get("message") or "Denegado desde el movil.")}
            else:
                return 0
            sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                                                "decision": out}}))
            sys.stdout.flush()
            return 0
        # Avisos: solo metadatos, nunca el texto de los mensajes
        keep = ("hook_event_name", "session_id", "transcript_path", "cwd", "notification_type")
        body = {k: payload.get(k) for k in keep if k in payload}
        body["mode"] = mode
        _post(port, "/api/hook/event", token, body, timeout=3)
    except Exception:  # noqa: BLE001 - cualquier fallo: flujo normal de Claude Code
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
