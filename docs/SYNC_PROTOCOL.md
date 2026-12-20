# SyncLink Synchronization Protocol (v1)

This document is the wire contract implemented by the desktop application and
the Android application (`android/`). The desktop uses the same structures
from `shared/models.py` and `shared/protocol.py`.

**Transport status:** protocol version 1 includes the local-network transport
used by milestone 2 (TCP service, UDP discovery, pairing and chunked
transfers). The original two-local-folder simulation is still supported and
uses the same data structures. The Android client (Stages 2–5) implements
pairing, SAF folder access, and manual bidirectional file transfers over this
format. Android folder *synchronization* (Stage 6) is implemented on the
desktop and in the Android client; the Stage 6 Android build is pending
verification.

## 1. Terminology

| Term | Meaning |
| --- | --- |
| Pair | Two roots representing one Laptop folder and one Other Device folder. |
| Side | One device within a pair: `laptop` or `other`. |
| rel_path | POSIX-style path relative to a root. Forward slashes only. |
| Hash | Lowercase hex SHA-256 of file bytes. |
| Ancestor | Last hash both sides agreed on for a given rel_path. |
| Version | Monotonic integer counter for a file's content history. |
| Tombstone | Persistent record that a file was deleted on one side. |
| Conflict | Unresolved divergence that requires a user decision. |

## 2. Envelope

Every message is a UTF-8 JSON object with these fields (order irrelevant):

```json
{
  "type": "delta",
  "sender": "laptop",
  "device_id": "laptop-01",
  "pair_id": "pair-uuid",
  "payload": {},
  "protocol_version": 1,
  "created_at": "2026-12-05T00:00:00Z",
  "message_id": "laptop-01-2026-12-05T00:00:00Z"
}
```

Validation rules:

- `protocol_version` must equal `1`; otherwise reject the message.
- `type`, `sender`, `device_id` and `pair_id` are required and non-empty.
- Timestamps are ISO-8601 in UTC with a `Z` suffix.
- Unknown message types must be ignored with a warning, never treated as data.

## 3. Message types and payloads

| `type` | Payload | Purpose |
| --- | --- | --- |
| `snapshot` | `{ "files": [FileInfo, ...] }` | Full inventory of one side. |
| `delta` | `{ "rel_path", "sha256", "size", "version", "ancestor_hash" }` | Announce one changed file. |
| `transfer` | `{ "rel_path", "sha256", "size", "transfer_id" }` | Request/acknowledge file bytes. |
| `conflict` | `{ "conflict": Conflict }` | Announce a divergence; never an overwrite. |
| `resolution` | `{ "conflict_id", "action", "new_path"?, "source"? }` | User's chosen resolution. |
| `tombstone` | `{ "rel_path", "sha256", "deleted_at" }` | Announce a deletion. |
| `ack` | `{ "message_id", "status", "detail"? }` | Acknowledge a message. |
| `hello` | `{ "device": DeviceInfo }` | Plaintext first frame on a TCP connection. |
| `hello_ack` | `{ "challenge", "device": DeviceInfo }` | Server's one-time 32-byte challenge (base64url). |
| `pair_request` | `{ "device", "mac", "client_share" }` | Pairing proof: HMAC-SHA256(code, challenge) and X25519 share. |
| `pair_approve` | `{ "server_share", "signature", "device" }` | Approval, signed X25519 share. |
| `auth` | `{ "device", "signature", "client_share" }` | Ed25519 signature over challenge + server device id. |
| `auth_ack` | `{ "server_share", "signature", "device" }` | Authenticated session confirmation. |
| `inventory_request` | `{ "pair_name"? }` | Ask for peer's file inventory for `pair_id`. |
| `inventory` | `{ "pair_id", "files": [FileInfo] }` | Peer's inventory response. |
| `pair_list` | `{}` → `{ "pairs": [{ "pair_id", "name" }] }` | List non-paused folder pairs by name (no filesystem paths). Added in Stage 5; ignored by older peers. |
| `file_request` | `{ "rel_path", "expected_hash", "offset", "transfer_id", "pair_name"? }` | Request a chunked download. |
| `file_chunk` | `{ "transfer_id", "offset", "data", "final"?, "hash"?, "size"? }` | Base64url chunk; final chunk carries full-file hash/size. |
| `file_put` | `{ "rel_path", "expected_hash", "size", "transfer_id", "pair_name"? }` | Begin a chunked upload; response may request resume. |
| `file_copy` | `{ "rel_path", "target_rel", "expected_hash", "pair_name"? }` | Peer-side duplicate (used by Keep Both). |
| `file_cancel` | `{ "transfer_id" }` | Cancel an in-flight upload; peer discards the partial and replies `file_ack` with `status: cancelled`. Added in Stage 5. |
| `file_ack` | `{ "status", "transfer_id"?, "hash"?, "offset"?, "size"? }` | Upload/copy/quarantine acknowledgement. |
| `quarantine` | `{ "rel_path", "pair_name"? }` | Move peer file into `.synclink/quarantine`. |
| `ping` / `pong` / `goodbye` / `error` | `{}` / `{ "detail" }` | Liveness, shutdown and rejection. |

