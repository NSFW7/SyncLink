"""Path validation, safe copying and atomic file replacement.

Safety rules enforced here:

* relative paths must stay inside their sync root (no ``..``, no absolute paths,
  no Windows drive prefixes, no NUL bytes, no reserved device names);
* symlinked files and symlinked parent directories are never followed;
* transfers are written to a temporary file in the destination directory and
  only moved into place after the SHA-256 of the temporary file matches the
  source hash;
* replacement uses ``os.replace`` (atomic on Windows and POSIX);
* deletion means moving a file into a quarantine directory, never unlinking it.
"""

from __future__ import annotations

import os
import re
import shutil
import time
import tempfile
import uuid
from pathlib import Path
from typing import Any

from shared.constants import (
    CHUNK_SIZE,
    QUARANTINE_DIR_NAME,
    SYNC_DIR_NAME,
    TEMP_PREFIX,
)

from .hashing import sha256_file


class SyncSafetyError(Exception):
    """Base class for safety violations and failed transfers."""


class PathValidationError(SyncSafetyError):
    """A path escaped its root or used a forbidden construct."""


class SymlinkError(SyncSafetyError):
    """A symlink was encountered in a synced tree."""


class HashMismatchError(SyncSafetyError):
    """Copied bytes did not match the expected SHA-256 digest."""


class RemoteFileHandle:
    """Path-like handle for a file on an authenticated remote peer."""

    def __init__(self, root: Any, rel_path: str) -> None:
        self.root = root
        self.rel_path = rel_path

    @property
    def parent(self) -> "RemoteFileHandle":
        return self

    @property
    def name(self) -> str:
        return Path(self.rel_path).name

    def exists(self) -> bool:
        return bool(self.root.exists(self.rel_path))

    def is_file(self) -> bool:
        return self.exists()

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, RemoteFileHandle)
            and self.root is other.root
            and self.rel_path == other.rel_path
        )

    def __str__(self) -> str:
        return f"{self.root}/{self.rel_path}"


_RESERVED_WINDOWS_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
_UNSAFE_CHARS = re.compile(r"[\x00-\x1f]")


def validate_relative_path(rel_path: str) -> str:
    """Normalise and validate a repository-relative path.

    Returns a POSIX-style relative path.  Raises ``PathValidationError`` when
    the input could escape the sync root or is not portable to Windows.
    """
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise PathValidationError("empty relative path")
    if "\\" in rel_path:
        raise PathValidationError("backslashes are not allowed in synced paths")
    if "\x00" in rel_path or _UNSAFE_CHARS.search(rel_path):
        raise PathValidationError("control characters in path")
    if _DRIVE_PREFIX.match(rel_path):
        raise PathValidationError("drive prefixes are not allowed")
    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise PathValidationError("absolute paths are not allowed")
    parts = candidate.parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise PathValidationError("path contains an empty, '.' or '..' component")
    if parts[0] == SYNC_DIR_NAME:
        raise PathValidationError("internal sync directory is not transferable")
    for part in parts:
        if part != part.strip() or part.endswith("."):
            raise PathValidationError("path component has trailing or leading whitespace/dot")
        if part.split(".")[0].lower() in _RESERVED_WINDOWS_NAMES:
            raise PathValidationError(f"reserved Windows name: {part}")
    return candidate.as_posix()


def safe_join(root: Any, rel_path: str) -> Any:
    """Join a validated relative path onto a local or remote root."""
    validated = validate_relative_path(rel_path)
    if getattr(root, "is_remote", False):
        return RemoteFileHandle(root, validated)
    base = Path(root).resolve()
    target = (base / validated).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise PathValidationError(f"path escapes sync root: {rel_path!r}") from exc
    return target


def assert_no_symlink(path: Any, root: Any | None = None) -> None:
    """Reject a symlink at ``path`` or in any parent up to ``root``."""
    if isinstance(path, RemoteFileHandle):
        return
    current = path
    stop = root.resolve() if root is not None else None
    while True:
        if current.is_symlink():
            raise SymlinkError(f"symlink is not allowed: {current}")
        if stop is not None and current == stop:
            break
        if current.parent == current:
            break
        current = current.parent


def scan_tree(root: str | Path, logger: Any | None = None) -> dict[str, Any]:
    """Hash and inventory every regular file under ``root``.

    ``.synclink`` internals, temporary transfer files and symlinks are skipped.
    The returned mapping is keyed by POSIX relative paths; values are
    :class:`shared.models.FileInfo` objects (imported lazily to avoid a cycle).
    """
    from shared.models import FileInfo

    if getattr(root, "is_remote", False):
        return dict(root.scan())
    base = Path(root).resolve()
    if not base.is_dir():
        return {}
    found: dict[str, FileInfo] = {}
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False, topdown=True):
        current = Path(dirpath)
        kept_dirs: list[str] = []
        for name in dirnames:
            if name == SYNC_DIR_NAME or name.startswith(TEMP_PREFIX):
                continue
            if (current / name).is_symlink():
                if logger is not None:
                    logger.warning("Skipping symlinked directory: %s", current / name)
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for filename in filenames:
            if filename == SYNC_DIR_NAME or filename.startswith(TEMP_PREFIX):
                continue
            full = current / filename
            try:
                assert_no_symlink(full, base)
                if not full.is_file():
                    continue
                rel = full.relative_to(base).as_posix()
                validate_relative_path(rel)
                stat = full.stat()
                digest = sha256_file(full)
            except (SyncSafetyError, OSError) as exc:
                if logger is not None:
                    logger.warning("Skipping unsafe/unreadable file %s: %s", full, exc)
                continue
            found[rel] = FileInfo(
                rel_path=rel,
                size=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                sha256=digest,
            )
    return found


