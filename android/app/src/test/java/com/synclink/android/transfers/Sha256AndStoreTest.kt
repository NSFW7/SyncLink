package com.synclink.android.transfers

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream

class Sha256AndStoreTest {

    @Test
    fun hashesKnownStreams() {
        assertEquals(
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            Sha256.hashStream(ByteArrayInputStream(ByteArray(0)))
        )
        assertEquals(
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            Sha256.hashStream(ByteArrayInputStream("abc".toByteArray(Charsets.UTF_8)))
        )
    }

    @Test
    fun hashStreamReportsProgressAndHandlesSmallBuffers() {
        val seen = mutableListOf<Long>()
        val hash = Sha256.hashStream(
            ByteArrayInputStream("abcdef".toByteArray(Charsets.UTF_8)),
            bufferSize = 2
        ) { seen += it }

        assertEquals(64, hash.length)
        assertEquals(listOf(2L, 4L, 6L), seen)
    }

    @Test
    fun recordJsonRoundTrips() {
        val records = listOf(
            TransferRecord(
                id = "abc123",
                direction = TransferDirection.UPLOAD,
                fileName = "notes.txt",
                pairId = "pair-1",
                pairName = "Shared",
                relPath = "notes.txt",
                sizeBytes = 42L,
                transferredBytes = 10L,
                expectedSha256 = "a".repeat(64),
                sourceUri = "content://media/1",
                state = TransferState.INTERRUPTED,
                errorMessage = "connection lost",
                createdAt = 100L,
                updatedAt = 200L
            ),
            TransferRecord(
                id = "def456",
                direction = TransferDirection.DOWNLOAD,
                fileName = "photo.jpg",
                pairId = "pair-1",
                pairName = "Shared",
                relPath = "DCIM/photo.jpg",
                sizeBytes = 99L,
                transferredBytes = 99L,
                expectedSha256 = "b".repeat(64),
                destinationFolderUri = "content://tree/demo/document/demo%2FDCIM",
                destinationTreeUri = "content://tree/demo",
                destinationFolderName = "Demo",
                tempUri = null,
                replaceConfirmed = true,
                state = TransferState.COMPLETED,
                createdAt = 300L,
                updatedAt = 400L
            )
        )

        assertEquals(records, TransferRecordJson.decode(TransferRecordJson.encode(records)))
    }

    @Test
    fun recordJsonRejectsMalformedInput() {
        assertTrue(TransferRecordJson.decode(null).isEmpty())
        assertTrue(TransferRecordJson.decode("").isEmpty())
        assertTrue(TransferRecordJson.decode("not json").isEmpty())
        assertTrue(TransferRecordJson.decode("[]").isEmpty())
    }

    @Test
    fun recordJsonBackwardCompatWithoutDestinationTreeUri() {
        val json = """[{"id":"x","direction":"DOWNLOAD","fileName":"a.txt","pairId":"p","relPath":"a.txt","sizeBytes":1,"transferredBytes":0,"expectedSha256":"","destinationFolderUri":"content://tree/demo","destinationFolderName":"Demo","state":"FAILED","createdAt":1,"updatedAt":2}]"""
        val records = TransferRecordJson.decode(json)
        assertEquals(1, records.size)
        assertEquals("content://tree/demo", records[0].destinationFolderUri)
        assertEquals(null, records[0].destinationTreeUri)
    }
}
