package com.synclink.android.sync

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

/** The Android folder bound to one desktop folder pair. */
data class SyncBinding(
    val folderId: String,
    val pairId: String,
    val pairName: String
)

class SyncIndexStore(context: Context) :
    SQLiteOpenHelper(context.applicationContext, DB_NAME, null, DB_VERSION) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE entries (" +
                "folder_id TEXT NOT NULL, peer_id TEXT NOT NULL, rel_path TEXT NOT NULL, " +
                "size INTEGER NOT NULL, mtime_ms INTEGER NOT NULL, sha256 TEXT NOT NULL, " +
                "PRIMARY KEY (folder_id, peer_id, rel_path))"
        )
        db.execSQL(
            "CREATE TABLE binding (" +
                "id INTEGER PRIMARY KEY CHECK (id = 1), folder_id TEXT NOT NULL, " +
                "pair_id TEXT NOT NULL, pair_name TEXT NOT NULL)"
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    fun load(folderId: String, peerId: String): Map<String, SyncIndexEntry> {
        val result = mutableMapOf<String, SyncIndexEntry>()
        readableDatabase.query(
            "entries",
            arrayOf("rel_path", "size", "mtime_ms", "sha256"),
            "folder_id = ? AND peer_id = ?",
            arrayOf(folderId, peerId),
            null,
            null,
            "rel_path"
        ).use { cursor ->
            while (cursor.moveToNext()) {
                val relPath = cursor.getString(0)
                result[relPath] = SyncIndexEntry(
                    relPath = relPath,
                    sizeBytes = cursor.getLong(1),
                    mtimeMs = cursor.getLong(2),
                    sha256 = cursor.getString(3)
                )
            }
        }
        return result
    }

    fun save(folderId: String, peerId: String, entries: Collection<SyncIndexEntry>) {
        if (entries.isEmpty()) return
        val db = writableDatabase
        db.beginTransaction()
        try {
            entries.forEach { entry ->
                val values = ContentValues().apply {
                    put("folder_id", folderId)
                    put("peer_id", peerId)
                    put("rel_path", entry.relPath)
                    put("size", entry.sizeBytes)
                    put("mtime_ms", entry.mtimeMs)
                    put("sha256", entry.sha256)
                }
                db.insertWithOnConflict("entries", null, values, SQLiteDatabase.CONFLICT_REPLACE)
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun remove(folderId: String, peerId: String, relPaths: Collection<String>) {
        if (relPaths.isEmpty()) return
        val placeholders = relPaths.joinToString(",") { "?" }
        writableDatabase.delete(
            "entries",
            "folder_id = ? AND peer_id = ? AND rel_path IN ($placeholders)",
            arrayOf(folderId, peerId, *relPaths.toTypedArray())
        )
    }

    fun loadBinding(): SyncBinding? {
        readableDatabase.query(
            "binding",
            arrayOf("folder_id", "pair_id", "pair_name"),
            null,
            null,
            null,
            null,
            null
        ).use { cursor ->
            if (!cursor.moveToFirst()) return null
            return SyncBinding(cursor.getString(0), cursor.getString(1), cursor.getString(2))
        }
    }

    fun saveBinding(binding: SyncBinding) {
        val values = ContentValues().apply {
            put("id", 1)
            put("folder_id", binding.folderId)
            put("pair_id", binding.pairId)
            put("pair_name", binding.pairName)
        }
        writableDatabase.insertWithOnConflict(
            "binding", null, values, SQLiteDatabase.CONFLICT_REPLACE
        )
    }

    fun clearBinding() {
        writableDatabase.delete("binding", null, null)
    }

    companion object {
        private const val DB_NAME = "synclink_sync.db"
        private const val DB_VERSION = 1
    }
}
