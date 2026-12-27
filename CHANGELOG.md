# Changelog

All notable changes to SyncLink are documented here. Format based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Version numbers below
are development milestones; the first public GitHub release will be tagged
once publication is explicitly approved (see
`docs/GITHUB_PUBLICATION_CHECKLIST.md`).

## [Unreleased]

- No unreleased changes recorded yet. Public release/push remains pending explicit owner approval.

## [0.6.1] — Stage 6: Folder Synchronization

### Added

- Two-way folder synchronization between a desktop folder pair and an Android
  SAF folder: paged manifest, preview plan, explicit apply and per-item
  acknowledgements.
- Pure decision table (`desktop/sync_decisions.py`) shared by the local engine
  and the Android planner; decisions use ancestor hashes, never timestamps.
- Conflict and deletion resolution: keep phone / keep desktop / keep both,
  confirm or restore deletions, desktop quarantine instead of unlinking, and a
  mass-deletion block.
- Per-peer Android baselines (`android_sync_state`) and persisted sync plans
  with expiry, supersede and stale-item protection; uploads revalidate their
  destination at `file_put` time.
- Android sync client: SAF scanner with hash reuse, SQLite index and binding,
  preview/resolution/apply UI on top of the verified Stage 5 transfers.
- `sync_v1` capability and a rate-limited `sync_invite` when a bound desktop
  folder changes.
- Desktop and Android UI refresh, including Android Settings and User Guide screens.
- Protocol documentation (§9.8) plus Python and Kotlin tests for the new flow.

### Fixed

- UDP discovery could not run twice on one macOS host: `SO_REUSEADDR` alone
  does not allow sharing the port. `SO_REUSEPORT` is now set where available,
  and the first advertisement is sent immediately.
- GitHub Actions: installed the Qt system libraries for the Python job, moved
  the Android job to `android-actions/setup-android@v4`, and added lint to the
  Gradle invocation.
- Android-originated deletion propagation is now fail-closed: Android SAF/manifest absence is not treated as proof of deletion and does not generate desktop deletion actions. Desktop-originated deletions remain explicit.
- Android SAF hardening: scan fails closed on unidentified entries, sync preview preflights persisted read/write folder access, and transfer destination handling preserves the granted tree URI for SAF writes.
- Sync apply safety: unresolved transfers/conflicts/deletions default to skip (no silent apply).

### Verified

- Desktop Python suite (local, this prep run): **156 passed, 2 failed**. Failures are known environment-sensitive local-network discovery checks (`tests/test_hardening.py::test_real_interface_discovery`, `tests/test_network.py::test_discovery_detects_device`).
- Android (local): `:app:testDebugUnitTest` and `:app:assembleDebug` passed.
- Previous Stage 6 physical-device synchronization was owner-reported; no new physical-device smoke test was run in this audit.

## [0.5.0] — Stage 5: File Transfer Engine

### Added

- Android→desktop uploads via the native multi-file picker, streamed in
  64 KiB chunks over the existing encrypted session; desktop verifies
  SHA-256 and atomically publishes.
- Desktop→Android downloads: browse a desktop folder pair's inventory, save
  into a registered SAF folder through a verified temp file.
- Transfer history UI with progress, state, cancel, retry, and clear-completed;
  persisted across restarts (active transfers become Interrupted and can resume).
- Interrupted-transfer recovery: upload resume from the desktop-acknowledged
  offset; download resume by appending to the partial SAF temp file.
- `pair_list` and `file_cancel` messages (protocol v1 compatible extensions).
- Overwrite confirmation for duplicate filenames on both platforms, strict
  filename/path sanitization mirrored on Android and desktop.
- Python Stage 5 protocol tests (`tests/test_transfer_stage5.py`) and Kotlin
  transfer unit tests.

### Fixed

- Desktop empty-file downloads (`file_request` for a 0-byte file).
- Desktop upload client no longer loads whole files into memory.
- Android publish step: `renameTo()` on a `fromSingleUri` document throws;
  temp files are now renamed as folder children with a copy fallback.

### Verified

- Physical Galaxy S7 (Android 8.0) ↔ Kali desktop over phone hotspot:
  small/large/150 MiB uploads, downloads, cancel, disconnect-resume — all
  SHA-256 matched, including a 150 MiB download resumed after a mid-transfer
  server kill.

## [0.4.0] — Stage 4: Android Folder Access

### Added

- SAF folder registration with persistent read/write grants (read-only
  fallback), persisted across restarts with permission-status refresh.
- Folder browser: nested `DocumentFile` navigation, breadcrumbs, empty and
  error states, graceful missing-metadata handling.
- Removal releases the persisted permission without touching files.

## [0.3.0] — Stage 3: Cross-platform pairing compatibility

### Fixed

- Canonical unpadded base64url on the wire (tolerant decoding of padded input).
- HKDF share canonicalization and constant-time MAC comparison so Kotlin and
  Python derive identical session keys from either representation.

### Added

- `tests/test_android_compat.py` cross-platform wire tests and deterministic
  Stage 1 vectors regenerated in canonical form.

## [0.2.0] — Stage 2: Device connection and pairing

### Added

- Android app (`com.synclink.android`) with TCP connection UI, one-time-code
  pairing, and trusted-device (Ed25519 signature) reconnection.
- Encrypted sessions interoperable with the desktop (X25519 + HKDF-SHA256 +
  AES-256-GCM, Bouncy Castle on Android).

## [0.1.0] — Stage 1: Project foundation

### Added

- Shared protocol/data model (`shared/`), desktop sync engine with SQLite
  metadata, folder pairs, conflict/deletion handling, verified local
  transfers, and the PySide6 desktop application.
- Local-network transport between desktop instances: UDP discovery, TCP
  service, pairing, encrypted chunked transfers with resume.
