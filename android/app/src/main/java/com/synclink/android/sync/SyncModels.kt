package com.synclink.android.sync

/**
 * Wire models mirrored from the desktop's shared/sync_protocol.py (Stage 6).
 * JSON is decoded into maps by Gson inside [com.synclink.android.protocol.Message],
 * so these parsers only deal with plain maps and never trust missing fields.
 */

object SyncActions {
    const val UPLOAD = "upload"
    const val DOWNLOAD = "download"
    const val DELETE_DESKTOP = "delete_desktop"
    const val DELETE_ANDROID = "delete_android"
    const val CONFLICT = "conflict"
    const val BASELINE = "baseline"
    const val SKIP = "skip"
}

object SyncDecisions {
    const val APPLY = "apply"
    const val SKIP = "skip"
    const val CONFIRM_DELETE = "confirm_delete"
    const val RESTORE = "restore"
    const val KEEP_ANDROID = "keep_android"
    const val KEEP_DESKTOP = "keep_desktop"
    const val KEEP_BOTH = "keep_both"
}

object SyncItemStatuses {
    const val PENDING = "pending"
    const val APPROVED = "approved"
    const val DONE = "done"
    const val FAILED = "failed"
    const val SKIPPED = "skipped"
    const val STALE = "stale"
}

object SyncPlanStatuses {
    const val OFFERED = "offered"
    const val APPLYING = "applying"
    const val DONE = "done"
    const val CANCELLED = "cancelled"
}

internal fun Map<String, Any?>.string(key: String): String? = this[key] as? String
internal fun Map<String, Any?>.intValue(key: String): Int = (this[key] as? Number)?.toInt() ?: 0
internal fun Map<String, Any?>.longValue(key: String): Long? = (this[key] as? Number)?.toLong()
internal fun Map<String, Any?>.boolValue(key: String): Boolean = (this[key] as? Boolean) == true

@Suppress("UNCHECKED_CAST")
internal fun Any?.asMap(): Map<String, Any?>? = this as? Map<String, Any?>

internal fun Any?.asMapList(): List<Map<String, Any?>> =
    (this as? List<*>)?.mapNotNull { it as? Map<String, Any?> } ?: emptyList()

data class ManifestFile(
    val relPath: String,
    val sizeBytes: Long,
    val mtimeNs: Long,
    val sha256: String
) {
    fun toMap(): Map<String, Any?> = linkedMapOf(
        "rel_path" to relPath,
        "size" to sizeBytes,
        "mtime_ns" to mtimeNs,
        "sha256" to sha256
    )
}

data class ManifestAck(
    val manifestId: String,
    val page: Int,
    val pages: Int,
    val received: Int,
    val final: Boolean
) {
    companion object {
        fun fromMap(m: Map<String, Any?>): ManifestAck = ManifestAck(
            manifestId = m.string("manifest_id").orEmpty(),
            page = m.intValue("page"),
            pages = m.intValue("pages"),
            received = m.intValue("received"),
            final = m.boolValue("final")
        )
    }
}

data class SyncSide(
    val exists: Boolean = false,
    val sha256: String? = null,
    val size: Long? = null,
    val mtimeNs: Long? = null,
    val version: Int = 0
) {
    companion object {
        fun fromMap(m: Map<String, Any?>?): SyncSide {
            if (m == null) return SyncSide()
            return SyncSide(
                exists = m.boolValue("exists"),
                sha256 = m.string("sha256"),
                size = m.longValue("size"),
                mtimeNs = m.longValue("mtime_ns"),
                version = m.intValue("version")
            )
        }
    }
}

