"""Lightweight, Qt-independent file system watcher.

The watcher compares cheap directory signatures (relative path, size and
mtime) rather than hashing every file.  It only announces that a folder pair
should be re-synced; the engine still performs hash-based detection and makes
all safety decisions.  A debounce prevents a save operation from triggering
several sync runs.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from shared.constants import SYNC_DIR_NAME, TEMP_PREFIX


class FileWatcher:
    """Poll registered roots and notify when their contents change."""

    def __init__(self, engine: Any, interval: float = 5.0, debounce: float = 1.0) -> None:
        self.engine = engine
        self.interval = max(0.5, float(interval))
        self.debounce = max(0.0, float(debounce))
        self._snapshot: dict[tuple[str, str], tuple[tuple[str, int, int], ...]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._callback: Callable[[list[str]], None] | None = None

    @staticmethod
    def _signature(root: str) -> tuple[tuple[str, int, int], ...]:
        base = Path(root)
        if not base.is_dir():
            return ()
        entries: list[tuple[str, int, int]] = []
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False, topdown=True):
            dirnames[:] = [
                name
                for name in dirnames
                if name != SYNC_DIR_NAME
                and not name.startswith(TEMP_PREFIX)
                and not (Path(dirpath) / name).is_symlink()
            ]
            current = Path(dirpath)
            for filename in filenames:
                if filename.startswith(TEMP_PREFIX):
                    continue
                full = current / filename
                try:
                    if full.is_symlink() or not full.is_file():
                        continue
                    stat = full.stat()
                except OSError:
                    continue
                entries.append(
                    (full.relative_to(base).as_posix(), stat.st_size, stat.st_mtime_ns)
                )
        return tuple(sorted(entries))

    def take_snapshot(self) -> dict[tuple[str, str], tuple[tuple[str, int, int], ...]]:
        """Capture the current state of all registered roots."""
        result: dict[tuple[str, str], tuple[tuple[str, int, int], ...]] = {}
        for pair in self.engine.list_pairs():
            result[(pair.id, "laptop")] = self._signature(pair.laptop_root)
            result[(pair.id, "other")] = self._signature(pair.other_root)
        return result

    def poll_once(self) -> list[str]:
        """Return ids of folder pairs whose contents changed since last poll."""
        current = self.take_snapshot()
        previous = self._snapshot
        self._snapshot = current
        changed: set[str] = set()
        for key, signature in current.items():
            if key not in previous or previous[key] != signature:
                changed.add(key[0])
        return sorted(changed)

    def start(self, callback: Callable[[list[str]], None]) -> None:
        """Start polling in a daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._callback = callback
        self._snapshot = self.take_snapshot()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="synclink-watcher", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            changed = self.poll_once()
            if changed and self.debounce:
                time.sleep(self.debounce)
                changed = self.poll_once()
            if changed and self._callback is not None:
                try:
                    self._callback(changed)
                except Exception:
                    pass

    def stop(self) -> None:
        """Stop polling and join the thread."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=self.interval + 2)
        self._thread = None
