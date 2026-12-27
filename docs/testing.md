# Testing

SyncLink is tested at three levels: Python unit/integration tests over real
loopback sockets, Android JVM unit tests, and manual physical-device tests.
Claims in the README are based on these suites plus device testing — re-run
them locally before trusting any result.

## Python tests

From the repository root (virtualenv with `requirements-dev.txt` installed):

```bash
.venv/bin/python -m pytest -q
# subset examples:
.venv/bin/python -m pytest -q tests/test_network.py tests/test_transfer_stage5.py
.venv/bin/python -m pytest -q tests/test_android_compat.py
```

Coverage includes: local sync engine, detection/conflicts/deletions,
hardening (traversal, symlinks, mass deletion), real TCP/UDP networking
between independent instances (including a separate OS process), pairing
rejection/replay, Android-wire compatibility (canonical base64url, HKDF
interop), Stage 5 manual transfers (upload/download, empty files,
out-of-order/duplicate chunks, hash mismatch, cancel, resume, insufficient
storage), and Stage 6 synchronization (pure planner decisions, manifest/plan
validation and paging, TCP manifest → plan → apply → ack sessions, stale
items, blocked mass deletion, upload destination race, sync invites).

Stage 6 baseline (historical): **145 tests passed** on macOS and in Ubuntu CI at the time of that baseline.

Current local verification (v0.6.1 prep run): **156 passed, 2 failed** from `.venv/bin/python -m pytest -q` (full desktop suite). The two failures are environment-sensitive local-network discovery checks, not sync/transfer regressions:
- `tests/test_hardening.py::test_real_interface_discovery`
- `tests/test_network.py::test_discovery_detects_device`

Focused sync/transfer suites passed in this run: `tests/test_sync_planner.py tests/test_sync_session.py tests/test_sync_engine.py tests/test_sync_protocol.py tests/test_transfer_stage5.py` (**100 passed**).

## Android JVM tests

From `android/` (JDK 17, Android SDK 34):

```bash
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleDebug
./gradlew :app:lintDebug   # needs network on first run to fetch lint deps
```

Stage 6 baseline (historical): **60 passed, 0 failed, 0 skipped**; debug APK builds and `lintDebug` reported 0 errors / 24 warnings.

Current local verification (v0.6.1 prep run): `:app:testDebugUnitTest :app:assembleDebug :app:assembleRelease` **BUILD SUCCESSFUL** (Android Gradle/JDK 17). `lintDebug` was not rerun separately in this session.

## Physical-device testing

Performed on a Samsung Galaxy S7 (SM-G930V, Android 8.0 / API 26) against a
Kali Linux desktop over a phone hotspot (Stage 5). Items were verified with SHA-256
comparison between source and destination where applicable:

- Pairing with a fresh one-time code, then code-less trusted reconnect.
- Small (46 B) and large (8 MiB / 150 MiB) uploads; hashes matched on desktop.
- Downloads (46 B / 30 MiB / 150 MiB) into a registered SAF folder; hashes
  matched on the phone.
- Live progress states (Verifying → Transferring → Completed) in the UI.
- Cancel during verifying: state became Cancelled, no desktop file remained.
- Disconnect mid-download at ~16% (server killed): state Interrupted with the
  partial temp retained; after reconnect + Retry the transfer resumed and
  completed with a matching hash.
- Duplicate filename: overwrite confirmation appeared; skipping left the
  desktop file untouched.
- A publish bug found by this testing (`renameTo` on a single-URI document)
  was fixed and re-verified.

Not physically forced: phone-storage exhaustion and live permission
revocation (covered by automated tests/code paths instead).

Stage 6 synchronization was previously tested by the project owner (reported successful two-way sync, conflict handling, and deletion-handling flows). No new physical-device smoke test was run in this release-prep audit session. A Samsung SM-G930V (Android 8.0) was detected via ADB, but no device sync/transfer test was executed.

**Release safety note:** Android-side absence is fail-closed (no desktop deletion from missing SAF listing). Android-originated deletion propagation remains deferred.

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs the Python suite and the
Android JVM tests + debug build on pushes and pull requests. It does not
publish artifacts or releases.