data class SyncPlanItem(
    val relPath: String,
    val action: String,
    val reason: String,
    val requiresConfirmation: Boolean,
    val ancestorHash: String?,
    val nextVersion: Int,
    val detail: String,
    val status: String,
    val desktop: SyncSide,
    val android: SyncSide
) {
    val isTransfer: Boolean
        get() = action == SyncActions.UPLOAD || action == SyncActions.DOWNLOAD

    val needsResolution: Boolean
        get() = action == SyncActions.CONFLICT ||
            action == SyncActions.DELETE_ANDROID ||
            action == SyncActions.DELETE_DESKTOP

    companion object {
        fun fromMap(m: Map<String, Any?>): SyncPlanItem = SyncPlanItem(
            relPath = m.string("rel_path").orEmpty(),
            action = m.string("action").orEmpty(),
            reason = m.string("reason").orEmpty(),
            requiresConfirmation = m.boolValue("requires_confirmation"),
            ancestorHash = m.string("ancestor_hash"),
            nextVersion = m.intValue("next_version"),
            detail = m.string("detail").orEmpty(),
            status = m.string("status") ?: SyncItemStatuses.PENDING,
            desktop = SyncSide.fromMap(m["desktop"].asMap()),
            android = SyncSide.fromMap(m["android"].asMap())
        )
    }
}

data class SyncPlanSummary(
    val upload: Int = 0,
    val download: Int = 0,
    val deleteDesktop: Int = 0,
    val deleteAndroid: Int = 0,
    val conflict: Int = 0,
    val baseline: Int = 0,
    val skip: Int = 0,
    val blocked: Boolean = false,
    val blockedReason: String = ""
) {
    val transfers: Int get() = upload + download
    val deletions: Int get() = deleteDesktop + deleteAndroid

    companion object {
        fun fromMap(m: Map<String, Any?>?): SyncPlanSummary {
            if (m == null) return SyncPlanSummary()
            return SyncPlanSummary(
                upload = m.intValue("upload"),
                download = m.intValue("download"),
                deleteDesktop = m.intValue("delete_desktop"),
                deleteAndroid = m.intValue("delete_android"),
                conflict = m.intValue("conflict"),
                baseline = m.intValue("baseline"),
                skip = m.intValue("skip"),
                blocked = m.boolValue("blocked"),
                blockedReason = m.string("blocked_reason").orEmpty()
            )
        }
    }
}

data class SyncPlanPage(
    val planId: String,
    val page: Int,
    val pages: Int,
    val final: Boolean,
    val summary: SyncPlanSummary,
    val items: List<SyncPlanItem>
) {
    companion object {
        fun fromMap(m: Map<String, Any?>): SyncPlanPage {
            val planId = m.string("plan_id")
                ?: throw IllegalArgumentException("plan page has no plan_id")
            return SyncPlanPage(
                planId = planId,
                page = m.intValue("page"),
                pages = m.intValue("pages"),
                final = m.boolValue("final"),
                summary = SyncPlanSummary.fromMap(m["summary"].asMap()),
                items = m["items"].asMapList().map { SyncPlanItem.fromMap(it) }
            )
        }
    }
}

data class SyncResult(
    val planId: String,
    val status: String,
    val remaining: Int,
    val desktopItems: List<Map<String, Any?>>,
    val approvedItems: List<SyncPlanItem>,
    val item: SyncPlanItem?
) {
    companion object {
        fun fromMap(m: Map<String, Any?>): SyncResult = SyncResult(
            planId = m.string("plan_id").orEmpty(),
            status = m.string("status").orEmpty(),
            remaining = m.intValue("remaining"),
            desktopItems = m["desktop_items"].asMapList(),
            approvedItems = m["approved_items"].asMapList().map { SyncPlanItem.fromMap(it) },
            item = m["item"].asMap()?.let { SyncPlanItem.fromMap(it) }
        )
    }
}

object SyncPayloads {
    fun manifestPage(
        manifestId: String,
        folderId: String,
        folderName: String,
        page: Int,
        pages: Int,
        files: List<ManifestFile>
    ): Map<String, Any?> = linkedMapOf(
        "manifest_id" to manifestId,
        "folder_id" to folderId,
        "folder_name" to folderName,
        "page" to page,
        "pages" to pages,
        "final" to (page == pages - 1),
        "files" to files.map { it.toMap() }
    )

    fun decision(relPath: String, decision: String): Map<String, Any?> =
        linkedMapOf("rel_path" to relPath, "decision" to decision)
}
