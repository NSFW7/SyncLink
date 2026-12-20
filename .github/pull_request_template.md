## What changed

<!-- Describe the change and why. Link related issues (e.g. Fixes #123). -->

## How it was tested

<!-- Be precise: which commands you ran and their results. For protocol or
     transfer changes, say whether you tested on a physical Android device
     and/or desktop-to-desktop, with SHA-256 comparison where relevant. -->

- [ ] `.venv/bin/python -m pytest -q` — result:
- [ ] `cd android && ./gradlew :app:testDebugUnitTest :app:assembleDebug` — result:
- [ ] Physical device test (if applicable):

## Checklist

- [ ] No secrets, pairing codes, keys, databases, logs, `local.properties`, or build output included.
- [ ] Protocol compatibility preserved (or updated on both platforms + docs + tests).
- [ ] Documentation updated where behavior changed (`README.md`, `docs/`, `CHANGELOG.md`).
- [ ] Changes are focused and do not alter crypto/signing configuration unintentionally.
