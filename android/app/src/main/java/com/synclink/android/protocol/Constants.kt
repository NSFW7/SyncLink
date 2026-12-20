package com.synclink.android.protocol

object ProtocolConstants {
    const val PROTOCOL_VERSION = 1
    const val MAX_FRAME_BYTES = 8 * 1024 * 1024
    const val NETWORK_CHUNK_SIZE = 64 * 1024
    const val MAX_TRANSFER_BYTES = 2L * 1024 * 1024 * 1024
    const val DEFAULT_PORT = 47821
    const val DEFAULT_DISCOVERY_PORT = 47822
    const val HANDSHAKE_TIMEOUT_MS = 15_000L
    const val SYNC_PAGE_SIZE = 500
    const val CAPABILITY_SYNC_V1 = "sync_v1"
}

object MessageTypes {
    const val HELLO = "hello"
    const val HELLO_ACK = "hello_ack"
    const val PAIR_REQUEST = "pair_request"
    const val PAIR_APPROVE = "pair_approve"
    const val AUTH = "auth"
    const val AUTH_ACK = "auth_ack"
    const val INVENTORY_REQUEST = "inventory_request"
    const val INVENTORY = "inventory"
    const val PAIR_LIST = "pair_list"
    const val FILE_REQUEST = "file_request"
    const val FILE_CHUNK = "file_chunk"
    const val FILE_PUT = "file_put"
    const val FILE_ACK = "file_ack"
    const val FILE_COPY = "file_copy"
    const val FILE_CANCEL = "file_cancel"
    const val QUARANTINE = "quarantine"
    const val PING = "ping"
    const val PONG = "pong"
    const val GOODBYE = "goodbye"
    const val ERROR = "error"
    const val SYNC_MANIFEST = "sync_manifest"
    const val SYNC_MANIFEST_ACK = "sync_manifest_ack"
    const val SYNC_PLAN = "sync_plan"
    const val SYNC_INVITE = "sync_invite"
    const val SYNC_APPLY = "sync_apply"
    const val SYNC_ITEM_ACK = "sync_item_ack"
    const val SYNC_RESULT = "sync_result"
    const val SYNC_CANCEL = "sync_cancel"
}
