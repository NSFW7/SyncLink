"""TCP client: authenticated handshake and verified remote file operations."""

from __future__ import annotations

import socket
import threading
from pathlib import Path
from typing import Any

from shared.constants import (
    HANDSHAKE_TIMEOUT,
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
    MSG_QUARANTINE,
)
from shared.network_protocol import DeviceInfo, files_from_payload, read_frame, write_frame
from shared.protocol import Message, decode_message, make_message

from .crypto import Identity, SecurityError, SessionCipher, b64, pairing_mac, unb64


class PeerError(Exception):
    """Connection, authentication or transfer failure."""


class PeerConnection:
    """One authenticated connection to another SyncLink device."""

    def __init__(
        self,
        host: str,
        port: int,
        local_info: DeviceInfo,
        identity: Identity,
        code: str | None = None,
        logger: Any | None = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.local_info = local_info
        self.identity = identity
        self.code = code
        self.logger = logger
        self.socket: socket.socket | None = None
        self.cipher: SessionCipher | None = None
        self.peer: DeviceInfo | None = None
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- handshake
    def connect(self) -> DeviceInfo:
        """Open the socket and complete pairing or trusted authentication."""
        self.socket = socket.create_connection((self.host, self.port), timeout=HANDSHAKE_TIMEOUT)
        self.socket.settimeout(HANDSHAKE_TIMEOUT)
        self._send_plain(
            make_message(
                MSG_HELLO,
                self.local_info.device_id,
                "pair",
                {"device": self.local_info.to_dict()},
            )
        )
        ack = decode_message(read_frame(self.socket))
        if ack.type != MSG_HELLO_ACK:
            raise PeerError("device did not send hello acknowledgement")
        challenge = unb64(str(ack.payload.get("challenge") or ""))
        peer = DeviceInfo.from_dict(ack.payload.get("device") or {})
        if peer.protocol_version != self.local_info.protocol_version:
            raise PeerError("incompatible protocol version")
        ephemeral, share = self.identity.new_ephemeral()
        if self.code:
            message = make_message(
                MSG_PAIR_REQUEST,
                self.local_info.device_id,
                "pair",
                {
                    "device": self.local_info.to_dict(),
                    "mac": pairing_mac(self.code, challenge, share),
                    "client_share": share,
                },
            )
        else:
            signed = challenge + peer.device_id.encode("utf-8") + share.encode("ascii")
            message = make_message(
                MSG_AUTH,
                self.local_info.device_id,
                "pair",
                {
                    "device": self.local_info.to_dict(),
                    "signature": self.identity.sign(signed),
                    "client_share": share,
                },
            )
        self._send_plain(message)
        reply = decode_message(read_frame(self.socket))
        if reply.type == MSG_ERROR:
            raise PeerError(str(reply.payload.get("detail") or "connection rejected"))
        if reply.type not in (MSG_PAIR_APPROVE, MSG_AUTH_ACK):
            raise PeerError("unexpected authentication response")
        server_share = str(reply.payload.get("server_share") or "")
        signed = challenge + share.encode("ascii") + server_share.encode("ascii")
        if not Identity.verify(
            peer.public_key, signed, str(reply.payload.get("signature") or "")
        ):
            raise PeerError("device identity verification failed")
        if not server_share:
            raise PeerError("missing server key share")
        self.cipher = self.identity.session_for(ephemeral, server_share, share)
        self.peer = DeviceInfo.from_dict(reply.payload.get("device") or peer.to_dict())
        self.socket.settimeout(None)
        return self.peer

    # ------------------------------------------------------------------ framing
    def _invalidate(self) -> None:
        """Mark the socket unusable so the manager can reconnect on next use."""
        sock, self.socket = self.socket, None
        self.cipher = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _send_plain(self, message: Message) -> None:
        if self.socket is None:
            raise PeerError("not connected")
        try:
            write_frame(self.socket, message.to_dict())
        except OSError as exc:
            self._invalidate()
            raise PeerError("connection lost") from exc

    def _send(self, message: Message) -> None:
        if self.socket is None or self.cipher is None:
            raise PeerError("encrypted session not ready")
        with self._lock:
            try:
                write_frame(self.socket, self.cipher.seal(message.to_dict()))
            except OSError as exc:
                self._invalidate()
                raise PeerError("connection lost") from exc

    def _read(self) -> Message:
        if self.socket is None or self.cipher is None:
            raise PeerError("encrypted session not ready")
        with self._lock:
            try:
                frame = self.cipher.open(read_frame(self.socket))
            except (OSError, ConnectionError, SecurityError, ValueError) as exc:
                self._invalidate()
                raise PeerError("connection lost") from exc
        message = decode_message(frame)
        if message.type == MSG_ERROR:
            raise PeerError(str(message.payload.get("detail") or "remote error"))
        return message

    def wait_for(self, expected: str | tuple[str, ...]) -> Message:
        """Read frames until the expected response type arrives."""
        if isinstance(expected, str):
            expected = (expected,)
        while True:
            response = self._read()
            if response.type == MSG_PING:
                self._send(make_message(MSG_PING, self.local_info.device_id, "pair", {}))
                continue
            if response.type in expected:
                return response

    def request(self, message: Message, expected: str | tuple[str, ...]) -> Message:
        """Send a request and return the matching response frame."""
        self._send(message)
        return self.wait_for(expected)

    # --------------------------------------------------------------- operations
    def inventory(self, pair_id: str, pair_name: str = "") -> dict[str, Any]:
        response = self.request(
            make_message(
                MSG_INVENTORY_REQUEST,
                self.local_info.device_id,
                pair_id,
                {"pair_name": pair_name},
            ),
            MSG_INVENTORY,
        )
        return {
            "pair_id": response.payload.get("pair_id", pair_id),
            "files": files_from_payload(response.payload),
        }

    def pairs(self) -> list[dict[str, Any]]:
        """List folder pairs advertised by the authenticated peer."""
        response = self.request(
            make_message(MSG_PAIR_LIST, self.local_info.device_id, "manual", {}),
            MSG_PAIR_LIST,
        )
        pairs = response.payload.get("pairs") or []
        return [dict(pair) for pair in pairs if isinstance(pair, dict)]

    def cancel(self, pair_id: str, transfer_id: str) -> None:
        """Cancel an in-flight upload on the peer and discard its partial file."""
        response = self.request(
            make_message(
                MSG_FILE_CANCEL,
                self.local_info.device_id,
                pair_id,
                {"transfer_id": transfer_id},
            ),
            MSG_FILE_ACK,
        )
        if str(response.payload.get("status")) != "cancelled":
            raise PeerError("remote cancellation was not acknowledged")

    def download(
        self,
        pair_id: str,
        rel_path: str,
        expected_hash: str,
        transfer_id: str,
        temp_path: Path,
        pair_name: str = "",
        offset: int = 0,
    ) -> str:
        """Receive a file into ``temp_path`` and verify its SHA-256.

        ``offset`` supports resuming into an existing partial file whose length
        is exactly ``offset`` bytes.
        """
        from ..hashing import is_valid_hash, sha256_file

        if offset < 0:
            raise PeerError("invalid download offset")
        if offset and (not temp_path.exists() or temp_path.stat().st_size != offset):
            raise PeerError("partial download does not match resume offset")
        self._send(
            make_message(
                MSG_FILE_REQUEST,
                self.local_info.device_id,
                pair_id,
                {
                    "rel_path": rel_path,
                    "expected_hash": expected_hash,
                    "offset": offset,
                    "transfer_id": transfer_id,
                    "pair_name": pair_name,
                },
            )
        )
        temp_path.parent.mkdir(parents=True, exist_ok=True)
        received = offset
        digest: str | None = None
        mode = "r+b" if offset else "wb"
        with temp_path.open(mode) as handle:
            handle.seek(offset)
            while True:
                frame = self._read()
                if frame.type != MSG_FILE_CHUNK:
                    raise PeerError(f"unexpected transfer frame: {frame.type}")
                if str(frame.payload.get("transfer_id") or transfer_id) != transfer_id:
                    raise PeerError("download chunk has wrong transfer id")
                chunk_offset = int(frame.payload.get("offset") or 0)
                if chunk_offset != received:
                    raise PeerError("out-of-order file chunk")
                data = unb64(str(frame.payload.get("data") or ""))
                handle.write(data)
                handle.flush()
                received += len(data)
                if bool(frame.payload.get("final")):
                    digest = str(frame.payload.get("hash") or "")
                    break
        actual = sha256_file(temp_path)
        if not digest or not is_valid_hash(digest) or actual != digest:
            temp_path.unlink(missing_ok=True)
            raise PeerError("downloaded file failed SHA-256 verification")
        if expected_hash and actual != expected_hash:
            temp_path.unlink(missing_ok=True)
            raise PeerError("downloaded file failed SHA-256 verification")
        return actual

    def upload(
        self,
        pair_id: str,
        source: Path,
        rel_path: str,
        expected_hash: str,
        transfer_id: str,
        pair_name: str = "",
    ) -> str:
        """Send a local file in chunks; peer verifies before replacing."""
        from ..hashing import sha256_file

        size = source.stat().st_size
        actual = sha256_file(source)
        if actual != expected_hash:
            raise PeerError("source hash changed before upload")
        ack = self.request(
            make_message(
                MSG_FILE_PUT,
                self.local_info.device_id,
                pair_id,
                {
                    "rel_path": rel_path,
                    "expected_hash": expected_hash,
                    "size": size,
                    "transfer_id": transfer_id,
                    "pair_name": pair_name,
                },
            ),
            MSG_FILE_ACK,
        )
        if ack.type == MSG_ERROR:
            raise PeerError(str(ack.payload.get("detail") or "upload rejected"))
        offset = int(ack.payload.get("offset") or 0)
        with source.open("rb") as handle:
            handle.seek(offset)
            pending = handle.read(64 * 1024)
            if not pending:
                self._send(
                    make_message(
                        MSG_FILE_CHUNK,
                        self.local_info.device_id,
                        pair_id,
                        {
                            "transfer_id": transfer_id,
                            "offset": offset,
                            "data": b64(b""),
                            "final": True,
                        },
                    )
                )
            else:
                while pending:
                    block = pending
                    pending = handle.read(64 * 1024)
                    self._send(
                        make_message(
                            MSG_FILE_CHUNK,
                            self.local_info.device_id,
                            pair_id,
                            {
                                "transfer_id": transfer_id,
                                "offset": offset,
                                "data": b64(block),
                                "final": not pending,
                            },
                        )
                    )
                    offset += len(block)
        result = self.wait_for(MSG_FILE_ACK)
        if str(result.payload.get("status")) != "ok":
            raise PeerError("peer did not acknowledge the file")
        return str(result.payload.get("hash") or actual)

    def copy(
        self,
        pair_id: str,
        rel_path: str,
        target_rel: str,
        expected_hash: str,
        pair_name: str = "",
    ) -> str:
        """Ask the peer to duplicate one of its local files, hash-verified."""
        response = self.request(
            make_message(
                MSG_FILE_COPY,
                self.local_info.device_id,
                pair_id,
                {
                    "rel_path": rel_path,
                    "target_rel": target_rel,
                    "expected_hash": expected_hash,
                    "pair_name": pair_name,
                },
            ),
            MSG_FILE_ACK,
        )
        if str(response.payload.get("status")) != "ok":
            raise PeerError("remote copy failed")
        return str(response.payload.get("hash") or expected_hash)

    def quarantine(self, pair_id: str, rel_path: str, pair_name: str = "") -> None:
        response = self.request(
            make_message(
                MSG_QUARANTINE,
                self.local_info.device_id,
                pair_id,
                {"rel_path": rel_path, "pair_name": pair_name},
            ),
            (MSG_FILE_ACK, MSG_ERROR),
        )
        if str(response.payload.get("status")) != "ok":
            raise PeerError("remote quarantine failed")

    def close(self) -> None:
        """Send goodbye and close the socket."""
        if self.socket is None:
            return
        try:
            if self.cipher is not None:
                self._send(make_message("goodbye", self.local_info.device_id, "pair", {}))
        except (OSError, PeerError, SecurityError):
            pass
        sock = self.socket
        try:
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            if sock is not None:
                sock.close()
        except OSError:
            pass
        self.socket = None
        self.cipher = None
