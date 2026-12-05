"""Hardening, cross-platform and real-interface validation tests."""

from __future__ import annotations

import os
import socket
import stat
import time
from pathlib import Path

import pytest

from conftest import write_file
from desktop.hashing import sha256_file
from desktop.network.crypto import Identity, KeyStore, b64
from desktop.network.manager import NetworkManager
from desktop.network.server import NetworkServer
from desktop.sync_engine import SyncEngine
from network_fixtures import free_port, make_device, pair_devices
from shared.network_protocol import DeviceInfo, read_frame, write_frame
from shared.protocol import make_message


def local_lan_ip() -> str:
    """Return a non-loopback IPv4 address of this machine."""
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            address = info[4][0]
            if not address.startswith("127."):
                return address
    except OSError:
        pass
    pytest.skip("no non-loopback IPv4 interface available")


def test_trusted_public_key_cannot_be_replaced_by_discovery(tmp_path):
    a, b = make_device(tmp_path, "A"), make_device(tmp_path, "B")
    try:
        pair_devices(a, b)
        original = a.engine.db.get_device(b.manager.device_id)["public_key"]
        spoof = b64(os.urandom(32))
        fake = DeviceInfo(
            device_id=b.manager.device_id,
            name="Evil Impostor",
            port=b.port,
            public_key=spoof,
            address="10.0.0.99",
        )
        a.manager.discovery.add_manual(fake)
        a.manager._on_discovered([fake])
        stored = a.engine.db.get_device(b.manager.device_id)
        assert stored["public_key"] == original
        assert stored["name"] != "Evil Impostor"
        with pytest.raises(Exception):
            a.manager.trust_peer(b.manager.device_id, "Evil Impostor", spoof)
    finally:
        a.stop()
        b.stop()


def test_stale_untrusted_devices_are_pruned(tmp_path):
    device = make_device(tmp_path, "Prune")
    try:
        device.engine.db.upsert_device("stale-id", "Ghost", "", False)
        with device.engine.db._session() as conn:
            conn.execute(
                "UPDATE devices SET last_seen = '2001-01-01T00:00:00Z' WHERE device_id = 'stale-id'"
            )
        device.engine.db.upsert_device("trusted-id", "Friend", b64(os.urandom(32)), True)
        removed = device.engine.db.prune_stale_devices(60)
        assert removed >= 1
        assert device.engine.db.get_device("stale-id") is None
        assert device.engine.db.get_device("trusted-id") is not None
    finally:
        device.stop()


def test_auth_failure_rate_limit(tmp_path):
    device = make_device(tmp_path, "Rate")
    try:
        server = NetworkServer(device.manager, port=free_port())
        for _ in range(5):
            server._record_failure("192.0.2.10")
        assert server._too_many_failures("192.0.2.10")
        assert not server._too_many_failures("192.0.2.11")
    finally:
        device.stop()


def test_plaintext_frame_rejected_after_handshake(tmp_path):
    a, b = make_device(tmp_path, "A"), make_device(tmp_path, "B")
    try:
        pair_devices(a, b)
        connection = a.manager.connection(a.manager.peer.device_id)
        write_frame(
            connection.socket,
            make_message(
                "inventory_request", a.manager.device_id, a.pair.id, {"pair_name": "Shared"}
            ).to_dict(),
        )
        time.sleep(0.3)
        with pytest.raises(Exception):
            connection.inventory(a.pair.id, "Shared")
    finally:
        a.stop()
        b.stop()


def test_unauthenticated_client_cannot_request_files(tmp_path):
    peer = make_device(tmp_path, "Unauth")
    try:
        peer.start(discovery=False)
        socket_connection = socket.create_connection(("127.0.0.1", peer.port), timeout=5)
        socket_connection.settimeout(5)
        write_frame(
            socket_connection,
            make_message(
                "hello", "attacker", "pair", {"device": DeviceInfo(
                    "attacker", "Attacker", 1, 1, b64(os.urandom(32))
                ).to_dict()}
            ).to_dict(),
        )
        ack = read_frame(socket_connection)
        assert ack["type"] == "hello_ack"
        write_frame(
            socket_connection,
            make_message(
                "inventory_request", "attacker", peer.pair.id, {"pair_name": "Shared"}
            ).to_dict(),
        )
        response = read_frame(socket_connection)
        assert response["type"] == "error"
        assert "files" not in response.get("payload", {})
        socket_connection.close()
    finally:
        peer.stop()