## 4. Shared data structures

All fields are mandatory unless marked optional. JSON keys use the exact names
shown here.

### FileInfo (a scanned file)

```json
{
  "rel_path": "docs/report.txt",
  "size": 1420,
  "mtime_ns": 1764897600000000000,
  "sha256": "64 lowercase hex chars",
  "modified_at": "2026-12-05T00:00:00Z"
}
```

`mtime_ns` and `modified_at` are informational only.

### FileVersion (persisted state of one side)

```json
{
  "pair_id": "pair-uuid",
  "rel_path": "docs/report.txt",
  "side": "laptop",
  "sha256": "hash",
  "size": 1420,
  "mtime_ns": 1764897600000000000,
  "version": 3,
  "ancestor_hash": "hash agreed by both sides",
  "ancestor_version": 2,
  "deleted_at": null
}
```

`deleted_at` is `null` while the file exists and an ISO timestamp after a
deletion has been detected. Both sides of a pair must share the same
`ancestor_hash` once synchronization succeeds.

### SideSnapshot (conflict view of one side)

```json
{
  "device": "laptop",
  "exists": true,
  "sha256": "hash",
  "size": 1420,
  "modified_at": "2026-12-05T00:00:00Z",
  "version": 3
}
```

### Conflict

```json
{
  "id": "conflict-uuid",
  "pair_id": "pair-uuid",
  "rel_path": "docs/report.txt",
  "kind": "modify_modify",
  "created_at": "2026-12-05T00:00:00Z",
  "laptop": { "device": "laptop", "exists": true, "sha256": "hash", "size": 10, "modified_at": "...", "version": 3 },
  "other": { "device": "other", "exists": true, "sha256": "hash", "size": 12, "modified_at": "...", "version": 4 },
  "ancestor_hash": "hash",
  "source_device": "laptop",
  "resolution": null,
  "details": {}
}
```

`kind` is `modify_modify` or `delete_laptop` / `delete_other`. `resolution` is
`null` while open. `source_device` is informational (the most recently modified
side, or the side where deletion occurred).

### Tombstone

```json
{
  "id": "tombstone-uuid",
  "pair_id": "pair-uuid",
  "rel_path": "docs/report.txt",
  "side": "other",
  "sha256": "hash at deletion",
  "size": 1420,
  "deleted_at": "2026-12-05T00:00:00Z",
  "resolved_at": null
}
```

### ChangeRecord, SyncReport, Settings

`ChangeRecord`: `{id, pair_id, rel_path, change_type, side, sha256, created_at, status}`.

`SyncReport`: `{pair_id, pair_name, started_at, finished_at, created, modified,
transferred, deleted, conflicts, errors, skipped, status}`.

`Settings`: `{auto_sync, conflict_policy, startup_minimized, log_level,
poll_interval, max_folders}`. `conflict_policy` is one of `ask`,
`keep_laptop`, `keep_other`, `keep_both`; default is `ask`.

## 5. Versioning and detection algorithm

For each `rel_path` in the union of both inventories, persisted states and open
tombstones:

1. **Neither side has the file.** If both states are already marked deleted,
   do nothing. If they were live, mark both deleted and log the event.
2. **One side has the file.**
   - If the missing side has an open tombstone or a `deleted_at` state, do
     nothing: the deletion is waiting for confirmation.
   - If the missing side has a live state, record a deletion: set `deleted_at`,
     write a tombstone, create a deletion conflict and leave the survivor
     untouched.
   - Otherwise this is a new file: copy it to the missing side, verify the
     hash, and set both sides to the same hash at version 1.
