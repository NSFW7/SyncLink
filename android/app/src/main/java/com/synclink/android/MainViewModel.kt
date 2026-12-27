package com.synclink.android

import android.app.Application
import android.content.Context
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.synclink.android.crypto.IdentityStore
import com.synclink.android.folders.AndroidFolderChildrenSource
import com.synclink.android.folders.AndroidFolderNames
import com.synclink.android.folders.AndroidFolderPermissionChecker
import com.synclink.android.folders.AndroidFolderStore
import com.synclink.android.folders.FolderPermission
import com.synclink.android.folders.FolderRecord
import com.synclink.android.folders.FolderRegistration
import com.synclink.android.folders.FolderRegistry
import com.synclink.android.net.DesktopFile
import com.synclink.android.net.DesktopPair
import com.synclink.android.net.PeerClient
import com.synclink.android.protocol.DeviceInfo
import com.synclink.android.protocol.ProtocolConstants
import com.synclink.android.sync.AndroidFolderScanner
import com.synclink.android.sync.AndroidSyncEngine
import com.synclink.android.sync.PeerSyncTransport
import com.synclink.android.sync.SyncFileHasher
import com.synclink.android.sync.SyncIndexEntry
import com.synclink.android.sync.SyncIndexStore
import com.synclink.android.sync.SyncPreview
import com.synclink.android.sync.SyncTransferRunner
import com.synclink.android.sync.TransferOutcome
import com.synclink.android.sync.toManifestFile
import com.synclink.android.transfers.AndroidTransferFiles
import com.synclink.android.transfers.TransferRecord
import com.synclink.android.transfers.TransferService
import com.synclink.android.transfers.TransferState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

class MainViewModel(application: Application) : AndroidViewModel(application) {

    private val prefs = application.getSharedPreferences("synclink_ui", Context.MODE_PRIVATE)

    private val _uiState = MutableStateFlow(
        ConnectionUiState(
            status = ConnectionStatus.DISCONNECTED,
            detail = "Not connected.",
            serverPort = prefs.getInt(KEY_PORT, ProtocolConstants.DEFAULT_PORT)
        )
    )
    val uiState: StateFlow<ConnectionUiState> = _uiState.asStateFlow()

    private val _activity = MutableStateFlow<List<String>>(emptyList())
    val activity: StateFlow<List<String>> = _activity.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private val folderStore = AndroidFolderStore(application)
    private val folderPermissions = AndroidFolderPermissionChecker(application)
    private val folderRegistry = FolderRegistry(folderStore, folderPermissions)
    private val folderMutex = Mutex()

    private val _folders = MutableStateFlow<List<FolderRecord>>(emptyList())
    val folders: StateFlow<List<FolderRecord>> = _folders.asStateFlow()

    private val _foldersBusy = MutableStateFlow(true)
    val foldersBusy: StateFlow<Boolean> = _foldersBusy.asStateFlow()

    private val _folderEvents = MutableSharedFlow<String>(extraBufferCapacity = 8)
    val folderEvents: SharedFlow<String> = _folderEvents.asSharedFlow()

    private val syncIndexStore by lazy { SyncIndexStore(getApplication()) }

    private val _syncBusy = MutableStateFlow(false)
    val syncBusy: StateFlow<Boolean> = _syncBusy.asStateFlow()

    private val _syncEvents = MutableSharedFlow<SyncEvent>(extraBufferCapacity = 8)
    val syncEvents: SharedFlow<SyncEvent> = _syncEvents.asSharedFlow()

    private val transferService by lazy {
        TransferService(
            context = getApplication(),
            peerProvider = { activeClient },
            onConnectionLost = { handleConnectionLostDuringTransfer() }
        )
    }
    val transfers: StateFlow<List<TransferRecord>> get() = transferService.transfers

    init {
        // Loading persisted transfer history marks anything left active by a
        // previous process exit as interrupted so it can be retried/resumed.
        transferService.transfers
        viewModelScope.launch {
            reloadFolders()
            _foldersBusy.value = false
        }
    }

