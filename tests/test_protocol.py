"""Tests for the shared, transport-agnostic sync protocol structures."""

from __future__ import annotations

import json

import pytest

from shared.constants import PROTOCOL_VERSION
from shared.models import FileInfo
from shared.protocol import (
    MessageType,
    decode_message,
    make_conflict_message,
    make_delta_message,
    make_snapshot_message,
)


def test_message_roundtrip():
    files = [FileInfo("docs/a.txt", 7, 123456789, "a" * 64)]
    message = make_snapshot_message("phone-1", "pair-1", files)
    decoded = decode_message(message.to_json())
    assert decoded.type == MessageType.SNAPSHOT.value
    assert decoded.protocol_version == PROTOCOL_VERSION
    assert decoded.payload["files"][0]["rel_path"] == "docs/a.txt"
    assert decoded.payload["files"][0]["sha256"] == "a" * 64
    assert decode_message(decoded.to_dict()).message_id == decoded.message_id


def test_delta_and_conflict_messages():
    delta = make_delta_message("laptop", "pair-1", "a.txt", "b" * 64, 12, 2, "c" * 64)
    assert decode_message(delta.to_json()).payload["version"] == 2
    message = make_conflict_message(
        "laptop",
        "pair-1",
        type("C", (), {"to_dict": lambda self: {"id": "conflict-1"}})(),
    )
    assert decode_message(message.to_json()).payload["conflict"]["id"] == "conflict-1"


def test_unknown_protocol_version_is_rejected():
    raw = json.dumps(
        {
            "type": "snapshot",
            "sender": "phone",
            "device_id": "phone",
            "pair_id": "pair",
            "protocol_version": 99,
            "payload": {},
        }
    )
    with pytest.raises(ValueError, match="unsupported protocol version"):
        decode_message(raw)
