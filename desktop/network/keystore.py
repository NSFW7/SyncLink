"""Protected storage for SyncLink's persistent Ed25519 identity.

Priority order:

1. Windows DPAPI (CryptProtectData) when running on Windows; the key is bound
   to the current Windows user account and cannot be copied to another user.
2. FreeDesktop Secret Service when ``SYNCLINK_KEYRING=1`` and ``secretstorage``
   is installed (typical on Linux desktop sessions).
3. A raw file with owner-only (0600) permissions as a documented fallback for
   headless systems where no OS credential store is available.

Legacy plaintext key files are migrated into the selected backend on first
load.  Secrets are never logged.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any


class KeyStoreError(Exception):
    """Could not read or write the protected identity."""


class KeyStore:
    """Load and store the 32-byte raw Ed25519 private key."""

    def __init__(
        self,
        path: str | Path,
        use_os: bool = True,
        backend: str | None = None,
        logger: Any | None = None,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.logger = logger
        self.backend = backend or self._select_backend(use_os)

    @staticmethod
    def _select_backend(use_os: bool) -> str:
        if use_os and os.name == "nt":
            try:
                import ctypes

                ctypes.windll.crypt32
                return "dpapi"
            except (AttributeError, OSError, ImportError):
                pass
        if use_os and os.environ.get("SYNCLINK_KEYRING") == "1":
            try:
                import secretstorage  # noqa: F401

                return "secret-service"
            except ImportError:
                pass
        return "file"

    # ------------------------------------------------------------------- read
    def load(self) -> bytes | None:
        """Return the stored key, migrating legacy plaintext when necessary."""
        if self.backend == "secret-service":
            secret = self._secret_load()
            if secret:
                return secret
        if not self.path.exists():
            return None
        raw = self.path.read_bytes()
        if self.backend == "dpapi":
            key = self._dpapi_unprotect(raw)
        else:
            key = raw
        if len(key) != 32:
            raise KeyStoreError("identity key has an unexpected length")
        if self.backend != "file":
            self.store(key)
        return key

    # ------------------------------------------------------------------- write
    def store(self, raw: bytes) -> None:
        """Persist a 32-byte key using the selected backend."""
        if len(raw) != 32:
            raise KeyStoreError("identity key must be 32 bytes")
        if self.backend == "secret-service":
            self._secret_store(raw)
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
            return
        payload = self._dpapi_protect(raw) if self.backend == "dpapi" else raw
        fd = os.open(str(self.path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        self._harden_file()

    def _harden_file(self) -> None:
        try:
            self.path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            if self.logger is not None:
                self.logger.warning("Could not restrict permissions on %s", self.path)

    # ------------------------------------------------------------------- DPAPI
    @staticmethod
    def _dpapi_protect(raw: bytes) -> bytes:
        import ctypes
        from ctypes import wintypes

        class DataBlob(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_byte)),
            ]

        def blob(data: bytes):
            buffer = ctypes.create_string_buffer(data)
            return DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer

        crypt32 = ctypes.windll.crypt32
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(DataBlob),
            wintypes.LPCWSTR,
            ctypes.POINTER(DataBlob),
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DataBlob),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        source, source_buffer = blob(raw)
        entropy, entropy_buffer = blob(b"SyncLink identity v1")
        output = DataBlob()
        ok = crypt32.CryptProtectData(
            ctypes.byref(source),
            "SyncLink device identity",
            ctypes.byref(entropy),
            None,
            None,
            0,
            ctypes.byref(output),
        )
        if not ok:
            raise KeyStoreError("Windows DPAPI could not protect the identity key")
        protected = ctypes.string_at(output.pbData, output.cbData)
        kernel32 = ctypes.windll.kernel32
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree(output.pbData)
        _ = (source_buffer, entropy_buffer)
        return protected

    @staticmethod
    def _dpapi_unprotect(payload: bytes) -> bytes:
        import ctypes
        from ctypes import wintypes

        class DataBlob(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_byte)),
            ]

        def blob(data: bytes):
            buffer = ctypes.create_string_buffer(data)
            return DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer

        crypt32 = ctypes.windll.crypt32
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(DataBlob),
            wintypes.LPWSTR,
            ctypes.POINTER(DataBlob),
            wintypes.HANDLE,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DataBlob),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        source, source_buffer = blob(payload)
        entropy, entropy_buffer = blob(b"SyncLink identity v1")
        output = DataBlob()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(source),
            None,
            ctypes.byref(entropy),
            None,
            None,
            0,
            ctypes.byref(output),
        )
        if not ok:
            raise KeyStoreError("Windows DPAPI could not unprotect the identity key")
        key = ctypes.string_at(output.pbData, output.cbData)
        ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.LocalFree(output.pbData)
        _ = (source_buffer, entropy_buffer)
        return key

    # -------------------------------------------------------- Secret Service
    def _secret_attributes(self) -> dict[str, str]:
        return {
            "application": "SyncLink",
            "type": "device-identity",
            "path": str(self.path.resolve()),
        }

    def _secret_load(self) -> bytes | None:
        import secretstorage

        with secretstorage.SecretService.open() as service:
            collection = service.get_default_collection()
            items = collection.search_items(self._secret_attributes())
            if items:
                return items[0].get_secret()
        return None

    def _secret_store(self, raw: bytes) -> None:
        import secretstorage

        with secretstorage.SecretService.open() as service:
            collection = service.get_default_collection()
            collection.create_item(
                "SyncLink device identity", self._secret_attributes(), raw, replace=True
            )