    @Volatile
    private var activeClient: PeerClient? = null

    private val deviceId: String by lazy {
        val existing = prefs.getString(KEY_DEVICE_ID, null)
        if (!existing.isNullOrBlank()) return@lazy existing
        val created = UUID.randomUUID().toString()
        prefs.edit().putString(KEY_DEVICE_ID, created).apply()
        created
    }

    val deviceName: String = "Android device"

    val lastAddress: String
        get() = prefs.getString(KEY_ADDRESS, "") ?: ""

    val lastPort: Int
        get() = prefs.getInt(KEY_PORT, ProtocolConstants.DEFAULT_PORT)

    fun registerFolder(uri: Uri) {
        viewModelScope.launch {
            _foldersBusy.value = true
            try {
                val result = withContext(Dispatchers.IO) {
                    folderMutex.withLock {
                        val uriText = uri.toString()
                        val name = AndroidFolderNames.resolve(getApplication(), uriText)
                        folderRegistry.register(name, uriText)
                    }
                }
                when (result) {
                    is FolderRegistration.Added -> {
                        appendActivity("Added folder: ${result.folder.displayName}")
                        _folderEvents.tryEmit(getApplication<Application>().getString(R.string.folder_added))
                    }
                    is FolderRegistration.Duplicate -> {
                        appendActivity("Folder already registered: ${result.folder.displayName}")
                        _folderEvents.tryEmit(getApplication<Application>().getString(R.string.folder_already_added))
                    }
                    is FolderRegistration.Rejected -> {
                        appendActivity("Folder was not added: ${result.reason}")
                        _folderEvents.tryEmit(result.reason)
                    }
                }
                reloadFolders()
            } catch (_: Exception) {
                appendActivity("Could not add the selected folder.")
                _folderEvents.tryEmit(getApplication<Application>().getString(R.string.folder_add_failed))
            } finally {
                _foldersBusy.value = false
            }
        }
    }

    fun removeFolder(folder: FolderRecord) {
        viewModelScope.launch {
            _foldersBusy.value = true
            try {
                val removed = withContext(Dispatchers.IO) {
                    folderMutex.withLock { folderRegistry.remove(folder.id) }
                }
                if (removed != null) {
                    appendActivity("Removed folder: ${removed.displayName}")
                    _folderEvents.tryEmit(getApplication<Application>().getString(R.string.folder_removed))
                }
                reloadFolders()
            } catch (_: Exception) {
                _folderEvents.tryEmit(getApplication<Application>().getString(R.string.folder_remove_failed))
            } finally {
                _foldersBusy.value = false
            }
        }
    }

    fun refreshFolders() {
        viewModelScope.launch {
            try {
                reloadFolders()
            } catch (_: Exception) {
            }
        }
    }

    suspend fun folderPermission(folder: FolderRecord): FolderPermission =
        withContext(Dispatchers.IO) { folderPermissions.status(folder.treeUri) }

    suspend fun desktopPairs(): List<DesktopPair> = transferService.listPairs()

    suspend fun desktopFiles(pairId: String): List<DesktopFile> = transferService.inventory(pairId)

    suspend fun uploadFileName(uri: Uri): String? = transferService.uploadFileName(uri)

    suspend fun destinationHasFile(folder: FolderRecord, fileName: String): Boolean =
        transferService.destinationHasFile(folder, fileName)

    fun enqueueUploads(uris: List<Uri>, pair: DesktopPair, replaceNames: Set<String>) {
        viewModelScope.launch {
            try {
                val created = transferService.enqueueUploads(uris, pair, replaceNames)
                val queued = created.count { it.state.name == "QUEUED" }
                appendActivity("Queued $queued upload(s) to ${pair.name}.")
            } catch (exc: Exception) {
                appendActivity("Could not queue uploads: ${exc.message ?: "unknown error"}")
            }
        }
    }

