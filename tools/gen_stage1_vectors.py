#!/usr/bin/env python3
"""Generate fixed Stage 1 interoperability vectors for Android (Kotlin) tests.

Run from repo root:
  .venv/bin/python tools/gen_stage1_vectors.py

Writes android/app/src/test/resources/stage1_vectors.json
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
os.chdir(REPO)

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from desktop.network.crypto import b64, pairing_mac

def b64j(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii")


def main() -> None:
    out: dict = {}

    # --- Ed25519: fixed keypair ---
    seed = bytes(range(32))
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    pub = priv.public_key()
    pub_raw = pub.public_bytes_raw()
    msg = b"SyncLink Stage1 Ed25519 test message"
    sig = priv.sign(msg)
    out["ed25519"] = {
        "seed_b64": b64j(seed),
        "pub_raw_b64": b64j(pub_raw),
        "message_b64": b64j(msg),
        "signature_b64": b64j(sig),
    }

    seed2 = bytes([(i * 7 + 3) % 256 for i in range(32)])
    priv2 = Ed25519PrivateKey.from_private_bytes(seed2)
    pub2_raw = priv2.public_key().public_bytes_raw()
    msg2 = b"auth transcript sample"
    sig2 = priv2.sign(msg2)
    out["ed25519_peer"] = {
        "seed_b64": b64j(seed2),
        "pub_raw_b64": b64j(pub2_raw),
        "message_b64": b64j(msg2),
        "signature_b64": b64j(sig2),
    }

    # --- X25519 + HKDF ---
    x_seed_a = bytes([(i + 1) % 256 for i in range(32)])
    x_seed_b = bytes([(255 - i) % 256 for i in range(32)])
    xa = X25519PrivateKey.from_private_bytes(x_seed_a)
    xb = X25519PrivateKey.from_private_bytes(x_seed_b)
    a_pub = xa.public_key().public_bytes_raw()
    b_pub = xb.public_key().public_bytes_raw()
    shared_ab = xb.exchange(xa.public_key())
    shared_ba = xa.exchange(X25519PublicKey.from_public_bytes(b_pub))
    assert shared_ab == shared_ba
    local_share = b64(a_pub)
    peer_share = b64(b_pub)
    salt = __import__("hashlib").sha256(
        "|".join(sorted((local_share, peer_share))).encode("ascii")
    ).digest()
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"synclink-v1-session")
    session_key = hkdf.derive(shared_ab)
    out["x25519_hkdf"] = {
        "a_priv_raw_b64": b64j(x_seed_a),
        "a_pub_raw_b64": b64j(a_pub),
        "b_priv_raw_b64": b64j(x_seed_b),
        "b_pub_raw_b64": b64j(b_pub),
        "local_share_b64": local_share,
        "peer_share_b64": peer_share,
        "salt_b64": b64j(salt),
        "info_utf8": "synclink-v1-session",
        "shared_raw_b64": b64j(shared_ab),
        "session_key_b64": b64j(session_key),
    }

    code = "TestPairCode-ABC123"
    challenge = bytes(range(32))
    client_share = "dummyShareB64"
    mac = pairing_mac(code, challenge, client_share)
    out["pairing_mac"] = {
        "code": code,
        "challenge_b64": b64j(challenge),
        "client_share": client_share,
        "mac_b64": mac,
    }

    aead = AESGCM(session_key)
    seq0 = 0
    nonce0 = seq0.to_bytes(12, "big")
    aad0 = f"synclink:{seq0}".encode("ascii")
    plaintext_obj = {"type": "ping", "payload": {}}
    pt0 = json.dumps(plaintext_obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ct0 = aead.encrypt(nonce0, pt0, aad0)
    out["aesgcm"] = {
        "session_key_b64": b64j(session_key),
        "seq0": seq0,
        "nonce0_b64": b64j(nonce0),
        "aad0_utf8": f"synclink:{seq0}",
        "plaintext_obj": plaintext_obj,
        "plaintext_utf8_b64": b64j(pt0),
        "ciphertext_with_tag_b64": b64j(ct0),
        "sealed_frame": {"iv": b64j(nonce0), "ct": b64j(ct0), "seq": seq0},
    }
    seq1 = 1
    nonce1 = seq1.to_bytes(12, "big")
    aad1 = f"synclink:{seq1}".encode("ascii")
    plaintext_obj1 = {"type": "inventory_request", "payload": {"pair_name": "X"}}
    pt1 = json.dumps(plaintext_obj1, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ct1 = aead.encrypt(nonce1, pt1, aad1)
    out["aesgcm_seq1"] = {
        "seq": seq1,
        "nonce_b64": b64j(nonce1),
        "aad_utf8": f"synclink:{seq1}",
        "plaintext_obj": plaintext_obj1,
        "plaintext_utf8_b64": b64j(pt1),
        "ciphertext_with_tag_b64": b64j(ct1),
        "sealed_frame": {"iv": b64j(nonce1), "ct": b64j(ct1), "seq": seq1},
    }

    ct0_bad = bytearray(ct0)
    ct0_bad[-1] ^= 0xFF
    out["aesgcm_tampered"] = {
        "sealed_frame_bad": {"iv": b64j(nonce0), "ct": b64j(bytes(ct0_bad)), "seq": seq0},
    }

    out_dir = REPO / "android" / "app" / "src" / "test" / "resources"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "stage1_vectors.json"
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
