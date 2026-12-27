package com.synclink.android.transfers

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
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

    fun hasPersistedReadWrite(context: Context, treeUriString: String): Boolean {
        return try {
            val uri = Uri.parse(treeUriString)
            val persisted = context.applicationContext.contentResolver.persistedUriPermissions
                .filter { it.uri == uri }
            persisted.any { it.isReadPermission } && persisted.any { it.isWritePermission }
        } catch (_: Exception) {
            false
        }
    }

    /**
     * Returns the persisted tree URI that grants access to [candidateUriString], or null.
     * Accepts the tree URI itself or a document URI that belongs to a persisted tree.
     */
    fun grantedTreeUriFor(context: Context, candidateUriString: String): String? {
        return try {
            val candidate = Uri.parse(candidateUriString)
            val resolver = context.applicationContext.contentResolver
            val grants = resolver.persistedUriPermissions
            // Exact tree URI grant.
            val exact = grants.firstOrNull { it.uri == candidate && it.isReadPermission && it.isWritePermission }
            if (exact != null) return exact.uri.toString()
            // Document URI under a granted tree.
            if (!DocumentsContract.isDocumentUri(context, candidate)) {
                // Some providers return tree-document shaped URIs that are also documents.
                // Fall through to tree-id comparison when possible.
            }
            val candidateDocId = runCatching { DocumentsContract.getDocumentId(candidate) }.getOrNull()
                ?: return null
            val candidateAuthority = candidate.authority ?: return null
            grants.firstOrNull { grant ->
                grant.isReadPermission && grant.isWritePermission &&
                    DocumentsContract.isTreeUri(grant.uri) &&
                    grant.uri.authority == candidateAuthority &&
                    runCatching {
                        val treeDocId = DocumentsContract.getTreeDocumentId(grant.uri)
                        candidateDocId == treeDocId || candidateDocId.startsWith("$treeDocId/")
                    }.getOrDefault(false)
            }?.uri?.toString()
        } catch (_: Exception) {
            null
        }
    }

    fun isFolderWritable(context: Context, treeUri: String, targetFolderUri: String = treeUri): Boolean {
        return try {
            if (!hasPersistedReadWrite(context, treeUri)) return false
            val target = Uri.parse(targetFolderUri)
            val tree = Uri.parse(treeUri)
            if (target != tree && grantedTreeUriFor(context, targetFolderUri) != treeUri) return false
            val document = documentForTarget(context, treeUri, targetFolderUri) ?: return false
            document.exists() && document.isDirectory && document.canRead()
        } catch (_: Exception) {
            false
        }
    }

    private fun documentForTarget(context: Context, treeUri: String, targetFolderUri: String): DocumentFile? {
        val target = Uri.parse(targetFolderUri)
        val tree = Uri.parse(treeUri)
        return if (target == tree || DocumentsContract.isTreeUri(target)) {
            DocumentFile.fromTreeUri(context, target)
        } else {
            // Document URI under a granted tree.
            DocumentFile.fromSingleUri(context, target)
                ?: DocumentFile.fromTreeUri(context, tree)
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

    fun resolveTreeUri(context: Context, treeUri: String?, folderUri: String?): String {
        val candidate = folderUri?.takeIf { it.isNotBlank() }
            ?: treeUri?.takeIf { it.isNotBlank() }
            ?: throw FileNotFoundException("destination folder is unavailable")
        val explicitTree = treeUri?.takeIf { it.isNotBlank() }
        if (explicitTree != null) return explicitTree
        return grantedTreeUriFor(context, candidate)
            ?: throw SecurityException("destination folder permission is missing")
    }

    private fun folderDocument(
        context: Context,
        folderUri: String,
        permissionTreeUri: String = resolveTreeUri(context, null, folderUri)
    ): DocumentFile {
        val tree = Uri.parse(permissionTreeUri)
        val target = Uri.parse(folderUri)
        if (!hasPersistedReadWrite(context, permissionTreeUri)) {
            throw SecurityException("destination folder permission is missing")
        }
        if (target != tree && grantedTreeUriFor(context, folderUri) != permissionTreeUri) {
            throw SecurityException("destination folder is outside the granted folder")
        }
        val document = documentForTarget(context, permissionTreeUri, folderUri)
            ?: throw FileNotFoundException("destination folder is unavailable")
        if (!document.exists() || !document.isDirectory || !document.canRead()) {
            throw FileNotFoundException("destination folder is unavailable")
        }
        return document
    }

    fun childFile(
        context: Context,
        folderUri: String,
        fileName: String,
        permissionTreeUri: String = resolveTreeUri(context, null, folderUri)
    ): DocumentFile? {
        val folder = folderDocument(context, folderUri, permissionTreeUri)
        return folder.listFiles().firstOrNull {
            !it.isDirectory && it.name == fileName
        }
    }

    fun childExists(
        context: Context,
        folderUri: String,
        fileName: String,
        permissionTreeUri: String = resolveTreeUri(context, null, folderUri)
    ): Boolean =
        childFile(context, folderUri, fileName, permissionTreeUri) != null

    fun childExistsIn(folder: DocumentFile, fileName: String): Boolean =
        folder.listFiles().any { !it.isDirectory && it.name == fileName }

    fun createOrFindTempFile(
        context: Context,
        folderUri: String,
        transferId: String,
        permissionTreeUri: String = resolveTreeUri(context, null, folderUri)
    ): DocumentFile {
        val tempName = TransferSanitizer.tempFileName(transferId)
            ?: throw IllegalArgumentException("invalid transfer id")
        val folder = folderDocument(context, folderUri, permissionTreeUri)
        return createOrFindTempIn(folder, transferId)
    }

    fun createOrFindTempIn(folder: DocumentFile, transferId: String): DocumentFile {
        val tempName = TransferSanitizer.tempFileName(transferId)
            ?: throw IllegalArgumentException("invalid transfer id")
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
        replaceExisting: Boolean,
        permissionTreeUri: String = resolveTreeUri(context, null, folderUri)
    ): Boolean {
        val folder = folderDocument(context, folderUri, permissionTreeUri)
        return publishDownloadIn(context, tempUriString, folder, finalName, replaceExisting)
    }

    fun publishDownloadIn(
        context: Context,
        tempUriString: String,
        folder: DocumentFile,
        finalName: String,
        replaceExisting: Boolean
    ): Boolean {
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
