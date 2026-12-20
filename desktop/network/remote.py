"""Adapter that presents a remote peer folder as an engine 'other' root."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from shared.models import FileInfo


class RemoteRoot:
    """Duck-typed sync root backed by an authenticated network connection.

    The existing engine only needs scan/inspect/transfer/quarantine behaviour
    from a root, so this adapter lets network sync reuse all conflict, version,
    tombstone and recovery logic without a second engine.
    """

    is_remote = True

    def __init__(
        self,
        manager: Any,
        peer_id: str,
        local_pair_id: str,
        remote_pair_id: str,
        pair_name: str = "",
    ) -> None:
        self.manager = manager
        self.peer_id = peer_id
        self.local_pair_id = local_pair_id
        self.remote_pair_id = remote_pair_id
        self.pair_name = pair_name
        self._snapshot: dict[str, FileInfo] | None = None

    def __str__(self) -> str:
        return f"remote://{self.peer_id}/{self.remote_pair_id}"

    def _connection(self):
        return self.manager.connection(self.peer_id)

    def invalidate(self) -> None:
        self._snapshot = None

    def scan(self) -> dict[str, FileInfo]:
        result = self._connection().inventory(self.remote_pair_id, self.pair_name)
        self.remote_pair_id = str(result.get("pair_id") or self.remote_pair_id)
        if self.manager.db.get_remote_binding(self.local_pair_id) is None:
            self.manager.bind_pair(self.local_pair_id, self.remote_pair_id, self.peer_id)
        self._snapshot = result["files"]
        return dict(self._snapshot)

    def inspect(self, rel_path: str) -> FileInfo | None:
        if self._snapshot is None:
            self.scan()
        return self._snapshot.get(rel_path) if self._snapshot else None

    def exists(self, rel_path: str) -> bool:
        return self.inspect(rel_path) is not None

    def upload(self, source: Path, rel_path: str, expected_hash: str) -> str:
        transfer_id = uuid.uuid4().hex
        digest = self._connection().upload(
            self.remote_pair_id, source, rel_path, expected_hash, transfer_id, self.pair_name
        )
        self.invalidate()
        return digest

    def download(self, rel_path: str, expected_hash: str, temp_path: Path) -> str:
        transfer_id = uuid.uuid4().hex
        digest = self._connection().download(
            self.remote_pair_id, rel_path, expected_hash, transfer_id, temp_path, self.pair_name
        )
        self.invalidate()
        return digest

    def self_copy(self, rel_path: str, target_rel: str, expected_hash: str) -> str:
        digest = self._connection().copy(
            self.remote_pair_id, rel_path, target_rel, expected_hash, self.pair_name
        )
        self.invalidate()
        return digest

    def quarantine(self, rel_path: str) -> None:
        self._connection().quarantine(self.remote_pair_id, rel_path, self.pair_name)
        self.invalidate()
