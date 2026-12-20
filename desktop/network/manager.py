"""Network manager: service lifecycle, pairing, discovery and engine bridge."""

from __future__ import annotations

import hmac
import threading
import uuid
from pathlib import Path
from typing import Any

from shared.constants import (
    CAPABILITY_SYNC_V1,
    DEFAULT_DISCOVERY_PORT,
    DEFAULT_PORT,
    MSG_AUTH_ACK,
    MSG_PAIR_APPROVE,
    NET_CONNECTED,
    NET_CONNECTION_LOST,
    NET_DISCONNECTED,
    NET_DISCOVERING,
    NET_ERROR,
    NET_SYNCED,
    NET_SYNCING,
)
from shared.models import utc_now_iso
from shared.network_protocol import DeviceInfo

from .client import PeerConnection, PeerError
from .crypto import Identity, SecurityError, generate_pairing_code, unb64
from .discovery import DiscoveryService
from .remote import RemoteRoot
from .server import NetworkServer


def _same_public_key(left: str, right: str) -> bool:
    """Compare Base64URL public keys independent of padding style."""
    if left == right:
        return True
    try:
        return hmac.compare_digest(unb64(left), unb64(right))
    except (ValueError, TypeError):
        return False


class NetworkManager:
    """Own one device's server, client connections and discovery service."""

    def __init__(self, engine: Any, data_dir: str | Path, logger: Any | None = None) -> None:
        self.engine = engine
        self.db = engine.db
        self.logger = logger or engine.logger
        self.data_dir = Path(data_dir)
        self.identity = Identity(self.data_dir / "identity.key", logger=logger)
        self.db.prune_stale_devices(30 * 24 * 3600)
        self.device_id = str(self.db.get_setting("device_id") or uuid.uuid4().hex)
        self.db.set_setting("device_id", self.device_id)
        self.device_name = str(self.db.get_setting("device_name") or "SyncLink Device")
        self.port = int(self.db.get_setting("port") or DEFAULT_PORT)
        self.discovery_port = int(self.db.get_setting("discovery_port") or DEFAULT_DISCOVERY_PORT)
        self.server = NetworkServer(self, port=self.port)
        self.discovery = DiscoveryService(self, port=self.discovery_port)
        self._connections: dict[str, PeerConnection] = {}
        self._addresses: dict[str, tuple[str, int]] = {}
        self._pairing_code: str | None = None
        self._state = NET_DISCONNECTED
        self._peer: DeviceInfo | None = None
        self._lock = threading.RLock()
        self._listeners: list[Any] = []
        self.sync_active = False
        self.capabilities: tuple[str, ...] = (CAPABILITY_SYNC_V1,)
        engine.set_network(self)

    # ------------------------------------------------------------------ state
    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            device_id=self.device_id,
            name=self.device_name,
            port=self.port,
            public_key=self.identity.public_key,
            capabilities=tuple(self.capabilities),
        )

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def peer(self) -> DeviceInfo | None:
        with self._lock:
            return self._peer

    def _set_state(self, state: str) -> None:
        with self._lock:
            self._state = state
        for listener in list(self._listeners):
            try:
                listener(state)
            except Exception:
                pass

    def add_listener(self, listener: Any) -> None:
        self._listeners.append(listener)

    def state_info(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "port": self.port,
            "peer": self.peer.to_dict() if self.peer else None,
            "discovered": [info.to_dict() for info in self.discovered_devices()],
            "trusted": [device for device in self.db.list_devices() if device["trusted"]],
            "key_storage": self.identity.keystore.backend,
        }

    # ---------------------------------------------------------- service start
    def start_service(
        self,
        host: str = "0.0.0.0",
        port: int | None = None,
        discovery: bool = True,
    ) -> None:
        """Start TCP server and (optionally) UDP discovery."""
        with self._lock:
            existing_thread = getattr(self.server, "_thread", None)
            if existing_thread is not None and existing_thread.is_alive():
                return
            if port is not None:
                self.port = int(port)
                self.db.set_setting("port", self.port)
            self.server = NetworkServer(self, host=host, port=self.port)
            self.server.start()
            if discovery:
                self._set_state(NET_DISCOVERING)
                self.discovery.start(self._on_discovered)
            else:
                self._set_state(NET_DISCONNECTED)

    def stop_service(self) -> None:
        """Stop discovery, close connections and shut the server down."""
        self.discovery.stop()
        self.disconnect()
        self.server.stop()
        self._set_state(NET_DISCONNECTED)

    def _on_discovered(self, devices: list[DeviceInfo]) -> None:
        for info in devices:
            self.db.upsert_device(
                info.device_id, info.name, info.public_key
            )
        if self.state in (NET_DISCOVERING, NET_DISCONNECTED) and devices:
            self._set_state("device_found")

    # ---------------------------------------------------------------- pairing
    def generate_pairing_code(self) -> str:
        """Create a one-time pairing code; returned to the UI only."""
        self._pairing_code = generate_pairing_code()
        return self._pairing_code

    def consume_pairing_code(self) -> str | None:
        """Consume the pending code (server side); never logged."""
        code, self._pairing_code = self._pairing_code, None
        return code

    def pairing_pending(self) -> bool:
        return self._pairing_code is not None

    def set_pairing_code(self, code: str) -> None:
        """Install a caller-supplied one-time code (headless/CLI pairing)."""
        self._pairing_code = str(code)

    # ------------------------------------------------------------ connections
    def connect(self, host: str, port: int, code: str | None = None) -> DeviceInfo:
        """Connect to a peer using a pairing code or a previously trusted key."""
        self.disconnect()
        connection = PeerConnection(
            host=host,
            port=int(port),
            local_info=self.device_info,
            identity=self.identity,
            code=code,
            logger=self.logger,
        )
        try:
            peer = connection.connect()
        except (PeerError, SecurityError, OSError, ValueError) as exc:
            self._set_state(NET_ERROR)
            raise PeerError(str(exc)) from exc
        with self._lock:
            self._connections[peer.device_id] = connection
            self._addresses[peer.device_id] = (host, int(port))
            self._peer = peer
            self.trust_peer(peer.device_id, peer.name, peer.public_key)
        self.discovery.add_manual(
            DeviceInfo(
                device_id=peer.device_id,
                name=peer.name,
                port=int(port),
                protocol_version=peer.protocol_version,
                public_key=peer.public_key,
                address=host,
            )
        )
        self._set_state(NET_CONNECTED)
        if self.logger is not None:
            self.logger.info("Connected to %s (%s)", peer.name, peer.device_id)
        return peer

    def connect_discovered(self, device_id: str, code: str | None = None) -> DeviceInfo:
        """Connect to a discovered or trusted device by its persistent id."""
        for info in self.discovered_devices():
            if info.device_id == device_id:
                return self.connect(info.address or "127.0.0.1", info.port, code)
        stored = self.db.get_device(device_id)
        if stored:
            address, port = self._addresses.get(device_id, ("127.0.0.1", self.port))
            return self.connect(address, port, code)
        raise PeerError("device not found")

    def disconnect(self, peer_id: str | None = None) -> None:
        """Close one or all peer connections."""
        with self._lock:
            ids = [peer_id] if peer_id else list(self._connections)
            connections = [(key, self._connections.pop(key)) for key in ids if key in self._connections]
            if not peer_id or peer_id == (self._peer.device_id if self._peer else None):
                self._peer = None
        for _, connection in connections:
            connection.close()
        if not self._connections:
            self._set_state(NET_DISCONNECTED)

    def connection(self, peer_id: str):
        """Return a live connection, reconnecting from stored metadata if needed."""
        with self._lock:
            existing = self._connections.get(peer_id)
        if existing is not None and existing.socket is not None:
            return existing
        device = self.db.get_device(peer_id)
        if not device or not device["trusted"]:
            raise PeerError("device is not trusted; pairing required")
        candidates: list[tuple[str, int]] = []
        for info in self.discovery.devices():
            if info.device_id == peer_id and info.address:
                candidates.append((info.address, info.port))
        candidates.append(self._addresses.get(peer_id, ("127.0.0.1", self.port)))
        last_error: Exception | None = None
        for host, port in candidates:
            try:
                peer = self.connect(host, port)
            except PeerError as exc:
                last_error = exc
                continue
            with self._lock:
                return self._connections[peer.device_id]
        raise last_error or PeerError("could not reach trusted device")

    def discovered_devices(self) -> list[DeviceInfo]:
        """Merge UDP discoveries with manually added and trusted devices."""
        result: dict[str, DeviceInfo] = {}
        for info in self.discovery.devices():
            result[info.device_id] = info
        for device in self.db.list_devices():
            if device["device_id"] not in result:
                result[device["device_id"]] = DeviceInfo(
                    device_id=device["device_id"],
                    name=device["name"],
                    port=self.port,
                    public_key=device["public_key"] or "",
                    last_seen=device["last_seen"] or utc_now_iso(),
                )
        return list(result.values())

    def trust_peer(self, device_id: str, name: str, public_key: str) -> None:
        """Trust a peer only by cryptographic identity, never by name alone."""
        existing = self.db.get_device(device_id)
        if (
            existing
            and existing["trusted"]
            and existing["public_key"]
            and not _same_public_key(existing["public_key"], public_key)
        ):
            raise PeerError("trusted device key changed; explicit re-pairing required")
        self.db.upsert_device(device_id, name, public_key, True)

    def on_peer_connected(self, peer_info: DeviceInfo) -> None:
        self.trust_peer(peer_info.device_id, peer_info.name, peer_info.public_key)
        self._set_state(NET_CONNECTED)

    def on_peer_disconnected(self, peer_id: str) -> None:
        if self.peer and self.peer.device_id == peer_id:
            self._set_state(NET_CONNECTION_LOST)
            with self._lock:
                self._peer = None

    # ------------------------------------------------------- engine integration
    def bind_pair(self, local_pair_id: str, remote_pair_id: str, peer_id: str | None = None) -> None:
        """Bind a local folder pair to the peer's folder pair."""
        self.db.bind_remote_pair(
            local_pair_id,
            peer_id or (self.peer.device_id if self.peer else ""),
            remote_pair_id,
        )

    def remote_root_for_pair(self, local_pair_id: str) -> RemoteRoot | None:
        """Return a RemoteRoot when this pair is bound to a connected peer."""
        binding = self.db.get_remote_binding(local_pair_id)
        if not binding or not self.peer:
            return None
        if binding["peer_id"] != self.peer.device_id:
            return None
        pair = self.db.get_pair(local_pair_id)
        return RemoteRoot(
            self,
            self.peer.device_id,
            local_pair_id,
            binding["remote_pair_id"],
            pair.name,
        )

    def notify_folder_changed(self, pair_ids: Any) -> list[str]:
        """Invite connected, capable peers to re-scan bound folders.

        The phone decides whether to preview or apply anything; this only
        announces that a folder changed.  Returns the pair ids notified.
        """
        notified: list[str] = []
        for pair_id in pair_ids or []:
            binding = self.db.get_remote_binding(str(pair_id))
            if not binding:
                continue
            if self.server.send_sync_invite(
                str(binding["peer_id"]),
                str(pair_id),
                str(binding["remote_pair_id"]),
            ):
                notified.append(str(pair_id))
        return notified

    def sync_with_peer(self, pair_ids: Any = None):
        """Run the *existing* engine, substituting remote roots for the other side."""
        if not self.peer:
            raise PeerError("no authenticated peer connected")
        self._set_state(NET_SYNCING)
        self.sync_active = True
        try:
            reports = self.engine.sync(pair_ids)
        finally:
            self.sync_active = False
        self._set_state(NET_SYNCED)
        return reports
