"""Stage 6 synchronization sessions over the real TCP server."""

from __future__ import annotations

import time
import uuid

import pytest

from conftest import write_file
from desktop.hashing import sha256_file
from desktop.network.client import PeerError
from shared.constants import (
    MSG_SYNC_APPLY,
    MSG_SYNC_CANCEL,
    MSG_SYNC_INVITE,
    MSG_SYNC_ITEM_ACK,
    MSG_SYNC_MANIFEST,
    MSG_SYNC_MANIFEST_ACK,
    MSG_SYNC_PLAN,
    MSG_SYNC_RESULT,
    SIDE_ANDROID,
    SIDE_DESKTOP,
    SYNC_ACTION_BASELINE,
    SYNC_ACTION_DELETE_ANDROID,
    SYNC_ACTION_DELETE_DESKTOP,
    SYNC_ACTION_DOWNLOAD,
    SYNC_ACTION_UPLOAD,
    SYNC_DECISION_CONFIRM_DELETE,
    SYNC_DECISION_KEEP_ANDROID,
    SYNC_DECISION_KEEP_BOTH,
    SYNC_DECISION_KEEP_DESKTOP,
    SYNC_DECISION_RESTORE,
    SYNC_ITEM_STALE,
    SYNC_PLAN_APPLYING,
    SYNC_PLAN_CANCELLED,
    SYNC_PLAN_DONE,
)
from shared.models import FileInfo, FileVersion
from shared.protocol import make_message
from shared.sync_protocol import manifest_page_payload, parse_plan_page

from network_fixtures import make_device, new_transfer_id, pair_devices


@pytest.fixture
def devices(tmp_path):
    a = make_device(tmp_path, "PhoneLike")
    b = make_device(tmp_path, "DesktopLike")
    try:
        yield a, b
    finally:
        a.stop()
        b.stop()


def connected(a, b):
    pair_devices(a, b)
    peer = a.manager.peer
    return a.manager.connection(peer.device_id), b.pair.id


def manifest_from_folder(root):
    """Hash one folder exactly like the Android manifest builder will."""
    entries = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        stat = path.stat()
        entries.append(FileInfo(rel, stat.st_size, stat.st_mtime_ns, sha256_file(path)))
    return entries


def collect_plan(
    connection,
    pair_id,
    files,
    folder_id="phone-folder",
    manifest_id=None,
    page_size=500,
):
    """Send a full manifest and read every plan page."""
    manifest_id = manifest_id or uuid.uuid4().hex
    chunks = [files[i : i + page_size] for i in range(0, len(files), page_size)] or [[]]
    ack = None
    for index, chunk in enumerate(chunks):
        payload = manifest_page_payload(
            manifest_id, folder_id, "Phone folder", index, len(chunks), chunk
        )
        message = make_message(
            MSG_SYNC_MANIFEST, connection.local_info.device_id, pair_id, payload
        )
        ack = connection.request(message, MSG_SYNC_MANIFEST_ACK)
    plan_pages = []
    while True:
        frame = connection.wait_for(MSG_SYNC_PLAN)
        plan_pages.append(frame)
        if frame.payload.get("final"):
            break
    return ack, plan_pages


def decoded_plan(plan_pages):
    items = []
    summary = None
    for frame in plan_pages:
        _, _, _, page_summary, page_items = parse_plan_page(frame.payload)
        summary = page_summary
        items.extend(page_items)
    return summary, items


def apply_plan(connection, pair_id, plan_id, decisions=None):
    payload = {"plan_id": plan_id}
    if decisions is not None:
        payload["decisions"] = decisions
    return connection.request(
        make_message(MSG_SYNC_APPLY, connection.local_info.device_id, pair_id, payload),
        MSG_SYNC_RESULT,
    )


def ack_item(connection, pair_id, plan_id, rel_path, status="ok", sha256=None, detail=None):
    payload = {"plan_id": plan_id, "rel_path": rel_path, "status": status}
    if sha256:
        payload["sha256"] = sha256
    if detail:
        payload["detail"] = detail
    return connection.request(
        make_message(MSG_SYNC_ITEM_ACK, connection.local_info.device_id, pair_id, payload),
        MSG_SYNC_RESULT,
    )


def seed_android_state(engine, pair_id, peer_id, rel_path, sha256, side=SIDE_ANDROID, ancestor=None):
    engine.db.upsert_android_state(
        FileVersion(
            pair_id=pair_id,
            rel_path=rel_path,
            side=side,
            sha256=sha256,
            size=3,
            mtime_ns=1,
            version=1,
            ancestor_hash=ancestor if ancestor is not None else sha256,
            ancestor_version=1,
        ),
        peer_id,
    )


