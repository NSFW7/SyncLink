"""Stage 5 manual transfer tests over Android-compatible wire messages."""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import write_file, quiet_logger  # noqa: F401  (fixtures/helpers reused)
from desktop.hashing import sha256_file
from desktop.network.client import PeerError
import desktop.network.server as server_module
from desktop.network.crypto import b64
from shared.constants import MSG_FILE_ACK, MSG_FILE_CHUNK, MSG_FILE_PUT
from shared.protocol import make_message

from network_fixtures import make_device, new_transfer_id, pair_devices


@pytest.fixture
def devices(tmp_path):
    a = make_device(tmp_path, "AndroidLike")
    b = make_device(tmp_path, "DesktopLike")
    try:
        yield a, b
    finally:
        a.stop()
        b.stop()


def connected(a, b):
    pair_devices(a, b)
    peer = a.manager.peer
    connection = a.manager.connection(peer.device_id)
    return connection, b.pair.id


def test_pair_list_and_inventory(devices):
    a, b = devices
    write_file(b.other / "hello.txt", "from desktop")
    connection, server_pair_id = connected(a, b)

    pairs = connection.pairs()
    assert pairs == [{"pair_id": server_pair_id, "name": b.pair.name}]

    inventory = connection.inventory(server_pair_id)
    assert inventory["pair_id"] == server_pair_id
    info = inventory["files"]["hello.txt"]
    assert info.rel_path == "hello.txt"
    assert info.sha256 == sha256_file(b.other / "hello.txt")


def test_manual_upload_and_download_round_trip(devices, tmp_path):
    a, b = devices
    connection, pair_id = connected(a, b)

    source = tmp_path / "phone-note.txt"
    source.write_text("uploaded from android-like client", encoding="utf-8")
    expected = sha256_file(source)
    result = connection.upload(pair_id, source, "phone-note.txt", expected, new_transfer_id())
    assert result == expected
    assert sha256_file(b.other / "phone-note.txt") == expected

    downloaded = tmp_path / "downloaded.txt"
    result = connection.download(
        pair_id,
        "phone-note.txt",
        expected,
        new_transfer_id(),
        downloaded,
    )
    assert result == expected
    assert downloaded.read_text(encoding="utf-8") == "uploaded from android-like client"


def test_empty_file_upload_and_download(devices, tmp_path):
    a, b = devices
    connection, pair_id = connected(a, b)

    source = tmp_path / "empty.bin"
    source.write_bytes(b"")
    expected = sha256_file(source)
    assert connection.upload(pair_id, source, "empty.bin", expected, new_transfer_id()) == expected
    assert (b.other / "empty.bin").stat().st_size == 0

    downloaded = tmp_path / "empty-download.bin"
    assert (
        connection.download(pair_id, "empty.bin", expected, new_transfer_id(), downloaded)
        == expected
    )
    assert downloaded.stat().st_size == 0


def test_upload_rejects_path_traversal_and_bad_transfer_id(devices, tmp_path):
    a, b = devices
    connection, pair_id = connected(a, b)
    source = tmp_path / "evil.txt"
    source.write_text("nope", encoding="utf-8")
    expected = sha256_file(source)

    with pytest.raises(PeerError):
        connection.upload(pair_id, source, "../evil.txt", expected, new_transfer_id())
    assert not (b.other.parent / "evil.txt").exists()
    assert not (b.other / "evil.txt").exists()


def test_upload_rejects_invalid_transfer_id(devices, tmp_path):
    a, b = devices
    connection, pair_id = connected(a, b)
    source = tmp_path / "note.txt"
    source.write_text("note", encoding="utf-8")

    with pytest.raises(PeerError):
        connection.upload(pair_id, source, "note.txt", sha256_file(source), "../bad")
    assert not (b.other / "note.txt").exists()


def _prepare_upload(connection, a, pair_id, rel_path, expected_hash, size, transfer_id):
    return connection.request(
        make_message(
            MSG_FILE_PUT,
            a.manager.device_id,
            pair_id,
            {
                "rel_path": rel_path,
                "expected_hash": expected_hash,
                "size": size,
                "transfer_id": transfer_id,
            },
        ),
        MSG_FILE_ACK,
    )


def _send_chunk(connection, a, pair_id, transfer_id, offset, data, final=False):
    connection._send(
        make_message(
            MSG_FILE_CHUNK,
            a.manager.device_id,
            pair_id,
            {
                "transfer_id": transfer_id,
                "offset": offset,
                "data": b64(data),
                "final": final,
            },
        )
    )


