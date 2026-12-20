package com.synclink.android.folders

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FolderModelsTest {

    @Test
    fun unknownStoragePermissionIsTreatedAsRevoked() {
        assertEquals(FolderPermission.REVOKED, FolderPermission.fromStorage(null))
        assertEquals(FolderPermission.REVOKED, FolderPermission.fromStorage(""))
        assertEquals(FolderPermission.REVOKED, FolderPermission.fromStorage("BROKEN"))
        assertEquals(FolderPermission.GRANTED, FolderPermission.fromStorage("GRANTED"))
        assertEquals(FolderPermission.UNAVAILABLE, FolderPermission.fromStorage("UNAVAILABLE"))
    }

    @Test
    fun onlyGrantedFoldersCanBeBrowsed() {
        val granted = FolderRecord("1", "One", "content://one", 1L, FolderPermission.GRANTED)
        val revoked = granted.copy(permission = FolderPermission.REVOKED)
        val unavailable = granted.copy(permission = FolderPermission.UNAVAILABLE)

        assertTrue(granted.canBrowse)
        assertFalse(revoked.canBrowse)
        assertFalse(unavailable.canBrowse)
    }

    @Test
    fun formatsFileSizes() {
        assertEquals("Size unknown", formatFileSize(null))
        assertEquals("Size unknown", formatFileSize(-1L))
        assertEquals("0 B", formatFileSize(0L))
        assertEquals("1023 B", formatFileSize(1023L))
        assertEquals("1.0 KB", formatFileSize(1024L))
        assertEquals("1.5 KB", formatFileSize(1536L))
        assertEquals("10 KB", formatFileSize(10L * 1024))
        assertEquals("1.0 MB", formatFileSize(1024L * 1024))
        assertEquals("1.0 GB", formatFileSize(1024L * 1024 * 1024))
    }

    @Test
    fun usesTypeLabelsAndFallbackNames() {
        val folder = FolderEntry("content://folder", null, true, null, null)
        val file = FolderEntry("content://file", " a.txt ", false, 2048L, 0L)
        val unnamedFile = FolderEntry("content://unnamed", "", false, null, null)

        assertEquals("(Unnamed)", folder.safeName)
        assertEquals("Folder", folder.typeLabel)
        assertEquals("Folder", folder.sizeLabel)
        assertEquals("a.txt", file.safeName)
        assertEquals("2.0 KB", file.sizeLabel)
        assertEquals("(Unnamed)", unnamedFile.safeName)
        assertEquals("Size unknown", unnamedFile.sizeLabel)
    }

    @Test
    fun sortsDirectoriesFirstThenNamesCaseInsensitively() {
        val entries = listOf(
            FolderEntry("1", "b.txt", false, 1, 0),
            FolderEntry("2", "zeta", true, null, 0),
            FolderEntry("3", "Alpha", true, null, 0),
            FolderEntry("4", null, false, 1, 0)
        )

        assertEquals(
            listOf("Alpha", "zeta", "(Unnamed)", "b.txt"),
            entries.sortedForDisplay().map { it.safeName }
        )
    }

    @Test
    fun fileEntryKeepsNullableMetadata() {
        val entry = FolderEntry("content://file", "a.txt", false, null, null)

        assertFalse(entry.isDirectory)
        assertNull(entry.sizeBytes)
        assertNull(entry.modifiedAt)
        assertEquals("a.txt", entry.safeName)
    }
}
