"""Combinaciones de teclas y escritura de texto con SendInput.

`parse_combo` es una funcion pura (se puede probar sin Windows). El envio real
de teclas solo ocurre en `send_combo` y `type_text`.
"""
import ctypes
import sys
import time

MODIFIERS = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12,
    "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C, "cmd": 0x5B,
}

NAMED = {
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D, "ins": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "prtsc": 0x2C, "capslock": 0x14, "numlock": 0x90,
    "scrolllock": 0x91, "pause": 0x13, "apps": 0x5D, "menu": 0x5D,
    "plus": 0xBB, "minus": 0xBD,
    "media_play_pause": 0xB3, "play_pause": 0xB3,
    "media_next": 0xB0, "next_track": 0xB0,
    "media_prev": 0xB1, "prev_track": 0xB1,
    "media_stop": 0xB2,
    "volume_up": 0xAF, "volume_down": 0xAE, "volume_mute": 0xAD, "mute": 0xAD,
}

PUNCTUATION = {
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
    "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}

# Teclas que necesitan KEYEVENTF_EXTENDEDKEY
EXTENDED = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E,
    0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5,
    0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,
}

MAX_KEYS = 5
MAX_TEXT = 2000


def _lookup(token: str) -> int:
    if token in MODIFIERS:
        return MODIFIERS[token]
    if token in NAMED:
        return NAMED[token]
    if len(token) >= 2 and token[0] == "f" and token[1:].isdigit():
        n = int(token[1:])
        if 1 <= n <= 24:
            return 0x70 + n - 1
    if len(token) == 1:
        ch = token
        if "a" <= ch <= "z":
            return ord(ch.upper())
        if "0" <= ch <= "9":
            return ord(ch)
        if ch in PUNCTUATION:
            return PUNCTUATION[ch]
    raise ValueError(f"tecla desconocida: {token!r}")


def parse_combo(text: str) -> list:
    """'ctrl+shift+esc' -> [0x11, 0x10, 0x1B]. Lanza ValueError si no es valida."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("combinacion vacia")
    parts = [p.strip().lower() for p in text.split("+")]
    if any(not p for p in parts):
        raise ValueError("combinacion mal formada (usa 'plus' para la tecla +)")
    if len(parts) > MAX_KEYS:
        raise ValueError(f"maximo {MAX_KEYS} teclas")
    vks = [_lookup(p) for p in parts]
    if len(set(vks)) != len(vks):
        raise ValueError("tecla repetida")
    return vks


# --- SendInput ---------------------------------------------------------------

if sys.platform == "win32":
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t
    INPUT_KEYBOARD = 1
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                    ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    _user32.SendInput.restype = wintypes.UINT

    def _key(vk=0, scan=0, flags=0):
        item = INPUT(type=INPUT_KEYBOARD)
        item.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        return item

    def _send(items):
        if not items:
            return
        arr = (INPUT * len(items))(*items)
        sent = _user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))
        if sent != len(items):
            raise OSError(ctypes.get_last_error(), "SendInput fallo (una app con permisos de administrador puede bloquearlo)")

    def send_vks(vks):
        down, up = [], []
        for vk in vks:
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0
            down.append(_key(vk=vk, flags=ext))
            up.insert(0, _key(vk=vk, flags=ext | KEYEVENTF_KEYUP))
        _send(down + up)

    def send_combo(text: str):
        send_vks(parse_combo(text))

    def type_text(text: str):
        if len(text) > MAX_TEXT:
            raise ValueError(f"texto demasiado largo (maximo {MAX_TEXT})")
        batch = []
        for ch in text.replace("\r\n", "\n"):
            if ch == "\n":
                batch += [_key(vk=0x0D), _key(vk=0x0D, flags=KEYEVENTF_KEYUP)]
                continue
            units = ch.encode("utf-16-le")
            for i in range(0, len(units), 2):
                code = int.from_bytes(units[i:i + 2], "little")
                batch += [_key(scan=code, flags=KEYEVENTF_UNICODE),
                          _key(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
            if len(batch) >= 200:
                _send(batch)
                batch = []
                time.sleep(0.01)
        _send(batch)
else:  # pragma: no cover - solo para poder importar el modulo fuera de Windows
    def send_vks(vks):
        raise OSError("solo disponible en Windows")

    def send_combo(text: str):
        raise OSError("solo disponible en Windows")

    def type_text(text: str):
        raise OSError("solo disponible en Windows")
