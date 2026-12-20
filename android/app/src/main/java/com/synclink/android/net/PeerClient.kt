package com.synclink.android.net

import com.synclink.android.crypto.Base64Url
import com.synclink.android.crypto.Crypto
import com.synclink.android.protocol.DeviceInfo
import com.synclink.android.protocol.Message
import com.synclink.android.protocol.MessageTypes
import com.synclink.android.protocol.ProtocolConstants
import com.synclink.android.sync.ManifestAck
import com.synclink.android.sync.SyncPlanPage
import com.synclink.android.sync.SyncResult
import com.synclink.android.transfers.TransferSanitizer
import com.synclink.android.transfers.TransferState
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import java.io.BufferedInputStream
import java.io.BufferedOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.charset.StandardCharsets

class PeerTransferException(message: String, cause: Throwable? = null) : Exception(message, cause)

class TransferCancelledException : Exception("transfer cancelled")

class PeerClient(
    private val host: String,
    private val port: Int,
    private val localDevice: DeviceInfo,
    private val ed25519Seed: ByteArray,
    private val pairingCode: String? = null
) {
    private val gson = Gson()
    private var socket: Socket? = null
    private var input: BufferedInputStream? = null
    private var output: BufferedOutputStream? = null
    private var sessionKey: ByteArray? = null
    private var sendSeq: Long = 0
    private var recvSeq: Long = 0
    private val sendLock = Any()
    private val receiveLock = Any()
    var peerInfo: DeviceInfo? = null
        private set

    @Volatile
    var pendingInvite: SyncInvite? = null
        private set

    fun consumeInvite(): SyncInvite? {
        val invite = pendingInvite
        pendingInvite = null
        return invite
    }

    private fun recordInvite(message: Message) {
        pendingInvite = SyncInvite(
            pairId = (message.payload["pair_id"] as? String) ?: message.pairId,
            folderId = (message.payload["folder_id"] as? String).orEmpty()
        )
    }

    val isConnected: Boolean
        get() = socket != null && sessionKey != null && socket?.isConnected == true && socket?.isClosed == false

    @Throws(Exception::class)
    fun connect(): DeviceInfo {
        val s = Socket()
        s.soTimeout = 0
        s.connect(InetSocketAddress(host, port), ProtocolConstants.HANDSHAKE_TIMEOUT_MS.toInt())
        s.soTimeout = ProtocolConstants.HANDSHAKE_TIMEOUT_MS.toInt()
        socket = s
        input = BufferedInputStream(s.getInputStream())
        output = BufferedOutputStream(s.getOutputStream())

        val hello = Message.make(
            type = MessageTypes.HELLO,
            deviceId = localDevice.deviceId,
            pairId = "pair",
            payload = mapOf("device" to localDevice.toMap())
        )
        sendPlain(hello)

        val ackRaw = FrameCodec.readFrame(input!!)
        val ackMap = gson.fromJson<Map<String, Any?>>(FrameCodec.bytesToUtf8(ackRaw), object : TypeToken<Map<String, Any?>>() {}.type)
        val ackMsg = Message.fromMap(ackMap)
        if (ackMsg.type != MessageTypes.HELLO_ACK) {
            throw IllegalStateException("expected hello_ack, got ${ackMsg.type}")
        }
        val challengeB64 = ackMsg.payload["challenge"] as? String ?: throw IllegalStateException("missing challenge")
        val challenge = Base64Url.decode(challengeB64)
        @Suppress("UNCHECKED_CAST")
        val peerDevMap = (ackMsg.payload["device"] as? Map<String, Any?>)
            ?: throw IllegalStateException("missing device in hello_ack")
        val peer = DeviceInfo.fromMap(peerDevMap)
        if (peer.protocolVersion != localDevice.protocolVersion) {
            throw IllegalStateException("incompatible protocol version: ${peer.protocolVersion}")
        }
        val eph = Crypto.x25519GenerateEphemeral()
        val shareB64 = eph.publicB64

        if (pairingCode != null) {
            val mac = Crypto.pairingMac(pairingCode, challenge, shareB64)
            val req = Message.make(
                type = MessageTypes.PAIR_REQUEST,
                deviceId = localDevice.deviceId,
                pairId = "pair",
                payload = mapOf(
                    "device" to localDevice.toMap(),
                    "mac" to mac,
                    "client_share" to shareB64
                )
            )
            sendPlain(req)
        } else {
            val signed = challenge + peer.deviceId.toByteArray(StandardCharsets.UTF_8) + shareB64.toByteArray(StandardCharsets.US_ASCII)
            val sig = Crypto.ed25519Sign(ed25519Seed, signed)
            val req = Message.make(
                type = MessageTypes.AUTH,
                deviceId = localDevice.deviceId,
                pairId = "pair",
                payload = mapOf(
                    "device" to localDevice.toMap(),
                    "signature" to Base64Url.encode(sig),
                    "client_share" to shareB64
                )
            )
            sendPlain(req)
        }

        val replyRaw = FrameCodec.readFrame(input!!)
        val replyMap = gson.fromJson<Map<String, Any?>>(FrameCodec.bytesToUtf8(replyRaw), object : TypeToken<Map<String, Any?>>() {}.type)
        val replyMsg = Message.fromMap(replyMap)
        if (replyMsg.type == MessageTypes.ERROR) {
            val detail = replyMsg.payload["detail"] as? String ?: "connection rejected"
            throw IllegalStateException(detail)
        }
        if (replyMsg.type != MessageTypes.PAIR_APPROVE && replyMsg.type != MessageTypes.AUTH_ACK) {
            throw IllegalStateException("unexpected auth response: ${replyMsg.type}")
        }
        val serverShare = replyMsg.payload["server_share"] as? String
            ?: throw IllegalStateException("missing server_share")
        val serverSigB64 = replyMsg.payload["signature"] as? String
            ?: throw IllegalStateException("missing signature")
        val signedVerify = challenge + shareB64.toByteArray(StandardCharsets.US_ASCII) + serverShare.toByteArray(StandardCharsets.US_ASCII)
        val peerPubRaw = Base64Url.decode(peer.publicKey)
        if (!Crypto.ed25519Verify(peerPubRaw, signedVerify, Base64Url.decode(serverSigB64))) {
            throw IllegalStateException("device identity verification failed")
        }
        val shared = Crypto.x25519SharedRaw(eph.private, Base64Url.decode(serverShare))
        sessionKey = Crypto.hkdfSha256SessionKey(shareB64, serverShare, shared)
        sendSeq = 0
        recvSeq = 0
        peerInfo = peer
        s.soTimeout = 0
        return peer
    }

    @Throws(Exception::class)
    private fun sendPlain(msg: Message) {
        val json = gson.toJson(msg.toMap())
        FrameCodec.writeFrame(output!!, FrameCodec.utf8ToBytes(json))
    }

    @Throws(Exception::class)
    fun sendEncrypted(msg: Message) {
        synchronized(sendLock) {
            val key = sessionKey ?: throw IllegalStateException("no session")
            val out = output ?: throw IllegalStateException("no session")
            val json = gson.toJson(msg.toMap())
            val (nonce, ct) = Crypto.aesGcmSeal(key, sendSeq, FrameCodec.utf8ToBytes(json))
            val seq = sendSeq
            sendSeq += 1
            val frame = mapOf(
                "iv" to Base64Url.encode(nonce),
                "ct" to Base64Url.encode(ct),
                "seq" to seq
            )
            FrameCodec.writeFrame(out, FrameCodec.utf8ToBytes(gson.toJson(frame)))
        }
    }

    @Throws(Exception::class)
    fun receiveEncrypted(): Message {
        synchronized(receiveLock) {
            val key = sessionKey ?: throw IllegalStateException("no session")
            val inp = input ?: throw IllegalStateException("no session")
            val raw = FrameCodec.readFrame(inp)
            val frameMap = gson.fromJson<Map<String, Any?>>(FrameCodec.bytesToUtf8(raw), object : TypeToken<Map<String, Any?>>() {}.type)
            val seqNum = ((frameMap["seq"] as? Number)?.toLong()) ?: throw IllegalStateException("missing seq")
            if (seqNum != recvSeq) {
                throw IllegalStateException("out-of-order or replayed encrypted frame")
            }
            val iv = Base64Url.decode(frameMap["iv"] as? String ?: throw IllegalStateException("missing iv"))
            val ct = Base64Url.decode(frameMap["ct"] as? String ?: throw IllegalStateException("missing ct"))
            val pt = Crypto.aesGcmOpen(key, seqNum, iv, ct)
            recvSeq += 1
            val msgMap = gson.fromJson<Map<String, Any?>>(String(pt, StandardCharsets.UTF_8), object : TypeToken<Map<String, Any?>>() {}.type)
            return Message.fromMap(msgMap)
        }
    }

    fun invalidate() {
        val currentSocket = socket
        socket = null
        input = null
        output = null
        sessionKey = null
        peerInfo = null
        try {
            currentSocket?.close()
        } catch (_: Exception) {
        }
    }

    fun close() {
        invalidate()
    }

    private fun payloadString(payload: Map<String, Any?>, key: String): String =
        (payload[key] as? String).orEmpty()

    private fun payloadLong(payload: Map<String, Any?>, key: String, default: Long = 0L): Long =
        (payload[key] as? Number)?.toLong() ?: default

    private fun payloadBoolean(payload: Map<String, Any?>, key: String): Boolean =
        (payload[key] as? Boolean) == true

    private fun requireConnected() {
        if (!isConnected) throw PeerTransferException("not connected")
    }

    fun waitFor(expected: Set<String>): Message {
        requireConnected()
        while (true) {
            val response = try {
                receiveEncrypted()
            } catch (exc: TransferCancelledException) {
                throw exc
            } catch (exc: PeerTransferException) {
                throw exc
            } catch (exc: IOException) {
                invalidate()
                throw PeerTransferException("connection lost", exc)
            } catch (exc: Exception) {
                invalidate()
                throw PeerTransferException(exc.message ?: "connection lost", exc)
            }
            when (response.type) {
                MessageTypes.PING -> {
                    sendEncrypted(
                        Message.make(
                            type = MessageTypes.PONG,
                            deviceId = localDevice.deviceId,
                            pairId = response.pairId,
                            payload = emptyMap()
                        )
                    )
                }
                MessageTypes.SYNC_INVITE -> recordInvite(response)
                MessageTypes.ERROR -> throw PeerTransferException(
                    payloadString(response.payload, "detail").ifBlank { "remote error" }
                )
                else -> {
                    if (response.type in expected) return response
                    throw PeerTransferException("unexpected frame: ${response.type}")
                }
            }
        }
    }

    fun request(message: Message, expected: Set<String>): Message {
        requireConnected()
        try {
            sendEncrypted(message)
        } catch (exc: IOException) {
            invalidate()
            throw PeerTransferException("connection lost", exc)
        } catch (exc: Exception) {
            if (exc is PeerTransferException || exc is TransferCancelledException) throw exc
            invalidate()
            throw PeerTransferException(exc.message ?: "connection lost", exc)
        }
        return waitFor(expected)
    }

    fun listPairs(): List<DesktopPair> {
        val response = request(
            Message.make(
                type = MessageTypes.PAIR_LIST,
                deviceId = localDevice.deviceId,
                pairId = "manual",
                payload = emptyMap()
            ),
            setOf(MessageTypes.PAIR_LIST)
        )
        val rawPairs = response.payload["pairs"] as? List<*> ?: return emptyList()
        return rawPairs.mapNotNull { item ->
            @Suppress("UNCHECKED_CAST")
            val map = item as? Map<String, Any?> ?: return@mapNotNull null
            val id = (map["pair_id"] as? String)?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
            val name = (map["name"] as? String)?.takeIf { it.isNotBlank() } ?: id
            DesktopPair(id = id, name = name)
        }
    }

    fun inventory(pairId: String): List<DesktopFile> {
        val response = request(
            Message.make(
                type = MessageTypes.INVENTORY_REQUEST,
                deviceId = localDevice.deviceId,
                pairId = pairId,
                payload = mapOf("pair_name" to "")
            ),
            setOf(MessageTypes.INVENTORY)
        )
        val rawFiles = response.payload["files"] as? List<*> ?: return emptyList()
        return rawFiles.mapNotNull { item ->
            @Suppress("UNCHECKED_CAST")
            val map = item as? Map<String, Any?> ?: return@mapNotNull null
            val relPath = (map["rel_path"] as? String)?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
            if (!TransferSanitizer.isSafeRelativePath(relPath)) return@mapNotNull null
            DesktopFile(
                relPath = relPath,
                sizeBytes = (map["size"] as? Number)?.toLong() ?: 0L,
                sha256 = (map["sha256"] as? String).orEmpty(),
                modifiedAtNs = (map["mtime_ns"] as? Number)?.toLong() ?: 0L
            )
        }
    }

    fun cancelUpload(pairId: String, transferId: String) {
        val response = request(
            Message.make(
                type = MessageTypes.FILE_CANCEL,
                deviceId = localDevice.deviceId,
                pairId = pairId,
                payload = mapOf("transfer_id" to transferId)
            ),
            setOf(MessageTypes.FILE_ACK)
        )
        if (payloadString(response.payload, "status") != "cancelled") {
            throw PeerTransferException("remote cancellation was not acknowledged")
        }
    }

    private fun skipFully(input: InputStream, count: Long, isCancelled: () -> Boolean) {
        var remaining = count
        val buffer = ByteArray(8 * 1024)
        while (remaining > 0L) {
            if (isCancelled()) throw TransferCancelledException()
            val skipped = input.skip(remaining)
            if (skipped > 0L) {
                remaining -= skipped
            } else {
                val read = input.read(buffer, 0, minOf(buffer.size.toLong(), remaining).toInt())
                if (read < 0) throw PeerTransferException("source ended before resume offset")
                if (read > 0) remaining -= read.toLong()
            }
        }
    }

    fun uploadStream(
        pairId: String,
        relPath: String,
        sizeBytes: Long,
        sha256: String,
        transferId: String,
        input: InputStream,
        onProgress: (Long) -> Unit = {},
        onStage: (TransferState) -> Unit = {},
        isCancelled: () -> Boolean = { false }
    ): String {
        requireConnected()
        if (!TransferSanitizer.isValidTransferId(transferId)) {
            throw PeerTransferException("invalid transfer id")
        }
        if (!TransferSanitizer.isValidSha256(sha256)) {
            throw PeerTransferException("invalid source hash")
        }
        if (sizeBytes < 0L || sizeBytes > ProtocolConstants.MAX_TRANSFER_BYTES) {
            throw PeerTransferException("file size is outside the supported range")
        }
        if (!TransferSanitizer.isSafeRelativePath(relPath)) {
            throw PeerTransferException("invalid destination file name")
        }
        try {
            onStage(TransferState.CONNECTING)
            if (isCancelled()) throw TransferCancelledException()
            val ack = request(
                Message.make(
                    type = MessageTypes.FILE_PUT,
                    deviceId = localDevice.deviceId,
                    pairId = pairId,
                    payload = mapOf(
                        "rel_path" to relPath,
                        "expected_hash" to sha256,
                        "size" to sizeBytes,
                        "transfer_id" to transferId
                    )
                ),
                setOf(MessageTypes.FILE_ACK)
            )
            val ackTransfer = payloadString(ack.payload, "transfer_id")
            if (ackTransfer.isNotBlank() && ackTransfer != transferId) {
                throw PeerTransferException("upload acknowledgement has wrong transfer id")
            }
            val offset = payloadLong(ack.payload, "offset")
            if (offset < 0L || offset > sizeBytes) {
                throw PeerTransferException("invalid resume offset from desktop")
            }
            onStage(TransferState.TRANSFERRING)
            onProgress(offset)
            skipFully(input, offset, isCancelled)
            var sent = offset
            val buffer = ByteArray(ProtocolConstants.NETWORK_CHUNK_SIZE)
            if (sizeBytes == 0L || offset == sizeBytes) {
                if (isCancelled()) throw TransferCancelledException()
                sendEncrypted(
                    Message.make(
                        type = MessageTypes.FILE_CHUNK,
                        deviceId = localDevice.deviceId,
                        pairId = pairId,
                        payload = mapOf(
                            "transfer_id" to transferId,
                            "offset" to sent,
                            "data" to Base64Url.encode(ByteArray(0)),
                            "final" to true
                        )
                    )
                )
                onProgress(sent)
            } else {
                while (sent < sizeBytes) {
                    if (isCancelled()) throw TransferCancelledException()
                    val read = input.read(buffer)
                    if (read < 0) {
                        throw PeerTransferException("source file ended before the declared size")
                    }
                    if (read == 0) continue
                    val nextSent = sent + read.toLong()
                    if (nextSent > sizeBytes) {
                        throw PeerTransferException("source file is larger than the declared size")
                    }
                    sendEncrypted(
                        Message.make(
                            type = MessageTypes.FILE_CHUNK,
                            deviceId = localDevice.deviceId,
                            pairId = pairId,
                            payload = mapOf(
                                "transfer_id" to transferId,
                                "offset" to sent,
                                "data" to Base64Url.encode(buffer.copyOf(read)),
                                "final" to (nextSent == sizeBytes)
                            )
                        )
                    )
                    sent = nextSent
                    onProgress(sent)
                }
            }
            if (sent != sizeBytes) {
                throw PeerTransferException("source file size changed during upload")
            }
            onStage(TransferState.VERIFYING)
            val result = waitFor(setOf(MessageTypes.FILE_ACK))
            val resultTransfer = payloadString(result.payload, "transfer_id")
            if (resultTransfer.isNotBlank() && resultTransfer != transferId) {
                throw PeerTransferException("upload acknowledgement has wrong transfer id")
            }
            if (payloadString(result.payload, "status") != "ok") {
                throw PeerTransferException("desktop did not acknowledge the file")
            }
            val resultHash = payloadString(result.payload, "hash").ifBlank { sha256 }
            if (!resultHash.equals(sha256, ignoreCase = true)) {
                throw PeerTransferException("desktop hash does not match the source hash")
            }
            return resultHash.lowercase()
        } catch (exc: TransferCancelledException) {
            try {
                cancelUpload(pairId, transferId)
            } catch (_: Exception) {
            }
            throw exc
        } catch (exc: PeerTransferException) {
            throw exc
        } catch (exc: IOException) {
            invalidate()
            throw PeerTransferException("connection lost during upload", exc)
        } catch (exc: Exception) {
            invalidate()
            throw PeerTransferException(exc.message ?: "connection lost during upload", exc)
        }
    }

    fun downloadStream(
        pairId: String,
        relPath: String,
        expectedSha256: String,
        expectedSizeBytes: Long,
        transferId: String,
        offset: Long,
        output: OutputStream,
        onProgress: (Long) -> Unit = {},
        onStage: (TransferState) -> Unit = {},
        isCancelled: () -> Boolean = { false }
    ): String {
        requireConnected()
        if (!TransferSanitizer.isValidTransferId(transferId)) {
            throw PeerTransferException("invalid transfer id")
        }
        if (expectedSha256.isNotBlank() && !TransferSanitizer.isValidSha256(expectedSha256)) {
            throw PeerTransferException("invalid expected hash")
        }
        if (expectedSizeBytes < 0L || expectedSizeBytes > ProtocolConstants.MAX_TRANSFER_BYTES) {
            throw PeerTransferException("file size is outside the supported range")
        }
        if (offset < 0L || offset > expectedSizeBytes) {
            throw PeerTransferException("invalid resume offset")
        }
        if (!TransferSanitizer.isSafeRelativePath(relPath)) {
            throw PeerTransferException("invalid desktop file path")
        }
        try {
            onStage(TransferState.CONNECTING)
            if (isCancelled()) throw TransferCancelledException()
            sendEncrypted(
                Message.make(
                    type = MessageTypes.FILE_REQUEST,
                    deviceId = localDevice.deviceId,
                    pairId = pairId,
                    payload = mapOf(
                        "rel_path" to relPath,
                        "expected_hash" to expectedSha256,
                        "offset" to offset,
                        "transfer_id" to transferId,
                        "pair_name" to ""
                    )
                )
            )
            onStage(TransferState.TRANSFERRING)
            onProgress(offset)
            var received = offset
            var digest: String? = null
            while (true) {
                if (isCancelled()) {
                    invalidate()
                    throw TransferCancelledException()
                }
                val frame = receiveEncrypted()
                if (isCancelled()) {
                    invalidate()
                    throw TransferCancelledException()
                }
                when (frame.type) {
                    MessageTypes.PING -> {
                        sendEncrypted(
                            Message.make(
                                type = MessageTypes.PONG,
                                deviceId = localDevice.deviceId,
                                pairId = frame.pairId,
                                payload = emptyMap()
                            )
                        )
                        continue
                    }
                    MessageTypes.SYNC_INVITE -> {
                        recordInvite(frame)
                        continue
                    }
                    MessageTypes.ERROR -> throw PeerTransferException(
                        payloadString(frame.payload, "detail").ifBlank { "remote error" }
                    )
                    MessageTypes.FILE_CHUNK -> {
                        val frameTransfer = payloadString(frame.payload, "transfer_id")
                        if (frameTransfer.isNotBlank() && frameTransfer != transferId) {
                            invalidate()
                            throw PeerTransferException("download chunk has wrong transfer id")
                        }
                        val chunkOffset = payloadLong(frame.payload, "offset")
                        if (chunkOffset != received) {
                            invalidate()
                            throw PeerTransferException("out-of-order file chunk")
                        }
                        val data = Base64Url.decode(payloadString(frame.payload, "data"))
                        if (data.size > ProtocolConstants.NETWORK_CHUNK_SIZE) {
                            invalidate()
                            throw PeerTransferException("download chunk exceeds negotiated chunk size")
                        }
                        if (received + data.size.toLong() > expectedSizeBytes && expectedSizeBytes > 0L) {
                            invalidate()
                            throw PeerTransferException("download exceeds declared file size")
                        }
                        try {
                            output.write(data)
                        } catch (exc: IOException) {
                            throw PeerTransferException(
                                "could not write downloaded data; storage may be full or permission was lost",
                                exc
                            )
                        }
                        received += data.size.toLong()
                        onProgress(received)
                        if (payloadBoolean(frame.payload, "final")) {
                            digest = payloadString(frame.payload, "hash")
                            break
                        }
                    }
                    else -> {
                        invalidate()
                        throw PeerTransferException("unexpected transfer frame: ${frame.type}")
                    }
                }
            }
            onStage(TransferState.VERIFYING)
            output.flush()
            if (received != expectedSizeBytes) {
                throw PeerTransferException("download size does not match the desktop metadata")
            }
            val finalDigest = digest.orEmpty()
            if (!TransferSanitizer.isValidSha256(finalDigest)) {
                throw PeerTransferException("desktop did not provide a valid SHA-256")
            }
            if (expectedSha256.isNotBlank() && !finalDigest.equals(expectedSha256, ignoreCase = true)) {
                throw PeerTransferException("download hash does not match desktop metadata")
            }
            return finalDigest.lowercase()
        } catch (exc: TransferCancelledException) {
            throw exc
        } catch (exc: PeerTransferException) {
            throw exc
        } catch (exc: IOException) {
            invalidate()
            throw PeerTransferException("connection lost during download", exc)
        } catch (exc: Exception) {
            invalidate()
            throw PeerTransferException(exc.message ?: "connection lost during download", exc)
        }
    }

    // ------------------------------------------------------------ sync control
    fun sendManifestPage(pairId: String, payload: Map<String, Any?>): ManifestAck {
        val response = request(
            Message.make(MessageTypes.SYNC_MANIFEST, localDevice.deviceId, pairId, payload),
            setOf(MessageTypes.SYNC_MANIFEST_ACK)
        )
        return ManifestAck.fromMap(response.payload)
    }

    fun readPlanPage(): SyncPlanPage = SyncPlanPage.fromMap(
        waitFor(setOf(MessageTypes.SYNC_PLAN)).payload
    )

    fun applySyncPlan(
        pairId: String,
        planId: String,
        decisions: List<Map<String, Any?>>
    ): SyncResult = SyncResult.fromMap(
        request(
            Message.make(
                MessageTypes.SYNC_APPLY,
                localDevice.deviceId,
                pairId,
                mapOf("plan_id" to planId, "decisions" to decisions)
            ),
            setOf(MessageTypes.SYNC_RESULT)
        ).payload
    )

    fun ackSyncItem(
        pairId: String,
        planId: String,
        relPath: String,
        status: String,
        sha256: String? = null,
        detail: String? = null
    ): SyncResult {
        val payload = linkedMapOf<String, Any?>(
            "plan_id" to planId,
            "rel_path" to relPath,
            "status" to status
        )
        if (sha256 != null) payload["sha256"] = sha256
        if (detail != null) payload["detail"] = detail
        return SyncResult.fromMap(
            request(
                Message.make(MessageTypes.SYNC_ITEM_ACK, localDevice.deviceId, pairId, payload),
                setOf(MessageTypes.SYNC_RESULT)
            ).payload
        )
    }

    fun cancelSyncPlan(pairId: String, planId: String): SyncResult = SyncResult.fromMap(
        request(
            Message.make(
                MessageTypes.SYNC_CANCEL,
                localDevice.deviceId,
                pairId,
                mapOf("plan_id" to planId)
            ),
            setOf(MessageTypes.SYNC_RESULT)
        ).payload
    )
}