def test_manifest_creates_preview_plan(devices):
    a, b = devices
    write_file(a.other / "phone.txt", "from phone")
    write_file(b.other / "desk.txt", "from desktop")
    connection, pair_id = connected(a, b)

    ack, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))

    assert ack.payload["final"] is True
    assert len(plan_pages) == 1
    summary, items = decoded_plan(plan_pages)
    actions = {item.rel_path: item.action for item in items}
    assert actions["phone.txt"] == SYNC_ACTION_UPLOAD
    assert actions["desk.txt"] == SYNC_ACTION_DOWNLOAD
    assert summary.upload == 1 and summary.download == 1

    stored = b.engine.db.latest_sync_plan(b.pair.id, a.manager.device_id)
    assert stored is not None
    assert stored["status"] == "offered"
    assert stored["summary"]["upload"] == 1
    assert len(stored["items"]) == 2


def test_identical_file_is_baseline(devices):
    a, b = devices
    write_file(a.other / "same.txt", "same bytes")
    write_file(b.other / "same.txt", "same bytes")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    _, items = decoded_plan(plan_pages)
    assert [item.action for item in items] == [SYNC_ACTION_BASELINE]


def test_manifest_pages_are_reassembled(devices):
    a, b = devices
    for index in range(5):
        write_file(a.other / f"file-{index}.txt", f"content {index}")
    connection, pair_id = connected(a, b)
    ack, plan_pages = collect_plan(
        connection, pair_id, manifest_from_folder(a.other), page_size=2
    )
    assert ack.payload["received"] == 5
    _, items = decoded_plan(plan_pages)
    assert len(items) == 5


def test_duplicate_page_is_rejected(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    payload = manifest_page_payload("manifest-1", "folder-1", "Phone", 0, 2, [])
    message = make_message(
        MSG_SYNC_MANIFEST, connection.local_info.device_id, pair_id, payload
    )
    connection.request(message, MSG_SYNC_MANIFEST_ACK)
    with pytest.raises(PeerError, match="already received"):
        connection.request(message, MSG_SYNC_MANIFEST_ACK)


def test_invalid_hash_is_rejected(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    with pytest.raises(PeerError, match="invalid SHA-256"):
        collect_plan(connection, pair_id, [FileInfo("bad.txt", 1, 1, "not-a-hash")])


def test_path_traversal_is_rejected(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    with pytest.raises(PeerError, match="unsafe manifest path"):
        collect_plan(connection, pair_id, [FileInfo("../evil.txt", 1, 1, "a" * 64)])


def test_paused_pair_is_rejected(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    b.engine.set_paused(b.pair.id, True)
    with pytest.raises(PeerError, match="paused"):
        collect_plan(connection, pair_id, [])


def test_plan_is_paged_for_many_items(devices):
    a, b = devices
    for index in range(501):
        write_file(b.other / f"f{index}.txt", f"content {index}")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])
    assert len(plan_pages) == 2
    summary, items = decoded_plan(plan_pages)
    assert summary.download == 501
    assert len(items) == 501


def test_cancel_marks_plan_cancelled(devices):
    a, b = devices
    write_file(b.other / "desk.txt", "from desktop")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])
    plan_id = plan_pages[0].payload["plan_id"]

    response = connection.request(
        make_message(
            MSG_SYNC_CANCEL,
            connection.local_info.device_id,
            pair_id,
            {"plan_id": plan_id},
        ),
        MSG_SYNC_RESULT,
    )
    assert response.payload["status"] == SYNC_PLAN_CANCELLED
    assert b.engine.db.get_sync_plan(plan_id)["status"] == SYNC_PLAN_CANCELLED