def inspect_file(root: str | Path, rel_path: str, logger: Any | None = None) -> Any | None:
    """Return a hashed FileInfo for one relative path, or ``None`` if absent/unsafe."""
    from shared.models import FileInfo

    if getattr(root, "is_remote", False):
        return root.inspect(rel_path)
    try:
        target = safe_join(root, rel_path)
        assert_no_symlink(target, Path(root).resolve())
        if not target.is_file():
            return None
        stat = target.stat()
        return FileInfo(
            rel_path=validate_relative_path(rel_path),
            size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            sha256=sha256_file(target),
        )
    except (SyncSafetyError, OSError) as exc:
        if logger is not None:
            logger.warning("Cannot inspect %s: %s", rel_path, exc)
        return None


def prepare_temp_path(destination: str | Path) -> Path:
    """Create a unique temporary file beside ``destination``."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=str(destination.parent))
    os.close(fd)
    return Path(name)


def atomic_replace(source: str | Path, destination: str | Path) -> None:
    """Replace a file, retrying briefly for Windows file-sharing locks."""
    attempts = 6
    delay = 0.05
    for attempt in range(attempts):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.5)


def copy_verified(
    source: str | Path,
    temp_path: str | Path,
    destination: str | Path,
    expected_hash: str,
    logger: Any | None = None,
) -> str:
    """Copy ``source`` into ``temp_path``, verify it, then atomically replace ``destination``.

    The destination is never touched unless the streamed SHA-256 equals
    ``expected_hash``.  On any failure the temporary file is removed.
    """
    source_path = Path(source)
    temp_file = Path(temp_path)
    dest_path = Path(destination)
    try:
        import hashlib

        digest = hashlib.sha256()
        with source_path.open("rb") as src, temp_file.open("wb") as dst:
            for block in iter(lambda: src.read(CHUNK_SIZE), b""):
                digest.update(block)
                dst.write(block)
            dst.flush()
            os.fsync(dst.fileno())
        actual = digest.hexdigest()
        if actual != expected_hash:
            raise HashMismatchError(
                f"hash mismatch for {source_path.name}: expected {expected_hash}, got {actual}"
            )
        try:
            shutil.copystat(source_path, temp_file)
        except OSError:
            pass
        atomic_replace(temp_file, dest_path)
        if logger is not None:
            logger.info("Verified and installed %s -> %s (%s)", source_path, dest_path, actual[:12])
        return actual
    except Exception:
        try:
            temp_file.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def cleanup_temp(path: str | Path | None) -> None:
    """Best-effort removal of a leftover temporary transfer file."""
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def remove_empty_parents(root: str | Path, rel_path: str) -> None:
    """Remove directories left empty by a deletion, stopping at the root."""
    base = Path(root).resolve()
    current = (base / rel_path).parent
    while current != base and current.is_relative_to(base):
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def quarantine_path(root: str | Path, rel_path: str) -> Path:
    """Return a unique quarantine destination inside ``root/.synclink``."""
    safe_join(root, rel_path)
    name = Path(rel_path).name
    folder = Path(root).resolve() / SYNC_DIR_NAME / QUARANTINE_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{uuid.uuid4().hex}_{name}"


def install_verified(
    temp_path: str | Path,
    destination: str | Path,
    expected_hash: str,
    logger: Any | None = None,
) -> str:
    """Verify a fully received temporary file, then atomically install it."""
    temp = Path(temp_path)
    actual = sha256_file(temp)
    if actual != expected_hash:
        raise HashMismatchError(
            f"staged file hash mismatch: expected {expected_hash}, got {actual}"
        )
    try:
        atomic_replace(temp, destination)
    except Exception:
        cleanup_temp(temp)
        raise
    if logger is not None:
        logger.info("Installed verified file %s (%s)", destination, actual[:12])
    return actual


def safe_quarantine(root: Any, rel_path: str, logger: Any | None = None) -> Any:
    """Move a synced file into quarantine instead of permanently deleting it."""
    if getattr(root, "is_remote", False):
        root.quarantine(rel_path)
        return None
    source = safe_join(root, rel_path)
    assert_no_symlink(source, Path(root).resolve())
    target = quarantine_path(root, rel_path)
    if source.is_file():
        shutil.move(str(source), str(target))
        remove_empty_parents(root, rel_path)
        if logger is not None:
            logger.info("Quarantined %s -> %s", source, target)
    return target
