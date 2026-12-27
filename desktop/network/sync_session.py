"""Server-side Stage 6 synchronization session handling.

Accumulates paged Android manifests, validates every entry against the same
path rules as the transfer layer, asks the engine for a preview plan and
streams the plan back in pages.  One instance is shared by every peer
connection of a :class:`~desktop.network.server.NetworkServer`; buffers are
keyed by ``(peer_id, manifest_id)`` and dropped when the peer disconnects.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from shared.constants import (
    EVENT_DELETED,
    EVENT_MODIFIED,
    EVENT_RESOLVED,
    EVENT_TRANSFERRED,
    MAX_SYNC_MANIFEST_ENTRIES,
    MAX_SYNC_MANIFESTS_PER_PEER,
    MSG_SYNC_APPLY,
    MSG_SYNC_CANCEL,
    MSG_SYNC_ITEM_ACK,
    MSG_SYNC_MANIFEST,
    MSG_SYNC_MANIFEST_ACK,
    MSG_SYNC_PLAN,
    MSG_SYNC_RESULT,
    SYNC_ACTION_BASELINE,
    SYNC_ACTION_CONFLICT,
    SYNC_ACTION_DELETE_ANDROID,
    SYNC_ACTION_DELETE_DESKTOP,
    SYNC_ACTION_DOWNLOAD,
    SYNC_ACTION_SKIP,
    SYNC_ACTION_UPLOAD,
    SYNC_DECISION_APPLY,
    SYNC_DECISION_CONFIRM_DELETE,
    SYNC_DECISION_KEEP_ANDROID,
    SYNC_DECISION_KEEP_BOTH,
    SYNC_DECISION_KEEP_DESKTOP,
    SYNC_DECISION_RESTORE,
    SYNC_DECISION_SKIP,
    SYNC_DECISIONS,
    SYNC_ITEM_APPROVED,
    SYNC_ITEM_DONE,
    SYNC_ITEM_FAILED,
    SYNC_ITEM_PENDING,
    SYNC_ITEM_SKIPPED,
    SYNC_ITEM_STALE,
    SYNC_MANIFEST_TTL_SECONDS,
    SYNC_PLAN_APPLYING,
    SYNC_PLAN_CANCELLED,
    SYNC_PLAN_DONE,
    SYNC_PLAN_EXPIRED,
    SYNC_PLAN_OFFERED,
)
from shared.models import FileInfo, utc_now_iso
from shared.protocol import Message, make_message
from shared.sync_protocol import (
    SyncPlanItem,
    SyncPlanSummary,
    SyncSideSnapshot,
    is_valid_session_id,
    parse_manifest_page,
)

from ..file_safety import (
    atomic_replace,
    inspect_file,
    safe_join,
    safe_quarantine,
    validate_relative_path,
)
from ..hashing import is_valid_hash, sha256_file


class SyncSessionError(Exception):
    """A manifest or plan operation was rejected."""


@dataclass
class _ManifestBuffer:
    manifest_id: str
    pair_id: str
    folder_id: str
    folder_name: str
    pages: int
    received: dict[int, list[FileInfo]] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    entries: int = 0
    created: float = field(default_factory=time.monotonic)

    def ordered_files(self) -> list[FileInfo]:
        result: list[FileInfo] = []
        for page in range(self.pages):
            result.extend(self.received[page])
        return result


class SyncSessionHandler:
    """Own manifest buffers and answer sync control messages."""

    def __init__(self, manager: Any) -> None:
        self.manager = manager
        self._lock = threading.RLock()
        self._manifests: dict[tuple[str, str], _ManifestBuffer] = {}

    # ------------------------------------------------------------------ public
    def handle(
        self, message: Message, pair_id: str, peer_id: str
    ) -> Message | list[Message] | None:
        if message.type == MSG_SYNC_MANIFEST:
            return self._manifest(message, pair_id, peer_id)
        if message.type == MSG_SYNC_APPLY:
            return self._apply(message, pair_id, peer_id)
        if message.type == MSG_SYNC_ITEM_ACK:
            return self._item_ack(message, pair_id, peer_id)
        if message.type == MSG_SYNC_CANCEL:
            return self._cancel(message, peer_id)
        return None

    def drop_peer(self, peer_id: str) -> None:
        """Discard unfinished manifests when a connection goes away."""
        if not peer_id:
            return
        with self._lock:
            for key in [key for key in self._manifests if key[0] == peer_id]:
                self._manifests.pop(key, None)

    # --------------------------------------------------------------- manifests
    def _manifest(
        self, message: Message, pair_id: str, peer_id: str
    ) -> Message | list[Message]:
        try:
            page = parse_manifest_page(message.payload)
        except (ValueError, TypeError, KeyError) as exc:
            raise SyncSessionError(f"invalid manifest: {exc}") from exc

        with self._lock:
            self._prune(peer_id)
            key = (peer_id, page.manifest_id)
            buffer = self._manifests.get(key)
            if buffer is None:
                if len([k for k in self._manifests if k[0] == peer_id]) >= MAX_SYNC_MANIFESTS_PER_PEER:
                    raise SyncSessionError("too many open manifests; finish or cancel one first")
                buffer = _ManifestBuffer(
                    manifest_id=page.manifest_id,
                    pair_id=pair_id,
                    folder_id=page.folder_id,
                    folder_name=page.folder_name,
                    pages=page.pages,
                )
                self._manifests[key] = buffer
            elif (
                buffer.pair_id != pair_id
                or buffer.folder_id != page.folder_id
                or buffer.pages != page.pages
            ):
                raise SyncSessionError("manifest pages do not belong to the same folder")
            if page.page in buffer.received:
                raise SyncSessionError("manifest page was already received")

            checked: list[FileInfo] = []
            for info in page.files:
                try:
                    normalized = validate_relative_path(info.rel_path)
                except Exception as exc:
                    raise SyncSessionError(f"unsafe manifest path: {exc}") from exc
                if normalized != info.rel_path:
                    raise SyncSessionError("manifest path is not normalized")
                if not is_valid_hash(info.sha256):
                    raise SyncSessionError("manifest entry has an invalid SHA-256")
                if info.mtime_ns < 0:
                    raise SyncSessionError("manifest entry has a negative timestamp")
                if info.rel_path in buffer.seen:
                    raise SyncSessionError("duplicate manifest entry across pages")
                checked.append(
                    FileInfo(
                        rel_path=info.rel_path,
                        size=info.size,
                        mtime_ns=info.mtime_ns,
                        sha256=info.sha256.lower(),
                    )
                )
            buffer.seen.update(info.rel_path for info in checked)
            buffer.entries += len(checked)
            if buffer.entries > MAX_SYNC_MANIFEST_ENTRIES:
                self._manifests.pop(key, None)
                raise SyncSessionError("manifest exceeds the entry limit")
            buffer.received[page.page] = checked
            ack = make_message(
                MSG_SYNC_MANIFEST_ACK,
                self.manager.device_id,
                message.pair_id,
                {
                    "manifest_id": buffer.manifest_id,
                    "page": page.page,
                    "pages": buffer.pages,
                    "received": buffer.entries,
                    "final": page.final,
                },
            )
            if not page.final:
                return ack
            if len(buffer.received) != buffer.pages:
                self._manifests.pop(key, None)
                raise SyncSessionError("manifest is incomplete")
            files = buffer.ordered_files()
            self._manifests.pop(key, None)

        android_files = {info.rel_path: info for info in files}
        plan = self.manager.engine.plan_android_sync(
            pair_id,
            peer_id,
            page.manifest_id,
            page.folder_id,
            page.folder_name,
            android_files,
        )
        responses: list[Message] = [ack]
        for payload in plan.to_pages():
            responses.append(
                make_message(MSG_SYNC_PLAN, self.manager.device_id, message.pair_id, payload)
            )
        return responses

    # ------------------------------------------------------------------- apply
    @staticmethod
    def _file_info(rel_path: str, snapshot: Any) -> FileInfo | None:
        if not snapshot.exists or snapshot.sha256 is None:
            return None
        return FileInfo(
            rel_path, int(snapshot.size or 0), int(snapshot.mtime_ns or 0), snapshot.sha256
        )

    @staticmethod
    def _history_info(rel_path: str, snapshot: SyncSideSnapshot) -> FileInfo | None:
        """Keep the last known hash even when the file is already gone."""
        if snapshot.sha256 is None:
            return None
        return FileInfo(
            rel_path, int(snapshot.size or 0), int(snapshot.mtime_ns or 0), snapshot.sha256
        )

    @staticmethod
    def _snapshot_matches(current: FileInfo | None, expected: SyncSideSnapshot) -> bool:
        if expected.exists:
            return (
                current is not None
                and expected.sha256 is not None
                and current.sha256 == expected.sha256
            )
        return current is None

    @staticmethod
    def _variant_path(root: str, rel_path: str, label: str, reserved: set[str]) -> str:
        path = Path(rel_path)
        suffix = f" ({label})"
        candidate = f"{path.stem}{suffix}{path.suffix}"
        counter = 2
        while candidate in reserved or safe_join(root, candidate).exists():
            candidate = f"{path.stem}{suffix} {counter}{path.suffix}"
            counter += 1
        return validate_relative_path(candidate)

    @staticmethod
    def _parse_decisions(raw: Any) -> dict[str, str]:
        if raw is None:
            return {}
        if not isinstance(raw, list):
            raise SyncSessionError("decisions must be a list")
        decisions: dict[str, str] = {}
        for entry in raw:
            if not isinstance(entry, dict):
                raise SyncSessionError("decision must be an object")
            rel_path = entry.get("rel_path")
            decision = entry.get("decision")
            if not isinstance(rel_path, str) or not rel_path:
                raise SyncSessionError("decision has no rel_path")
            if decision not in SYNC_DECISIONS:
                raise SyncSessionError("unknown decision")
            if rel_path in decisions:
                raise SyncSessionError("duplicate decision")
            decisions[rel_path] = str(decision)
        return decisions

    def _result_message(
        self,
        pair_id: str,
        plan_id: str,
        status: str,
        *,
        desktop_items: list[dict[str, Any]] | None = None,
        approved_items: list[dict[str, Any]] | None = None,
        remaining: int = 0,
        item: dict[str, Any] | None = None,
    ) -> Message:
        payload: dict[str, Any] = {
            "plan_id": plan_id,
            "status": status,
            "remaining": int(remaining),
        }
        if desktop_items is not None:
            payload["desktop_items"] = desktop_items
        if approved_items is not None:
            payload["approved_items"] = approved_items
        if item is not None:
            payload["item"] = item
        return make_message(MSG_SYNC_RESULT, self.manager.device_id, pair_id, payload)

    def _load_plan(self, plan_id: Any, pair_id: str, peer_id: str) -> dict[str, Any]:
        if not is_valid_session_id(plan_id):
            raise SyncSessionError("invalid plan id")
        plan = self.manager.db.get_sync_plan(str(plan_id))
        if plan is None:
            raise SyncSessionError("unknown plan")
        if plan["peer_id"] != peer_id:
            raise SyncSessionError("plan belongs to a different device")
        if plan["pair_id"] != pair_id:
            raise SyncSessionError("plan belongs to a different folder pair")
        return plan

    def _apply(self, message: Message, pair_id: str, peer_id: str) -> Message:
        plan = self._load_plan(message.payload.get("plan_id"), pair_id, peer_id)
        plan_id = str(plan["id"])
        if plan["status"] != SYNC_PLAN_OFFERED:
            raise SyncSessionError("plan is not open")
        now = utc_now_iso()
        if str(plan["expires_at"]) < now:
            self.manager.db.update_sync_plan_status(plan_id, SYNC_PLAN_EXPIRED)
            raise SyncSessionError("plan expired; request a new preview")
        summary = SyncPlanSummary.from_dict(plan["summary"])
        if summary.blocked:
            raise SyncSessionError("mass deletion detected; this plan cannot be applied")

        decisions = self._parse_decisions(message.payload.get("decisions"))
        items = [SyncPlanItem.from_dict(raw) for raw in plan["items"]]
        known = {item.rel_path for item in items}
        if set(decisions) - known:
            raise SyncSessionError("decision references an unknown path")
        _, desktop_root = self.manager.db.roots_for_pair(pair_id)

        updated: list[SyncPlanItem] = []
        approved: list[SyncPlanItem] = []
        desktop_items: list[dict[str, Any]] = []
        for item in items:
            if item.status != SYNC_ITEM_PENDING or item.action == SYNC_ACTION_SKIP:
                updated.append(item)
                continue
            decision = decisions.get(item.rel_path)

            if item.action in (SYNC_ACTION_UPLOAD, SYNC_ACTION_DOWNLOAD):
                decision = decision or SYNC_DECISION_APPLY
                if decision == SYNC_DECISION_SKIP:
                    updated.append(replace(item, status=SYNC_ITEM_SKIPPED))
                    continue
                if decision != SYNC_DECISION_APPLY:
                    raise SyncSessionError(f"invalid decision for {item.rel_path}")
                current = inspect_file(desktop_root, item.rel_path, self.manager.logger)
                expected = item.desktop
                if expected.exists:
                    valid = current is not None and current.sha256 == expected.sha256
                else:
                    valid = current is None
                if not valid:
                    updated.append(
                        replace(
                            item,
                            status=SYNC_ITEM_STALE,
                            detail="The desktop copy changed after the preview; request a new preview.",
                        )
                    )
                    continue
                approved_item = replace(item, status=SYNC_ITEM_APPROVED)
                updated.append(approved_item)
                approved.append(approved_item)
                continue

            if item.action == SYNC_ACTION_BASELINE:
                decision = decision or SYNC_DECISION_APPLY
                if decision == SYNC_DECISION_SKIP:
                    updated.append(replace(item, status=SYNC_ITEM_SKIPPED))
                    continue
                if decision != SYNC_DECISION_APPLY:
                    raise SyncSessionError(f"invalid decision for {item.rel_path}")
                version = item.next_version or 1
                if item.reason == "both_deleted":
                    self.manager.engine.update_android_baseline(
                        pair_id,
                        peer_id,
                        item.rel_path,
                        desktop=None,
                        android=None,
                        version=version,
                        deleted_at=now,
                    )
                    self.manager.db.add_history(
                        pair_id,
                        item.rel_path,
                        EVENT_DELETED,
                        json.dumps({"note": "deleted on both sides", "at": now}),
                    )
                else:
                    self.manager.engine.update_android_baseline(
                        pair_id,
                        peer_id,
                        item.rel_path,
                        desktop=self._file_info(item.rel_path, item.desktop),
                        android=self._file_info(item.rel_path, item.android),
                        version=version,
                    )
                    self.manager.db.add_history(
                        pair_id,
                        item.rel_path,
                        EVENT_MODIFIED,
                        json.dumps(
                            {"hash": item.desktop.sha256, "note": "both sides already identical"}
                        ),
                    )
                updated.append(replace(item, status=SYNC_ITEM_DONE))
                desktop_items.append(
                    {
                        "rel_path": item.rel_path,
                        "action": SYNC_ACTION_BASELINE,
                        "status": SYNC_ITEM_DONE,
                    }
                )
                continue

            # Deletions and conflicts need explicit per-item decisions.
            if decision is None:
                raise SyncSessionError(f"{item.rel_path} requires an explicit decision")
            if decision == SYNC_DECISION_SKIP:
                updated.append(replace(item, status=SYNC_ITEM_SKIPPED))
                continue
            version = max(item.desktop.version, item.android.version, 1) + 1

            if item.action in (SYNC_ACTION_DELETE_DESKTOP, SYNC_ACTION_DELETE_ANDROID):
                if decision not in (SYNC_DECISION_CONFIRM_DELETE, SYNC_DECISION_RESTORE):
                    raise SyncSessionError(f"invalid decision for {item.rel_path}")
                current = inspect_file(desktop_root, item.rel_path, self.manager.logger)
                expected = (
                    item.desktop
                    if item.action == SYNC_ACTION_DELETE_DESKTOP
                    else SyncSideSnapshot(exists=False)
                )
                if not self._snapshot_matches(current, expected):
                    updated.append(
                        replace(
                            item,
                            status=SYNC_ITEM_STALE,
                            detail="The desktop copy changed after the preview; request a new preview.",
                        )
                    )
                    continue
                if decision == SYNC_DECISION_CONFIRM_DELETE:
                    if item.action == SYNC_ACTION_DELETE_DESKTOP:
                        safe_quarantine(desktop_root, item.rel_path, self.manager.logger)
                        self.manager.engine.update_android_baseline(
                            pair_id,
                            peer_id,
                            item.rel_path,
                            desktop=self._history_info(item.rel_path, item.desktop),
                            android=self._history_info(item.rel_path, item.android),
                            version=max(item.desktop.version, item.android.version, 1),
                            deleted_at=now,
                        )
                        self.manager.db.add_history(
                            pair_id,
                            item.rel_path,
                            EVENT_DELETED,
                            json.dumps(
                                {
                                    "side": "desktop",
                                    "note": "deletion confirmed; copy quarantined",
                                }
                            ),
                        )
                        updated.append(replace(item, status=SYNC_ITEM_DONE))
                        desktop_items.append(
                            {
                                "rel_path": item.rel_path,
                                "action": SYNC_ACTION_DELETE_DESKTOP,
                                "status": SYNC_ITEM_DONE,
                            }
                        )
                        continue
                    approved_item = replace(
                        item,
                        status=SYNC_ITEM_APPROVED,
                        detail="The phone deletes this file after confirmation.",
                    )
                elif item.action == SYNC_ACTION_DELETE_DESKTOP:
                    approved_item = replace(
                        item,
                        action=SYNC_ACTION_DOWNLOAD,
                        status=SYNC_ITEM_APPROVED,
                        next_version=version,
                        detail="Restoring the copy that was deleted on the phone.",
                    )
                else:
                    approved_item = replace(
                        item,
                        action=SYNC_ACTION_UPLOAD,
                        status=SYNC_ITEM_APPROVED,
                        next_version=version,
                        detail="Restoring the copy that was deleted on the desktop.",
                    )
                approved.append(approved_item)
                updated.append(approved_item)
                continue

            # Conflict resolution.
            if item.action == SYNC_ACTION_CONFLICT:
                current = inspect_file(desktop_root, item.rel_path, self.manager.logger)
                if decision in (
                    SYNC_DECISION_KEEP_ANDROID,
                    SYNC_DECISION_KEEP_DESKTOP,
                    SYNC_DECISION_KEEP_BOTH,
                ) and not self._snapshot_matches(current, item.desktop):
                    updated.append(
                        replace(
                            item,
                            status=SYNC_ITEM_STALE,
                            detail="The desktop copy changed after the preview; request a new preview.",
                        )
                    )
                    continue
                if decision == SYNC_DECISION_KEEP_ANDROID:
                    safe_quarantine(desktop_root, item.rel_path, self.manager.logger)
                    approved_item = replace(
                        item,
                        action=SYNC_ACTION_UPLOAD,
                        status=SYNC_ITEM_APPROVED,
                        next_version=version,
                        desktop=SyncSideSnapshot(exists=False),
                        detail="Keeping the phone copy; the desktop copy was quarantined.",
                    )
                elif decision == SYNC_DECISION_KEEP_DESKTOP:
                    approved_item = replace(
                        item,
                        action=SYNC_ACTION_DOWNLOAD,
                        status=SYNC_ITEM_APPROVED,
                        next_version=version,
                        detail="Keeping the desktop copy; the phone copy is replaced.",
                    )
                elif decision == SYNC_DECISION_KEEP_BOTH:
                    if current is None or not current.sha256:
                        updated.append(
                            replace(
                                item,
                                status=SYNC_ITEM_STALE,
                                detail="The desktop copy changed after the preview; request a new preview.",
                            )
                        )
                        continue
                    reserved = known | {entry.rel_path for entry in items}
                    variant = self._variant_path(
                        desktop_root, item.rel_path, "desktop copy", reserved
                    )
                    atomic_replace(
                        safe_join(desktop_root, item.rel_path),
                        safe_join(desktop_root, variant),
                    )
                    self.manager.db.add_history(
                        pair_id,
                        item.rel_path,
                        EVENT_RESOLVED,
                        json.dumps(
                            {"resolution": "keep_both", "desktop_copy": variant},
                            sort_keys=True,
                        ),
                    )
                    upload_item = replace(
                        item,
                        action=SYNC_ACTION_UPLOAD,
                        status=SYNC_ITEM_APPROVED,
                        next_version=version,
                        desktop=SyncSideSnapshot(exists=False),
                        detail=f"Desktop version kept as {variant}; the phone copy uploads next.",
                    )
                    download_variant = SyncPlanItem(
                        rel_path=variant,
                        action=SYNC_ACTION_DOWNLOAD,
                        reason="conflict_copy",
                        requires_confirmation=False,
                        ancestor_hash=None,
                        next_version=1,
                        detail="Download the preserved desktop conflict copy to the phone.",
                        status=SYNC_ITEM_APPROVED,
                        desktop=SyncSideSnapshot(
                            exists=True,
                            sha256=current.sha256,
                            size=current.size,
                            mtime_ns=current.mtime_ns,
                            version=0,
                        ),
                        android=SyncSideSnapshot(exists=False),
                    )
                    approved.extend([upload_item, download_variant])
                    updated.extend([upload_item, download_variant])
                    continue
                else:
                    raise SyncSessionError(f"invalid decision for {item.rel_path}")
                approved.append(approved_item)
                updated.append(approved_item)
                continue

            raise SyncSessionError(f"unsupported plan item for {item.rel_path}")

        remaining = sum(1 for item in updated if item.status == SYNC_ITEM_APPROVED)
        new_status = SYNC_PLAN_DONE if remaining == 0 else SYNC_PLAN_APPLYING
        self.manager.db.supersede_applying_sync_plans(pair_id, peer_id, plan_id)
        self.manager.db.update_sync_plan(
            plan_id, new_status, [item.to_dict() for item in updated]
        )
        self.manager.bind_pair(pair_id, str(plan["folder_id"]), peer_id)
        return self._result_message(
            pair_id,
            plan_id,
            new_status,
            desktop_items=desktop_items,
            approved_items=[item.to_dict() for item in approved],
            remaining=remaining,
        )

    def _item_ack(self, message: Message, pair_id: str, peer_id: str) -> Message:
        plan = self._load_plan(message.payload.get("plan_id"), pair_id, peer_id)
        plan_id = str(plan["id"])
        if plan["status"] != SYNC_PLAN_APPLYING:
            raise SyncSessionError("plan is not applying")
        rel_path = message.payload.get("rel_path")
        if not isinstance(rel_path, str) or not rel_path:
            raise SyncSessionError("acknowledgement has no rel_path")
        ack_status = message.payload.get("status")
        if ack_status not in ("ok", "failed"):
            raise SyncSessionError("acknowledgement status must be ok or failed")

        items = [SyncPlanItem.from_dict(raw) for raw in plan["items"]]
        index = next((i for i, item in enumerate(items) if item.rel_path == rel_path), None)
        if index is None:
            raise SyncSessionError("unknown plan item")
        item = items[index]
        if item.status != SYNC_ITEM_APPROVED:
            raise SyncSessionError("item is not awaiting an acknowledgement")
        if item.action not in (
            SYNC_ACTION_UPLOAD,
            SYNC_ACTION_DOWNLOAD,
            SYNC_ACTION_DELETE_ANDROID,
        ):
            raise SyncSessionError("item cannot be acknowledged by the phone")

        if item.action == SYNC_ACTION_DELETE_ANDROID:
            if ack_status != "ok":
                detail = message.payload.get("detail")
                items[index] = replace(
                    item,
                    status=SYNC_ITEM_FAILED,
                    detail=str(detail or "deletion failed")[:500],
                )
            else:
                _, desktop_root = self.manager.db.roots_for_pair(pair_id)
                if inspect_file(desktop_root, rel_path, self.manager.logger) is not None:
                    raise SyncSessionError("desktop copy appeared; request a new preview")
                self.manager.engine.update_android_baseline(
                    pair_id,
                    peer_id,
                    rel_path,
                    desktop=self._history_info(rel_path, item.desktop),
                    android=self._history_info(rel_path, item.android),
                    version=max(item.desktop.version, item.android.version, 1),
                    deleted_at=utc_now_iso(),
                )
                self.manager.db.add_history(
                    pair_id,
                    rel_path,
                    EVENT_DELETED,
                    json.dumps({"side": "android", "note": "deletion acknowledged"}),
                )
                items[index] = replace(item, status=SYNC_ITEM_DONE)
        else:
            expected = (
                item.android.sha256
                if item.action == SYNC_ACTION_UPLOAD
                else item.desktop.sha256
            )
            if ack_status == "ok":
                digest = message.payload.get("sha256")
                if (
                    not is_valid_hash(digest)
                    or expected is None
                    or str(digest).lower() != expected.lower()
                ):
                    raise SyncSessionError("acknowledged hash does not match the plan")
                _, desktop_root = self.manager.db.roots_for_pair(pair_id)
                desktop_info = inspect_file(desktop_root, rel_path, self.manager.logger)
                if desktop_info is None or desktop_info.sha256 != expected:
                    raise SyncSessionError("desktop copy is missing or changed")
                if item.action == SYNC_ACTION_UPLOAD:
                    android_info = FileInfo(
                        rel_path,
                        int(item.android.size or desktop_info.size),
                        int(item.android.mtime_ns or 0),
                        expected,
                    )
                else:
                    android_info = FileInfo(rel_path, desktop_info.size, 0, expected)
                self.manager.engine.update_android_baseline(
                    pair_id,
                    peer_id,
                    rel_path,
                    desktop=desktop_info,
                    android=android_info,
                    version=item.next_version or 1,
                )
                self.manager.db.add_history(
                    pair_id,
                    rel_path,
                    EVENT_TRANSFERRED,
                    json.dumps(
                        {
                            "action": item.action,
                            "hash": expected,
                            "version": item.next_version or 1,
                        },
                        sort_keys=True,
                    ),
                )
                items[index] = replace(item, status=SYNC_ITEM_DONE)
            else:
                detail = message.payload.get("detail")
                items[index] = replace(
                    item,
                    status=SYNC_ITEM_FAILED,
                    detail=str(detail or "transfer failed")[:500],
                )

        remaining = sum(1 for entry in items if entry.status == SYNC_ITEM_APPROVED)
        new_status = SYNC_PLAN_DONE if remaining == 0 else SYNC_PLAN_APPLYING
        self.manager.db.update_sync_plan(
            plan_id, new_status, [entry.to_dict() for entry in items]
        )
        return self._result_message(
            pair_id,
            plan_id,
            new_status,
            remaining=remaining,
            item=items[index].to_dict(),
        )

    def check_upload_destination(
        self, pair_id: str, peer_id: str, root: str, rel_path: str
    ) -> None:
        """Reject a sync upload if the desktop destination changed after preview."""
        plan = self.manager.db.active_sync_plan(pair_id, peer_id)
        if plan is None:
            return
        for raw in plan["items"]:
            item = SyncPlanItem.from_dict(raw)
            if item.rel_path != rel_path:
                continue
            if item.action != SYNC_ACTION_UPLOAD or item.status != SYNC_ITEM_APPROVED:
                return
            destination = safe_join(root, rel_path)
            if item.desktop.exists:
                if (
                    not destination.is_file()
                    or sha256_file(destination) != item.desktop.sha256
                ):
                    raise SyncSessionError(
                        "desktop file changed since the sync preview; request a new preview"
                    )
            elif destination.exists():
                raise SyncSessionError(
                    "desktop file appeared since the sync preview; request a new preview"
                )
            return

    def _prune(self, peer_id: str) -> None:
        cutoff = time.monotonic() - SYNC_MANIFEST_TTL_SECONDS
        for key, buffer in list(self._manifests.items()):
            if key[0] == peer_id and buffer.created < cutoff:
                self._manifests.pop(key, None)

    # ------------------------------------------------------------------ cancel
    def _cancel(self, message: Message, peer_id: str) -> Message:
        plan_id = message.payload.get("plan_id")
        if not is_valid_session_id(plan_id):
            raise SyncSessionError("invalid plan id")
        plan = self.manager.db.get_sync_plan(str(plan_id))
        if plan is None:
            raise SyncSessionError("unknown plan")
        if plan["peer_id"] != peer_id:
            raise SyncSessionError("plan belongs to a different device")
        self.manager.db.update_sync_plan_status(str(plan_id), SYNC_PLAN_CANCELLED)
        return make_message(
            MSG_SYNC_RESULT,
            self.manager.device_id,
            message.pair_id,
            {"plan_id": str(plan_id), "status": SYNC_PLAN_CANCELLED},
        )
