# SyncLink — Your Offline Sync App

![SyncLink banner](docs/branding/banner.svg)

**Your files. Your devices. Your network.**

SyncLink transfers files directly between an Android phone and a desktop
computer over your local network. Put both devices on the same Wi-Fi network —
or connect the phone to a desktop-hosted hotspot — pair them once with a
one-time code, and move files in either direction over an encrypted
connection. Stage 6 adds two-way folder synchronization between a phone
folder and a desktop folder pair, always with a preview before anything is
applied. No cloud storage, no account, and no internet connection required.

## Project status

| Stage | Scope | Status |
| --- | --- | --- |
| 1 | Project foundation (shared protocol, data model, desktop engine) | Complete |
| 2 | Device connection and pairing | Complete |
| 3 | Cross-platform pairing compatibility | Complete |
| 4 | Android folder access (SAF) | Complete |
| 5 | Bidirectional file transfer engine | Complete |
| 6 | Two-way folder synchronization (preview → apply) | Complete — automated tests pass on both platforms; physical-device testing owner-reported |

**v0.6.1 is publicly released** (source release): https://github.com/NSFW7/SyncLink/releases/tag/v0.6.1

The project remains beta software. Known validation limitations are documented below and in
[docs/GITHUB_PUBLICATION_CHECKLIST.md](docs/GITHUB_PUBLICATION_CHECKLIST.md).

## Features

Implemented in the current codebase:

- **Android → desktop uploads** — pick files with the native Android picker,
  choose a desktop folder pair, stream in 64 KiB chunks; the desktop verifies
  SHA-256 before atomically installing the file.
- **Desktop → Android downloads** — browse files offered by a desktop folder
  pair, pick a destination, and write through the Android Storage Access
  Framework (SAF) into a registered folder.
- **Local-network communication** — plain TCP on port 47821 (manual IP entry on
  Android; UDP discovery on 47822 exists between desktop instances).
- **Device pairing** — one-time code proven with HMAC-SHA256 over a fresh
  challenge; the code itself is never sent or stored.
- **Trusted-device reconnection** — after first pairing, devices authenticate
  with Ed25519 signatures; no code is needed again.
- **Encrypted communication** — ephemeral X25519 exchange + HKDF-SHA256 +
  AES-256-GCM session encryption with strict sequence numbers.
- **Android folder selection & browsing** — register folders with persistent
  read (and, for downloads, write) permission; browse nested folders with
  empty/error states.
- **Transfer progress UI** — filename, direction, size, transferred bytes,
  percentage, sampled speed, and state (Queued → Connecting → Transferring →
  Verifying → Completed/Cancelled/Failed/Interrupted).
- **Cancellation & retry** — cancel an active transfer; retry failed or
  interrupted transfers from the history list.
- **Interrupted-transfer recovery** — uploads resume from the desktop's
  acknowledged offset; downloads resume by appending to the verified partial
  temp file. Files are published only after SHA-256 verification.
- **SHA-256 integrity verification** — end-to-end on both platforms.
- **Duplicate-file handling** — existing destination files require explicit
  overwrite confirmation on both upload and download.
- **Two-way folder synchronization** — bind an Android SAF folder to a desktop
  folder pair, scan both sides, review a preview (send / receive / deletions /
  conflicts), then apply. Nested folder structure is preserved in both
  directions.
- **Safe conflict and deletion handling** — ancestor-hash comparison (never
  timestamps), explicit decisions for every conflict or deletion, quarantine
  instead of unlinking on the desktop, and a mass-deletion block.
- **Change detection without re-reading everything** — the phone reuses hashes
  for files whose size and modification time are unchanged; the desktop folder
  watcher can send a rate-limited `sync_invite` hint to capable phones.

Screenshots from the real Android app (Stage 5 UI) are in
[docs/screenshots/](docs/screenshots/):

