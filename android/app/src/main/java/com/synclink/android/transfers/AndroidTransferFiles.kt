package com.synclink.android.transfers

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import androidx.documentfile.provider.DocumentFile
import java.io.FileNotFoundException
import java.io.InputStream
import java.io.OutputStream

object AndroidTransferFiles {

    fun displayName(context: Context, uri: Uri): String? {
        val resolver = context.applicationContext.contentResolver
        try {
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (index >= 0) {
                        val value = cursor.getString(index)?.trim()
                        if (!value.isNullOrEmpty()) return value
                    }
                }
            }
        } catch (_: Exception) {
        }
        val last = uri.lastPathSegment.orEmpty()
        val decoded = runCatching { Uri.decode(last) }.getOrDefault(last)
        return decoded.substringAfterLast(':')
            .substringAfterLast('/')
            .takeIf { it.isNotBlank() }
    }

    fun sizeBytes(context: Context, uri: Uri): Long {
        val resolver = context.applicationContext.contentResolver
        try {
            resolver.query(uri, arrayOf(OpenableColumns.SIZE), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val index = cursor.getColumnIndex(OpenableColumns.SIZE)
                    if (index >= 0 && !cursor.isNull(index)) {
                        return cursor.getLong(index)
                    }
                }
            }
        } catch (_: Exception) {
        }
        return try {
            DocumentFile.fromSingleUri(context, uri)?.length() ?: -1L
        } catch (_: Exception) {
            -1L
        }
    }

    fun persistReadPermission(context: Context, uri: Uri): Boolean =
        try {
            context.applicationContext.contentResolver.takePersistableUriPermission(
                uri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION
            )
            true
        } catch (_: Exception) {
            false
        }

    fun isFolderWritable(context: Context, treeUri: String): Boolean {
        return try {
            val uri = Uri.parse(treeUri)
            val resolver = context.applicationContext.contentResolver
            val hasWrite = resolver.persistedUriPermissions.any {
                it.isWritePermission && it.uri == uri
            }
            if (!hasWrite) return false
            val document = DocumentFile.fromTreeUri(context, uri)
            document != null && document.exists() && document.isDirectory &&
                document.canRead() && document.canWrite()
        } catch (_: Exception) {
            false
        }
    }

    fun hashUri(
        context: Context,
        uri: Uri,
        onProgress: ((Long) -> Unit)? = null
    ): String {
        val input = context.applicationContext.contentResolver.openInputStream(uri)
            ?: throw FileNotFoundException("could not open selected file")
        return input.use { Sha256.hashStream(it, onProgress = onProgress) }
    }

    fun openInput(context: Context, uri: Uri): InputStream =
        context.applicationContext.contentResolver.openInputStream(uri)
            ?: throw FileNotFoundException("could not open selected file")

    private fun folderDocument(context: Context, folderUri: String): DocumentFile {
        val document = DocumentFile.fromTreeUri(context, Uri.parse(folderUri))
            ?: throw FileNotFoundException("destination folder is unavailable")
        if (!document.exists() || !document.isDirectory || !document.canRead() || !document.canWrite()) {
            throw SecurityException("destination folder is not writable")
        }
        return document
    }

    fun childFile(context: Context, folderUri: String, fileName: String): DocumentFile? {
        val folder = folderDocument(context, folderUri)
        return folder.listFiles().firstOrNull {
            !it.isDirectory && it.name == fileName
        }
    }

    fun childExists(context: Context, folderUri: String, fileName: String): Boolean =
        childFile(context, folderUri, fileName) != null

    fun createOrFindTempFile(context: Context, folderUri: String, transferId: String): DocumentFile {
        val tempName = TransferSanitizer.tempFileName(transferId)
            ?: throw IllegalArgumentException("invalid transfer id")
        val folder = folderDocument(context, folderUri)
        folder.listFiles().firstOrNull { !it.isDirectory && it.name == tempName }?.let { return it }
        return folder.createFile("application/octet-stream", tempName)
            ?: throw FileNotFoundException("could not create temporary download file")
    }

    fun documentFromUri(context: Context, uriString: String): DocumentFile? =
        try {
            DocumentFile.fromSingleUri(context, Uri.parse(uriString))
        } catch (_: Exception) {
            null
        }

    fun documentLength(document: DocumentFile?): Long {
        if (document == null) return -1L
        return try {
            if (!document.exists()) -1L else document.length()
        } catch (_: Exception) {
            -1L
        }
    }

    fun openForWrite(context: Context, document: DocumentFile, append: Boolean): OutputStream {
        val mode = if (append) "wa" else "wt"
        return context.applicationContext.contentResolver.openOutputStream(document.uri, mode)
            ?: throw FileNotFoundException("could not open destination file for writing")
    }

    fun deleteDocument(context: Context, uriString: String?): Boolean {
        if (uriString.isNullOrBlank()) return false
        val document = documentFromUri(context, uriString) ?: return false
        return try {
            document.delete()
        } catch (_: Exception) {
            false
        }
    }

    /** Resolve a POSIX-style relative path inside a registered SAF tree. */
    fun findInTree(context: Context, treeUri: String, relPath: String): DocumentFile? {
        val root = DocumentFile.fromTreeUri(context.applicationContext, Uri.parse(treeUri))
            ?: return null
        if (!root.isDirectory) return null
        var current = root
        val parts = relPath.split('/').filter { it.isNotEmpty() }
        for ((index, part) in parts.withIndex()) {
            val child = current.listFiles().firstOrNull { it.name == part } ?: return null
            if (index == parts.lastIndex) return child
            if (!child.isDirectory) return null
            current = child
        }
        return current
    }

    /** Create (or find) nested directories below a writable tree root. */
    fun ensureDirectory(context: Context, treeUri: String, relDir: String): DocumentFile {
        var current = folderDocument(context, treeUri)
        for (part in relDir.split('/').filter { it.isNotEmpty() }) {
            current = current.listFiles().firstOrNull { it.isDirectory && it.name == part }
                ?: current.createDirectory(part)
                ?: throw FileNotFoundException("could not create folder: $part")
        }
        return current
    }

    fun publishDownload(
        context: Context,
        tempUriString: String,
        folderUri: String,
        finalName: String,
        replaceExisting: Boolean
    ): Boolean {
        val folder = folderDocument(context, folderUri)
        // Prefer the child as enumerated from the tree: renameTo() is not
        // supported on a fromSingleUri() DocumentFile and throws there.
        val listedTemp = folder.listFiles().firstOrNull { it.uri.toString() == tempUriString }
        val temp = listedTemp ?: documentFromUri(context, tempUriString) ?: return false
        if (!temp.exists() || temp.isDirectory) return false
        val existing = folder.listFiles().firstOrNull {
            !it.isDirectory && it.name == finalName
        }
        if (existing != null && !replaceExisting) return false

        fun tryRename(): Boolean = runCatching { temp.renameTo(finalName) }.getOrDefault(false)

        if (existing == null && tryRename()) {
            return folder.listFiles().any { !it.isDirectory && it.name == finalName }
        }
        if (existing != null) {
            // renameTo may report failure while the target exists. Only now that
            // the caller explicitly confirmed replacement do we remove the old
            // file; the verified temp copy still holds the new contents.
            if (!existing.delete()) return false
            if (tryRename()) {
                return folder.listFiles().any { !it.isDirectory && it.name == finalName }
            }
        }
        val created = folder.createFile("application/octet-stream", finalName) ?: return false
        if (created.name != finalName) {
            created.delete()
            return false
        }
        val resolver = context.applicationContext.contentResolver
        val input = resolver.openInputStream(temp.uri) ?: run {
            created.delete()
            return false
        }
        val output = resolver.openOutputStream(created.uri, "wt") ?: run {
            input.close()
            created.delete()
            return false
        }
        return try {
            input.use { source ->
                output.use { destination -> source.copyTo(destination) }
            }
            temp.delete()
        } catch (_: Exception) {
            try {
                created.delete()
            } catch (_: Exception) {
            }
            false
        }
    }
}
