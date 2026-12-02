"""Ejecucion de acciones pedidas desde el panel.

El movil solo envia el id de un acceso directo que ya existe en config.json, o
el nombre de una accion integrada. Nunca rutas, comandos ni argumentos.
"""
import ctypes
import json
import logging
import os
import shlex
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import catalog, keys

log = logging.getLogger(__name__)

CREATE_NEW_CONSOLE = 0x00000010  # los programas de consola (cmd, powershell...) abren su propia ventana
CREATE_NEW_PROCESS_GROUP = 0x00000200
HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
WEBHOOK_TIMEOUT = 8
USER_AGENT = "PhoneController/1.0"

# Solo http y https, sin seguir redirecciones: un webhook nunca acaba leyendo file:// ni otra URL
_WEBHOOK_OPENER = urllib.request.OpenerDirector()
for _handler in (urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(),
                 urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()):
    _WEBHOOK_OPENER.add_handler(_handler)

_user32 = ctypes.WinDLL("user32", use_last_error=True)


class ActionError(Exception):
    pass


class ActionRunner:
    MIN_INTERVAL = 0.15  # s entre acciones, para que un toque doble no dispare dos veces

    def __init__(self, config, audio):
        self.config = config
        self.audio = audio
        self._lock = threading.Lock()
        self._last = {}

    def _debounce(self, key):
        now = time.monotonic()
        with self._lock:
            if now - self._last.get(key, 0) < self.MIN_INTERVAL:
                return False
            self._last[key] = now
        return True

    # -- entrada publica ------------------------------------------------------
    def run_shortcut(self, sid):
        item = self.config.shortcut(sid)
        if not item:
            raise ActionError("ese acceso directo ya no existe")
        if not self._debounce(sid):
            return item["label"]
        kind, value = item["type"], item["value"]
        log.info("accion %s (%s)", item["label"], kind)
        if kind == "builtin":
            self.run_builtin(value, debounce=False)
        elif kind == "url":
            os.startfile(value)  # noqa: S606 - URL validada al guardar la configuracion
        elif kind == "app":
            self._launch(value, item.get("args", ""))
        elif kind == "keys":
            keys.send_combo(value)
        elif kind == "text":
            keys.type_text(value)
        elif kind == "webhook":
            post_webhook(value, item.get("args", ""))
        elif kind == "macro":
            from .config import parse_macro
            steps = parse_macro(value)
            threading.Thread(target=self._run_macro, args=(item["label"], steps), daemon=True).start()
        else:
            raise ActionError("tipo de acceso desconocido")
        return item["label"]

    def _run_macro(self, label, steps):
        try:
            for kind, arg, args in steps:
                if kind == "keys":
                    keys.send_combo(arg)
                elif kind == "text":
                    keys.type_text(arg)
                elif kind == "wait":
                    time.sleep(int(arg) / 1000)
                elif kind == "app":
                    self._launch(arg, args)
                elif kind == "url":
                    os.startfile(arg)  # noqa: S606 - validada al guardar
                elif kind == "builtin":
                    self.run_builtin(arg, debounce=False)
                time.sleep(0.05)
        except Exception:  # noqa: BLE001 - una macro rota no debe tumbar el agente
            log.exception("la macro %s fallo", label)

    def run_builtin(self, name, debounce=True):
        if name not in catalog.BUILTIN_ACTIONS:
            raise ActionError("accion desconocida")
        if debounce and not self._debounce("builtin:" + name):
            return catalog.BUILTIN_ACTIONS[name][0]
        handler = getattr(self, "_b_" + name)
        handler()
        return catalog.BUILTIN_ACTIONS[name][0]

    # -- integradas -------------------------------------------------------------
    def _b_media_play_pause(self):
        keys.send_vks([keys.NAMED["media_play_pause"]])

    def _b_media_next(self):
        keys.send_vks([keys.NAMED["media_next"]])

    def _b_media_prev(self):
        keys.send_vks([keys.NAMED["media_prev"]])

    def _b_volume_up(self):
        keys.send_vks([keys.NAMED["volume_up"]])

    def _b_volume_down(self):
        keys.send_vks([keys.NAMED["volume_down"]])

    def _b_volume_mute(self):
        self.audio.toggle_mute(microphone=False)

    def _b_mic_toggle(self):
        self.audio.toggle_mute(microphone=True)

    def _b_lock(self):
        if not _user32.LockWorkStation():
            raise ActionError("Windows no permitio bloquear la sesion")

    def _b_display_off(self):
        # PostMessage en vez de SendMessage: una ventana colgada no bloquea al agente
        _user32.PostMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)

    def _b_show_desktop(self):
        keys.send_combo("win+d")

    def _b_task_manager(self):
        keys.send_combo("ctrl+shift+esc")

    def _b_screenshot(self):
        keys.send_combo("win+shift+s")

    def _b_explorer(self):
        keys.send_combo("win+e")

    def _b_windows_settings(self):
        os.startfile("ms-settings:")  # noqa: S606

    def _b_sleep(self):
        # Pequena espera para que la respuesta llegue al movil antes de suspender
        def go():
            time.sleep(1.0)
            ctypes.WinDLL("powrprof").SetSuspendState(False, False, False)
        threading.Thread(target=go, daemon=True).start()

    def _shutdown(self, *args):
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "shutdown.exe")
        subprocess.run([exe, *args], capture_output=True, timeout=10, creationflags=0x08000000)

    def _b_restart(self):
        self._shutdown("/r", "/t", "10", "/c", "PhoneController: reinicio en 10 s (cancelalo desde el movil)")

    def _b_shutdown(self):
        self._shutdown("/s", "/t", "10", "/c", "PhoneController: apagado en 10 s (cancelalo desde el movil)")

    def _b_cancel_shutdown(self):
        self._shutdown("/a")

    # -- programas --------------------------------------------------------------
    def _launch(self, target, args=""):
        target = os.path.expandvars(target.strip().strip('"'))
        exe = None
        if os.path.isfile(target) and target.lower().endswith((".exe", ".com", ".bat", ".cmd")):
            exe = target
        elif not os.path.exists(target):
            exe = shutil.which(target)
        if exe:
            argv = [exe] + (shlex.split(args, posix=False) if args else [])
            # Sin redirigir stdin/stdout: un programa de consola usa la ventana nueva
            # (con la entrada redirigida a NUL, cmd /k se cerraria al instante)
            subprocess.Popen(argv, close_fds=True, cwd=os.path.dirname(exe) or None,
                             creationflags=CREATE_NEW_CONSOLE | CREATE_NEW_PROCESS_GROUP)
            return
        # Documentos, carpetas, accesos .lnk o apps registradas: que Windows decida
        try:
            os.startfile(target, arguments=args) if args else os.startfile(target)  # noqa: S606
        except OSError as exc:
            raise ActionError(f"no se pudo abrir '{target}': {exc.strerror or exc}") from None


def post_webhook(url, body="", timeout=WEBHOOK_TIMEOUT):
    """POST a la URL configurada. El cuerpo va como JSON si lo es y si no como texto.

    Devuelve el codigo HTTP; lanza ActionError si no responde o responde con error.
    """
    body = body or ""
    ctype = "text/plain; charset=utf-8"
    if body:
        try:
            json.loads(body)
            ctype = "application/json"
        except ValueError:
            pass
    req = urllib.request.Request(url, data=body.encode("utf-8"), method="POST",
                                 headers={"User-Agent": USER_AGENT, "Content-Type": ctype})
    try:
        with _WEBHOOK_OPENER.open(req, timeout=timeout) as resp:
            resp.read(64 * 1024)
            status = resp.status
    except urllib.error.HTTPError as exc:
        raise ActionError(f"el webhook respondio {exc.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise ActionError(f"no se pudo llamar al webhook: {reason}") from None
    if not 200 <= status < 300:
        raise ActionError(f"el webhook respondio {status}")
    return status