3. **Both sides have the file.**
   - Identical hashes: make sure both states share one ancestor (and clear any
     stale deletion flag); no transfer.
   - Different hashes: let `ancestor` be the shared `ancestor_hash`.
     - Only Laptop changed (`hash != ancestor`): copy Laptop → Other.
     - Only Other changed: copy Other → Laptop.
     - Both changed, or no shared ancestor: create a `modify_modify` conflict.
   - A side whose hash equals the ancestor is considered unchanged regardless
     of its timestamp. Timestamps are never used to pick a winner.

After a successful transfer, both sides' `sha256`, `size`, `mtime_ns` and
`ancestor_hash` are set to the verified values and `version` is incremented.
Re-running the same sync therefore reports zero changes (idempotency).

## 6. Conflict resolution contract

Only the user can resolve a conflict. The default policy is `ask`.

| Action | Required behaviour |
| --- | --- |
| `keep_laptop` | Quarantine the existing Other version, then copy Laptop bytes to Other with verification. |
| `keep_other` | Quarantine the existing Laptop version, then copy Other bytes to Laptop with verification. |
| `keep_both` | Write both versions under unique suffixed names to **both** sides; quarantine originals on both sides. |
| `rename` | Validate the new relative path; write the chosen source version to both sides under that name; quarantine originals. |

Displaced bytes must never be unlinked. They are moved to
`<root>/.synclink/quarantine/<uuid>_<filename>`, which is excluded from scans.
A resolution marks the conflict resolved, clears pending work and writes a
history event.

## 7. Deletion contract

Deletions are proposals, not commands:

1. Record a tombstone with the last known hash and deletion time.
2. Keep the surviving copy byte-for-byte.
3. Create a deletion conflict visible to the user.
4. On **confirm**: quarantine the survivor, resolve the tombstone and conflict.
5. On **decline**: re-create the deleted file from the survivor with hash
   verification, re-baseline both sides and resolve the tombstone and conflict.

A mass deletion above the configured threshold pauses the pair and logs a
warning; no surviving copy is removed.

## 8. Transfer safety sequence (all platforms)

1. Validate `rel_path` (no absolute paths, `..`, drive prefixes, NUL bytes,
   reserved Windows names, backslashes or internal `.synclink` components).
2. Refuse symlinked files or symlinked parent directories.
3. Create a unique temporary file beside the destination and journal the
   transfer as `inflight` in SQLite.
4. Stream source bytes into the temporary file while computing SHA-256.
5. Compare with the expected hash. On mismatch: delete the temporary file,
   mark the transfer `failed`, and leave the destination untouched.
6. Atomically replace the destination (`os.replace` / `MoveFileEx` semantics).
7. Mark the transfer `completed` and re-verify the destination after the copy.
8. On startup, clean leftover temporary files from `inflight` rows, mark them
   failed and let the next sync re-plan from scratch.

## 9. Local network transport (milestone 2)

### 9.1 Framing

Every TCP frame is:

```
[4-byte big-endian length][UTF-8 JSON object]
```

Maximum frame size is 8 MiB. Chunks are 64 KiB encoded as base64url strings.
`shared/network_protocol.py` implements `pack_frame`, `unpack_frame`,
`read_frame` and `write_frame`; Android must use the same 4-byte prefix.

All `base64url` values on the wire are canonical and **unpadded** (no trailing
`=`); decoders must accept both padded and unpadded input.

`DeviceInfo` is the shared identity record:

```json
{
  "device_id": "persistent uuid hex",
  "name": "Laptop",
  "port": 47821,
  "protocol_version": 1,
  "public_key": "base64url Ed25519 raw public key (32 bytes)",
  "address": "IP from which an advertisement was received",
  "last_seen": "2026-12-05T00:00:00Z",
  "capabilities": ["sync_v1"]
}
```

`capabilities` is optional. A peer must only receive unsolicited message
types it advertised; clients that omit it never get them.

### 9.2 Discovery (UDP)

* Port 47822, broadcast to `255.255.255.255`.
* Advertisement every 3 seconds: `{"kind":"synclink-advertise","device":DeviceInfo}`.
* Entries expire after 10 seconds of silence; duplicates are keyed by
  `device_id`.
* Discovery is informational only and is never proof of trust. Manual IP/port
  entry must remain available because broadcast is frequently blocked by
  routers, guest Wi-Fi and phone hotspots.

### 9.3 Pairing and authentication

1. Server generates a random one-time code (about 144 bits) with a CSPRNG.
   It is displayed to the user and never logged or stored in the database.
