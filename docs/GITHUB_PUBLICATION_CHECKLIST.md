# v0.6.1 Publication Record

Historical record for the public v0.6.1 source release. This is no longer a pre-publication approval checklist.

## Release metadata

- **Release:** v0.6.1 (Stage 6)
- **Tag:** `v0.6.1`
- **Commit:** `8d9196d43d1804f1dd1e4f8421909a279255ca60`
- **Branch:** `stage6-auto-sync`
- **Release URL:** https://github.com/NSFW7/SyncLink/releases/tag/v0.6.1
- **Maintainer:** NSFW7
- **License:** MIT (`Copyright (c) 2026 SyncLink contributors`)

## Publication tasks completed

| Item | Status | Record |
| --- | --- | --- |
| Source release published | COMPLETE | v0.6.1 GitHub release published (source archives provided by GitHub). |
| Release tag/commit | COMPLETE | Tag `v0.6.1` points to commit `8d9196d43d1804f1dd1e4f8421909a279255ca60`. |
| Release notes | COMPLETE | `docs/releases/v0.6.1-stage6.md` prepared and used for the v0.6.1 release record; includes safety/validation limitations. |
| README/docs updated for v0.6.1 | COMPLETE | README, changelog, installation/usage/testing docs, and security/support docs updated for the v0.6.1 release scope. |
| Security reporting channel | COMPLETE | GitHub Private Vulnerability Reporting enabled; `SECURITY.md` directs reports to **Security → Report a vulnerability** (no email/personal contact published). |
| Contribution/support/community docs | COMPLETE | `CONTRIBUTING.md`, `SUPPORT.md`, `CODE_OF_CONDUCT.md`, issue templates, and PR template present. |
| CI validation | COMPLETE | GitHub Actions CI run **#5** succeeded. |
| Python tests (local release-prep) | COMPLETE (with known limitation) | Full suite **156 passed, 2 failed** (environment-sensitive: `tests/test_hardening.py::test_real_interface_discovery`, `tests/test_network.py::test_discovery_detects_device`). Focused sync/transfer suite **100 passed**. |
| Android tests/build (local release-prep) | COMPLETE | `:app:testDebugUnitTest :app:assembleDebug` BUILD SUCCESSFUL (JDK 17). |
| Android lint | NOT RERUN | `lintDebug` was not rerun in the final prep session. |
| Secrets/signing hygiene | COMPLETE | No private signing keys committed. Release signing remains owner-operated and out-of-repo. |

## Physical-device validation (partial)

Samsung SM-G930V (Android 8.0/API 26, SyncLink v0.6.1/versionCode 7):

- **PASS:** UI navigation and disposable SAF folder permission grant.
- **PASS:** Encrypted connection/pairing via ADB reverse tunnel (controlled app-path).
- **BLOCKED (environment):** Direct LAN connection blocked by guest Wi-Fi client isolation.
- **NOT RUN:** Desktop-to-Android transfer, Android-to-desktop transfer, on-device SHA-256 verification, sync preview/apply, and keep-both conflict testing.

Complete Android end-to-end validation is not claimed.

## Known limitations / release caveats

- Android release APK is **unsigned** unless a private release keystore is configured outside the repository.
- No Android APK binary is attached to the v0.6.1 GitHub release.
- No prebuilt desktop installer is provided (source release only).
- Windows desktop support is unverified.
- Python full-suite includes 2 known environment-sensitive local-network discovery failures (multicast/environment limitation, not confirmed as application defects).
- Android-originated deletion propagation is deferred/fail-closed; Android-side absence cannot independently delete desktop files.
- No unattended/background synchronization.
- No new GitHub Actions run is claimed beyond the recorded successful CI run #5.

## Follow-up (post-release, optional)

- Add/refresh repository topics and social preview on GitHub.
- Add optional Stage 6 screenshots/GIFs.
- Consider a signed Android APK and desktop packaging/installers for future production distribution.
- Consider Windows verification and additional real-network end-to-end transfer/sync validation.
