"""Integration tests using real TCP/UDP sockets between independent instances."""

from __future__ import annotations

import hashlib
import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import write_file
from desktop.hashing import sha256_file
from desktop.network.crypto import (
    Identity,
    SecurityError,
    SessionCipher,
    generate_pairing_code,
    pairing_mac,
    unb64,
    verify_pairing_mac,
)
from desktop.network.manager import NetworkManager
from shared.constants import NET_CONNECTED, NET_SYNCED
from shared.network_protocol import DeviceInfo, pack_frame, unpack_frame
from shared.protocol import decode_message, make_message

from network_fixtures import free_port, make_device, new_transfer_id, pair_devices

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def devices(tmp_path):
    a = make_device(tmp_path, "A")
    b = make_device(tmp_path, "B")
    try:
        yield a, b
    finally:
        a.stop()
        b.stop()


def test_two_instances_connect_localhost(devices):
    a, b = devices
    code, peer = pair_devices(a, b)
    assert a.manager.state == NET_CONNECTED
    assert b.manager.state == NET_CONNECTED
    assert peer.device_id == b.manager.device_id
    assert b.engine.db.get_device(a.manager.device_id)["trusted"] == 1
    assert len(code) >= 20


def test_discovery_detects_device(tmp_path):
    port = free_port()
    a = make_device(tmp_path, "DiscoverA")
    b = make_device(tmp_path, "DiscoverB")
    try:
        a.start(discovery=True, discovery_port=port)
        b.start(discovery=True, discovery_port=port)
        found = False
        for _ in range(40):
            time.sleep(0.25)
            if any(d.device_id == b.manager.device_id for d in a.manager.discovered_devices()):
                found = True
                break
        assert found
        assert a.manager.state == "device_found"
    finally:
        a.stop()
        b.stop()


def test_discovery_expires_disappeared_device(tmp_path):
    port = free_port()
    a = make_device(tmp_path, "ExpireA")
    b = make_device(tmp_path, "ExpireB")
    try:
        a.start(discovery=True, discovery_port=port)
        b.start(discovery=True, discovery_port=port)
        for _ in range(30):
            time.sleep(0.2)
            if any(d.device_id == b.manager.device_id for d in a.manager.discovered_devices()):
                break
        b.manager.discovery.stop()
        a.manager.discovery.timeout = 0.5
        for _ in range(20):
            time.sleep(0.1)
            a.manager.discovery._expire()
            if not any(d.device_id == b.manager.device_id for d in a.manager.discovery.devices()):
                break
        assert not any(d.device_id == b.manager.device_id for d in a.manager.discovery.devices())
    finally:
        a.stop()
        b.stop()


def test_unauthorized_device_rejected(devices):
    a, b = devices
    a.start(discovery=False)
    b.start(discovery=False)
    with pytest.raises(Exception):
        a.manager.connect("127.0.0.1", b.port)
    assert not b.engine.db.get_device(a.manager.device_id)
    assert a.manager.state == "error"


def test_wrong_pairing_code_rejected(devices):
    a, b = devices
    a.start(discovery=False)
    b.start(discovery=False)
    b.manager.generate_pairing_code()
    with pytest.raises(Exception):
        a.manager.connect("127.0.0.1", b.port, "wrong-code")
    assert not b.engine.db.get_device(a.manager.device_id)


def test_small_file_transfer_with_hash(devices):
    a, b = devices
    pair_devices(a, b)
    source = write_file(a.laptop / "hello.txt", "network payload")
    reports = a.manager.sync_with_peer([a.pair.id])
    assert reports[0].transferred == 1
    target = b.other / "hello.txt"
    assert target.read_text() == "network payload"
    assert sha256_file(target) == sha256_file(source)


def test_large_file_transfer_with_hash(devices):
    a, b = devices
    pair_devices(a, b)
    payload = os.urandom(3 * 1024 * 1024)
    source = a.laptop / "large.bin"
    source.write_bytes(payload)
    reports = a.manager.sync_with_peer([a.pair.id])
    assert reports[0].errors == 0
    assert sha256_file(b.other / "large.bin") == sha256_file(source)
    assert (b.other / "large.bin").stat().st_size == len(payload)


def test_bidirectional_transfer(devices):
    a, b = devices
    pair_devices(a, b)
    write_file(a.laptop / "from_a.txt", "A to B")
    a.manager.sync_with_peer([a.pair.id])
    write_file(b.other / "from_b.txt", "B to A")
    reports = a.manager.sync_with_peer([a.pair.id])
    assert reports[0].errors == 0
    assert (b.other / "from_a.txt").read_text() == "A to B"
    assert (a.laptop / "from_b.txt").read_text() == "B to A"