    fun enqueueDownload(pair: DesktopPair, file: DesktopFile, folder: FolderRecord, replaceConfirmed: Boolean) {
        viewModelScope.launch {
            try {
                val created = transferService.enqueueDownload(pair, file, folder, replaceConfirmed)
                if (created == null) {
                    appendActivity("That desktop file name cannot be saved safely.")
                } else {
                    appendActivity("Queued download of ${created.fileName} to ${folder.displayName}.")
                }
            } catch (exc: Exception) {
                appendActivity("Could not queue download: ${exc.message ?: "unknown error"}")
            }
        }
    }

    fun cancelTransfer(id: String) {
        transferService.cancel(id)
        appendActivity("Cancelling transfer...")
    }

    fun retryTransfer(id: String) {
        transferService.retry(id)
        appendActivity("Retrying transfer...")
    }

    fun clearFinishedTransfers() {
        transferService.clearFinished()
        appendActivity("Cleared completed transfer history.")
    }

    // ------------------------------------------------------------------ sync
    private fun transfersBusy(): Boolean =
        transferService.transfers.value.any { it.state.isActive }

    fun requestSyncPreview(pair: DesktopPair, folder: FolderRecord) {
        if (_syncBusy.value) return
        if (transfersBusy()) {
            _syncEvents.tryEmit(SyncEvent.Message("Wait for the current transfer to finish."))
            return
        }
        activeClient?.consumeInvite()?.let { invite ->
            appendActivity("Desktop reported changes in pair ${invite.pairId.take(8)}.")
        }
        _syncBusy.value = true
        transferService.beginSyncSession()
        viewModelScope.launch {
            try {
                val preview = withContext(Dispatchers.IO) {
                    val client = activeClient
                        ?: throw IllegalStateException("Connect to the desktop first")
                    if (!AndroidTransferFiles.hasPersistedReadWrite(getApplication(), folder.treeUri)) {
                        throw SecurityException(
                            "This folder's access has expired. Select the folder again to continue syncing."
                        )
                    }
                    val source = AndroidFolderChildrenSource(getApplication(), folder.treeUri)
                    val hasher = SyncFileHasher { uri ->
                        AndroidTransferFiles.hashUri(getApplication(), Uri.parse(uri))
                    }
                    val index = syncIndexStore.load(folder.id, pair.id)
                    val scan = AndroidFolderScanner(source, hasher, index).scan(folder.treeUri)
                    syncIndexStore.save(
                        folder.id,
                        pair.id,
                        scan.files.map {
                            SyncIndexEntry(it.relPath, it.sizeBytes, it.mtimeMs, it.sha256)
                        }
                    )
                    syncIndexStore.remove(folder.id, pair.id, scan.deleted)
                    val engine = AndroidSyncEngine(PeerSyncTransport(client), transferRunner())
                    engine.requestPreview(
                        pairId = pair.id,
                        pairName = pair.name,
                        folder = folder,
                        manifest = scan.files.map { it.toManifestFile() }
                    )
                }
                _syncEvents.tryEmit(SyncEvent.PreviewReady(preview))
            } catch (exc: Exception) {
                _syncEvents.tryEmit(
                    SyncEvent.Message(
                        exc.message?.takeIf { it.isNotBlank() } ?: "Sync preview failed"
                    )
                )
            } finally {
                transferService.endSyncSession()
                _syncBusy.value = false
            }
        }
    }

    fun applySyncPreview(preview: SyncPreview, decisions: Map<String, String>) {
        if (_syncBusy.value) return
        if (transfersBusy()) {
            _syncEvents.tryEmit(SyncEvent.Message("Wait for the current transfer to finish."))
            return
        }
        _syncBusy.value = true
        transferService.beginSyncSession()
        viewModelScope.launch {
            try {
                val outcome = withContext(Dispatchers.IO) {
                    val client = activeClient
                        ?: throw IllegalStateException("Connect to the desktop first")
                    val engine = AndroidSyncEngine(PeerSyncTransport(client), transferRunner())
                    engine.apply(preview, decisions)
                }
                syncIndexStore.remove(
                    preview.folder.id,
                    preview.pairId,
                    preview.items.map { it.relPath }
                )
                _syncEvents.tryEmit(
                    if (outcome.failedItems.isEmpty()) {
                        SyncEvent.Applied("Sync finished.")
                    } else {
                        SyncEvent.Applied(
                            "Sync finished with ${outcome.failedItems.size} failed item(s)."
                        )
                    }
                )
            } catch (exc: Exception) {
                _syncEvents.tryEmit(
                    SyncEvent.Message(
                        exc.message?.takeIf { it.isNotBlank() } ?: "Sync failed"
                    )
                )
            } finally {
                transferService.endSyncSession()
                _syncBusy.value = false
            }
        }
    }