def test_keystore_file_permissions_and_identity_roundtrip(tmp_path):
    path = tmp_path / "identity.key"
    store = KeyStore(path, backend="file")
    key = os.urandom(32)
    store.store(key)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert KeyStore(path, backend="file").load() == key
    first = Identity(tmp_path / "id1.key", keystore=KeyStore(tmp_path / "id1.key", backend="file"))
    second = Identity(tmp_path / "id1.key", keystore=KeyStore(tmp_path / "id1.key", backend="file"))
    assert first.public_key == second.public_key


def test_atomic_replace_retries_windows_lock(monkeypatch, tmp_path):
    import desktop.file_safety as safety

    source = tmp_path / "source.tmp"
    target = tmp_path / "target.txt"
    source.write_text("data")
    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("file temporarily locked")
        return real_replace(a, b)

    monkeypatch.setattr(safety.os, "replace", flaky_replace)
    safety.atomic_replace(source, target)
    assert calls["n"] == 3
    assert target.read_text() == "data"


def test_port_conflict_is_reported(tmp_path):
    device = make_device(tmp_path, "Port")
    try:
        device.start(discovery=False)
        with pytest.raises(OSError):
            NetworkServer(device.manager, port=device.port).start()
    finally:
        device.stop()


def test_conflict_survives_network_restart(tmp_path):
    a, b = make_device(tmp_path, "A"), make_device(tmp_path, "B")
    try:
        pair_devices(a, b)
        write_file(a.laptop / "survive.txt", "base")
        a.manager.sync_with_peer([a.pair.id])
        write_file(a.laptop / "survive.txt", "laptop edit")
        write_file(b.other / "survive.txt", "other edit")
        assert a.manager.sync_with_peer([a.pair.id])[0].conflicts == 1

        a.stop()
        restarted_engine = SyncEngine(a.root / "synclink.db")
        restarted = NetworkManager(restarted_engine, a.root)
        restarted.start_service(port=a.port, discovery=False)
        restarted.connect("127.0.0.1", b.port)
        conflicts = restarted.engine.get_conflicts()
        assert len(conflicts) == 1
        assert conflicts[0].laptop.sha256 != conflicts[0].other.sha256
        assert (a.laptop / "survive.txt").read_text() == "laptop edit"
        assert (b.other / "survive.txt").read_text() == "other edit"
        followup = restarted.sync_with_peer([a.pair.id])[0]
        assert followup.conflicts == 0
        assert followup.transferred == 0
        restarted.stop_service()
    finally:
        a.stop()
        b.stop()


def test_real_interface_transfer(tmp_path):
    ip = local_lan_ip()
    a = make_device(tmp_path, "RealA")
    b = make_device(tmp_path, "RealB")
    try:
        a.manager.start_service(host=ip, port=a.port, discovery=False)
        b.manager.start_service(host=ip, port=b.port, discovery=False)
        peer = a.manager.connect(ip, b.port, b.manager.generate_pairing_code())
        a.manager.bind_pair(a.pair.id, b.pair.id, peer.device_id)
        b.manager.bind_pair(b.pair.id, a.pair.id, a.manager.device_id)
        source = write_file(a.laptop / "lan" / "real.txt", "through the LAN interface")
        report = a.manager.sync_with_peer([a.pair.id])[0]
        assert report.errors == 0
        assert (b.other / "lan" / "real.txt").read_text() == "through the LAN interface"
        assert sha256_file(b.other / "lan" / "real.txt") == sha256_file(source)
    finally:
        a.stop()
        b.stop()


def test_real_interface_discovery(tmp_path):
    ip = local_lan_ip()
    port = free_port()
    a = make_device(tmp_path, "DiscA")
    b = make_device(tmp_path, "DiscB")
    try:
        from desktop.network.discovery import DiscoveryService

        a.manager.discovery_port = port
        a.manager.discovery = DiscoveryService(a.manager, port=port)
        b.manager.discovery_port = port
        b.manager.discovery = DiscoveryService(b.manager, port=port)
        a.manager.start_service(host=ip, port=a.port, discovery=True)
        b.manager.start_service(host=ip, port=b.port, discovery=True)
        found = False
        for _ in range(40):
            time.sleep(0.25)
            seen = [info.device_id for info in a.manager.discovery.devices()]
            if b.manager.device_id in seen:
                found = True
                break
        assert found
    finally:
        a.stop()
        b.stop()
