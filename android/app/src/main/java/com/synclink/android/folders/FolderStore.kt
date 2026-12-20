package com.synclink.android.folders

interface FolderStore {
    fun load(): List<FolderRecord>
    fun save(records: List<FolderRecord>)
}

interface FolderPermissionChecker {
    fun status(treeUri: String): FolderPermission
    fun release(treeUri: String)
}