    private fun transferRunner(): SyncTransferRunner = object : SyncTransferRunner {
        override suspend fun upload(
            pairId: String,
            pairName: String,
            folder: FolderRecord,
            relPath: String
        ): TransferOutcome {
            val record = transferService.enqueueSyncUpload(
                DesktopPair(pairId, pairName), folder, relPath
            )
            val finished = transferService.awaitTransfer(record.id)
            return if (finished.state == TransferState.COMPLETED) {
                TransferOutcome(true, finished.expectedSha256, null)
            } else {
                TransferOutcome(false, null, finished.errorMessage ?: "Upload failed")
            }
        }

        override suspend fun download(
            pairId: String,
            pairName: String,
            folder: FolderRecord,
            relPath: String,
            sha256: String,
            sizeBytes: Long
        ): TransferOutcome {
            val record = transferService.enqueueSyncDownload(
                DesktopPair(pairId, pairName),
                DesktopFile(relPath = relPath, sizeBytes = sizeBytes, sha256 = sha256),
                folder,
                relPath
            )
            val finished = transferService.awaitTransfer(record.id)
            return if (finished.state == TransferState.COMPLETED) {
                TransferOutcome(true, sha256, null)
            } else {
                TransferOutcome(false, null, finished.errorMessage ?: "Download failed")
            }
        }

        override suspend fun delete(folder: FolderRecord, relPath: String): Boolean =
            withContext(Dispatchers.IO) {
                val document = AndroidTransferFiles.findInTree(
                    getApplication(), folder.treeUri, relPath
                ) ?: return@withContext true
                runCatching { document.delete() }.getOrDefault(false)
            }
    }

    private fun handleConnectionLostDuringTransfer() {
        closeActiveClient()
        _uiState.update {
            it.copy(
                status = ConnectionStatus.DISCONNECTED,
                detail = "Connection lost. Reconnect to resume interrupted transfers.",
                peerName = null
            )
        }
        appendActivity("Connection lost during transfer. Reconnect to resume.")
    }

    private suspend fun reloadFolders() {
        val loaded = withContext(Dispatchers.IO) {
            folderMutex.withLock { folderRegistry.load() }
        }
        _folders.value = loaded
    }

    fun connect(host: String, port: Int, pairingCode: String?) {
        val cleanHost = host.trim()
        if (cleanHost.isEmpty()) {
            setError("Enter a desktop server address.")
            return
        }
        if (port !in 1..65535) {
            setError("Enter a valid port number (1-65535).")
            return
        }
        if (_uiState.value.isConnecting) {
            appendActivity("Connection already in progress.")
            return
        }

        prefs.edit().putString(KEY_ADDRESS, cleanHost).putInt(KEY_PORT, port).apply()
        _uiState.update {
            it.copy(
                status = ConnectionStatus.CONNECTING,
                detail = "Connecting to $cleanHost:$port...",
                peerName = null,
                peerAddress = "$cleanHost:$port",
                serverPort = port
            )
        }
        appendActivity("Connecting to $cleanHost:$port...")
        _busy.value = true

        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                runCatching {
                    val identity = IdentityStore(getApplication()).loadOrCreate()
                    val local = DeviceInfo(
                        deviceId = deviceId,
                        name = deviceName,
                        port = ProtocolConstants.DEFAULT_PORT,
                        protocolVersion = ProtocolConstants.PROTOCOL_VERSION,
                        publicKey = com.synclink.android.crypto.Base64Url.encode(
                            com.synclink.android.crypto.Crypto.ed25519PublicRawFromSeed(identity)
                        ),
                        address = "",
                        lastSeen = "",
                        capabilities = listOf(ProtocolConstants.CAPABILITY_SYNC_V1)
                    )
                    val code = pairingCode?.trim()?.takeIf { it.isNotEmpty() }
                    val client = PeerClient(
                        host = cleanHost,
                        port = port,
                        localDevice = local,
                        ed25519Seed = identity,
                        pairingCode = code
                    )
                    val peer = client.connect()
                    client to peer
                }
            }

