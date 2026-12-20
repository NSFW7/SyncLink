"""Unit tests for the pure Stage 6 synchronization planner."""

from __future__ import annotations

from desktop.sync_planner import build_sync_plan
from shared.constants import (
    MASS_DELETION_THRESHOLD,
    MAX_TRANSFER_BYTES,
    SIDE_ANDROID,
    SIDE_DESKTOP,
    SYNC_ACTION_BASELINE,
    SYNC_ACTION_CONFLICT,
    SYNC_ACTION_DELETE_ANDROID,
    SYNC_ACTION_DELETE_DESKTOP,
    SYNC_ACTION_DOWNLOAD,
    SYNC_ACTION_SKIP,
    SYNC_ACTION_UPLOAD,
)
from shared.models import FileInfo, FileVersion

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64


def info(rel_path: str, sha: str = HASH_A, size: int = 3, mtime_ns: int = 1) -> FileInfo:
    return FileInfo(rel_path, size, mtime_ns, sha)


def state(
    rel_path: str,
    side: str,
    sha: str = HASH_A,
    version: int = 1,
    ancestor: str | None = None,
    deleted_at: str | None = None,
) -> FileVersion:
    return FileVersion(
        pair_id="pair-1",
        rel_path=rel_path,
        side=side,
        sha256=sha,
        size=3,
        mtime_ns=1,
        version=version,
        ancestor_hash=ancestor,
        ancestor_version=version if ancestor else 0,
        deleted_at=deleted_at,
    )


def make_plan(android=None, desktop=None, states=None):
    return build_sync_plan(
        pair_id="pair-1",
        peer_id="peer-1",
        manifest_id="manifest-1",
        folder_id="folder-1",
        folder_name="Phone",
        pair_name="Shared",
        desktop_root="/unused",
        android_files=android or {},
        desktop_files=desktop or {},
        states=states or {},
    )


def by_path(plan):
    return {item.rel_path: item for item in plan.items}


def test_new_files_are_planned_in_both_directions():
    plan = make_plan(
        android={"phone.txt": info("phone.txt")},
        desktop={"desk.txt": info("desk.txt", HASH_B)},
    )
    items = by_path(plan)
    assert items["phone.txt"].action == SYNC_ACTION_UPLOAD
    assert items["phone.txt"].reason == "new_on_android"
    assert items["desk.txt"].action == SYNC_ACTION_DOWNLOAD
    assert items["desk.txt"].reason == "new_on_desktop"
    assert plan.summary.upload == 1
    assert plan.summary.download == 1


def test_identical_files_baseline_without_transfer():
    plan = make_plan(
        android={"same.txt": info("same.txt")},
        desktop={"same.txt": info("same.txt")},
    )
    item = by_path(plan)["same.txt"]
    assert item.action == SYNC_ACTION_BASELINE
    assert item.reason == "identical"
    assert plan.summary.transfers == 0


def test_identical_files_with_matching_baseline_are_not_reported():
    states = {
        ("same.txt", SIDE_DESKTOP): state("same.txt", SIDE_DESKTOP, ancestor=HASH_A),
        ("same.txt", SIDE_ANDROID): state("same.txt", SIDE_ANDROID, ancestor=HASH_A),
    }
    plan = make_plan(
        android={"same.txt": info("same.txt")},
        desktop={"same.txt": info("same.txt")},
        states=states,
    )
    assert plan.items == []


def test_android_modification_propagates_as_upload():
    states = {
        ("file.txt", SIDE_DESKTOP): state("file.txt", SIDE_DESKTOP, sha=HASH_A, ancestor=HASH_A),
        ("file.txt", SIDE_ANDROID): state("file.txt", SIDE_ANDROID, sha=HASH_B, ancestor=HASH_A),
    }
    plan = make_plan(
        android={"file.txt": info("file.txt", HASH_B)},
        desktop={"file.txt": info("file.txt", HASH_A)},
        states=states,
    )
    item = by_path(plan)["file.txt"]
    assert item.action == SYNC_ACTION_UPLOAD
    assert item.reason == "android_modified"
    assert item.next_version == 2


def test_desktop_modification_propagates_as_download():
    states = {
        ("file.txt", SIDE_DESKTOP): state("file.txt", SIDE_DESKTOP, sha=HASH_B, ancestor=HASH_A),
        ("file.txt", SIDE_ANDROID): state("file.txt", SIDE_ANDROID, sha=HASH_A, ancestor=HASH_A),
    }
    plan = make_plan(
        android={"file.txt": info("file.txt", HASH_A)},
        desktop={"file.txt": info("file.txt", HASH_B)},
        states=states,
    )
    item = by_path(plan)["file.txt"]
    assert item.action == SYNC_ACTION_DOWNLOAD
    assert item.reason == "desktop_modified"
    assert item.next_version == 2


