package com.synclink.android.sync

import com.synclink.android.folders.FolderRecord
import com.synclink.android.net.PeerClient
import com.synclink.android.protocol.ProtocolConstants
import java.util.UUID

/** Control-channel operations needed by the sync engine (implemented by PeerClient). */
interface SyncTransport {
    fun sendManifestPage(pairId: String, payload: Map<String, Any?>): ManifestAck
    fun readPlanPage(): SyncPlanPage
    fun applyPlan(pairId: String, planId: String, decisions: List<Map<String, Any?>>): SyncResult
    fun ackItem(
        pairId: String,
        planId: String,
        relPath: String,
        status: String,
        sha256: String?,
        detail: String?
    ): SyncResult
    fun cancelPlan(pairId: String, planId: String): SyncResult
}

data class TransferOutcome(
    val ok: Boolean,
    val sha256: String? = null,
    val detail: String? = null
)

/** Executes the approved file actions against the SAF folder. */
interface SyncTransferRunner {
    suspend fun upload(
        pairId: String,
        pairName: String,
        folder: FolderRecord,
        relPath: String
    ): TransferOutcome

    suspend fun download(
        pairId: String,
        pairName: String,
        folder: FolderRecord,
        relPath: String,
        sha256: String,
        sizeBytes: Long
    ): TransferOutcome

    suspend fun delete(folder: FolderRecord, relPath: String): Boolean
}

data class SyncPreview(
    val pairId: String,
    val pairName: String,
    val folder: FolderRecord,
    val planId: String,
    val summary: SyncPlanSummary,
    val items: List<SyncPlanItem>
)

data class SyncApplyOutcome(
    val result: SyncResult,
    val failedItems: List<String>
)

/**
 * Drives one preview/apply cycle for a bound folder.
 *
 * The engine owns the ordering: a manifest is sent, every plan page is read,
 * then approved actions run strictly one at a time and each one is
 * acknowledged before the next starts.  Transfers are delegated so the
 * existing verified upload/download paths stay the only byte movers.
 */
