# GitHub Publication Checklist

Target release: **v0.6.1 (Stage 6)**.

Status legend: **COMPLETE** (verified), **NEEDS REVIEW** (done, owner should
confirm), **BLOCKED** (needs owner input/approval), **NOT STARTED**.

| Item | Status | Notes |
| --- | --- | --- |
| README complete | NEEDS REVIEW | Updated for v0.6.1 (Stage 6 sync, fail-closed deletion safety, current verification notes); owner to confirm tone/claims. |
| Project description prepared | COMPLETE | GitHub About text is in the final report; set it when creating the repo. |
| GitHub topics prepared | COMPLETE | List in the final report; apply when creating the repo. |
| Licence approved and added | COMPLETE | Owner approved the MIT licence. `LICENSE` added with `Copyright (c) 2026 SyncLink contributors`; `CITATION.cff` is MIT and now points at `https://github.com/NSFW7/SyncLink` with version 0.6.1. |
| Security documentation complete | NEEDS REVIEW | `SECURITY.md` + `docs/security.md` direct researchers to GitHub private vulnerability reporting (**Security → Report a vulnerability**). |
| Security contact configured | COMPLETE | Maintainer confirmed GitHub Private Vulnerability Reporting is enabled for the repository (use **Security → Report a vulnerability**). No email/personal contact published. |
| Contribution documentation complete | NEEDS REVIEW | `CONTRIBUTING.md`. |
| Changelog complete | COMPLETE | `CHANGELOG.md` covers Stages 1–6. |
| Code of conduct added | COMPLETE | Contributor Covenant 2.1 in `CODE_OF_CONDUCT.md`. |
| Support documentation added | COMPLETE | `SUPPORT.md`. |
| Screenshots captured | NEEDS REVIEW | Genuine Stage 5 Android screenshots (connected, folder browser, verifying, interrupted, duplicate dialog, completed) plus an offscreen grab of the real desktop GUI window in `docs/screenshots/`. The connected shot's hotspot IP has been masked (original kept locally outside the repo); no codes/keys/personal files are visible. Stage 6 sync screenshots are not captured yet (optional). Owner to confirm final selection. |
| Architecture diagram added | COMPLETE | Mermaid in README + `docs/architecture.md`. |
| Installation instructions verified | NEEDS REVIEW | Commands mirror the verified Kali/Android setup; owner to sanity-check on a clean machine. |
| Android build verified | NEEDS REVIEW | Local release-prep run: `:app:testDebugUnitTest :app:assembleDebug` BUILD SUCCESSFUL. `lintDebug` not rerun in this session. Release remains unsigned/debug-only until owner-provided keystore is configured out of repo. |
| Python tests verified | NEEDS REVIEW | Local release-prep run: full suite **156 passed, 2 failed** (environment-sensitive: `tests/test_hardening.py::test_real_interface_discovery`, `tests/test_network.py::test_discovery_detects_device`). Focused sync/transfer suite **100 passed**. Historical CI baseline (145 passed) is older. |
| Android tests verified | NEEDS REVIEW | Local release-prep run: `:app:testDebugUnitTest` passed and debug APK assembled. Historical baseline: 60 JVM tests passed / lint 0 errors, 24 warnings. |
| GitHub Actions CI prepared | NEEDS REVIEW | Workflow file exists (`.github/workflows/ci.yml`, unchanged). No new GitHub Actions run was executed in this session. |
| Stage 6 physical-device verification | NEEDS REVIEW | Samsung SM-G930V (Android 8.0/API 26, SyncLink v0.6.1/versionCode 7): UI navigation and disposable SAF folder permission grant PASS; encrypted connection/pairing PASS via ADB reverse (controlled app-path). Direct LAN blocked by guest Wi-Fi client isolation. NOT RUN on device: desktop-to-Android transfer, Android-to-desktop transfer, on-device SHA-256 verification, sync preview/apply, keep-both conflict testing. Complete Android E2E validation not claimed. |
| Issue templates created | COMPLETE | Bug / feature / question YAML forms. |
| Pull request template created | COMPLETE | `.github/pull_request_template.md`. |
| Git ignore reviewed | COMPLETE | Python, Android/Gradle, keystores, `local.properties`, data/DB/logs covered; verified with `git check-ignore`/`git status`. |
| Git history checked for secrets | COMPLETE | Single baseline commit scanned; no credential patterns found. Untracked local data (`data/`, `local.properties`) is ignored and must stay out of the first public commit. |
| No private signing keys exposed | COMPLETE | No keystore files in repo; release signing documented as owner-operated, out-of-tree. |
| No personal test data exposed | NEEDS REVIEW | Synthetic Stage 1 vectors contain generated test keys (test-only). Phone/desktop test files from Stage 5 verification live outside the repo in `/tmp` and were deleted from the device. Owner to confirm comfort with publishing the vectors. |
| Release notes prepared | NEEDS REVIEW | Stage 6 draft at `docs/releases/v0.6.1-stage6.md`; Stage 5 notes at `docs/releases/v0.5.0-stage5.md`. Updated for fail-closed deletion safety/verification notes; do not publish until approved. |
| Social preview prepared | NEEDS REVIEW | `docs/branding/social-preview.svg` (+ PNG if rasterized); upload in repo Settings manually after creation. |
| Repository metadata prepared | NEEDS REVIEW | Repository description is set on GitHub; topics are still empty and the social preview is not uploaded. |
| Author details confirmed | COMPLETE | Published identity: NSFW7 (author/maintainer), https://github.com/NSFW7. No legal name or personal website is published. |
| Licence confirmed | COMPLETE | MIT confirmed by owner; see licence row above. |
| Branding (banner/logo) | NEEDS REVIEW | `docs/branding/banner.svg`; Android adaptive icon added in-app. |
| Final publication approval received | **BLOCKED** | Owner must approve commit/push/release explicitly. Nothing has been committed or pushed by this preparation. |

## Release-scope notes (Final 5.3)

- Included in proposed v0.6.1 scope: Stage 4B.12 fail-closed Android-missing deletion safety, Android SAF scan/permission hardening, Android transfer `destinationTreeUri` SAF hardening, unresolved-transfer safety net, desktop UI refresh, Android UI refresh + Settings/User Guide.
- Deferred: Android-originated deletion propagation, protocol/schema/encryption redesign, packaging/signing automation, stale `github/` snapshot.
- Known environment-sensitive local test failures (not sync regressions): `tests/test_hardening.py::test_real_interface_discovery`, `tests/test_network.py::test_discovery_detects_device`.

## Screenshots still needed from the owner

None required. Optional polish: a desktop **Devices** screen capture showing
the service running with a pairing code (redact the code), if desired.
