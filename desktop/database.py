"""SQLite persistence for SyncLink metadata.

The database stores everything needed to survive a restart: folder pairs, file
versions and common ancestors, pending changes, unresolved conflicts, deletion
tombstones, transfer journal entries, history and settings.  All access is
serialised by a lock because the Qt worker thread and the UI thread share one
engine instance.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from shared.constants import (
    CONFLICT_POLICIES,
    DEFAULT_PORT,
    MAX_FOLDERS,
    POLICY_ASK,
    STATUS_IDLE,
    SYNC_PLAN_EXPIRED,
    SYNC_PLAN_SUPERSEDED,
)
from shared.models import (
    ChangeRecord,
    Conflict,
    FileVersion,
    HistoryEntry,
    Settings,
    SideSnapshot,
    SyncPairInfo,
    Tombstone,
    utc_now_iso,
)


class Database:
    """Thread-safe SQLite store for synchronization metadata."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialise()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            str(self.db_path), timeout=30.0, check_same_thread=False
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            connection.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
        return connection

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            connection = self._connect()
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def _initialise(self) -> None:
        with self._session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key   TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pairs (
                    id           TEXT PRIMARY KEY,
                    name         TEXT NOT NULL,
                    laptop_root  TEXT NOT NULL,
                    other_root   TEXT NOT NULL,
                    paused       INTEGER NOT NULL DEFAULT 0,
                    status       TEXT NOT NULL DEFAULT 'idle',
                    created_at   TEXT NOT NULL,
                    last_sync_at TEXT
                );
                CREATE TABLE IF NOT EXISTS file_state (
                    pair_id          TEXT NOT NULL,
                    rel_path         TEXT NOT NULL,
                    side             TEXT NOT NULL,
                    sha256           TEXT NOT NULL,
                    size             INTEGER NOT NULL,
                    mtime_ns         INTEGER NOT NULL,
                    version          INTEGER NOT NULL DEFAULT 1,
                    ancestor_hash    TEXT,
                    ancestor_version INTEGER NOT NULL DEFAULT 0,
                    deleted_at       TEXT,
                    PRIMARY KEY (pair_id, rel_path, side),
                    FOREIGN KEY (pair_id) REFERENCES pairs(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS conflicts (
                    id              TEXT PRIMARY KEY,
                    pair_id         TEXT NOT NULL,
                    rel_path        TEXT NOT NULL,
                    kind            TEXT NOT NULL,
                    created_at      TEXT NOT NULL,
                    laptop_exists   INTEGER NOT NULL DEFAULT 0,
                    laptop_hash     TEXT,
                    laptop_size     INTEGER,
                    laptop_mtime    TEXT,
                    laptop_version  INTEGER NOT NULL DEFAULT 0,
                    other_exists    INTEGER NOT NULL DEFAULT 0,
                    other_hash      TEXT,
                    other_size      INTEGER,
                    other_mtime     TEXT,
                    other_version   INTEGER NOT NULL DEFAULT 0,
                    ancestor_hash   TEXT,
                    source_device   TEXT NOT NULL DEFAULT 'laptop',
                    details         TEXT NOT NULL DEFAULT '{}',
                    resolved_at     TEXT,
                    resolution      TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_conflicts_open
                    ON conflicts(pair_id, resolved_at);
                CREATE TABLE IF NOT EXISTS tombstones (
                    id          TEXT PRIMARY KEY,
                    pair_id     TEXT NOT NULL,
                    rel_path    TEXT NOT NULL,
                    side        TEXT NOT NULL,
                    sha256      TEXT,
                    size        INTEGER,
                    deleted_at  TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_tombstones_open
                    ON tombstones(pair_id, resolved_at);
                CREATE TABLE IF NOT EXISTS pending_changes (
                    id          TEXT PRIMARY KEY,
                    pair_id     TEXT NOT NULL,
                    rel_path    TEXT NOT NULL,
                    change_type TEXT NOT NULL,
                    side        TEXT NOT NULL,
                    sha256      TEXT,
                    created_at  TEXT NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'pending',
                    UNIQUE (pair_id, rel_path, change_type, status)
                );
                CREATE TABLE IF NOT EXISTS history (
                    id         TEXT PRIMARY KEY,
                    pair_id    TEXT NOT NULL,
                    rel_path   TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    timestamp  TEXT NOT NULL,
                    details    TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_history_time ON history(timestamp DESC);
                CREATE TABLE IF NOT EXISTS devices (
                    device_id   TEXT PRIMARY KEY,
                    name        TEXT NOT NULL,
                    public_key  TEXT NOT NULL,
                    trusted     INTEGER NOT NULL DEFAULT 0,
                    paired_at   TEXT,
                    last_seen   TEXT
                );
                CREATE TABLE IF NOT EXISTS remote_bindings (
                    pair_id       TEXT PRIMARY KEY,
                    peer_id       TEXT NOT NULL,
                    remote_pair_id TEXT NOT NULL,
                    created_at    TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS remote_transfers (
                    id             TEXT PRIMARY KEY,
                    pair_id        TEXT NOT NULL,
                    rel_path       TEXT NOT NULL,
                    expected_hash  TEXT NOT NULL,
                    expected_size  INTEGER NOT NULL DEFAULT 0,
                    temp_path      TEXT NOT NULL,
                    bytes_received INTEGER NOT NULL DEFAULT 0,
                    state          TEXT NOT NULL DEFAULT 'inflight',
                    created_at     TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transfers (
                    id            TEXT PRIMARY KEY,
                    pair_id       TEXT NOT NULL,
                    rel_path      TEXT NOT NULL,
                    dst_rel       TEXT NOT NULL,
                    src_side      TEXT NOT NULL,
                    dst_side      TEXT NOT NULL,
                    expected_hash TEXT NOT NULL,
                    temp_path     TEXT,
                    state         TEXT NOT NULL DEFAULT 'inflight',
                    started_at    TEXT NOT NULL,
                    finished_at   TEXT,
                    error         TEXT
                );
                CREATE TABLE IF NOT EXISTS android_sync_state (
                    pair_id          TEXT NOT NULL,
                    peer_id          TEXT NOT NULL,
                    rel_path         TEXT NOT NULL,
                    side             TEXT NOT NULL,
                    sha256           TEXT NOT NULL,
                    size             INTEGER NOT NULL,
                    mtime_ns         INTEGER NOT NULL,
                    version          INTEGER NOT NULL DEFAULT 1,
                    ancestor_hash    TEXT,
                    ancestor_version INTEGER NOT NULL DEFAULT 0,
                    deleted_at       TEXT,
                    PRIMARY KEY (pair_id, peer_id, rel_path, side),
                    FOREIGN KEY (pair_id) REFERENCES pairs(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS sync_plans (
                    id          TEXT PRIMARY KEY,
                    pair_id     TEXT NOT NULL,
                    peer_id     TEXT NOT NULL,
                    manifest_id TEXT NOT NULL,
                    folder_id   TEXT NOT NULL,
                    folder_name TEXT NOT NULL DEFAULT '',
                    created_at  TEXT NOT NULL,
                    expires_at  TEXT NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'offered',
                    summary     TEXT NOT NULL DEFAULT '{}',
                    items       TEXT NOT NULL DEFAULT '[]',
                    FOREIGN KEY (pair_id) REFERENCES pairs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_sync_plans_pair
                    ON sync_plans(pair_id, peer_id, status);
                """
            )
            columns = {
                str(row[1]) for row in conn.execute("PRAGMA table_info(remote_transfers)").fetchall()
            }
            if columns and "expected_size" not in columns:
                conn.execute(
                    "ALTER TABLE remote_transfers ADD COLUMN expected_size INTEGER NOT NULL DEFAULT 0"
                )
            defaults = Settings()
            for key, value in defaults.to_dict().items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                    (key, json.dumps(value)),
                )
            network_defaults = {
                "device_id": uuid.uuid4().hex,
                "device_name": "SyncLink Device",
                "port": DEFAULT_PORT,
                "discovery_enabled": True,
            }
            for key, value in network_defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                    (key, json.dumps(value)),
                )

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._session() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row is None:
                return default
            try:
                return json.loads(row["value"])
            except (TypeError, ValueError):
                return default

    def set_setting(self, key: str, value: Any) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    def get_settings(self) -> Settings:
        values: dict[str, Any] = {}
        with self._session() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        for row in rows:
            try:
                values[row["key"]] = json.loads(row["value"])
            except (TypeError, ValueError):
                continue
        settings = Settings(**{k: v for k, v in values.items() if k in Settings().__dict__})
        if settings.conflict_policy not in CONFLICT_POLICIES:
            settings = Settings(
                auto_sync=settings.auto_sync,
                conflict_policy=POLICY_ASK,
                startup_minimized=settings.startup_minimized,
                log_level=settings.log_level,
                poll_interval=settings.poll_interval,
                max_folders=MAX_FOLDERS,
            )
        return settings

    def update_settings(self, **changes: Any) -> Settings:
        allowed = set(Settings().__dict__)
        with self._session() as conn:
            for key, value in changes.items():
                if key in allowed:
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value)),
                    )
        return self.get_settings()

    # -------------------------------------------------------------------- pairs
    def add_pair(self, name: str, laptop_root: str, other_root: str) -> SyncPairInfo:
        pair_id = uuid.uuid4().hex
        with self._session() as conn:
            conn.execute(
                "INSERT INTO pairs(id, name, laptop_root, other_root, created_at, status) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (pair_id, name, str(laptop_root), str(other_root), utc_now_iso(), STATUS_IDLE),
            )
        return self.get_pair(pair_id)

    def get_pair(self, pair_id: str) -> SyncPairInfo:
        with self._session() as conn:
            row = conn.execute(
                """
                SELECT p.*,
                       (SELECT COUNT(*) FROM file_state f
                          WHERE f.pair_id = p.id AND f.deleted_at IS NULL) AS file_count,
                       (SELECT COUNT(*) FROM pending_changes c
                          WHERE c.pair_id = p.id AND c.status = 'pending') AS pending_count,
                       (SELECT COUNT(*) FROM conflicts x
                          WHERE x.pair_id = p.id AND x.resolved_at IS NULL) AS conflict_count
                  FROM pairs p WHERE p.id = ?
                """,
                (pair_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown sync pair: {pair_id}")
        return self._pair_from_row(row)

    @staticmethod
    def _pair_from_row(row: sqlite3.Row) -> SyncPairInfo:
        return SyncPairInfo(
            id=row["id"],
            name=row["name"],
            laptop_root=row["laptop_root"],
            other_root=row["other_root"],
            paused=bool(row["paused"]),
            status=row["status"],
            last_sync_at=row["last_sync_at"],
            file_count=int(row["file_count"] or 0),
            pending_count=int(row["pending_count"] or 0),
            conflict_count=int(row["conflict_count"] or 0),
        )

    def list_pairs(self) -> list[SyncPairInfo]:
        with self._session() as conn:
            rows = conn.execute(
                """
                SELECT p.*,
                       (SELECT COUNT(*) FROM file_state f
                          WHERE f.pair_id = p.id AND f.deleted_at IS NULL) AS file_count,
                       (SELECT COUNT(*) FROM pending_changes c
                          WHERE c.pair_id = p.id AND c.status = 'pending') AS pending_count,
                       (SELECT COUNT(*) FROM conflicts x
                          WHERE x.pair_id = p.id AND x.resolved_at IS NULL) AS conflict_count
                  FROM pairs p ORDER BY p.created_at, p.id
                """
            ).fetchall()
        return [self._pair_from_row(row) for row in rows]

    def remove_pair(self, pair_id: str) -> None:
        with self._session() as conn:
            conn.execute("DELETE FROM pairs WHERE id = ?", (pair_id,))

    def set_pair_paused(self, pair_id: str, paused: bool) -> None:
        with self._session() as conn:
            conn.execute("UPDATE pairs SET paused = ? WHERE id = ?", (int(paused), pair_id))

    def set_pair_status(self, pair_id: str, status: str) -> None:
        with self._session() as conn:
            conn.execute("UPDATE pairs SET status = ? WHERE id = ?", (status, pair_id))

    def touch_pair_sync(self, pair_id: str, when: str | None = None) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE pairs SET last_sync_at = ? WHERE id = ?", (when or utc_now_iso(), pair_id)
            )

    def roots_for_pair(self, pair_id: str) -> tuple[str, str]:
        with self._session() as conn:
            row = conn.execute(
                "SELECT laptop_root, other_root FROM pairs WHERE id = ?", (pair_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown sync pair: {pair_id}")
        return row["laptop_root"], row["other_root"]

    # -------------------------------------------------------------- file states
    def get_states(self, pair_id: str) -> dict[tuple[str, str], FileVersion]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM file_state WHERE pair_id = ?", (pair_id,)
            ).fetchall()
        return {
            (row["rel_path"], row["side"]): FileVersion(
                pair_id=row["pair_id"],
                rel_path=row["rel_path"],
                side=row["side"],
                sha256=row["sha256"],
                size=int(row["size"]),
                mtime_ns=int(row["mtime_ns"]),
                version=int(row["version"]),
                ancestor_hash=row["ancestor_hash"],
                ancestor_version=int(row["ancestor_version"] or 0),
                deleted_at=row["deleted_at"],
            )
            for row in rows
        }

    def upsert_state(self, state: FileVersion) -> None:
        with self._session() as conn:
            conn.execute(
                """
                INSERT INTO file_state(pair_id, rel_path, side, sha256, size, mtime_ns,
                                       version, ancestor_hash, ancestor_version, deleted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pair_id, rel_path, side) DO UPDATE SET
                    sha256 = excluded.sha256,
                    size = excluded.size,
                    mtime_ns = excluded.mtime_ns,
                    version = excluded.version,
                    ancestor_hash = excluded.ancestor_hash,
                    ancestor_version = excluded.ancestor_version,
                    deleted_at = excluded.deleted_at
                """,
                (
                    state.pair_id,
                    state.rel_path,
                    state.side,
                    state.sha256,
                    state.size,
                    state.mtime_ns,
                    state.version,
                    state.ancestor_hash,
                    state.ancestor_version,
                    state.deleted_at,
                ),
            )

    def delete_states_for_path(self, pair_id: str, rel_path: str) -> None:
        with self._session() as conn:
            conn.execute(
                "DELETE FROM file_state WHERE pair_id = ? AND rel_path = ?", (pair_id, rel_path)
            )

    # ------------------------------------------------------------ pending work
    def add_pending(
        self,
        pair_id: str,
        rel_path: str,
        change_type: str,
        side: str,
        sha256: str | None = None,
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO pending_changes"
                "(id, pair_id, rel_path, change_type, side, sha256, created_at, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')",
                (uuid.uuid4().hex, pair_id, rel_path, change_type, side, sha256, utc_now_iso()),
            )

    def pending_count(self, pair_id: str | None = None) -> int:
        with self._session() as conn:
            if pair_id:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM pending_changes "
                    "WHERE status = 'pending' AND pair_id = ?",
                    (pair_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM pending_changes WHERE status = 'pending'"
                ).fetchone()
        return int(row["n"])

    def list_pending(self, limit: int = 200) -> list[ChangeRecord]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM pending_changes ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            ChangeRecord(
                id=row["id"],
                pair_id=row["pair_id"],
                rel_path=row["rel_path"],
                change_type=row["change_type"],
                side=row["side"],
                sha256=row["sha256"],
                created_at=row["created_at"],
                status=row["status"],
            )
            for row in rows
        ]

    def resolve_pending(self, pair_id: str, rel_path: str, change_type: str | None = None) -> None:
        with self._session() as conn:
            if change_type:
                conn.execute(
                    "UPDATE pending_changes SET status = 'done' WHERE pair_id = ? "
                    "AND rel_path = ? AND change_type = ? AND status = 'pending'",
                    (pair_id, rel_path, change_type),
                )
            else:
                conn.execute(
                    "UPDATE pending_changes SET status = 'done' WHERE pair_id = ? "
                    "AND rel_path = ? AND status = 'pending'",
                    (pair_id, rel_path),
                )

    # ---------------------------------------------------------------- conflicts
    def add_conflict(self, conflict: Conflict) -> None:
        laptop, other = conflict.laptop, conflict.other
        with self._session() as conn:
            conn.execute(
                """
                INSERT INTO conflicts(id, pair_id, rel_path, kind, created_at,
                    laptop_exists, laptop_hash, laptop_size, laptop_mtime, laptop_version,
                    other_exists, other_hash, other_size, other_mtime, other_version,
                    ancestor_hash, source_device, details)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conflict.id,
                    conflict.pair_id,
                    conflict.rel_path,
                    conflict.kind,
                    conflict.created_at,
                    int(laptop.exists),
                    laptop.sha256,
                    laptop.size,
                    laptop.modified_at,
                    laptop.version,
                    int(other.exists),
                    other.sha256,
                    other.size,
                    other.modified_at,
                    other.version,
                    conflict.ancestor_hash,
                    conflict.source_device,
                    json.dumps(conflict.details, sort_keys=True),
                ),
            )

    @staticmethod
    def _conflict_from_row(row: sqlite3.Row) -> Conflict:
        return Conflict(
            id=row["id"],
            pair_id=row["pair_id"],
            rel_path=row["rel_path"],
            kind=row["kind"],
            created_at=row["created_at"],
            laptop=SideSnapshot(
                device="laptop",
                exists=bool(row["laptop_exists"]),
                sha256=row["laptop_hash"],
                size=row["laptop_size"],
                modified_at=row["laptop_mtime"],
                version=int(row["laptop_version"] or 0),
            ),
            other=SideSnapshot(
                device="other",
                exists=bool(row["other_exists"]),
                sha256=row["other_hash"],
                size=row["other_size"],
                modified_at=row["other_mtime"],
                version=int(row["other_version"] or 0),
            ),
            ancestor_hash=row["ancestor_hash"],
            source_device=row["source_device"],
            resolution=row["resolution"],
            details=json.loads(row["details"] or "{}"),
        )

    def list_conflicts(
        self, open_only: bool = True, pair_id: str | None = None
    ) -> list[Conflict]:
        query = "SELECT * FROM conflicts"
        clauses: list[str] = []
        params: list[Any] = []
        if open_only:
            clauses.append("resolved_at IS NULL")
        if pair_id:
            clauses.append("pair_id = ?")
            params.append(pair_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC"
        with self._session() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [self._conflict_from_row(row) for row in rows]

    def get_conflict(self, conflict_id: str) -> Conflict:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM conflicts WHERE id = ?", (conflict_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown conflict: {conflict_id}")
        return self._conflict_from_row(row)

    def resolve_conflict_row(self, conflict_id: str, resolution: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE conflicts SET resolved_at = ?, resolution = ? "
                "WHERE id = ? AND resolved_at IS NULL",
                (utc_now_iso(), resolution, conflict_id),
            )

    def conflict_count(self, pair_id: str | None = None) -> int:
        with self._session() as conn:
            if pair_id:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM conflicts WHERE resolved_at IS NULL AND pair_id = ?",
                    (pair_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM conflicts WHERE resolved_at IS NULL"
                ).fetchone()
        return int(row["n"])

    # -------------------------------------------------------------- tombstones
    def add_tombstone(self, tombstone: Tombstone) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO tombstones(id, pair_id, rel_path, side, sha256, size, deleted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    tombstone.id,
                    tombstone.pair_id,
                    tombstone.rel_path,
                    tombstone.side,
                    tombstone.sha256,
                    tombstone.size,
                    tombstone.deleted_at,
                ),
            )

    def open_tombstones(self, pair_id: str) -> dict[tuple[str, str], Tombstone]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM tombstones WHERE pair_id = ? AND resolved_at IS NULL", (pair_id,)
            ).fetchall()
        return {
            (row["rel_path"], row["side"]): Tombstone(
                id=row["id"],
                pair_id=row["pair_id"],
                rel_path=row["rel_path"],
                side=row["side"],
                sha256=row["sha256"],
                size=row["size"],
                deleted_at=row["deleted_at"],
                resolved_at=row["resolved_at"],
            )
            for row in rows
        }

    def tombstones_for_path(self, pair_id: str, rel_path: str) -> list[Tombstone]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM tombstones WHERE pair_id = ? AND rel_path = ? "
                "AND resolved_at IS NULL",
                (pair_id, rel_path),
            ).fetchall()
        return [
            Tombstone(
                id=row["id"],
                pair_id=row["pair_id"],
                rel_path=row["rel_path"],
                side=row["side"],
                sha256=row["sha256"],
                size=row["size"],
                deleted_at=row["deleted_at"],
                resolved_at=row["resolved_at"],
            )
            for row in rows
        ]

    def resolve_tombstones(self, pair_id: str, rel_path: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE tombstones SET resolved_at = ? WHERE pair_id = ? AND rel_path = ? "
                "AND resolved_at IS NULL",
                (utc_now_iso(), pair_id, rel_path),
            )

    # ------------------------------------------------------------------ history
    def add_history(
        self, pair_id: str, rel_path: str, event_type: str, details: str = ""
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO history(id, pair_id, rel_path, event_type, timestamp, details) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, pair_id, rel_path, event_type, utc_now_iso(), details),
            )

    def list_history(
        self, limit: int = 300, event_type: str | None = None
    ) -> list[HistoryEntry]:
        with self._session() as conn:
            if event_type:
                rows = conn.execute(
                    "SELECT * FROM history WHERE event_type = ? "
                    "ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                    (event_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY timestamp DESC, rowid DESC LIMIT ?", (limit,)
                ).fetchall()
        return [
            HistoryEntry(
                id=row["id"],
                pair_id=row["pair_id"],
                rel_path=row["rel_path"],
                event_type=row["event_type"],
                timestamp=row["timestamp"],
                details=row["details"],
            )
            for row in rows
        ]

    # ---------------------------------------------------------------- transfers
    def add_transfer(
        self,
        pair_id: str,
        rel_path: str,
        src_side: str,
        dst_side: str,
        expected_hash: str,
        temp_path: str | None,
        dst_rel: str | None = None,
    ) -> str:
        transfer_id = uuid.uuid4().hex
        with self._session() as conn:
            conn.execute(
                "INSERT INTO transfers(id, pair_id, rel_path, dst_rel, src_side, dst_side, "
                "expected_hash, temp_path, state, started_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'inflight', ?)",
                (
                    transfer_id,
                    pair_id,
                    rel_path,
                    dst_rel or rel_path,
                    src_side,
                    dst_side,
                    expected_hash,
                    temp_path,
                    utc_now_iso(),
                ),
            )
        return transfer_id

    def finish_transfer(self, transfer_id: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE transfers SET state = 'completed', finished_at = ? WHERE id = ?",
                (utc_now_iso(), transfer_id),
            )

    def fail_transfer(self, transfer_id: str, error: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE transfers SET state = 'failed', finished_at = ?, error = ? WHERE id = ?",
                (utc_now_iso(), str(error)[:1000], transfer_id),
            )

    def inflight_transfers(self) -> list[dict[str, Any]]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM transfers WHERE state = 'inflight'"
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ devices
    def get_device(self, device_id: str) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM devices WHERE device_id = ?", (device_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_devices(self) -> list[dict[str, Any]]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM devices ORDER BY trusted DESC, last_seen DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def upsert_device(
        self,
        device_id: str,
        name: str,
        public_key: str = "",
        trusted: bool = False,
    ) -> None:
        with self._session() as conn:
            conn.execute(
                """
                INSERT INTO devices(device_id, name, public_key, trusted, paired_at, last_seen)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    name = CASE WHEN devices.trusted = 1 AND excluded.trusted = 0
                                THEN devices.name ELSE excluded.name END,
                    public_key = CASE
                        WHEN devices.trusted = 1 AND devices.public_key != ''
                            THEN devices.public_key
                        WHEN excluded.public_key != ''
                            THEN excluded.public_key
                        ELSE devices.public_key END,
                    trusted = MAX(devices.trusted, excluded.trusted),
                    paired_at = COALESCE(devices.paired_at, excluded.paired_at),
                    last_seen = excluded.last_seen
                """,
                (
                    device_id,
                    name,
                    public_key,
                    int(trusted),
                    utc_now_iso() if trusted else None,
                    utc_now_iso(),
                ),
            )

    def trust_device(self, device_id: str, name: str, public_key: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE devices SET name = ?, public_key = ?, trusted = 1, paired_at = ? "
                "WHERE device_id = ?",
                (name, public_key, utc_now_iso(), device_id),
            )

    def set_device_last_seen(self, device_id: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE devices SET last_seen = ? WHERE device_id = ?",
                (utc_now_iso(), device_id),
            )

    def remove_device(self, device_id: str) -> None:
        with self._session() as conn:
            conn.execute("DELETE FROM devices WHERE device_id = ?", (device_id,))

    def prune_stale_devices(self, max_age_seconds: float) -> int:
        """Remove old, never-trusted discovery records; trusted peers are kept."""
        cutoff = utc_now_iso()
        from datetime import datetime, timedelta, timezone

        try:
            threshold = (
                datetime.now(timezone.utc) - timedelta(seconds=max_age_seconds)
            ).isoformat(timespec="seconds").replace("+00:00", "Z")
        except (ValueError, OverflowError):
            threshold = cutoff
        with self._session() as conn:
            cursor = conn.execute(
                "DELETE FROM devices WHERE trusted = 0 AND COALESCE(last_seen, '') < ?",
                (threshold,),
            )
        return int(cursor.rowcount)

    # ------------------------------------------------------------ remote pairs
    def get_remote_binding(self, pair_id: str) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM remote_bindings WHERE pair_id = ?", (pair_id,)
            ).fetchone()
        return dict(row) if row else None

    def remote_binding_for_remote_pair(
        self, remote_pair_id: str, peer_id: str | None = None
    ) -> dict[str, Any] | None:
        with self._session() as conn:
            if peer_id:
                row = conn.execute(
                    "SELECT * FROM remote_bindings WHERE remote_pair_id = ? AND peer_id = ?",
                    (remote_pair_id, peer_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM remote_bindings WHERE remote_pair_id = ?",
                    (remote_pair_id,),
                ).fetchone()
        return dict(row) if row else None

    def list_remote_bindings(self) -> list[dict[str, Any]]:
        with self._session() as conn:
            rows = conn.execute("SELECT * FROM remote_bindings").fetchall()
        return [dict(row) for row in rows]

    def bind_remote_pair(self, pair_id: str, peer_id: str, remote_pair_id: str) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO remote_bindings(pair_id, peer_id, remote_pair_id, created_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(pair_id) DO UPDATE SET "
                "peer_id = excluded.peer_id, remote_pair_id = excluded.remote_pair_id",
                (pair_id, peer_id, remote_pair_id, utc_now_iso()),
            )

    def unbind_pair(self, pair_id: str) -> None:
        with self._session() as conn:
            conn.execute("DELETE FROM remote_bindings WHERE pair_id = ?", (pair_id,))

    # -------------------------------------------------------- remote transfers
    def add_remote_transfer(
        self,
        transfer_id: str,
        pair_id: str,
        rel_path: str,
        expected_hash: str,
        temp_path: str,
        expected_size: int = 0,
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO remote_transfers"
                "(id, pair_id, rel_path, expected_hash, expected_size, temp_path, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    transfer_id,
                    pair_id,
                    rel_path,
                    expected_hash,
                    int(expected_size),
                    temp_path,
                    utc_now_iso(),
                ),
            )

    def update_remote_transfer(self, transfer_id: str, bytes_received: int, state: str = "inflight") -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE remote_transfers SET bytes_received = ?, state = ? WHERE id = ?",
                (int(bytes_received), state, transfer_id),
            )

    def get_remote_transfer(self, transfer_id: str) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM remote_transfers WHERE id = ?", (transfer_id,)
            ).fetchone()
        return dict(row) if row else None

    def finish_remote_transfer(self, transfer_id: str) -> None:
        with self._session() as conn:
            conn.execute(
                "DELETE FROM remote_transfers WHERE id = ?", (transfer_id,)
            )

    # ------------------------------------------------------ android sync state
    def get_android_states(
        self, pair_id: str, peer_id: str
    ) -> dict[tuple[str, str], FileVersion]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM android_sync_state WHERE pair_id = ? AND peer_id = ?",
                (pair_id, peer_id),
            ).fetchall()
        return {
            (row["rel_path"], row["side"]): FileVersion(
                pair_id=row["pair_id"],
                rel_path=row["rel_path"],
                side=row["side"],
                sha256=row["sha256"],
                size=int(row["size"]),
                mtime_ns=int(row["mtime_ns"]),
                version=int(row["version"]),
                ancestor_hash=row["ancestor_hash"],
                ancestor_version=int(row["ancestor_version"] or 0),
                deleted_at=row["deleted_at"],
            )
            for row in rows
        }

    def upsert_android_state(self, state: FileVersion, peer_id: str) -> None:
        with self._session() as conn:
            conn.execute(
                """
                INSERT INTO android_sync_state(pair_id, peer_id, rel_path, side, sha256,
                                               size, mtime_ns, version, ancestor_hash,
                                               ancestor_version, deleted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pair_id, peer_id, rel_path, side) DO UPDATE SET
                    sha256 = excluded.sha256,
                    size = excluded.size,
                    mtime_ns = excluded.mtime_ns,
                    version = excluded.version,
                    ancestor_hash = excluded.ancestor_hash,
                    ancestor_version = excluded.ancestor_version,
                    deleted_at = excluded.deleted_at
                """,
                (
                    state.pair_id,
                    peer_id,
                    state.rel_path,
                    state.side,
                    state.sha256,
                    state.size,
                    state.mtime_ns,
                    state.version,
                    state.ancestor_hash,
                    state.ancestor_version,
                    state.deleted_at,
                ),
            )

    def delete_android_states_for_path(
        self, pair_id: str, peer_id: str, rel_path: str
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "DELETE FROM android_sync_state "
                "WHERE pair_id = ? AND peer_id = ? AND rel_path = ?",
                (pair_id, peer_id, rel_path),
            )

    # --------------------------------------------------------------- sync plans
    def add_sync_plan(
        self,
        plan_id: str,
        pair_id: str,
        peer_id: str,
        manifest_id: str,
        folder_id: str,
        folder_name: str,
        created_at: str,
        expires_at: str,
        summary: dict[str, Any],
        items: list[dict[str, Any]],
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "INSERT INTO sync_plans(id, pair_id, peer_id, manifest_id, folder_id, "
                "folder_name, created_at, expires_at, status, summary, items) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'offered', ?, ?)",
                (
                    plan_id,
                    pair_id,
                    peer_id,
                    manifest_id,
                    folder_id,
                    folder_name,
                    created_at,
                    expires_at,
                    json.dumps(summary, sort_keys=True),
                    json.dumps(items, sort_keys=True),
                ),
            )

    @staticmethod
    def _plan_from_row(row: sqlite3.Row) -> dict[str, Any]:
        plan = dict(row)
        plan["summary"] = json.loads(row["summary"] or "{}")
        plan["items"] = json.loads(row["items"] or "[]")
        return plan

    def get_sync_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM sync_plans WHERE id = ?", (plan_id,)
            ).fetchone()
        return self._plan_from_row(row) if row else None

    def latest_sync_plan(self, pair_id: str, peer_id: str) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM sync_plans WHERE pair_id = ? AND peer_id = ? "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (pair_id, peer_id),
            ).fetchone()
        return self._plan_from_row(row) if row else None

    def update_sync_plan_status(self, plan_id: str, status: str) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE sync_plans SET status = ? WHERE id = ?", (status, plan_id)
            )

    def update_sync_plan(
        self, plan_id: str, status: str, items: list[dict[str, Any]]
    ) -> None:
        with self._session() as conn:
            conn.execute(
                "UPDATE sync_plans SET status = ?, items = ? WHERE id = ?",
                (status, json.dumps(items, sort_keys=True), plan_id),
            )

    def active_sync_plan(self, pair_id: str, peer_id: str) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM sync_plans WHERE pair_id = ? AND peer_id = ? "
                "AND status = 'applying' ORDER BY created_at DESC, id DESC LIMIT 1",
                (pair_id, peer_id),
            ).fetchone()
        return self._plan_from_row(row) if row else None

    def supersede_applying_sync_plans(
        self, pair_id: str, peer_id: str, keep_plan_id: str
    ) -> int:
        with self._session() as conn:
            cursor = conn.execute(
                "UPDATE sync_plans SET status = ? WHERE pair_id = ? AND peer_id = ? "
                "AND status = 'applying' AND id != ?",
                (SYNC_PLAN_SUPERSEDED, pair_id, peer_id, keep_plan_id),
            )
        return int(cursor.rowcount)

    def supersede_open_sync_plans(self, pair_id: str, peer_id: str) -> int:
        with self._session() as conn:
            cursor = conn.execute(
                "UPDATE sync_plans SET status = ? "
                "WHERE pair_id = ? AND peer_id = ? AND status = 'offered'",
                (SYNC_PLAN_SUPERSEDED, pair_id, peer_id),
            )
        return int(cursor.rowcount)

    def expire_sync_plans(self, now_iso: str) -> int:
        with self._session() as conn:
            cursor = conn.execute(
                "UPDATE sync_plans SET status = ? "
                "WHERE status IN ('offered', 'applying') AND expires_at < ?",
                (SYNC_PLAN_EXPIRED, now_iso),
            )
        return int(cursor.rowcount)

    # -------------------------------------------------------------------- stats
    def status_counts(self) -> dict[str, Any]:
        with self._session() as conn:
            folders = conn.execute("SELECT COUNT(*) AS n FROM pairs").fetchone()["n"]
            pending = conn.execute(
                "SELECT COUNT(*) AS n FROM pending_changes WHERE status = 'pending'"
            ).fetchone()["n"]
            conflicts = conn.execute(
                "SELECT COUNT(*) AS n FROM conflicts WHERE resolved_at IS NULL"
            ).fetchone()["n"]
            last = conn.execute(
                "SELECT MAX(last_sync_at) AS value FROM pairs"
            ).fetchone()["value"]
        return {
            "folders": int(folders),
            "pending": int(pending),
            "conflicts": int(conflicts),
            "last_sync_at": last,
        }

    def close(self) -> None:
        """Kept for API symmetry; connections are opened per operation."""
        return None
