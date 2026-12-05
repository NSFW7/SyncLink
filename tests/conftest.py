"""Shared pytest fixtures for SyncLink core tests."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from desktop.sync_engine import SyncEngine


def quiet_logger() -> logging.Logger:
    logger = logging.getLogger("synclink.tests")
    logger.propagate = False
    logger.setLevel(logging.CRITICAL)
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def write_file(path: Path, content: str | bytes, mtime_ns: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    if mtime_ns is not None:
        import os

        os.utime(path, ns=(mtime_ns, mtime_ns))
    return path


def make_engine(tmp_path: Path) -> tuple[SyncEngine, Any, Path, Path]:
    laptop = tmp_path / "laptop"
    other = tmp_path / "other"
    laptop.mkdir(parents=True, exist_ok=True)
    other.mkdir(parents=True, exist_ok=True)
    engine = SyncEngine(tmp_path / "meta" / "synclink.db", logger=quiet_logger())
    pair = engine.add_pair("Test Pair", laptop, other)
    return engine, pair, laptop, other


@pytest.fixture
def engine_pair(tmp_path: Path) -> tuple[SyncEngine, Any, Path, Path]:
    return make_engine(tmp_path)
