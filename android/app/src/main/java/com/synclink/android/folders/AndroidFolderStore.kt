package com.synclink.android.folders

import android.content.Context
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser

class AndroidFolderStore(context: Context) : FolderStore {
    private val prefs = context.applicationContext
        .getSharedPreferences("synclink_folders", Context.MODE_PRIVATE)

    override fun load(): List<FolderRecord> {
        val raw = prefs.getString(KEY_FOLDERS, null) ?: return emptyList()
        return try {
            val array = JsonParser.parseString(raw).asJsonArray
            array.mapNotNull { element -> parseRecord(element) }
        } catch (_: Exception) {
            emptyList()
        }
    }

    override fun save(records: List<FolderRecord>) {
        val array = JsonArray()
        records.forEach { record ->
            val item = JsonObject()
            item.addProperty("id", record.id)
            item.addProperty("displayName", record.displayName)
            item.addProperty("treeUri", record.treeUri)
            item.addProperty("registeredAt", record.registeredAt)
            item.addProperty("permission", record.permission.name)
            array.add(item)
        }
        prefs.edit().putString(KEY_FOLDERS, array.toString()).apply()
    }

    private fun parseRecord(element: com.google.gson.JsonElement): FolderRecord? {
        return try {
            val item = element.asJsonObject
            val id = item.stringOrNull("id")?.takeIf { it.isNotBlank() } ?: return null
            val treeUri = item.stringOrNull("treeUri")?.takeIf { it.isNotBlank() } ?: return null
            FolderRecord(
                id = id,
                displayName = item.stringOrNull("displayName")?.takeIf { it.isNotBlank() }
                    ?: "Folder",
                treeUri = treeUri,
                registeredAt = item.get("registeredAt")?.takeIf { !it.isJsonNull }?.asLong
                    ?: 0L,
                permission = FolderPermission.fromStorage(item.stringOrNull("permission"))
            )
        } catch (_: Exception) {
            null
        }
    }

    private fun JsonObject.stringOrNull(name: String): String? {
        val element = get(name) ?: return null
        return if (element.isJsonNull) null else runCatching { element.asString }.getOrNull()
    }

    private companion object {
        const val KEY_FOLDERS = "registered_folders_v1"
    }
}
