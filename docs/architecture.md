# Architecture

SyncLink has three parts that share one wire protocol (v1, see
[SYNC_PROTOCOL.md](SYNC_PROTOCOL.md)):

```mermaid
flowchart LR
    subgraph Android["Android app (Kotlin, com.synclink.android)"]
        UI["MainActivity<br/>connection, folders, transfers, sync UI"]
        VM["MainViewModel"]
        SYNC["AndroidSyncEngine<br/>manifest, preview, apply"]
        IDX["SyncIndexStore<br/>SQLite hash index"]
        SVC["TransferService<br/>queue, progress, cancel/retry"]
        SAF["SAF folders<br/>DocumentFile browsing + writes"]
        PC["PeerClient<br/>framing, X25519/HKDF/AES-GCM"]
        UI --- VM
        VM --- SYNC --- IDX
        VM --- SVC
        SYNC --- SVC
        SVC --- SAF
        SVC --- PC
        VM --- PC
    end
    subgraph Desktop["Desktop (Python)"]
        GUI["PySide6 GUI"]
        MGR["NetworkManager<br/>pairing, lifecycle"]
        SRV["NetworkServer (TCP 47821)<br/>pair_list, inventory, file ops"]
        ENG["SyncEngine + SQLite<br/>pairs, remote_transfers journal"]
        GUI --- MGR
        MGR --- SRV
        SRV --- ENG
    end
    PC -->|"hello → pair/auth → encrypted frames"| SRV
```

## Android application

- **UI:** a single-activity app (`MainActivity`, `FolderBrowserActivity` for
  SAF browsing) built with view binding and Material components. It stays
  deliberately lightweight for low-end hardware (e.g. Galaxy S7).
- **Connection:** `PeerClient` performs the plaintext handshake, then all
  traffic uses the encrypted session. Android connects by manual IP/port;
  there is no UDP discovery on Android.
- **Folders:** `FolderRegistry` persists registered SAF folders in
  SharedPreferences (Gson JSON) and re-validates persisted grants on load.
  Browsing uses `DocumentFile` children navigation on a background dispatcher.
- **Transfers:** `TransferService` runs one transfer at a time from a
  persisted queue. Uploads stream from `ContentResolver` input streams;
  downloads write to a `.synclink-part-<id>.bin` temp document in the chosen
  SAF folder and publish it only after size + SHA-256 verification.

## Desktop application

- **GUI** (`desktop/ui/`, PySide6) manages folder pairs, devices, history and
  settings on top of `SyncEngine` + SQLite (`desktop/database.py`).
- **Network server** (`desktop/network/server.py`) accepts TCP connections,
  performs pairing/authentication, then dispatches authenticated operations
  against the *other* root of the resolved folder pair.
- **Transfers** stage bytes under `<other_root>/.synclink/incoming/`, journal
  progress in the `remote_transfers` table, verify SHA-256, and atomically
  replace the destination. Interrupted uploads resume from the acknowledged
  offset with the same transfer ID.
- **Sync engine** (`desktop/sync_engine.py`) is the two-folder sync engine
  (ancestor hashing, conflicts, tombstones). Stage 6 adds an Android sync
  session (`plan_android_sync`): the pure decision table in
  `desktop/sync_decisions.py` is shared with the local engine, while per-peer
  baselines live in the separate `android_sync_state` table so a pair can be
  used locally and with a phone without mixing state.

## Pairing and session establishment

1. Desktop generates a one-time pairing code (never stored or logged).
2. Android sends `hello` with its `DeviceInfo` (Ed25519 public key).
3. Server replies `hello_ack` with a fresh 32-byte challenge.
4. First connection: Android sends `pair_request` with
   `HMAC-SHA256(code, challenge)` and an ephemeral X25519 share. The server
   verifies, stores the Android public key as trusted, and replies signed.
5. Later connections: Android signs `challenge || server_device_id` with its
   Ed25519 key (`auth`); the server verifies against the stored key.
6. Both sides derive the session key with HKDF-SHA256 over the X25519 shared
   secret (salt from both shares, info `synclink-v1-session`). Frames are then
   AES-256-GCM sealed with counter nonces and strict sequence numbers.

Wire details (framing, base64url canonicalization, message payloads) are in
[SYNC_PROTOCOL.md](SYNC_PROTOCOL.md).

## File transfer flow

```mermaid
sequenceDiagram
    participant A as Android
    participant D as Desktop
    A->>D: pair_list (trusted session)
    D-->>A: pairs [{pair_id, name}]
    A->>D: inventory_request(pair_id)
    D-->>A: inventory [FileInfo...]
    Note over A,D: Upload
    A->>D: file_put(rel_path, expected_hash, size, transfer_id)
    D-->>A: file_ack(ready | resume offset)
    loop 64 KiB chunks
        A->>D: file_chunk(offset, data, final?)
    end
    D-->>A: file_ack(ok, hash) after SHA-256 verification
    Note over A,D: Download
    A->>D: file_request(rel_path, expected_hash, offset, transfer_id)
    loop 64 KiB chunks
        D-->>A: file_chunk(offset, data, final?, hash?, size?)
    end
    Note over A: verify temp file size + SHA-256, then publish
```

Cancellation: uploads send `file_cancel` and the desktop discards the partial;
downloads stop reading and close the session (the partial SAF temp file is kept
for resume). A lost connection likewise preserves partials on both sides for
retry/resume. See [usage.md](usage.md) for the user-facing behavior.

## Stage 6 folder synchronization

The phone is the initiator and the desktop is the authority for plan decisions:

1. The phone scans its bound SAF folder. A local SQLite index supplies the
   previous SHA-256 for files whose size and modification time are unchanged,
   so only changed files are re-read.
2. The manifest is sent in pages (`sync_manifest`, max 500 entries per page,
   50 000 per manifest).
3. The desktop hashes its folder, loads both sides' baselines, and runs the
   same decision table as the local engine. It returns a paged preview
   (`sync_plan`) with actions: upload, download, delete each way, conflict,
   baseline or skip. Case collisions, file/folder collisions and files over
   2 GiB are skipped; 20+ deletions mark the plan blocked.
4. The user reviews on the phone. Deletions and conflicts require one explicit
   decision per item; plain transfers default to apply.
5. On `sync_apply` the desktop revalidates every approved path, executes its
   own actions (baseline updates, quarantine, variant copies) and returns the
   items the phone must execute.
6. The phone runs them one at a time through the verified Stage 5 transfer
   paths, then sends `sync_item_ack`. The desktop records the new ancestor and
   version only after a matching hash and a matching desktop copy.

Safety: plans expire after ten minutes, a newer manifest supersedes an older
plan, a changed desktop file marks the item stale, and an upload is rejected at
`file_put` time if its destination changed after the preview. The desktop never
unlinks on deletion; it moves files to `.synclink/quarantine`.

Clients advertise `sync_v1` in `DeviceInfo.capabilities`. Only capable,
connected peers receive the unsolicited `sync_invite` hint when a bound desktop
folder changes (rate-limited, no action applied).

## Data and storage

- Desktop: SQLite database (`data/synclink.db` by default) holds pairs,
  devices, file states, conflicts, tombstones, transfer journals, sync plans
  and per-peer Android baselines. The Ed25519 identity key sits beside it as
  `identity.key` (owner-only perms).
- Android: SharedPreferences hold UI/identity state, registered folders, and
  transfer history; a separate SQLite database (`synclink_sync.db`) holds the
  scan index and the folder-to-pair binding. No file contents are stored by
  the app itself beyond the user's chosen SAF folders.