def test_disconnect_drops_manifest_buffer(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    payload = manifest_page_payload("manifest-1", "folder-1", "Phone", 0, 2, [])
    connection.request(
        make_message(MSG_SYNC_MANIFEST, connection.local_info.device_id, pair_id, payload),
        MSG_SYNC_MANIFEST_ACK,
    )
    assert b.manager.server.sync_sessions._manifests
    connection.close()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and b.manager.server.sync_sessions._manifests:
        time.sleep(0.05)
    assert b.manager.server.sync_sessions._manifests == {}


def test_apply_and_acknowledge_transfers(devices):
    a, b = devices
    write_file(a.other / "phone.txt", "from phone")
    write_file(b.other / "desk.txt", "from desktop")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(connection, pair_id, plan_id)
    assert result.payload["status"] == "applying"
    assert result.payload["remaining"] == 2
    approved = {item["rel_path"]: item["action"] for item in result.payload["approved_items"]}
    assert approved == {"phone.txt": SYNC_ACTION_UPLOAD, "desk.txt": SYNC_ACTION_DOWNLOAD}

    phone_hash = sha256_file(a.other / "phone.txt")
    connection.upload(
        pair_id, a.other / "phone.txt", "phone.txt", phone_hash, new_transfer_id()
    )
    ack = ack_item(connection, pair_id, plan_id, "phone.txt", sha256=phone_hash)
    assert ack.payload["remaining"] == 1

    desk_hash = sha256_file(b.other / "desk.txt")
    temp = a.root / "downloaded.txt"
    connection.download(pair_id, "desk.txt", desk_hash, new_transfer_id(), temp)
    ack = ack_item(connection, pair_id, plan_id, "desk.txt", sha256=desk_hash)
    assert ack.payload["remaining"] == 0
    assert ack.payload["status"] == SYNC_PLAN_DONE
    assert b.engine.db.get_sync_plan(plan_id)["status"] == SYNC_PLAN_DONE

    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    for rel_path, digest in (("phone.txt", phone_hash), ("desk.txt", desk_hash)):
        for side in (SIDE_DESKTOP, SIDE_ANDROID):
            assert states[(rel_path, side)].ancestor_hash == digest
            assert states[(rel_path, side)].sha256 == digest


def test_apply_marks_item_stale_when_desktop_changed(devices):
    a, b = devices
    write_file(b.other / "desk.txt", "version one")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])
    plan_id = plan_pages[0].payload["plan_id"]

    write_file(b.other / "desk.txt", "version two")
    result = apply_plan(connection, pair_id, plan_id)

    assert result.payload["remaining"] == 0
    stored = b.engine.db.get_sync_plan(plan_id)
    assert stored["items"][0]["status"] == SYNC_ITEM_STALE


def test_android_missing_from_manifest_preserves_desktop_survivor(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "still here")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert not any(item.rel_path == "gone.txt" and item.action == SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert (b.other / "gone.txt").exists()
    assert (b.other / "gone.txt").read_text() == "still here"
    assert quarantine_files(b) == []
    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None


def test_apply_confirm_delete_android_marks_stale_when_desktop_copy_reappears(devices):
    a, b = devices
    write_file(a.other / "gone.txt", "phone copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "gone.txt",
        sha256_file(a.other / "gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]
    items = plan_pages[0].payload["items"]
    assert items[0]["action"] == SYNC_ACTION_DELETE_ANDROID

    # Desktop copy reappears after preview; old deletion decision is stale.
    write_file(b.other / "gone.txt", "reappeared on desktop")
    reappeared_hash = sha256_file(b.other / "gone.txt")

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "gone.txt", "decision": SYNC_DECISION_CONFIRM_DELETE}],
    )

    assert result.payload["status"] == SYNC_PLAN_DONE
    assert result.payload["remaining"] == 0
    assert result.payload.get("approved_items", []) == []

    stored = b.engine.db.get_sync_plan(plan_id)
    assert stored["items"][0]["status"] == SYNC_ITEM_STALE
    assert "request a new preview" in stored["items"][0]["detail"].lower()
    assert stored["items"][0]["status"] != "done"

    # Recreated desktop file must be preserved exactly as-is.
    assert (b.other / "gone.txt").exists()
    assert (b.other / "gone.txt").read_text() == "reappeared on desktop"
    assert sha256_file(b.other / "gone.txt") == reappeared_hash

    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None


def test_android_missing_from_manifest_does_not_propose_desktop_delete(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "still here")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert not any(item.rel_path == "gone.txt" for item in items)
    assert (b.other / "gone.txt").exists()
    assert (b.other / "gone.txt").read_text() == "still here"


def test_skip_download_leaves_plan_unapproved(devices):
    a, b = devices
    write_file(b.other / "desk.txt", "desktop version")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])
    plan_id = plan_pages[0].payload["plan_id"]
    items = plan_pages[0].payload["items"]
    assert items[0]["action"] == SYNC_ACTION_DOWNLOAD

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "desk.txt", "decision": "skip"}],
    )
    assert result.payload["status"] == SYNC_PLAN_DONE
    assert result.payload["approved_items"] == []
    assert (b.other / "desk.txt").read_text() == "desktop version"
    stored = b.engine.db.get_sync_plan(plan_id)
    assert stored["items"][0]["status"] == "skipped"