2. Client opens TCP, sends `hello`. Server replies `hello_ack` with a fresh
   32-byte random challenge and its `DeviceInfo`.
3. First connection: client sends `pair_request` with
   `mac = base64url(HMAC-SHA256(code, challenge))` and its X25519 ephemeral
   share. Server verifies with `constant-time` comparison, stores the client's
   Ed25519 public key as trusted, and replies `pair_approve` signed over
   `challenge || client_share`.
4. Subsequent connections: client sends `auth` with
   `signature = Ed25519_sign(challenge || server_device_id)`, server verifies
   against the stored public key and replies `auth_ack`.
5. Challenges are single-use. Encrypted frames carry a strict sequence number
   as AEAD associated data; replays and reordering are rejected.

No file bytes are exchanged before this completes. The pairing code is never
transmitted; only its MAC over a fresh challenge is sent.

### 9.4 Encrypted sessions

* Ephemeral X25519 key exchange on each connection.
* HKDF-SHA256 over the shared secret with a salt derived from both sorted
  base64url shares, info `synclink-v1-session`, 32-byte output.
* AES-256-GCM with a 12-byte counter nonce derived from the frame sequence
  number; associated data is `synclink:<seq>`.
* After `pair_approve` / `auth_ack`, every frame body is replaced by
  `{"iv": base64url, "ct": base64url, "seq": int}` where the plaintext is the
  original message JSON.
* Recommended libraries: `cryptography` (Python), Tink/Conscrypt/JCA (Android).
  Do not implement the primitives manually.

### 9.5 File transfer and recovery

* **Download:** `file_request` → one or more `file_chunk` frames; the final
  chunk includes the full SHA-256 and size. Receiver writes chunks to a
  temporary file, hashes it, and installs it atomically.
* **Upload:** `file_put` → server replies `file_ack` with `status: ready` and
  offset 0, or `status: resume` with the acknowledged byte offset. Client sends
  `file_chunk` frames from that offset. Server stages bytes in
  `.synclink/incoming/<transfer_id>.part`, verifies SHA-256 and only then
  atomically replaces the destination. It replies with a final `file_ack`.
* **Interruption:** if the connection dies, the partial file and its transfer
  row remain. Reconnect and repeat `file_put` with the same `transfer_id` to
  resume. A hash mismatch leaves the destination untouched.
* **Keep Both:** `file_copy` duplicates a file on the peer side, with the same
  hash verification, so suffixed versions exist on both devices.
* **Deletion:** `quarantine` moves a file into `.synclink/quarantine`; it never
  unlinks. Deletion confirmation logic stays in the engine on each device.

### 9.6 Connection states

`disconnected`, `discovering`, `device_found`, `pairing_required`,
`connected`, `syncing`, `synced`, `connection_lost`, `error`.

### 9.7 Android implementation status

Implemented on Android (Stages 2–6):

- [x] Kotlin data classes and JSON field names matching this contract, with
      `protocol_version == 1` enforced on decode.
- [x] Framing, manual-IP TCP connection, one-time pairing, trusted-device
      authentication, X25519 + HKDF + AES-GCM sessions (sections 9.1–9.4).
- [x] Chunked verified transfers with resume and cancellation (section 9.5),
      driven from SAF folders and the native file picker (Stage 5).
- [x] Tested against the desktop service on a real phone hotspot (Galaxy S7,
      Android 8.0) with manual IP entry (Stages 2–5).
- [x] Stage 6 sync client: SAF manifest scan with hash reuse, local SQLite
      index and folder binding, paged plan preview, conflict/deletion
      resolution dialogs, apply loop and per-item acknowledgements.

Not yet implemented on Android:

- [ ] UDP discovery on Android (desktop-to-desktop only today).
- [ ] Background automatic sync or auto-apply; `sync_invite` is processed on
      the next read while the app is in the foreground.
- [ ] Stage 6 build and JVM tests run on a machine with the Android toolchain,
      plus physical-device verification of the sync flow.

### 9.8 Folder synchronization preview (Stage 6)

The Android client initiates synchronization against one desktop folder pair.
The desktop folder that participates is the pair's *other* root (the folder
the phone already uploads to and downloads from). New message types are
additive: `protocol_version` stays `1`, and a peer that does not understand
them receives an `error` frame instead of data.

* `sync_manifest` (Android → desktop), sent in pages:
  `{manifest_id, folder_id, folder_name, page, pages, final, files: [FileInfo]}`
  where `files` uses the same `FileInfo` shape as `inventory`. `manifest_id`
  uses the transfer-id alphabet. At most 500 entries per page and 50 000 per
  manifest; paths are validated with the same rules as transfers.
