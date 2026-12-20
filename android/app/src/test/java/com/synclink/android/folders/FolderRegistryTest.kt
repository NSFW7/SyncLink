package com.synclink.android.folders

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FolderRegistryTest {

    private class FakeStore(initial: List<FolderRecord> = emptyList()) : FolderStore {
        var records: List<FolderRecord> = initial.toList()
            private set

        override fun load(): List<FolderRecord> = records

        override fun save(records: List<FolderRecord>) {
            this.records = records.toList()
        }
    }

    private class FakePermissions : FolderPermissionChecker {
        val statuses = mutableMapOf<String, FolderPermission>()
        val released = mutableListOf<String>()

        override fun status(treeUri: String): FolderPermission =
            statuses[treeUri] ?: FolderPermission.GRANTED

        override fun release(treeUri: String) {
            released += treeUri
        }
    }

    private fun record(
        id: String,
        name: String,
        uri: String,
        registeredAt: Long = 0L,
        permission: FolderPermission = FolderPermission.GRANTED
    ) = FolderRecord(
        id = id,
        displayName = name,
        treeUri = uri,
        registeredAt = registeredAt,
        permission = permission
    )

    @Test
    fun registerAddsFolderAndPersistsIt() {
        val store = FakeStore()
        val permissions = FakePermissions()
        val registry = FolderRegistry(store, permissions)

        val result = registry.register(
            displayName = "  Demo  ",
            treeUri = " content://tree/demo ",
            now = 123L,
            id = "id-1"
        )

        val added = result as FolderRegistration.Added
        assertEquals("id-1", added.folder.id)
        assertEquals("Demo", added.folder.displayName)
        assertEquals("content://tree/demo", added.folder.treeUri)
        assertEquals(123L, added.folder.registeredAt)
        assertEquals(FolderPermission.GRANTED, added.folder.permission)
        assertEquals(listOf(added.folder), store.records)
    }

    @Test
    fun registerRejectsBlankTreeUri() {
        val store = FakeStore()
        val registry = FolderRegistry(store, FakePermissions())

        val result = registry.register("Demo", "   ")

        assertTrue(result is FolderRegistration.Rejected)
        assertTrue(store.records.isEmpty())
    }

    @Test
    fun registerRejectsFolderWithoutPermission() {
        val store = FakeStore()
        val permissions = FakePermissions().apply {
            statuses["content://tree/denied"] = FolderPermission.REVOKED
        }
        val registry = FolderRegistry(store, permissions)

        val result = registry.register("Denied", "content://tree/denied")

        assertTrue(result is FolderRegistration.Rejected)
        assertTrue(store.records.isEmpty())
    }

    @Test
    fun registerRefreshesDuplicatePermissionWithoutDuplicating() {
        val existing = record(
            id = "existing",
            name = "Old name",
            uri = "content://tree/demo",
            permission = FolderPermission.REVOKED
        )
        val store = FakeStore(listOf(existing))
        val permissions = FakePermissions().apply {
            statuses[existing.treeUri] = FolderPermission.GRANTED
        }
        val registry = FolderRegistry(store, permissions)

        val result = registry.register("New name", existing.treeUri)

        val duplicate = result as FolderRegistration.Duplicate
        assertEquals("existing", duplicate.folder.id)
        assertEquals("Old name", duplicate.folder.displayName)
        assertEquals(FolderPermission.GRANTED, duplicate.folder.permission)
        assertEquals(1, store.records.size)
        assertEquals(FolderPermission.GRANTED, store.records.single().permission)
    }

    @Test
    fun registerKeepsUnavailableFolderVisible() {
        val store = FakeStore()
        val permissions = FakePermissions().apply {
            statuses["content://tree/moved"] = FolderPermission.UNAVAILABLE
        }
        val registry = FolderRegistry(store, permissions)

        val result = registry.register("Moved", "content://tree/moved")

        val added = result as FolderRegistration.Added
        assertEquals(FolderPermission.UNAVAILABLE, added.folder.permission)
        assertFalse(added.folder.canBrowse)
    }

    @Test
    fun removeDeletesRecordAndReleasesReadPermission() {
        val first = record("one", "One", "content://tree/one")
        val second = record("two", "Two", "content://tree/two")
        val store = FakeStore(listOf(first, second))
        val permissions = FakePermissions()
        val registry = FolderRegistry(store, permissions)

        val removed = registry.remove("one")

        assertEquals(first, removed)
        assertEquals(listOf(second), store.records)
        assertEquals(listOf(first.treeUri), permissions.released)
    }

    @Test
    fun removeUnknownFolderDoesNothing() {
        val store = FakeStore(listOf(record("one", "One", "content://tree/one")))
        val permissions = FakePermissions()
        val registry = FolderRegistry(store, permissions)

        val removed = registry.remove("missing")

        assertNull(removed)
        assertEquals(1, store.records.size)
        assertTrue(permissions.released.isEmpty())
    }

    @Test
    fun loadDeduplicatesAndRefreshesPermissionStatus() {
        val older = record("older", "Older", "content://tree/shared", registeredAt = 1L)
        val duplicate = record("duplicate", "Duplicate", "content://tree/shared", registeredAt = 2L)
        val unique = record("unique", "Unique", "content://tree/unique", registeredAt = 3L)
        val store = FakeStore(listOf(older, duplicate, unique))
        val permissions = FakePermissions().apply {
            statuses["content://tree/shared"] = FolderPermission.UNAVAILABLE
            statuses["content://tree/unique"] = FolderPermission.GRANTED
        }
        val registry = FolderRegistry(store, permissions)

        val loaded = registry.load()

        assertEquals(listOf("older", "unique"), loaded.map { it.id })
        assertEquals(FolderPermission.UNAVAILABLE, loaded.first().permission)
        assertEquals(2, store.records.size)
        assertEquals(FolderPermission.UNAVAILABLE, store.records.first().permission)
    }

    @Test
    fun loadSortsByRegistrationTimeThenDisplayName() {
        val store = FakeStore(
            listOf(
                record("b", "Beta", "content://tree/b", registeredAt = 2L),
                record("a", "Zulu", "content://tree/a", registeredAt = 1L),
                record("c", "Alpha", "content://tree/c", registeredAt = 2L)
            )
        )
        val registry = FolderRegistry(store, FakePermissions())

        val loaded = registry.load()

        assertEquals(listOf("a", "c", "b"), loaded.map { it.id })
    }
}
