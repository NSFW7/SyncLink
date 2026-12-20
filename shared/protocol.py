"""Wire-format helpers for SyncLink synchronization messages.

The future Android application MUST produce and consume these exact JSON
structures.  See ``docs/SYNC_PROTOCOL.md`` for the versioning rules.  This module
has no dependency on Qt or on the desktop engine, so it can be vendored into the
Android Python layer (or reimplemented in Kotlin using the same field names).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from .constants import PROTOCOL_VERSION
from .models import Conflict, FileInfo, utc_now_iso


class MessageType(str, Enum):
    """Supported message types in protocol version 1."""

    SNAPSHOT = "snapshot"
    DELTA = "delta"
    TRANSFER = "transfer"
    CONFLICT = "conflict"
    RESOLUTION = "resolution"
    TOMBSTONE = "tombstone"
    ACK = "ack"
    HELLO = "hello"
    HELLO_ACK = "hello_ack"
    PAIR_REQUEST = "pair_request"
    PAIR_APPROVE = "pair_approve"
    AUTH = "auth"
    AUTH_ACK = "auth_ack"
    INVENTORY_REQUEST = "inventory_request"
    INVENTORY = "inventory"
    PAIR_LIST = "pair_list"
    FILE_REQUEST = "file_request"
    FILE_CHUNK = "file_chunk"
    FILE_PUT = "file_put"
    FILE_ACK = "file_ack"
    FILE_COPY = "file_copy"
    FILE_CANCEL = "file_cancel"
    QUARANTINE = "quarantine"
    PING = "ping"
    PONG = "pong"
    GOODBYE = "goodbye"
    ERROR = "error"
    SYNC_MANIFEST = "sync_manifest"
    SYNC_MANIFEST_ACK = "sync_manifest_ack"
    SYNC_PLAN = "sync_plan"
    SYNC_INVITE = "sync_invite"
    SYNC_APPLY = "sync_apply"
    SYNC_ITEM_ACK = "sync_item_ack"
    SYNC_RESULT = "sync_result"
    SYNC_CANCEL = "sync_cancel"


@dataclass
class Message:
    """Envelope for every synchronisation message."""

    type: str
    sender: str
    pair_id: str
    device_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    protocol_version: int = PROTOCOL_VERSION
    created_at: str = field(default_factory=utc_now_iso)
    message_id: str = ""

    def __post_init__(self) -> None:
        if not self.message_id:
            self.message_id = f"{self.device_id}-{self.created_at}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def decode_message(raw: str | bytes | dict[str, Any]) -> Message:
    """Decode and validate a message envelope.

    Raises ``ValueError`` for unknown versions or missing required fields.
    """
    data = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else dict(raw)
    if not isinstance(data, dict):
        raise ValueError("message must be an object")
    version = int(data.get("protocol_version", 0))
    if version != PROTOCOL_VERSION:
        raise ValueError(f"unsupported protocol version: {version}")
    for key in ("type", "sender", "device_id", "pair_id"):
        if not data.get(key):
            raise ValueError(f"missing required field: {key}")
    return Message(
        type=str(data["type"]),
        sender=str(data["sender"]),
        device_id=str(data["device_id"]),
        pair_id=str(data["pair_id"]),
        payload=dict(data.get("payload") or {}),
        protocol_version=version,
        created_at=str(data.get("created_at") or utc_now_iso()),
        message_id=str(data.get("message_id") or ""),
    )


def make_snapshot_message(device_id: str, pair_id: str, files: list[FileInfo]) -> Message:
    """Build a full file inventory message."""
    return Message(
        type=MessageType.SNAPSHOT.value,
        sender=device_id,
        device_id=device_id,
        pair_id=pair_id,
        payload={"files": [file.to_dict() for file in files]},
    )


def make_delta_message(
    device_id: str,
    pair_id: str,
    rel_path: str,
    sha256: str,
    size: int,
    version: int,
    ancestor_hash: str | None,
) -> Message:
    """Build a single file change announcement."""
    return Message(
        type=MessageType.DELTA.value,
        sender=device_id,
        device_id=device_id,
        pair_id=pair_id,
        payload={
            "rel_path": rel_path,
            "sha256": sha256,
            "size": size,
            "version": version,
            "ancestor_hash": ancestor_hash,
        },
    )


def make_conflict_message(device_id: str, pair_id: str, conflict: Conflict) -> Message:
    """Build a conflict announcement (never an overwrite instruction)."""
    return Message(
        type=MessageType.CONFLICT.value,
        sender=device_id,
        device_id=device_id,
        pair_id=pair_id,
        payload={"conflict": conflict.to_dict()},
    )


def make_resolution_message(
    device_id: str, pair_id: str, conflict_id: str, action: str, **extra: Any
) -> Message:
    """Build a user resolution message (keep_laptop/keep_other/keep_both/rename)."""
    return Message(
        type=MessageType.RESOLUTION.value,
        sender=device_id,
        device_id=device_id,
        pair_id=pair_id,
        payload={"conflict_id": conflict_id, "action": action, **extra},
    )


def make_tombstone_message(
    device_id: str, pair_id: str, rel_path: str, sha256: str | None, deleted_at: str
) -> Message:
    """Build a deletion tombstone announcement."""
    return Message(
        type=MessageType.TOMBSTONE.value,
        sender=device_id,
        device_id=device_id,
        pair_id=pair_id,
        payload={
            "rel_path": rel_path,
            "sha256": sha256,
            "deleted_at": deleted_at,
        },
    )


def make_message(
    message_type: str,
    device_id: str,
    pair_id: str,
    payload: dict[str, Any] | None = None,
    sender: str | None = None,
) -> Message:
    """Build any protocol message (used by the network transport layer)."""
    return Message(
        type=str(message_type),
        sender=sender or device_id,
        device_id=device_id,
        pair_id=pair_id,
        payload=dict(payload or {}),
    )


__all__ = [
    "Message",
    "make_message",
    "MessageType",
    "decode_message",
    "make_conflict_message",
    "make_delta_message",
    "make_resolution_message",
    "make_snapshot_message",
    "make_tombstone_message",
]
