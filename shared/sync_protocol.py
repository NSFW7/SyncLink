"""Wire structures for Stage 6 folder synchronization.

Only the standard library is used, matching ``shared/network_protocol.py``, so
the Android client can mirror the same JSON field names with Gson data classes.
The Android client never sees the desktop engine's SQLite state: it sends a
folder manifest and receives a paged plan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .constants import (
    MAX_SYNC_MANIFEST_ENTRIES,
    MAX_SYNC_PLAN_ITEMS,
    SIDE_ANDROID,
    SIDE_DESKTOP,
    SYNC_ACTIONS,
    SYNC_ITEM_PENDING,
    SYNC_ITEM_STATUSES,
    SYNC_PAGE_SIZE,
)
from .models import FileInfo

_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
MAX_FOLDER_ID_LENGTH = 256
MAX_FOLDER_NAME_LENGTH = 256
MAX_REASON_LENGTH = 64
MAX_DETAIL_LENGTH = 500


def is_valid_session_id(value: Any) -> bool:
    """Return True for a manifest/plan id (same alphabet as transfer ids)."""
    return isinstance(value, str) and bool(_SESSION_ID.fullmatch(value))


def _text(payload: dict[str, Any], key: str, maximum: int, required: bool = True) -> str:
    value = payload.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    if required and not value:
        raise ValueError(f"{key} is required")
    if len(value) > maximum:
        raise ValueError(f"{key} is too long")
    return value


def _integer(
    payload: dict[str, Any],
    key: str,
    minimum: int = 0,
    maximum: int | None = None,
) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{key} must be an integer")
    if value < minimum:
        raise ValueError(f"{key} is below the minimum")
    if maximum is not None and value > maximum:
        raise ValueError(f"{key} is above the maximum")
    return value


# ------------------------------------------------------------------ manifests
@dataclass(frozen=True)
class ManifestPage:
    """One validated page of an Android folder manifest."""

    manifest_id: str
    folder_id: str
    folder_name: str
    page: int
    pages: int
    final: bool
    files: list[FileInfo]


def manifest_page_payload(
    manifest_id: str,
    folder_id: str,
    folder_name: str,
    page: int,
    pages: int,
    files: list[FileInfo],
) -> dict[str, Any]:
    """Build one ``sync_manifest`` payload."""
    return {
        "manifest_id": manifest_id,
        "folder_id": folder_id,
        "folder_name": folder_name,
        "page": int(page),
        "pages": int(pages),
        "final": int(page) == int(pages) - 1,
        "files": [info.to_dict() for info in files],
    }


def parse_manifest_page(payload: dict[str, Any]) -> ManifestPage:
    """Validate one manifest page.

    Structural validation only: path safety and hash checks happen on the
    desktop server, which owns the filesystem.
    """
    if not isinstance(payload, dict):
        raise ValueError("manifest payload must be an object")
    manifest_id = _text(payload, "manifest_id", 64)
    if not is_valid_session_id(manifest_id):
        raise ValueError("invalid manifest_id")
    folder_id = _text(payload, "folder_id", MAX_FOLDER_ID_LENGTH)
    folder_name = _text(payload, "folder_name", MAX_FOLDER_NAME_LENGTH, required=False)
    pages = _integer(payload, "pages", minimum=1)
    page = _integer(payload, "page", maximum=pages - 1)
    final = payload.get("final")
    if not isinstance(final, bool):
        raise ValueError("final must be a boolean")
    if final != (page == pages - 1):
        raise ValueError("final does not match the page index")
    raw_files = payload.get("files")
    if not isinstance(raw_files, list):
        raise ValueError("files must be a list")
    if len(raw_files) > SYNC_PAGE_SIZE:
        raise ValueError("manifest page exceeds the page size")
    files: list[FileInfo] = []
    seen: set[str] = set()
    for entry in raw_files:
        if not isinstance(entry, dict):
            raise ValueError("manifest entry must be an object")
        info = FileInfo.from_dict(entry)
        if not info.rel_path:
            raise ValueError("manifest entry has no rel_path")
        if info.size < 0:
            raise ValueError("manifest entry has a negative size")
        if info.rel_path in seen:
            raise ValueError("duplicate manifest entry")
        seen.add(info.rel_path)
        files.append(info)
    return ManifestPage(
        manifest_id=manifest_id,
        folder_id=folder_id,
        folder_name=folder_name,
        page=page,
        pages=pages,
        final=final,
        files=files,
    )


# ----------------------------------------------------------------------- plan
@dataclass(frozen=True)
class SyncSideSnapshot:
    """What one device knows about a path at preview time."""

    exists: bool
    sha256: str | None = None
    size: int | None = None
    mtime_ns: int | None = None
    version: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "exists": bool(self.exists),
            "sha256": self.sha256,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "version": int(self.version),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "SyncSideSnapshot":
        if not isinstance(data, dict):
            return cls(exists=False)
        sha = data.get("sha256")
        size = data.get("size")
        mtime = data.get("mtime_ns")
        version = data.get("version")
        return cls(
            exists=bool(data.get("exists")),
            sha256=sha if isinstance(sha, str) else None,
            size=int(size) if isinstance(size, int) and not isinstance(size, bool) else None,
            mtime_ns=(
                int(mtime) if isinstance(mtime, int) and not isinstance(mtime, bool) else None
            ),
            version=(
                int(version)
                if isinstance(version, int) and not isinstance(version, bool)
                else 0
            ),
        )


@dataclass(frozen=True)
class SyncPlanItem:
    """One proposed action in a synchronization preview."""

    rel_path: str
    action: str
    reason: str
    requires_confirmation: bool = False
    ancestor_hash: str | None = None
    next_version: int = 0
    detail: str = ""
    status: str = SYNC_ITEM_PENDING
    desktop: SyncSideSnapshot = field(
        default_factory=lambda: SyncSideSnapshot(exists=False)
    )
    android: SyncSideSnapshot = field(
        default_factory=lambda: SyncSideSnapshot(exists=False)
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "rel_path": self.rel_path,
            "action": self.action,
            "reason": self.reason,
            "requires_confirmation": bool(self.requires_confirmation),
            "ancestor_hash": self.ancestor_hash,
            "next_version": int(self.next_version),
            "detail": self.detail,
            "status": self.status,
            "desktop": self.desktop.to_dict(),
            "android": self.android.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncPlanItem":
        if not isinstance(data, dict):
            raise ValueError("plan item must be an object")
        rel_path = data.get("rel_path")
        action = data.get("action")
        reason = data.get("reason")
        if not isinstance(rel_path, str) or not rel_path:
            raise ValueError("plan item has no rel_path")
        if action not in SYNC_ACTIONS:
            raise ValueError("plan item has an unknown action")
        if not isinstance(reason, str) or len(reason) > MAX_REASON_LENGTH:
            raise ValueError("plan item has an invalid reason")
        detail = data.get("detail")
        if detail is not None and not isinstance(detail, str):
            raise ValueError("plan item detail must be a string")
        ancestor = data.get("ancestor_hash")
        if ancestor is not None and not isinstance(ancestor, str):
            raise ValueError("ancestor_hash must be a string or null")
        next_version = data.get("next_version")
        status = data.get("status")
        return cls(
            rel_path=rel_path,
            action=str(action),
            reason=reason,
            requires_confirmation=bool(data.get("requires_confirmation")),
            ancestor_hash=ancestor,
            next_version=(
                int(next_version)
                if isinstance(next_version, int) and not isinstance(next_version, bool)
                else 0
            ),
            detail=(detail or "")[:MAX_DETAIL_LENGTH],
            status=str(status) if status in SYNC_ITEM_STATUSES else SYNC_ITEM_PENDING,
            desktop=SyncSideSnapshot.from_dict(data.get("desktop")),
            android=SyncSideSnapshot.from_dict(data.get("android")),
        )


@dataclass(frozen=True)
class SyncPlanSummary:
    """Counters shown in the preview header."""

    upload: int = 0
    download: int = 0
    delete_desktop: int = 0
    delete_android: int = 0
    conflict: int = 0
    baseline: int = 0
    skip: int = 0
    blocked: bool = False
    blocked_reason: str = ""

    @property
    def transfers(self) -> int:
        return self.upload + self.download

    @property
    def deletions(self) -> int:
        return self.delete_desktop + self.delete_android

    def to_dict(self) -> dict[str, Any]:
        return {
            "upload": self.upload,
            "download": self.download,
            "delete_desktop": self.delete_desktop,
            "delete_android": self.delete_android,
            "conflict": self.conflict,
            "baseline": self.baseline,
            "skip": self.skip,
            "blocked": self.blocked,
            "blocked_reason": self.blocked_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "SyncPlanSummary":
        if not isinstance(data, dict):
            return cls()

        def count(key: str) -> int:
            value = data.get(key)
            return (
                int(value)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0
                else 0
            )

        reason = data.get("blocked_reason")
        return cls(
            upload=count("upload"),
            download=count("download"),
            delete_desktop=count("delete_desktop"),
            delete_android=count("delete_android"),
            conflict=count("conflict"),
            baseline=count("baseline"),
            skip=count("skip"),
            blocked=bool(data.get("blocked")),
            blocked_reason=reason if isinstance(reason, str) else "",
        )


def plan_page_payload(
    plan_id: str,
    page: int,
    pages: int,
    items: list[SyncPlanItem],
    summary: SyncPlanSummary,
) -> dict[str, Any]:
    """Build one ``sync_plan`` payload."""
    return {
        "plan_id": plan_id,
        "page": int(page),
        "pages": int(pages),
        "final": int(page) == int(pages) - 1,
        "summary": summary.to_dict(),
        "items": [item.to_dict() for item in items],
    }


def parse_plan_page(payload: dict[str, Any]) -> tuple[int, int, bool, SyncPlanSummary, list[SyncPlanItem]]:
    """Validate one plan page and return its decoded fields."""
    if not isinstance(payload, dict):
        raise ValueError("plan payload must be an object")
    plan_id = _text(payload, "plan_id", 64)
    if not is_valid_session_id(plan_id):
        raise ValueError("invalid plan_id")
    pages = _integer(payload, "pages", minimum=1)
    page = _integer(payload, "page", maximum=pages - 1)
    final = payload.get("final")
    if not isinstance(final, bool):
        raise ValueError("final must be a boolean")
    if final != (page == pages - 1):
        raise ValueError("final does not match the page index")
    summary = SyncPlanSummary.from_dict(payload.get("summary"))
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise ValueError("items must be a list")
    if len(raw_items) > SYNC_PAGE_SIZE:
        raise ValueError("plan page exceeds the page size")
    items = [SyncPlanItem.from_dict(item) for item in raw_items]
    return page, pages, final, summary, items


def paginate(items: list[Any], page_size: int = SYNC_PAGE_SIZE) -> list[list[Any]]:
    """Split items into pages, always returning at least one (possibly empty) page."""
    size = max(1, int(page_size))
    return [items[index : index + size] for index in range(0, len(items), size)] or [[]]


__all__ = [
    "MAX_SYNC_MANIFEST_ENTRIES",
    "MAX_SYNC_PLAN_ITEMS",
    "SIDE_ANDROID",
    "SIDE_DESKTOP",
    "ManifestPage",
    "SyncPlanItem",
    "SyncPlanSummary",
    "SyncSideSnapshot",
    "is_valid_session_id",
    "manifest_page_payload",
    "paginate",
    "parse_manifest_page",
    "parse_plan_page",
    "plan_page_payload",
]
