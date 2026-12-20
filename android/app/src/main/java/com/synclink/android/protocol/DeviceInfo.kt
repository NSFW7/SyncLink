package com.synclink.android.protocol

data class DeviceInfo(
    val deviceId: String,
    val name: String,
    val port: Int,
    val protocolVersion: Int,
    val publicKey: String,
    val address: String,
    val lastSeen: String
) {
    fun toMap(): Map<String, Any?> = linkedMapOf(
        "device_id" to deviceId,
        "name" to name,
        "port" to port,
        "protocol_version" to protocolVersion,
        "public_key" to publicKey,
        "address" to address,
        "last_seen" to lastSeen
    )

    companion object {
        fun fromMap(m: Map<String, Any?>): DeviceInfo {
            return DeviceInfo(
                deviceId = (m["device_id"] as? String) ?: "",
                name = (m["name"] as? String) ?: "Unknown device",
                port = ((m["port"] as? Number)?.toInt()) ?: 0,
                protocolVersion = ((m["protocol_version"] as? Number)?.toInt()) ?: 0,
                publicKey = (m["public_key"] as? String) ?: "",
                address = (m["address"] as? String) ?: "",
                lastSeen = (m["last_seen"] as? String) ?: ""
            )
        }
    }
}
