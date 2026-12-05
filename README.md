# SyncLink

**Your Offline Sync App** — a professional, offline-first file synchronization tool.

Current build: **Network Sync v0.2** (Windows 10/11 target; developed on Kali Linux).

## What SyncLink does

SyncLink keeps two folders in sync in both directions. It compares SHA-256
hashes, remembers the last common version of every file, transfers only what
changed, and protects you from silent data loss.

Milestone 1's local two-folder simulation is preserved unchanged. Milestone 2
adds a **real local-network transport**: two SyncLink instances discover each
other over UDP, pair with a one-time code, authenticate with device keys, and
exchange files over an encrypted TCP connection. No cloud service or internet
connection is required.

**There is no Android application yet.** The protocol is designed to be
implemented by a future Android client.

## Current capabilities

- Register up to 10 folder pairs (Laptop folder ↔ simulated Other Device folder).
- Manual **Sync Now** for all folders or a selected subset.
- Detect new, modified and deleted files; preserve nested folder structures.
- SHA-256 hashing, verified transfers via temporary files and atomic replacement.
- Common-ancestor version tracking (3 versions per file recorded in SQLite).
- Persistent modify/modify conflicts: file name, both version dates, sizes,
  hashes, source device; actions **Keep Laptop**, **Keep Other**, **Keep Both**,
  **Rename manually**. Default policy: **Ask every time**.
- Deletion tombstones: a deletion never removes the other copy automatically;
  a confirmation dialog either quarantines the survivor or restores the copy.
- Interrupted-transfer recovery, duplicate-processing protection, symlink and
  path-traversal rejection, mass-deletion protection, structured logging.
- PySide6 desktop UI with Home, Folders, History, Settings and Devices screens
  that read real synchronization state from SQLite.
- Real TCP service with configurable port, UDP device discovery, manual IP
  connection, explicit device pairing and encrypted (AES-256-GCM) sessions.
- Chunked, hash-verified bidirectional file transfer with resume after an
  interrupted upload; the network layer reuses the Milestone 1 engine.

## Architecture

```
SyncLink/
├── desktop/                  Windows desktop application
│   ├── main.py               entry point (GUI + --sync headless mode)
│   ├── sync_engine.py        two-way sync orchestration
│   ├── file_watcher.py       debounced polling watcher for auto sync
│   ├── conflict_manager.py   conflict creation and non-destructive resolution
│   ├── database.py           SQLite metadata store (thread-safe)
│   ├── hashing.py            SHA-256 helpers
│   ├── file_safety.py        path validation, verified copy, quarantine
│   ├── transfer.py           journalled transfers + interruption recovery
│   ├── state.py              file-version helpers
│   ├── models.py             desktop model exports
│   ├── logging_setup.py      console + rotating file logging
│   ├── network/              TCP server/client, UDP discovery, pairing, crypto
│   │   ├── crypto.py         Ed25519 identity, X25519 + AES-GCM sessions
│   │   ├── server.py         authenticated TCP service and file operations
│   │   ├── client.py         peer connection, chunked upload/download
│   │   ├── discovery.py      UDP broadcast advertise/listen with expiry
│   │   ├── remote.py         RemoteRoot adapter for the existing engine
│   │   └── manager.py        lifecycle, pairing, state and engine bridge
│   └── ui/                   theme, dialogs, pages, main window
├── shared/                   platform-neutral data contracts
│   ├── constants.py          app, device, policy, network and event constants
│   ├── models.py             dataclasses shared with future Android client
│   ├── protocol.py           JSON envelope and message factories
│   └── network_protocol.py   framing, device info, inventory payloads
├── tests/                    pytest suite
├── docs/SYNC_PROTOCOL.md     contract the Android client must implement
├── data/                     default database and log location (gitignored)
└── requirements.txt
```

Data structures live once in `shared/models.py`; desktop modules import them
instead of duplicating model definitions. Metadata lives in
`data/synclink.db` (configurable with `--db`). The persistent Ed25519 device
key lives beside the database as `identity.key` with owner-only permissions.

**Network integration:** there is still only one sync engine. A `RemoteRoot`
adapter makes the peer's folder look like the existing "other" root to
`SyncEngine`, so conflict detection, ancestors, tombstones, quarantine and the
transfer journal are unchanged. No file is written by the raw transport without
the engine's hash verification and journal entry.

