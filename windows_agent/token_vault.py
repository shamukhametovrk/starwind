"""Per-user token persistence using Windows DPAPI."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class TokenVault:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def save(self, token: str | None) -> None:
        if token is None:
            self.path.unlink(missing_ok=True)
            return
        raw = token.encode("utf-8")
        if sys.platform == "win32":
            source, source_buf = self._blob(raw)
            protected = _Blob()
            if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(source), "Gaze session token", None,
                                                         None, None, 0x1, ctypes.byref(protected)):
                raise OSError("Windows could not protect the session token")
            try:
                self.path.write_bytes(ctypes.string_at(protected.pbData, protected.cbData))
            finally:
                ctypes.windll.kernel32.LocalFree(protected.pbData)
        else:
            # Test/development fallback only; production Windows always uses DPAPI.
            self.path.write_bytes(raw)

    def load(self) -> str | None:
        try:
            value = self.path.read_bytes()
        except OSError:
            return None
        if sys.platform != "win32":
            return value.decode("utf-8")
        source, source_buf = self._blob(value)
        plain = _Blob()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0,
                                                       ctypes.byref(plain)):
            self.path.unlink(missing_ok=True)
            return None
        try:
            return ctypes.string_at(plain.pbData, plain.cbData).decode("utf-8")
        finally:
            ctypes.windll.kernel32.LocalFree(plain.pbData)

    @staticmethod
    def _blob(value: bytes):
        buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
        return _Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer
