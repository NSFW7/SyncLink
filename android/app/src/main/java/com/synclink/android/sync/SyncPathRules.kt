package com.synclink.android.sync

import com.synclink.android.transfers.TransferSanitizer
import java.text.Normalizer
import java.util.Locale

/** Pure path rules shared by the scanner, the index and the preview UI. */
object SyncPathRules {
    const val MAX_DEPTH = 64
    const val MAX_FILES = 50_000
    const val MAX_FOLDERS = 10_000

    /** Internal transfer/quarantine folders must never enter a manifest. */
    fun isInternalName(name: String?): Boolean {
        val value = name ?: return true
        return value == ".synclink" ||
            value.startsWith(".synclink-tmp-") ||
            value.startsWith(".synclink-part-")
    }

    fun childPath(parent: String, name: String): String =
        if (parent.isEmpty()) name else "$parent/$name"

    fun isSafeRelativePath(path: String?): Boolean = TransferSanitizer.isSafeRelativePath(path)

    private val reservedWindowsNames: Set<String> =
        setOf("con", "prn", "aux", "nul") + (1..9).flatMap { listOf("com$it", "lpt$it") }

    /**
     * Stricter than [isSafeRelativePath]: also rejects names the desktop's
     * portable path validator refuses (Windows device names, trailing dots or
     * spaces, characters Windows cannot store).
     */
    fun isPortableRelativePath(path: String?): Boolean {
        if (!isSafeRelativePath(path)) return false
        return path!!.split('/').all { part ->
            part == part.trim() &&
                !part.endsWith(".") &&
                part.none { it in "<>:\"|?*" } &&
                part.substringBefore('.').lowercase(Locale.ROOT) !in reservedWindowsNames
        }
    }

    fun collisionKey(path: String): String =
        Normalizer.normalize(path, Normalizer.Form.NFC).lowercase(Locale.ROOT)

    /** True when another path differs only by case or Unicode normalization. */
    fun hasCollision(path: String, allPaths: Collection<String>): Boolean {
        val key = collisionKey(path)
        return allPaths.any { candidate -> candidate != path && collisionKey(candidate) == key }
    }
}
