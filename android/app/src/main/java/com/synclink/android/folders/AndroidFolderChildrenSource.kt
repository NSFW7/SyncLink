package com.synclink.android.folders

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile

class FolderAccessException(message: String, cause: Throwable? = null) :
    Exception(message, cause)

class AndroidFolderChildrenSource(
    context: Context,
    treeUri: String
) : FolderChildrenSource {
    private val appContext = context.applicationContext
    private val rootUri = treeUri
    private val root: DocumentFile
    private val documents = mutableMapOf<String, DocumentFile>()

    init {
        root = try {
            DocumentFile.fromTreeUri(appContext, Uri.parse(treeUri))
                ?: throw FolderAccessException("Folder is no longer available.")
        } catch (exc: FolderAccessException) {
            throw exc
        } catch (exc: Exception) {
            throw FolderAccessException("Folder is no longer available.", exc)
        }
        if (!root.exists() || !root.isDirectory || !root.canRead()) {
            throw FolderAccessException("Folder is no longer available.")
        }
        documents[treeUri] = root
    }

    @Synchronized
    override fun list(directoryUri: String): List<FolderEntry> {
        val directory = documents[directoryUri]
            ?: throw FolderAccessException("Folder is no longer available.")
        if (!directory.exists() || !directory.isDirectory || !directory.canRead()) {
            throw FolderAccessException("Folder is no longer available.")
        }
        val children = try {
            directory.listFiles()
        } catch (exc: Exception) {
            throw FolderAccessException("Could not read this folder.", exc)
        }
        return children.map { child -> toEntry(child) }
    }

    private fun toEntry(child: DocumentFile): FolderEntry {
        val uri = child.uri.toString()
        documents[uri] = child
        val isDirectory = runCatching { child.isDirectory }.getOrDefault(false)
        val name = runCatching { child.name }.getOrNull()
        val size = if (isDirectory) {
            null
        } else {
            runCatching { child.length() }.getOrNull()?.takeIf { it >= 0 }
        }
        val modified = runCatching { child.lastModified() }.getOrNull()?.takeIf { it > 0 }
        return FolderEntry(
            uri = uri,
            name = name,
            isDirectory = isDirectory,
            sizeBytes = size,
            modifiedAt = modified
        )
    }
}