def test_folder_structure_preserved(devices):
    a, b = devices
    pair_devices(a, b)
    for rel in ("one/two/three.txt", "one/four.txt", "root.txt"):
        write_file(a.laptop / rel, rel)
    a.manager.sync_with_peer([a.pair.id])
    for rel in ("one/two/three.txt", "one/four.txt", "root.txt"):
        assert (b.other / rel).read_text() == rel


def test_duplicate_transfer_prevention(devices):
    a, b = devices
    pair_devices(a, b)
    write_file(a.laptop / "once.txt", "same")
    first = a.manager.sync_with_peer([a.pair.id])[0]
    second = a.manager.sync_with_peer([a.pair.id])[0]
    third = a.manager.sync_with_peer([a.pair.id])[0]
    assert first.transferred == 1
    assert second.transferred == third.transferred == 0
    assert second.created == third.created == 0


def test_interrupt_and_resume_transfer(devices, monkeypatch):
    a, b = devices
    pair_devices(a, b)
    payload = os.urandom(2 * 1024 * 1024)
    source = a.laptop / "resume.bin"
    source.write_bytes(payload)
    expected = sha256_file(source)
    peer = a.manager.peer
    connection = a.manager.connection(peer.device_id)
    transfer_id = new_transfer_id()

    original_send = connection._send
    state = {"chunks": 0}

    def failing_send(message):
        if message.type == "file_chunk":
            state["chunks"] += 1
            if state["chunks"] > 3:
                raise OSError("simulated network interruption")
        return original_send(message)

    monkeypatch.setattr(connection, "_send", failing_send)
    with pytest.raises(Exception):
        connection.upload(a.pair.id, source, "resume.bin", expected, transfer_id, "Shared")
    assert state["chunks"] > 3
    a.manager.disconnect(peer.device_id)
    time.sleep(0.2)

    resumed = a.manager.connection(peer.device_id)
    result = resumed.upload(a.pair.id, source, "resume.bin", expected, transfer_id, "Shared")
    assert result == expected
    assert sha256_file(b.other / "resume.bin") == expected


def test_disconnected_device_handled(devices):
    a, b = devices
    pair_devices(a, b)
    write_file(a.laptop / "offline.txt", "offline")
    b.stop()
    report = a.manager.sync_with_peer([a.pair.id])[0]
    assert report.errors >= 1
    assert report.status == "error"
    assert not (b.other / "offline.txt").exists()
    b.start(discovery=False)
    a.manager.disconnect()
    a.manager.connect("127.0.0.1", b.port)
    recovered = a.manager.sync_with_peer([a.pair.id])[0]
    assert recovered.errors == 0
    assert (b.other / "offline.txt").exists()


def test_conflict_protection_over_network(devices):
    a, b = devices
    pair_devices(a, b)
    write_file(a.laptop / "conflict.txt", "ancestor")
    a.manager.sync_with_peer([a.pair.id])
    write_file(a.laptop / "conflict.txt", "LAPTOP EDIT")
    write_file(b.other / "conflict.txt", "OTHER EDIT")
    report = a.manager.sync_with_peer([a.pair.id])[0]
    assert report.conflicts == 1
    assert (a.laptop / "conflict.txt").read_text() == "LAPTOP EDIT"
    assert (b.other / "conflict.txt").read_text() == "OTHER EDIT"
    conflict = a.engine.get_conflicts()[0]
    assert conflict.laptop.sha256 != conflict.other.sha256
    a.engine.conflicts.resolve(conflict.id, "keep_both")
    assert not a.engine.get_conflicts()
    assert "LAPTOP EDIT" in (a.laptop / "conflict (Laptop).txt").read_text()
    assert "OTHER EDIT" in (b.other / "conflict (Other Device).txt").read_text()
    followup = a.manager.sync_with_peer([a.pair.id])[0]
    assert followup.conflicts == 0


def test_deletion_protection_over_network(devices):
    a, b = devices
    pair_devices(a, b)
    write_file(a.laptop / "delete.txt", "protected")
    a.manager.sync_with_peer([a.pair.id])
    (a.laptop / "delete.txt").unlink()
    report = a.manager.sync_with_peer([a.pair.id])[0]
    assert report.deleted == 1
    assert (b.other / "delete.txt").read_text() == "protected"
    conflict = a.engine.get_conflicts()[0]
    assert conflict.is_deletion
    a.engine.conflicts.resolve_deletion(conflict.id, confirm=False)
    assert (a.laptop / "delete.txt").read_text() == "protected"
    assert not a.engine.get_conflicts()
    assert a.manager.sync_with_peer([a.pair.id])[0].transferred == 0


