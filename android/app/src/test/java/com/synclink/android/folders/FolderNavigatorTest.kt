package com.synclink.android.folders

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
import org.junit.Test

class FolderNavigatorTest {

    private class FakeSource(
        val children: MutableMap<String, List<FolderEntry>> = mutableMapOf()
    ) : FolderChildrenSource {
        val requested = mutableListOf<String>()
        var failure: Exception? = null

        override fun list(directoryUri: String): List<FolderEntry> {
            requested += directoryUri
            failure?.let { throw it }
            return children[directoryUri].orEmpty()
        }
    }

    private fun directory(uri: String, name: String?) =
        FolderEntry(uri, name, isDirectory = true, sizeBytes = null, modifiedAt = null)

    private fun file(uri: String, name: String?, size: Long = 10L) =
        FolderEntry(uri, name, isDirectory = false, sizeBytes = size, modifiedAt = 0L)

    @Test
    fun startsAtRootWithFolderName() {
        val source = FakeSource()
        val navigator = FolderNavigator(source, "content://tree/root", "Demo")

        assertEquals("content://tree/root", navigator.currentUri)
        assertFalse(navigator.canGoUp)
        assertEquals("Demo", navigator.breadcrumb)
        assertTrue(navigator.list().isEmpty())
        assertEquals(listOf("content://tree/root"), source.requested)
    }

    @Test
    fun openDirectoryPushesParentAndBuildsBreadcrumb() {
        val source = FakeSource(
            mutableMapOf(
                "content://tree/root" to listOf(directory("content://tree/root/sub", "Sub"))
            )
        )
        val navigator = FolderNavigator(source, "content://tree/root", "Demo")

        assertTrue(navigator.open(directory("content://tree/root/sub", "Sub")))

        assertEquals("content://tree/root/sub", navigator.currentUri)
        assertTrue(navigator.canGoUp)
        assertEquals("Demo / Sub", navigator.breadcrumb)
        navigator.list()
        assertEquals(
            listOf("content://tree/root/sub"),
            source.requested
        )
    }

    @Test
    fun goUpReturnsToPreviousFolderAndStopsAtRoot() {
        val navigator = FolderNavigator(FakeSource(), "content://tree/root", "Demo")
        navigator.open(directory("content://tree/root/sub", "Sub"))

        assertTrue(navigator.goUp())
        assertFalse(navigator.canGoUp)
        assertEquals("Demo", navigator.breadcrumb)
        assertEquals("content://tree/root", navigator.currentUri)
        assertFalse(navigator.goUp())
    }

    @Test
    fun openFileDoesNotNavigate() {
        val navigator = FolderNavigator(FakeSource(), "content://tree/root", "Demo")

        assertFalse(navigator.open(file("content://tree/root/a.txt", "a.txt")))

        assertEquals("content://tree/root", navigator.currentUri)
        assertFalse(navigator.canGoUp)
    }

    @Test
    fun listsDirectoriesFirstThenNameIgnoringCase() {
        val root = "content://tree/root"
        val source = FakeSource(
            mutableMapOf(
                root to listOf(
                    file("content://tree/root/b.txt", "b.txt"),
                    directory("content://tree/root/zeta", "zeta"),
                    directory("content://tree/root/alpha", "Alpha"),
                    file("content://tree/root/A.txt", "A.txt")
                )
            )
        )
        val navigator = FolderNavigator(source, root, "Demo")

        assertEquals(
            listOf("Alpha", "zeta", "A.txt", "b.txt"),
            navigator.list().map { it.name }
        )
    }

    @Test
    fun usesFallbackNameForMissingFolderNames() {
        val root = "content://tree/root"
        val source = FakeSource(
            mutableMapOf(
                root to listOf(
                    directory("content://tree/root/unnamed", null),
                    directory("content://tree/root/blank", "   ")
                )
            )
        )
        val navigator = FolderNavigator(source, root, "Demo")

        assertEquals(listOf("(Unnamed)", "(Unnamed)"), navigator.list().map { it.safeName })
        navigator.open(navigator.list().first())
        assertTrue(navigator.breadcrumb.endsWith("(Unnamed)"))
    }

    @Test
    fun propagatesFolderAccessFailures() {
        val source = FakeSource().apply {
            failure = FolderAccessException("gone")
        }
        val navigator = FolderNavigator(source, "content://tree/root", "Demo")

        assertThrows(FolderAccessException::class.java) { navigator.list() }
    }
}
