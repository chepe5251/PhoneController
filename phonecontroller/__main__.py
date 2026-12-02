"""Linea de ordenes de PhoneController.

  run          arranca el agente (por defecto). Solo puede haber uno.
  settings     abre la configuracion en el navegador del PC (arranca el agente si hace falta)
  open-phone   abre el panel en el movil conectado
  status       muestra un resumen del estado
  stop         detiene el agente
  make-icon F  escribe el icono .ico en F
"""
import argparse
import ctypes
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from . import __version__, icons, paths, security

log = logging.getLogger("phonecontroller")

MUTEX_NAME = "Local\\PhoneController.Agent"
ERROR_ALREADY_EXISTS = 183
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000


def _ensure_streams():
    # Con pythonw.exe no hay consola: stdout/stderr son None
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def setup_logging(verbose=False):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        paths.log_dir().mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(paths.log_dir() / "agent.log", maxBytes=1_000_000,
                                                  backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    if sys.stderr and getattr(sys.stderr, "isatty", lambda: False)():
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)


def _api(port, path, token=None, body=None, timeout=3):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST" if body is not None else "GET")
    if token:
        req.add_header(security.TOKEN_HEADER, token)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, data=data, timeout=timeout) as resp:  # noqa: S310 - solo 127.0.0.1
        return json.loads(resp.read().decode("utf-8"))


def _running(port):
    try:
        return _api(port, "/api/ping", timeout=1).get("app") == "PhoneController"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def _pythonw():
    exe = sys.executable
    folder, name = os.path.split(exe)
    if name.lower() == "python.exe":
        candidate = os.path.join(folder, "pythonw.exe")
        if os.path.exists(candidate):
            return candidate
    return exe


def _spawn_agent():
    launcher = str(paths.APP_ROOT / "launcher.pyw")
    subprocess.Popen([_pythonw(), "-I", launcher, "run"], cwd=str(paths.APP_ROOT), close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW)


def _ensure_agent(port, wait=15):
    if _running(port):
        return True
    _spawn_agent()
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.4)
        if _running(port):
            return True
    return False


def _message_box(text, title="PhoneController"):
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    except (AttributeError, OSError):
        print(text)


# -- ordenes ------------------------------------------------------------------------
def cmd_run(args):
    from .agent import Agent
    from .config import Config
    from .server import PanelServer

    marker = paths.data_dir() / "detenido"
    if args.watchdog and marker.exists():
        return 0  # el usuario lo detuvo a proposito: el vigilante no lo vuelve a arrancar
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        log.debug("el agente ya esta en marcha; no se inicia otro")
        return 0
    if not args.watchdog:
        try:
            marker.unlink()  # arranque manual: se levanta la pausa del vigilante
        except OSError:
            pass
    from .screen import make_dpi_aware
    make_dpi_aware()
    config = Config()
    port = args.port or config.port
    agent = Agent(config)
    try:
        server = PanelServer(agent, port)
    except OSError as exc:
        log.error("no se pudo abrir el puerto %s: %s", port, exc)
        _message_box(f"PhoneController no pudo usar el puerto {port}.\n"
                     f"Otra aplicacion lo esta usando. Cambia \"port\" en:\n{config.path}")
        return 2
    agent.start()
    log.info("panel en http://127.0.0.1:%s (solo este equipo; el movil entra por USB)", port)
    import threading
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.5},
                              name="http", daemon=True)
    thread.start()
    try:
        while not agent.shutdown_event.wait(1.0):
            pass
    except KeyboardInterrupt:
        pass
    log.info("deteniendo el agente")
    server.shutdown()
    server.server_close()
    agent.stop()
    if mutex:
        kernel32.CloseHandle(ctypes.c_void_p(mutex))
    return 0


def _load_config():
    from .config import Config
    return Config()


def cmd_settings(args):
    config = _load_config()
    if not _ensure_agent(config.port):
        _message_box("No se pudo arrancar el agente de PhoneController.\n"
                     f"Revisa el registro en:\n{paths.log_dir() / 'agent.log'}")
        return 1
    code = _api(config.port, "/api/login-code", token=config.admin_token, body={})["code"]
    webbrowser.open(f"http://127.0.0.1:{config.port}/settings#code={code}")
    return 0


def cmd_open_phone(args):
    config = _load_config()
    if not _ensure_agent(config.port):
        print("el agente no esta en marcha")
        return 1
    try:
        result = _api(config.port, "/api/phone/open", token=config.admin_token, body={}, timeout=30)
    except urllib.error.HTTPError as exc:
        result = json.loads(exc.read().decode("utf-8") or "{}")
    print(result.get("message") or result.get("error"))
    return 0 if result.get("ok") else 1


