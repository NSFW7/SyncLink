"""Verified, journalled file transfers with interruption recovery.

Every transfer is recorded before the first byte is copied.  A crash leaves an
``inflight`` row and a temporary file; :meth:`TransferService.recover_interrupted`
cleans those up so the next sync re-evaluates the file from scratch instead of
assuming it succeeded.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from shared.constants import TEMP_PREFIX

from .file_safety import (
    HashMismatchError,
    assert_no_symlink,
    cleanup_temp,
    copy_verified,
    install_verified,
    prepare_temp_path,
    safe_join,
    safe_quarantine,
)
from .hashing import sha256_file


class TransferService:
    """Perform hash-verified transfers and recover interrupted ones."""

    def __init__(self, db: Any, logger: Any | None = None) -> None:
        self.db = db
        self.logger = logger

    def transfer(
        self,
        pair_id: str,
        src_root: str | Path,
        src_rel: str,
        dst_root: str | Path,
        dst_rel: str,
        expected_hash: str,
        src_side: str = "laptop",
        dst_side: str = "other",
    ) -> str:
        """Copy one file locally or over the network with verified staging."""
        src_remote = bool(getattr(src_root, "is_remote", False))
        dst_remote = bool(getattr(dst_root, "is_remote", False))
        if src_remote and dst_remote:
            if src_root is not dst_root or not hasattr(src_root, "self_copy"):
                raise ValueError("remote-to-remote transfers require the same peer")
            transfer_id = self.db.add_transfer(
                pair_id, src_rel, src_side, dst_side, expected_hash, None, dst_rel=dst_rel
            )
            try:
                digest = src_root.self_copy(src_rel, dst_rel, expected_hash)
                self.db.finish_transfer(transfer_id)
                return digest
            except Exception as exc:
                self.db.fail_transfer(transfer_id, str(exc))
                raise
        if dst_remote:
            return self._upload(src_root, dst_root, pair_id, src_rel, dst_rel,
                                expected_hash, src_side, dst_side)
        if src_remote:
            return self._download(src_root, dst_root, pair_id, src_rel, dst_rel,
                                  expected_hash, src_side, dst_side)
        source = safe_join(src_root, src_rel)
        destination = safe_join(dst_root, dst_rel)
        assert_no_symlink(source, Path(src_root).resolve())
        assert_no_symlink(destination.parent, Path(dst_root).resolve())
        if source == destination:
            raise ValueError("source and destination are the same file")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_path = prepare_temp_path(destination)
        transfer_id = self.db.add_transfer(
            pair_id,
            src_rel,
            src_side,
            dst_side,
            expected_hash,
            str(temp_path),
            dst_rel=dst_rel,
        )
        try:
            actual = copy_verified(source, temp_path, destination, expected_hash, self.logger)
            self.db.finish_transfer(transfer_id)
            return actual
        except Exception as exc:
            self.db.fail_transfer(transfer_id, str(exc))
            cleanup_temp(temp_path)
            if self.logger is not None:
                self.logger.error("Transfer failed %s -> %s: %s", source, destination, exc)
            raise

    def _upload(
        self,
        src_root: str | Path,
        dst_root: Any,
        pair_id: str,
        src_rel: str,
        dst_rel: str,
        expected_hash: str,
        src_side: str,
        dst_side: str,
    ) -> str:
        source = safe_join(src_root, src_rel)
        assert_no_symlink(source, Path(src_root).resolve())
        if not source.is_file():
            raise FileNotFoundError(f"missing upload source: {source}")
        actual = sha256_file(source)
        if actual != expected_hash:
            raise HashMismatchError("source changed before network upload")
        transfer_id = self.db.add_transfer(
            pair_id, src_rel, src_side, dst_side, expected_hash, None, dst_rel=dst_rel
        )
        try:
            digest = dst_root.upload(source, dst_rel, actual)
            if digest != actual:
                raise HashMismatchError("peer verified a different hash")
            self.db.finish_transfer(transfer_id)
            return digest
        except Exception as exc:
            self.db.fail_transfer(transfer_id, str(exc))
            if self.logger is not None:
                self.logger.error("Network upload failed for %s: %s", src_rel, exc)
            raise

    def _download(
        self,
        src_root: Any,
        dst_root: str | Path,
        pair_id: str,
        src_rel: str,
        dst_rel: str,
        expected_hash: str,
        src_side: str,
        dst_side: str,
    ) -> str:
        destination = safe_join(dst_root, dst_rel)
        assert_no_symlink(destination.parent, Path(dst_root).resolve())
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_path = prepare_temp_path(destination)
        transfer_id = self.db.add_transfer(
            pair_id, src_rel, src_side, dst_side, expected_hash, str(temp_path), dst_rel=dst_rel
        )
        try:
            digest = src_root.download(src_rel, expected_hash, temp_path)
            install_verified(temp_path, destination, expected_hash, self.logger)
            self.db.finish_transfer(transfer_id)
            return digest
        except Exception as exc:
            self.db.fail_transfer(transfer_id, str(exc))
            cleanup_temp(temp_path)
            if self.logger is not None:
                self.logger.error("Network download failed for %s: %s", src_rel, exc)
            raise

    def restore_from_survivor(
        self,
        pair_id: str,
        survivor_root: str | Path,
        missing_root: str | Path,
        rel_path: str,
        expected_hash: str,
        survivor_side: str,
    ) -> str:
        """Recreate a file that was deleted on one side from the surviving copy."""
        missing_side = "other" if survivor_side == "laptop" else "laptop"
        return self.transfer(
            pair_id,
            survivor_root,
            rel_path,
            missing_root,
            rel_path,
            expected_hash,
            src_side=survivor_side,
            dst_side=missing_side,
        )

    def preserve_destination(self, root: str | Path, rel_path: str) -> None:
        """Quarantine an existing destination before a conflict overwrite."""
        if safe_join(root, rel_path).exists():
            safe_quarantine(root, rel_path, self.logger)

    def recover_interrupted(self) -> int:
        """Remove stale temporary files and mark interrupted transfers as failed."""
        recovered = 0
        for row in self.db.inflight_transfers():
            cleanup_temp(row.get("temp_path"))
            self.db.fail_transfer(row["id"], "interrupted by application restart or crash")
            recovered += 1
            if self.logger is not None:
                self.logger.warning(
                    "Recovered interrupted transfer %s (%s -> %s)",
                    row["id"],
                    row.get("rel_path"),
                    row.get("dst_rel"),
                )
        for pair in self.db.list_pairs():
            for root in (pair.laptop_root, pair.other_root):
                base = Path(root)
                if not base.is_dir():
                    continue
                cutoff = time.time() - 300
                for candidate in base.rglob(f"{TEMP_PREFIX}*"):
                    try:
                        if candidate.is_file() and candidate.stat().st_mtime < cutoff:
                            cleanup_temp(candidate)
                    except OSError:
                        continue
        return recovered
