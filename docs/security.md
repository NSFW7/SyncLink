# Security model

This page summarises how SyncLink protects data in transit and at rest.
For reporting vulnerabilities see [SECURITY.md](../SECURITY.md). SyncLink is
pre-release software and has not had an independent professional audit.

## Threat model (brief)

SyncLink assumes a hostile local network: other devices on the same Wi-Fi or
hotspot may observe, replay, or inject traffic. It does **not** assume the
internet, cloud accounts, or a certificate authority. Physical access to an
unlocked phone/desktop and compromised OS accounts are out of scope.

## Mechanisms in use (verified in code)

| Mechanism | Where |
| --- | --- |
| Pairing proof: HMAC-SHA256(one-time code, fresh challenge); code never sent/stored/logged | `desktop/network/crypto.py`, Android `Crypto.pairingMac` |
| Trusted-device auth: Ed25519 signature over fresh challenge + server device ID | `desktop/network/server.py`, Android `PeerClient` |
| Session keys: ephemeral X25519 → HKDF-SHA256 (salt = sorted shares, info `synclink-v1-session`, 32-byte key) | both platforms |
| Confidentiality + authenticity: AES-256-GCM, 12-byte counter nonce, AD `synclink:<seq>`; strict sequence checking rejects replay/reorder | both platforms |
| Integrity: SHA-256 over every transferred file, verified before publish | both platforms |
| Path safety: relative-path validation, no traversal/absolute/drive/NUL/internal `.synclink`; symlink refusal in the desktop engine | `desktop/file_safety.py`, Android `TransferSanitizer` |
| Android storage: SAF grants only; writes go to a temp document in the granted folder and publish after verification | `AndroidTransferFiles` |
| Desktop writes: only inside configured pair roots, staged in `.synclink/incoming`, atomic replace | `desktop/network/server.py` |

Cryptographic primitives come from established libraries (`cryptography` on
desktop, Bouncy Castle on Android) — SyncLink does not hand-roll primitives.

## Data at rest

- Desktop identity private key: `identity.key` next to the SQLite database,
  owner-only permissions, **not encrypted**. Treat the data directory as a
  secret.
- Desktop database/logs and Android SharedPreferences (folder registry,
  transfer history, identity seed in app-private storage) can reveal device
  IDs, folder names, and transfer metadata. They are gitignored; backups of
  the Android app are disabled in the manifest (`allowBackup=false`).
- Synthetic interoperability test vectors in
  `android/app/src/test/resources/stage1_vectors.json` contain generated test
  keys/seeds. They are fixtures for tests only and are never used at runtime.

## Operational guidance

- Pair only with devices you own; generate a fresh code per pairing and never
  share it publicly or reuse it.
- Keep the desktop service on trusted networks; TCP 47821 has no meaning
  beyond the LAN — do not port-forward it to the internet.
- overwrites, conflict resolutions and deletions are always user-confirmed.
  The desktop quarantines deleted or displaced files under
  `.synclink/quarantine` instead of unlinking them, synchronization plans
  expire, and 20 or more proposed deletions block the plan.
- To un-trust a device, remove its row from the desktop `devices` table
  (see SECURITY.md limitations).
