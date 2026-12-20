package com.synclink.android.transfers

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TransferModelsTest {

    @Test
    fun progressPercentClampsAndHandlesEmptyFiles() {
        assertEquals(0, progressPercentFor(0, 100, TransferState.TRANSFERRING))
        assertEquals(25, progressPercentFor(25, 100, TransferState.TRANSFERRING))
        assertEquals(100, progressPercentFor(150, 100, TransferState.TRANSFERRING))
        assertEquals(0, progressPercentFor(10, 0, TransferState.QUEUED))
        assertEquals(100, progressPercentFor(0, 0, TransferState.COMPLETED))
    }

    @Test
    fun speedCalculationRequiresPositiveElapsedTime() {
        assertEquals(0L, transferSpeedBytesPerSecond(0, 2_000))
        assertEquals(0L, transferSpeedBytesPerSecond(5_000, 0))
        assertEquals(2_500L, transferSpeedBytesPerSecond(5_000, 2_000))
    }

    @Test
    fun recordExposesCancelAndRetryStates() {
        val base = TransferRecord(
            id = "t1",
            direction = TransferDirection.UPLOAD,
            fileName = "a.txt",
            pairId = "pair",
            sizeBytes = 100
        )
        assertTrue(base.copy(state = TransferState.QUEUED).canCancel)
        assertTrue(base.copy(state = TransferState.TRANSFERRING).canCancel)
        assertFalse(base.copy(state = TransferState.COMPLETED).canCancel)
        assertFalse(base.copy(state = TransferState.COMPLETED).canRetry)
        assertTrue(base.copy(state = TransferState.FAILED).canRetry)
        assertTrue(base.copy(state = TransferState.INTERRUPTED).canRetry)
        assertTrue(base.copy(state = TransferState.CANCELLED).canRetry)
    }

    @Test
    fun recordProgressUpdatesTransferredBytes() {
        val record = TransferRecord(
            id = "t1",
            direction = TransferDirection.DOWNLOAD,
            fileName = "a.txt",
            pairId = "pair",
            sizeBytes = 100,
            createdAt = 10L,
            updatedAt = 10L
        )

        val updated = record.withProgress(40, TransferState.TRANSFERRING)

        assertEquals(40L, updated.transferredBytes)
        assertEquals(40, updated.progressPercent)
        assertEquals(TransferState.TRANSFERRING, updated.state)
    }

    @Test
    fun unknownStateFallsBackToQueued() {
        assertEquals(TransferState.QUEUED, TransferState.fromStorage(null))
        assertEquals(TransferState.QUEUED, TransferState.fromStorage("bogus"))
        assertEquals(TransferState.INTERRUPTED, TransferState.fromStorage("INTERRUPTED"))
    }

    @Test
    fun sanitizerAcceptsOrdinaryFileNames() {
        assertEquals("hello.txt", TransferSanitizer.sanitizeFileName("hello.txt"))
        assertEquals("hello.txt", TransferSanitizer.sanitizeFileName("  hello.txt  "))
        assertEquals("archive-2026.bin", TransferSanitizer.sanitizeFileName("archive-2026.bin"))
        assertEquals("file.txt", TransferSanitizer.destinationFileName("sub/dir/file.txt"))
    }

    @Test
    fun sanitizerRejectsTraversalAndControlCharacters() {
        assertNull(TransferSanitizer.sanitizeFileName(null))
        assertNull(TransferSanitizer.sanitizeFileName(""))
        assertNull(TransferSanitizer.sanitizeFileName("."))
        assertNull(TransferSanitizer.sanitizeFileName(".."))
        assertNull(TransferSanitizer.sanitizeFileName("a/b.txt"))
        assertNull(TransferSanitizer.sanitizeFileName("a\\b.txt"))
        assertNull(TransferSanitizer.sanitizeFileName("a..b.txt"))
        assertNull(TransferSanitizer.sanitizeFileName("file."))
        assertNull(TransferSanitizer.destinationFileName("../file.txt"))
        assertNull(TransferSanitizer.destinationFileName("/absolute/file.txt"))
        assertNull(TransferSanitizer.destinationFileName("sub/../file.txt"))
        assertNull(TransferSanitizer.destinationFileName(".synclink/incoming/file.txt"))
    }

    @Test
    fun relativePathValidationRejectsEscapes() {
        assertTrue(TransferSanitizer.isSafeRelativePath("folder/file.txt"))
        assertFalse(TransferSanitizer.isSafeRelativePath(""))
        assertFalse(TransferSanitizer.isSafeRelativePath("../file.txt"))
        assertFalse(TransferSanitizer.isSafeRelativePath("/file.txt"))
        assertFalse(TransferSanitizer.isSafeRelativePath("folder//file.txt"))
        assertFalse(TransferSanitizer.isSafeRelativePath("folder\\file.txt"))
        assertFalse(TransferSanitizer.isSafeRelativePath(".synclink/file.txt"))
    }

    @Test
    fun validatesTransferIdsAndHashes() {
        assertTrue(TransferSanitizer.isValidTransferId("0123456789abcdef0123456789abcdef"))
        assertTrue(TransferSanitizer.isValidTransferId("transfer-1_ok"))
        assertFalse(TransferSanitizer.isValidTransferId(""))
        assertFalse(TransferSanitizer.isValidTransferId("../bad"))
        assertFalse(TransferSanitizer.isValidTransferId("a".repeat(129)))
        assertEquals(".synclink-part-abc123.bin", TransferSanitizer.tempFileName("abc123"))
        assertNull(TransferSanitizer.tempFileName("../bad"))

        assertTrue(TransferSanitizer.isValidSha256("a".repeat(64)))
        assertTrue(TransferSanitizer.isValidSha256("A".repeat(64)))
        assertFalse(TransferSanitizer.isValidSha256("a".repeat(63)))
        assertFalse(TransferSanitizer.isValidSha256("g".repeat(64)))
    }
}
