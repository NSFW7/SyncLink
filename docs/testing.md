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

Stage 6 baseline: **145 tests, 145 passed** on macOS, and the same suite is
green in GitHub Actions on Ubuntu. This includes the two UDP discovery tests,
which share the discovery port through `SO_REUSEPORT`.

## Android JVM tests

From `android/` (JDK 17, Android SDK 34):

```bash
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleDebug
./gradlew :app:lintDebug   # needs network on first run to fetch lint deps
```

Stage 6 baseline: **60 passed, 0 failed, 0 skipped** (45 from Stages 1–5 plus
15 sync tests for models, path rules, index diffing, the SAF scanner with fake
sources and the apply engine with a fake transport/runner). The debug APK
builds and `lintDebug` passes with **0 errors and 24 warnings**. The same
Gradle tasks are green in GitHub Actions.

## Physical-device testing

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

Stage 6 synchronization was tested on physical devices by the project owner,
who reports successful two-way sync, conflict handling and deletion tests.
Device models and Android versions are not published yet.

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs the Python suite and the
Android JVM tests + debug build on pushes and pull requests. It does not
publish artifacts or releases.
