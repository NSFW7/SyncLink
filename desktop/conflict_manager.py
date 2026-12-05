"""Conflict creation and user-driven, non-destructive resolution.

Conflicts are never resolved on a timer.  The default policy is ``ask`` and a
conflict stays in SQLite until a user chooses an action.  Every resolution path
keeps the displaced bytes: overwritten versions are quarantined and "keep both"
produces two uniquely named files rather than deleting either original.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from shared.constants import (
    CONFLICT_DELETE,
    CONFLICT_MODIFY_MODIFY,
    DEVICE_LAPTOP,
    DEVICE_OTHER,
    EVENT_CONFLICT,
    EVENT_DELETED,
    EVENT_RESOLVED,
    FILE_SUFFIXES,
    STATUS_IDLE,
)
from shared.models import Conflict, FileInfo, SideSnapshot, Tombstone, utc_now_iso

from .file_safety import inspect_file, safe_join, safe_quarantine, validate_relative_path
from .state import baseline_pair_path, state_from_info


class ConflictResolutionError(Exception):
    """Raised when a conflict cannot be safely resolved."""


class ConflictManager:
    """Create persistent conflicts and apply the four resolution actions."""

    def __init__(
        self,
        db: Any,
        transfers: Any,
        logger: Any | None = None,
        root_provider: Any | None = None,
    ) -> None:
        self.db = db
        self.transfers = transfers
        self.logger = logger
        self._root_provider = root_provider

    def _roots(self, pair_id: str) -> tuple[Any, Any]:
        if self._root_provider is not None:
            return self._root_provider(pair_id)
        return self.db.roots_for_pair(pair_id)

    # ---------------------------------------------------------------- creation
    def _existing_conflict(self, pair_id: str, rel_path: str) -> Optional[Conflict]:
        for conflict in self.db.list_conflicts(open_only=True, pair_id=pair_id):
            if conflict.rel_path == rel_path:
                return conflict
        return None

    def create_modify_conflict(
        self,
        pair_id: str,
        rel_path: str,
        laptop: Optional[FileInfo],
        other: Optional[FileInfo],
        laptop_version: int = 0,
        other_version: int = 0,
        ancestor_hash: str | None = None,
    ) -> Conflict:
        """Record a simultaneous-modification conflict without touching files."""
        existing = self._existing_conflict(pair_id, rel_path)
        if existing is not None:
            return existing
        if laptop is None and other is None:
            raise ConflictResolutionError("nothing to conflict over")
        source = DEVICE_LAPTOP
        if laptop is not None and other is not None:
            newer = laptop.mtime_ns >= other.mtime_ns
            source = DEVICE_LAPTOP if newer else DEVICE_OTHER
        elif other is not None:
            source = DEVICE_OTHER
        conflict = Conflict(
            id=uuid.uuid4().hex,
            pair_id=pair_id,
            rel_path=rel_path,
            kind=CONFLICT_MODIFY_MODIFY,
            created_at=utc_now_iso(),
            laptop=SideSnapshot.from_info(DEVICE_LAPTOP, laptop, laptop_version),
            other=SideSnapshot.from_info(DEVICE_OTHER, other, other_version),
            ancestor_hash=ancestor_hash,
            source_device=source,
            details={"ancestor_hash": ancestor_hash},
        )
        self.db.add_conflict(conflict)
        self.db.add_pending(pair_id, rel_path, "conflict", "both", conflict.laptop.sha256)
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_CONFLICT,
            json.dumps(
                {
                    "kind": CONFLICT_MODIFY_MODIFY,
                    "laptop_hash": conflict.laptop.sha256,
                    "other_hash": conflict.other.sha256,
                },
                sort_keys=True,
            ),
        )
        if self.logger is not None:
            self.logger.warning("Conflict recorded: %s / %s", pair_id, rel_path)
        return conflict

    def create_deletion_conflict(
        self,
        pair_id: str,
        rel_path: str,
        missing_side: str,
        survivor: Optional[FileInfo],
        tombstone: Tombstone,
        survivor_version: int = 0,
    ) -> Conflict:
        """Record a deletion that must be confirmed before touching the survivor."""
        existing = self._existing_conflict(pair_id, rel_path)
        if existing is not None:
            return existing
        laptop = survivor if missing_side == DEVICE_OTHER else None
        other = survivor if missing_side == DEVICE_LAPTOP else None
        conflict = Conflict(
            id=uuid.uuid4().hex,
            pair_id=pair_id,
            rel_path=rel_path,
            kind=f"{CONFLICT_DELETE}_{missing_side}",
            created_at=utc_now_iso(),
            laptop=SideSnapshot.from_info(DEVICE_LAPTOP, laptop, survivor_version),
            other=SideSnapshot.from_info(DEVICE_OTHER, other, survivor_version),
            ancestor_hash=tombstone.sha256,
            source_device=missing_side,
            details={
                "deleted_side": missing_side,
                "deleted_at": tombstone.deleted_at,
                "deleted_hash": tombstone.sha256,
            },
        )
        self.db.add_conflict(conflict)
        self.db.add_pending(pair_id, rel_path, "delete_confirmation", missing_side, tombstone.sha256)
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_CONFLICT,
            json.dumps(
                {
                    "kind": conflict.kind,
                    "deleted_side": missing_side,
                    "survivor_hash": survivor.sha256 if survivor else None,
                },
                sort_keys=True,
            ),
        )
        if self.logger is not None:
            self.logger.warning("Deletion awaiting confirmation: %s / %s", pair_id, rel_path)
        return conflict

    # --------------------------------------------------------------- resolution
    def _fresh_infos(self, conflict: Conflict) -> tuple[FileInfo | None, FileInfo | None]:
        laptop_root, other_root = self._roots(conflict.pair_id)
        laptop = inspect_file(laptop_root, conflict.rel_path, self.logger)
        other = inspect_file(other_root, conflict.rel_path, self.logger)
        if conflict.laptop.exists and (
            laptop is None or laptop.sha256 != conflict.laptop.sha256
        ):
            if self.logger is not None:
                self.logger.warning(
                    "Laptop version of %s changed after the conflict was recorded; "
                    "resolving against the current bytes",
                    conflict.rel_path,
                )
        if conflict.other.exists and (other is None or other.sha256 != conflict.other.sha256):
            if self.logger is not None:
                self.logger.warning(
                    "Other Device version of %s changed after the conflict was recorded; "
                    "resolving against the current bytes",
                    conflict.rel_path,
                )
        return laptop, other

    def _version(self, conflict: Conflict) -> int:
        return max(
            conflict.laptop.version,
            conflict.other.version,
            1,
        ) + 1

    def _finish(
        self,
        conflict: Conflict,
        resolution: str,
        laptop: FileInfo,
        other: FileInfo,
        details: dict[str, Any],
    ) -> None:
        version = self._version(conflict)
        baseline_pair_path(
            self.db, conflict.pair_id, conflict.rel_path, laptop, other, version
        )
        self.db.resolve_pending(conflict.pair_id, conflict.rel_path)
        self.db.resolve_conflict_row(conflict.id, resolution)
        self.db.set_pair_status(conflict.pair_id, STATUS_IDLE)
        self.db.add_history(
            conflict.pair_id,
            conflict.rel_path,
            EVENT_RESOLVED,
            json.dumps({"resolution": resolution, **details}, sort_keys=True),
        )
        if self.logger is not None:
            self.logger.info("Resolved conflict %s with %s", conflict.id, resolution)

    def resolve(
        self,
        conflict_id: str,
        action: str,
        new_path: str | None = None,
        source: str = DEVICE_LAPTOP,
    ) -> Conflict:
        """Apply keep_laptop, keep_other, keep_both or rename to a conflict."""
        conflict = self.db.get_conflict(conflict_id)
        if conflict.resolution is not None:
            raise ConflictResolutionError("conflict already resolved")
        if conflict.is_deletion:
            if action in ("keep_laptop", "keep_other"):
                return self.resolve_deletion(conflict_id, confirm=True)
            if action in ("keep_both", "rename"):
                raise ConflictResolutionError("deletion conflicts only support confirm/decline")
            return conflict
        if action not in ("ask", "keep_laptop", "keep_other", "keep_both", "rename"):
            raise ConflictResolutionError(f"unknown conflict action: {action}")
        if action == "ask":
            return conflict
        laptop_root, other_root = self._roots(conflict.pair_id)
        laptop, other = self._fresh_infos(conflict)
        if action == "keep_both":
            return self._keep_both(conflict, laptop_root, other_root, laptop, other)
        if action == "rename":
            return self._rename(conflict, laptop_root, other_root, laptop, other, new_path, source)
        if action == "keep_laptop":
            if laptop is None:
                raise ConflictResolutionError("laptop version no longer exists")
            if other is not None:
                self.transfers.preserve_destination(other_root, conflict.rel_path)
            self.transfers.transfer(
                conflict.pair_id, laptop_root, conflict.rel_path, other_root, conflict.rel_path,
                laptop.sha256, DEVICE_LAPTOP, DEVICE_OTHER,
            )
            current_other = inspect_file(other_root, conflict.rel_path, self.logger)
            if current_other is None:
                raise ConflictResolutionError("verification failed after keep_laptop")
            self._finish(conflict, action, laptop, current_other, {"kept": DEVICE_LAPTOP})
            return conflict
        if other is None:
            raise ConflictResolutionError("Other Device version no longer exists")
        if laptop is not None:
            self.transfers.preserve_destination(laptop_root, conflict.rel_path)
        self.transfers.transfer(
            conflict.pair_id, other_root, conflict.rel_path, laptop_root, conflict.rel_path,
            other.sha256, DEVICE_OTHER, DEVICE_LAPTOP,
        )
        current_laptop = inspect_file(laptop_root, conflict.rel_path, self.logger)
        if current_laptop is None:
            raise ConflictResolutionError("verification failed after keep_other")
        self._finish(conflict, action, current_laptop, other, {"kept": DEVICE_OTHER})
        return conflict

    def _variant_path(self, rel_path: str, label: str, roots: tuple[str, str]) -> str:
        from pathlib import Path

        path = Path(rel_path)
        suffix = f" ({label})"
        candidate = f"{path.stem}{suffix}{path.suffix}"
        counter = 2
        while any(
            inspect_file(root, candidate, self.logger) is not None for root in roots
        ):
            candidate = f"{path.stem}{suffix} {counter}{path.suffix}"
            counter += 1
        return candidate

    def _keep_both(
        self,
        conflict: Conflict,
        laptop_root: str,
        other_root: str,
        laptop: FileInfo | None,
        other: FileInfo | None,
    ) -> Conflict:
        if laptop is None or other is None:
            raise ConflictResolutionError("keep_both requires both versions to exist")
        roots = (laptop_root, other_root)
        laptop_copy = self._variant_path(conflict.rel_path, FILE_SUFFIXES[DEVICE_LAPTOP], roots)
        other_copy = self._variant_path(conflict.rel_path, FILE_SUFFIXES[DEVICE_OTHER], roots)
        for root, label, info, source_side in (
            (laptop_root, DEVICE_LAPTOP, laptop, DEVICE_LAPTOP),
            (other_root, DEVICE_OTHER, other, DEVICE_OTHER),
        ):
            target = laptop_copy if label == DEVICE_LAPTOP else other_copy
            self.transfers.transfer(
                conflict.pair_id, root, conflict.rel_path, root, target,
                info.sha256, source_side, source_side,
            )
            opposite = other_root if label == DEVICE_LAPTOP else laptop_root
            self.transfers.transfer(
                conflict.pair_id, root, conflict.rel_path, opposite, target,
                info.sha256, source_side, "laptop" if opposite == laptop_root else "other",
            )
        safe_quarantine(laptop_root, conflict.rel_path, self.logger)
        safe_quarantine(other_root, conflict.rel_path, self.logger)
        self.db.delete_states_for_path(conflict.pair_id, conflict.rel_path)
        self.db.resolve_pending(conflict.pair_id, conflict.rel_path)
        self.db.resolve_conflict_row(conflict.id, "keep_both")
        self.db.set_pair_status(conflict.pair_id, STATUS_IDLE)
        self.db.add_history(
            conflict.pair_id,
            conflict.rel_path,
            EVENT_RESOLVED,
            json.dumps(
                {
                    "resolution": "keep_both",
                    "laptop_copy": laptop_copy,
                    "other_copy": other_copy,
                },
                sort_keys=True,
            ),
        )
        return conflict

    def _rename(
        self,
        conflict: Conflict,
        laptop_root: str,
        other_root: str,
        laptop: FileInfo | None,
        other: FileInfo | None,
        new_path: str | None,
        source: str,
    ) -> Conflict:
        if not new_path:
            raise ConflictResolutionError("rename requires a new file name")
        target = validate_relative_path(new_path)
        source_info = laptop if source == DEVICE_LAPTOP else other
        if source_info is None:
            raise ConflictResolutionError(f"{source} version no longer exists")
        safe_join(laptop_root, target)
        safe_join(other_root, target)
        for root in (laptop_root, other_root):
            self.transfers.preserve_destination(root, target)
            self.transfers.transfer(
                conflict.pair_id,
                laptop_root if source == DEVICE_LAPTOP else other_root,
                conflict.rel_path,
                root,
                target,
                source_info.sha256,
                source,
                "laptop" if root == laptop_root else "other",
            )
        safe_quarantine(laptop_root, conflict.rel_path, self.logger)
        safe_quarantine(other_root, conflict.rel_path, self.logger)
        self.db.delete_states_for_path(conflict.pair_id, conflict.rel_path)
        self.db.resolve_pending(conflict.pair_id, conflict.rel_path)
        self.db.resolve_conflict_row(conflict.id, f"renamed:{target}")
        self.db.set_pair_status(conflict.pair_id, STATUS_IDLE)
        self.db.add_history(
            conflict.pair_id,
            conflict.rel_path,
            EVENT_RESOLVED,
            json.dumps(
                {"resolution": "rename", "new_path": target, "source": source}, sort_keys=True
            ),
        )
        return conflict

    def resolve_deletion(self, conflict_id: str, confirm: bool) -> Conflict:
        """Confirm deletion of the survivor, or decline and restore the copy."""
        conflict = self.db.get_conflict(conflict_id)
        if not conflict.is_deletion:
            raise ConflictResolutionError("not a deletion conflict")
        if conflict.resolution is not None:
            raise ConflictResolutionError("conflict already resolved")
        laptop_root, other_root = self._roots(conflict.pair_id)
        survivor_side = DEVICE_LAPTOP if conflict.laptop.exists else DEVICE_OTHER
        missing_side = DEVICE_OTHER if survivor_side == DEVICE_LAPTOP else DEVICE_LAPTOP
        survivor_root = laptop_root if survivor_side == DEVICE_LAPTOP else other_root
        survivor = inspect_file(survivor_root, conflict.rel_path, self.logger)
        tombstones = self.db.tombstones_for_path(conflict.pair_id, conflict.rel_path)
        if confirm:
            if survivor is not None:
                self.transfers.preserve_destination(survivor_root, conflict.rel_path)
                safe_quarantine(survivor_root, conflict.rel_path, self.logger)
            self.db.delete_states_for_path(conflict.pair_id, conflict.rel_path)
            resolution = "delete_confirmed"
            event = EVENT_DELETED
            details: dict[str, Any] = {"confirmed": True, "deleted_side": missing_side}
        else:
            if survivor is not None:
                missing_root = other_root if survivor_side == DEVICE_LAPTOP else laptop_root
                self.transfers.restore_from_survivor(
                    conflict.pair_id,
                    survivor_root,
                    missing_root,
                    conflict.rel_path,
                    survivor.sha256,
                    survivor_side,
                )
                restored = inspect_file(missing_root, conflict.rel_path, self.logger)
                if restored is None or restored.sha256 != survivor.sha256:
                    raise ConflictResolutionError("restore verification failed")
                version = max(conflict.laptop.version, conflict.other.version, 1) + 1
                baseline_pair_path(
                    self.db, conflict.pair_id, conflict.rel_path,
                    survivor if survivor_side == DEVICE_LAPTOP else restored,
                    survivor if survivor_side == DEVICE_OTHER else restored,
                    version,
                )
            self.db.set_pair_paused(conflict.pair_id, False)
            resolution = "delete_declined"
            event = EVENT_RESOLVED
            details = {"confirmed": False, "restored_from": survivor_side}
        if tombstones:
            self.db.resolve_tombstones(conflict.pair_id, conflict.rel_path)
        self.db.resolve_pending(conflict.pair_id, conflict.rel_path)
        self.db.resolve_conflict_row(conflict.id, resolution)
        self.db.set_pair_status(conflict.pair_id, STATUS_IDLE)
        self.db.add_history(
            conflict.pair_id,
            conflict.rel_path,
            event,
            json.dumps({"resolution": resolution, **details}, sort_keys=True),
        )
        if self.logger is not None:
            self.logger.info("Deletion conflict %s resolved: %s", conflict.id, resolution)
        return conflict
