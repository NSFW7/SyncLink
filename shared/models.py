"""Pure-data models shared between SyncLink clients.

These dataclasses deliberately depend only on the Python standard library so the
same definitions can be used by the desktop application, the test suite and the
future Android client.  Everything that crosses a device boundary is JSON
serialisable through ``shared.protocol``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from .constants import (
    DEVICE_LAPTOP,
    DEVICE_OTHER,
    STATUS_IDLE,
)


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with a Z suffix."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def format_timestamp(mtime_ns: int) -> str:
    """Convert a nanosecond epoch timestamp into a readable UTC string."""
    try:
        return datetime.fromtimestamp(mtime_ns / 1_000_000_000, tz=timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return "unknown"


@dataclass(frozen=True)
class FileInfo:
    """A file discovered during a local directory scan."""

    rel_path: str
    size: int
    mtime_ns: int
    sha256: str

    @property
    def modified_at(self) -> str:
        return format_timestamp(self.mtime_ns)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"modified_at": self.modified_at}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FileInfo":
        return cls(
            rel_path=str(data["rel_path"]),
            size=int(data["size"]),
            mtime_ns=int(data["mtime_ns"]),
            sha256=str(data["sha256"]),
        )


@dataclass(frozen=True)
class FileVersion:
    """Tracked state of one file on one device side.

    ``ancestor_hash`` is the last hash both sides agreed on.  It is the basis of
    conflict detection: a side only "changed" when its current hash differs from
    the common ancestor.
    """

    pair_id: str
    rel_path: str
    side: str
    sha256: str
    size: int
    mtime_ns: int
    version: int
    ancestor_hash: Optional[str] = None
    ancestor_version: int = 0
    deleted_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FileVersion":
        return cls(
            pair_id=str(data["pair_id"]),
            rel_path=str(data["rel_path"]),
            side=str(data["side"]),
            sha256=str(data["sha256"]),
            size=int(data["size"]),
            mtime_ns=int(data["mtime_ns"]),
            version=int(data["version"]),
            ancestor_hash=data.get("ancestor_hash"),
            ancestor_version=int(data.get("ancestor_version") or 0),
            deleted_at=data.get("deleted_at"),
        )


@dataclass(frozen=True)
class SideSnapshot:
    """What a conflict dialog needs to know about one side of a file."""

    device: str
    exists: bool
    sha256: Optional[str] = None
    size: Optional[int] = None
    modified_at: Optional[str] = None
    version: int = 0

    @classmethod
    def from_info(cls, device: str, info: Optional[FileInfo], version: int = 0) -> "SideSnapshot":
        if info is None:
            return cls(device=device, exists=False, version=version)
        return cls(
            device=device,
            exists=True,
            sha256=info.sha256,
            size=info.size,
            modified_at=info.modified_at,
            version=version,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SideSnapshot":
        return cls(
            device=str(data.get("device", DEVICE_LAPTOP)),
            exists=bool(data.get("exists", False)),
            sha256=data.get("sha256"),
            size=data.get("size"),
            modified_at=data.get("modified_at"),
            version=int(data.get("version") or 0),
        )


@dataclass
class Conflict:
    """An unresolved conflict.  Never auto-resolved under the default policy."""

    id: str
    pair_id: str
    rel_path: str
    kind: str
    created_at: str
    laptop: SideSnapshot
    other: SideSnapshot
    ancestor_hash: Optional[str] = None
    resolution: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)
    source_device: str = DEVICE_LAPTOP

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Conflict":
        return cls(
            id=str(data["id"]),
            pair_id=str(data["pair_id"]),
            rel_path=str(data["rel_path"]),
            kind=str(data.get("kind", "modify_modify")),
            created_at=str(data.get("created_at", "")),
            laptop=SideSnapshot.from_dict(data.get("laptop") or {"device": DEVICE_LAPTOP}),
            other=SideSnapshot.from_dict(data.get("other") or {"device": DEVICE_OTHER}),
            ancestor_hash=data.get("ancestor_hash"),
            resolution=data.get("resolution"),
            details=dict(data.get("details") or {}),
            source_device=str(data.get("source_device", DEVICE_LAPTOP)),
        )

    @property
    def is_deletion(self) -> bool:
        return self.kind.startswith("delete")


@dataclass(frozen=True)
class Tombstone:
    """Permanent record that a file was removed on one side."""

    id: str
    pair_id: str
    rel_path: str
    side: str
    sha256: Optional[str]
    size: Optional[int]
    deleted_at: str
    resolved_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Tombstone":
        return cls(
            id=str(data["id"]),
            pair_id=str(data["pair_id"]),
            rel_path=str(data["rel_path"]),
            side=str(data["side"]),
            sha256=data.get("sha256"),
            size=data.get("size"),
            deleted_at=str(data["deleted_at"]),
            resolved_at=data.get("resolved_at"),
        )


@dataclass(frozen=True)
class ChangeRecord:
    """A pending or completed detected change."""

    id: str
    pair_id: str
    rel_path: str
    change_type: str
    side: str
    sha256: Optional[str]
    created_at: str
    status: str = "pending"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class HistoryEntry:
    """One line in the activity history."""

    id: str
    pair_id: str
    rel_path: str
    event_type: str
    timestamp: str
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SyncPairInfo:
    """Runtime status of a registered folder pair for the UI."""

    id: str
    name: str
    laptop_root: str
    other_root: str
    paused: bool = False
    status: str = STATUS_IDLE
    last_sync_at: Optional[str] = None
    file_count: int = 0
    pending_count: int = 0
    conflict_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SyncReport:
    """Result of one_sync run for one folder pair."""

    pair_id: str
    pair_name: str
    started_at: str
    finished_at: str
    created: int = 0
    modified: int = 0
    transferred: int = 0
    deleted: int = 0
    conflicts: int = 0
    errors: int = 0
    skipped: int = 0
    status: str = STATUS_IDLE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Settings:
    """Persisted user preferences."""

    auto_sync: bool = False
    conflict_policy: str = "ask"
    startup_minimized: bool = False
    log_level: str = "INFO"
    poll_interval: float = 5.0
    max_folders: int = 10

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