### Detection strategy

A side is considered *changed* only when its current hash differs from the
stored **common ancestor hash**. Modification timestamps are informational and
are displayed in conflict dialogs, but they never decide sync direction. If both
sides changed from the ancestor to different hashes, a conflict is recorded and
processing of that path stops until the user resolves it.

## Network architecture

- **Discovery (UDP):** each service advertises `{device_id, name,
  protocol_version, port, public_key}` every 3 seconds on UDP port 47822.
  Peers expire after 10 seconds of silence. A manual IP field is always
  available when broadcast is blocked.
- **Service (TCP):** one listener per device on port 47821 by default
  (configurable in the UI or with `--port`). Frames are 4-byte length +
  JSON. Handshake frames are plaintext identity/challenge messages; **all
  frames after authentication are AES-256-GCM encrypted** with a fresh
  ephemeral X25519 session key and strictly increasing sequence numbers.
- **Pairing:** the peer displays a random one-time code (about 144 bits).
  The connecting device proves knowledge with HMAC-SHA256 over the server's
  one-time challenge; the code itself is never transmitted or logged. The
  server stores the peer's Ed25519 public key after approval. Later sessions
  use a challenge signed by that key. Replayed challenges and out-of-order
  encrypted frames are rejected.
- **Operations (authenticated API):** `ping`, `inventory_request`,
  `file_request` (chunked download), `file_put` + `file_chunk` (chunked upload
  with resume), `file_copy` (peer-side duplicate, used by Keep Both),
  `quarantine`, `goodbye`, `error`.
- **Transfer format:** 64 KiB chunks carried as base64 in `file_chunk`
  frames. The receiver stages bytes in `.synclink/incoming/<transfer_id>.part`,
  verifies SHA-256, and only then atomically replaces the destination. An
  interrupted upload resumes from the acknowledged byte offset with the same
  transfer id.
- **Connection states:** disconnected, discovering, device_found,
  pairing_required, connected, syncing, synced, connection_lost, error.

Discovery is **not** trust. A visible device still needs the pairing code.

## Installation — Kali Linux

Python 3.10+ is recommended (Python 3.14 was used during development).
Kali marks the system Python as externally managed, so use a virtual
environment:

```bash
cd ~/Projects/SyncLink
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

For the Qt offscreen smoke tests or a headless server, no display server is
needed. For the GUI, ensure a desktop session is available.

## Installation — Windows 10/11

1. Install Python 3.11+ from python.org (tick **Add Python to PATH**).
2. Open PowerShell in the project folder:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt
```

PySide6 ships prebuilt wheels for Windows, so no compiler is required.

## Running the desktop application

```bash
# Linux / Kali
.venv/bin/python desktop/main.py

# Windows
.\.venv\Scripts\python.exe desktop/main.py
```

Optional arguments:

```bash
python desktop/main.py --db /path/to/metadata.db --data-dir /path/to/data
python desktop/main.py --sync          # one headless local sync, no window
python desktop/main.py --serve --port 47821 --pair-code ABC...  # headless peer
```

On first launch, open **Folders → Add Folder**, name the pair, and choose the
two local folders. Then press **Sync Now**. **Auto Sync** is off by default;
enable it in Settings to react to file changes.

For two devices, on each one open **Devices → Start Service**. On the device
that will approve the connection, press **Generate Pairing Code** and share that
code out-of-band (read it aloud / type it). On the other device, either select a
discovered peer and connect, or enter the peer's IP and port under **Connect
Manually** with the code. Once connected, register equivalent folder pairs on
both devices (same pair name); they are bound automatically on the first
inventory exchange. Press **Sync with Peer** to run the existing engine against
the remote folder. **Sync Now** on Home continues to sync the two local folders.

## Running tests

```bash
.venv/bin/python -m pytest tests -q
```

The suite covers detection in both directions, hash verification, folder
structure preservation, conflicts and all four resolution actions, deletion
confirmation and restore, restart recovery, interrupted transfers, duplicate
sync prevention, path traversal/symlink protection, mass deletion protection,
multiple folders, real TCP/UDP integration tests (including a separate OS
process), pairing rejection, resume, conflict/deletion protection over the
network and a headless UI smoke test.

