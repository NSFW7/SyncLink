package com.synclink.android.sync

/** Last scanned state of one file on the phone, used to avoid re-hashing. */
data class SyncIndexEntry(
    val relPath: String,
    val sizeBytes: Long,
    val mtimeMs: Long,
    val sha256: String
)

/** Pure index helpers, kept separate from the SQLite store so they run on the JVM. */
object SyncIndexDiff {
    /** Reuse a stored hash only when the cheap size+mtime signature is unchanged. */
    fun canReuse(previous: SyncIndexEntry?, sizeBytes: Long, mtimeMs: Long): Boolean =
        previous != null &&
            mtimeMs > 0L &&
            previous.sizeBytes == sizeBytes &&
            previous.mtimeMs == mtimeMs

    /** Paths that vanished since the previous scan. */
    fun deletedPaths(
        previous: Map<String, SyncIndexEntry>,
        currentPaths: Set<String>
    ): List<String> = previous.keys.filterNot { it in currentPaths }.sorted()
}
