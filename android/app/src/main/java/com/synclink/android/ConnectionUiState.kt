package com.synclink.android

enum class ConnectionStatus {
    DISCONNECTED,
    CONNECTING,
    CONNECTED,
    ERROR
}

data class ConnectionUiState(
    val status: ConnectionStatus = ConnectionStatus.DISCONNECTED,
    val detail: String = "Not connected.",
    val peerName: String? = null,
    val peerAddress: String? = null,
    val serverPort: Int = 47821
) {
    val isConnected: Boolean get() = status == ConnectionStatus.CONNECTED
    val isConnecting: Boolean get() = status == ConnectionStatus.CONNECTING
}
