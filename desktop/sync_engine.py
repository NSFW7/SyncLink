"""Two-way local folder synchronization engine.

This milestone simulates two devices with two local directories per folder pair
(``laptop`` and ``other``).  Decisions are based on SHA-256 content hashes and a
recorded common ancestor, never on modification timestamps alone.  Timestamps
are informational only and are shown in conflict dialogs.

Safety invariants:

* a file is copied only when its source hash is known and the copied bytes are
  re-hashed and verified before the destination is replaced;
* simultaneous, independent changes create a persistent conflict instead of an
  overwrite;
* a deletion creates a tombstone and a confirmation request; the surviving file
  is never removed automatically;
* unresolved conflicts and deletions block further processing of that path.
"""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any, Iterable

from shared.constants import (
    DEVICE_LAPTOP,
    DEVICE_OTHER,
    EVENT_CREATED,
    EVENT_DELETED,
    EVENT_FAILED,
    EVENT_MODIFIED,
    EVENT_TRANSFERRED,
    EVENT_WARNING,
    MASS_DELETION_THRESHOLD,
    MAX_FOLDERS,
    POLICY_ASK,
    STATUS_BLOCKED,
    STATUS_ERROR,
    STATUS_IDLE,
    STATUS_PAUSED,
    STATUS_SYNCING,
)
from shared.models import (
    Conflict,
    FileInfo,
    FileVersion,
    Settings,
    SyncPairInfo,
    SyncReport,
    Tombstone,
    utc_now_iso,
)

from .conflict_manager import ConflictManager
from .database import Database
from .file_safety import inspect_file, scan_tree
from .logging_setup import get_logger
from .state import baseline_pair_path, state_from_info
from .transfer import TransferService


class SyncEngineError(Exception):
    """Base class for engine configuration errors."""


