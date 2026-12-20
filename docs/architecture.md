# Architecture

SyncLink has three parts that share one wire protocol (v1, see
[SYNC_PROTOCOL.md](SYNC_PROTOCOL.md)):

```mermaid
flowchart LR
    subgraph Android["Android app (Kotlin, com.synclink.android)"]
        UI["MainActivity<br/>connection, folders, transfers UI"]
        VM["MainViewModel"]
        SVC["TransferService<br/>queue, progress, cancel/retry"]
        SAF["SAF folders<br/>DocumentFile browsing + writes"]
        PC["PeerClient<br/>framing, X25519/HKDF/AES-GCM"]
        UI --- VM --- SVC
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
- **Sync engine** (`desktop/sync_engine.py`) is the pre-existing desktop-to-
  desktop two-folder sync engine (ancestor hashing, conflicts, tombstones).
  Android does not yet participate in it; Stage 6 plans Android folder
  pairing/manual sync on top of the same semantics.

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

## Data and storage

- Desktop: SQLite database (`data/synclink.db` by default) holds pairs,
  devices, file states, conflicts, tombstones, and transfer journals. The
  Ed25519 identity key sits beside it as `identity.key` (owner-only perms).
- Android: SharedPreferences hold UI/identity state, registered folders, and
  transfer history. No file contents are stored by the app itself beyond the
  user's chosen SAF folders.