            _busy.value = false
            result.onSuccess { (client, peer) ->
                closeActiveClient()
                activeClient = client
                _uiState.update {
                    it.copy(
                        status = ConnectionStatus.CONNECTED,
                        detail = "Connected to ${peer.name} (${peer.deviceId.take(8)}). Encrypted session established.",
                        peerName = peer.name,
                        peerAddress = "$cleanHost:$port",
                        serverPort = port
                    )
                }
                appendActivity("Connected to ${peer.name} at $cleanHost:$port.")
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        status = ConnectionStatus.ERROR,
                        detail = friendlyError(err),
                        peerName = null,
                        peerAddress = "$cleanHost:$port",
                        serverPort = port
                    )
                }
                appendActivity("Connection failed: ${friendlyError(err)}")
            }
        }
    }

    fun disconnect(userInitiated: Boolean = true) {
        val wasConnected = _uiState.value.status == ConnectionStatus.CONNECTED || _uiState.value.status == ConnectionStatus.CONNECTING
        closeActiveClient()
        _uiState.update {
            it.copy(
                status = ConnectionStatus.DISCONNECTED,
                detail = if (userInitiated) "Disconnected." else "Disconnected.",
                peerName = null,
                peerAddress = it.peerAddress
            )
        }
        if (wasConnected || userInitiated) {
            appendActivity("Disconnected.")
        }
    }

    fun actionNotAvailable(name: String) {
        appendActivity("$name is not available yet. File transfer is planned for a later stage.")
    }

    private fun setError(message: String) {
        _uiState.update { it.copy(status = ConnectionStatus.ERROR, detail = message) }
        appendActivity(message)
    }

    private fun closeActiveClient() {
        val c = activeClient
        activeClient = null
        try {
            c?.close()
        } catch (_: Exception) {
        }
    }

    private fun appendActivity(message: String) {
        val stamp = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date())
        _activity.update { old ->
            (listOf("[$stamp] $message") + old).take(20)
        }
    }

    private fun friendlyError(err: Throwable): String {
        val msg = err.message?.trim().orEmpty()
        return when {
            msg.contains("failed to connect", ignoreCase = true) ||
                msg.contains("ECONNREFUSED", ignoreCase = true) -> "Could not reach the desktop server. Check address, port, and that the desktop service is running."
            msg.contains("timeout", ignoreCase = true) -> "Connection timed out. Check the address/port and network."
            msg.contains("pair", ignoreCase = true) && msg.contains("reject", ignoreCase = true) -> "Pairing was rejected. Check the one-time code on the desktop."
            msg.contains("identity verification failed", ignoreCase = true) -> "Desktop identity verification failed. Re-pair only if you trust this device."
            msg.contains("out-of-order", ignoreCase = true) -> "Secure session error (out-of-order frame)."
            msg.isNotEmpty() -> msg
            else -> "Connection failed."
        }
    }

    override fun onCleared() {
        closeActiveClient()
        transferService.shutdown()
        super.onCleared()
    }

    companion object {
        private const val KEY_DEVICE_ID = "device_id"
        private const val KEY_ADDRESS = "server_address"
        private const val KEY_PORT = "server_port"
    }
}

sealed class SyncEvent {
    data class PreviewReady(val preview: SyncPreview) : SyncEvent()
    data class Message(val text: String) : SyncEvent()
    data class Applied(val text: String) : SyncEvent()
}