def test_mixed_apply_skip_downloads(devices):
    a, b = devices
    write_file(b.other / "keep.txt", "keep")
    write_file(b.other / "skip.txt", "skip")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])
    plan_id = plan_pages[0].payload["plan_id"]
    items = {item["rel_path"]: item["action"] for item in plan_pages[0].payload["items"]}
    assert items["keep.txt"] == SYNC_ACTION_DOWNLOAD
    assert items["skip.txt"] == SYNC_ACTION_DOWNLOAD

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[
            {"rel_path": "keep.txt", "decision": "apply"},
            {"rel_path": "skip.txt", "decision": "skip"},
        ],
    )
    approved = {item["rel_path"] for item in result.payload["approved_items"]}
    assert approved == {"keep.txt"}
    stored = {item["rel_path"]: item["status"] for item in b.engine.db.get_sync_plan(plan_id)["items"]}
    assert stored["keep.txt"] == "approved"
    assert stored["skip.txt"] == "skipped"


def test_apply_rejects_blocked_mass_deletion(devices):
    a, b = devices
    connection, pair_id = connected(a, b)
    for index in range(20):
        rel = f"f{index}.txt"
        write_file(a.other / rel, f"content {index}")
        seed_android_state(
            b.engine,
            b.pair.id,
            a.manager.device_id,
            rel,
            sha256_file(a.other / rel),
            side=SIDE_DESKTOP,
        )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    assert plan_pages[0].payload["summary"]["blocked"] is True
    with pytest.raises(PeerError, match="mass deletion"):
        apply_plan(connection, pair_id, plan_pages[0].payload["plan_id"])


def test_upload_destination_race_is_rejected(devices):
    a, b = devices
    write_file(a.other / "new.txt", "from phone")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    apply_plan(connection, pair_id, plan_pages[0].payload["plan_id"])

    write_file(b.other / "new.txt", "appeared on desktop")
    with pytest.raises(PeerError, match="appeared since the sync preview"):
        connection.upload(
            pair_id,
            a.other / "new.txt",
            "new.txt",
            sha256_file(a.other / "new.txt"),
            new_transfer_id(),
        )


def test_ack_with_wrong_hash_is_rejected(devices):
    a, b = devices
    write_file(a.other / "phone.txt", "from phone")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]
    apply_plan(connection, pair_id, plan_id)

    with pytest.raises(PeerError, match="does not match"):
        ack_item(connection, pair_id, plan_id, "phone.txt", sha256="b" * 64)


def quarantine_files(device):
    folder = device.other / ".synclink" / "quarantine"
    return sorted(folder.iterdir()) if folder.is_dir() else []


