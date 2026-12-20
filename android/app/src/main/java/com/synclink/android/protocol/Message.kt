package com.synclink.android.protocol

import java.time.Instant

data class Message(
    val type: String,
    val sender: String,
    val deviceId: String,
    val pairId: String,
    val payload: Map<String, Any?>,
    val protocolVersion: Int,
    val createdAt: String,
    val messageId: String
) {
    fun toMap(): Map<String, Any?> = linkedMapOf(
        "type" to type,
        "sender" to sender,
        "device_id" to deviceId,
        "pair_id" to pairId,
        "payload" to payload,
        "protocol_version" to protocolVersion,
        "created_at" to createdAt,
        "message_id" to messageId
    )

    companion object {
        fun fromMap(m: Map<String, Any?>): Message {
            val version = ((m["protocol_version"] as? Number)?.toInt()) ?: 0
            if (version != ProtocolConstants.PROTOCOL_VERSION) {
                throw IllegalArgumentException("unsupported protocol version: $version")
            }
            val type = (m["type"] as? String)?.takeIf { it.isNotEmpty() }
                ?: throw IllegalArgumentException("missing required field: type")
            val sender = (m["sender"] as? String)?.takeIf { it.isNotEmpty() }
                ?: throw IllegalArgumentException("missing required field: sender")
            val deviceId = (m["device_id"] as? String)?.takeIf { it.isNotEmpty() }
                ?: throw IllegalArgumentException("missing required field: device_id")
            val pairId = (m["pair_id"] as? String)?.takeIf { it.isNotEmpty() }
                ?: throw IllegalArgumentException("missing required field: pair_id")
            @Suppress("UNCHECKED_CAST")
            val payload = (m["payload"] as? Map<String, Any?>) ?: emptyMap<String, Any?>()
            val createdAt = (m["created_at"] as? String) ?: Instant.now().toString()
            val messageId = (m["message_id"] as? String).orEmpty().ifEmpty {
                "$deviceId-$createdAt"
            }
            return Message(
                type = type,
                sender = sender,
                deviceId = deviceId,
                pairId = pairId,
                payload = payload,
                protocolVersion = version,
                createdAt = createdAt,
                messageId = messageId
            )
        }

        fun make(
            type: String,
            deviceId: String,
            pairId: String,
            payload: Map<String, Any?> = emptyMap(),
            sender: String? = null
        ): Message {
            val now = Instant.now().toString()
            val s = sender ?: deviceId
            return Message(
                type = type,
                sender = s,
                deviceId = deviceId,
                pairId = pairId,
                payload = payload,
                protocolVersion = ProtocolConstants.PROTOCOL_VERSION,
                createdAt = now,
                messageId = "$deviceId-$now"
            )
        }
    }
}
