package com.synclink.android.folders

import java.util.UUID

sealed class FolderRegistration {
    data class Added(val folder: FolderRecord) : FolderRegistration()
    data class Duplicate(val folder: FolderRecord) : FolderRegistration()
    data class Rejected(val reason: String) : FolderRegistration()
}

class FolderRegistry(
    private val store: FolderStore,
    private val permissions: FolderPermissionChecker
) {
    @Synchronized
    fun load(): List<FolderRecord> {
        val stored = store.load()
        val seenUris = mutableSetOf<String>()
        val unique = stored.filter { record ->
            record.treeUri.isNotBlank() && seenUris.add(record.treeUri)
        }
        val refreshed = unique.map { record ->
            record.copy(permission = permissions.status(record.treeUri))
        }
        if (refreshed != stored) {
            store.save(refreshed)
        }
        return refreshed.sortedWith(
            compareBy<FolderRecord> { it.registeredAt }
                .thenBy { it.displayName.lowercase() }
        )
    }

    @Synchronized
    fun register(
        displayName: String,
        treeUri: String,
        now: Long = System.currentTimeMillis(),
        id: String = UUID.randomUUID().toString()
    ): FolderRegistration {
        val normalizedUri = treeUri.trim()
        if (normalizedUri.isEmpty()) {
            return FolderRegistration.Rejected("Folder selection returned no location.")
        }
        val current = load()
        val existing = current.firstOrNull { it.treeUri == normalizedUri }
        if (existing != null) {
            val refreshed = existing.copy(permission = permissions.status(normalizedUri))
            if (refreshed != existing) {
                store.save(current.map { if (it.id == existing.id) refreshed else it })
            }
            return FolderRegistration.Duplicate(refreshed)
        }
        val permission = permissions.status(normalizedUri)
        if (permission == FolderPermission.REVOKED) {
            return FolderRegistration.Rejected("Folder access was not granted.")
        }
        val name = displayName.trim().ifEmpty { "Folder" }
        val record = FolderRecord(
            id = id,
            displayName = name,
            treeUri = normalizedUri,
            registeredAt = now,
            permission = permission
        )
        store.save(current + record)
        return FolderRegistration.Added(record)
    }

    @Synchronized
    fun remove(id: String): FolderRecord? {
        val current = store.load()
        val record = current.firstOrNull { it.id == id } ?: return null
        store.save(current.filterNot { it.id == id })
        permissions.release(record.treeUri)
        return record
    }
}
