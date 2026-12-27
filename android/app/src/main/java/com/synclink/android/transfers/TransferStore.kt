package com.synclink.android.transfers

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser

interface TransferStore {
    fun load(): List<TransferRecord>
    fun save(records: List<TransferRecord>)
}

object TransferRecordJson {
    fun encode(records: List<TransferRecord>): String {
        val array = JsonArray()
        records.forEach { record ->
            val item = JsonObject()
            item.addProperty("id", record.id)
            item.addProperty("direction", record.direction.name)
            item.addProperty("fileName", record.fileName)
            item.addProperty("pairId", record.pairId)
            item.addProperty("pairName", record.pairName)
            item.addProperty("relPath", record.relPath)
            item.addProperty("sizeBytes", record.sizeBytes)
            item.addProperty("transferredBytes", record.transferredBytes)
            item.addProperty("expectedSha256", record.expectedSha256)
            item.addProperty("sourceUri", record.sourceUri)
            item.addProperty("destinationFolderUri", record.destinationFolderUri)
            item.addProperty("destinationTreeUri", record.destinationTreeUri)
            item.addProperty("destinationFolderName", record.destinationFolderName)
            item.addProperty("tempUri", record.tempUri)
            item.addProperty("replaceConfirmed", record.replaceConfirmed)
            item.addProperty("state", record.state.name)
            item.addProperty("errorMessage", record.errorMessage)
            item.addProperty("createdAt", record.createdAt)
            item.addProperty("updatedAt", record.updatedAt)
            array.add(item)
        }
        return array.toString()
    }

    fun decode(raw: String?): List<TransferRecord> {
        if (raw.isNullOrBlank()) return emptyList()
        return try {
            val array = JsonParser.parseString(raw).asJsonArray
            array.mapNotNull { element ->
                try {
                    val item = element.asJsonObject
                    val id = item.stringOrNull("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                    val directionName = item.stringOrNull("direction")
                    val direction = TransferDirection.entries.firstOrNull { it.name == directionName }
                        ?: return@mapNotNull null
                    TransferRecord(
                        id = id,
                        direction = direction,
                        fileName = item.stringOrNull("fileName") ?: "file",
                        pairId = item.stringOrNull("pairId").orEmpty(),
                        pairName = item.stringOrNull("pairName").orEmpty(),
                        relPath = item.stringOrNull("relPath") ?: item.stringOrNull("fileName").orEmpty(),
                        sizeBytes = item.longOrZero("sizeBytes"),
                        transferredBytes = item.longOrZero("transferredBytes"),
                        expectedSha256 = item.stringOrNull("expectedSha256").orEmpty(),
                        sourceUri = item.stringOrNull("sourceUri"),
                        destinationFolderUri = item.stringOrNull("destinationFolderUri"),
                        destinationTreeUri = item.stringOrNull("destinationTreeUri"),
                        destinationFolderName = item.stringOrNull("destinationFolderName").orEmpty(),
                        tempUri = item.stringOrNull("tempUri"),
                        replaceConfirmed = item.boolOrFalse("replaceConfirmed"),
                        state = TransferState.fromStorage(item.stringOrNull("state")),
                        errorMessage = item.stringOrNull("errorMessage"),
                        createdAt = item.longOrZero("createdAt"),
                        updatedAt = item.longOrZero("updatedAt")
                    )
                } catch (_: Exception) {
                    null
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun JsonObject.stringOrNull(name: String): String? {
        val element = get(name) ?: return null
        return if (element.isJsonNull) null else runCatching { element.asString }.getOrNull()
    }

    private fun JsonObject.longOrZero(name: String): Long {
        val element = get(name) ?: return 0L
        return if (element.isJsonNull) 0L else runCatching { element.asLong }.getOrDefault(0L)
    }

    private fun JsonObject.boolOrFalse(name: String): Boolean {
        val element = get(name) ?: return false
        return !element.isJsonNull && runCatching { element.asBoolean }.getOrDefault(false)
    }
}
