package com.synclink.android.sync

import com.synclink.android.folders.FolderChildrenSource

/** Hashes one SAF document; abstracted so the scanner runs on the JVM with fakes. */
fun interface SyncFileHasher {
    fun hash(uri: String): String
}

data class ScannedFile(
    val relPath: String,
    val uri: String,
    val sizeBytes: Long,
    val mtimeMs: Long,
    val sha256: String
)

data class ScanResult(
    val files: List<ScannedFile>,
    val deleted: List<String>,
    val skipped: List<String>
)

class SyncScanException(message: String) : Exception(message)

/**
 * Walks one SAF tree and produces a manifest-ready file list.
 *
 * Files whose size and modification time still match the stored index reuse
 * their previous SHA-256 instead of being re-read.  Deletions are only derived
 * when the whole tree was walked; unreadable folders abort the scan instead of
 * being mistaken for deletions.
 */
class AndroidFolderScanner(
    private val source: FolderChildrenSource,
    private val hasher: SyncFileHasher,
    private val index: Map<String, SyncIndexEntry> = emptyMap()
) {
    fun scan(rootUri: String): ScanResult {
        val files = mutableListOf<ScannedFile>()
        val skipped = mutableListOf<String>()
        val seen = mutableSetOf<String>()
        val pending = ArrayDeque<Pair<String, String>>()
        pending.addLast(rootUri to "")
        var folders = 0

        while (pending.isNotEmpty()) {
            val (uri, directory) = pending.removeLast()
            folders += 1
            if (folders > SyncPathRules.MAX_FOLDERS) {
                throw SyncScanException("The folder has too many subfolders to scan safely.")
            }
            for (entry in source.list(uri)) {
                val name = entry.name
                    ?: throw SyncScanException("A folder item could not be identified. Rescan after fixing folder access.")
                if (SyncPathRules.isInternalName(name)) continue
                val relPath = SyncPathRules.childPath(directory, name)
                if (!SyncPathRules.isPortableRelativePath(relPath)) {
                    skipped += relPath
                    seen += relPath
                    continue
                }
                if (entry.isDirectory) {
                    if (relPath.split('/').size > SyncPathRules.MAX_DEPTH) {
                        skipped += relPath
                        continue
                    }
                    pending.addLast(entry.uri to relPath)
                    continue
                }
                val size = entry.sizeBytes
                if (size == null || size < 0L) {
                    skipped += relPath
                    seen += relPath
                    continue
                }
                if (files.size >= SyncPathRules.MAX_FILES) {
                    throw SyncScanException("The folder has too many files to scan safely.")
                }
                val mtime = entry.modifiedAt ?: 0L
                val previous = index[relPath]
                val sha256 = if (SyncIndexDiff.canReuse(previous, size, mtime)) {
                    previous!!.sha256
                } else {
                    hasher.hash(entry.uri)
                }
                files += ScannedFile(relPath, entry.uri, size, mtime, sha256)
                seen += relPath
            }
        }
        return ScanResult(
            files = files.sortedBy { it.relPath },
            deleted = SyncIndexDiff.deletedPaths(index, seen),
            skipped = skipped.sorted()
        )
    }
}
