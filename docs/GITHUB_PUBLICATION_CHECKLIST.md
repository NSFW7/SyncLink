# GitHub Publication Checklist

Status legend: **COMPLETE** (verified), **NEEDS REVIEW** (done, owner should
confirm), **BLOCKED** (needs owner input/approval), **NOT STARTED**.

| Item | Status | Notes |
| --- | --- | --- |
| README complete | NEEDS REVIEW | Rewritten for Stage 5; owner to confirm tone/claims. |
| Project description prepared | COMPLETE | GitHub About text is in the final report; set it when creating the repo. |
| GitHub topics prepared | COMPLETE | List in the final report; apply when creating the repo. |
| Licence approved and added | COMPLETE | Owner approved the MIT licence. `LICENSE` (and identical `github/LICENSE`) added with `Copyright (c) 2026 SyncLink contributors`; `CITATION.cff` updated to `MIT`. |
| Security documentation complete | NEEDS REVIEW | `SECURITY.md` + `docs/security.md`; reporting contact still to configure (see below). |
| Security contact configured | **BLOCKED** | No security email invented. Enable GitHub private vulnerability reporting at repo creation, or provide an address. |
| Contribution documentation complete | NEEDS REVIEW | `CONTRIBUTING.md`. |
| Changelog complete | NEEDS REVIEW | `CHANGELOG.md` (Stages 1–5). |
| Code of conduct added | COMPLETE | Contributor Covenant 2.1 in `CODE_OF_CONDUCT.md`. |
| Support documentation added | COMPLETE | `SUPPORT.md`. |
| Screenshots captured | NEEDS REVIEW | Genuine Android screenshots (connected, folder browser, verifying, interrupted, duplicate dialog, completed) plus an offscreen grab of the real desktop GUI window in `docs/screenshots/`. The connected shot's hotspot IP has been masked (original kept locally outside the repo); no codes/keys/personal files are visible. Owner to confirm final selection. |
| Architecture diagram added | COMPLETE | Mermaid in README + `docs/architecture.md`. |
| Installation instructions verified | NEEDS REVIEW | Commands mirror the verified Kali/Android setup; owner to sanity-check on a clean machine. |
| Android build verified | COMPLETE | `assembleDebug` + `lintDebug` pass; release is unsigned/debug-only until a keystore exists. |
| Python tests verified | COMPLETE | 88 passed, 2 skipped (rerun for publication prep). |
| Android tests verified | COMPLETE | 45 passed (rerun for publication prep). |
| GitHub Actions CI prepared | NEEDS REVIEW | `.github/workflows/ci.yml` created but not yet run on GitHub (no remote). |
| Issue templates created | COMPLETE | Bug / feature / question YAML forms. |
| Pull request template created | COMPLETE | `.github/pull_request_template.md`. |
| Git ignore reviewed | COMPLETE | Python, Android/Gradle, keystores, `local.properties`, data/DB/logs covered; verified with `git check-ignore`/`git status`. |
| Git history checked for secrets | COMPLETE | Single baseline commit scanned; no credential patterns found. Untracked local data (`data/`, `local.properties`) is ignored and must stay out of the first public commit. |
| No private signing keys exposed | COMPLETE | No keystore files in repo; release signing documented as owner-operated, out-of-tree. |
| No personal test data exposed | NEEDS REVIEW | Synthetic Stage 1 vectors contain generated test keys (test-only). Phone/desktop test files from Stage 5 verification live outside the repo in `/tmp` and were deleted from the device. Owner to confirm comfort with publishing the vectors. |
| Release notes prepared | NEEDS REVIEW | Draft at `docs/releases/v0.5.0-stage5.md` — do not publish until licence green. |
| Social preview prepared | NEEDS REVIEW | `docs/branding/social-preview.svg` (+ PNG if rasterized); upload in repo Settings manually after creation. |
| Repository metadata prepared | NEEDS REVIEW | Name/description/topics ready in final report; applied at repo creation. |
| Author details confirmed | **BLOCKED** | Owner name/handle/website not provided; docs use neutral “SyncLink maintainers/contributors”. |
| Licence confirmed | COMPLETE | MIT confirmed by owner; see licence row above. |
| Branding (banner/logo) | NEEDS REVIEW | `docs/branding/banner.svg`; Android adaptive icon added in-app. |
| Final publication approval received | **BLOCKED** | Owner must approve commit/push/release explicitly. Nothing has been committed or pushed by this preparation. |

## Screenshots still needed from the owner

None required. Optional polish: a desktop **Devices** screen capture showing
the service running with a pairing code (redact the code), if desired.