def test_out_of_order_and_duplicate_chunks_do_not_publish(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    payload = b"0123456789"
    import hashlib

    expected = hashlib.sha256(payload).hexdigest()
    transfer_id = new_transfer_id()
    _prepare_upload(connection, a, pair_id, "chunks.bin", expected, len(payload), transfer_id)
    _send_chunk(connection, a, pair_id, transfer_id, 5, payload[5:], final=False)

    with pytest.raises(PeerError):
        connection.wait_for(MSG_FILE_ACK)
    assert not (b.other / "chunks.bin").exists()


def test_duplicate_chunk_is_rejected_without_publishing(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    payload = b"0123456789"
    import hashlib

    expected = hashlib.sha256(payload).hexdigest()
    transfer_id = new_transfer_id()
    _prepare_upload(connection, a, pair_id, "dup.bin", expected, len(payload), transfer_id)
    _send_chunk(connection, a, pair_id, transfer_id, 0, payload[:5], final=False)
    _send_chunk(connection, a, pair_id, transfer_id, 0, payload[:5], final=False)

    with pytest.raises(PeerError):
        connection.wait_for(MSG_FILE_ACK)
    assert not (b.other / "dup.bin").exists()


def test_hash_mismatch_discards_partial_and_does_not_publish(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    import hashlib

    payload = b"actual bytes"
    wrong_expected = hashlib.sha256(b"different bytes").hexdigest()
    transfer_id = new_transfer_id()
    _prepare_upload(connection, a, pair_id, "mismatch.bin", wrong_expected, len(payload), transfer_id)
    _send_chunk(connection, a, pair_id, transfer_id, 0, payload, final=True)

    with pytest.raises(PeerError):
        connection.wait_for(MSG_FILE_ACK)
    assert not (b.other / "mismatch.bin").exists()
    assert b.engine.db.get_remote_transfer(transfer_id) is None


def test_cancel_discards_partial_upload(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    import hashlib

    payload = b"x" * (128 * 1024)
    expected = hashlib.sha256(payload).hexdigest()
    transfer_id = new_transfer_id()
    _prepare_upload(connection, a, pair_id, "cancel.bin", expected, len(payload), transfer_id)
    _send_chunk(connection, a, pair_id, transfer_id, 0, payload[:1024], final=False)
    record = b.engine.db.get_remote_transfer(transfer_id)
    assert record is not None
    temp_path = Path(record["temp_path"])

    connection.cancel(pair_id, transfer_id)

    assert b.engine.db.get_remote_transfer(transfer_id) is None
    assert not temp_path.exists()
    assert not (b.other / "cancel.bin").exists()


def test_download_resumes_from_existing_partial(devices, tmp_path):
    a, b = devices
    write_file(b.other / "resume.bin", "")
    payload = os.urandom(200 * 1024)
    (b.other / "resume.bin").write_bytes(payload)
    expected = sha256_file(b.other / "resume.bin")
    connection, pair_id = connected(a, b)

    partial = tmp_path / "partial.bin"
    partial.write_bytes(payload[:70 * 1024])
    result = connection.download(
        pair_id,
        "resume.bin",
        expected,
        new_transfer_id(),
        partial,
        offset=partial.stat().st_size,
    )

    assert result == expected
    assert partial.read_bytes() == payload


def test_upload_resumes_after_interruption(devices, tmp_path):
    a, b = devices
    connection, pair_id = connected(a, b)
    payload = os.urandom(300 * 1024)
    source = tmp_path / "resume-upload.bin"
    source.write_bytes(payload)
    expected = sha256_file(source)
    transfer_id = new_transfer_id()

    original_send = connection._send
    state = {"chunks": 0}

    def failing_send(message):
        if message.type == MSG_FILE_CHUNK:
            state["chunks"] += 1
            if state["chunks"] > 2:
                raise OSError("simulated interruption")
        return original_send(message)

    connection._send = failing_send  # type: ignore[method-assign]
    with pytest.raises(Exception):
        connection.upload(pair_id, source, "resume-upload.bin", expected, transfer_id)
    connection._send = original_send  # type: ignore[method-assign]
    peer = a.manager.peer
    a.manager.disconnect(peer.device_id)
    time.sleep(0.2)

    resumed = a.manager.connection(peer.device_id)
    assert resumed.upload(pair_id, source, "resume-upload.bin", expected, transfer_id) == expected
    assert sha256_file(b.other / "resume-upload.bin") == expected


def test_insufficient_destination_storage_is_rejected(devices, tmp_path, monkeypatch):
    a, b = devices
    connection, pair_id = connected(a, b)
    source = tmp_path / "big-enough.txt"
    source.write_text("needs space", encoding="utf-8")

    monkeypatch.setattr(
        server_module.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(free=0),
    )
    with pytest.raises(PeerError):
        connection.upload(
            pair_id,
            source,
            "big-enough.txt",
            sha256_file(source),
            new_transfer_id(),
        )
    assert not (b.other / "big-enough.txt").exists()


def test_download_missing_file_fails_safely(devices, tmp_path):
    a, b = devices
    connection, pair_id = connected(a, b)
    import hashlib

    with pytest.raises(PeerError):
        connection.download(
            pair_id,
            "missing.txt",
            hashlib.sha256(b"missing").hexdigest(),
            new_transfer_id(),
            tmp_path / "missing.txt",
        )