def test_simultaneous_modification_is_a_conflict():
    states = {
        ("file.txt", SIDE_DESKTOP): state("file.txt", SIDE_DESKTOP, sha=HASH_B, ancestor=HASH_A),
        ("file.txt", SIDE_ANDROID): state("file.txt", SIDE_ANDROID, sha=HASH_C, ancestor=HASH_A),
    }
    plan = make_plan(
        android={"file.txt": info("file.txt", HASH_C)},
        desktop={"file.txt": info("file.txt", HASH_B)},
        states=states,
    )
    item = by_path(plan)["file.txt"]
    assert item.action == SYNC_ACTION_CONFLICT
    assert item.reason == "modified_on_both"
    assert item.requires_confirmation
    assert item.ancestor_hash == HASH_A
    assert plan.summary.conflict == 1


def test_no_baseline_with_different_content_is_a_conflict():
    plan = make_plan(
        android={"file.txt": info("file.txt", HASH_B)},
        desktop={"file.txt": info("file.txt", HASH_A)},
    )
    item = by_path(plan)["file.txt"]
    assert item.action == SYNC_ACTION_CONFLICT
    assert item.reason == "no_baseline"


def test_deleted_on_android_requires_confirmation():
    states = {
        ("gone.txt", SIDE_ANDROID): state("gone.txt", SIDE_ANDROID, ancestor=HASH_A),
    }
    plan = make_plan(desktop={"gone.txt": info("gone.txt")}, states=states)
    item = by_path(plan)["gone.txt"]
    assert item.action == SYNC_ACTION_DELETE_DESKTOP
    assert item.reason == "deleted_on_android"
    assert item.requires_confirmation
    assert plan.summary.delete_desktop == 1


def test_deleted_on_desktop_requires_confirmation():
    states = {
        ("gone.txt", SIDE_DESKTOP): state("gone.txt", SIDE_DESKTOP, ancestor=HASH_A),
    }
    plan = make_plan(android={"gone.txt": info("gone.txt")}, states=states)
    item = by_path(plan)["gone.txt"]
    assert item.action == SYNC_ACTION_DELETE_ANDROID
    assert item.reason == "deleted_on_desktop"
    assert item.requires_confirmation
    assert plan.summary.delete_android == 1


def test_changed_survivor_is_flagged_before_deleting():
    states = {
        ("gone.txt", SIDE_ANDROID): state("gone.txt", SIDE_ANDROID, ancestor=HASH_A),
    }
    plan = make_plan(desktop={"gone.txt": info("gone.txt", HASH_B)}, states=states)
    item = by_path(plan)["gone.txt"]
    assert item.action == SYNC_ACTION_DELETE_DESKTOP
    assert "safer" in item.detail


def test_both_deleted_updates_baseline():
    states = {
        ("gone.txt", SIDE_DESKTOP): state("gone.txt", SIDE_DESKTOP),
        ("gone.txt", SIDE_ANDROID): state("gone.txt", SIDE_ANDROID),
    }
    plan = make_plan(states=states)
    item = by_path(plan)["gone.txt"]
    assert item.action == SYNC_ACTION_BASELINE
    assert item.reason == "both_deleted"


def test_confirmed_deletion_is_not_resurrected():
    states = {
        ("gone.txt", SIDE_ANDROID): state(
            "gone.txt", SIDE_ANDROID, deleted_at="2026-01-01T00:00:00Z"
        ),
    }
    plan = make_plan(desktop={"gone.txt": info("gone.txt")}, states=states)
    assert "gone.txt" not in by_path(plan)


def test_oversized_upload_is_skipped():
    plan = make_plan(
        android={"huge.bin": info("huge.bin", size=MAX_TRANSFER_BYTES + 1)},
    )
    item = by_path(plan)["huge.bin"]
    assert item.action == SYNC_ACTION_SKIP
    assert item.reason == "too_large"


def test_case_collision_skips_both_paths():
    plan = make_plan(
        android={"Report.txt": info("Report.txt")},
        desktop={"report.txt": info("report.txt", HASH_B)},
    )
    items = by_path(plan)
    assert items["Report.txt"].action == SYNC_ACTION_SKIP
    assert items["report.txt"].action == SYNC_ACTION_SKIP
    assert items["Report.txt"].reason == "case_collision"


def test_path_prefix_collision_skips_both_paths():
    plan = make_plan(
        android={"a": info("a")},
        desktop={"a/b.txt": info("a/b.txt", HASH_B)},
    )
    items = by_path(plan)
    assert items["a"].action == SYNC_ACTION_SKIP
    assert items["a/b.txt"].action == SYNC_ACTION_SKIP
    assert items["a"].reason == "path_collision"


def test_mass_deletion_blocks_the_plan():
    desktop = {f"f{index}.txt": info(f"f{index}.txt") for index in range(MASS_DELETION_THRESHOLD)}
    states = {}
    for rel_path in desktop:
        states[(rel_path, SIDE_DESKTOP)] = state(rel_path, SIDE_DESKTOP)
        states[(rel_path, SIDE_ANDROID)] = state(rel_path, SIDE_ANDROID)
    plan = make_plan(desktop=desktop, states=states)
    assert plan.summary.blocked
    assert "deletions" in plan.summary.blocked_reason
    assert plan.summary.delete_desktop >= MASS_DELETION_THRESHOLD
