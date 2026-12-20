package com.synclink.android.net

data class DesktopPair(
    val id: String,
    val name: String
)

data class DesktopFile(
    val relPath: String,
    val sizeBytes: Long,
    val sha256: String,
    val modifiedAtNs: Long = 0L
) {
    val fileName: String get() = relPath.substringAfterLast('/').ifBlank { relPath }
}

/** Unsolicited hint that a bound desktop folder changed. */
data class SyncInvite(
    val pairId: String,
    val folderId: String
)
