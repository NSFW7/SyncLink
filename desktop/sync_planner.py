"""Build a synchronization preview for an Android folder.

The planner is pure: it receives the phone manifest, a hashed scan of the
desktop folder and the persisted per-peer baselines, and returns a
:class:`SyncPlan`.  No file is copied, deleted or renamed here.  Decisions come
from :mod:`desktop.sync_decisions`, the same table the local engine executes.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from shared.constants import (
    DEVICE_LAPTOP,
    DEVICE_OTHER,
    MASS_DELETION_THRESHOLD,
    MAX_TRANSFER_BYTES,
    SIDE_ANDROID,
    SIDE_DESKTOP,
    SYNC_ACTION_BASELINE,
    SYNC_ACTION_CONFLICT,
    SYNC_ACTION_DELETE_ANDROID,
    SYNC_ACTION_DELETE_DESKTOP,
    SYNC_ACTION_DOWNLOAD,
    SYNC_ACTION_SKIP,
    SYNC_ACTION_UPLOAD,
    SYNC_PLAN_OFFERED,
    SYNC_PLAN_TTL_SECONDS,
)
from shared.models import FileInfo, FileVersion
from shared.sync_protocol import (
    SyncPlanItem,
    SyncPlanSummary,
    SyncSideSnapshot,
    paginate,
    plan_page_payload,
)

from .sync_decisions import (
    DECISION_BOTH_MISSING,
    DECISION_DELETION,
    DECISION_IDENTICAL,
    DECISION_NEW_FILE,
    DECISION_NONE,
    DECISION_PROPAGATE,
    PathDecision,
    decide_path,
)


@dataclass
class SyncPlan:
    """A persisted preview returned to the phone in pages."""

    id: str
    pair_id: str
    peer_id: str
    manifest_id: str
    folder_id: str
    folder_name: str
    pair_name: str
    desktop_root: str
    created_at: str
    expires_at: str
    items: list[SyncPlanItem] = field(default_factory=list)
    summary: SyncPlanSummary = field(default_factory=SyncPlanSummary)
    status: str = SYNC_PLAN_OFFERED

    def to_pages(self) -> list[dict[str, Any]]:
        """Split the plan into ``sync_plan`` payloads within the frame limit."""
        pages = paginate(list(self.items))
        return [
            plan_page_payload(self.id, index, len(pages), page_items, self.summary)
            for index, page_items in enumerate(pages)
        ]


def _snapshot(info: FileInfo | None, state: FileVersion | None) -> SyncSideSnapshot:
    """Describe one side, remembering deleted baselines for the preview."""
    if info is not None:
        return SyncSideSnapshot(
            exists=True,
            sha256=info.sha256,
            size=info.size,
            mtime_ns=info.mtime_ns,
            version=state.version if state else 0,
        )
    if state is not None:
        return SyncSideSnapshot(
            exists=False,
            sha256=state.sha256,
            size=state.size,
            mtime_ns=state.mtime_ns,
            version=state.version,
        )
    return SyncSideSnapshot(exists=False)


def _identical_is_unchanged(
    desktop: FileInfo, android: FileInfo, d_state: FileVersion | None, a_state: FileVersion | None
) -> bool:
    return bool(
        d_state is not None
        and a_state is not None
        and d_state.sha256 == desktop.sha256
        and a_state.sha256 == android.sha256
        and d_state.ancestor_hash == a_state.ancestor_hash == desktop.sha256
        and not d_state.deleted_at
        and not a_state.deleted_at
    )


def _item_from_decision(
    decision: PathDecision,
    d_state: FileVersion | None,
    a_state: FileVersion | None,
) -> SyncPlanItem | None:
    rel_path = decision.rel_path
    desktop = _snapshot(decision.laptop, d_state)
    android = _snapshot(decision.other, a_state)
    base_version = max(
        d_state.version if d_state else 0,
        a_state.version if a_state else 0,
        0,
    )

    if decision.kind == DECISION_NONE:
        return None
    if decision.kind == DECISION_IDENTICAL:
        if decision.laptop is not None and decision.other is not None and _identical_is_unchanged(
            decision.laptop, decision.other, d_state, a_state
        ):
            return None
        return SyncPlanItem(
            rel_path=rel_path,
            action=SYNC_ACTION_BASELINE,
            reason="identical",
            next_version=max(base_version, 1),
            desktop=desktop,
            android=android,
        )
    if decision.kind == DECISION_BOTH_MISSING:
        return SyncPlanItem(
            rel_path=rel_path,
            action=SYNC_ACTION_BASELINE,
            reason="both_deleted",
            next_version=max(base_version, 1),
            desktop=desktop,
            android=android,
        )
    if decision.kind == DECISION_DELETION:
        survivor_state = d_state if decision.missing_side == DEVICE_OTHER else a_state
        missing_state = a_state if decision.missing_side == DEVICE_OTHER else d_state
        ancestor = (
            survivor_state.ancestor_hash if survivor_state else None
        ) or (missing_state.ancestor_hash if missing_state else None)
        survivor_changed = bool(
            ancestor and decision.survivor and decision.survivor.sha256 != ancestor
        )
        detail = (
            "The surviving copy changed since the last sync; restoring it is safer than deleting it."
            if survivor_changed
            else "Deleting is only done after explicit confirmation."
        )
        if decision.missing_side == DEVICE_OTHER:
            return SyncPlanItem(
                rel_path=rel_path,
                action=SYNC_ACTION_DELETE_DESKTOP,
                reason="deleted_on_android",
                requires_confirmation=True,
                ancestor_hash=ancestor,
                desktop=desktop,
                android=android,
                detail=detail,
            )
        return SyncPlanItem(
            rel_path=rel_path,
            action=SYNC_ACTION_DELETE_ANDROID,
            reason="deleted_on_desktop",
            requires_confirmation=True,
            ancestor_hash=ancestor,
            desktop=desktop,
            android=android,
            detail=detail,
        )
    if decision.kind == DECISION_NEW_FILE:
        if decision.source_side == DEVICE_OTHER:
            return SyncPlanItem(
                rel_path=rel_path,
                action=SYNC_ACTION_UPLOAD,
                reason="new_on_android",
                next_version=1,
                desktop=desktop,
                android=android,
            )
        return SyncPlanItem(
            rel_path=rel_path,
            action=SYNC_ACTION_DOWNLOAD,
            reason="new_on_desktop",
            next_version=1,
            desktop=desktop,
            android=android,
        )
    if decision.kind == DECISION_PROPAGATE:
        version = base_version + 1
        if decision.source_side == DEVICE_LAPTOP:
            return SyncPlanItem(
                rel_path=rel_path,
                action=SYNC_ACTION_DOWNLOAD,
                reason="desktop_modified",
                ancestor_hash=decision.ancestor,
                next_version=version,
                desktop=desktop,
                android=android,
            )
        return SyncPlanItem(
            rel_path=rel_path,
            action=SYNC_ACTION_UPLOAD,
            reason="android_modified",
            ancestor_hash=decision.ancestor,
            next_version=version,
            desktop=desktop,
            android=android,
        )
    # DECISION_CONFLICT
    reason = (
        "tombstone"
        if decision.tombstone_conflict
        else "modified_on_both"
        if decision.ancestor
        else "no_baseline"
    )
    return SyncPlanItem(
        rel_path=rel_path,
        action=SYNC_ACTION_CONFLICT,
        reason=reason,
        requires_confirmation=True,
        ancestor_hash=decision.ancestor,
        desktop=desktop,
        android=android,
        detail="Both copies differ from the last agreed version. Choose which one to keep.",
    )


def _collision_key(rel_path: str) -> str:
    return unicodedata.normalize("NFC", rel_path).casefold()


def _case_collisions(paths: set[str]) -> set[str]:
    """Mark paths that only differ by case or Unicode normalization."""
    groups: dict[str, list[str]] = {}
    for path in paths:
        groups.setdefault(_collision_key(path), []).append(path)
    colliding: set[str] = set()
    for group in groups.values():
        if len(group) > 1:
            colliding.update(group)
    return colliding


def _prefix_collisions(all_paths: set[str]) -> set[str]:
    """Mark file paths where one path needs another file to be a directory."""
    inflight = set(all_paths)
    colliding: set[str] = set()
    for path in all_paths:
        parts = path.split("/")
        for index in range(1, len(parts)):
            parent = "/".join(parts[:index])
            if parent in inflight:
                colliding.add(parent)
                colliding.add(path)
    return colliding


def _summarise(items: list[SyncPlanItem]) -> SyncPlanSummary:
    counts: dict[str, int] = {}
    for item in items:
        counts[item.action] = counts.get(item.action, 0) + 1
    deletions = counts.get(SYNC_ACTION_DELETE_DESKTOP, 0) + counts.get(
        SYNC_ACTION_DELETE_ANDROID, 0
    )
    blocked = deletions >= MASS_DELETION_THRESHOLD
    return SyncPlanSummary(
        upload=counts.get(SYNC_ACTION_UPLOAD, 0),
        download=counts.get(SYNC_ACTION_DOWNLOAD, 0),
        delete_desktop=counts.get(SYNC_ACTION_DELETE_DESKTOP, 0),
        delete_android=counts.get(SYNC_ACTION_DELETE_ANDROID, 0),
        conflict=counts.get(SYNC_ACTION_CONFLICT, 0),
        baseline=counts.get(SYNC_ACTION_BASELINE, 0),
        skip=counts.get(SYNC_ACTION_SKIP, 0),
        blocked=blocked,
        blocked_reason=(
            f"{deletions} deletions proposed; explicit override required"
            if blocked
            else ""
        ),
    )


def build_sync_plan(
    *,
    pair_id: str,
    peer_id: str,
    manifest_id: str,
    folder_id: str,
    folder_name: str,
    pair_name: str,
    desktop_root: str,
    android_files: dict[str, FileInfo],
    desktop_files: dict[str, FileInfo],
    states: dict[tuple[str, str], FileVersion],
) -> SyncPlan:
    """Compare both folder sides and return a preview plan."""
    paths = set(android_files) | set(desktop_files)
    paths |= {rel_path for rel_path, _ in states}

    items: list[SyncPlanItem] = []
    for rel_path in sorted(paths):
        android = android_files.get(rel_path)
        desktop = desktop_files.get(rel_path)
        d_state = states.get((rel_path, SIDE_DESKTOP))
        a_state = states.get((rel_path, SIDE_ANDROID))
        decision = decide_path(rel_path, desktop, android, d_state, a_state)
        item = _item_from_decision(decision, d_state, a_state)
        if item is not None:
            items.append(item)

    file_paths = set(android_files) | set(desktop_files)
    case_collisions = _case_collisions(file_paths)
    prefix_collisions = _prefix_collisions(file_paths)

    filtered: list[SyncPlanItem] = []
    for item in items:
        reason = ""
        detail = item.detail
        if item.rel_path in case_collisions:
            reason = "case_collision"
            detail = "Another path differs only by case or Unicode normalization; both were skipped."
        elif item.rel_path in prefix_collisions:
            reason = "path_collision"
            detail = "A file and a folder would need the same path; both were skipped."
        elif item.action in (SYNC_ACTION_UPLOAD, SYNC_ACTION_DOWNLOAD):
            source = item.android if item.action == SYNC_ACTION_UPLOAD else item.desktop
            if source.size is not None and source.size > MAX_TRANSFER_BYTES:
                reason = "too_large"
                detail = "The file exceeds the 2 GiB transfer limit."
        if reason:
            filtered.append(
                SyncPlanItem(
                    rel_path=item.rel_path,
                    action=SYNC_ACTION_SKIP,
                    reason=reason,
                    requires_confirmation=False,
                    ancestor_hash=item.ancestor_hash,
                    next_version=item.next_version,
                    detail=detail,
                    desktop=item.desktop,
                    android=item.android,
                )
            )
        else:
            filtered.append(item)

    created = datetime.now(timezone.utc).replace(microsecond=0)
    now = created.isoformat().replace("+00:00", "Z")
    expires = (created + timedelta(seconds=SYNC_PLAN_TTL_SECONDS)).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")
    plan = SyncPlan(
        id=uuid.uuid4().hex,
        pair_id=pair_id,
        peer_id=peer_id,
        manifest_id=manifest_id,
        folder_id=folder_id,
        folder_name=folder_name,
        pair_name=pair_name,
        desktop_root=str(desktop_root),
        created_at=now,
        expires_at=expires,
        items=filtered,
    )
    plan.summary = _summarise(filtered)
    return plan
