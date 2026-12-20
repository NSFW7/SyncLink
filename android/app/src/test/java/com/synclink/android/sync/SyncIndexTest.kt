package com.synclink.android.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncIndexTest {

    private val entry = SyncIndexEntry("a.txt", 3, 100, "a".repeat(64))

    @Test
    fun reusesHashOnlyForMatchingSignature() {
        assertTrue(SyncIndexDiff.canReuse(entry, 3, 100))
        assertFalse(SyncIndexDiff.canReuse(entry, 4, 100))
        assertFalse(SyncIndexDiff.canReuse(entry, 3, 101))
        assertFalse("unknown mtime must rehash", SyncIndexDiff.canReuse(entry, 3, 0))
        assertFalse(SyncIndexDiff.canReuse(null, 3, 100))
    }

    @Test
    fun deletedPathsArePreviousMinusCurrent() {
        val previous = mapOf(
            "a" to entry,
            "b" to entry.copy(relPath = "b")
        )
        assertEquals(listOf("b"), SyncIndexDiff.deletedPaths(previous, setOf("a")))
    }
}
