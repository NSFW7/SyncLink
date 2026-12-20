package com.synclink.android.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncModelsTest {

    @Test
    fun parsesPlanPageAndSummary() {
        val payload = mapOf(
            "plan_id" to "plan-1",
            "page" to 0,
            "pages" to 1,
            "final" to true,
            "summary" to mapOf(
                "upload" to 2,
                "delete_android" to 1,
                "blocked" to true,
                "blocked_reason" to "mass deletion"
            ),
            "items" to listOf(
                mapOf(
                    "rel_path" to "a.txt",
                    "action" to "upload",
                    "reason" to "new_on_android",
                    "requires_confirmation" to false,
                    "ancestor_hash" to null,
                    "next_version" to 1,
                    "detail" to "",
                    "status" to "pending",
                    "desktop" to mapOf("exists" to false),
                    "android" to mapOf(
                        "exists" to true,
                        "sha256" to "a".repeat(64),
                        "size" to 3,
                        "mtime_ns" to 1,
                        "version" to 0
                    )
                )
            )
        )
        val page = SyncPlanPage.fromMap(payload)
        assertEquals("plan-1", page.planId)
        assertTrue(page.final)
        assertEquals(2, page.summary.upload)
        assertEquals(1, page.summary.deleteAndroid)
        assertTrue(page.summary.blocked)
        assertEquals(1, page.items.size)
        assertTrue(page.items[0].isTransfer)
        assertTrue(page.items[0].android.exists)
        assertFalse(page.items[0].needsResolution)
    }

    @Test
    fun rejectsPlanWithoutId() {
        assertThrows(IllegalArgumentException::class.java) {
            SyncPlanPage.fromMap(mapOf("page" to 0))
        }
    }

    @Test
    fun parsesManifestAckAndResult() {
        val ack = ManifestAck.fromMap(
            mapOf(
                "manifest_id" to "m",
                "page" to 1,
                "pages" to 2,
                "received" to 5,
                "final" to false
            )
        )
        assertEquals(5, ack.received)
        assertFalse(ack.final)

        val result = SyncResult.fromMap(
            mapOf(
                "plan_id" to "p",
                "status" to "applying",
                "remaining" to 1,
                "approved_items" to emptyList<Any>()
            )
        )
        assertEquals(1, result.remaining)
        assertEquals(0, result.approvedItems.size)
    }
}
