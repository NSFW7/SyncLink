"""Cryptographic identity, pairing and encrypted session primitives.

Uses the ``cryptography`` library exclusively: Ed25519 for persistent device
identity, X25519 + HKDF-SHA256 for ephemeral session keys, and AES-256-GCM for
all authenticated traffic after pairing.  Pairing codes are generated with
``secrets`` and are never written to logs or the database.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from shared.constants import PAIRING_CODE_BYTES

from .keystore import KeyStore


class SecurityError(Exception):
    """Authentication, replay or decryption failure."""


_B64URL_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def b64(raw: bytes) -> str:
    """Encode bytes as canonical, unpadded Base64URL (Android wire format)."""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def unb64(value: str) -> bytes:
    """Decode padded or unpadded Base64URL, rejecting malformed input."""
    text = str(value)
    if not text:
        return b""
    stripped = text.rstrip("=")
    if (
        not stripped
        or "=" in stripped
        or len(text) - len(stripped) > 2
        or len(stripped) % 4 == 1
        or _B64URL_PATTERN.fullmatch(stripped) is None
    ):
        raise ValueError("invalid Base64URL value")
    padded = stripped + "=" * (-len(stripped) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
        raise ValueError("invalid Base64URL value") from exc


def generate_pairing_code() -> str:
    """Return a high-entropy, single-use pairing code."""
    return secrets.token_urlsafe(PAIRING_CODE_BYTES)


def pairing_mac(code: str, challenge: bytes, client_share: str = "") -> str:
    """Prove knowledge of the code and bind the ephemeral share to the proof."""
    transcript = challenge + client_share.encode("ascii")
    return b64(hmac.new(code.encode("utf-8"), transcript, hashlib.sha256).digest())


def verify_pairing_mac(
    code: str, challenge: bytes, client_share: str, presented: str
) -> bool:
    expected = pairing_mac(code, challenge, client_share)
    try:
        return hmac.compare_digest(unb64(expected), unb64(str(presented)))
    except (ValueError, TypeError):
        return False


class Identity:
    """Persistent Ed25519 identity backed by OS credential storage if available."""

    def __init__(
        self,
        key_path: str | Path,
        logger: Any | None = None,
        keystore: KeyStore | None = None,
    ) -> None:
        self.path = Path(key_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.keystore = keystore or KeyStore(self.path, logger=logger)
        raw = self.keystore.load()
        if raw is None:
            self._private = Ed25519PrivateKey.generate()
            self.keystore.store(
                self._private.private_bytes(
                    encoding=serialization.Encoding.Raw,
                    format=serialization.PrivateFormat.Raw,
                    encryption_algorithm=serialization.NoEncryption(),
                )
            )
        else:
            try:
                self._private = Ed25519PrivateKey.from_private_bytes(raw)
            except (ValueError, TypeError) as exc:
                raise SecurityError("stored device identity is invalid") from exc

    @property
    def public_key(self) -> str:
        raw = self._private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return b64(raw)

    def sign(self, data: bytes) -> str:
        return b64(self._private.sign(data))

    @staticmethod
    def verify(public_key: str, data: bytes, signature: str) -> bool:
        try:
            key = Ed25519PublicKey.from_public_bytes(unb64(public_key))
            key.verify(unb64(signature), data)
            return True
        except (InvalidSignature, ValueError, TypeError):
            return False

    @staticmethod
    def new_ephemeral() -> tuple[X25519PrivateKey, str]:
        """Create a fresh ephemeral X25519 share for one handshake."""
        ephemeral = X25519PrivateKey.generate()
        raw = ephemeral.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return ephemeral, b64(raw)

    @staticmethod
    def session_for(
        ephemeral: X25519PrivateKey, peer_share: str, local_share: str
    ) -> "SessionCipher":
        """Complete an ephemeral exchange once the peer's share is received."""
        return SessionCipher(ephemeral, unb64(peer_share), local_share)

    def create_session(self, peer_share: str) -> tuple[str, "SessionCipher"]:
        """Create an ephemeral X25519 share and the matching session cipher."""
        ephemeral, local_share = self.new_ephemeral()
        return local_share, SessionCipher(ephemeral, unb64(peer_share), local_share)


class SessionCipher:
    """Strictly ordered AES-256-GCM channel with sequence-bound nonces."""

    def __init__(self, ephemeral_private: X25519PrivateKey, peer_share: bytes, local_share: str) -> None:
        try:
            peer_public = X25519PublicKey.from_public_bytes(peer_share)
            shared = ephemeral_private.exchange(peer_public)
        except (ValueError, TypeError) as exc:
            raise SecurityError("invalid ephemeral key share") from exc
        peer_share_text = b64(peer_share)
        local_share_text = b64(unb64(local_share))
        salt = hashlib.sha256(
            "|".join(sorted((local_share_text, peer_share_text))).encode("ascii")
        ).digest()
        self.key = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            info=b"synclink-v1-session",
        ).derive(shared)
        self._aead = AESGCM(self.key)
        self._send_seq = 0
        self._recv_seq = 0

    def seal(self, obj: dict[str, Any]) -> dict[str, str]:
        nonce = self._send_seq.to_bytes(12, "big")
        aad = f"synclink:{self._send_seq}".encode("ascii")
        plaintext = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ciphertext = self._aead.encrypt(nonce, plaintext, aad)
        self._send_seq += 1
        return {"iv": b64(nonce), "ct": b64(ciphertext), "seq": self._send_seq - 1}

    def open(self, frame: dict[str, Any]) -> dict[str, Any]:
        try:
            seq = int(frame["seq"])
            if seq != self._recv_seq:
                raise SecurityError("out-of-order or replayed encrypted frame")
            nonce = unb64(str(frame["iv"]))
            ciphertext = unb64(str(frame["ct"]))
            aad = f"synclink:{seq}".encode("ascii")
            plaintext = self._aead.decrypt(nonce, ciphertext, aad)
        except (InvalidTag, KeyError, ValueError, TypeError) as exc:
            raise SecurityError("could not decrypt frame") from exc
        self._recv_seq += 1
        try:
            result = json.loads(plaintext.decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise SecurityError("invalid decrypted payload") from exc
        if not isinstance(result, dict):
            raise SecurityError("decrypted payload must be an object")
        return result
