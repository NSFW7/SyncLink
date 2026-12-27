package com.synclink.android.folders

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.documentfile.provider.DocumentFile

class AndroidFolderPermissionChecker(context: Context) : FolderPermissionChecker {
    private val appContext = context.applicationContext
    private val resolver = appContext.contentResolver

    override fun status(treeUri: String): FolderPermission {
        return try {
            val uri = Uri.parse(treeUri)
            val persisted = resolver.persistedUriPermissions.filter { it.uri == uri }
            val hasPersistedRead = persisted.any { it.isReadPermission }
            val hasPersistedWrite = persisted.any { it.isWritePermission }
            if (!hasPersistedRead || !hasPersistedWrite) {
                FolderPermission.REVOKED
            } else {
                val document = DocumentFile.fromTreeUri(appContext, uri)
                if (
                    document != null &&
                    document.exists() &&
                    document.canRead() &&
                    document.isDirectory
                ) {
                    FolderPermission.GRANTED
                } else {
                    FolderPermission.UNAVAILABLE
                }
            }
        } catch (_: Exception) {
            FolderPermission.UNAVAILABLE
        }
    }

    override fun release(treeUri: String) {
        try {
            val uri = Uri.parse(treeUri)
            val persisted = resolver.persistedUriPermissions.filter { it.uri == uri }
            val hasRead = persisted.any { it.isReadPermission }
            val hasWrite = persisted.any { it.isWritePermission }
            val flags = when {
                hasRead && hasWrite ->
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                hasRead -> Intent.FLAG_GRANT_READ_URI_PERMISSION
                hasWrite -> Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                else -> 0
            }
            if (flags != 0) {
                resolver.releasePersistableUriPermission(uri, flags)
            }
        } catch (_: Exception) {
        }
    }
}
