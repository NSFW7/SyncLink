"""Pure, side-effect-free synchronization decisions.

The rules here are the exact decision table previously embedded in
:meth:`desktop.sync_engine.SyncEngine._process_path`.  Keeping them in a pure
function lets the local engine execute them unchanged while the Android
planner serialises the same decisions into a preview without touching files or
the database.
"""

from __future__ import annotations

from dataclasses import dataclass

from shared.constants import DEVICE_LAPTOP, DEVICE_OTHER
from shared.models import FileInfo, FileVersion, Tombstone

DECISION_NONE = "none"
DECISION_IDENTICAL = "identical"
DECISION_BOTH_MISSING = "both_missing"
DECISION_DELETION = "deletion"
DECISION_NEW_FILE = "new_file"
DECISION_PROPAGATE = "propagate"
DECISION_CONFLICT = "conflict"


@dataclass(frozen=True)
class PathDecision:
    """One path's outcome before any database or filesystem side effect."""

    kind: str
    rel_path: str
    laptop: FileInfo | None = None
    other: FileInfo | None = None
    laptop_state: FileVersion | None = None
    other_state: FileVersion | None = None
    source_side: str = ""
    source: FileInfo | None = None
    missing_side: str = ""
    survivor: FileInfo | None = None
    ancestor: str | None = None
    tombstone_conflict: bool = False


def ancestor_hash(
    laptop_state: FileVersion | None, other_state: FileVersion | None
) -> str | None:
    """Return the agreed ancestor hash, or ``None`` when there is no baseline."""
    if laptop_state is None or other_state is None:
        return None
    if laptop_state.ancestor_hash and laptop_state.ancestor_hash == other_state.ancestor_hash:
        return laptop_state.ancestor_hash
    return None


def decide_path(
    rel_path: str,
    laptop: FileInfo | None,
    other: FileInfo | None,
    laptop_state: FileVersion | None,
    other_state: FileVersion | None,
    laptop_tombstone: Tombstone | None = None,
    other_tombstone: Tombstone | None = None,
) -> PathDecision:
    """Decide what one relative path needs, without changing anything.

    The parameters mirror the two roots of a folder pair: ``laptop`` is the
    left side, ``other`` the right side.  The Android planner maps its desktop
    folder to ``laptop`` and the phone folder to ``other``.
    """
    if laptop is None and other is None:
        if laptop_tombstone is not None or other_tombstone is not None:
            return PathDecision(DECISION_NONE, rel_path)
        if laptop_state is None and other_state is None:
            return PathDecision(DECISION_NONE, rel_path)
        laptop_deleted = bool(laptop_state and laptop_state.deleted_at)
        other_deleted = bool(other_state and other_state.deleted_at)
        if laptop_deleted and other_deleted:
            return PathDecision(DECISION_NONE, rel_path)
        return PathDecision(
            DECISION_BOTH_MISSING,
            rel_path,
            laptop_state=laptop_state,
            other_state=other_state,
        )

    if laptop is None:
        if laptop_tombstone is not None or (
            laptop_state is not None and laptop_state.deleted_at
        ):
            return PathDecision(DECISION_NONE, rel_path)
        if laptop_state is not None:
            return PathDecision(
                DECISION_DELETION,
                rel_path,
                other=other,
                laptop_state=laptop_state,
                missing_side=DEVICE_LAPTOP,
                survivor=other,
            )
        return PathDecision(
            DECISION_NEW_FILE,
            rel_path,
            other=other,
            source_side=DEVICE_OTHER,
            source=other,
        )

    if other is None:
        if other_tombstone is not None or (
            other_state is not None and other_state.deleted_at
        ):
            return PathDecision(DECISION_NONE, rel_path)
        if other_state is not None:
            return PathDecision(
                DECISION_DELETION,
                rel_path,
                laptop=laptop,
                other_state=other_state,
                missing_side=DEVICE_OTHER,
                survivor=laptop,
            )
        return PathDecision(
            DECISION_NEW_FILE,
            rel_path,
            laptop=laptop,
            source_side=DEVICE_LAPTOP,
            source=laptop,
        )

    if laptop_tombstone is not None or other_tombstone is not None:
        return PathDecision(
            DECISION_CONFLICT,
            rel_path,
            laptop=laptop,
            other=other,
            laptop_state=laptop_state,
            other_state=other_state,
            tombstone_conflict=True,
        )

    ancestor = ancestor_hash(laptop_state, other_state)
    if laptop.sha256 == other.sha256:
        return PathDecision(
            DECISION_IDENTICAL,
            rel_path,
            laptop=laptop,
            other=other,
            laptop_state=laptop_state,
            other_state=other_state,
            ancestor=ancestor,
        )

    laptop_changed = ancestor is None or laptop.sha256 != ancestor
    other_changed = ancestor is None or other.sha256 != ancestor
    if laptop_changed and not other_changed:
        return PathDecision(
            DECISION_PROPAGATE,
            rel_path,
            laptop=laptop,
            other=other,
            laptop_state=laptop_state,
            other_state=other_state,
            source_side=DEVICE_LAPTOP,
            source=laptop,
            ancestor=ancestor,
        )
    if other_changed and not laptop_changed:
        return PathDecision(
            DECISION_PROPAGATE,
            rel_path,
            laptop=laptop,
            other=other,
            laptop_state=laptop_state,
            other_state=other_state,
            source_side=DEVICE_OTHER,
            source=other,
            ancestor=ancestor,
        )
    return PathDecision(
        DECISION_CONFLICT,
        rel_path,
        laptop=laptop,
        other=other,
        laptop_state=laptop_state,
        other_state=other_state,
        ancestor=ancestor,
    )
