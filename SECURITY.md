# Security Policy

## Status

SyncLink is **pre-release software** being prepared for its first public
GitHub release. It has not undergone an independent professional security
audit. Treat it as beta software and protect your data accordingly: keep
pairing codes private, only pair with devices you own or trust, and keep
backups of important files.

## Reporting a vulnerability

**Do not open a public issue for security vulnerabilities.**

Preferred channel (once the repository is public): GitHub's private
vulnerability reporting (**Security → Report a vulnerability**). Until that is
enabled, contact the project maintainer through the repository owner's
preferred private channel and clearly mark the report as a security issue.
Do not invent or guess a security email address — none is published yet; the
maintainer will confirm the reporting contact before publication (see
`docs/GITHUB_PUBLICATION_CHECKLIST.md`).

Please include: affected component (desktop/Android/protocol), reproduction
steps, impact, and suggested fix if you have one. Reports are handled on a
best-effort basis by the maintainer.

## What SyncLink does to protect you

Verified in the current implementation:

- **Encrypted sessions:** after authentication, every frame is encrypted with
  AES-256-GCM using a fresh ephemeral X25519 session key (HKDF-SHA256 key
  derivation). Frame sequence numbers are bound into the AEAD tag; replayed or
  reordered frames are rejected.
- **Pairing:** a one-time, high-entropy code is proven by HMAC-SHA256 over a
  fresh single-use challenge. The code itself is never transmitted, logged, or
  stored by the server.
- **Trusted devices:** after pairing, the peer's Ed25519 public key is stored
  and later connections require a valid signature over a fresh challenge.
  Unknown devices are rejected.
- **Integrity:** every transferred file is SHA-256 verified before it is
  installed; mismatches discard the staged file and leave the destination
  untouched.
- **Path safety:** relative paths are validated (no `..`, absolute paths,
  drive prefixes, NUL/control characters, or internal `.synclink` components);
  symlinks are not followed by the desktop sync engine; desktop writes are
  restricted to configured folder-pair roots and Android writes to
  SAF-granted folders only.
- **No cloud, no accounts, no telemetry:** communication is direct device-to-
  device over the local network.

## Known security limitations

- The desktop Ed25519 private key (`identity.key` next to the database) is
  stored with owner-only file permissions but is **not encrypted at rest**.
  Anyone with read access to that file can impersonate the desktop. Protect
  the data directory accordingly.
- Android identity material is stored in app-private storage; a rooted device
  or device backup extraction (backups are disabled in the manifest) could
  expose it.
- Pairing codes must be exchanged out-of-band. Anyone who learns a fresh code
  within its validity window can pair. Codes are single-use and short-lived;
  never reuse or share them publicly, and redact them from screenshots/logs.
- There is no certificate authority, revocation list UI, or key-rotation flow
  yet. To un-trust a device today, remove its record from the desktop database
  (`devices` table) — ask in a support issue if you need guidance.
- Test vectors under `android/app/src/test/resources/` contain **synthetic**
  keys generated for interoperability tests. They are not real credentials and
  are never used by the running app.
- This project has not had an independent security audit. Cryptography uses
  established libraries (`cryptography` on desktop, Bouncy Castle on Android)
  rather than hand-rolled primitives, but protocol-level review is limited to
  the project's own tests.

## Scope

In scope: pairing/authentication, encrypted transport, transfer integrity,
path handling, Android permission use, and any issue that lets an unauthenticated
network peer read or overwrite files.

Usually out of scope: issues requiring physical access to an unlocked device,
compromised OS/user accounts, or social engineering of pairing codes.
