"""Validation tests for the Stage 6 manifest/plan wire structures."""

from __future__ import annotations

import pytest

from shared.constants import SYNC_ACTION_UPLOAD, SYNC_PAGE_SIZE
from shared.models import FileInfo
from shared.sync_protocol import (
    SyncPlanItem,
    SyncPlanSummary,
    SyncSideSnapshot,
    manifest_page_payload,
    paginate,
    parse_manifest_page,
    parse_plan_page,
    plan_page_payload,
)

HASH = "a" * 64


def file_info(index: int = 0) -> FileInfo:
    return FileInfo(f"file-{index}.txt", 3, 1_700_000_000_000_000_000, HASH)


def test_manifest_page_roundtrip():
    payload = manifest_page_payload("manifest-1", "folder-1", "Phone", 0, 2, [file_info()])
    parsed = parse_manifest_page(payload)
    assert parsed.manifest_id == "manifest-1"
    assert parsed.folder_id == "folder-1"
    assert parsed.folder_name == "Phone"
    assert parsed.page == 0 and parsed.pages == 2
    assert parsed.final is False
    assert parsed.files == [file_info()]


def test_manifest_rejects_page_out_of_range():
    payload = manifest_page_payload("manifest-1", "folder-1", "Phone", 2, 2, [])
    payload["page"] = 2
    with pytest.raises(ValueError):
        parse_manifest_page(payload)


def test_manifest_rejects_final_mismatch():
    payload = manifest_page_payload("manifest-1", "folder-1", "Phone", 0, 2, [])
    payload["final"] = True
    with pytest.raises(ValueError, match="final"):
        parse_manifest_page(payload)


def test_manifest_rejects_duplicate_entries():
    entry = file_info().to_dict()
    payload = manifest_page_payload("manifest-1", "folder-1", "Phone", 0, 1, [])
    payload["files"] = [entry, entry]
    with pytest.raises(ValueError, match="duplicate"):
        parse_manifest_page(payload)


def test_manifest_rejects_oversized_page():
    payload = manifest_page_payload(
        "manifest-1",
        "folder-1",
        "Phone",
        0,
        1,
        [file_info(index) for index in range(SYNC_PAGE_SIZE + 1)],
    )
    with pytest.raises(ValueError, match="page size"):
        parse_manifest_page(payload)


def test_manifest_rejects_bad_id():
    payload = manifest_page_payload("bad id!", "folder-1", "Phone", 0, 1, [])
    with pytest.raises(ValueError, match="manifest_id"):
        parse_manifest_page(payload)


def test_plan_page_roundtrip():
    item = SyncPlanItem(
        rel_path="a/b.txt",
        action=SYNC_ACTION_UPLOAD,
        reason="new_on_android",
        next_version=1,
        desktop=SyncSideSnapshot(exists=False),
        android=SyncSideSnapshot(exists=True, sha256=HASH, size=3, mtime_ns=1),
    )
    summary = SyncPlanSummary(upload=1)
    payload = plan_page_payload("plan-1", 0, 1, [item], summary)
    page, pages, final, parsed_summary, items = parse_plan_page(payload)
    assert (page, pages, final) == (0, 1, True)
    assert parsed_summary.upload == 1
    assert items == [item]


def test_plan_item_rejects_unknown_action():
    item = SyncPlanItem(rel_path="a.txt", action="explode", reason="new_on_android")
    payload = plan_page_payload("plan-1", 0, 1, [item], SyncPlanSummary())
    with pytest.raises(ValueError, match="unknown action"):
        parse_plan_page(payload)


def test_summary_tolerates_garbage():
    summary = SyncPlanSummary.from_dict({"upload": -4, "download": "x", "blocked": True})
    assert summary.upload == 0
    assert summary.download == 0
    assert summary.blocked is True


def test_paginate_always_returns_a_page():
    assert paginate([]) == [[]]
    assert paginate([1, 2, 3], page_size=2) == [[1, 2], [3]]
