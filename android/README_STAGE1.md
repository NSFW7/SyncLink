# Android (Stage 1) — SyncLink

## What’s implemented (Stage 1 only)
- Kotlin protocol models (`DeviceInfo`, `Message`) matching `shared/protocol.py` / `shared/network_protocol.py` field names.
- TCP 4-byte big-endian frame codec (`FrameCodec`) with `MAX_FRAME_BYTES=8 MiB` enforced.
- Crypto (via BouncyCastle `bcprov-jdk18on:1.78.1` for Ed25519/X25519/HKDF + JCA AES/GCM):
  - Ed25519 sign/verify (raw 32-byte pubkeys, base64url signatures/keys in wire terms).
  - X25519 ephemeral exchange (raw 32-byte shares base64url).
  - HKDF-SHA256: salt = `SHA256("|".join(sorted(localShareB64, peerShareB64)))`, info `synclink-v1-session`, 32 bytes.
  - AES-256-GCM: nonce = 12-byte big-endian `seq`, AAD = `synclink:<seq>` (ASCII), ciphertext+tag as produced by JCA; sealed frame `{"iv","ct","seq"}`.
  - Pairing MAC: `HMAC_SHA256(code_utf8, challenge_bytes + client_share_utf8)` base64url.
- `IdentityStore`: Ed25519 seed generated/stored encrypted at rest using Android Keystore AES-GCM key wrapping (blob in app private files). **No plaintext private keys in logs/SharedPreferences.** Pairing codes are never stored.
- `PeerClient`: TCP connect + plaintext `hello`/`hello_ack` + `pair_request`/`auth` + verify server signature + session establishment (encrypted send/receive helpers). **No full UI/sync/SAF yet.**

## Interoperability vectors
- Generated from Python: `tools/gen_stage1_vectors.py` → `app/src/test/resources/stage1_vectors.json`.
- JVM unit tests: `app/src/test/.../Stage1InteropTest.kt` verify Kotlin matches those fixed vectors (sign/verify, X25519 shared+HKDF, pairing MAC, AES-GCM encrypt/decrypt, tamper rejection, wrong-seq behavior).

## Build/test (Kali Linux)
From repo root:
```bash
cd android
# If you do not have gradlew, install Android Studio/SDK and run gradle wrapper generation once, or use system gradle matching AGP 8.5.2.
./gradlew --version
./gradlew :app:testDebugUnitTest
```
If `./gradlew` is missing, generate it with a local Gradle 8.7+ (or via Android Studio): `gradle wrapper --gradle-version 8.7` inside `android/`, then commit wrapper files if desired (not done here automatically).

## Compatibility (mandatory)
- **minSdk = 26 (Android 8.0 Oreo) and all later supported Android versions.** This is not raised for convenience. **targetSdk** may be updated independently.
- Verified choices for API 26+:
  - **BouncyCastle `bcprov-jdk18on:1.78.1`**: Ed25519/X25519/HKDF-SHA256 implemented in-library (no reliance on platform Ed25519/X25519 KeyAgreement before API 33). Pure Java; compatible down to API 26.
  - **AES-256-GCM**: `javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")` with `GCMParameterSpec(128, 12-byte nonce)`, `updateAAD(...)` before encryption/decryption — available on API 26 via Android’s crypto providers (Conscrypt/BouncyCastle on device). No APIs above 26 used.
  - **Android Keystore**: `KeyStore` + `KeyGenerator` for AES key in `AndroidKeyStore` (GCM, no padding, 256-bit) — standard since API 23; used only to wrap/unwrap the Ed25519 seed blob stored in app private files (`filesDir`). If the Keystore entry is unavailable/invalidated in a way that prevents unwrap, the app will **not** silently create a new identity (see `IdentityStore` behavior) to avoid breaking pairing/trust continuity; user must clear app data only as a last resort (documented operationally).
  - **Networking**: `java.net.Socket`, streams — API 1+. No multicast/Wi‑Fi scanning APIs used in Stage 1.
- No features require API 28/29/33+ in Stage 1. If any future feature does, it must be guarded with `Build.VERSION.SDK_INT` checks and provide a safe behavior (no security downgrade) or be explicitly documented as unsupported below that API — **not done here** (Stage 1 has none).

## Notes / limitations (Stage 1)
- `PeerClient.receiveEncrypted()` enforces `seq == recvSeq` (replay/out-of-order rejected). Callers must advance only on successful handling.
- No physical Android device/emulator testing claimed in this repo state.
- Desktop Python code unchanged; Python suite still passes.
