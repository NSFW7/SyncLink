# GitHub Publication Checklist

Target release: **v0.6.0 (Stage 6)**.

Status legend: **COMPLETE** (verified), **NEEDS REVIEW** (done, owner should
confirm), **BLOCKED** (needs owner input/approval), **NOT STARTED**.

| Item | Status | Notes |
| --- | --- | --- |
| README complete | NEEDS REVIEW | Updated for v0.6.0 (Stage 6 sync, verified counts); owner to confirm tone/claims. |
| Project description prepared | COMPLETE | GitHub About text is in the final report; set it when creating the repo. |
| GitHub topics prepared | COMPLETE | List in the final report; apply when creating the repo. |
| Licence approved and added | COMPLETE | Owner approved the MIT licence. `LICENSE` added with `Copyright (c) 2026 SyncLink contributors`; `CITATION.cff` is MIT and now points at `https://github.com/NSFW7/SyncLink` with version 0.6.0. |
| Security documentation complete | NEEDS REVIEW | `SECURITY.md` + `docs/security.md`; reporting contact still to configure (see below). |
| Security contact configured | **BLOCKED** | No security email invented. Enable GitHub private vulnerability reporting at repo creation, or provide an address. |
| Contribution documentation complete | NEEDS REVIEW | `CONTRIBUTING.md`. |
| Changelog complete | COMPLETE | `CHANGELOG.md` covers Stages 1–6. |
| Code of conduct added | COMPLETE | Contributor Covenant 2.1 in `CODE_OF_CONDUCT.md`. |
| Support documentation added | COMPLETE | `SUPPORT.md`. |
| Screenshots captured | NEEDS REVIEW | Genuine Stage 5 Android screenshots (connected, folder browser, verifying, interrupted, duplicate dialog, completed) plus an offscreen grab of the real desktop GUI window in `docs/screenshots/`. The connected shot's hotspot IP has been masked (original kept locally outside the repo); no codes/keys/personal files are visible. Stage 6 sync screenshots are not captured yet (optional). Owner to confirm final selection. |
| Architecture diagram added | COMPLETE | Mermaid in README + `docs/architecture.md`. |
| Installation instructions verified | NEEDS REVIEW | Commands mirror the verified Kali/Android setup; owner to sanity-check on a clean machine. |
| Android build verified | COMPLETE | `assembleDebug` + `lintDebug` pass; release is unsigned/debug-only until a keystore exists. |
| Python tests verified | COMPLETE | 145 passed (macOS locally and Ubuntu in GitHub Actions, run #2 on `aeafdb5`). |
| Android tests verified | COMPLETE | 60 JVM tests passed; debug APK builds; `lintDebug` reports 0 errors / 24 warnings (local and GitHub Actions). |
| GitHub Actions CI prepared | COMPLETE | `.github/workflows/ci.yml` ran successfully on GitHub: both jobs green in run #2 (`aeafdb5`). |
| Stage 6 physical-device verification | NEEDS REVIEW | Owner reports successful two-way sync, conflict and deletion testing; device details are not documented yet. |
| Issue templates created | COMPLETE | Bug / feature / question YAML forms. |
| Pull request template created | COMPLETE | `.github/pull_request_template.md`. |
| Git ignore reviewed | COMPLETE | Python, Android/Gradle, keystores, `local.properties`, data/DB/logs covered; verified with `git check-ignore`/`git status`. |
| Git history checked for secrets | COMPLETE | Single baseline commit scanned; no credential patterns found. Untracked local data (`data/`, `local.properties`) is ignored and must stay out of the first public commit. |
| No private signing keys exposed | COMPLETE | No keystore files in repo; release signing documented as owner-operated, out-of-tree. |
| No personal test data exposed | NEEDS REVIEW | Synthetic Stage 1 vectors contain generated test keys (test-only). Phone/desktop test files from Stage 5 verification live outside the repo in `/tmp` and were deleted from the device. Owner to confirm comfort with publishing the vectors. |
| Release notes prepared | NEEDS REVIEW | Stage 6 draft at `docs/releases/v0.6.0-stage6.md`; Stage 5 notes at `docs/releases/v0.5.0-stage5.md`. Do not publish until approved. |
| Social preview prepared | NEEDS REVIEW | `docs/branding/social-preview.svg` (+ PNG if rasterized); upload in repo Settings manually after creation. |
| Repository metadata prepared | NEEDS REVIEW | Repository description is set on GitHub; topics are still empty and the social preview is not uploaded. |
| Author details confirmed | COMPLETE | Published identity: NSFW7 (author/maintainer), https://github.com/NSFW7. No legal name or personal website is published. |
| Licence confirmed | COMPLETE | MIT confirmed by owner; see licence row above. |
| Branding (banner/logo) | NEEDS REVIEW | `docs/branding/banner.svg`; Android adaptive icon added in-app. |
| Final publication approval received | **BLOCKED** | Owner must approve commit/push/release explicitly. Nothing has been committed or pushed by this preparation. |

## Screenshots still needed from the owner

None required. Optional polish: a desktop **Devices** screen capture showing
the service running with a pairing code (redact the code), if desired.
