package com.synclink.android.transfers

enum class TransferDirection {
    UPLOAD,
    DOWNLOAD
}

enum class TransferState {
    QUEUED,
    CONNECTING,
    TRANSFERRING,
    VERIFYING,
    COMPLETED,
    CANCELLED,
    FAILED,
    INTERRUPTED;

    val isActive: Boolean
        get() = this == QUEUED || this == CONNECTING || this == TRANSFERRING || this == VERIFYING

    companion object {
        fun fromStorage(value: String?): TransferState =
            entries.firstOrNull { it.name == value } ?: QUEUED
    }
}

data class TransferRecord(
    val id: String,
    val direction: TransferDirection,
    val fileName: String,
    val pairId: String,
    val pairName: String = "",
    val relPath: String = fileName,
    val sizeBytes: Long = 0L,
    val transferredBytes: Long = 0L,
    val expectedSha256: String = "",
    val sourceUri: String? = null,
    val destinationFolderUri: String? = null,
    val destinationTreeUri: String? = null,
    val destinationFolderName: String = "",
    val tempUri: String? = null,
    val replaceConfirmed: Boolean = false,
    val state: TransferState = TransferState.QUEUED,
    val errorMessage: String? = null,
    val createdAt: Long = System.currentTimeMillis(),
    val updatedAt: Long = createdAt
) {
    val progressPercent: Int
        get() = progressPercentFor(transferredBytes, sizeBytes, state)

    val canCancel: Boolean get() = state.isActive

    val canRetry: Boolean
        get() = state == TransferState.FAILED ||
            state == TransferState.INTERRUPTED ||
            state == TransferState.CANCELLED

    fun withProgress(transferred: Long, newState: TransferState = state): TransferRecord =
        copy(
            transferredBytes = transferred.coerceIn(0L, maxOf(sizeBytes, transferred)),
            state = newState,
            errorMessage = if (newState.isActive) null else errorMessage,
            updatedAt = System.currentTimeMillis()
        )

    fun withState(newState: TransferState, error: String? = null): TransferRecord =
        copy(
            state = newState,
            errorMessage = error?.takeIf { it.isNotBlank() } ?: errorMessage,
            updatedAt = System.currentTimeMillis()
        )
}

fun progressPercentFor(transferredBytes: Long, sizeBytes: Long, state: TransferState): Int {
    if (sizeBytes <= 0L) {
        return if (state == TransferState.COMPLETED) 100 else 0
    }
    val percent = transferredBytes * 100L / sizeBytes
    return percent.coerceIn(0L, 100L).toInt()
}

/** Speed calculation kept pure so the UI remains a thin renderer. */
fun transferSpeedBytesPerSecond(transferredBytes: Long, elapsedMs: Long): Long {
    if (transferredBytes <= 0L || elapsedMs <= 0L) return 0L
    return transferredBytes * 1000L / elapsedMs
}

object TransferSanitizer {
    private val transferIdPattern = Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
    private val sha256Pattern = Regex("[0-9a-fA-F]{64}")

    fun isValidTransferId(value: String?): Boolean =
        value != null && transferIdPattern.matches(value)

    fun isValidSha256(value: String?): Boolean =
        value != null && sha256Pattern.matches(value.trim())

    /**
     * Returns a single safe file name, or null when the remote/local name cannot
     * be used as one path component on either platform.
     */
    fun sanitizeFileName(raw: String?): String? {
        val name = raw?.trim() ?: return null
        if (name.isEmpty() || name == "." || name == "..") return null
        if (name.any { it == '/' || it == '\\' || it.code < 0x20 || it.code == 0x7f }) return null
        if (name.endsWith('.')) return null
        if (name.length > 255) return null
        if (name.contains("..")) {
            // A harmless name such as "archive..txt" is still one component, but
            // rejecting it keeps the rule simple and avoids traversal-looking input.
            return null
        }
        return name
    }

    /** Basename for a desktop relative path, rejecting traversal-shaped input. */
    fun destinationFileName(relPath: String?): String? {
        val path = relPath?.trim() ?: return null
        if (path.isEmpty() || path.contains('\\') || path.any { it.code < 0x20 }) return null
        val parts = path.split('/')
        if (parts.any { it.isEmpty() || it == "." || it == ".." }) return null
        if (parts.firstOrNull() == ".synclink") return null
        return sanitizeFileName(parts.last())
    }

    fun isSafeRelativePath(relPath: String?): Boolean {
        val path = relPath?.trim() ?: return false
        if (path.isEmpty() || path.contains('\\') || path.any { it.code < 0x20 || it.code == 0x7f }) return false
        if (path.startsWith('/')) return false
        val parts = path.split('/')
        if (parts.any { it.isEmpty() || it == "." || it == ".." }) return false
        if (parts.firstOrNull() == ".synclink") return false
        return parts.all { sanitizeFileName(it) != null }
    }

    fun tempFileName(transferId: String): String? =
        if (isValidTransferId(transferId)) ".synclink-part-$transferId.bin" else null
}
