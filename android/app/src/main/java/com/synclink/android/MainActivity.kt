package com.synclink.android

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.isVisible
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.synclink.android.databinding.ActivityMainBinding
import com.synclink.android.databinding.ItemFolderBinding
import com.synclink.android.databinding.ItemTransferBinding
import com.synclink.android.folders.FolderPermission
import com.synclink.android.folders.FolderRecord
import com.synclink.android.folders.formatFileSize
import com.synclink.android.net.DesktopFile
import com.synclink.android.net.DesktopPair
import com.synclink.android.sync.SyncActions
import com.synclink.android.sync.SyncDecisions
import com.synclink.android.sync.SyncPreview
import com.synclink.android.transfers.TransferDirection
import com.synclink.android.transfers.TransferRecord
import com.synclink.android.transfers.TransferSanitizer
import com.synclink.android.transfers.TransferState
import kotlinx.coroutines.launch

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private val viewModel: MainViewModel by viewModels()
    private var destinationFolders: List<FolderRecord> = emptyList()
    private var selectedDestinationFolderId: String? = null
    private val transferSpeedSamples = mutableMapOf<String, Pair<Long, Long>>()
    private val transferSpeeds = mutableMapOf<String, Long>()

    private val folderPicker = registerForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri: Uri? ->
        if (uri == null) {
            showMessage(getString(R.string.folder_selection_canceled))
            return@registerForActivityResult
        }
        val persisted = try {
            contentResolver.takePersistableUriPermission(
                uri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            )
            true
        } catch (_: Exception) {
            try {
                contentResolver.takePersistableUriPermission(
                    uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION
                )
                true
            } catch (_: Exception) {
                false
            }
        }
        if (!persisted) {
            showMessage(getString(R.string.folder_permission_failed))
            return@registerForActivityResult
        }
        viewModel.registerFolder(uri)
    }

    private val uploadPicker = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris: List<Uri> ->
        if (uris.isNotEmpty()) {
            startUploadFlow(uris)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.addressInput.setText(viewModel.lastAddress)
        binding.portInput.setText(viewModel.lastPort.toString())
        binding.deviceNameText.text = "${getString(R.string.device_name_label)}: ${viewModel.deviceName} (${android.os.Build.MODEL})"

        binding.connectButton.setOnClickListener {
            viewModel.connect(
                host = binding.addressInput.text?.toString().orEmpty(),
                port = binding.portInput.text?.toString()?.trim()?.toIntOrNull() ?: -1,
                pairingCode = binding.pairingCodeInput.text?.toString()
            )
        }
        binding.disconnectButton.setOnClickListener { viewModel.disconnect(userInitiated = true) }
        binding.addFolderButton.setOnClickListener { folderPicker.launch(null) }
        binding.downloadDestinationSpinner.onItemSelectedListener =
            object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: android.view.View?, position: Int, id: Long) {
                    selectedDestinationFolderId = destinationFolders.getOrNull(position)?.id
                }

                override fun onNothingSelected(parent: AdapterView<*>?) = Unit
            }

        binding.uploadButton.setOnClickListener {
            if (!viewModel.uiState.value.isConnected) {
                showMessage(getString(R.string.connect_first_transfer))
            } else {
                uploadPicker.launch(arrayOf("*/*"))
            }
        }
        binding.downloadButton.setOnClickListener {
            if (!viewModel.uiState.value.isConnected) {
                showMessage(getString(R.string.connect_first_transfer))
            } else {
                val destination = currentDestinationFolder()
                if (destination == null) {
                    showMessage(getString(R.string.add_folder_first_for_download))
                } else {
                    startDownloadFlow(destination)
                }
            }
        }
        binding.syncNowButton.setOnClickListener {
            if (!viewModel.uiState.value.isConnected) {
                showMessage(getString(R.string.connect_first_transfer))
            } else {
                startSyncFlow()
            }
        }
        binding.clearTransfersButton.setOnClickListener { viewModel.clearFinishedTransfers() }

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                launch {
                    viewModel.uiState.collect { state -> renderState(state) }
                }
                launch {
                    viewModel.folders.collect { folders -> renderFolders(folders) }
                }
                launch {
                    viewModel.foldersBusy.collect { busy ->
                        binding.addFolderButton.isEnabled = !busy
                        renderFolders(viewModel.folders.value)
                    }
                }
                launch {
                    viewModel.transfers.collect { records -> renderTransfers(records) }
                }
                launch {
                    viewModel.folderEvents.collect { message -> showMessage(message) }
                }
                launch {
                    viewModel.syncBusy.collect { busy ->
                        binding.syncNowButton.isEnabled =
                            !busy && viewModel.uiState.value.isConnected
                    }
                }
                launch {
                    viewModel.syncEvents.collect { event -> renderSyncEvent(event) }
                }
                launch {
                    viewModel.activity.collect { items -> renderActivity(items) }
                }
                launch {
                    viewModel.busy.collect { busy ->
                        binding.connectButton.isEnabled = !busy && !viewModel.uiState.value.isConnected
                        binding.disconnectButton.isEnabled = !busy && (viewModel.uiState.value.isConnected || viewModel.uiState.value.isConnecting)
                    }
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        viewModel.refreshFolders()
    }

    private fun renderState(state: ConnectionUiState) {
        val (labelRes, colorRes) = when (state.status) {
            ConnectionStatus.DISCONNECTED -> R.string.status_disconnected to R.color.status_disconnected
            ConnectionStatus.CONNECTING -> R.string.status_connecting to R.color.status_connecting
            ConnectionStatus.CONNECTED -> R.string.status_connected to R.color.status_connected
            ConnectionStatus.ERROR -> R.string.status_error to R.color.status_error
        }
        binding.statusText.text = getString(labelRes)
        binding.statusText.setTextColor(ContextCompat.getColor(this, colorRes))
        binding.statusDot.background.mutate().setTint(ContextCompat.getColor(this, colorRes))
        binding.statusDetailText.text = state.detail

        val busy = viewModel.busy.value
        binding.connectButton.isEnabled = !busy && !state.isConnected
        binding.disconnectButton.isEnabled = !busy && (state.isConnected || state.isConnecting)
        binding.addressInput.isEnabled = !state.isConnecting && !state.isConnected
        binding.portInput.isEnabled = !state.isConnecting && !state.isConnected
        binding.pairingCodeInput.isEnabled = !state.isConnecting && !state.isConnected

        // Upload/download are manual transfers; Sync Now previews a folder sync.
        binding.uploadButton.isEnabled = state.isConnected
        binding.downloadButton.isEnabled = state.isConnected
        binding.syncNowButton.isEnabled = state.isConnected && !viewModel.syncBusy.value
    }

    private fun renderFolders(folders: List<FolderRecord>) {
        binding.foldersContainer.removeAllViews()
        val busy = viewModel.foldersBusy.value
        binding.foldersEmptyText.isVisible = folders.isEmpty() && !busy
        folders.forEach { folder ->
            val row = ItemFolderBinding.inflate(layoutInflater, binding.foldersContainer, false)
            row.folderName.text = folder.displayName
            row.folderStatus.text = getString(permissionLabel(folder.permission))
            row.folderStatus.setTextColor(
                ContextCompat.getColor(this, permissionColor(folder.permission))
            )
            row.openFolderButton.isEnabled = folder.canBrowse && !busy
            row.openFolderButton.setOnClickListener { openFolder(folder) }
            row.removeFolderButton.isEnabled = !busy
            row.removeFolderButton.setOnClickListener { confirmRemoveFolder(folder) }
            binding.foldersContainer.addView(row.root)
        }
        renderDestinationSpinner(folders)
    }

    private fun renderDestinationSpinner(folders: List<FolderRecord>) {
        destinationFolders = folders.filter { it.canBrowse }
        val labels = destinationFolders.map { it.displayName }
            .ifEmpty { listOf(getString(R.string.no_download_destination)) }
        val adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, labels)
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        binding.downloadDestinationSpinner.adapter = adapter
        val selectedIndex = destinationFolders.indexOfFirst { it.id == selectedDestinationFolderId }
        if (selectedIndex >= 0) {
            binding.downloadDestinationSpinner.setSelection(selectedIndex, false)
        } else {
            selectedDestinationFolderId = destinationFolders.firstOrNull()?.id
        }
    }

    private fun currentDestinationFolder(): FolderRecord? {
        val position = binding.downloadDestinationSpinner.selectedItemPosition
        return destinationFolders.getOrNull(position)
            ?: destinationFolders.firstOrNull { it.id == selectedDestinationFolderId }
            ?: destinationFolders.firstOrNull()
    }

    private fun openFolder(folder: FolderRecord) {
        lifecycleScope.launch {
            val permission = viewModel.folderPermission(folder)
            if (permission == FolderPermission.GRANTED) {
                FolderBrowserActivity.start(this@MainActivity, folder)
            } else {
                showMessage(getString(R.string.folder_permission_revoked_message))
                viewModel.refreshFolders()
            }
        }
    }

    private fun confirmRemoveFolder(folder: FolderRecord) {
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.remove_folder_title)
            .setMessage(R.string.remove_folder_message)
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.remove_folder) { _, _ -> viewModel.removeFolder(folder) }
            .show()
    }

    private fun permissionLabel(permission: FolderPermission): Int = when (permission) {
        FolderPermission.GRANTED -> R.string.folder_access_granted
        FolderPermission.REVOKED -> R.string.folder_access_revoked
        FolderPermission.UNAVAILABLE -> R.string.folder_access_unavailable
    }

    private fun permissionColor(permission: FolderPermission): Int = when (permission) {
        FolderPermission.GRANTED -> R.color.status_connected
        FolderPermission.REVOKED -> R.color.status_error
        FolderPermission.UNAVAILABLE -> R.color.status_connecting
    }

    private fun renderTransfers(records: List<TransferRecord>) {
        binding.transfersContainer.removeAllViews()
        binding.transfersEmptyText.isVisible = records.isEmpty()
        binding.clearTransfersButton.isVisible = records.any {
            it.state == TransferState.COMPLETED || it.state == TransferState.CANCELLED
        }

        val headline = records.firstOrNull { it.state.isActive } ?: records.firstOrNull()
        if (headline == null) {
            binding.transferProgress.isIndeterminate = false
            binding.transferProgress.progress = 0
            binding.transferStatusText.text = getString(R.string.transfer_idle)
        } else {
            binding.transferProgress.isIndeterminate =
                headline.state == TransferState.QUEUED || headline.state == TransferState.CONNECTING
            binding.transferProgress.progress = headline.progressPercent
            binding.transferStatusText.text = buildString {
                append(headline.fileName)
                append(" — ")
                append(stateLabel(headline.state))
                if (headline.sizeBytes > 0L) {
                    append(" · ")
                    append(headline.progressPercent)
                    append("%")
                }
                headline.errorMessage?.takeIf { it.isNotBlank() }?.let {
                    append("\n")
                    append(it)
                }
            }
        }

        records.take(20).forEach { record ->
            val row = ItemTransferBinding.inflate(layoutInflater)
            row.transferFileName.text = record.fileName
            row.transferDirectionState.text = buildString {
                append(directionLabel(record.direction))
                append(" · ")
                append(stateLabel(record.state))
                if (record.pairName.isNotBlank()) {
                    append(" · ")
                    append(record.pairName)
                }
            }
            row.transferRowProgress.isIndeterminate =
                record.state == TransferState.QUEUED || record.state == TransferState.CONNECTING
            row.transferRowProgress.progress = record.progressPercent
            row.transferDetailText.text = transferDetail(record)
            row.cancelTransferButton.isVisible = record.canCancel
            row.cancelTransferButton.setOnClickListener { viewModel.cancelTransfer(record.id) }
            row.retryTransferButton.isVisible = record.canRetry
            row.retryTransferButton.setOnClickListener { viewModel.retryTransfer(record.id) }
            binding.transfersContainer.addView(row.root)
        }
    }

    private fun transferDetail(record: TransferRecord): String {
        val parts = mutableListOf<String>()
        if (record.sizeBytes > 0L) {
            parts += "${formatFileSize(record.transferredBytes)} / ${formatFileSize(record.sizeBytes)}"
            parts += "${record.progressPercent}%"
        } else if (record.direction == TransferDirection.DOWNLOAD || record.state == TransferState.COMPLETED) {
            parts += formatFileSize(record.transferredBytes)
        }
        val speed = speedFor(record)
        if (speed > 0L && record.state == TransferState.TRANSFERRING) {
            parts += "${formatFileSize(speed)}/s"
        }
        record.errorMessage?.takeIf { it.isNotBlank() }?.let { parts += it }
        return parts.joinToString(" · ")
    }

    private fun speedFor(record: TransferRecord): Long {
        val now = SystemClock.elapsedRealtime()
        val previous = transferSpeedSamples[record.id]
        if (previous != null) {
            val elapsed = now - previous.second
            val delta = record.transferredBytes - previous.first
            if (elapsed >= 500L && delta > 0L) {
                transferSpeeds[record.id] = delta * 1000L / elapsed
            }
        }
        transferSpeedSamples[record.id] = record.transferredBytes to now
        return transferSpeeds[record.id] ?: 0L
    }

    private fun directionLabel(direction: TransferDirection): String =
        getString(
            if (direction == TransferDirection.UPLOAD) R.string.direction_upload else R.string.direction_download
        )

    private fun stateLabel(state: TransferState): String = getString(
        when (state) {
            TransferState.QUEUED -> R.string.state_queued
            TransferState.CONNECTING -> R.string.state_connecting
            TransferState.TRANSFERRING -> R.string.state_transferring
            TransferState.VERIFYING -> R.string.state_verifying
            TransferState.COMPLETED -> R.string.state_completed
            TransferState.CANCELLED -> R.string.state_cancelled
            TransferState.FAILED -> R.string.state_failed
            TransferState.INTERRUPTED -> R.string.state_interrupted
        }
    )

    private fun transferErrorMessage(error: Exception): String =
        error.message?.takeIf { it.isNotBlank() } ?: getString(R.string.transfer_failed_generic)

    private fun startUploadFlow(uris: List<Uri>) {
        if (!viewModel.uiState.value.isConnected) {
            showMessage(getString(R.string.connect_first_transfer))
            return
        }
        lifecycleScope.launch {
            val pairs = try {
                viewModel.desktopPairs()
            } catch (exc: Exception) {
                showMessage(transferErrorMessage(exc))
                return@launch
            }
            if (pairs.isEmpty()) {
                showMessage(getString(R.string.no_desktop_pairs))
                return@launch
            }
            showPairDialog(R.string.choose_desktop_pair_upload, pairs) { pair ->
                confirmUploadCollisions(uris, pair)
            }
        }
    }

    private fun confirmUploadCollisions(uris: List<Uri>, pair: DesktopPair) {
        lifecycleScope.launch {
            val named = uris.map { uri -> uri to viewModel.uploadFileName(uri) }
            val valid = named.filter { (_, name) -> name != null }
            if (valid.size != named.size) {
                showMessage(getString(R.string.upload_skipped_unsafe))
            }
            if (valid.isEmpty()) return@launch
            val validUris = valid.map { it.first }
            val validNames = valid.mapNotNull { it.second }.toSet()
            val files = try {
                viewModel.desktopFiles(pair.id)
            } catch (exc: Exception) {
                showMessage(transferErrorMessage(exc))
                return@launch
            }
            val collisions = validNames.filter { name -> files.any { it.relPath == name } }.toSet()
            if (collisions.isEmpty()) {
                viewModel.enqueueUploads(validUris, pair, emptySet())
                return@launch
            }
            MaterialAlertDialogBuilder(this@MainActivity)
                .setTitle(R.string.replace_on_desktop_title)
                .setMessage(getString(R.string.replace_on_desktop_message, collisions.joinToString(", ")))
                .setNegativeButton(R.string.skip_conflicting) { _, _ ->
                    val nonColliding = valid.filter { (_, name) -> name !in collisions }.map { it.first }
                    if (nonColliding.isNotEmpty()) {
                        viewModel.enqueueUploads(nonColliding, pair, emptySet())
                    }
                }
                .setPositiveButton(R.string.overwrite) { _, _ ->
                    viewModel.enqueueUploads(validUris, pair, collisions)
                }
                .show()
        }
    }

    private fun startDownloadFlow(destination: FolderRecord) {
        lifecycleScope.launch {
            val pairs = try {
                viewModel.desktopPairs()
            } catch (exc: Exception) {
                showMessage(transferErrorMessage(exc))
                return@launch
            }
            if (pairs.isEmpty()) {
                showMessage(getString(R.string.no_desktop_pairs))
                return@launch
            }
            showPairDialog(R.string.choose_desktop_pair_download, pairs) { pair ->
                showDesktopFiles(pair, destination)
            }
        }
    }

    private fun showDesktopFiles(pair: DesktopPair, destination: FolderRecord) {
        lifecycleScope.launch {
            val files = try {
                viewModel.desktopFiles(pair.id)
            } catch (exc: Exception) {
                showMessage(transferErrorMessage(exc))
                return@launch
            }
            if (files.isEmpty()) {
                showMessage(getString(R.string.no_desktop_files))
                return@launch
            }
            val labels = files.map { file ->
                "${file.relPath} · ${formatFileSize(file.sizeBytes)}"
            }.toTypedArray()
            MaterialAlertDialogBuilder(this@MainActivity)
                .setTitle(R.string.choose_desktop_file)
                .setItems(labels) { _, which ->
                    confirmDownload(pair, files[which], destination)
                }
                .setNegativeButton(android.R.string.cancel, null)
                .show()
        }
    }

    private fun confirmDownload(pair: DesktopPair, file: DesktopFile, destination: FolderRecord) {
        val destName = TransferSanitizer.destinationFileName(file.relPath)
        if (destName == null) {
            showMessage(getString(R.string.transfer_failed_generic))
            return
        }
        lifecycleScope.launch {
            val exists = try {
                viewModel.destinationHasFile(destination, destName)
            } catch (exc: Exception) {
                showMessage(transferErrorMessage(exc))
                return@launch
            }
            if (!exists) {
                viewModel.enqueueDownload(pair, file, destination, replaceConfirmed = false)
                return@launch
            }
            MaterialAlertDialogBuilder(this@MainActivity)
                .setTitle(R.string.replace_on_device_title)
                .setMessage(getString(R.string.replace_on_device_message, destName))
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(R.string.overwrite) { _, _ ->
                    viewModel.enqueueDownload(pair, file, destination, replaceConfirmed = true)
                }
                .show()
        }
    }

    private fun startSyncFlow() {
        lifecycleScope.launch {
            val pairs = try {
                viewModel.desktopPairs()
            } catch (exc: Exception) {
                showMessage(transferErrorMessage(exc))
                return@launch
            }
            if (pairs.isEmpty()) {
                showMessage(getString(R.string.no_desktop_pairs))
                return@launch
            }
            showPairDialog(R.string.choose_desktop_pair_sync, pairs) { pair ->
                chooseSyncFolder(pair)
            }
        }
    }

    private fun chooseSyncFolder(pair: DesktopPair) {
        val folders = viewModel.folders.value.filter { it.canBrowse }
        if (folders.isEmpty()) {
            showMessage(getString(R.string.add_folder_first_for_download))
            return
        }
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.choose_android_folder)
            .setItems(folders.map { it.displayName }.toTypedArray()) { _, which ->
                viewModel.requestSyncPreview(pair, folders[which])
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun renderSyncEvent(event: SyncEvent) {
        when (event) {
            is SyncEvent.PreviewReady -> showSyncPreviewDialog(event.preview)
            is SyncEvent.Message -> showMessage(event.text)
            is SyncEvent.Applied -> showMessage(event.text)
        }
    }

    private fun showSyncPreviewDialog(preview: SyncPreview) {
        val summary = preview.summary
        val text = buildString {
            append(getString(R.string.sync_summary_line, summary.upload, summary.download))
            if (summary.deletions > 0) {
                append("\n")
                append(getString(R.string.sync_summary_deletions, summary.deletions))
            }
            if (summary.conflict > 0) {
                append("\n")
                append(getString(R.string.sync_summary_conflicts, summary.conflict))
            }
            if (summary.skip > 0) {
                append("\n")
                append(getString(R.string.sync_summary_skipped, summary.skip))
            }
            if (summary.blocked) {
                append("\n")
                append(getString(R.string.sync_blocked, summary.blockedReason))
            }
            preview.items.take(12).forEach { item ->
                append("\n• ")
                append(item.action)
                append(": ")
                append(item.relPath)
            }
            if (preview.items.size > 12) append("\n…")
        }
        MaterialAlertDialogBuilder(this)
            .setTitle(R.string.sync_preview_title)
            .setMessage(text)
            .setNegativeButton(android.R.string.cancel, null)
            .setNeutralButton(R.string.sync_resolve) { _, _ -> resolveSyncItems(preview) }
            .setPositiveButton(R.string.sync_apply) { _, _ ->
                viewModel.applySyncPreview(preview, emptyMap())
            }
            .show()
    }

    private fun resolveSyncItems(preview: SyncPreview) {
        val pending = preview.items.filter { it.needsResolution }.toMutableList()
        val decisions = mutableMapOf<String, String>()
        fun next() {
            val item = if (pending.isEmpty()) null else pending.removeAt(0)
            if (item == null) {
                viewModel.applySyncPreview(preview, decisions)
                return
            }
            val options = if (item.action == SyncActions.CONFLICT) {
                listOf(
                    SyncDecisions.KEEP_ANDROID,
                    SyncDecisions.KEEP_DESKTOP,
                    SyncDecisions.KEEP_BOTH,
                    SyncDecisions.SKIP
                )
            } else {
                listOf(SyncDecisions.CONFIRM_DELETE, SyncDecisions.RESTORE, SyncDecisions.SKIP)
            }
            MaterialAlertDialogBuilder(this)
                .setTitle(item.relPath)
                .setMessage(item.detail.ifBlank { item.action })
                .setItems(options.toTypedArray()) { _, which ->
                    decisions[item.relPath] = options[which]
                    next()
                }
                .setNegativeButton(R.string.sync_skip_rest) { _, _ ->
                    viewModel.applySyncPreview(preview, decisions)
                }
                .show()
        }
        next()
    }

    private fun showPairDialog(titleRes: Int, pairs: List<DesktopPair>, onChosen: (DesktopPair) -> Unit) {
        MaterialAlertDialogBuilder(this)
            .setTitle(titleRes)
            .setItems(pairs.map { it.name }.toTypedArray()) { _, which ->
                onChosen(pairs[which])
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun renderActivity(items: List<String>) {
        binding.activityLogText.text = if (items.isEmpty()) {
            getString(R.string.no_activity)
        } else {
            items.joinToString("\n")
        }
    }

    private fun showMessage(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
    }
}