def cmd_status(args):
    config = _load_config()
    if not _running(config.port):
        print("PhoneController no esta en marcha")
        return 1
    data = _api(config.port, "/api/settings", token=config.admin_token)
    status = data["status"]
    print(f"PhoneController {data['version']} en http://127.0.0.1:{status['port']}")
    adb = status["adb"]
    print(f"adb: {adb.get('adb') or 'no encontrado'}")
    for dev in adb.get("devices", []):
        print(f"  {dev.get('model') or dev['serial']}: {dev['state']}{' (tunel listo)' if dev.get('ready') else ''}")
    if adb.get("error"):
        print(f"  aviso: {adb['error']}")
    seen = status.get("panel_seen")
    print("panel: " + (f"visto hace {seen} s" if seen is not None else "todavia no se ha abierto"))
    return 0


def cmd_stop(args):
    config = _load_config()
    if not _running(config.port):
        print("PhoneController no estaba en marcha")
        return 0
    _api(config.port, "/api/shutdown", token=config.admin_token, body={})
    if not args.keep_watchdog:
        # Pausa el vigilante hasta el proximo arranque manual
        try:
            paths.data_dir().mkdir(parents=True, exist_ok=True)
            (paths.data_dir() / "detenido").write_text("detenido por el usuario\n", encoding="utf-8")
        except OSError:
            pass
    for _ in range(30):
        time.sleep(0.2)
        if not _running(config.port):
            print("PhoneController detenido")
            return 0
    print("el agente no se detuvo a tiempo")
    return 1


def cmd_ring(args):
    config = _load_config()
    if not _running(config.port):
        print("PhoneController no esta en marcha")
        return 1
    _api(config.port, "/api/ring", token=config.admin_token, body={})
    print("Haciendo sonar el movil")
    return 0


def cmd_claude_hooks(args):
    from . import claude_setup
    try:
        if args.action == "install":
            st = claude_setup.install()
        elif args.action == "uninstall":
            st = claude_setup.uninstall()
        else:
            st = claude_setup.status()
    except claude_setup.SetupError as exc:
        print(f"error: {exc}")
        return 1
    print(f"Claude Code ({st['path']}): {'conectado' if st['installed'] else 'no conectado'}")
    if st.get("others"):
        print(f"  aviso: hay {st['others']} hook(s) PermissionRequest de otras herramientas")
    if st.get("disabled"):
        print("  aviso: disableAllHooks esta activado en settings.json")
    return 0


def cmd_make_icon(args):
    with open(args.path, "wb") as fh:
        fh.write(icons.make_ico())
    return 0


def main(argv=None):
    _ensure_streams()
    parser = argparse.ArgumentParser(prog="phonecontroller", description="Panel de control del PC en tu movil")
    parser.add_argument("--version", action="version", version=f"PhoneController {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="registro detallado")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS, help="registro detallado")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="arranca el agente", parents=[common])
    run.add_argument("--port", type=int, default=None)
    run.add_argument("--watchdog", action="store_true", help="arranque del vigilante (respeta una parada manual)")
    sub.add_parser("settings", help="abre la configuracion", parents=[common])
    sub.add_parser("open-phone", help="abre el panel en el movil", parents=[common])
    sub.add_parser("status", help="estado del agente", parents=[common])
    stop = sub.add_parser("stop", help="detiene el agente", parents=[common])
    stop.add_argument("--keep-watchdog", action="store_true", help="no pausar el vigilante (para reinstalar)")
    icon = sub.add_parser("make-icon", help="genera el icono .ico", parents=[common])
    icon.add_argument("path")
    sub.add_parser("ring", help="hace sonar el movil", parents=[common])
    hooks = sub.add_parser("claude-hooks", help="conecta o desconecta Claude Code", parents=[common])
    hooks.add_argument("action", choices=("install", "uninstall", "status"))
    args = parser.parse_args(argv)
    if not args.command:
        args.command, args.port, args.watchdog = "run", None, False
    setup_logging(args.verbose)
    handlers = {"run": cmd_run, "settings": cmd_settings, "open-phone": cmd_open_phone,
                "status": cmd_status, "stop": cmd_stop, "make-icon": cmd_make_icon,
                "claude-hooks": cmd_claude_hooks, "ring": cmd_ring}
    try:
        return handlers[args.command](args)
    except Exception:  # noqa: BLE001
        log.exception("error en la orden %s", args.command)
        if args.command in ("settings",):
            _message_box(f"Error de PhoneController. Detalles en:\n{paths.log_dir() / 'agent.log'}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
