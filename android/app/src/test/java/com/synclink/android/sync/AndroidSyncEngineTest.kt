package com.synclink.android.sync

import com.synclink.android.folders.FolderRecord
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AndroidSyncEngineTest {

    private val folder = FolderRecord(
        id = "folder-1",
        displayName = "Phone",
        treeUri = "content://tree",
        registeredAt = 0L
    )

    private fun item(
        action: String,
        relPath: String,
        needsResolution: Boolean = false
    ): SyncPlanItem = SyncPlanItem(
        relPath = relPath,
        action = action,
        reason = "test",
        requiresConfirmation = needsResolution,
        ancestorHash = null,
        nextVersion = 2,
        detail = "",
        status = SyncItemStatuses.PENDING,
        desktop = SyncSide(exists = true, sha256 = "d".repeat(64), size = 3),
        android = SyncSide(exists = true, sha256 = "a".repeat(64), size = 3)
    )

    private class FakeTransport(
        private val planPages: List<SyncPlanPage>,
        private val applyResult: SyncResult
    ) : SyncTransport {
        val manifests = mutableListOf<Map<String, Any?>>()
        val decisions = mutableListOf<List<Map<String, Any?>>>()
        val acks = mutableListOf<Triple<String, String, String?>>()
        private var nextPage = 0

        override fun sendManifestPage(pairId: String, payload: Map<String, Any?>): ManifestAck {
            manifests += payload
            return ManifestAck(
                manifestId = payload["manifest_id"] as String,
                page = payload["page"] as Int,
                pages = payload["pages"] as Int,
                received = 0,
                final = payload["final"] as Boolean
            )
        }

        override fun readPlanPage(): SyncPlanPage = planPages[nextPage++]

        override fun applyPlan(
            pairId: String,
            planId: String,
            decisions: List<Map<String, Any?>>
        ): SyncResult {
            this.decisions += decisions
            return applyResult
        }

        override fun ackItem(
            pairId: String,
            planId: String,
            relPath: String,
            status: String,
            sha256: String?,
            detail: String?
        ): SyncResult {
            acks += Triple(relPath, status, sha256)
            return applyResult.copy(remaining = 0)
        }

        override fun cancelPlan(pairId: String, planId: String): SyncResult = applyResult
    }

    private class FakeRunner(private val uploadOk: Boolean = true) : SyncTransferRunner {
        val uploads = mutableListOf<String>()
        val downloads = mutableListOf<String>()
        val deletes = mutableListOf<String>()

        override suspend fun upload(
            pairId: String,
            pairName: String,
            folder: FolderRecord,
            relPath: String
        ): TransferOutcome {
            uploads += relPath
            return if (uploadOk) {
                TransferOutcome(true, "a".repeat(64))
            } else {
                TransferOutcome(false, null, "boom")
            }
        }

        override suspend fun download(
            pairId: String,
            pairName: String,
            folder: FolderRecord,
            relPath: String,
            sha256: String,
            sizeBytes: Long
        ): TransferOutcome {
            downloads += relPath
            return TransferOutcome(true, sha256)
        }

        override suspend fun delete(folder: FolderRecord, relPath: String): Boolean {
            deletes += relPath
            return true
        }
    }

    private fun manifest(count: Int): List<ManifestFile> = (0 until count).map {
        ManifestFile("f$it.txt", 1, 1, "a".repeat(64))
    }

    @Test
    fun previewPaginatesManifestAndCollectsPlanPages() {
        val transport = FakeTransport(
            listOf(
                SyncPlanPage(
                    "plan-1", 0, 2, false, SyncPlanSummary(upload = 2),
                    listOf(item(SyncActions.UPLOAD, "a.txt"))
                ),
                SyncPlanPage(
                    "plan-1", 1, 2, true, SyncPlanSummary(upload = 2),
                    listOf(item(SyncActions.UPLOAD, "b.txt"))
                )
            ),
            SyncResult("plan-1", "applying", 2, emptyList(), emptyList(), null)
        )
        val engine = AndroidSyncEngine(transport, FakeRunner())

        val preview = engine.requestPreview("pair-1", "Shared", folder, manifest(2), pageSize = 1)

        assertEquals(2, transport.manifests.size)
        assertEquals("plan-1", preview.planId)
        assertEquals(2, preview.items.size)
        assertEquals(2, preview.summary.upload)
    }

    @Test
    fun applyAcknowledgesApprovedActionsAndSkipsUnresolvedConflicts() = runBlocking {
        val upload = item(SyncActions.UPLOAD, "a.txt")
        val conflict = item(SyncActions.CONFLICT, "c.txt", needsResolution = true)
        val transport = FakeTransport(
            listOf(
                SyncPlanPage(
                    "plan-1", 0, 1, true, SyncPlanSummary(),
                    listOf(upload, conflict)
                )
            ),
            SyncResult("plan-1", "applying", 1, emptyList(), listOf(upload), null)
        )
        val runner = FakeRunner()
        val engine = AndroidSyncEngine(transport, runner)
        val preview = engine.requestPreview("pair-1", "Shared", folder, emptyList())

        val outcome = engine.apply(preview, mapOf("a.txt" to SyncDecisions.APPLY))

        assertEquals(listOf("a.txt"), runner.uploads)
        assertEquals(listOf(Triple("a.txt", "ok", "a".repeat(64))), transport.acks)
        assertTrue(outcome.failedItems.isEmpty())
        val decisions = transport.decisions.single()
        assertTrue(
            decisions.any { it["rel_path"] == "c.txt" && it["decision"] == "skip" }
        )
        assertTrue(
            decisions.any { it["rel_path"] == "a.txt" && it["decision"] == "apply" }
        )
    }

    @Test
    fun failedUploadIsAcknowledgedAsFailed() = runBlocking {
        val upload = item(SyncActions.UPLOAD, "a.txt")
        val transport = FakeTransport(
            listOf(
                SyncPlanPage("plan-1", 0, 1, true, SyncPlanSummary(), listOf(upload))
            ),
            SyncResult("plan-1", "applying", 1, emptyList(), listOf(upload), null)
        )
        val engine = AndroidSyncEngine(transport, FakeRunner(uploadOk = false))
        val preview = engine.requestPreview("pair-1", "Shared", folder, emptyList())

        val outcome = engine.apply(preview, mapOf("a.txt" to SyncDecisions.APPLY))

        assertEquals(listOf("a.txt"), outcome.failedItems)
        assertEquals("failed", transport.acks.single().second)
    }

    @Test
    fun unresolvedDownloadIsNotAppliedSilently() = runBlocking {
        val download = item(SyncActions.DOWNLOAD, "desk.txt")
        // Desktop would approve nothing when skip is sent; fake returns no approved items.
        val transport = FakeTransport(
            listOf(
                SyncPlanPage("plan-1", 0, 1, true, SyncPlanSummary(download = 1), listOf(download))
            ),
            SyncResult("plan-1", "done", 0, emptyList(), emptyList(), null)
        )
        val runner = FakeRunner()
        val engine = AndroidSyncEngine(transport, runner)
        val preview = engine.requestPreview("pair-1", "Shared", folder, emptyList())

        engine.apply(preview, emptyMap())

        assertTrue(runner.downloads.isEmpty())
        val decisions = transport.decisions.single()
        assertTrue(decisions.any { it["rel_path"] == "desk.txt" && it["decision"] == "skip" })
    }

    @Test
    fun explicitSkipDownloadIsNotDownloaded() = runBlocking {
        val download = item(SyncActions.DOWNLOAD, "desk.txt")
        val transport = FakeTransport(
            listOf(
                SyncPlanPage("plan-1", 0, 1, true, SyncPlanSummary(download = 1), listOf(download))
            ),
            SyncResult("plan-1", "done", 0, emptyList(), emptyList(), null)
        )
        val runner = FakeRunner()
        val engine = AndroidSyncEngine(transport, runner)
        val preview = engine.requestPreview("pair-1", "Shared", folder, emptyList())

        engine.apply(preview, mapOf("desk.txt" to SyncDecisions.SKIP))

        assertTrue(runner.downloads.isEmpty())
        val decisions = transport.decisions.single()
        assertTrue(decisions.any { it["rel_path"] == "desk.txt" && it["decision"] == "skip" })
    }

    @Test
    fun explicitApplyDownloadIsDownloadedAndAcked() = runBlocking {
        val download = item(SyncActions.DOWNLOAD, "desk.txt")
        val transport = FakeTransport(
            listOf(
                SyncPlanPage("plan-1", 0, 1, true, SyncPlanSummary(download = 1), listOf(download))
            ),
            SyncResult("plan-1", "applying", 1, emptyList(), listOf(download), null)
        )
        val runner = FakeRunner()
        val engine = AndroidSyncEngine(transport, runner)
        val preview = engine.requestPreview("pair-1", "Shared", folder, emptyList())

        val outcome = engine.apply(preview, mapOf("desk.txt" to SyncDecisions.APPLY))

        assertEquals(listOf("desk.txt"), runner.downloads)
        assertTrue(outcome.failedItems.isEmpty())
        assertEquals(listOf(Triple("desk.txt", "ok", "d".repeat(64))), transport.acks)
        val decisions = transport.decisions.single()
        assertTrue(decisions.any { it["rel_path"] == "desk.txt" && it["decision"] == "apply" })
    }

    @Test
    fun mixedApplyAndSkipDownloadsOnlyAppliesSelectedOnes() = runBlocking {
        val applyDownload = item(SyncActions.DOWNLOAD, "apply.txt")
        val skipDownload = item(SyncActions.DOWNLOAD, "skip.txt")
        // Desktop honors decisions and approves only the applied item.
        val transport = FakeTransport(
            listOf(
                SyncPlanPage(
                    "plan-1", 0, 1, true, SyncPlanSummary(download = 2),
                    listOf(applyDownload, skipDownload)
                )
            ),
            SyncResult("plan-1", "applying", 1, emptyList(), listOf(applyDownload), null)
        )
        val runner = FakeRunner()
        val engine = AndroidSyncEngine(transport, runner)
        val preview = engine.requestPreview("pair-1", "Shared", folder, emptyList())

        engine.apply(
            preview,
            mapOf(
                "apply.txt" to SyncDecisions.APPLY,
                "skip.txt" to SyncDecisions.SKIP
            )
        )

        assertEquals(listOf("apply.txt"), runner.downloads)
        val decisions = transport.decisions.single()
        assertTrue(decisions.any { it["rel_path"] == "apply.txt" && it["decision"] == "apply" })
        assertTrue(decisions.any { it["rel_path"] == "skip.txt" && it["decision"] == "skip" })
    }
}
