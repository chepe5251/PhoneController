"""Volumen y silencio del altavoz y del microfono (Core Audio, IAudioEndpointVolume).

Llamadas COM directas por la tabla virtual, sin paquetes externos.
"""
import ctypes
import logging
import threading
import uuid
from contextlib import contextmanager
from ctypes import POINTER, WINFUNCTYPE, byref, c_float, c_long, c_void_p, wintypes

log = logging.getLogger(__name__)

E_RENDER, E_CAPTURE = 0, 1
E_CONSOLE = 0
CLSCTX_ALL = 0x17
COINIT_MULTITHREADED = 0x0


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def from_str(cls, text):
        u = uuid.UUID(text)
        return cls(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))


CLSID_MMDeviceEnumerator = GUID.from_str("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = GUID.from_str("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioEndpointVolume = GUID.from_str("5CDF2C82-841E-4546-9722-0CF74078229A")

_ole32 = ctypes.WinDLL("ole32")
_ole32.CoInitializeEx.argtypes = (c_void_p, wintypes.DWORD)
_ole32.CoInitializeEx.restype = c_long
_ole32.CoUninitialize.argtypes = ()
_ole32.CoUninitialize.restype = None
_ole32.CoCreateInstance.argtypes = (POINTER(GUID), c_void_p, wintypes.DWORD, POINTER(GUID), POINTER(c_void_p))
_ole32.CoCreateInstance.restype = c_long

# Indices de la tabla virtual (IUnknown ocupa 0-2)
_ENUM_GET_DEFAULT = 4
_DEVICE_ACTIVATE = 3
_VOL_SET_SCALAR = 7
_VOL_GET_SCALAR = 9
_VOL_SET_MUTE = 14
_VOL_GET_MUTE = 15


def _check(hr, what):
    if hr < 0:
        raise OSError(f"{what} fallo: HRESULT 0x{hr & 0xFFFFFFFF:08X}")
    return hr


def _call(obj, index, argtypes, *args, what="COM"):
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
    fn = WINFUNCTYPE(c_long, c_void_p, *argtypes)(vtbl[index])
    return _check(fn(obj, *args), what)


def _release(obj):
    if obj.value:
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
        WINFUNCTYPE(wintypes.ULONG, c_void_p)(vtbl[2])(obj)
        obj.value = None


@contextmanager
def _endpoint_volume(flow):
    hr = _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    must_uninit = hr in (0, 1)  # S_OK o S_FALSE; si el hilo ya tenia otro modo, se usa tal cual
    enum, device, volume = c_void_p(), c_void_p(), c_void_p()
    try:
        _check(_ole32.CoCreateInstance(byref(CLSID_MMDeviceEnumerator), None, CLSCTX_ALL,
                                       byref(IID_IMMDeviceEnumerator), byref(enum)), "CoCreateInstance")
        _call(enum, _ENUM_GET_DEFAULT, (ctypes.c_int, ctypes.c_int, POINTER(c_void_p)),
              flow, E_CONSOLE, byref(device), what="GetDefaultAudioEndpoint")
        _call(device, _DEVICE_ACTIVATE, (POINTER(GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)),
              byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None, byref(volume), what="Activate")
        yield volume
    finally:
        _release(volume)
        _release(device)
        _release(enum)
        if must_uninit:
            _ole32.CoUninitialize()


class AudioController:
    """Lectura y control del volumen. Todas las operaciones van con un candado."""

    def __init__(self):
        self._lock = threading.Lock()

    def _read(self, flow):
        with _endpoint_volume(flow) as vol:
            level = c_float()
            muted = wintypes.BOOL()
            _call(vol, _VOL_GET_SCALAR, (POINTER(c_float),), byref(level), what="GetMasterVolume")
            _call(vol, _VOL_GET_MUTE, (POINTER(wintypes.BOOL),), byref(muted), what="GetMute")
            return round(level.value * 100), bool(muted.value)

    def state(self):
        out = {"volume": None, "muted": None, "mic_muted": None}
        with self._lock:
            try:
                out["volume"], out["muted"] = self._read(E_RENDER)
            except OSError as exc:
                log.debug("sin altavoz por defecto: %s", exc)
            try:
                _, out["mic_muted"] = self._read(E_CAPTURE)
            except OSError as exc:
                log.debug("sin microfono por defecto: %s", exc)
        return out

    def set_volume(self, percent):
        percent = max(0, min(100, int(percent)))
        with self._lock, _endpoint_volume(E_RENDER) as vol:
            _call(vol, _VOL_SET_SCALAR, (c_float, c_void_p), c_float(percent / 100.0), None,
                  what="SetMasterVolume")
            if percent > 0:
                _call(vol, _VOL_SET_MUTE, (wintypes.BOOL, c_void_p), 0, None, what="SetMute")
        return percent

    def set_mute(self, muted, microphone=False):
        flow = E_CAPTURE if microphone else E_RENDER
        with self._lock, _endpoint_volume(flow) as vol:
            _call(vol, _VOL_SET_MUTE, (wintypes.BOOL, c_void_p), 1 if muted else 0, None, what="SetMute")
        return bool(muted)

    def toggle_mute(self, microphone=False):
        flow = E_CAPTURE if microphone else E_RENDER
        with self._lock:
            _, muted = self._read(flow)
        return self.set_mute(not muted, microphone)
