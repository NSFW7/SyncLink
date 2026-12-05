"""Desktop-facing model exports.

The data structures themselves live in ``shared.models`` so the future Android
client can reuse them without importing desktop code.  This module provides the
desktop package with a single stable import point and a few convenience values.
"""

from __future__ import annotations

from shared.models import (
    ChangeRecord,
    Conflict,
    FileInfo,
    FileVersion,
    HistoryEntry,
    Settings,
    SideSnapshot,
    SyncPairInfo,
    SyncReport,
    Tombstone,
    format_timestamp,
    utc_now_iso,
)

DEFAULT_SETTINGS = Settings()

__all__ = [
    "ChangeRecord",
    "Conflict",
    "DEFAULT_SETTINGS",
    "FileInfo",
    "FileVersion",
    "HistoryEntry",
    "Settings",
    "SideSnapshot",
    "SyncPairInfo",
    "SyncReport",
    "Tombstone",
    "format_timestamp",
    "utc_now_iso",
]
