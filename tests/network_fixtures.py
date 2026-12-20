"""Helpers for real-socket integration tests (no mocked network calls)."""

from __future__ import annotations

import socket
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from desktop.network.manager import NetworkManager
from desktop.sync_engine import SyncEngine

from conftest import quiet_logger


def free_port() -> int:
    """Ask the OS for a currently unused loopback TCP/UDP port."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


@dataclass
class Device:
    """One independent SyncLink instance with its own DB and roots."""

    name: str
    root: Path
    engine: SyncEngine
    pair: Any
    manager: NetworkManager
    port: int
    discovery_port: int

    @property
    def laptop(self) -> Path:
        return Path(self.engine.db.roots_for_pair(self.pair.id)[0])

    @property
    def other(self) -> Path:
        return Path(self.engine.db.roots_for_pair(self.pair.id)[1])

    def start(self, discovery: bool = False, discovery_port: int | None = None) -> None:
        if discovery_port is not None:
            self.discovery_port = discovery_port
            self.manager.discovery_port = discovery_port
            self.manager.discovery = __import__(
                "desktop.network.discovery", fromlist=["DiscoveryService"]
            ).DiscoveryService(self.manager, port=discovery_port)
        self.manager.start_service(port=self.port, discovery=discovery)

    def stop(self) -> None:
        self.manager.stop_service()


def make_device(base: Path, name: str) -> Device:
    root = base / name
    root.mkdir(parents=True, exist_ok=True)
    engine = SyncEngine(root / "synclink.db", logger=quiet_logger())
    pair = engine.add_pair("Shared", root / "laptop", root / "other")
    manager = NetworkManager(engine, root, logger=engine.logger)
    manager.device_name = name
    return Device(
        name=name,
        root=root,
        engine=engine,
        pair=pair,
        manager=manager,
        port=free_port(),
        discovery_port=free_port(),
    )


def pair_devices(a: Device, b: Device, code: str | None = None):
    """Start both services, pair A with B and bind their folder pairs."""
    a.start(discovery=False)
    b.start(discovery=False)
    code = code or b.manager.generate_pairing_code()
    peer = a.manager.connect("127.0.0.1", b.port, code)
    a.manager.bind_pair(a.pair.id, b.pair.id, peer.device_id)
    b.manager.bind_pair(b.pair.id, a.pair.id, a.manager.device_id)
    return code, peer


def new_transfer_id() -> str:
    return uuid.uuid4().hex
