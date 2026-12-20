"""Application-wide constants shared by the desktop app and future clients."""

from __future__ import annotations

APP_NAME = "SyncLink"
TAGLINE = "Your Offline Sync App"
VERSION = "0.1.0"
BUILD = "Network Sync v0.2"
PROTOCOL_VERSION = 1

DEFAULT_PORT = 47821
DEFAULT_DISCOVERY_PORT = 47822
DISCOVERY_INTERVAL = 3.0
DISCOVERY_TIMEOUT = 10.0
NETWORK_CHUNK_SIZE = 64 * 1024
MAX_FRAME_BYTES = 8 * 1024 * 1024
MAX_TRANSFER_BYTES = 2 * 1024 * 1024 * 1024
PAIRING_CODE_BYTES = 18
HANDSHAKE_TIMEOUT = 15.0

DEVICE_LAPTOP = "laptop"
DEVICE_OTHER = "other"
DEVICE_LABELS = {
    DEVICE_LAPTOP: "Laptop",
    DEVICE_OTHER: "Other Device",
}

MAX_FOLDERS = 10
MASS_DELETION_THRESHOLD = 20
CHUNK_SIZE = 1024 * 1024
HASH_HEX_LENGTH = 64
TEMP_PREFIX = ".synclink-tmp-"
SYNC_DIR_NAME = ".synclink"
QUARANTINE_DIR_NAME = "quarantine"
DEFAULT_DB_NAME = "synclink.db"
DEFAULT_LOG_NAME = "synclink.log"

POLICY_ASK = "ask"
POLICY_KEEP_LAPTOP = "keep_laptop"
POLICY_KEEP_OTHER = "keep_other"
POLICY_KEEP_BOTH = "keep_both"
CONFLICT_POLICIES = (
    POLICY_ASK,
    POLICY_KEEP_LAPTOP,
    POLICY_KEEP_OTHER,
    POLICY_KEEP_BOTH,
)

CONFLICT_MODIFY_MODIFY = "modify_modify"
CONFLICT_DELETE = "delete"

STATUS_IDLE = "idle"
STATUS_SYNCING = "syncing"
STATUS_PAUSED = "paused"
STATUS_BLOCKED = "blocked"
STATUS_ERROR = "error"

EVENT_CREATED = "created"
EVENT_MODIFIED = "modified"
EVENT_DELETED = "deleted"
EVENT_TRANSFERRED = "transferred"
EVENT_CONFLICT = "conflict"
EVENT_RESOLVED = "resolved"
EVENT_FAILED = "failed"
EVENT_WARNING = "warning"

FILE_SUFFIXES = {
    DEVICE_LAPTOP: "Laptop",
    DEVICE_OTHER: "Other Device",
}

# ------------------------------------------------------------------ networking
NET_DISCONNECTED = "disconnected"
NET_DISCOVERING = "discovering"
NET_DEVICE_FOUND = "device_found"
NET_PAIRING_REQUIRED = "pairing_required"
NET_CONNECTED = "connected"
NET_SYNCING = "syncing"
NET_SYNCED = "synced"
NET_CONNECTION_LOST = "connection_lost"
NET_ERROR = "error"
NETWORK_STATES = (
    NET_DISCONNECTED,
    NET_DISCOVERING,
    NET_DEVICE_FOUND,
    NET_PAIRING_REQUIRED,
    NET_CONNECTED,
    NET_SYNCING,
    NET_SYNCED,
    NET_CONNECTION_LOST,
    NET_ERROR,
)

MSG_HELLO = "hello"
MSG_HELLO_ACK = "hello_ack"
MSG_PAIR_REQUEST = "pair_request"
MSG_PAIR_APPROVE = "pair_approve"
MSG_AUTH = "auth"
MSG_AUTH_ACK = "auth_ack"
MSG_INVENTORY_REQUEST = "inventory_request"
MSG_INVENTORY = "inventory"
MSG_PAIR_LIST = "pair_list"
MSG_FILE_REQUEST = "file_request"
MSG_FILE_CHUNK = "file_chunk"
MSG_FILE_PUT = "file_put"
MSG_FILE_ACK = "file_ack"
MSG_FILE_COPY = "file_copy"
MSG_FILE_CANCEL = "file_cancel"
MSG_QUARANTINE = "quarantine"
MSG_PING = "ping"
MSG_PONG = "pong"
MSG_GOODBYE = "goodbye"
MSG_ERROR = "error"

