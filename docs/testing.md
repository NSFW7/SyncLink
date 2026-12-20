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

Stage 6 baseline on macOS: **145 tests, 143 passed**. The two failures are the
UDP discovery tests: two discovery sockets cannot share one port on macOS, so
the second simulated device never binds. They are environment-dependent, not
transfer regressions.

## Android JVM tests

From `android/` (JDK 17, Android SDK 34):

```bash
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleDebug
./gradlew :app:lintDebug   # needs network on first run to fetch lint deps
```

Stage 5 baseline: **45 passed, 0 failed** — Stage 1 crypto interop vectors
(10), Stage 4 folder registry/navigation/models (22), Stage 5 transfer
models/sanitizers/SHA-256/persistence (13). `lintDebug` passed.

Stage 6 adds JVM tests for the sync models, path rules, index diffing, SAF
scanner (with fake sources) and apply engine (with a fake transport/runner).
They are included in `android/app/src/test/.../sync/` but the Stage 6 Android
build has not been run yet in this environment, so their count is not part of a
verified baseline.

## Physical-device testing (Stage 5 baseline)

Performed on a Samsung Galaxy S7 (SM-G930V, Android 8.0 / API 26) against a
Kali Linux desktop over a phone hotspot. Each item was verified with SHA-256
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

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs the Python suite and the
Android JVM tests + debug build on pushes and pull requests. It does not
publish artifacts or releases.
