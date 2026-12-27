from __future__ import annotations

import os
import threading
from pathlib import Path

from .errors import AppError

NAMES = {"openai": "OPENAI_API_KEY", "fal": "FAL_KEY"}


class SecretStore:
    """Windows DPAPI per-user storage; session-only fallback on non-Windows hosts."""

    def __init__(self, root: Path):
        self.root = root / "credentials"
        self.root.mkdir(parents=True, exist_ok=True)
        self.memory: dict[str, str] = {}
        self.lock = threading.RLock()

    @staticmethod
    def _protect(data: bytes, decrypt: bool = False) -> bytes:
        import ctypes
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        source = Blob(len(data), buffer)
        target = Blob()
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        if decrypt:
            fn = crypt.CryptUnprotectData
            fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                           ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
            success = fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
        else:
            fn = crypt.CryptProtectData
            fn.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
                           ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
            success = fn(ctypes.byref(source), "Predictive Sketchbook", None, None, None, 1, ctypes.byref(target))
        if not success:
            raise AppError("Windows credential encryption failed.", "credential_store")
        try:
            return ctypes.string_at(target.pbData, target.cbData)
        finally:
            kernel.LocalFree(ctypes.cast(target.pbData, ctypes.c_void_p))

    def set(self, provider: str, key: str) -> None:
        if provider not in NAMES or not key.strip() or len(key) > 2048 or "\n" in key or "\r" in key:
            raise AppError("Invalid provider credential.")
        with self.lock:
            if os.name == "nt":
                target = self.root / f"{provider}.dpapi"
                temporary = target.with_suffix(".tmp")
                temporary.write_bytes(self._protect(key.strip().encode()))
                os.replace(temporary, target)
            else:
                self.memory[provider] = key.strip()

    def get(self, provider: str) -> str:
        if provider not in NAMES:
            raise AppError("Unknown credential provider.")
        with self.lock:
            if provider in self.memory:
                return self.memory[provider]
            target = self.root / f"{provider}.dpapi"
            if os.name == "nt" and target.is_file():
                return self._protect(target.read_bytes(), True).decode()
            value = os.environ.get(NAMES[provider], "").strip()
            if value:
                return value
        raise AppError(f"Configure the {provider} credential in Settings before generating.", "credential_missing", 409)

    def available(self, provider: str) -> bool:
        try:
            return bool(self.get(provider))
        except AppError:
            return False

    def delete(self, provider: str) -> None:
        if provider not in NAMES:
            raise AppError("Unknown credential provider.")
        with self.lock:
            self.memory.pop(provider, None)
            (self.root / f"{provider}.dpapi").unlink(missing_ok=True)
        # Environment-provided credentials remain owned by the launching process.
