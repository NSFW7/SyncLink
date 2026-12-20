"""Automated tests for the milestone 1 synchronization core."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from conftest import make_engine, write_file
from desktop.file_safety import (
    HashMismatchError,
    PathValidationError,
    SymlinkError,
    assert_no_symlink,
    copy_verified,
    prepare_temp_path,
    safe_join,
    validate_relative_path,
)
from desktop.hashing import sha256_file
from desktop.models import Conflict
from desktop.sync_engine import SyncEngine


def test_new_file_detection(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "new.txt", "fresh")
    report = engine.sync(pair.id)[0]
    assert report.created == 1
    assert report.transferred == 1
    assert (other / "new.txt").read_text() == "fresh"


def test_modified_file_detection(engine_pair):
    engine, pair, laptop, other = engine_pair
    original = write_file(laptop / "notes.txt", "one")
    engine.sync(pair.id)
    write_file(original, "two")
    report = engine.sync(pair.id)[0]
    assert report.modified == 1
    assert (other / "notes.txt").read_text() == "two"
    state = engine.db.get_states(pair.id)[("notes.txt", "laptop")]
    assert state.version == 2


def test_laptop_to_other_transfer(engine_pair):
    engine, pair, laptop, other = engine_pair
    source = write_file(laptop / "docs" / "report.txt", "laptop content")
    engine.sync(pair.id)
    target = other / "docs" / "report.txt"
    assert target.exists()
    assert sha256_file(target) == sha256_file(source)


def test_other_to_laptop_transfer(engine_pair):
    engine, pair, laptop, other = engine_pair
    source = write_file(other / "incoming" / "photo.bin", b"binary" * 100)
    engine.sync(pair.id)
    target = laptop / "incoming" / "photo.bin"
    assert target.exists()
    assert sha256_file(target) == sha256_file(source)


def test_sha256_verification(engine_pair, tmp_path):
    engine, pair, laptop, other = engine_pair
    source = write_file(laptop / "hashed.txt", "payload")
    expected = sha256_file(source)
    engine.sync(pair.id)
    assert sha256_file(other / "hashed.txt") == expected
    wrong = "0" * 64
    destination = other / "hashed.txt"
    temp = prepare_temp_path(destination)
    with pytest.raises(HashMismatchError):
        copy_verified(source, temp, destination, wrong)
    assert not temp.exists()
    assert destination.read_text() == "payload"


def test_folder_structure_preservation(engine_pair):
    engine, pair, laptop, other = engine_pair
    for rel in ("a/b/c.txt", "a/b/d.txt", "a/e.txt", "top.txt"):
        write_file(laptop / rel, rel)
    engine.sync(pair.id)
    for rel in ("a/b/c.txt", "a/b/d.txt", "a/e.txt", "top.txt"):
        assert (other / rel).read_text() == rel
    assert (other / "a" / "b").is_dir()


def test_simultaneous_file_modification(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "shared.txt", "ancestor")
    engine.sync(pair.id)
    write_file(laptop / "shared.txt", "laptop edit")
    write_file(other / "shared.txt", "other edit")
    report = engine.sync(pair.id)[0]
    conflicts = engine.get_conflicts()
    assert report.conflicts == 1
    assert len(conflicts) == 1
    assert conflicts[0].laptop.sha256 != conflicts[0].other.sha256
    assert (laptop / "shared.txt").read_text() == "laptop edit"
    assert (other / "shared.txt").read_text() == "other edit"


def test_keep_both_conflict_resolution(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "both.txt", "laptop version")
    engine.sync(pair.id)
    write_file(laptop / "both.txt", "LAPTOP EDIT")
    write_file(other / "both.txt", "OTHER EDIT")
    engine.sync(pair.id)
    conflict = engine.get_conflicts()[0]
    engine.conflicts.resolve(conflict.id, "keep_both")
    assert not engine.get_conflicts()
    assert (laptop / "both (Laptop).txt").read_text() == "LAPTOP EDIT"
    assert (other / "both (Other Device).txt").read_text() == "OTHER EDIT"
    assert (laptop / "both (Other Device).txt").read_text() == "OTHER EDIT"
    assert (other / "both (Laptop).txt").read_text() == "LAPTOP EDIT"
    quarantine = list((laptop / ".synclink" / "quarantine").glob("*both.txt"))
    assert len(quarantine) == 1
    assert (laptop / "both.txt").exists() is False
    second = engine.sync(pair.id)[0]
    assert second.conflicts == 0
    assert not engine.get_conflicts()


def test_custom_conflict_renaming(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "name.txt", "base")
    engine.sync(pair.id)
    write_file(laptop / "name.txt", "laptop-new")
    write_file(other / "name.txt", "other-new")
    engine.sync(pair.id)
    conflict = engine.get_conflicts()[0]
    engine.conflicts.resolve(
        conflict.id, "rename", new_path="renamed.txt", source="laptop"
    )
    assert (laptop / "renamed.txt").read_text() == "laptop-new"
    assert (other / "renamed.txt").read_text() == "laptop-new"
    assert not engine.get_conflicts()
    assert not (laptop / "name.txt").exists()


def test_deletion_confirmation(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "doomed.txt", "important")
    engine.sync(pair.id)
    (laptop / "doomed.txt").unlink()
    report = engine.sync(pair.id)[0]
    assert report.deleted == 1
    assert (other / "doomed.txt").exists()
    conflict = engine.get_conflicts()[0]
    assert conflict.is_deletion
    engine.conflicts.resolve_deletion(conflict.id, confirm=True)
    assert not (other / "doomed.txt").exists()
    assert list((other / ".synclink" / "quarantine").glob("*doomed.txt"))
    assert not engine.get_conflicts()


def test_deletion_declined_restores_file(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "keep.txt", "keep me")
    engine.sync(pair.id)
    (laptop / "keep.txt").unlink()
    engine.sync(pair.id)
    conflict = engine.get_conflicts()[0]
    engine.conflicts.resolve_deletion(conflict.id, confirm=False)
    assert (laptop / "keep.txt").read_text() == "keep me"
    assert not engine.get_conflicts()
    followup = engine.sync(pair.id)[0]
    assert followup.conflicts == 0
    assert followup.transferred == 0


def test_application_restart_recovery(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "restart.txt", "a")
    engine.sync(pair.id)
    write_file(laptop / "restart.txt", "laptop")
    write_file(other / "restart.txt", "other")
    engine.sync(pair.id)
    assert len(engine.get_conflicts()) == 1
    restarted = SyncEngine(engine.db.db_path, logger=engine.logger)
    conflicts = restarted.get_conflicts()
    assert len(conflicts) == 1
    assert conflicts[0].laptop.sha256 != conflicts[0].other.sha256
    assert (laptop / "restart.txt").read_text() == "laptop"
    assert (other / "restart.txt").read_text() == "other"
    report = restarted.sync(pair.id)[0]
    assert report.conflicts == 0
    assert report.transferred == 0


def test_interrupted_transfer_recovery(engine_pair):
    engine, pair, laptop, other = engine_pair
    source = write_file(laptop / "interrupted.txt", "recovered bytes")
    temp = prepare_temp_path(other / "interrupted.txt")
    temp.write_text("partial")
    engine.db.add_transfer(
        pair.id, "interrupted.txt", "laptop", "other", sha256_file(source), str(temp)
    )
    assert engine.recover_interrupted() == 1
    assert not temp.exists()
    assert engine.db.inflight_transfers() == []
    report = engine.sync(pair.id)[0]
    assert report.transferred == 1
    assert (other / "interrupted.txt").read_text() == "recovered bytes"


def test_duplicate_sync_prevention(engine_pair):
    engine, pair, laptop, _ = engine_pair
    write_file(laptop / "once.txt", "same")
    first = engine.sync(pair.id)[0]
    second = engine.sync(pair.id)[0]
    third = engine.sync(pair.id)[0]
    assert first.transferred == 1
    assert second.created == second.modified == second.transferred == 0
    assert third.created == third.modified == third.transferred == 0


def test_path_traversal_protection(engine_pair, tmp_path):
    engine, pair, laptop, other = engine_pair
    for candidate in ("../evil.txt", "/etc/passwd", "C:\\secret.txt", "a/../../b.txt"):
        with pytest.raises(PathValidationError):
            validate_relative_path(candidate)
        with pytest.raises(PathValidationError):
            safe_join(laptop, candidate)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    link = laptop / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(SymlinkError):
        assert_no_symlink(link, laptop)
    engine.sync(pair.id)
    assert not (other / "link.txt").exists()


def test_multiple_folder_sync(tmp_path):
    engine_a, pair_a, laptop_a, other_a = make_engine(tmp_path / "pair_a")
    laptop_b = tmp_path / "pair_b" / "laptop"
    other_b = tmp_path / "pair_b" / "other"
    pair_b = engine_a.add_pair("Second", laptop_b, other_b)
    write_file(laptop_a / "one.txt", "one")
    write_file(laptop_b / "two.txt", "two")
    reports = engine_a.sync_now()
    assert len(reports) == 2
    assert (other_a / "one.txt").read_text() == "one"
    assert (other_b / "two.txt").read_text() == "two"
    assert len(engine_a.list_pairs()) == 2


def test_mass_deletion_protection(engine_pair):
    engine, pair, laptop, other = engine_pair
    for index in range(21):
        write_file(laptop / f"file{index}.txt", str(index))
    engine.sync(pair.id)
    for index in range(21):
        (laptop / f"file{index}.txt").unlink()
    report = engine.sync(pair.id)[0]
    assert report.status == "blocked"
    assert engine.db.get_pair(pair.id).paused is True
    assert len(engine.get_conflicts()) == 21
    assert (other / "file0.txt").exists()


def test_timestamps_alone_do_not_create_conflicts(engine_pair):
    engine, pair, laptop, other = engine_pair
    source = write_file(laptop / "time.txt", "stable")
    engine.sync(pair.id)
    future = source.stat().st_mtime_ns + 10_000_000_000_000
    os.utime(other / "time.txt", ns=(future, future))
    report = engine.sync(pair.id)[0]
    assert report.modified == 0
    assert report.conflicts == 0
    assert report.transferred == 0


def test_conflict_details_include_hashes_sizes_and_dates(engine_pair):
    engine, pair, laptop, other = engine_pair
    write_file(laptop / "detail.txt", "a")
    engine.sync(pair.id)
    write_file(laptop / "detail.txt", "laptop longer content")
    write_file(other / "detail.txt", "other")
    engine.sync(pair.id)
    conflict: Conflict = engine.get_conflicts()[0]
    assert len(conflict.laptop.sha256) == 64
    assert len(conflict.other.sha256) == 64
    assert conflict.laptop.size == len("laptop longer content")
    assert conflict.other.size == len("other")
    assert conflict.laptop.modified_at and conflict.other.modified_at
    assert conflict.source_device in ("laptop", "other")
