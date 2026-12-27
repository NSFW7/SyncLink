package com.synclink.android.transfers

import android.content.Context
import android.net.Uri
import com.synclink.android.folders.FolderRecord
import com.synclink.android.net.DesktopFile
import com.synclink.android.net.DesktopPair
import com.synclink.android.net.PeerClient
import com.synclink.android.net.PeerTransferException
import com.synclink.android.net.TransferCancelledException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.mapNotNull
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

class TransferService(
    context: Context,
    private val peerProvider: () -> PeerClient?,
    private val onConnectionLost: () -> Unit = {}
) {
    private val appContext = context.applicationContext
    private val store = AndroidTransferStore(appContext)
    private val lock = Any()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val cancelRequested = ConcurrentHashMap.newKeySet<String>()
    private val lastPersistAt = mutableMapOf<String, Long>()
    private var workerJob: Job? = null

    @Volatile
    private var syncSessionActive = false

    fun beginSyncSession() {
        syncSessionActive = true
    }

    fun endSyncSession() {
        syncSessionActive = false
    }

    private var recordsList: List<TransferRecord> = store.load().map { record ->
        if (record.state.isActive) {
            record.copy(
                state = TransferState.INTERRUPTED,
                errorMessage = "Interrupted before the app finished the transfer. Retry to resume where safe.",
                updatedAt = System.currentTimeMillis()
            )
        } else {
            record
        }
    }

    private val _transfers = MutableStateFlow(recordsList)
    val transfers: StateFlow<List<TransferRecord>> = _transfers.asStateFlow()

    init {
        synchronized(lock) {
            persistLocked(force = true)
        }
    }

    fun shutdown() {
        workerJob?.cancel()
        scope.cancel()
    }

    private fun persistLocked(force: Boolean = false, recordId: String? = null) {
        val now = System.currentTimeMillis()
        if (!force && recordId != null) {
            val last = lastPersistAt[recordId] ?: 0L
            if (now - last < 1_000L) return
            lastPersistAt[recordId] = now
        }
        store.save(recordsList)
    }

    private fun updateRecord(id: String, transform: (TransferRecord) -> TransferRecord): TransferRecord? {
        synchronized(lock) {
            val index = recordsList.indexOfFirst { it.id == id }
            if (index < 0) return null
            val updated = transform(recordsList[index])
            recordsList = recordsList.toMutableList().apply { set(index, updated) }
            _transfers.value = recordsList
            persistLocked(force = updated.state != TransferState.TRANSFERRING, recordId = id)
            return updated
        }
    }

    private fun addRecord(record: TransferRecord) {
        synchronized(lock) {
            recordsList = (listOf(record) + recordsList).take(50)
            _transfers.value = recordsList
            persistLocked(force = true)
        }
        ensureWorker()
    }

    private fun peerOrNull(): PeerClient? = peerProvider()?.takeIf { it.isConnected }

    private fun requireIdlePeer(): PeerClient {
        val peer = peerOrNull() ?: throw PeerTransferException("Connect to the desktop first")
        if (syncSessionActive) throw PeerTransferException("A folder sync is running")
        val busy = synchronized(lock) { recordsList.any { it.state.isActive } }
        if (busy) throw PeerTransferException("Wait for the current transfer to finish")
        return peer
    }

    /** Wait until one record leaves the active states (queued..verifying). */
    suspend fun awaitTransfer(id: String): TransferRecord = transfers
        .mapNotNull { records -> records.firstOrNull { it.id == id } }
        .first { !it.state.isActive }

    /** Queue an upload that a sync plan approved (path relative to the SAF tree). */
    suspend fun enqueueSyncUpload(
        pair: DesktopPair,
        folder: FolderRecord,
        relPath: String
    ): TransferRecord = withContext(Dispatchers.IO) {
        if (peerOrNull() == null) throw PeerTransferException("Connect to the desktop first")
        val document = AndroidTransferFiles.findInTree(appContext, folder.treeUri, relPath)
            ?: throw PeerTransferException("The file is no longer available on the phone.")
        if (document.isDirectory) throw PeerTransferException("That path is a folder.")
        val size = document.length()
        val record = TransferRecord(
            id = UUID.randomUUID().toString().replace("-", ""),
            direction = TransferDirection.UPLOAD,
            fileName = relPath.substringAfterLast('/'),
            pairId = pair.id,
            pairName = pair.name,
            relPath = relPath,
            sizeBytes = if (size < 0L) 0L else size,
            sourceUri = document.uri.toString(),
            replaceConfirmed = true,
            state = TransferState.QUEUED
        )
        addRecord(record)
        record
    }

    /** Queue a download into the matching nested SAF folder. */
    suspend fun enqueueSyncDownload(
        pair: DesktopPair,
        file: DesktopFile,
        folder: FolderRecord,
        relPath: String
    ): TransferRecord = withContext(Dispatchers.IO) {
        if (peerOrNull() == null) throw PeerTransferException("Connect to the desktop first")
        val parentRel = relPath.substringBeforeLast('/', "")
        val parent = AndroidTransferFiles.ensureDirectory(appContext, folder.treeUri, parentRel)
        val record = TransferRecord(
            id = UUID.randomUUID().toString().replace("-", ""),
            direction = TransferDirection.DOWNLOAD,
            fileName = relPath.substringAfterLast('/'),
            pairId = pair.id,
            pairName = pair.name,
            relPath = relPath,
            sizeBytes = file.sizeBytes,
            expectedSha256 = file.sha256,
            destinationFolderUri = parent.uri.toString(),
            destinationTreeUri = folder.treeUri,
            destinationFolderName = folder.displayName,
            replaceConfirmed = true,
            state = TransferState.QUEUED
        )
        addRecord(record)
        record
    }

    suspend fun listPairs(): List<DesktopPair> = withContext(Dispatchers.IO) {
        requireIdlePeer().listPairs()
    }

    suspend fun inventory(pairId: String): List<DesktopFile> = withContext(Dispatchers.IO) {
        requireIdlePeer().inventory(pairId)
    }

    suspend fun uploadFileName(uri: Uri): String? = withContext(Dispatchers.IO) {
        TransferSanitizer.sanitizeFileName(AndroidTransferFiles.displayName(appContext, uri))
    }

    suspend fun destinationHasFile(folder: FolderRecord, fileName: String): Boolean =
        withContext(Dispatchers.IO) {
            AndroidTransferFiles.childExists(appContext, folder.treeUri, fileName)
        }

    suspend fun enqueueUploads(
        uris: List<Uri>,
        pair: DesktopPair,
        replaceNames: Set<String>
    ): List<TransferRecord> = withContext(Dispatchers.IO) {
        if (syncSessionActive) throw PeerTransferException("A folder sync is running")
        val created = mutableListOf<TransferRecord>()
        val now = System.currentTimeMillis()
        uris.forEach { uri ->
            val rawName = AndroidTransferFiles.displayName(appContext, uri) ?: "file"
            val safeName = TransferSanitizer.sanitizeFileName(rawName)
            val id = UUID.randomUUID().toString().replace("-", "")
            if (safeName == null) {
                val failed = TransferRecord(
                    id = id,
                    direction = TransferDirection.UPLOAD,
                    fileName = rawName,
                    pairId = pair.id,
                    pairName = pair.name,
                    relPath = rawName,
                    sourceUri = uri.toString(),
                    state = TransferState.FAILED,
                    errorMessage = "That file name cannot be transferred safely.",
                    createdAt = now,
                    updatedAt = now
                )
                synchronized(lock) {
                    recordsList = (listOf(failed) + recordsList).take(50)
                    _transfers.value = recordsList
                    persistLocked(force = true)
                }
                created += failed
                return@forEach
            }
            val size = AndroidTransferFiles.sizeBytes(appContext, uri)
            val record = TransferRecord(
                id = id,
                direction = TransferDirection.UPLOAD,
                fileName = safeName,
                pairId = pair.id,
                pairName = pair.name,
                relPath = safeName,
                sizeBytes = if (size < 0L) 0L else size,
                expectedSha256 = "",
                sourceUri = uri.toString(),
                replaceConfirmed = safeName in replaceNames,
                state = if (size < 0L) TransferState.FAILED else TransferState.QUEUED,
                errorMessage = if (size < 0L) "Could not determine the selected file size." else null,
                createdAt = now,
                updatedAt = now
            )
            synchronized(lock) {
                recordsList = (listOf(record) + recordsList).take(50)
                _transfers.value = recordsList
                persistLocked(force = true)
            }
            created += record
        }
        synchronized(lock) {
            val byId = recordsList.associateBy { it.id }
            val orderedCreated = created.mapNotNull { byId[it.id] }
            val rest = recordsList.filterNot { record -> created.any { it.id == record.id } }
            recordsList = orderedCreated + rest
            _transfers.value = recordsList
            persistLocked(force = true)
        }
        created
    }.also {
        if (it.any { record -> record.state == TransferState.QUEUED }) ensureWorker()
    }

    suspend fun enqueueDownload(
        pair: DesktopPair,
        file: DesktopFile,
        destination: FolderRecord,
        replaceConfirmed: Boolean
    ): TransferRecord? = withContext(Dispatchers.IO) {
        if (syncSessionActive) throw PeerTransferException("A folder sync is running")
        val destName = TransferSanitizer.destinationFileName(file.relPath) ?: return@withContext null
        val record = TransferRecord(
            id = UUID.randomUUID().toString().replace("-", ""),
            direction = TransferDirection.DOWNLOAD,
            fileName = destName,
            pairId = pair.id,
            pairName = pair.name,
            relPath = file.relPath,
            sizeBytes = file.sizeBytes,
            expectedSha256 = file.sha256,
            destinationFolderUri = destination.treeUri,
            destinationTreeUri = destination.treeUri,
            destinationFolderName = destination.displayName,
            replaceConfirmed = replaceConfirmed,
            state = TransferState.QUEUED
        )
        synchronized(lock) {
            recordsList = (listOf(record) + recordsList).take(50)
            _transfers.value = recordsList
            persistLocked(force = true)
        }
        record
    }.also { if (it != null) ensureWorker() }

    fun cancel(id: String) {
        var queuedCancelled = false
        synchronized(lock) {
            val index = recordsList.indexOfFirst { it.id == id }
            if (index >= 0 && recordsList[index].state == TransferState.QUEUED) {
                val updated = recordsList[index].copy(
                    state = TransferState.CANCELLED,
                    errorMessage = "Cancelled before it started.",
                    updatedAt = System.currentTimeMillis()
                )
                recordsList = recordsList.toMutableList().apply { set(index, updated) }
                _transfers.value = recordsList
                persistLocked(force = true)
                queuedCancelled = true
            }
        }
        if (!queuedCancelled) {
            cancelRequested += id
        }
    }

    fun retry(id: String) {
        val updated = updateRecord(id) { record ->
            if (!record.canRetry) {
                record
            } else {
                cancelRequested.remove(id)
                record.copy(
                    state = TransferState.QUEUED,
                    errorMessage = null,
                    transferredBytes = if (record.direction == TransferDirection.UPLOAD) 0L else record.transferredBytes,
                    updatedAt = System.currentTimeMillis()
                )
            }
        }
        if (updated?.state == TransferState.QUEUED) ensureWorker()
    }

    fun clearFinished() {
        if (syncSessionActive) return
        val cancelledTemps = mutableListOf<String>()
        synchronized(lock) {
            val removed = recordsList.filter {
                it.state == TransferState.COMPLETED || it.state == TransferState.CANCELLED
            }
            removed.mapNotNullTo(cancelledTemps) { record ->
                record.tempUri.takeIf {
                    record.direction == TransferDirection.DOWNLOAD && record.state == TransferState.CANCELLED
                }
            }
            recordsList = recordsList.filterNot {
                it.state == TransferState.COMPLETED || it.state == TransferState.CANCELLED
            }
            _transfers.value = recordsList
            persistLocked(force = true)
        }
        if (cancelledTemps.isNotEmpty()) {
            scope.launch(Dispatchers.IO) {
                cancelledTemps.forEach { AndroidTransferFiles.deleteDocument(appContext, it) }
            }
        }
    }

    private fun ensureWorker() {
        val shouldStart = synchronized(lock) {
            recordsList.any { it.state == TransferState.QUEUED }
        }
        if (!shouldStart) return
        if (workerJob?.isActive == true) return
        workerJob = scope.launch {
            processQueue()
        }
    }

    private suspend fun processQueue() {
        while (true) {
            val next = synchronized(lock) {
                recordsList.firstOrNull { it.state == TransferState.QUEUED }
            } ?: break
            if (cancelRequested.contains(next.id)) {
                cancelRequested.remove(next.id)
                updateRecord(next.id) {
                    it.withState(TransferState.CANCELLED, "Cancelled before it started.")
                }
                continue
            }
            when (next.direction) {
                TransferDirection.UPLOAD -> runUpload(next)
                TransferDirection.DOWNLOAD -> runDownload(next)
            }
        }
    }

    private fun failRecord(record: TransferRecord, message: String, interrupted: Boolean) {
        val peerAlive = peerProvider()?.isConnected == true
        val newState = if (interrupted || !peerAlive) TransferState.INTERRUPTED else TransferState.FAILED
        updateRecord(record.id) {
            it.copy(state = newState, errorMessage = message, updatedAt = System.currentTimeMillis())
        }
        if (newState == TransferState.INTERRUPTED) onConnectionLost()
    }

    private suspend fun runUpload(initial: TransferRecord) {
        val peer = peerOrNull()
        if (peer == null) {
            updateRecord(initial.id) {
                it.withState(TransferState.FAILED, "Connect to the desktop first, then retry.")
            }
            return
        }
        val sourceUriText = initial.sourceUri
        if (sourceUriText.isNullOrBlank()) {
            updateRecord(initial.id) { it.withState(TransferState.FAILED, "Selected file is no longer available.") }
            return
        }
        val sourceUri = Uri.parse(sourceUriText)
        try {
            updateRecord(initial.id) { it.withState(TransferState.VERIFYING) }
            val size = AndroidTransferFiles.sizeBytes(appContext, sourceUri)
            if (size < 0L) {
                updateRecord(initial.id) { it.withState(TransferState.FAILED, "Could not read the selected file.") }
                return
            }
            val hash = AndroidTransferFiles.hashUri(appContext, sourceUri)
            updateRecord(initial.id) {
                it.copy(sizeBytes = size, expectedSha256 = hash, transferredBytes = 0L)
            }

            val current = synchronized(lock) { recordsList.firstOrNull { it.id == initial.id } } ?: initial
            if (!current.replaceConfirmed) {
                val files = peer.inventory(current.pairId)
                val existing = files.firstOrNull { it.relPath == current.relPath }
                if (existing != null) {
                    if (existing.sha256.equals(hash, ignoreCase = true)) {
                        updateRecord(initial.id) {
                            it.copy(
                                state = TransferState.COMPLETED,
                                transferredBytes = size,
                                errorMessage = null,
                                updatedAt = System.currentTimeMillis()
                            )
                        }
                        return
                    }
                    updateRecord(initial.id) {
                        it.withState(
                            TransferState.FAILED,
                            "A file with this name already exists on the desktop. Upload again and confirm replacement to overwrite it."
                        )
                    }
                    return
                }
            }

            AndroidTransferFiles.openInput(appContext, sourceUri).use { input ->
                peer.uploadStream(
                    pairId = current.pairId,
                    relPath = current.relPath,
                    sizeBytes = size,
                    sha256 = hash,
                    transferId = current.id,
                    input = input,
                    onProgress = { sent ->
                        updateRecord(current.id) { record ->
                            record.copy(
                                state = if (record.state == TransferState.VERIFYING) TransferState.TRANSFERRING else record.state,
                                transferredBytes = sent,
                                updatedAt = System.currentTimeMillis()
                            )
                        }
                    },
                    onStage = { stage ->
                        updateRecord(current.id) { record ->
                            record.copy(state = stage, updatedAt = System.currentTimeMillis())
                        }
                    },
                    isCancelled = { cancelRequested.contains(current.id) }
                )
            }
            cancelRequested.remove(initial.id)
            updateRecord(initial.id) {
                it.copy(
                    state = TransferState.COMPLETED,
                    transferredBytes = size,
                    errorMessage = null,
                    updatedAt = System.currentTimeMillis()
                )
            }
        } catch (_: TransferCancelledException) {
            cancelRequested.remove(initial.id)
            updateRecord(initial.id) { it.withState(TransferState.CANCELLED, "Cancelled.") }
        } catch (exc: PeerTransferException) {
            cancelRequested.remove(initial.id)
            val lost = !peer.isConnected || exc.message?.contains("connection lost", ignoreCase = true) == true
            failRecord(initial, exc.message ?: "Upload failed.", interrupted = lost)
        } catch (exc: Exception) {
            cancelRequested.remove(initial.id)
            failRecord(
                initial,
                exc.message?.takeIf { it.isNotBlank() } ?: exc.javaClass.simpleName,
                interrupted = !peer.isConnected
            )
        }
    }

    private suspend fun runDownload(initial: TransferRecord) {
        val peer = peerOrNull()
        if (peer == null) {
            updateRecord(initial.id) {
                it.withState(TransferState.FAILED, "Connect to the desktop first, then retry.")
            }
            return
        }
        val folderUri = initial.destinationFolderUri
        val treeUri = initial.destinationTreeUri
            ?: AndroidTransferFiles.grantedTreeUriFor(appContext, initial.destinationFolderUri.orEmpty())
            ?: initial.destinationFolderUri
        if (folderUri.isNullOrBlank() || treeUri.isNullOrBlank()) {
            updateRecord(initial.id) { it.withState(TransferState.FAILED, "Choose a download folder first.") }
            return
        }
        try {
            updateRecord(initial.id) { it.withState(TransferState.CONNECTING) }
            if (!AndroidTransferFiles.hasPersistedReadWrite(appContext, treeUri)) {
                updateRecord(initial.id) {
                    it.withState(
                        TransferState.FAILED,
                        "Destination folder access is missing. Remove and re-add the folder to grant read and write access."
                    )
                }
                return
            }
            val destName = TransferSanitizer.destinationFileName(initial.relPath)
            if (destName == null) {
                updateRecord(initial.id) { it.withState(TransferState.FAILED, "Desktop file name cannot be used safely.") }
                return
            }
            val current = synchronized(lock) { recordsList.firstOrNull { it.id == initial.id } } ?: initial
            val parentRel = current.relPath.substringBeforeLast('/', "")
            val targetFolder = try {
                AndroidTransferFiles.ensureDirectory(appContext, treeUri, parentRel)
            } catch (e: SecurityException) {
                updateRecord(initial.id) {
                    it.withState(TransferState.FAILED, e.message ?: "Destination folder access is missing.")
                }
                return
            } catch (e: Exception) {
                updateRecord(initial.id) {
                    it.withState(TransferState.FAILED, "Destination folder is unavailable: ${e.message ?: "unknown error"}")
                }
                return
            }
            if (!current.replaceConfirmed &&
                AndroidTransferFiles.childExistsIn(targetFolder, destName)
            ) {
                updateRecord(initial.id) {
                    it.withState(
                        TransferState.FAILED,
                        "A file with this name already exists in the chosen folder. Download again and confirm replacement to overwrite it."
                    )
                }
                return
            }

            var tempDocument = current.tempUri?.let { AndroidTransferFiles.documentFromUri(appContext, it) }
            var offset = AndroidTransferFiles.documentLength(tempDocument)
            val resolvedTemp: androidx.documentfile.provider.DocumentFile = if (tempDocument == null || offset < 0L || offset > current.sizeBytes) {
                val created = try {
                    AndroidTransferFiles.createOrFindTempIn(targetFolder, current.id)
                } catch (e: Exception) {
                    updateRecord(initial.id) {
                        it.withState(TransferState.FAILED, "Could not create a temporary file in the destination folder: ${e.message ?: "provider error"}")
                    }
                    return
                }
                offset = AndroidTransferFiles.documentLength(created).coerceIn(0L, current.sizeBytes)
                created
            } else {
                tempDocument
            }
            val tempUri = resolvedTemp.uri.toString()
            updateRecord(initial.id) {
                it.copy(tempUri = tempUri, transferredBytes = offset, updatedAt = System.currentTimeMillis())
            }

            val digest: String
            val output = AndroidTransferFiles.openForWrite(appContext, resolvedTemp, append = offset > 0L)
            try {
                digest = peer.downloadStream(
                    pairId = current.pairId,
                    relPath = current.relPath,
                    expectedSha256 = current.expectedSha256,
                    expectedSizeBytes = current.sizeBytes,
                    transferId = current.id,
                    offset = offset,
                    output = output,
                    onProgress = { received ->
                        updateRecord(current.id) { record ->
                            record.copy(transferredBytes = received, updatedAt = System.currentTimeMillis())
                        }
                    },
                    onStage = { stage ->
                        updateRecord(current.id) { record ->
                            record.copy(state = stage, updatedAt = System.currentTimeMillis())
                        }
                    },
                    isCancelled = { cancelRequested.contains(current.id) }
                )
            } finally {
                output.close()
            }

            updateRecord(initial.id) { it.withState(TransferState.VERIFYING) }
            val actualLength = AndroidTransferFiles.documentLength(
                AndroidTransferFiles.documentFromUri(appContext, tempUri)
            )
            val actualHash = AndroidTransferFiles.hashUri(appContext, Uri.parse(tempUri))
            val expected = current.expectedSha256.lowercase()
            if (actualLength != current.sizeBytes ||
                actualHash != expected ||
                !digest.equals(expected, ignoreCase = true)
            ) {
                AndroidTransferFiles.deleteDocument(appContext, tempUri)
                updateRecord(initial.id) {
                    it.copy(
                        state = TransferState.FAILED,
                        tempUri = null,
                        errorMessage = "Downloaded file failed SHA-256 verification and was discarded.",
                        updatedAt = System.currentTimeMillis()
                    )
                }
                return
            }

            if (!AndroidTransferFiles.publishDownloadIn(appContext, tempUri, targetFolder, destName, current.replaceConfirmed)) {
                updateRecord(initial.id) {
                    it.withState(TransferState.FAILED, "Could not save the completed file in the chosen folder.")
                }
                return
            }
            cancelRequested.remove(initial.id)
            updateRecord(initial.id) {
                it.copy(
                    state = TransferState.COMPLETED,
                    transferredBytes = current.sizeBytes,
                    tempUri = null,
                    errorMessage = null,
                    updatedAt = System.currentTimeMillis()
                )
            }
        } catch (_: TransferCancelledException) {
            cancelRequested.remove(initial.id)
            updateRecord(initial.id) { it.withState(TransferState.CANCELLED, "Cancelled. The partial file can be resumed.") }
            if (!peer.isConnected) onConnectionLost()
        } catch (exc: PeerTransferException) {
            cancelRequested.remove(initial.id)
            val message = exc.message ?: "Download failed."
            if (message.contains("SHA-256", ignoreCase = true) || message.contains("hash", ignoreCase = true)) {
                val tempUri = synchronized(lock) {
                    recordsList.firstOrNull { it.id == initial.id }?.tempUri
                }
                AndroidTransferFiles.deleteDocument(appContext, tempUri)
                updateRecord(initial.id) {
                    it.copy(
                        state = TransferState.FAILED,
                        tempUri = null,
                        errorMessage = "Downloaded file failed integrity verification and was discarded.",
                        updatedAt = System.currentTimeMillis()
                    )
                }
            } else {
                val lost = !peer.isConnected || message.contains("connection lost", ignoreCase = true)
                failRecord(initial, message, interrupted = lost)
            }
        } catch (exc: Exception) {
            cancelRequested.remove(initial.id)
            failRecord(
                initial,
                exc.message?.takeIf { it.isNotBlank() } ?: exc.javaClass.simpleName,
                interrupted = !peer.isConnected
            )
        }
    }
}
