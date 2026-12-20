"""UDP local-network discovery with expiry and manual-entry fallback.

Broadcast is best-effort: many Wi-Fi routers and phone hotspots block it.  The
service never treats discovery as authentication — a discovered device still
requires an approved pairing code before any file is transferred.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any, Callable

from shared.constants import (
    DEFAULT_DISCOVERY_PORT,
    DISCOVERY_INTERVAL,
    DISCOVERY_TIMEOUT,
)
from shared.models import utc_now_iso
from shared.network_protocol import DeviceInfo


class DiscoveryService:
    """Advertise this device and track peers that advertise themselves."""

    def __init__(
        self,
        manager: Any,
        port: int = DEFAULT_DISCOVERY_PORT,
        interval: float = DISCOVERY_INTERVAL,
        timeout: float = DISCOVERY_TIMEOUT,
    ) -> None:
        self.manager = manager
        self.port = int(port)
        self.interval = float(interval)
        self.timeout = float(timeout)
        self._socket: socket.socket | None = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._peers: dict[str, tuple[DeviceInfo, float]] = {}
        self._lock = threading.RLock()
        self._on_devices: Callable[[list[DeviceInfo]], None] | None = None

    def start(self, on_devices: Callable[[list[DeviceInfo]], None] | None = None) -> None:
        """Start advertising and listening; never raises on broadcast denial."""
        if self._threads:
            return
        self._on_devices = on_devices
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # macOS refuses a second UDP bind to the same port with
            # SO_REUSEADDR alone. SO_REUSEPORT, set on every listener before
            # bind, lets several discovery services share the port, and
            # broadcast datagrams are still delivered to all of them. It is
            # unavailable on Windows, where this is a no-op.
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", self.port))
            sock.settimeout(0.5)
            self._socket = sock
        except OSError as exc:
            logger = getattr(self.manager, "logger", None)
            if logger is not None:
                logger.warning("UDP discovery unavailable on port %s: %s", self.port, exc)
            return
        self._stop.clear()
        self._threads = [
            threading.Thread(target=self._advertise, name="synclink-advertise", daemon=True),
            threading.Thread(target=self._listen, name="synclink-discovery", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        """Stop discovery and close the socket."""
        self._stop.set()
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=1.5)
        self._threads = []
        self._socket = None

    def _advertise(self) -> None:
        payload = json.dumps(
            {"kind": "synclink-advertise", "device": self.manager.device_info.to_dict()},
            separators=(",", ":"),
        ).encode("utf-8")
        while not self._stop.is_set():
            try:
                if self._socket is not None:
                    self._socket.sendto(payload, ("255.255.255.255", self.port))
            except OSError:
                pass
            self._stop.wait(self.interval)

    def _listen(self) -> None:
        while not self._stop.is_set():
            try:
                if self._socket is None:
                    return
                raw, address = self._socket.recvfrom(65535)
            except socket.timeout:
                self._expire()
                continue
            except OSError:
                return
            try:
                data = json.loads(raw.decode("utf-8"))
                if data.get("kind") != "synclink-advertise":
                    continue
                info = DeviceInfo.from_dict(data.get("device") or {})
                if info.device_id == self.manager.device_id or not info.device_id:
                    continue
                info = DeviceInfo(
                    device_id=info.device_id,
                    name=info.name,
                    port=info.port,
                    protocol_version=info.protocol_version,
                    public_key=info.public_key,
                    address=address[0],
                    last_seen=utc_now_iso(),
                )
                with self._lock:
                    self._peers[info.device_id] = (info, time.monotonic())
                self._expire()
            except (ValueError, KeyError, TypeError):
                continue

    def _expire(self) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [key for key, (_, seen) in self._peers.items() if now - seen > self.timeout]
            for key in expired:
                self._peers.pop(key, None)
        if self._on_devices is not None:
            try:
                self._on_devices(self.devices())
            except Exception:
                pass

    def devices(self) -> list[DeviceInfo]:
        """Return currently visible peers, newest first."""
        with self._lock:
            return [info for info, _ in sorted(self._peers.values(), key=lambda p: p[1], reverse=True)]

    def add_manual(self, info: DeviceInfo) -> None:
        """Register a manually entered IP address as a discoverable peer."""
        with self._lock:
            self._peers[info.device_id] = (info, time.monotonic())
        if self._on_devices is not None:
            self._on_devices(self.devices())
