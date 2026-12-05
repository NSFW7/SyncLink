"""SHA-256 hashing helpers used for content identity and transfer verification."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import BinaryIO

from shared.constants import CHUNK_SIZE, HASH_HEX_LENGTH


def sha256_file(path: str | Path, chunk_size: int = CHUNK_SIZE) -> str:
    """Return the hex SHA-256 digest of a file, streamed in chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_stream(stream: BinaryIO, chunk_size: int = CHUNK_SIZE) -> str:
    """Return the hex SHA-256 digest of a binary stream from its current position."""
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(chunk_size), b""):
        digest.update(block)
    return digest.hexdigest()


def is_valid_hash(value: str | None) -> bool:
    """Check that a value looks like a SHA-256 hex digest."""
    if not value or len(value) != HASH_HEX_LENGTH:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return True