def test_android_missing_from_manifest_does_not_quarantine_or_mark_deleted(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "still here")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert all(item.action != SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert (b.other / "gone.txt").exists()
    assert quarantine_files(b) == []
    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None


def test_android_missing_from_manifest_does_not_approve_download_restore(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "restore me")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert all(item.action != SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert all(item.action != SYNC_ACTION_DOWNLOAD for item in items if item.rel_path == "gone.txt")
    assert (b.other / "gone.txt").exists()
    assert (b.other / "gone.txt").read_text() == "restore me"


def test_confirm_delete_on_android(devices):
    a, b = devices
    write_file(a.other / "gone.txt", "phone copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "gone.txt",
        sha256_file(a.other / "gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "gone.txt", "decision": SYNC_DECISION_CONFIRM_DELETE}],
    )
    approved = result.payload["approved_items"]
    assert len(approved) == 1
    assert approved[0]["action"] == SYNC_ACTION_DELETE_ANDROID

    ack = ack_item(connection, pair_id, plan_id, "gone.txt")
    assert ack.payload["status"] == SYNC_PLAN_DONE
    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    assert states[("gone.txt", SIDE_ANDROID)].deleted_at is not None


def test_restore_deleted_on_desktop_approves_upload_and_updates_baseline(devices):
    a, b = devices
    write_file(a.other / "gone.txt", "phone copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "gone.txt",
        sha256_file(a.other / "gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "gone.txt", "decision": SYNC_DECISION_RESTORE}],
    )
    approved = result.payload["approved_items"]
    assert len(approved) == 1
    assert approved[0]["action"] == SYNC_ACTION_UPLOAD
    assert approved[0]["rel_path"] == "gone.txt"

    phone_hash = sha256_file(a.other / "gone.txt")
    connection.upload(
        pair_id, a.other / "gone.txt", "gone.txt", phone_hash, new_transfer_id()
    )
    ack = ack_item(connection, pair_id, plan_id, "gone.txt", sha256=phone_hash)
    assert ack.payload["status"] == SYNC_PLAN_DONE
    assert ack.payload["item"]["status"] == "done"
    assert (b.other / "gone.txt").read_text() == "phone copy"

    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    assert states[("gone.txt", SIDE_ANDROID)].sha256 == phone_hash
    assert states[("gone.txt", SIDE_DESKTOP)].sha256 == phone_hash
    assert states[("gone.txt", SIDE_ANDROID)].deleted_at is None
    assert states[("gone.txt", SIDE_DESKTOP)].deleted_at is None

    # Follow-up preview: restored file is stable, no conflict/transfer.
    _, plan_pages2 = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    _, items2 = decoded_plan(plan_pages2)
    assert not any(item.rel_path == "gone.txt" and item.action in (SYNC_ACTION_UPLOAD, SYNC_ACTION_DOWNLOAD, "conflict", SYNC_ACTION_DELETE_ANDROID, SYNC_ACTION_DELETE_DESKTOP) for item in items2)


def test_skip_deleted_on_desktop_does_not_approve_or_mark_synced(devices):
    a, b = devices
    write_file(a.other / "gone.txt", "phone copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "gone.txt",
        sha256_file(a.other / "gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "gone.txt", "decision": "skip"}],
    )
    assert result.payload["status"] == SYNC_PLAN_DONE
    assert result.payload["approved_items"] == []
    assert (a.other / "gone.txt").read_text() == "phone copy"
    assert not (b.other / "gone.txt").exists()

    stored = b.engine.db.get_sync_plan(plan_id)
    item = stored["items"][0]
    assert item["status"] == "skipped"
    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    # Baseline must not be rewritten as a successful deletion sync.
    assert states[("gone.txt", SIDE_DESKTOP)].deleted_at is None


def test_android_missing_from_manifest_does_not_require_skip_decision(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "desktop survivor")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert all(item.action != SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert (b.other / "gone.txt").exists()
    assert (b.other / "gone.txt").read_text() == "desktop survivor"
    assert quarantine_files(b) == []
    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None


def test_failed_delete_android_ack_does_not_mark_success(devices):
    a, b = devices
    write_file(a.other / "gone.txt", "phone copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "gone.txt",
        sha256_file(a.other / "gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "gone.txt", "decision": SYNC_DECISION_CONFIRM_DELETE}],
    )
    assert result.payload["approved_items"][0]["action"] == SYNC_ACTION_DELETE_ANDROID

    ack = ack_item(
        connection,
        pair_id,
        plan_id,
        "gone.txt",
        status="failed",
        detail="simulated android delete failure",
    )
    # Terminal status is not the same as item success.
    assert ack.payload["remaining"] == 0
    assert ack.payload["item"]["status"] == "failed"
    assert ack.payload["item"]["rel_path"] == "gone.txt"

    stored = b.engine.db.get_sync_plan(plan_id)
    statuses = {item["rel_path"]: item["status"] for item in stored["items"]}
    assert statuses["gone.txt"] == "failed"
    assert not all(status == "done" for status in statuses.values())

    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None


def test_ack_delete_android_rejected_when_desktop_copy_reappears(devices):
    a, b = devices
    write_file(a.other / "gone.txt", "phone copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "gone.txt",
        sha256_file(a.other / "gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "gone.txt", "decision": SYNC_DECISION_CONFIRM_DELETE}],
    )
    approved = result.payload["approved_items"]
    assert len(approved) == 1
    assert approved[0]["action"] == SYNC_ACTION_DELETE_ANDROID
    assert approved[0]["status"] == "approved"

    # Desktop copy reappears before ACK; late ok ACK must not mark deletion successful.
    write_file(b.other / "gone.txt", "reappeared before ack")
    reappeared_hash = sha256_file(b.other / "gone.txt")

    with pytest.raises(PeerError, match="desktop copy appeared; request a new preview"):
        ack_item(connection, pair_id, plan_id, "gone.txt", status="ok")

    # Recreated desktop file must remain present and unchanged.
    assert (b.other / "gone.txt").exists()
    assert (b.other / "gone.txt").read_text() == "reappeared before ack"
    assert sha256_file(b.other / "gone.txt") == reappeared_hash

    stored = b.engine.db.get_sync_plan(plan_id)
    item = stored["items"][0]
    assert item["status"] == "approved"
    assert item["status"] != "done"
    assert stored["status"] == SYNC_PLAN_APPLYING

    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None


def test_followup_preview_after_confirmed_deletions_both_directions(devices):
    # Android missing from manifest: fail closed (no DELETE_DESKTOP), desktop survivor preserved.
    a, b = devices
    write_file(b.other / "desk-gone.txt", "desktop copy")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "desk-gone.txt",
        sha256_file(b.other / "desk-gone.txt"),
        side=SIDE_ANDROID,
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert not any(item.rel_path == "desk-gone.txt" and item.action == SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert (b.other / "desk-gone.txt").exists()
    # Follow-up still must not produce a desktop deletion action.
    _, plan_pages2 = collect_plan(connection, pair_id, [])
    _, items2 = decoded_plan(plan_pages2)
    assert not any(item.rel_path == "desk-gone.txt" and item.action in (SYNC_ACTION_UPLOAD, SYNC_ACTION_DOWNLOAD, "conflict", SYNC_ACTION_DELETE_ANDROID, SYNC_ACTION_DELETE_DESKTOP) for item in items2)

    # Desktop-originated deletion confirmed (desktop deleted file; android had copy) remains intact.
    write_file(a.other / "phone-gone.txt", "phone copy")
    seed_android_state(
        b.engine,
        b.pair.id,
        a.manager.device_id,
        "phone-gone.txt",
        sha256_file(a.other / "phone-gone.txt"),
        side=SIDE_DESKTOP,
    )
    _, plan_pages3 = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id3 = plan_pages3[0].payload["plan_id"]
    result3 = apply_plan(
        connection,
        pair_id,
        plan_id3,
        decisions=[{"rel_path": "phone-gone.txt", "decision": SYNC_DECISION_CONFIRM_DELETE}],
    )
    assert result3.payload["approved_items"][0]["action"] == SYNC_ACTION_DELETE_ANDROID
    ack = ack_item(connection, pair_id, plan_id3, "phone-gone.txt")
    assert ack.payload["item"]["status"] == "done"
    # Simulate android actually deleting the local file before next manifest.
    (a.other / "phone-gone.txt").unlink()
    _, plan_pages4 = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    _, items4 = decoded_plan(plan_pages4)
    assert not any(item.rel_path == "phone-gone.txt" and item.action in (SYNC_ACTION_UPLOAD, SYNC_ACTION_DOWNLOAD, "conflict", SYNC_ACTION_DELETE_ANDROID, SYNC_ACTION_DELETE_DESKTOP) for item in items4)


def test_android_missing_from_manifest_followup_stays_fail_closed(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "restore me")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert all(item.action != SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert (b.other / "gone.txt").exists()

    # Fresh follow-up preview: still no desktop deletion action.
    _, plan_pages2 = collect_plan(connection, pair_id, [])
    _, items2 = decoded_plan(plan_pages2)
    assert not any(item.rel_path == "gone.txt" and item.action in (SYNC_ACTION_UPLOAD, SYNC_ACTION_DOWNLOAD, "conflict", SYNC_ACTION_DELETE_ANDROID, SYNC_ACTION_DELETE_DESKTOP) for item in items2)
    assert (b.other / "gone.txt").read_text() == "restore me"


def test_conflict_keep_android_quarantines_and_approves_upload(devices):
    a, b = devices
    write_file(a.other / "file.txt", "phone version")
    write_file(b.other / "file.txt", "desktop version")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "file.txt", "decision": SYNC_DECISION_KEEP_ANDROID}],
    )
    approved = result.payload["approved_items"]
    assert approved[0]["action"] == SYNC_ACTION_UPLOAD
    assert not (b.other / "file.txt").exists()
    assert quarantine_files(b)[0].read_text() == "desktop version"

    phone_hash = sha256_file(a.other / "file.txt")
    connection.upload(
        pair_id, a.other / "file.txt", "file.txt", phone_hash, new_transfer_id()
    )
    ack = ack_item(connection, pair_id, plan_id, "file.txt", sha256=phone_hash)
    assert ack.payload["status"] == SYNC_PLAN_DONE
    assert (b.other / "file.txt").read_text() == "phone version"


def test_conflict_keep_desktop_approves_download(devices):
    a, b = devices
    write_file(a.other / "file.txt", "phone version")
    write_file(b.other / "file.txt", "desktop version")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "file.txt", "decision": SYNC_DECISION_KEEP_DESKTOP}],
    )
    approved = result.payload["approved_items"]
    assert approved[0]["action"] == SYNC_ACTION_DOWNLOAD
    assert (b.other / "file.txt").read_text() == "desktop version"


def test_conflict_keep_both_moves_desktop_copy(devices):
    a, b = devices
    write_file(a.other / "file.txt", "phone version")
    write_file(b.other / "file.txt", "desktop version")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "file.txt", "decision": SYNC_DECISION_KEEP_BOTH}],
    )
    approved = result.payload["approved_items"]
    assert len(approved) == 2
    actions = {(item["rel_path"], item["action"]) for item in approved}
    assert ("file.txt", SYNC_ACTION_UPLOAD) in actions
    assert ("file (desktop copy).txt", SYNC_ACTION_DOWNLOAD) in actions
    # Desktop keeps its original version under the generated variant name.
    assert not (b.other / "file.txt").exists()
    assert (b.other / "file (desktop copy).txt").read_text() == "desktop version"

    # Simulate the Android upload completing (Android version becomes the original path).
    write_file(b.other / "file.txt", "phone version")
    upload_ack = ack_item(
        connection,
        pair_id,
        plan_id,
        "file.txt",
        status="ok",
        sha256=sha256_file(b.other / "file.txt"),
    )
    assert upload_ack.payload["status"] != SYNC_PLAN_DONE
    assert upload_ack.payload["remaining"] == 1

    download_ack = ack_item(
        connection,
        pair_id,
        plan_id,
        "file (desktop copy).txt",
        status="ok",
        sha256=sha256_file(b.other / "file (desktop copy).txt"),
    )
    assert download_ack.payload["status"] == SYNC_PLAN_DONE
    assert download_ack.payload["remaining"] == 0

    # Both copies are stable and no conflict remains on a follow-up preview.
    # Simulate the Android side having received the downloaded desktop copy.
    write_file(a.other / "file (desktop copy).txt", "desktop version")
    assert (b.other / "file.txt").read_text() == "phone version"
    assert (b.other / "file (desktop copy).txt").read_text() == "desktop version"
    _, plan_pages2 = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    _, items2 = decoded_plan(plan_pages2)
    actions2 = {(item.rel_path, item.action) for item in items2}
    # The original conflict is resolved; the variant is now a known identical baseline.
    assert not any(action == "conflict" for _, action in actions2)
    assert not b.engine.get_conflicts()


def test_conflict_keep_both_failed_download_does_not_complete_successfully(devices):
    a, b = devices
    write_file(a.other / "file.txt", "phone version")
    write_file(b.other / "file.txt", "desktop version")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]

    result = apply_plan(
        connection,
        pair_id,
        plan_id,
        decisions=[{"rel_path": "file.txt", "decision": SYNC_DECISION_KEEP_BOTH}],
    )
    approved = result.payload["approved_items"]
    assert {(item["rel_path"], item["action"]) for item in approved} == {
        ("file.txt", SYNC_ACTION_UPLOAD),
        ("file (desktop copy).txt", SYNC_ACTION_DOWNLOAD),
    }

    # Upload original Android version succeeds.
    write_file(b.other / "file.txt", "phone version")
    upload_ack = ack_item(
        connection,
        pair_id,
        plan_id,
        "file.txt",
        status="ok",
        sha256=sha256_file(b.other / "file.txt"),
    )
    assert upload_ack.payload["remaining"] == 1

    # Download of preserved desktop copy fails.
    failed_ack = ack_item(
        connection,
        pair_id,
        plan_id,
        "file (desktop copy).txt",
        status="failed",
        detail="simulated download failure",
    )
    assert failed_ack.payload["remaining"] == 0
    # The failed item must not be reported as a successful completion.
    assert failed_ack.payload["item"]["status"] == "failed"
    assert failed_ack.payload["item"]["rel_path"] == "file (desktop copy).txt"
    # The overall plan is terminal but not a clean all-success result.
    plan = b.engine.db.get_sync_plan(plan_id)
    statuses = {item["rel_path"]: item["status"] for item in plan["items"]}
    assert statuses["file.txt"] == "done"
    assert statuses["file (desktop copy).txt"] == "failed"
    assert "failed" in statuses.values()
    assert not all(status == "done" for status in statuses.values())


