"""Portapapeles de Windows (solo texto)."""
import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
MAX_CHARS = 100_000

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.OpenClipboard.argtypes = (wintypes.HWND,)
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.CloseClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.GetClipboardData.argtypes = (wintypes.UINT,)
_user32.GetClipboardData.restype = ctypes.c_void_p
_user32.SetClipboardData.argtypes = (wintypes.UINT, ctypes.c_void_p)
_user32.SetClipboardData.restype = ctypes.c_void_p
_user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
_k32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
_k32.GlobalAlloc.restype = ctypes.c_void_p
_k32.GlobalLock.argtypes = (ctypes.c_void_p,)
_k32.GlobalLock.restype = ctypes.c_void_p
_k32.GlobalUnlock.argtypes = (ctypes.c_void_p,)
_k32.GlobalFree.argtypes = (ctypes.c_void_p,)
_k32.GlobalFree.restype = ctypes.c_void_p


def _open():
    for _ in range(20):  # otra app puede tener el portapapeles abierto un instante
        if _user32.OpenClipboard(None):
            return
        time.sleep(0.03)
    raise OSError("el portapapeles esta ocupado")


def get_text():
    _open()
    try:
        if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = _k32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)[:MAX_CHARS]
        finally:
            _k32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def set_text(text):
    if not isinstance(text, str):
        raise ValueError("texto no valido")
    text = text[:MAX_CHARS]
    data = text.encode("utf-16-le") + b"\x00\x00"
    handle = _k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise OSError("sin memoria para el portapapeles")
    ptr = _k32.GlobalLock(handle)
    if not ptr:
        _k32.GlobalFree(handle)
        raise OSError("no se pudo bloquear la memoria")
    ctypes.memmove(ptr, data, len(data))
    _k32.GlobalUnlock(handle)
    try:
        _open()
    except OSError:
        _k32.GlobalFree(handle)
        raise
    try:
        _user32.EmptyClipboard()
        if not _user32.SetClipboardData(CF_UNICODETEXT, handle):
            _k32.GlobalFree(handle)
            raise OSError("SetClipboardData fallo")
    finally:
        _user32.CloseClipboard()
    return len(text)