* `sync_manifest_ack` (desktop → Android):
  `{manifest_id, page, pages, received, final}`.
* `sync_plan` (desktop → Android), sent in pages after the final manifest ack:
  `{plan_id, page, pages, final, summary, items: [PlanItem]}`.
  `summary` is `{upload, download, delete_desktop, delete_android, conflict,
  baseline, skip, blocked, blocked_reason}`.
* `PlanItem`:

  ```json
  {
    "rel_path": "docs/report.pdf",
    "action": "upload | download | delete_desktop | delete_android | conflict | baseline | skip",
    "reason": "new_on_android | new_on_desktop | android_modified | desktop_modified | modified_on_both | no_baseline | deleted_on_android | deleted_on_desktop | identical | both_deleted | case_collision | path_collision | too_large",
    "requires_confirmation": false,
    "ancestor_hash": null,
    "next_version": 1,
    "detail": "",
    "desktop": {"exists": true, "sha256": "hex", "size": 1, "mtime_ns": 0, "version": 1},
    "android": {"exists": true, "sha256": "hex", "size": 1, "mtime_ns": 0, "version": 1}
  }
  ```

* `sync_apply` (Android → desktop):
  `{plan_id, decisions: [{rel_path, decision}]}`. Decisions are `apply`,
  `skip`, `confirm_delete`, `restore`, `keep_android`, `keep_desktop`,
  `keep_both`. Upload, download and baseline items default to `apply`;
  deletion and conflict items require an explicit decision. Every approved
  path is revalidated against the desktop scan, then the desktop answers
  `sync_result`:
  `{plan_id, status: "applying" | "done", remaining, desktop_items,
  approved_items}`. `approved_items` are the items the phone still has to
  execute; baseline items are applied by the desktop immediately.
* Uploads approved by a plan are checked again at `file_put` time: if the
  desktop destination no longer matches the preview snapshot (changed or
  newly appeared), the upload is rejected and a fresh preview is required.
* `sync_item_ack` (Android → desktop), sent after each phone-side action:
  `{plan_id, rel_path, status: "ok" | "failed", sha256, detail}`. For `ok`,
  the hash must match the plan and the verified desktop copy; only then are
  ancestor, version and history updated. The reply is a `sync_result` with
  the remaining approved count.
* Plan item `status`: `pending`, `approved`, `done`, `failed`, `skipped` or
  `stale`.
* `sync_invite` (desktop → Android), unsolicited:
  `{pair_id, folder_id, reason: "folder_changed"}`. Sent only to peers that
  advertised the `sync_v1` capability, at most once per 10 seconds per pair,
  when a bound desktop folder changes. It asks the phone to scan and preview;
  it never applies anything.
* `sync_cancel` (Android → desktop): `{plan_id}` answered by `sync_result`
  `{plan_id, status: "cancelled"}`.
* Plans expire after 10 minutes and are superseded by a newer manifest from
  the same device. A plan is never applied automatically: transfers,
  deletions and conflicts require explicit confirmation. Twenty or more
  proposed deletions mark the plan `blocked`.
* Decisions use SHA-256 content hashes and the last agreed ancestor, never
  timestamps. `upload`/`download` items go through the existing verified
  `file_put` / `file_request` paths once applied.

Resolution semantics on the desktop:

* `delete_desktop` + `confirm_delete`: the desktop copy is moved to
  `.synclink/quarantine` (never unlinked) and both sides are marked deleted.
* `delete_desktop` + `restore`: a `download` is approved so the phone gets the
  copy back.
* `delete_android` + `confirm_delete`: a `delete_android` item is approved;
  the phone deletes its copy and acknowledges it.
* `delete_android` + `restore`: an `upload` is approved so the desktop gets the
  copy back.
* `keep_android`: the desktop copy is quarantined and an `upload` is approved.
* `keep_desktop`: a `download` is approved; the phone replaces its copy.
* `keep_both`: the desktop copy is moved to a unique variant name
  (`name (desktop copy).ext`) and an `upload` is approved; the next preview
  offers the variant to the phone.
* An item whose desktop snapshot changed after the preview becomes `stale`
  and is never applied.

Not yet implemented: the Android-side manifest/plan/apply UI. The desktop
implements preview, apply, conflict and deletion resolution, item
acknowledgement and cancellation.