class AndroidSyncEngine(
    private val transport: SyncTransport,
    private val transfers: SyncTransferRunner
) {
    fun requestPreview(
        pairId: String,
        pairName: String,
        folder: FolderRecord,
        manifest: List<ManifestFile>,
        manifestId: String = UUID.randomUUID().toString().replace("-", ""),
        pageSize: Int = ProtocolConstants.SYNC_PAGE_SIZE
    ): SyncPreview {
        require(pageSize in 1..ProtocolConstants.SYNC_PAGE_SIZE)
        val pages = manifest.chunked(pageSize).ifEmpty { listOf(emptyList()) }
        pages.forEachIndexed { index, chunk ->
            transport.sendManifestPage(
                pairId,
                SyncPayloads.manifestPage(
                    manifestId,
                    folder.id,
                    folder.displayName,
                    index,
                    pages.size,
                    chunk
                )
            )
        }
        val items = mutableListOf<SyncPlanItem>()
        var summary = SyncPlanSummary()
        var planId: String? = null
        var pageCount = 0
        while (true) {
            if (pageCount >= MAX_PLAN_PAGES) {
                throw IllegalStateException("The desktop sent too many plan pages.")
            }
            pageCount += 1
            val page = transport.readPlanPage()
            if (planId == null) {
                planId = page.planId
            } else if (planId != page.planId) {
                throw IllegalStateException("Plan pages belong to different plans.")
            }
            summary = page.summary
            items += page.items
            if (page.final) break
        }
        return SyncPreview(
            pairId = pairId,
            pairName = pairName,
            folder = folder,
            planId = planId ?: throw IllegalStateException("The desktop returned no plan."),
            summary = summary,
            items = items
        )
    }

    suspend fun apply(
        preview: SyncPreview,
        decisions: Map<String, String>
    ): SyncApplyOutcome {
        val decisionList = mutableListOf<Map<String, Any?>>()
        decisions.forEach { (path, decision) ->
            decisionList += SyncPayloads.decision(path, decision)
        }
        // Safety net: unresolved conflicts/deletions and unresolved transfers must not be
        // applied silently. Transfers require an explicit APPLY decision from the UI.
        preview.items
            .filter { (it.needsResolution || it.isTransfer) && it.relPath !in decisions }
            .forEach { decisionList += SyncPayloads.decision(it.relPath, SyncDecisions.SKIP) }

        val result = transport.applyPlan(preview.pairId, preview.planId, decisionList)
        val failed = mutableListOf<String>()
        for (item in result.approvedItems) {
            when (item.action) {
                SyncActions.UPLOAD -> {
                    val outcome = transfers.upload(
                        preview.pairId, preview.pairName, preview.folder, item.relPath
                    )
                    val ackHash = outcome.sha256 ?: item.android.sha256
                    if (outcome.ok && ackHash != null) {
                        transport.ackItem(
                            preview.pairId, preview.planId, item.relPath, "ok", ackHash, null
                        )
                    } else {
                        failed += item.relPath
                        transport.ackItem(
                            preview.pairId,
                            preview.planId,
                            item.relPath,
                            "failed",
                            null,
                            outcome.detail ?: "Upload failed"
                        )
                    }
                }
                SyncActions.DOWNLOAD -> {
                    val expected = item.desktop.sha256
                    if (expected == null) {
                        failed += item.relPath
                        transport.ackItem(
                            preview.pairId,
                            preview.planId,
                            item.relPath,
                            "failed",
                            null,
                            "The plan has no source hash."
                        )
                        continue
                    }
                    val outcome = transfers.download(
                        preview.pairId,
                        preview.pairName,
                        preview.folder,
                        item.relPath,
                        expected,
                        item.desktop.size ?: 0L
                    )
                    if (outcome.ok) {
                        transport.ackItem(
                            preview.pairId, preview.planId, item.relPath, "ok", expected, null
                        )
                    } else {
                        failed += item.relPath
                        transport.ackItem(
                            preview.pairId,
                            preview.planId,
                            item.relPath,
                            "failed",
                            null,
                            outcome.detail ?: "Download failed"
                        )
                    }
                }
                SyncActions.DELETE_ANDROID -> {
                    if (transfers.delete(preview.folder, item.relPath)) {
                        transport.ackItem(
                            preview.pairId, preview.planId, item.relPath, "ok", null, null
                        )
                    } else {
                        failed += item.relPath
                        transport.ackItem(
                            preview.pairId,
                            preview.planId,
                            item.relPath,
                            "failed",
                            null,
                            "Could not delete the file."
                        )
                    }
                }
            }
        }
        return SyncApplyOutcome(result, failed)
    }

    companion object {
        private const val MAX_PLAN_PAGES = 1000
    }
}

/** Adapts the encrypted peer connection to the engine's control interface. */
class PeerSyncTransport(private val client: PeerClient) : SyncTransport {
    override fun sendManifestPage(pairId: String, payload: Map<String, Any?>): ManifestAck =
        client.sendManifestPage(pairId, payload)

    override fun readPlanPage(): SyncPlanPage = client.readPlanPage()

    override fun applyPlan(
        pairId: String,
        planId: String,
        decisions: List<Map<String, Any?>>
    ): SyncResult = client.applySyncPlan(pairId, planId, decisions)

    override fun ackItem(
        pairId: String,
        planId: String,
        relPath: String,
        status: String,
        sha256: String?,
        detail: String?
    ): SyncResult = client.ackSyncItem(pairId, planId, relPath, status, sha256, detail)

    override fun cancelPlan(pairId: String, planId: String): SyncResult =
        client.cancelSyncPlan(pairId, planId)
}

fun ScannedFile.toManifestFile(): ManifestFile = ManifestFile(
    relPath = relPath,
    sizeBytes = sizeBytes,
    mtimeNs = mtimeMs * 1_000_000L,
    sha256 = sha256
)
