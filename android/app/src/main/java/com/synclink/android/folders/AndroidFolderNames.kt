package com.synclink.android.folders

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import androidx.documentfile.provider.DocumentFile

object AndroidFolderNames {
    fun resolve(context: Context, treeUri: String): String {
        val appContext = context.applicationContext
        return try {
            val uri = Uri.parse(treeUri)
            val documentName = DocumentFile.fromTreeUri(appContext, uri)?.name
            if (!documentName.isNullOrBlank()) {
                documentName
            } else {
                val treeId = runCatching { DocumentsContract.getTreeDocumentId(uri) }
                    .getOrElse { uri.lastPathSegment.orEmpty() }
                treeId.substringAfterLast(':')
                    .substringAfterLast('/')
                    .takeIf { it.isNotBlank() }
                    ?: "Folder"
            }
        } catch (_: Exception) {
            "Folder"
        }
    }
}
