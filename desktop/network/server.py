"""TCP server: handshake, pairing, discovery replies and file operations.

The server uses only standard-library sockets plus the shared frame codec.  All
post-handshake frames are authenticated and encrypted with AES-GCM.  Incoming
file bytes are written to a stable temporary file so an interrupted upload can
resume from the last acknowledged offset.
"""

from __future__ import annotations

import re
import secrets
import shutil
import socket
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from shared.constants import (
    CAPABILITY_SYNC_V1,
    HANDSHAKE_TIMEOUT,
    MAX_TRANSFER_BYTES,
    MSG_AUTH,
    MSG_AUTH_ACK,
    MSG_ERROR,
    MSG_FILE_ACK,
    MSG_FILE_CANCEL,
    MSG_FILE_CHUNK,
    MSG_FILE_COPY,
    MSG_FILE_PUT,
    MSG_FILE_REQUEST,
    MSG_HELLO,
    MSG_HELLO_ACK,
    MSG_INVENTORY,
    MSG_INVENTORY_REQUEST,
    MSG_PAIR_APPROVE,
    MSG_PAIR_LIST,
    MSG_PAIR_REQUEST,
    MSG_PING,
    MSG_PONG,
    MSG_QUARANTINE,
    MSG_SYNC_APPLY,
    MSG_SYNC_CANCEL,
    MSG_SYNC_INVITE,
    MSG_SYNC_ITEM_ACK,
    MSG_SYNC_MANIFEST,
    NETWORK_CHUNK_SIZE,
    SYNC_INVITE_INTERVAL,
)
from shared.network_protocol import (
    DeviceInfo,
    inventory_payload,
    read_frame,
    write_frame,
)
from shared.protocol import Message, decode_message, make_message

from ..file_safety import (
    atomic_replace,
    copy_verified,
    prepare_temp_path,
    safe_join,
    safe_quarantine,
    scan_tree,
)
from ..hashing import is_valid_hash, sha256_file
from .crypto import Identity, SecurityError, SessionCipher, b64, unb64, verify_pairing_mac
from .sync_session import SyncSessionHandler


class ServerError(Exception):
    """A rejected network operation."""