def test_conflict_requires_explicit_decision(devices):
    a, b = devices
    write_file(a.other / "file.txt", "phone version")
    write_file(b.other / "file.txt", "desktop version")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))

    with pytest.raises(PeerError, match="explicit decision"):
        apply_plan(connection, pair_id, plan_pages[0].payload["plan_id"])


def test_sync_invite_reaches_capable_peer(devices):
    a, b = devices
    connection, _ = connected(a, b)
    b.manager.bind_pair(b.pair.id, "phone-folder", a.manager.device_id)

    assert b.manager.notify_folder_changed([b.pair.id]) == [b.pair.id]
    invite = connection.wait_for(MSG_SYNC_INVITE)
    assert invite.payload["pair_id"] == b.pair.id
    assert invite.payload["folder_id"] == "phone-folder"

    # Unsolicited frames must not desynchronise the encrypted session.
    pong = connection.request(
        make_message("ping", connection.local_info.device_id, "pair", {}), "pong"
    )
    assert pong.type == "pong"


def test_sync_invite_requires_capability(devices):
    a, b = devices
    a.manager.capabilities = ()
    connected(a, b)
    b.manager.bind_pair(b.pair.id, "phone-folder", a.manager.device_id)

    assert b.manager.notify_folder_changed([b.pair.id]) == []
    assert b.manager.server.send_sync_invite(a.manager.device_id, b.pair.id) is False