def test_peer_state_after_sync(devices):
    a, b = devices
    pair_devices(a, b)
    write_file(a.laptop / "state.txt", "state")
    a.manager.sync_with_peer([a.pair.id])
    assert a.manager.state == NET_SYNCED
    assert a.manager.state_info()["peer"]["device_id"] == b.manager.device_id


def test_device_identity_persists_across_restart(tmp_path):
    root = tmp_path / "Persistent"
    from desktop.sync_engine import SyncEngine

    engine = SyncEngine(root / "db.sqlite")
    first = NetworkManager(engine, root)
    device_id, public_key = first.device_id, first.identity.public_key
    second = NetworkManager(SyncEngine(root / "db.sqlite"), root)
    assert second.device_id == device_id
    assert second.identity.public_key == public_key


def test_pairing_secret_not_stored(tmp_path):
    root = tmp_path / "Secret"
    from desktop.sync_engine import SyncEngine

    code = generate_pairing_code()
    engine = SyncEngine(root / "db.sqlite")
    manager = NetworkManager(engine, root)
    manager.set_pairing_code(code)
    assert code not in (root / "db.sqlite").read_bytes().decode("utf-8", errors="ignore")
    assert code not in json.dumps(manager.state_info())
    assert manager.pairing_pending()


def test_protocol_and_frame_api():
    info = DeviceInfo("id-1", "Laptop", 47821, 1, "pubkey", "127.0.0.1")
    frame = pack_frame(make_message("ping", "id-1", "pair-1", {"device": info.to_dict()}).to_dict())
    decoded = decode_message(unpack_frame(frame[4:]))
    assert decoded.type == "ping"
    assert decoded.payload["device"]["device_id"] == "id-1"
    with pytest.raises(ValueError):
        unpack_frame(b"not json")


def test_pairing_mac_replay_resistance():
    code = generate_pairing_code()
    challenge = os.urandom(32)
    share = "client-share-b64"
    mac = pairing_mac(code, challenge, share)
    assert verify_pairing_mac(code, challenge, share, mac)
    assert not verify_pairing_mac(code, os.urandom(32), share, mac)
    assert not verify_pairing_mac(code, challenge, "different-share", mac)
    assert not verify_pairing_mac("wrong-code", challenge, share, mac)


def test_session_cipher_rejects_replay_and_tampering():
    identity = Identity("/tmp/opencode/crypto-test.key")
    local_private, local_share = identity.new_ephemeral()
    peer_private, peer_share = identity.new_ephemeral()
    sender = SessionCipher(local_private, unb64(peer_share), local_share)
    receiver = SessionCipher(peer_private, unb64(local_share), peer_share)
    first = sender.seal({"hello": "world"})
    assert receiver.open(first) == {"hello": "world"}
    second = sender.seal({"hello": "again"})
    with pytest.raises(SecurityError):
        receiver.open(first)
    tampered = dict(second)
    tampered["ct"] = tampered["ct"][:-4] + "AAAA"
    with pytest.raises(SecurityError):
        receiver.open(tampered)


def test_separate_process_connection(tmp_path):
    """One peer runs in a separate OS process with real sockets."""
    code = generate_pairing_code()
    port = free_port()
    remote_root = tmp_path / "RemoteProcess"
    remote_root.mkdir(parents=True)
    from desktop.sync_engine import SyncEngine

    remote_engine = SyncEngine(remote_root / "db.sqlite")
    remote_pair = remote_engine.add_pair(
        "Shared", remote_root / "laptop", remote_root / "other"
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(PROJECT_ROOT / "desktop" / "main.py"),
            "--db",
            str(remote_root / "db.sqlite"),
            "--data-dir",
            str(remote_root / "data"),
            "--serve",
            "--port",
            str(port),
            "--pair-code",
            code,
            "--discovery-off",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready, _, _ = select.select([process.stdout], [], [], 10)
        assert ready, "server process did not start"
        info = json.loads(process.stdout.readline())
        assert info["port"] == port

        local = make_device(tmp_path, "LocalProcess")
        local.start(discovery=False)
        peer = local.manager.connect("127.0.0.1", port, code)
        local.manager.bind_pair(local.pair.id, remote_pair.id, peer.device_id)
        write_file(local.laptop / "process.txt", "from another process")
        report = local.manager.sync_with_peer([local.pair.id])[0]
        assert report.errors == 0
        assert (remote_root / "other" / "process.txt").read_text() == "from another process"
        local.stop()
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
