"""Captura de la pantalla del PC (GDI) codificada como PNG, sin dependencias."""
import ctypes
import struct
import threading
import zlib
from ctypes import wintypes

from . import remote

SRCCOPY = 0x00CC0020
HALFTONE = 4
DIB_RGB_COLORS = 0

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

_user32.GetDC.argtypes = (wintypes.HWND,)
_user32.GetDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
_gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateCompatibleBitmap.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int)
_gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
_gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SetStretchBltMode.argtypes = (wintypes.HDC, ctypes.c_int)
_gdi32.SetBrushOrgEx.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
_gdi32.StretchBlt.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD)
_gdi32.GetDIBits.argtypes = (wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                             ctypes.c_void_p, wintypes.UINT)
_gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
_gdi32.DeleteDC.argtypes = (wintypes.HDC,)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_lock = threading.Lock()


def make_dpi_aware():
    """Coordenadas reales en pantallas con escala (125 %, 150 %...)."""
    try:
        if _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except AttributeError:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        _user32.SetProcessDPIAware()


def _png(width, height, rgb_rows):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rgb_rows, 3)) + chunk(b"IEND", b"")


def capture(max_width=1280):
    """Devuelve (png, ancho, alto) del escritorio virtual reducido a `max_width`."""
    x, y, w, h = remote.virtual_screen()
    if w <= 0 or h <= 0:
        raise OSError("pantalla no disponible")
    scale = min(1.0, max_width / w)
    tw, th = max(1, int(w * scale)), max(1, int(h * scale))
    with _lock:
        screen_dc = _user32.GetDC(None)
        if not screen_dc:
            raise OSError("GetDC fallo")
        mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
        bitmap = _gdi32.CreateCompatibleBitmap(screen_dc, tw, th)
        old = _gdi32.SelectObject(mem_dc, bitmap)
        try:
            _gdi32.SetStretchBltMode(mem_dc, HALFTONE)
            _gdi32.SetBrushOrgEx(mem_dc, 0, 0, None)
            if not _gdi32.StretchBlt(mem_dc, 0, 0, tw, th, screen_dc, x, y, w, h, SRCCOPY):
                raise OSError(ctypes.get_last_error(), "StretchBlt fallo")
            info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=tw, biHeight=-th,
                                    biPlanes=1, biBitCount=32, biCompression=0)
            buf = ctypes.create_string_buffer(tw * th * 4)
            if not _gdi32.GetDIBits(mem_dc, bitmap, 0, th, buf, ctypes.byref(info), DIB_RGB_COLORS):
                raise OSError(ctypes.get_last_error(), "GetDIBits fallo")
        finally:
            _gdi32.SelectObject(mem_dc, old)
            _gdi32.DeleteObject(bitmap)
            _gdi32.DeleteDC(mem_dc)
            _user32.ReleaseDC(None, screen_dc)
    raw = buf.raw
    rgb = bytearray(tw * th * 3)
    rgb[0::3] = raw[2::4]
    rgb[1::3] = raw[1::4]
    rgb[2::3] = raw[0::4]
    stride = tw * 3
    view = memoryview(rgb)
    rows = b"".join(b"\x00" + view[i * stride:(i + 1) * stride] for i in range(th))
    return _png(tw, th, rows), tw, th