def test_sync_invite_is_rate_limited(devices):
    a, b = devices
    connection, _ = connected(a, b)
    b.manager.bind_pair(b.pair.id, "phone-folder", a.manager.device_id)

    assert b.manager.notify_folder_changed([b.pair.id]) == [b.pair.id]
    assert b.manager.notify_folder_changed([b.pair.id]) == []
    connection.wait_for(MSG_SYNC_INVITE)


def test_expired_plan_cannot_be_applied(devices, monkeypatch):
    a, b = devices
    write_file(b.other / "desk.txt", "from desktop")
    monkeypatch.setattr("desktop.sync_planner.SYNC_PLAN_TTL_SECONDS", -1)
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])
    plan_id = plan_pages[0].payload["plan_id"]

    with pytest.raises(PeerError, match="expired"):
        apply_plan(connection, pair_id, plan_id)
    assert b.engine.db.get_sync_plan(plan_id)["status"] == "expired"


def test_decision_for_unknown_path_is_rejected(devices):
    a, b = devices
    write_file(b.other / "desk.txt", "from desktop")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, [])

    with pytest.raises(PeerError, match="unknown path"):
        apply_plan(
            connection,
            pair_id,
            plan_pages[0].payload["plan_id"],
            decisions=[{"rel_path": "nope.txt", "decision": "skip"}],
        )