class NetworkServer:
    """One local SyncLink service listening on a configurable TCP port."""

    def __init__(
        self,
        manager: Any,
        host: str = "0.0.0.0",
        port: int = 47821,
    ) -> None:
        self.manager = manager
        self.host = host
        self.port = int(port)
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._challenges: dict[bytes, float] = {}
        self._auth_failures: dict[str, tuple[int, float]] = {}
        self._connections: set[socket.socket] = set()
        self._lock = threading.RLock()
        self._peer_sessions: dict[str, dict[str, Any]] = {}
        self._last_invites: dict[tuple[str, str], float] = {}
        self.sync_sessions = SyncSessionHandler(manager)

    def start(self) -> None:
        """Bind and start accepting connections."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind((self.host, self.port))
        self._socket.listen(8)
        self._socket.settimeout(0.5)
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="synclink-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop accepting and close all active connections."""
        self._stop.set()
        with self._lock:
            connections = list(self._connections)
            self._connections.clear()
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                connection.close()
            except OSError:
                pass
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._thread = None

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                connection, address = self._socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self._lock:
                self._connections.add(connection)
            threading.Thread(
                target=self._handle_connection,
                args=(connection, address),
                name="synclink-peer",
                daemon=True,
            ).start()

    def _send(self, connection: socket.socket, message: Message, cipher: SessionCipher | None) -> None:
        frame: dict[str, Any] = message.to_dict()
        if cipher is not None:
            frame = cipher.seal(frame)
        write_frame(connection, frame)

    def _receive(
        self, connection: socket.socket, cipher: SessionCipher | None
    ) -> Message:
        frame = read_frame(connection)
        if cipher is not None:
            frame = cipher.open(frame)
        return decode_message(frame)

    def _error(
        self,
        connection: socket.socket,
        cipher: SessionCipher | None,
        detail: str,
        peer_id: str = "",
    ) -> None:
        try:
            with self._send_lock(peer_id):
                self._send(
                    connection,
                    make_message(
                        MSG_ERROR, self.manager.device_id, peer_id or "pair", {"detail": detail}
                    ),
                    cipher,
                )
        except OSError:
            pass

    def _send_lock(self, peer_id: str):
        """Serialise encrypted writes (responses and unsolicited invites)."""
        with self._lock:
            session = self._peer_sessions.get(peer_id)
        return session["lock"] if session else nullcontext()

    def send_sync_invite(
        self, peer_id: str, pair_id: str, folder_id: str = ""
    ) -> bool:
        """Send an unsolicited sync invite to a capable connected peer.

        Only peers that advertised ``sync_v1`` receive it, so older clients
        never see an unexpected frame.  Invites are rate limited per pair.
        """
        with self._lock:
            session = self._peer_sessions.get(peer_id)
        if session is None or CAPABILITY_SYNC_V1 not in session["capabilities"]:
            return False
        key = (peer_id, pair_id)
        now = time.monotonic()
        with self._lock:
            if now - self._last_invites.get(key, 0.0) < SYNC_INVITE_INTERVAL:
                return False
            self._last_invites[key] = now
        invite = make_message(
            MSG_SYNC_INVITE,
            self.manager.device_id,
            pair_id,
            {"pair_id": pair_id, "folder_id": folder_id, "reason": "folder_changed"},
        )
        with session["lock"]:
            try:
                self._send(session["connection"], invite, session["cipher"])
            except OSError:
                return False
        logger = getattr(self.manager, "logger", None)
        if logger is not None:
            logger.info("Sent sync invite for %s to %s", pair_id, peer_id)
        return True

    def _handle_connection(self, connection: socket.socket, address: tuple[str, int]) -> None:
        connection.settimeout(HANDSHAKE_TIMEOUT)
        cipher: SessionCipher | None = None
        peer_id = ""
        try:
            hello = self._receive(connection, None)
            if hello.type != MSG_HELLO:
                raise ServerError("expected hello")
            peer_info = DeviceInfo.from_dict(hello.payload.get("device") or {})
            if not peer_info.device_id or not peer_info.public_key:
                raise ServerError("incomplete device identity")
            peer_id = peer_info.device_id
            challenge = secrets.token_bytes(32)
            with self._lock:
                self._challenges[challenge] = time.time()
                if len(self._challenges) > 128:
                    cutoff = time.time() - 120
                    for key in list(self._challenges):
                        if self._challenges[key] < cutoff:
                            self._challenges.pop(key, None)
            self._send(
                connection,
                make_message(
                    MSG_HELLO_ACK,
                    self.manager.device_id,
                    "pair",
                    {
                        "challenge": b64(challenge),
                        "device": self.manager.device_info.to_dict(),
                    },
                ),
                None,
            )

            if self._too_many_failures(address[0]):
                raise ServerError("too many authentication failures")
            request = self._receive(connection, None)
            if request.type not in (MSG_PAIR_REQUEST, MSG_AUTH):
                raise ServerError("expected authentication")
            with self._lock:
                issued = self._challenges.pop(challenge, None)
            if issued is None or time.time() - issued > HANDSHAKE_TIMEOUT:
                raise ServerError("unknown, expired or replayed challenge")
            client_share = str(request.payload.get("client_share") or "")
            if not client_share:
                raise ServerError("missing key share")
            try:
                if request.type == MSG_PAIR_REQUEST:
                    code = self.manager.consume_pairing_code()
                    if not code or not verify_pairing_mac(
                        code,
                        challenge,
                        client_share,
                        str(request.payload.get("mac") or ""),
                    ):
                        raise ServerError("pairing rejected")
                    self.manager.trust_peer(peer_id, peer_info.name, peer_info.public_key)
                else:
                    trusted = self.manager.db.get_device(peer_id)
                    if not trusted or not trusted["trusted"]:
                        raise ServerError("unauthorized device")
                    signed = (
                        challenge
                        + self.manager.device_id.encode("utf-8")
                        + client_share.encode("ascii")
                    )
                    if not Identity.verify(
                        trusted["public_key"], signed, str(request.payload.get("signature") or "")
                    ):
                        raise ServerError("invalid device signature")
                    self.manager.db.set_device_last_seen(peer_id)
            except ServerError:
                self._record_failure(address[0])
                raise
            server_share, cipher = self.manager.identity.create_session(client_share)
            ack_type = MSG_PAIR_APPROVE if request.type == MSG_PAIR_REQUEST else MSG_AUTH_ACK
            signed = (
                challenge + client_share.encode("ascii") + server_share.encode("ascii")
            )
            with self._lock:
                self._auth_failures.pop(address[0], None)
            self._send(
                connection,
                make_message(
                    ack_type,
                    self.manager.device_id,
                    "pair",
                    {
                        "server_share": server_share,
                        "signature": self.manager.identity.sign(signed),
                        "device": self.manager.device_info.to_dict(),
                    },
                ),
                None,
            )
            self.manager.on_peer_connected(peer_info)
            connection.settimeout(None)
            with self._lock:
                self._peer_sessions[peer_id] = {
                    "connection": connection,
                    "cipher": cipher,
                    "lock": threading.Lock(),
                    "capabilities": set(peer_info.capabilities),
                }

            while not self._stop.is_set():
                message = self._receive(connection, cipher)
                response = self._dispatch(message, peer_id)
                if response is not None:
                    responses = response if isinstance(response, list) else [response]
                    with self._send_lock(peer_id):
                        for item in responses:
                            self._send(connection, item, cipher)
                if message.type == "goodbye":
                    break
        except (ServerError, SecurityError, ValueError, KeyError, OSError) as exc:
            self._error(connection, cipher, "rejected: " + str(exc)[:200], peer_id)
            self.logger_debug("Connection rejected from %s: %s", address, exc)
        except Exception as exc:
            self._error(connection, cipher, "internal error", peer_id)
            logger = getattr(self.manager, "logger", None)
            if logger is not None:
                logger.exception("Internal network error from %s", address)
        finally:
            with self._lock:
                self._connections.discard(connection)
                if peer_id:
                    self._peer_sessions.pop(peer_id, None)
            try:
                connection.close()
            except OSError:
                pass
            self.sync_sessions.drop_peer(peer_id)
            self.manager.on_peer_disconnected(peer_id)

    def _too_many_failures(self, address: str) -> bool:
        """Cooldown after repeated failed authentication attempts from one IP."""
        with self._lock:
            count, when = self._auth_failures.get(address, (0, 0.0))
            return count >= 5 and time.time() - when < 60.0

    def _record_failure(self, address: str) -> None:
        with self._lock:
            count, _ = self._auth_failures.get(address, (0, 0.0))
            self._auth_failures[address] = (count + 1, time.time())

    def logger_debug(self, message: str, *args: Any) -> None:
        logger = getattr(self.manager, "logger", None)
        if logger is not None:
            logger.info(message, *args)

    # -------------------------------------------------------------- operations
    def _local_pair_id(
        self, remote_pair_id: str, payload: dict[str, Any], peer_id: str
    ) -> str | None:
        binding = self.manager.db.remote_binding_for_remote_pair(remote_pair_id, peer_id)
        if binding:
            return binding["pair_id"]
        name = payload.get("pair_name")
        if name:
            for pair in self.manager.db.list_pairs():
                if pair.name == name:
                    return pair.id
        for pair in self.manager.db.list_pairs():
            if pair.id == remote_pair_id:
                return pair.id
        return None

    def _dispatch(self, message: Message, peer_id: str) -> Message | list[Message] | None:
        if message.type == MSG_PING:
            return make_message(MSG_PONG, self.manager.device_id, message.pair_id, {})
        if message.type == "goodbye":
            return None
        if message.type == MSG_PAIR_LIST:
            pairs = [
                {"pair_id": pair.id, "name": pair.name}
                for pair in self.manager.db.list_pairs()
                if not pair.paused
            ]
            return make_message(
                MSG_PAIR_LIST,
                self.manager.device_id,
                message.pair_id,
                {"pairs": pairs},
            )
        pair_id = self._local_pair_id(message.pair_id, message.payload, peer_id)
        if pair_id is None:
            return make_message(
                MSG_ERROR,
                self.manager.device_id,
                message.pair_id,
                {"detail": "unknown folder pair"},
            )
        try:
            if message.type in (
                MSG_SYNC_MANIFEST,
                MSG_SYNC_APPLY,
                MSG_SYNC_ITEM_ACK,
                MSG_SYNC_CANCEL,
            ):
                return self.sync_sessions.handle(message, pair_id, peer_id)
            laptop_root, other_root = self.manager.db.roots_for_pair(pair_id)
            root = other_root
            if message.type == MSG_INVENTORY_REQUEST:
                return make_message(
                    MSG_INVENTORY,
                    self.manager.device_id,
                    message.pair_id,
                    inventory_payload(message.pair_id, scan_tree(root, self.manager.logger)),
                )
            if message.type == MSG_FILE_REQUEST:
                return self._send_file_chunks(message, root, peer_id)
            if message.type == MSG_FILE_PUT:
                return self._receive_file_put_prepare(message, root, pair_id, peer_id)
            if message.type == MSG_FILE_COPY:
                return self._copy_within_root(message, root)
            if message.type == MSG_FILE_CHUNK:
                return self._receive_file_chunk(message, root)
            if message.type == MSG_FILE_CANCEL:
                return self._cancel_remote_transfer(message, root)
            if message.type == MSG_QUARANTINE:
                rel_path = str(message.payload.get("rel_path") or "")
                safe_quarantine(root, rel_path, self.manager.logger)
                return make_message(
                    MSG_FILE_ACK,
                    self.manager.device_id,
                    message.pair_id,
                    {"status": "ok", "action": "quarantine", "rel_path": rel_path},
                )
        except Exception as exc:
            return make_message(
                MSG_ERROR,
                self.manager.device_id,
                message.pair_id,
                {"detail": str(exc)[:300]},
            )
        return make_message(
            MSG_ERROR,
            self.manager.device_id,
            message.pair_id,
            {"detail": "unsupported message type"},
        )

    @staticmethod
    def _valid_transfer_id(transfer_id: str) -> bool:
        return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", transfer_id or ""))

    def _discard_remote_transfer(self, record: dict[str, Any]) -> None:
        """Delete a failed/cancelled upload temp file and its journal row."""
        temp_path = Path(record["temp_path"])
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        self.manager.db.finish_remote_transfer(str(record["id"]))

    def _cancel_remote_transfer(self, message: Message, root: str) -> Message:
        transfer_id = str(message.payload.get("transfer_id") or "")
        if not self._valid_transfer_id(transfer_id):
            raise ServerError("invalid transfer id")
        record = self.manager.db.get_remote_transfer(transfer_id)
        if record is not None:
            if str(record["pair_id"]) != message.pair_id:
                raise ServerError("transfer belongs to a different folder pair")
            incoming = (Path(root) / ".synclink" / "incoming").resolve()
            temp_path = Path(record["temp_path"]).resolve()
            if temp_path.parent != incoming:
                raise ServerError("invalid transfer temp path")
            self._discard_remote_transfer(record)
        return make_message(
            MSG_FILE_ACK,
            self.manager.device_id,
            message.pair_id,
            {"status": "cancelled", "transfer_id": transfer_id},
        )

    def _send_file_chunks(self, message: Message, root: str, peer_id: str) -> Message:
        rel_path = str(message.payload.get("rel_path") or "")
        expected_hash = str(message.payload.get("expected_hash") or "")
        transfer_id = str(message.payload.get("transfer_id") or "")
        if transfer_id and not self._valid_transfer_id(transfer_id):
            raise ServerError("invalid transfer id")
        try:
            offset = int(message.payload.get("offset") or 0)
        except (TypeError, ValueError) as exc:
            raise ServerError("invalid offset") from exc
        source = safe_join(root, rel_path)
        if not source.is_file():
            raise ServerError("file is unavailable")
        actual = sha256_file(source)
        if expected_hash and actual != expected_hash:
            raise ServerError("source hash changed during sync")
        size = source.stat().st_size
        if offset < 0 or offset > size:
            raise ServerError("invalid offset")
        final_chunk = {
            "transfer_id": transfer_id,
            "offset": offset,
            "data": b64(b""),
            "final": True,
            "hash": actual,
            "size": size,
        }
        if offset == size:
            return make_message(MSG_FILE_CHUNK, self.manager.device_id, message.pair_id, final_chunk)
        responses: list[Message] = []
        with source.open("rb") as handle:
            handle.seek(offset)
            while True:
                block = handle.read(NETWORK_CHUNK_SIZE)
                if not block:
                    break
                responses.append(
                    make_message(
                        MSG_FILE_CHUNK,
                        self.manager.device_id,
                        message.pair_id,
                        {
                            "transfer_id": transfer_id,
                            "offset": offset,
                            "data": b64(block),
                        },
                    )
                )
                offset += len(block)
        if not responses or offset != size:
            raise ServerError("empty or incomplete file")
        last = responses[-1].payload
        last["final"] = True
        last["hash"] = actual
        last["size"] = size
        return responses

    def _copy_within_root(self, message: Message, root: str) -> Message:
        """Duplicate a file on the peer side without sending its bytes twice."""
        rel_path = str(message.payload.get("rel_path") or "")
        target_rel = str(message.payload.get("target_rel") or "")
        expected_hash = str(message.payload.get("expected_hash") or "")
        source = safe_join(root, rel_path)
        target = safe_join(root, target_rel)
        if not source.is_file():
            raise ServerError("source file is unavailable")
        if target.exists():
            safe_quarantine(root, target_rel, self.manager.logger)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = prepare_temp_path(target)
        digest = copy_verified(source, temp, target, expected_hash, self.manager.logger)
        return make_message(
            MSG_FILE_ACK,
            self.manager.device_id,
            message.pair_id,
            {"status": "ok", "hash": digest, "action": "copy", "rel_path": target_rel},
        )

    def _receive_file_put_prepare(
        self, message: Message, root: str, pair_id: str, peer_id: str
    ) -> Message:
        rel_path = str(message.payload.get("rel_path") or "")
        expected_hash = str(message.payload.get("expected_hash") or "")
        transfer_id = str(message.payload.get("transfer_id") or "")
        if not self._valid_transfer_id(transfer_id):
            raise ServerError("invalid transfer id")
        if not is_valid_hash(expected_hash):
            raise ServerError("invalid expected hash")
        try:
            size = int(message.payload.get("size") or 0)
        except (TypeError, ValueError) as exc:
            raise ServerError("invalid file size") from exc
        if size < 0 or size > MAX_TRANSFER_BYTES:
            raise ServerError("file size is outside the supported range")
        validated_rel_path = safe_join(root, rel_path).relative_to(Path(root).resolve()).as_posix()
        destination = safe_join(root, rel_path)
        self.sync_sessions.check_upload_destination(
            pair_id, peer_id, root, validated_rel_path
        )

        def ready(offset: int, status: str) -> Message:
            return make_message(
                MSG_FILE_ACK,
                self.manager.device_id,
                message.pair_id,
                {
                    "status": status,
                    "offset": int(offset),
                    "size": size,
                    "transfer_id": transfer_id,
                },
            )

        existing = self.manager.db.get_remote_transfer(transfer_id)
        if existing:
            if (
                str(existing["pair_id"]) != message.pair_id
                or str(existing["rel_path"]) != validated_rel_path
                or str(existing["expected_hash"]) != expected_hash
                or int(existing.get("expected_size") or 0) not in (0, size)
                or str(existing.get("state") or "inflight") != "inflight"
            ):
                self._discard_remote_transfer(existing)
            else:
                temp_path = Path(existing["temp_path"])
                incoming = (Path(root) / ".synclink" / "incoming").resolve()
                if temp_path.resolve().parent != incoming:
                    raise ServerError("invalid transfer temp path")
                if temp_path.exists():
                    recorded = int(existing["bytes_received"])
                    if recorded < 0 or recorded > size:
                        self._discard_remote_transfer(existing)
                    else:
                        actual_len = temp_path.stat().st_size
                        if actual_len != recorded:
                            if actual_len < recorded:
                                self.manager.db.update_remote_transfer(transfer_id, actual_len)
                                recorded = actual_len
                            else:
                                with temp_path.open("r+b") as handle:
                                    handle.truncate(recorded)
                        needed = size - recorded
                        try:
                            free = shutil.disk_usage(destination.parent).free
                        except OSError:
                            free = needed
                        if free < needed:
                            raise ServerError("insufficient destination storage")
                        return ready(recorded, "resume")
                else:
                    self.manager.db.finish_remote_transfer(transfer_id)

        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            free = shutil.disk_usage(destination.parent).free
        except OSError:
            free = size
        if free < size:
            raise ServerError("insufficient destination storage")
        internal = Path(root) / ".synclink" / "incoming"
        internal.mkdir(parents=True, exist_ok=True)
        temp_path = internal / f"{transfer_id}.part"
        self.manager.db.add_remote_transfer(
            transfer_id, message.pair_id, validated_rel_path, expected_hash, str(temp_path), size
        )
        return ready(0, "ready")

    def _receive_file_chunk(self, message: Message, root: str) -> Message | None:
        transfer_id = str(message.payload.get("transfer_id") or "")
        if not self._valid_transfer_id(transfer_id):
            raise ServerError("invalid transfer id")
        record = self.manager.db.get_remote_transfer(transfer_id)
        if not record:
            raise ServerError("unknown transfer")
        if str(record["pair_id"]) != message.pair_id:
            raise ServerError("transfer belongs to a different folder pair")
        if str(record.get("state") or "inflight") != "inflight":
            raise ServerError("transfer is not inflight")
        try:
            offset = int(message.payload.get("offset") or 0)
        except (TypeError, ValueError) as exc:
            raise ServerError("invalid chunk offset") from exc
        if offset != int(record["bytes_received"]):
            raise ServerError("out-of-order chunk")
        data = unb64(str(message.payload.get("data") or ""))
        if len(data) > NETWORK_CHUNK_SIZE:
            raise ServerError("chunk exceeds negotiated chunk size")
        expected_size = int(record.get("expected_size") or 0)
        total = offset + len(data)
        if expected_size and total > expected_size:
            raise ServerError("chunk exceeds declared file size")
        path = Path(record["temp_path"])
        incoming = (Path(root) / ".synclink" / "incoming").resolve()
        if path.resolve().parent != incoming:
            raise ServerError("invalid transfer temp path")
        path.parent.mkdir(parents=True, exist_ok=True)
        if offset and not path.exists():
            raise ServerError("transfer temp file is missing")
        mode = "r+b" if path.exists() and offset else "wb"
        with path.open(mode) as handle:
            handle.seek(offset)
            handle.write(data)
            handle.flush()
        self.manager.db.update_remote_transfer(transfer_id, total)
        if not bool(message.payload.get("final")):
            return None
        if expected_size and total != expected_size:
            self._discard_remote_transfer(record)
            raise ServerError("incomplete file; destination not replaced")
        digest = sha256_file(path)
        if not is_valid_hash(record["expected_hash"]) or digest != record["expected_hash"]:
            self._discard_remote_transfer(record)
            raise ServerError("hash mismatch; destination not replaced")
        destination = safe_join(root, record["rel_path"])
        atomic_replace(path, destination)
        self.manager.db.finish_remote_transfer(transfer_id)
        return make_message(
            MSG_FILE_ACK,
            self.manager.device_id,
            message.pair_id,
            {
                "status": "ok",
                "transfer_id": transfer_id,
                "hash": digest,
                "size": total,
                "rel_path": record["rel_path"],
            },
        )
