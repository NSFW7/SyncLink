package com.synclink.android

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.viewModels
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.isVisible
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.synclink.android.databinding.ActivityFolderBrowserBinding
import com.synclink.android.databinding.ItemFolderEntryBinding
import com.synclink.android.folders.FolderBrowserError
import com.synclink.android.folders.FolderBrowserUiState
import com.synclink.android.folders.FolderBrowserViewModel
import com.synclink.android.folders.FolderEntry
import com.synclink.android.folders.FolderRecord
import com.synclink.android.folders.formatFileSize
import kotlinx.coroutines.launch

class FolderBrowserActivity : AppCompatActivity() {

    private lateinit var binding: ActivityFolderBrowserBinding
    private val viewModel: FolderBrowserViewModel by viewModels()
    private val adapter = FolderEntryAdapter()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityFolderBrowserBinding.inflate(layoutInflater)
        setContentView(binding.root)

        binding.browserList.adapter = adapter
        binding.browserList.setOnItemClickListener { _, _, position, _ ->
            val entry = adapter.getItem(position)
            if (!viewModel.open(entry)) {
                Toast.makeText(this, R.string.browse_file_locked, Toast.LENGTH_SHORT).show()
            }
        }
        binding.browserUpButton.setOnClickListener { viewModel.goUp() }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (!viewModel.goUp()) {
                    finish()
                }
            }
        })

        val treeUri = intent.getStringExtra(EXTRA_TREE_URI)
        if (treeUri.isNullOrBlank()) {
            finish()
            return
        }
        val folderName = intent.getStringExtra(EXTRA_FOLDER_NAME)
            ?.takeIf { it.isNotBlank() }
            ?: getString(R.string.folders_title)
        binding.browserFolderName.text = folderName
        binding.browserBreadcrumb.text = folderName
        viewModel.initialize(treeUri, folderName)

        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.state.collect { state -> render(state) }
            }
        }
    }

    private fun render(state: FolderBrowserUiState) {
        binding.browserProgress.isVisible = state.loading
        binding.browserUpButton.isEnabled = state.canGoUp && !state.loading
        if (state.breadcrumb.isNotBlank()) {
            binding.browserBreadcrumb.text = state.breadcrumb
        }

        val errorText = when (state.error) {
            FolderBrowserError.ACCESS_REVOKED -> getString(R.string.browse_access_denied)
            FolderBrowserError.UNAVAILABLE -> getString(R.string.browse_unavailable)
            FolderBrowserError.READ_FAILED -> getString(R.string.browse_read_failed)
            null -> null
        }
        binding.browserMessage.text = errorText
            ?: if (state.isEmpty) getString(R.string.browse_empty) else ""
        binding.browserMessage.isVisible = !state.loading && (errorText != null || state.isEmpty)
        binding.browserList.isVisible =
            !state.loading && state.error == null && state.entries.isNotEmpty()
        adapter.submit(state.entries)
    }

    private class FolderEntryAdapter : BaseAdapter() {
        private var entries: List<FolderEntry> = emptyList()

        fun submit(values: List<FolderEntry>) {
            entries = values
            notifyDataSetChanged()
        }

        override fun getCount(): Int = entries.size

        override fun getItem(position: Int): FolderEntry = entries[position]

        override fun getItemId(position: Int): Long = entries[position].uri.hashCode().toLong()

        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
            val binding = if (convertView == null) {
                val inflated = ItemFolderEntryBinding.inflate(
                    LayoutInflater.from(parent.context),
                    parent,
                    false
                )
                inflated.root.tag = inflated
                inflated
            } else {
                @Suppress("UNCHECKED_CAST")
                convertView.tag as ItemFolderEntryBinding
            }
            val entry = entries[position]
            val context = parent.context
            binding.entryName.text = entry.name?.trim()?.takeIf { it.isNotEmpty() }
                ?: context.getString(R.string.entry_unnamed)
            binding.entryIcon.setImageResource(
                if (entry.isDirectory) R.drawable.ic_folder else R.drawable.ic_file
            )
            val typeLabel = context.getString(
                if (entry.isDirectory) R.string.folder_type_folder else R.string.folder_type_file
            )
            binding.entryIcon.contentDescription = typeLabel
            binding.entryMeta.text = if (entry.isDirectory) {
                typeLabel
            } else {
                val sizeBytes = entry.sizeBytes
                val size = if (sizeBytes == null || sizeBytes < 0) {
                    context.getString(R.string.size_unknown)
                } else {
                    formatFileSize(sizeBytes)
                }
                context.getString(R.string.entry_file_meta, size)
            }
            return binding.root
        }
    }

    companion object {
        private const val EXTRA_TREE_URI = "tree_uri"
        private const val EXTRA_FOLDER_NAME = "folder_name"

        fun start(context: Context, folder: FolderRecord) {
            context.startActivity(
                Intent(context, FolderBrowserActivity::class.java)
                    .putExtra(EXTRA_TREE_URI, folder.treeUri)
                    .putExtra(EXTRA_FOLDER_NAME, folder.displayName)
            )
        }
    }
}
