# Contributing to SyncLink

Thank you for considering a contribution. SyncLink is a local-network file
transfer and synchronization project (Kotlin/Android + Python/desktop);
contributions that keep it secure, offline-first, and well tested are welcome.

## Ground rules

- **Do not change the wire protocol casually.** The JSON framing, message
  types, and cryptographic handshakes in `docs/SYNC_PROTOCOL.md` are a contract
  between the Android app and the desktop. Protocol changes need tests on both
  sides and a note in the changelog.
- **Never commit secrets or local data** — no private keys (`*.key`, keystores),
  databases (`data/`), logs, pairing codes, `local.properties`, or build output.
  The `.gitignore` covers these; check `git status` before committing.
- **Keep changes focused.** One concern per pull request where possible.
- **Preserve compatibility:** Android `minSdk 26`, protocol version 1, and the
  existing pairing flow must keep working unless a change explicitly updates
  them everywhere (desktop, Android, docs, tests).

## Development setup

### Desktop (Python)

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Python 3.10+ is required (developed/tested on 3.14). Tests use real loopback
sockets and temporary directories; the Qt smoke test runs offscreen
(`QT_QPA_PLATFORM=offscreen` is handled by the test suite).

### Android (Kotlin)

Requirements: JDK 17, Android SDK platform 34.

```bash
cd android
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleDebug
```

`local.properties` (SDK path) is machine-local and gitignored — create it via
Android Studio or `sdkmanager` setup, never commit it.

## Reporting bugs

Use the **Bug report** issue template. Include:

- Device/OS versions (e.g. Samsung Galaxy S7, Android 8.0; Kali Linux + Python version).
- Exact steps to reproduce, expected vs. actual behavior.
- Relevant log excerpts **with secrets removed** (no pairing codes, keys, IPs
  of real networks beyond what is needed, or file contents).
- Whether it happens on the desktop GUI, the headless server, Android, or both.

For security vulnerabilities, follow [SECURITY.md](SECURITY.md) instead of
opening a public issue.

## Requesting features

Use the **Feature request** template. Explain the user problem first, then the
proposed behavior. Folder synchronization is preview-and-apply; unattended
background synchronization, auto-apply and cloud features are out of scope
unless the roadmap changes.

## Pull requests

1. Fork and branch from the current development branch.
2. Make the change with tests:
   - Python changes: add/extend tests under `tests/`.
   - Android changes: add/extend JVM tests under
     `android/app/src/test/`.
   - Protocol changes: cover both platforms (see
     `tests/test_android_compat.py` and `tests/test_transfer_stage5.py` for the
     cross-platform patterns).
3. Run the full suites:
   - `.venv/bin/python -m pytest -q`
   - `cd android && ./gradlew :app:testDebugUnitTest :app:assembleDebug`
4. Update documentation you touched (`README.md`, `docs/`, `CHANGELOG.md`).
5. Open the PR using the pull request template; describe what changed, how it
   was tested, and any limitations. Link related issues.

## Code style

- Python: standard formatting, `from __future__ import annotations` where the
  module already uses it, type hints on new public APIs.
- Kotlin: official Kotlin code style (`kotlin.code.style=official` is set),
  coroutines-friendly, no blocking I/O on the main thread.
- Editor settings live in `.editorconfig` (UTF-8, LF, 4-space indent for
  Python/Kotlin, 2-space for XML/JSON/YAML).

## Testing notes

- Physical-device testing (Android 8.0 device + desktop on the same
  hotspot/Wi-Fi) is the source of truth for transfer claims; automated tests
  alone are not sufficient for protocol changes. Say clearly in your PR what
  was tested where.
- Never paste real pairing codes, private keys, or personal file names from
  real devices into issues, tests, or screenshots.