<p>
  <img src="docs/screenshots/android-connected.png" alt="Android app connected to the desktop" width="210">
  <img src="docs/screenshots/android-folder-browser.png" alt="Android folder browser" width="210">
  <img src="docs/screenshots/android-transfer-verifying.png" alt="File transfer in progress" width="210">
  <img src="docs/screenshots/desktop-gui.png" alt="Desktop application home screen" width="420">
</p>

## Technology stack

- **Android:** Kotlin, Android SDK 34 (minSdk 26 / Android 8.0), AndroidX,
  Material Components, Bouncy Castle, Gson, Storage Access Framework.
- **Desktop:** Python 3.10+ (developed and tested on 3.14), PySide6 GUI,
  `cryptography` package, SQLite.
- **Networking/cryptography:** TCP + length-prefixed JSON framing, AES-256-GCM,
  X25519, Ed25519, HKDF-SHA256, HMAC-SHA256, SHA-256.
- **Build:** Gradle 8.7 wrapper, Android Gradle Plugin 8.5.2, Kotlin 1.9.24.

## Architecture

```mermaid
flowchart LR
    subgraph Phone["Android phone (Kotlin)"]
        A["SAF folders<br/>uploads / downloads / sync"]
        AV["MainViewModel + TransferService"]
        SY["AndroidSyncEngine<br/>manifest → preview → apply"]
        PC["PeerClient<br/>X25519 + AES-GCM"]
        A --- AV
        AV --- SY
        AV --- PC
    end
    subgraph Desktop["Desktop (Python)"]
        SV["NetworkServer<br/>pairing, file operations, sync sessions"]
        ENG["SyncEngine + SQLite<br/>pairs, journal, plans, resume state"]
        FS["Folder pair roots<br/>verified temp files + atomic publish"]
        SV --- ENG --- FS
    end
    PC -->|"TCP 47821, encrypted frames<br/>file_put / file_chunk / file_request<br/>sync_manifest / sync_plan / sync_apply"| SV
```

For details see [docs/architecture.md](docs/architecture.md) and the wire
contract in [docs/SYNC_PROTOCOL.md](docs/SYNC_PROTOCOL.md).

## Installation

### Desktop (Kali Linux or other Linux)

```bash
cd SyncLink
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

Kali marks the system Python as externally managed, so use the virtual
environment as above. To also install test dependencies:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
```

### Android

Requirements: JDK 17 and the Android SDK (platform 34). Build a debug APK:

```bash
cd android
./gradlew :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Full instructions, including SDK setup and release-signing notes, are in
[docs/installation.md](docs/installation.md).

## Running SyncLink

1. **Start the desktop service.** GUI: open the app, register a folder pair
   (Folders → Add Folder), then Devices → Start Service and **Generate Pairing
   Code**. Headless:

   ```bash
   .venv/bin/python desktop/main.py --serve --port 47821 --discovery-off \
     --db data/synclink.db --data-dir data --pair-code "<one-time code>"
   ```

   The headless mode needs an existing database with a folder pair (create one
   in the GUI first, or reuse a data directory that already has one). It prints
   a JSON line with the device ID and port when ready.

2. **Find the desktop's local IP** (for example `ip -4 addr` on Linux) and put
   the phone on the same Wi-Fi — or join the phone to a desktop-hosted hotspot
   (or the desktop to the phone's hotspot) and use the desktop's hotspot IP.

3. **Pair on Android:** enter the desktop IP and port `47821`, type the
   one-time code into the pairing field, and tap **Connect**. Later connections
   need no code — the device is trusted.

4. **Select folders on Android:** in the Folders card tap **Add Folder** and
   grant access with the system picker. Registered folders persist across app
   restarts and double as download destinations.

5. **Upload:** tap **Upload Files**, pick files, choose the desktop folder
   pair, and confirm any overwrite prompt.

6. **Download:** choose a destination in the Transfers card, tap **Download
   Files**, pick the desktop folder pair and file, and confirm any overwrite
   prompt.

7. **Reconnect:** just tap **Connect** again (no code). Interrupted transfers
   keep a Retry button and resume where safe.

8. **Sync a folder pair:** tap **Sync Now**, choose the desktop folder pair and
   the phone folder, review the preview, resolve any conflicts or deletions,
   then tap **Apply**.

Phone-hotspot pairing uses the same steps — hotspot clients must be able to
reach the desktop on TCP 47821; manual IP entry is used because broadcast
discovery (desktop-to-desktop only) is often blocked on hotspots. See
[docs/usage.md](docs/usage.md) for the full walkthrough.

## Testing

```bash
# Python (from the repository root)
.venv/bin/python -m pytest -q

