"""Local encrypted credential store using Windows user-scoped DPAPI.

Never persists plaintext credentials in JSON configs, SQLite, or logs.
On Windows, each value is encrypted with ``CryptProtectData`` bound to the
current Windows user account and stored as base64 ciphertext in a separate
file alongside the SQLite database (e.g. ``data/secrets.dpapi.json``).
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

DPAPI_PREFIX = "dpapi:"
_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")


def is_dpapi_ref(credential_ref: str | None) -> bool:
    return bool(credential_ref and credential_ref.strip().lower().startswith(DPAPI_PREFIX))


def parse_dpapi_key(credential_ref: str) -> str:
    raw = credential_ref.strip()[len(DPAPI_PREFIX) :].strip()
    if not _KEY_RE.fullmatch(raw):
        raise ValueError(f"Invalid DPAPI credential reference key: {raw!r}")
    return raw


def make_camera_dpapi_ref(camera_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", camera_id).strip("_") or "camera"
    return f"{DPAPI_PREFIX}camera_{safe}"


def dpapi_supported() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _CRYPTPROTECT_UI_FORBIDDEN = 0x1

    def _dpapi_protect(plaintext: bytes) -> bytes:
        buf = ctypes.create_string_buffer(plaintext, len(plaintext))
        blob_in = _DATA_BLOB(len(plaintext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DATA_BLOB()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "TrackEmCam",
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(blob_out),
        )
        if not ok:
            raise OSError("Windows DPAPI CryptProtectData failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

    def _dpapi_unprotect(ciphertext: bytes) -> bytes:
        buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
        blob_in = _DATA_BLOB(len(ciphertext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DATA_BLOB()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(blob_out),
        )
        if not ok:
            raise OSError("Windows DPAPI CryptUnprotectData failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

else:

    def _dpapi_protect(plaintext: bytes) -> bytes:
        raise RuntimeError("Windows DPAPI credential storage is only supported on Windows.")

    def _dpapi_unprotect(ciphertext: bytes) -> bytes:
        raise RuntimeError("Windows DPAPI credential storage is only supported on Windows.")


class SecretStore:
    """Thread-safe local DPAPI secret store keyed by ``dpapi:<key>`` references."""

    def __init__(
        self,
        path: Path,
        *,
        protect_fn: Callable[[bytes], bytes] | None = None,
        unprotect_fn: Callable[[bytes], bytes] | None = None,
    ) -> None:
        self.path = Path(path)
        self._protect = protect_fn or _dpapi_protect
        self._unprotect = unprotect_fn or _dpapi_unprotect
        self._lock = threading.RLock()

    def _read_map(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}

    def _write_map(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def set_secret(self, credential_ref: str, plaintext: str) -> None:
        key = parse_dpapi_key(credential_ref)
        if not plaintext:
            raise ValueError("Secret value cannot be empty")
        cipher = self._protect(plaintext.encode("utf-8"))
        b64 = base64.b64encode(cipher).decode("ascii")
        with self._lock:
            data = self._read_map()
            data[key] = b64
            self._write_map(data)

    def get_secret(self, credential_ref: str) -> str | None:
        key = parse_dpapi_key(credential_ref)
        with self._lock:
            data = self._read_map()
        b64 = data.get(key)
        if not b64:
            return None
        try:
            cipher = base64.b64decode(b64.encode("ascii"))
            return self._unprotect(cipher).decode("utf-8")
        except Exception:
            return None

    def has_secret(self, credential_ref: str) -> bool:
        try:
            return self.get_secret(credential_ref) is not None
        except ValueError:
            return False

    def delete_secret(self, credential_ref: str) -> bool:
        key = parse_dpapi_key(credential_ref)
        with self._lock:
            data = self._read_map()
            if key not in data:
                return False
            del data[key]
            self._write_map(data)
            return True
