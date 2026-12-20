package com.synclink.android.folders

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class FolderBrowserError {
    ACCESS_REVOKED,
    UNAVAILABLE,
    READ_FAILED
}

data class FolderBrowserUiState(
    val initialized: Boolean = false,
    val loading: Boolean = true,
    val entries: List<FolderEntry> = emptyList(),
    val breadcrumb: String = "",
    val canGoUp: Boolean = false,
    val error: FolderBrowserError? = null
) {
    val isEmpty: Boolean get() = initialized && !loading && error == null && entries.isEmpty()
}

class FolderBrowserViewModel(application: Application) : AndroidViewModel(application) {
    private val permissionChecker = AndroidFolderPermissionChecker(application)
    private var navigator: FolderNavigator? = null
    private var initialisedTreeUri: String? = null
    private var loadJob: Job? = null

    private val _state = MutableStateFlow(FolderBrowserUiState())
    val state: StateFlow<FolderBrowserUiState> = _state.asStateFlow()

    fun initialize(treeUri: String, folderName: String) {
        if (navigator != null && initialisedTreeUri == treeUri) return
        initialisedTreeUri = treeUri
        navigator = null
        loadJob?.cancel()
        _state.value = FolderBrowserUiState(
            loading = true,
            breadcrumb = folderName.ifBlank { "Folder" }
        )
        loadJob = viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                try {
                    val permission = permissionChecker.status(treeUri)
                    if (permission != FolderPermission.GRANTED) {
                        return@withContext BrowserLoad.Failure(
                            if (permission == FolderPermission.REVOKED) {
                                FolderBrowserError.ACCESS_REVOKED
                            } else {
                                FolderBrowserError.UNAVAILABLE
                            }
                        )
                    }
                    val source = AndroidFolderChildrenSource(getApplication(), treeUri)
                    val created = FolderNavigator(source, treeUri, folderName)
                    BrowserLoad.Ready(created, created.list())
                } catch (exc: CancellationException) {
                    throw exc
                } catch (_: FolderAccessException) {
                    BrowserLoad.Failure(FolderBrowserError.UNAVAILABLE)
                } catch (_: Exception) {
                    BrowserLoad.Failure(FolderBrowserError.READ_FAILED)
                }
            }
            ensureActive()
            when (result) {
                is BrowserLoad.Ready -> {
                    navigator = result.navigator
                    _state.value = FolderBrowserUiState(
                        initialized = true,
                        loading = false,
                        entries = result.entries,
                        breadcrumb = result.navigator.breadcrumb,
                        canGoUp = result.navigator.canGoUp
                    )
                }
                is BrowserLoad.Failure -> {
                    _state.value = FolderBrowserUiState(
                        initialized = true,
                        loading = false,
                        breadcrumb = folderName.ifBlank { "Folder" },
                        error = result.error
                    )
                }
            }
        }
    }

    fun open(entry: FolderEntry): Boolean {
        val active = navigator ?: return false
        if (!active.open(entry)) return false
        loadCurrent()
        return true
    }

    fun goUp(): Boolean {
        val active = navigator ?: return false
        if (!active.goUp()) return false
        loadCurrent()
        return true
    }

    private fun loadCurrent() {
        val active = navigator ?: return
        loadJob?.cancel()
        _state.value = _state.value.copy(
            loading = true,
            error = null,
            breadcrumb = active.breadcrumb,
            canGoUp = active.canGoUp
        )
        loadJob = viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                try {
                    Result.success(active.list())
                } catch (exc: CancellationException) {
                    throw exc
                } catch (exc: Exception) {
                    Result.failure(exc)
                }
            }
            ensureActive()
            result.onSuccess { entries ->
                _state.value = _state.value.copy(
                    initialized = true,
                    loading = false,
                    entries = entries,
                    breadcrumb = active.breadcrumb,
                    canGoUp = active.canGoUp,
                    error = null
                )
            }.onFailure { exc ->
                _state.value = _state.value.copy(
                    initialized = true,
                    loading = false,
                    entries = emptyList(),
                    breadcrumb = active.breadcrumb,
                    canGoUp = active.canGoUp,
                    error = if (exc is FolderAccessException) {
                        FolderBrowserError.UNAVAILABLE
                    } else {
                        FolderBrowserError.READ_FAILED
                    }
                )
            }
        }
    }

    private sealed class BrowserLoad {
        data class Ready(
            val navigator: FolderNavigator,
            val entries: List<FolderEntry>
        ) : BrowserLoad()

        data class Failure(val error: FolderBrowserError) : BrowserLoad()
    }
}
