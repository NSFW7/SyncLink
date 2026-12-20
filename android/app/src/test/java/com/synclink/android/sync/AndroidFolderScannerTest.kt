package com.synclink.android.sync

import com.synclink.android.folders.FolderChildrenSource
import com.synclink.android.folders.FolderEntry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidFolderScannerTest {

    private class FakeSource(
        private val tree: Map<String, List<FolderEntry>>
    ) : FolderChildrenSource {
        override fun list(directoryUri: String): List<FolderEntry> =
            tree[directoryUri] ?: throw IllegalStateException("unknown folder")
    }

    private fun entry(
        uri: String,
        name: String,
        directory: Boolean = false,
        size: Long? = null,
        mtime: Long? = null
    ) = FolderEntry(uri, name, directory, size, mtime)

    @Test
    fun scansNestedFoldersAndSkipsInternals() {
        val source = FakeSource(
            mapOf(
                "root" to listOf(
                    entry("root/a.txt", "a.txt", size = 3, mtime = 10),
                    entry("root/sub", "sub", directory = true),
                    entry("root/.synclink", ".synclink", directory = true)
                ),
                "root/sub" to listOf(entry("root/sub/b.txt", "b.txt", size = 4, mtime = 11))
            )
        )
        val hashed = mutableListOf<String>()
        val scanner = AndroidFolderScanner(
            source,
            SyncFileHasher { uri ->
                hashed += uri
                "a".repeat(64)
            }
        )

        val result = scanner.scan("root")

        assertEquals(listOf("a.txt", "sub/b.txt"), result.files.map { it.relPath })
        assertEquals(setOf("root/a.txt", "root/sub/b.txt"), hashed.toSet())
        assertTrue(result.deleted.isEmpty())
        assertTrue(result.skipped.isEmpty())
    }

    @Test
    fun reusesUnchangedHashesAndReportsDeletions() {
        val index = mapOf(
            "a.txt" to SyncIndexEntry("a.txt", 3, 10, "c".repeat(64)),
            "gone.txt" to SyncIndexEntry("gone.txt", 1, 5, "d".repeat(64))
        )
        val source = FakeSource(
            mapOf("root" to listOf(entry("root/a.txt", "a.txt", size = 3, mtime = 10)))
        )
        var hashes = 0
        val scanner = AndroidFolderScanner(
            source,
            SyncFileHasher {
                hashes += 1
                "e".repeat(64)
            },
            index
        )

        val result = scanner.scan("root")

        assertEquals("unchanged files must not be rehashed", 0, hashes)
        assertEquals("c".repeat(64), result.files.single().sha256)
        assertEquals(listOf("gone.txt"), result.deleted)
    }

    @Test
    fun skipsNonPortableNames() {
        val source = FakeSource(
            mapOf("root" to listOf(entry("root/CON.txt", "CON.txt", size = 1, mtime = 1)))
        )
        val scanner = AndroidFolderScanner(source, SyncFileHasher { "a".repeat(64) })

        val result = scanner.scan("root")

        assertTrue(result.files.isEmpty())
        assertEquals(listOf("CON.txt"), result.skipped)
    }
}
