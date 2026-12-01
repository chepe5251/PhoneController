"""Contadores de rendimiento de Windows (PDH) con ctypes.

Usa los nombres en ingles (PdhAddEnglishCounterW), asi funciona con Windows
en cualquier idioma.
"""
import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger(__name__)

PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_NOCAP100 = 0x00008000
PDH_MORE_DATA = 0x800007D2
PDH_CSTATUS_VALID_DATA = 0x0
PDH_CSTATUS_NEW_DATA = 0x1


class _Value(ctypes.Union):
    _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double),
                ("largeValue", ctypes.c_longlong), ("AnsiStringValue", ctypes.c_char_p),
                ("WideStringValue", ctypes.c_wchar_p)]


class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("u", _Value)]


class PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", PDH_FMT_COUNTERVALUE)]


_pdh = ctypes.WinDLL("pdh")
_pdh.PdhOpenQueryW.argtypes = (wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE))
_pdh.PdhOpenQueryW.restype = wintypes.DWORD
_pdh.PdhAddEnglishCounterW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t,
                                       ctypes.POINTER(wintypes.HANDLE))
_pdh.PdhAddEnglishCounterW.restype = wintypes.DWORD
_pdh.PdhCollectQueryData.argtypes = (wintypes.HANDLE,)
_pdh.PdhCollectQueryData.restype = wintypes.DWORD
_pdh.PdhGetFormattedCounterValue.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                             ctypes.POINTER(PDH_FMT_COUNTERVALUE))
_pdh.PdhGetFormattedCounterValue.restype = wintypes.DWORD
_pdh.PdhGetFormattedCounterArrayW.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                              ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
_pdh.PdhGetFormattedCounterArrayW.restype = wintypes.DWORD
_pdh.PdhCloseQuery.argtypes = (wintypes.HANDLE,)
_pdh.PdhCloseQuery.restype = wintypes.DWORD


class Query:
    """Una consulta PDH con varios contadores. No es segura entre hilos."""

    def __init__(self):
        self._handle = wintypes.HANDLE()
        status = _pdh.PdhOpenQueryW(None, 0, ctypes.byref(self._handle))
        if status != 0:
            raise OSError(f"PdhOpenQuery fallo: 0x{status:08X}")
        self._counters = {}

    def add(self, name, path):
        """Anade un contador. Devuelve False si no existe en este equipo."""
        counter = wintypes.HANDLE()
        status = _pdh.PdhAddEnglishCounterW(self._handle, path, 0, ctypes.byref(counter))
        if status != 0:
            log.info("contador no disponible %s (0x%08X)", path, status)
            return False
        self._counters[name] = counter
        return True

    def has(self, name):
        return name in self._counters

    def collect(self):
        return _pdh.PdhCollectQueryData(self._handle) == 0

    def value(self, name, nocap=False):
        counter = self._counters.get(name)
        if counter is None:
            return None
        fmt = PDH_FMT_DOUBLE | (PDH_FMT_NOCAP100 if nocap else 0)
        val = PDH_FMT_COUNTERVALUE()
        status = _pdh.PdhGetFormattedCounterValue(counter, fmt, None, ctypes.byref(val))
        if status != 0 or val.CStatus not in (PDH_CSTATUS_VALID_DATA, PDH_CSTATUS_NEW_DATA):
            return None
        return val.u.doubleValue

    def items(self, name, nocap=False):
        """Para contadores con comodin (*): lista de (instancia, valor).

        Los nombres pueden repetirse (por ejemplo varios procesos 'chrome')."""
        counter = self._counters.get(name)
        if counter is None:
            return []
        fmt = PDH_FMT_DOUBLE | (PDH_FMT_NOCAP100 if nocap else 0)
        for _ in range(3):  # el numero de instancias puede cambiar entre llamadas
            size = wintypes.DWORD(0)
            count = wintypes.DWORD(0)
            status = _pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), None)
            if status != PDH_MORE_DATA or size.value == 0:
                return []
            buf = ctypes.create_string_buffer(size.value)
            status = _pdh.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), buf)
            if status == PDH_MORE_DATA:
                continue
            if status != 0:
                return []
            arr = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
            out = []
            for i in range(count.value):
                item = arr[i]
                if item.FmtValue.CStatus in (PDH_CSTATUS_VALID_DATA, PDH_CSTATUS_NEW_DATA):
                    out.append((item.szName, item.FmtValue.u.doubleValue))
            return out
        return []

    def values(self, name, nocap=False):
        """Como items() pero como diccionario (para instancias de nombre unico)."""
        return dict(self.items(name, nocap))

    def close(self):
        if self._handle:
            _pdh.PdhCloseQuery(self._handle)
            self._handle = wintypes.HANDLE()
