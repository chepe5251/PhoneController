"""Mando a distancia: raton (touchpad del movil) y teclas especiales con SendInput."""
import ctypes
import time
from ctypes import wintypes

from . import keys

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79

BUTTONS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

# Teclas que el teclado remoto puede pulsar (ademas de escribir texto)
REMOTE_KEYS = {
    "enter", "backspace", "tab", "esc", "space", "delete", "up", "down", "left", "right",
    "home", "end", "pageup", "pagedown", "f5", "f11", "win",
    "ctrl+c", "ctrl+v", "ctrl+x", "ctrl+z", "ctrl+y", "ctrl+a", "ctrl+s", "ctrl+f", "ctrl+t", "ctrl+w",
    "ctrl+shift+t", "alt+tab", "alt+f4", "win+d", "win+tab", "ctrl+plus", "ctrl+minus",
    "shift+f5", "b",
    "volume_up", "volume_down", "volume_mute", "media_play_pause", "media_next", "media_prev",
}

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
_user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
_user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)


def _mouse(flags, dx=0, dy=0, data=0):
    item = keys.INPUT(type=INPUT_MOUSE)
    item.u.mi = keys.MOUSEINPUT(dx=dx, dy=dy, mouseData=ctypes.c_uint32(data & 0xFFFFFFFF).value,
                                dwFlags=flags, time=0, dwExtraInfo=0)
    return item


def _clamp(value, limit):
    return max(-limit, min(limit, int(round(value))))


def virtual_screen():
    """(x, y, ancho, alto) del escritorio virtual (todos los monitores)."""
    m = _user32.GetSystemMetrics
    return m(SM_XVIRTUALSCREEN), m(SM_YVIRTUALSCREEN), m(SM_CXVIRTUALSCREEN), m(SM_CYVIRTUALSCREEN)


def cursor_relative():
    """Posicion del cursor como fraccion (0-1) del escritorio virtual."""
    pt = wintypes.POINT()
    if not _user32.GetCursorPos(ctypes.byref(pt)):
        return None
    x, y, w, h = virtual_screen()
    if not w or not h:
        return None
    return (pt.x - x) / w, (pt.y - y) / h


def move(dx, dy):
    dx, dy = _clamp(dx, 3000), _clamp(dy, 3000)
    if dx or dy:
        keys._send([_mouse(MOUSEEVENTF_MOVE, dx, dy)])


def click(button="left", double=False):
    down, up = BUTTONS[button]
    seq = [_mouse(down), _mouse(up)]
    keys._send(seq)
    if double:
        time.sleep(0.04)
        keys._send([_mouse(down), _mouse(up)])


def press(button, down):
    flags = BUTTONS[button][0 if down else 1]
    keys._send([_mouse(flags)])


def scroll(dy=0, dx=0):
    items = []
    dy, dx = _clamp(dy, 2400), _clamp(dx, 2400)
    if dy:
        items.append(_mouse(MOUSEEVENTF_WHEEL, data=dy))
    if dx:
        items.append(_mouse(MOUSEEVENTF_HWHEEL, data=dx))
    if items:
        keys._send(items)


def tap(rx, ry, button="left"):
    """Mueve el cursor a una posicion relativa (0-1) del escritorio y hace clic."""
    x, y, w, h = virtual_screen()
    px = x + int(max(0.0, min(1.0, rx)) * (w - 1))
    py = y + int(max(0.0, min(1.0, ry)) * (h - 1))
    if not _user32.SetCursorPos(px, py):
        raise OSError(ctypes.get_last_error(), "SetCursorPos fallo")
    time.sleep(0.02)
    click(button)


def key(name):
    if name not in REMOTE_KEYS:
        raise ValueError("tecla no permitida")
    keys.send_combo(name)
