"""Local Windows DPAPI encrypted credential storage.

Plaintext passwords are never returned to the frontend or written to disk;
they are encrypted with the current Windows user's DPAPI key (CryptProtectData).
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(plaintext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("当前系统不支持 Windows DPAPI 凭据加密")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = ctypes.wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(len(plaintext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "SUEP Online Credential",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise RuntimeError(f"DPAPI 加密失败（错误码：{ctypes.GetLastError()}）")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("当前系统不支持 Windows DPAPI 凭据解密")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(ctypes.wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = ctypes.wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = _DATA_BLOB(len(ciphertext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise RuntimeError(f"DPAPI 解密失败（错误码：{ctypes.GetLastError()}）")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


class CredentialStore:
    """Stores a single student's campus credential encrypted with Windows DPAPI."""

    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path

    def is_supported(self) -> bool:
        return sys.platform == "win32"

    def _read_raw(self) -> dict[str, Any] | None:
        if not self.file_path.is_file():
            return None
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict):
            return None
        return data

    def get_metadata(self) -> dict[str, Any]:
        supported = self.is_supported()
        raw = self._read_raw() if supported else None
        username = raw.get("username") if raw else None
        ciphertext_b64 = raw.get("password_dpapi_b64") if raw else None
        saved = bool(
            isinstance(username, str)
            and username.strip()
            and isinstance(ciphertext_b64, str)
            and ciphertext_b64.strip()
        )
        return {
            "supported": supported,
            "saved": saved,
            "username": username.strip() if saved and isinstance(username, str) else None,
            "updated_at": raw.get("updated_at") if saved and raw else None,
        }

    def save(self, username: str, password: str) -> dict[str, Any]:
        clean_user = username.strip()
        if not clean_user or not password:
            raise ValueError("学号和密码不能为空")
        if not self.is_supported():
            raise RuntimeError("当前系统不支持 Windows DPAPI 凭据加密")

        encrypted = _dpapi_protect(password.encode("utf-8"))
        payload = {
            "version": 1,
            "username": clean_user,
            "password_dpapi_b64": base64.b64encode(encrypted).decode("ascii"),
            "updated_at": datetime.now(UTC).isoformat(),
        }

        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(self.file_path)
        return self.get_metadata()

    def load_secret(self) -> tuple[str, str] | None:
        if not self.is_supported():
            return None
        raw = self._read_raw()
        if raw is None:
            return None
        username = raw.get("username")
        ciphertext_b64 = raw.get("password_dpapi_b64")
        if (
            not isinstance(username, str)
            or not username.strip()
            or not isinstance(ciphertext_b64, str)
            or not ciphertext_b64.strip()
        ):
            return None
        try:
            ciphertext = base64.b64decode(ciphertext_b64.encode("ascii"))
            password = _dpapi_unprotect(ciphertext).decode("utf-8")
        except (ValueError, RuntimeError, UnicodeDecodeError):
            return None
        return (username.strip(), password)

    def clear(self) -> bool:
        if not self.file_path.exists():
            return False
        self.file_path.unlink()
        return True
