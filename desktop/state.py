"""Small helpers for converting scan results into persisted file states."""

from __future__ import annotations

from typing import Any

from shared.models import FileInfo, FileVersion


def state_from_info(
    pair_id: str,
    rel_path: str,
    side: str,
    info: FileInfo,
    version: int,
    ancestor_hash: str | None = None,
    ancestor_version: int = 0,
    deleted_at: str | None = None,
) -> FileVersion:
    """Build a FileVersion row from a scanned FileInfo."""
    return FileVersion(
        pair_id=pair_id,
        rel_path=rel_path,
        side=side,
        sha256=info.sha256,
        size=info.size,
        mtime_ns=info.mtime_ns,
        version=version,
        ancestor_hash=ancestor_hash if ancestor_hash is not None else info.sha256,
        ancestor_version=ancestor_version or version,
        deleted_at=deleted_at,
    )


def baseline_pair_path(
    db: Any,
    pair_id: str,
    rel_path: str,
    laptop: FileInfo,
    other: FileInfo,
    version: int,
) -> None:
    """Mark both sides as agreeing on the same hash at ``version``."""
    db.upsert_state(
        state_from_info(pair_id, rel_path, "laptop", laptop, version, laptop.sha256, version)
    )
    db.upsert_state(
        state_from_info(pair_id, rel_path, "other", other, version, other.sha256, version)
    )
