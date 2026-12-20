"""Android-wire compatibility tests: canonical Base64URL and real TCP pairing."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import socket
import uuid

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from desktop.network.crypto import (
    Identity,
    SessionCipher,
    b64,
    pairing_mac,
    unb64,
    verify_pairing_mac,
)
from shared.constants import PROTOCOL_VERSION
from shared.network_protocol import DeviceInfo, read_frame, write_frame
from shared.protocol import decode_message, make_message

from network_fixtures import make_device


def android_encode(raw: bytes) -> str:
    """Encode exactly like Kotlin's Base64.getUrlEncoder().withoutPadding()."""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def android_decode(value: str) -> bytes:
    """Decode like Java's Base64 URL decoder, which tolerates missing padding."""
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def android_session_key(local_share: str, peer_share: str, shared_secret: bytes) -> bytes:
    """Reproduce Crypto.kt hkdfSha256SessionKey byte-for-byte."""
    pairs = sorted((local_share.rstrip("="), peer_share.rstrip("=")))
    salt = hashlib.sha256("|".join(pairs).encode("ascii")).digest()
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=b"synclink-v1-session",
    ).derive(shared_secret)


@pytest.mark.parametrize("size", [0, 1, 2, 3, 16, 31, 32, 33, 64])
def test_base64url_decodes_padded_and_unpadded(size):
    raw = os.urandom(size)
    padded = base64.urlsafe_b64encode(raw).decode("ascii")
    unpadded = padded.rstrip("=")
    assert unb64(padded) == raw
    assert unb64(unpadded) == raw


def test_base64url_encoding_is_canonical_and_unpadded():
    raw = os.urandom(32)
    encoded = b64(raw)
    assert "=" not in encoded
    assert encoded == android_encode(raw)
    assert len(encoded) == 43
    assert unb64(encoded) == raw


@pytest.mark.parametrize("malformed", ["A", "abcde", "ab=c", "a b", "****", "abc==="])
def test_base64url_rejects_malformed_input(malformed):
    with pytest.raises(ValueError):
        unb64(malformed)


def test_pairing_mac_matches_android_and_accepts_both_formats():
    code = "TestPairCode-ABC123"
    challenge = os.urandom(32)
    share = android_encode(os.urandom(32))
    python_mac = pairing_mac(code, challenge, share)
    android_mac = android_encode(
        hmac.new(
            code.encode("utf-8"),
            challenge + share.encode("ascii"),
            hashlib.sha256,
        ).digest()
    )
    assert python_mac == android_mac
    padded_mac = python_mac + "=" * (-len(python_mac) % 4)
    assert verify_pairing_mac(code, challenge, share, python_mac)
    assert verify_pairing_mac(code, challenge, share, padded_mac)
    assert not verify_pairing_mac("wrong-code", challenge, share, python_mac)
    assert not verify_pairing_mac(code, os.urandom(32), share, python_mac)
    assert not verify_pairing_mac(code, challenge, "different-share", python_mac)
    assert not verify_pairing_mac(code, challenge, share, "not-base64!")


def test_android_x25519_share_can_create_the_server_session(tmp_path):
    private = X25519PrivateKey.generate()
    raw = private.public_key().public_bytes_raw()
    share = android_encode(raw)
    assert len(share) == 43 and "=" not in share
    assert unb64(share) == raw

    server = Identity(tmp_path / "server.key")
    server_share, cipher = server.create_session(share)
    shared = private.exchange(X25519PublicKey.from_public_bytes(unb64(server_share)))
    assert cipher.key == android_session_key(share, server_share, shared)


def test_hkdf_matches_android_and_canonicalizes_padded_shares(tmp_path):
    identity = Identity(tmp_path / "identity.key")
    a_private, a_share = identity.new_ephemeral()
    b_private, b_share = identity.new_ephemeral()
    shared = a_private.exchange(X25519PublicKey.from_public_bytes(unb64(b_share)))

    sender = SessionCipher(a_private, unb64(b_share), a_share)
    receiver = SessionCipher(b_private, unb64(a_share), b_share)
    expected = android_session_key(a_share, b_share, shared)
    assert sender.key == expected
    assert receiver.key == expected
    assert receiver.open(sender.seal({"type": "ping", "payload": {}}))["type"] == "ping"

    padded_a = a_share + "=" * (-len(a_share) % 4)
    padded_b = b_share + "=" * (-len(b_share) % 4)
    assert SessionCipher(a_private, unb64(padded_b), padded_a).key == expected


