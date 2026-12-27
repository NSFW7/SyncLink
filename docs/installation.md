# Installation

## Prerequisites

| Component | Requirement |
| --- | --- |
| Desktop OS | Linux (developed and tested on Kali Linux); macOS (Python suite verified); Windows **unverified**. |
| Python | 3.10+ (developed/tested on 3.14) |
| Android build | JDK 17, Android SDK platform 34, Gradle wrapper (bundled) |
| Android device | Android 8.0 (API 26) or newer |
| Network | Both devices on the same reachable LAN, or a phone/desktop hotspot |

Ports used: **TCP 47821** (SyncLink service, configurable) and **UDP 47822**
(desktop-to-desktop discovery only; Android connects by manual IP).

## Desktop — Kali Linux / other Linux

```bash
cd SyncLink
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

Kali's system Python is externally managed; always use the virtualenv.
For running the test suite additionally install:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
```

The GUI needs a desktop session (PySide6). The headless server does not need a
display.

### Desktop data directories

By default the desktop stores its database, identity key and logs in `data/`
(relative to the working directory):

- `data/synclink.db` — SQLite metadata (pairs, devices, journals)
- `data/identity.key` — Ed25519 private key (**keep private; never commit**)
- `data/synclink.log` — rotating log

Override with `--db <path>` and `--data-dir <path>`. These paths are covered
by `.gitignore`; never commit them.

## Android — build and install the debug APK

```bash
cd android
./gradlew :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Notes:

- `android/local.properties` (your local SDK path) is gitignored and
  machine-specific — create it with Android Studio or let `sdkmanager`
  tooling write it. Do not commit it.
- Do not set `org.gradle.java.home` in the committed `gradle.properties`;
  point `JAVA_HOME` at a JDK 17 locally instead.
- The debug APK is signed with the standard Android debug key. It is for
  development/testing only.
- Release signing is intentionally not configured in-repo: if no untracked `android/keystore.properties` / `SYNCLINK_KEYSTORE_*` credentials are provided, release remains unsigned. Do not commit keystores or secrets.

## Running the desktop service

GUI (recommended first run — create a folder pair and a pairing code):

```bash
.venv/bin/python desktop/main.py
```

Then: **Folders → Add Folder** (choose the two local folders for the pair),
**Devices → Start Service**, **Devices → Generate Pairing Code**.

Headless server (requires a database that already contains a folder pair,
e.g. created once in the GUI):

```bash
.venv/bin/python desktop/main.py --serve --host 0.0.0.0 --port 47821 \
  --discovery-off --db data/synclink.db --data-dir data \
  --pair-code "<one-time code>"
```

The server prints one JSON line with `device_id`, `device_name` and `port`
when ready. Stop it with Ctrl-C / SIGTERM.

Find the desktop's LAN IP, for example:

```bash
ip -4 addr
# or: hostname -I
```

## Release status and distribution

**v0.6.1 is publicly released** (source release): https://github.com/NSFW7/SyncLink/releases/tag/v0.6.1

- GitHub provides source archives for the release.
- No prebuilt desktop installer is currently provided.
- No Android APK binary is attached to the release.
- Android release builds remain unsigned unless a private release keystore is configured outside the repository.
- CI validates builds/tests but does not publish release artifacts.

### Future production signing and packaging (not yet configured)

Desktop:

1. Create a clean venv, install `requirements.txt`.
2. Run `python desktop/main.py` (GUI) or `--serve` (headless) smoke checks.
3. Package/sign desktop distribution artifacts (future work) and verify on clean machines.

Android (signed release, future production distribution work):

1. Create your own release keystore **outside** the repository, e.g.
   `keytool -genkeypair -keystore ~/release.keystore -alias synclink -keyalg RSA -keysize 2048 -validity 10000`.
   Never commit the keystore or passwords; keep them backed up and secret —
   losing the key means you can never update installs signed with it.
2. Configure signing via environment variables or a gitignored
   `keystore.properties` — **do not modify the committed build files without
   testing**, and do not reuse the debug key for public releases.
3. Consider enabling R8/minification only after testing: the current release
   build type has minification **disabled**, and Gson reflection may need
   keep rules if you turn it on.
4. Build and verify: `./gradlew :app:assembleRelease`, install on a test
   device, run pairing + a small transfer, then publish signed artifacts with
   release notes.
