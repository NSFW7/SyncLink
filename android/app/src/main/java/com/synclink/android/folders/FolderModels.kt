package com.synclink.android.folders

import java.util.Locale

enum class FolderPermission {
    GRANTED,
    REVOKED,
    UNAVAILABLE;

    companion object {
        fun fromStorage(value: String?): FolderPermission =
            entries.firstOrNull { it.name == value } ?: REVOKED
    }
}

data class FolderRecord(
    val id: String,
    val displayName: String,
    val treeUri: String,
    val registeredAt: Long,
    val permission: FolderPermission = FolderPermission.GRANTED
) {
    val canBrowse: Boolean get() = permission == FolderPermission.GRANTED
}

data class FolderEntry(
    val uri: String,
    val name: String?,
    val isDirectory: Boolean,
    val sizeBytes: Long?,
    val modifiedAt: Long?
) {
    val safeName: String
        get() = name?.trim()?.takeIf { it.isNotEmpty() } ?: "(Unnamed)"

    val typeLabel: String get() = if (isDirectory) "Folder" else "File"

    val sizeLabel: String get() = if (isDirectory) typeLabel else formatFileSize(sizeBytes)
}

fun formatFileSize(sizeBytes: Long?): String {
    if (sizeBytes == null || sizeBytes < 0) return "Size unknown"
    if (sizeBytes < 1024) return "$sizeBytes B"
    val units = arrayOf("KB", "MB", "GB", "TB")
    var value = sizeBytes.toDouble() / 1024.0
    var unitIndex = 0
    while (value >= 1024.0 && unitIndex < units.lastIndex) {
        value /= 1024.0
        unitIndex += 1
    }
    return if (value >= 10.0) {
        String.format(Locale.US, "%.0f %s", value, units[unitIndex])
    } else {
        String.format(Locale.US, "%.1f %s", value, units[unitIndex])
    }
}

fun List<FolderEntry>.sortedForDisplay(): List<FolderEntry> =
    sortedWith(
        compareByDescending<FolderEntry> { it.isDirectory }
            .thenBy { it.safeName.lowercase(Locale.ROOT) }
    )
