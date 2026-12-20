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
            val hasPersistedRead = resolver.persistedUriPermissions.any {
                it.isReadPermission && it.uri == uri
            }
            if (!hasPersistedRead) {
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
            val hasPersistedRead = resolver.persistedUriPermissions.any {
                it.isReadPermission && it.uri == uri
            }
            if (hasPersistedRead) {
                resolver.releasePersistableUriPermission(
                    uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION
                )
            }
        } catch (_: Exception) {
        }
    }
}