# --------------------------------------------------- Stage 6 folder synchronization
MSG_SYNC_MANIFEST = "sync_manifest"
MSG_SYNC_MANIFEST_ACK = "sync_manifest_ack"
MSG_SYNC_PLAN = "sync_plan"
MSG_SYNC_INVITE = "sync_invite"
MSG_SYNC_APPLY = "sync_apply"
MSG_SYNC_ITEM_ACK = "sync_item_ack"
MSG_SYNC_RESULT = "sync_result"
MSG_SYNC_CANCEL = "sync_cancel"

SYNC_PAGE_SIZE = 500
MAX_SYNC_MANIFEST_ENTRIES = 50_000
MAX_SYNC_PLAN_ITEMS = 50_000
MAX_SYNC_MANIFESTS_PER_PEER = 4
SYNC_PLAN_TTL_SECONDS = 600
SYNC_MANIFEST_TTL_SECONDS = 300
SYNC_INVITE_INTERVAL = 10.0

# Advertised in DeviceInfo so a peer only receives unsolicited messages it
# knows how to handle. Old clients ignore the field and never get invites.
CAPABILITY_SYNC_V1 = "sync_v1"

SIDE_DESKTOP = "desktop"
SIDE_ANDROID = "android"

SYNC_ACTION_UPLOAD = "upload"
SYNC_ACTION_DOWNLOAD = "download"
SYNC_ACTION_DELETE_DESKTOP = "delete_desktop"
SYNC_ACTION_DELETE_ANDROID = "delete_android"
SYNC_ACTION_CONFLICT = "conflict"
SYNC_ACTION_BASELINE = "baseline"
SYNC_ACTION_SKIP = "skip"
SYNC_ACTIONS = (
    SYNC_ACTION_UPLOAD,
    SYNC_ACTION_DOWNLOAD,
    SYNC_ACTION_DELETE_DESKTOP,
    SYNC_ACTION_DELETE_ANDROID,
    SYNC_ACTION_CONFLICT,
    SYNC_ACTION_BASELINE,
    SYNC_ACTION_SKIP,
)

SYNC_PLAN_OFFERED = "offered"
SYNC_PLAN_APPLYING = "applying"
SYNC_PLAN_DONE = "done"
SYNC_PLAN_CANCELLED = "cancelled"
SYNC_PLAN_SUPERSEDED = "superseded"
SYNC_PLAN_EXPIRED = "expired"
SYNC_PLAN_BLOCKED = "blocked"

SYNC_DECISION_APPLY = "apply"
SYNC_DECISION_SKIP = "skip"
SYNC_DECISION_CONFIRM_DELETE = "confirm_delete"
SYNC_DECISION_RESTORE = "restore"
SYNC_DECISION_KEEP_ANDROID = "keep_android"
SYNC_DECISION_KEEP_DESKTOP = "keep_desktop"
SYNC_DECISION_KEEP_BOTH = "keep_both"
SYNC_DECISIONS = (
    SYNC_DECISION_APPLY,
    SYNC_DECISION_SKIP,
    SYNC_DECISION_CONFIRM_DELETE,
    SYNC_DECISION_RESTORE,
    SYNC_DECISION_KEEP_ANDROID,
    SYNC_DECISION_KEEP_DESKTOP,
    SYNC_DECISION_KEEP_BOTH,
)

SYNC_ITEM_PENDING = "pending"
SYNC_ITEM_APPROVED = "approved"
SYNC_ITEM_DONE = "done"
SYNC_ITEM_FAILED = "failed"
SYNC_ITEM_SKIPPED = "skipped"
SYNC_ITEM_STALE = "stale"
SYNC_ITEM_STATUSES = (
    SYNC_ITEM_PENDING,
    SYNC_ITEM_APPROVED,
    SYNC_ITEM_DONE,
    SYNC_ITEM_FAILED,
    SYNC_ITEM_SKIPPED,
    SYNC_ITEM_STALE,
)