class SyncEngine:
    """Register folder pairs and keep both local sides synchronized."""

    def __init__(self, db_path: str | Path, logger: Any | None = None) -> None:
        self.db = Database(db_path)
        self.logger = logger or get_logger()
        self.transfers = TransferService(self.db, self.logger)
        self.conflicts = ConflictManager(
            self.db, self.transfers, self.logger, root_provider=self._roots_for_conflicts
        )
        self._lock = threading.RLock()
        self.network: Any | None = None
        self.recover_interrupted()

    def set_network(self, network: Any | None) -> None:
        """Attach or detach a network manager without changing sync logic."""
        with self._lock:
            self.network = network

    def _roots_for_conflicts(self, pair_id: str) -> tuple[Any, Any]:
        """Resolve roots for conflict actions, including remote-backed pairs."""
        laptop_root, other_root = self.db.roots_for_pair(pair_id)
        if self.network is not None:
            remote_root = self.network.remote_root_for_pair(pair_id)
            if remote_root is not None:
                other_root = remote_root
        return laptop_root, other_root

    # ------------------------------------------------------------ configuration
    def recover_interrupted(self) -> int:
        """Clean up half-finished transfers from a previous run."""
        with self._lock:
            return self.transfers.recover_interrupted()

    def add_pair(self, name: str, laptop_root: str | Path, other_root: str | Path) -> SyncPairInfo:
        """Register a new folder pair (maximum ten)."""
        with self._lock:
            if len(self.db.list_pairs()) >= MAX_FOLDERS:
                raise SyncEngineError(f"maximum of {MAX_FOLDERS} folders reached")
            if not str(name).strip():
                raise SyncEngineError("folder name is required")
            left, right = self._prepare_roots(laptop_root, other_root)
            for existing in self.db.list_pairs():
                l, o = Path(existing.laptop_root), Path(existing.other_root)
                if left in (l, o) or right in (l, o):
                    raise SyncEngineError("these folders are already registered")
            pair = self.db.add_pair(str(name).strip(), str(left), str(right))
            self.db.add_history(pair.id, "", EVENT_CREATED, json.dumps({"pair": pair.name}))
            self.logger.info("Registered folder pair %s: %s <-> %s", pair.name, left, right)
            return pair

    @staticmethod
    def _prepare_roots(
        laptop_root: str | Path, other_root: str | Path
    ) -> tuple[Path, Path]:
        if not str(laptop_root).strip() or not str(other_root).strip():
            raise SyncEngineError("both folder paths are required")
        left = Path(laptop_root).expanduser().resolve()
        right = Path(other_root).expanduser().resolve()
        if left == right:
            raise SyncEngineError("the two folders must be different locations")
        if left.is_relative_to(right) or right.is_relative_to(left):
            raise SyncEngineError("sync folders must not be nested inside each other")
        for folder in (left, right):
            folder.mkdir(parents=True, exist_ok=True)
        return left, right

    def remove_pair(self, pair_id: str) -> None:
        """Remove a pair's metadata only; no user file is deleted."""
        with self._lock:
            pair = self.db.get_pair(pair_id)
            self.db.remove_pair(pair_id)
            self.logger.info("Removed folder pair %s (files left untouched)", pair.name)

    def set_paused(self, pair_id: str, paused: bool) -> None:
        with self._lock:
            self.db.set_pair_paused(pair_id, paused)
            self.db.set_pair_status(pair_id, STATUS_PAUSED if paused else STATUS_IDLE)
            self.logger.info("Folder %s paused=%s", pair_id, paused)

    def list_pairs(self) -> list[SyncPairInfo]:
        with self._lock:
            return self.db.list_pairs()

    def get_settings(self) -> Settings:
        with self._lock:
            return self.db.get_settings()

    def update_settings(self, **changes: Any) -> Settings:
        with self._lock:
            settings = self.db.update_settings(**changes)
            if "log_level" in changes:
                from .logging_setup import configure_logging

                data_dir = Path(self.db.db_path).parent
                configure_logging(data_dir, settings.log_level)
            return settings

    # ------------------------------------------------------------------ queries
    def get_conflicts(self, open_only: bool = True, pair_id: str | None = None) -> list[Conflict]:
        with self._lock:
            return self.db.list_conflicts(open_only=open_only, pair_id=pair_id)

    def get_pending(self) -> list[Any]:
        with self._lock:
            return self.db.list_pending()

    def get_history(self, limit: int = 300, event_type: str | None = None) -> list[Any]:
        with self._lock:
            return self.db.list_history(limit=limit, event_type=event_type)

    def status(self) -> dict[str, Any]:
        """Aggregate counters displayed on the Home screen."""
        with self._lock:
            counts = self.db.status_counts()
            pairs = self.db.list_pairs()
            active = sum(1 for pair in pairs if not pair.paused)
            counts.update(
                {
                    "active_folders": active,
                    "device": DEVICE_LAPTOP,
                    "device_label": "Laptop",
                    "other_device": DEVICE_OTHER,
                    "pairs": [pair.to_dict() for pair in pairs],
                }
            )
            return counts

    # ------------------------------------------------------------------ syncing
    def sync(self, pair_ids: str | Iterable[str] | None = None) -> list[SyncReport]:
        """Synchronize the requested folders (all folders when ``None``)."""
        with self._lock:
            if isinstance(pair_ids, str):
                requested = [pair_ids]
            elif pair_ids is None:
                requested = [pair.id for pair in self.db.list_pairs()]
            else:
                requested = list(pair_ids)
            settings = self.db.get_settings()
            reports: list[SyncReport] = []
            for pair_id in requested:
                pair = self.db.get_pair(pair_id)
                if pair.paused:
                    reports.append(
                        SyncReport(
                            pair_id=pair.id,
                            pair_name=pair.name,
                            started_at=utc_now_iso(),
                            finished_at=utc_now_iso(),
                            skipped=1,
                            status=STATUS_PAUSED,
                        )
                    )
                    continue
                reports.append(self._sync_pair(pair, settings.conflict_policy))
            return reports

    def sync_now(self, pair_ids: str | Iterable[str] | None = None) -> list[SyncReport]:
        """Manual Sync Now entry point."""
        return self.sync(pair_ids)

    def _sync_pair(self, pair: SyncPairInfo, policy: str) -> SyncReport:
        started_at = utc_now_iso()
        report = SyncReport(
            pair_id=pair.id,
            pair_name=pair.name,
            started_at=started_at,
            finished_at=started_at,
        )
        self.db.set_pair_status(pair.id, STATUS_SYNCING)
        try:
            laptop_root, other_root = self.db.roots_for_pair(pair.id)
            if self.network is not None and getattr(self.network, "sync_active", False):
                remote_root = self.network.remote_root_for_pair(pair.id)
                if remote_root is not None:
                    other_root = remote_root
            scan_laptop = scan_tree(laptop_root, self.logger)
            scan_other = scan_tree(other_root, self.logger)
            states = self.db.get_states(pair.id)
            tombstones = self.db.open_tombstones(pair.id)
            existing_conflicts = {
                conflict.rel_path
                for conflict in self.db.list_conflicts(open_only=True, pair_id=pair.id)
            }
            paths = set(scan_laptop) | set(scan_other)
            paths |= {rel for rel, _ in states}
            paths |= {rel for rel, _ in tombstones}
            paths |= existing_conflicts
            deletions: list[str] = []
            for rel_path in sorted(paths):
                if rel_path in existing_conflicts:
                    report.skipped += 1
                    continue
                try:
                    outcome = self._process_path(
                        pair.id,
                        rel_path,
                        laptop_root,
                        other_root,
                        scan_laptop.get(rel_path),
                        scan_other.get(rel_path),
                        states,
                        tombstones,
                        policy,
                    )
                except Exception as exc:
                    report.errors += 1
                    self.db.add_history(
                        pair.id, rel_path, EVENT_FAILED, str(exc)[:1000]
                    )
                    self.logger.exception("Failed to process %s in %s", rel_path, pair.name)
                    continue
                report.created += outcome.get("created", 0)
                report.modified += outcome.get("modified", 0)
                report.transferred += outcome.get("transferred", 0)
                report.deleted += outcome.get("deleted", 0)
                report.conflicts += outcome.get("conflicts", 0)
                if outcome.get("deletion"):
                    deletions.append(rel_path)
            if len(deletions) >= MASS_DELETION_THRESHOLD:
                self.db.set_pair_paused(pair.id, True)
                self.db.set_pair_status(pair.id, STATUS_BLOCKED)
                self.db.add_history(
                    pair.id,
                    "",
                    EVENT_WARNING,
                    json.dumps(
                        {
                            "message": "mass deletion blocked",
                            "count": len(deletions),
                            "threshold": MASS_DELETION_THRESHOLD,
                        }
                    ),
                )
                report.status = STATUS_BLOCKED
                self.logger.error(
                    "Mass deletion of %d files detected in %s; folder paused",
                    len(deletions),
                    pair.name,
                )
            elif report.errors:
                self.db.set_pair_status(pair.id, STATUS_ERROR)
                report.status = STATUS_ERROR
            else:
                self.db.set_pair_status(pair.id, STATUS_IDLE)
                report.status = STATUS_IDLE
            report.finished_at = utc_now_iso()
            self.db.touch_pair_sync(pair.id, report.finished_at)
            self.logger.info(
                "Sync %s: created=%d modified=%d transferred=%d deleted=%d conflicts=%d errors=%d",
                pair.name,
                report.created,
                report.modified,
                report.transferred,
                report.deleted,
                report.conflicts,
                report.errors,
            )
        except Exception as exc:
            report.errors += 1
            report.status = STATUS_ERROR
            report.finished_at = utc_now_iso()
            self.db.set_pair_status(pair.id, STATUS_ERROR)
            self.db.add_history(pair.id, "", EVENT_FAILED, str(exc)[:1000])
            self.logger.exception("Sync failed for %s", pair.name)
        return report

    def _process_path(
        self,
        pair_id: str,
        rel_path: str,
        laptop_root: str,
        other_root: str,
        laptop: FileInfo | None,
        other: FileInfo | None,
        states: dict[tuple[str, str], FileVersion],
        tombstones: dict[tuple[str, str], Tombstone],
        policy: str,
    ) -> dict[str, int]:
        result: dict[str, int] = {
            "created": 0,
            "modified": 0,
            "transferred": 0,
            "deleted": 0,
            "conflicts": 0,
        }
        ls = states.get((rel_path, DEVICE_LAPTOP))
        os_ = states.get((rel_path, DEVICE_OTHER))
        tomb_l = tombstones.get((rel_path, DEVICE_LAPTOP))
        tomb_o = tombstones.get((rel_path, DEVICE_OTHER))

        if laptop is None and other is None:
            if tomb_l is None and tomb_o is None:
                self._handle_both_missing(pair_id, rel_path, ls, os_, result)
            return result

        if laptop is None:
            if tomb_l is not None or (ls is not None and ls.deleted_at):
                return result
            if ls is not None and ls.deleted_at is None:
                self._record_deletion(
                    pair_id, rel_path, DEVICE_LAPTOP, ls, other, result
                )
                return result
            self._new_file(pair_id, rel_path, other, other_root, DEVICE_OTHER, result,
                           destination_root=laptop_root)
            return result

        if other is None:
            if tomb_o is not None or (os_ is not None and os_.deleted_at):
                return result
            if os_ is not None and os_.deleted_at is None:
                self._record_deletion(
                    pair_id, rel_path, DEVICE_OTHER, os_, laptop, result
                )
                return result
            self._new_file(pair_id, rel_path, laptop, laptop_root, DEVICE_LAPTOP, result,
                           destination_root=other_root)
            return result

        if tomb_l is not None or tomb_o is not None:
            conflict = self.conflicts.create_modify_conflict(
                pair_id,
                rel_path,
                laptop,
                other,
                ls.version if ls else 0,
                os_.version if os_ else 0,
                None,
            )
            result["conflicts"] += 1
            self._apply_policy(conflict, policy)
            return result

        ancestor = self._ancestor(ls, os_)
        if laptop.sha256 == other.sha256:
            self._handle_identical(pair_id, rel_path, laptop, other, ls, os_, result)
            return result
        laptop_changed = ancestor is None or laptop.sha256 != ancestor
        other_changed = ancestor is None or other.sha256 != ancestor
        if laptop_changed and not other_changed:
            self._propagate(
                pair_id, rel_path, laptop, other, laptop_root, other_root,
                DEVICE_LAPTOP, DEVICE_OTHER, ls, os_, result,
            )
            return result
        if other_changed and not laptop_changed:
            self._propagate(
                pair_id, rel_path, other, laptop, other_root, laptop_root,
                DEVICE_OTHER, DEVICE_LAPTOP, os_, ls, result,
            )
            return result
        conflict = self.conflicts.create_modify_conflict(
            pair_id,
            rel_path,
            laptop,
            other,
            ls.version if ls else 0,
            os_.version if os_ else 0,
            ancestor,
        )
        result["conflicts"] += 1
        self._apply_policy(conflict, policy)
        return result

    @staticmethod
    def _ancestor(ls: FileVersion | None, os_: FileVersion | None) -> str | None:
        if ls is None or os_ is None:
            return None
        if ls.ancestor_hash and ls.ancestor_hash == os_.ancestor_hash:
            return ls.ancestor_hash
        return None

    def _handle_both_missing(
        self,
        pair_id: str,
        rel_path: str,
        ls: FileVersion | None,
        os_: FileVersion | None,
        result: dict[str, int],
    ) -> None:
        if ls is None and os_ is None:
            return
        if (ls and ls.deleted_at) and (os_ and os_.deleted_at):
            return
        when = utc_now_iso()
        for state in (ls, os_):
            if state is not None and state.deleted_at is None:
                updated = state_from_info(
                    state.pair_id,
                    state.rel_path,
                    state.side,
                    FileInfo(rel_path, state.sha256, state.size, state.mtime_ns),
                    state.version,
                    state.ancestor_hash,
                    state.ancestor_version,
                    deleted_at=when,
                )
                self.db.upsert_state(updated)
        self.db.add_pending(pair_id, rel_path, "deleted", "both")
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_DELETED,
            json.dumps({"note": "deleted on both sides", "at": when}),
        )
        result["deleted"] += 1

    def _record_deletion(
        self,
        pair_id: str,
        rel_path: str,
        missing_side: str,
        state: FileVersion,
        survivor: FileInfo,
        result: dict[str, int],
    ) -> None:
        when = utc_now_iso()
        updated = state_from_info(
            pair_id,
            rel_path,
            missing_side,
            FileInfo(rel_path, state.sha256, state.size, state.mtime_ns),
            state.version,
            state.ancestor_hash,
            state.ancestor_version,
            deleted_at=when,
        )
        self.db.upsert_state(updated)
        tombstone = Tombstone(
            id=uuid.uuid4().hex,
            pair_id=pair_id,
            rel_path=rel_path,
            side=missing_side,
            sha256=state.sha256,
            size=state.size,
            deleted_at=when,
        )
        self.db.add_tombstone(tombstone)
        self.conflicts.create_deletion_conflict(
            pair_id, rel_path, missing_side, survivor, tombstone, state.version
        )
        self.db.add_pending(pair_id, rel_path, "deleted", missing_side, state.sha256)
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_DELETED,
            json.dumps(
                {
                    "side": missing_side,
                    "hash": state.sha256,
                    "survivor_hash": survivor.sha256,
                    "note": "survivor preserved pending confirmation",
                },
                sort_keys=True,
            ),
        )
        result["deleted"] += 1
        result["deletion"] = 1

    def _new_file(
        self,
        pair_id: str,
        rel_path: str,
        source: FileInfo,
        source_root: Any,
        source_side: str,
        result: dict[str, int],
        destination_root: Any,
    ) -> None:
        self.transfers.transfer(
            pair_id, source_root, rel_path, destination_root, rel_path,
            source.sha256, source_side,
            DEVICE_LAPTOP if source_side == DEVICE_OTHER else DEVICE_OTHER,
        )
        verified = inspect_file(destination_root, rel_path, self.logger)
        if verified is None or verified.sha256 != source.sha256:
            raise SyncEngineError(f"verification failed for new file {rel_path}")
        baseline_pair_path(
            self.db,
            pair_id,
            rel_path,
            source if source_side == DEVICE_LAPTOP else verified,
            source if source_side == DEVICE_OTHER else verified,
            1,
        )
        self.db.add_pending(pair_id, rel_path, "created", source_side, source.sha256)
        self.db.resolve_pending(pair_id, rel_path, "created")
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_CREATED,
            json.dumps({"hash": source.sha256, "size": source.size, "from": source_side}),
        )
        result["created"] += 1
        result["transferred"] += 1

    def _propagate(
        self,
        pair_id: str,
        rel_path: str,
        source: FileInfo,
        destination: FileInfo,
        source_root: str,
        destination_root: str,
        source_side: str,
        destination_side: str,
        source_state: FileVersion | None,
        destination_state: FileVersion | None,
        result: dict[str, int],
    ) -> None:
        self.transfers.transfer(
            pair_id, source_root, rel_path, destination_root, rel_path,
            source.sha256, source_side, destination_side,
        )
        verified = inspect_file(destination_root, rel_path, self.logger)
        if verified is None or verified.sha256 != source.sha256:
            raise SyncEngineError(f"verification failed for {rel_path}")
        version = max(
            source_state.version if source_state else 1,
            destination_state.version if destination_state else 1,
            1,
        ) + 1
        baseline_pair_path(
            self.db,
            pair_id,
            rel_path,
            source if source_side == DEVICE_LAPTOP else verified,
            source if source_side == DEVICE_OTHER else verified,
            version,
        )
        self.db.add_pending(pair_id, rel_path, "modified", source_side, source.sha256)
        self.db.resolve_pending(pair_id, rel_path, "modified")
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_MODIFIED,
            json.dumps({"hash": source.sha256, "from": source_side, "version": version}),
        )
        self.db.add_history(
            pair_id,
            rel_path,
            EVENT_TRANSFERRED,
            json.dumps({"from": source_side, "to": destination_side, "hash": source.sha256}),
        )
        result["modified"] += 1
        result["transferred"] += 1

    def _handle_identical(
        self,
        pair_id: str,
        rel_path: str,
        laptop: FileInfo,
        other: FileInfo,
        ls: FileVersion | None,
        os_: FileVersion | None,
        result: dict[str, int],
    ) -> None:
        unchanged = (
            ls is not None
            and os_ is not None
            and ls.sha256 == laptop.sha256
            and os_.sha256 == other.sha256
            and ls.ancestor_hash == os_.ancestor_hash == laptop.sha256
            and not ls.deleted_at
            and not os_.deleted_at
        )
        if unchanged:
            return
        version = max(
            ls.version if ls else 0,
            os_.version if os_ else 0,
            1,
        )
        is_new = ls is None and os_ is None
        changed = is_new or (ls is not None and ls.sha256 != laptop.sha256)
        event = EVENT_CREATED if is_new else EVENT_MODIFIED
        if changed:
            result["created" if is_new else "modified"] += 1
            self.db.add_pending(pair_id, rel_path, event, "both", laptop.sha256)
        baseline_pair_path(self.db, pair_id, rel_path, laptop, other, version)
        self.db.resolve_pending(pair_id, rel_path)
        if changed:
            self.db.add_history(
                pair_id,
                rel_path,
                event,
                json.dumps({"hash": laptop.sha256, "note": "both sides already identical"}),
            )

    def _apply_policy(self, conflict: Conflict, policy: str) -> None:
        if policy == POLICY_ASK or conflict.resolution is not None:
            return
        try:
            self.conflicts.resolve(conflict.id, policy)
            self.logger.info(
                "Auto-resolved %s using policy %s", conflict.rel_path, policy
            )
        except Exception as exc:
            self.logger.error("Automatic conflict resolution failed: %s", exc)
