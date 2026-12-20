package com.synclink.android.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncPathRulesTest {

    @Test
    fun internalNamesAreSkipped() {
        assertTrue(SyncPathRules.isInternalName(".synclink"))
        assertTrue(SyncPathRules.isInternalName(".synclink-tmp-123"))
        assertTrue(SyncPathRules.isInternalName(".synclink-part-abc.bin"))
        assertFalse(SyncPathRules.isInternalName("photo.jpg"))
        assertTrue(SyncPathRules.isInternalName(null))
    }

    @Test
    fun childPathsUsePosixSeparators() {
        assertEquals("a.txt", SyncPathRules.childPath("", "a.txt"))
        assertEquals("docs/a.txt", SyncPathRules.childPath("docs", "a.txt"))
    }

    @Test
    fun portablePathRejectsWindowsProblemNames() {
        assertTrue(SyncPathRules.isPortableRelativePath("docs/report.pdf"))
        assertFalse(SyncPathRules.isPortableRelativePath("CON.txt"))
        assertFalse(SyncPathRules.isPortableRelativePath("docs/a:b.txt"))
        assertFalse(SyncPathRules.isPortableRelativePath("docs/trailing."))
        assertFalse(SyncPathRules.isPortableRelativePath("../escape.txt"))
        assertFalse(SyncPathRules.isPortableRelativePath(".synclink/state"))
    }

    @Test
    fun collisionKeyIgnoresCaseAndNormalization() {
        assertEquals(
            SyncPathRules.collisionKey("Report.TXT"),
            SyncPathRules.collisionKey("report.txt")
        )
        assertTrue(SyncPathRules.hasCollision("Report.txt", listOf("Report.txt", "report.txt")))
        assertFalse(SyncPathRules.hasCollision("Report.txt", listOf("Report.txt", "other.txt")))
    }
}
