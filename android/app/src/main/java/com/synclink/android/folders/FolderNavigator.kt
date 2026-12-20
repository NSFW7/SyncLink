package com.synclink.android.folders

interface FolderChildrenSource {
    fun list(directoryUri: String): List<FolderEntry>
}

class FolderNavigator(
    private val source: FolderChildrenSource,
    rootUri: String,
    rootName: String
) {
    private data class Location(val uri: String, val name: String)

    private val parents = ArrayDeque<Location>()
    private var current = Location(rootUri, rootName.ifBlank { "Folder" })

    val currentUri: String get() = current.uri
    val canGoUp: Boolean get() = parents.isNotEmpty()

    val breadcrumb: String
        get() = (parents.toList() + current).joinToString(" / ") { it.name }

    fun list(): List<FolderEntry> = source.list(current.uri).sortedForDisplay()

    fun open(entry: FolderEntry): Boolean {
        if (!entry.isDirectory) return false
        parents.addLast(current)
        current = Location(entry.uri, entry.safeName)
        return true
    }

    fun goUp(): Boolean {
        if (parents.isEmpty()) return false
        current = parents.removeLast()
        return true
    }
}