## Testing two devices

On one computer you can run two independent instances on different ports and
databases:

```bash
# Device B (headless peer)
.venv/bin/python desktop/main.py --db /tmp/deviceB/synclink.db \
  --data-dir /tmp/deviceB --serve --port 47822 --pair-code "$(openssl rand -base64 18)"

# Device A (GUI or headless client), from another terminal
.venv/bin/python desktop/main.py --db /tmp/deviceA/synclink.db --data-dir /tmp/deviceA
```

In Device A's Devices screen, connect to `127.0.0.1:47822` with the code, then
press **Sync with Peer**. Peer folders are bound by matching pair name. The
automated suite does the same with real sockets (21 network tests).

## Windows 10/11 firewall

Allow only the SyncLink application on the required ports; **never disable the
Windows Firewall**. Run PowerShell as Administrator and create inbound rules
for `python.exe` during development (or `SyncLink.exe` after packaging):

```powershell
New-NetFirewallRule -DisplayName "SyncLink TCP" -Direction Inbound `
  -Protocol TCP -LocalPort 47821 -Action Allow `
  -Program "C:\Path\To\.venv\Scripts\python.exe"
New-NetFirewallRule -DisplayName "SyncLink UDP Discovery" -Direction Inbound `
  -Protocol UDP -LocalPort 47822 -Action Allow `
  -Program "C:\Path\To\.venv\Scripts\python.exe"
```

If you changed the port in Settings, use that number instead. If UDP discovery
is blocked by the network (common on guest Wi-Fi and phone hotspots), enter the
peer's IP manually; TCP still works when the port is allowed. Set Windows
network profile to **Private** for home/LAN use. Port conflicts are reported in
the Devices screen; choose another port.

## Building a Windows executable (PyInstaller)

PyInstaller is an optional packaging tool and is intentionally not a runtime
dependency:

```powershell
.\.venv\Scripts\python -m pip install pyinstaller
.\.venv\Scripts\python -m PyInstaller --noconfirm --onedir --windowed `
  --name SyncLink `
  --add-data "shared;shared" `
  --add-data "desktop;desktop" `
  desktop/main.py
```

The executable appears in `dist\SyncLink\SyncLink.exe`. Copy the `data`
directory next to it on first deployment or let the app create it.

## Known limitations

- No Android APK exists yet. The protocol is Android-compatible but no phone
  implementation was tested.
- **Hotspot compatibility has not been tested on a physical phone.** UDP
  broadcast is often blocked by routers and hotspots; manual IP connection is
  the supported fallback in that case.
- Discovery shows known devices from the local database even after UDP expiry;
  only the live discovery list removes disappeared devices.
- Pairing requires out-of-band exchange of the code; there is no QR scanner or
  certificate authority yet. The identity private key is stored locally with
  owner-only permissions but is not encrypted at rest.
- No NAT traversal, UPnP, relay, cloud service or Bluetooth transport exists.
  Both devices must be on the same reachable local network.
- Every sync hashes all files in both trees; this favours correctness over
  speed and will be slow for very large libraries.
- A folder pair is matched by name on first contact. Renaming a pair on one
  device requires a manual binding update.
- Conflict paths stay blocked until resolved; unresolved conflicts and
  deletion requests survive restarts.
- Quarantined files are retained under `<root>/.synclink/quarantine` and are
  not automatically purged; users should clean them up deliberately.
- Server-side partial uploads under `.synclink/incoming` are kept for resume;
  stale files are not automatically purged.
- Mass deletion protection pauses a folder after the configured threshold;
  resuming is a manual action.
- The watcher uses lightweight polling (size + mtime) only to schedule a sync;
  final decisions always use SHA-256.
- Physical Windows 10/11 compatibility, firewall behaviour and file locking
  have **not** been tested on a Windows machine in this milestone; all
  verification was performed on Kali Linux with real sockets.

## Future Android integration

`shared/models.py`, `shared/protocol.py` and `shared/network_protocol.py`
define the data contract, JSON envelope and framing the Android client must
implement. See [docs/SYNC_PROTOCOL.md](docs/SYNC_PROTOCOL.md) for field names,
versioning rules, pairing/encryption, transfer format and the implementation
checklist. The next milestone should build an Android client against this
transport and test it on a real phone hotspot.
