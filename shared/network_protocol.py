"""Transport-independent framing and device metadata for SyncLink networking.

The frame codec is pure standard library so the Android client can reimplement
it directly.  Every frame is a 4-byte big-endian length followed by a UTF-8 JSON
object.  After pairing, the JSON bytes are encrypted with AES-GCM by the desktop
transport layer; the codec itself stays encryption-agnostic.
"""

from __future__ import annotations

import json
import socket
import struct
from dataclasses import dataclass, field
from typing import Any

from .constants import MAX_FRAME_BYTES, PROTOCOL_VERSION
from .models import FileInfo, utc_now_iso


@dataclass(frozen=True)
class DeviceInfo:
    """Identity advertised over discovery and during the handshake."""

    device_id: str
    name: str
    port: int
    protocol_version: int = PROTOCOL_VERSION
    public_key: str = ""
    address: str = ""
    last_seen: str = field(default_factory=utc_now_iso)
    capabilities: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "port": int(self.port),
            "protocol_version": int(self.protocol_version),
            "public_key": self.public_key,
            "address": self.address,
            "last_seen": self.last_seen,
            "capabilities": list(self.capabilities),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DeviceInfo":
        raw_capabilities = data.get("capabilities")
        capabilities = (
            tuple(str(item) for item in raw_capabilities if isinstance(item, str))
            if isinstance(raw_capabilities, list)
            else ()
        )
        return cls(
            device_id=str(data.get("device_id", "")),
            name=str(data.get("name", "Unknown device")),
            port=int(data.get("port") or 0),
            protocol_version=int(data.get("protocol_version") or 0),
            public_key=str(data.get("public_key", "")),
            address=str(data.get("address", "")),
            last_seen=str(data.get("last_seen") or utc_now_iso()),
            capabilities=capabilities,
        )


def pack_frame(obj: dict[str, Any]) -> bytes:
    """Encode one length-prefixed JSON frame."""
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError(f"frame too large: {len(raw)} bytes")
    return struct.pack(">I", len(raw)) + raw


def unpack_frame(raw: bytes) -> dict[str, Any]:
    """Decode a JSON frame body with a size guard."""
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError("frame exceeds maximum size")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("frame must be a JSON object")
    return data


def read_exact(sock: socket.socket, count: int) -> bytes:
    """Read exactly ``count`` bytes or raise ConnectionError."""
    chunks: list[bytes] = []
    remaining = count
    while remaining:
        block = sock.recv(min(remaining, 64 * 1024))
        if not block:
            raise ConnectionError("peer closed the connection")
        chunks.append(block)
        remaining -= len(block)
    return b"".join(chunks)


def read_frame(sock: socket.socket) -> dict[str, Any]:
    """Read one frame from a socket with a hard size limit."""
    header = read_exact(sock, 4)
    (size,) = struct.unpack(">I", header)
    if size == 0 or size > MAX_FRAME_BYTES:
        raise ValueError(f"invalid frame size: {size}")
    return unpack_frame(read_exact(sock, size))


def write_frame(sock: socket.socket, obj: dict[str, Any]) -> None:
    """Write one frame to a socket."""
    sock.sendall(pack_frame(obj))


def inventory_payload(pair_id: str, files: dict[str, FileInfo]) -> dict[str, Any]:
    """Build an inventory payload from a local scan."""
    return {
        "pair_id": pair_id,
        "files": [info.to_dict() for info in files.values()],
    }


def files_from_payload(payload: dict[str, Any]) -> dict[str, FileInfo]:
    """Parse an inventory payload into FileInfo objects keyed by rel_path."""
    result: dict[str, FileInfo] = {}
    for item in payload.get("files") or []:
        info = FileInfo.from_dict(item)
        result[info.rel_path] = info
    return result