# Android JVM tests + debug build (from android/)
./gradlew :app:testDebugUnitTest :app:assembleDebug
./gradlew :app:lintDebug   # optional; requires network on first run
```

Current local verification (v0.6.1 prep run): full Python suite **156 passed, 2 failed** (`.venv/bin/python -m pytest -q`) — the 2 failures are known environment-sensitive local-network discovery checks (`tests/test_hardening.py::test_real_interface_discovery`, `tests/test_network.py::test_discovery_detects_device`), not sync/transfer regressions. Android Gradle **`:app:testDebugUnitTest :app:assembleDebug :app:assembleRelease` BUILD SUCCESSFUL** (JDK 17). Stage 5 physical-device transfer behavior was previously verified on Samsung SM-G930V (Android 8.0); Stage 6 sync was previously owner-reported. No new end-to-end pairing/transfer/sync smoke test was claimed in this session beyond build/install checks. See [docs/testing.md](docs/testing.md).

## Limitations

- **No unattended synchronization.** Phone sync is preview-then-apply: a
  `sync_invite` only hints that a folder changed, and nothing is applied
  without the user confirming the plan. There is no background service yet.
- **Android-originated deletion propagation is disabled (fail-closed).** If an Android file is missing from a SAF listing/manifest, SyncLink does not treat that absence as proof of deletion and will not delete the desktop copy. Desktop-originated deletions still require explicit confirmation.
- **Manual transfers flatten paths:** one-off downloads are saved by basename
  into the chosen Android folder. Synchronization preserves the folder
  structure.
- **Folder permissions:** folders added before Stage 5 hold read-only grants;
  remove and re-add them to grant write access for downloads. Android writes
  never bypass SAF.
- **Desktop memory:** the desktop download path builds its chunk list in
  memory (pre-existing behavior); Android streaming is bounded-memory.
- **Storage:** transfers are capped at 2 GiB per file; source files are never
  modified or deleted by a transfer.
- **Identity key at rest:** the desktop Ed25519 private key (`identity.key`
  beside the database) has owner-only file permissions but is not encrypted.
- **Same network only:** no cloud, relay, NAT traversal, or internet required
  or used. Development and physical-device testing were done on Kali Linux;
  the Python suite also passes on macOS, but **Windows desktop support is
  unverified**.

More detail in [docs/architecture.md](docs/architecture.md) and
[SECURITY.md](SECURITY.md).

## Roadmap

- **Stage 6 (complete):** two-way folder synchronization with preview,
  conflict and deletion resolution, on desktop and Android.
- **Next:** automatic background monitoring and auto-apply for non-destructive
  changes, UDP discovery on Android, Windows desktop verification, and future
  production signing/packaging work (signed release artifacts/installers).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Bug reports and feature requests:
[SUPPORT.md](SUPPORT.md). Security reports: [SECURITY.md](SECURITY.md) —
please do not open public issues for vulnerabilities.

## License

SyncLink is released under the **MIT License**. See [LICENSE](LICENSE) for
the full text (Copyright (c) 2026 SyncLink contributors).

## Author

NSFW7 (author and maintainer), with contributions from SyncLink contributors.

- GitHub: https://github.com/NSFW7
- Repository: https://github.com/NSFW7/SyncLink