def test_identity_verifies_unpadded_android_signatures(tmp_path):
    identity = Identity(tmp_path / "identity.key")
    data = b"challenge||server-device-id||client-share"
    signature = identity.sign(data)
    padded_signature = signature + "=" * (-len(signature) % 4)
    padded_public_key = identity.public_key + "=" * (-len(identity.public_key) % 4)

    assert "=" not in signature
    assert Identity.verify(identity.public_key, data, signature)
    assert Identity.verify(padded_public_key, data, signature)
    assert Identity.verify(identity.public_key, data, padded_signature)
    assert not Identity.verify(identity.public_key, b"tampered", signature)
    assert not Identity.verify(identity.public_key, data, "!!!!")


def test_existing_padded_trusted_key_still_authenticates(tmp_path):
    device = make_device(tmp_path, "Upgrade")
    try:
        peer = Identity(tmp_path / "peer.key")
        padded = peer.public_key + "=" * (-len(peer.public_key) % 4)
        device.engine.db.upsert_device("peer-id", "Peer", padded, True)

        device.manager.trust_peer("peer-id", "Peer", peer.public_key)
        stored = device.engine.db.get_device("peer-id")
        assert stored["public_key"] == padded
        data = b"challenge||server-device-id||client-share"
        assert Identity.verify(stored["public_key"], data, peer.sign(data))

        other = Identity(tmp_path / "other.key")
        with pytest.raises(Exception):
            device.manager.trust_peer("peer-id", "Peer", other.public_key)
    finally:
        device.stop()


def test_android_wire_client_pairs_and_pings_over_tcp(tmp_path):
    """Run the Android handshake and AES-GCM sequence against the real server."""
    device = make_device(tmp_path, "Desktop")
    code = "TestPairCode-ABC123"
    device.manager.set_pairing_code(code)
    device.start(discovery=False)

    android_id = uuid.uuid4().hex
    seed = os.urandom(32)
    android_identity = Ed25519PrivateKey.from_private_bytes(seed)
    android_public = android_encode(android_identity.public_key().public_bytes_raw())
    local_info = DeviceInfo(
        device_id=android_id,
        name="Android device",
        port=47821,
        protocol_version=PROTOCOL_VERSION,
        public_key=android_public,
        address="",
        last_seen="",
    )

    sock = None
    try:
        sock = socket.create_connection(("127.0.0.1", device.port), timeout=5)
        sock.settimeout(5)
        write_frame(
            sock,
            make_message("hello", android_id, "pair", {"device": local_info.to_dict()}).to_dict(),
        )

        ack = decode_message(read_frame(sock))
        assert ack.type == "hello_ack"
        challenge = android_decode(str(ack.payload["challenge"]))
        desktop = DeviceInfo.from_dict(ack.payload["device"])
        assert desktop.protocol_version == PROTOCOL_VERSION

        ephemeral = X25519PrivateKey.generate()
        client_share = android_encode(ephemeral.public_key().public_bytes_raw())
        mac = android_encode(
            hmac.new(
                code.encode("utf-8"),
                challenge + client_share.encode("ascii"),
                hashlib.sha256,
            ).digest()
        )
        write_frame(
            sock,
            make_message(
                "pair_request",
                android_id,
                "pair",
                {"device": local_info.to_dict(), "mac": mac, "client_share": client_share},
            ).to_dict(),
        )

        reply = decode_message(read_frame(sock))
        assert reply.type == "pair_approve"
        server_share = str(reply.payload["server_share"])
        signed = challenge + client_share.encode("ascii") + server_share.encode("ascii")
        desktop_public = Ed25519PublicKey.from_public_bytes(android_decode(desktop.public_key))
        desktop_public.verify(
            android_decode(str(reply.payload["signature"])), signed
        )

        shared = ephemeral.exchange(X25519PublicKey.from_public_bytes(android_decode(server_share)))
        session_key = android_session_key(client_share, server_share, shared)

        sequence = 0
        nonce = sequence.to_bytes(12, "big")
        ping = make_message("ping", android_id, "pair", {}).to_dict()
        plaintext = json.dumps(ping, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ciphertext = AESGCM(session_key).encrypt(nonce, plaintext, b"synclink:0")
        write_frame(
            sock,
            {
                "iv": android_encode(nonce),
                "ct": android_encode(ciphertext),
                "seq": sequence,
            },
        )

        pong_frame = read_frame(sock)
        assert pong_frame["seq"] == 0
        pong = json.loads(
            AESGCM(session_key)
            .decrypt(
                android_decode(pong_frame["iv"]),
                android_decode(pong_frame["ct"]),
                b"synclink:0",
            )
            .decode("utf-8")
        )
        assert pong["type"] == "pong"
        assert device.engine.db.get_device(android_id)["trusted"] == 1
    finally:
        if sock is not None:
            sock.close()
        device.stop()