def test_item_cannot_be_acknowledged_twice(devices):
    a, b = devices
    write_file(a.other / "phone.txt", "from phone")
    write_file(a.other / "phone2.txt", "second phone file")
    connection, pair_id = connected(a, b)
    _, plan_pages = collect_plan(connection, pair_id, manifest_from_folder(a.other))
    plan_id = plan_pages[0].payload["plan_id"]
    apply_plan(connection, pair_id, plan_id)

    phone_hash = sha256_file(a.other / "phone.txt")
    connection.upload(
        pair_id, a.other / "phone.txt", "phone.txt", phone_hash, new_transfer_id()
    )
    ack_item(connection, pair_id, plan_id, "phone.txt", sha256=phone_hash)

    with pytest.raises(PeerError, match="not awaiting"):
        ack_item(connection, pair_id, plan_id, "phone.txt", sha256=phone_hash)


def test_android_missing_from_manifest_followup_preview_never_shows_desktop_delete(devices):
    a, b = devices
    write_file(b.other / "gone.txt", "desktop survivor")
    connection, pair_id = connected(a, b)
    seed_android_state(
        b.engine, b.pair.id, a.manager.device_id, "gone.txt", sha256_file(b.other / "gone.txt")
    )
    _, plan_pages = collect_plan(connection, pair_id, [])
    _, items = decoded_plan(plan_pages)
    assert not any(item.action == SYNC_ACTION_DELETE_DESKTOP for item in items)
    assert (b.other / "gone.txt").exists()

    # Fresh follow-up preview remains fail-closed.
    _, plan_pages2 = collect_plan(connection, pair_id, [])
    _, items2 = decoded_plan(plan_pages2)
    assert not any(item.rel_path == "gone.txt" and item.action == SYNC_ACTION_DELETE_DESKTOP for item in items2)
    assert (b.other / "gone.txt").read_text() == "desktop survivor"
    assert quarantine_files(b) == []
    states = b.engine.db.get_android_states(b.pair.id, a.manager.device_id)
    android_state = states.get(("gone.txt", SIDE_ANDROID))
    desktop_state = states.get(("gone.txt", SIDE_DESKTOP))
    assert android_state is None or android_state.deleted_at is None
    assert desktop_state is None or desktop_state.deleted_at is None
