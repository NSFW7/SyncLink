"""The four SyncLink screens, populated from real engine state."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from shared.constants import (
    CONFLICT_POLICIES,
    EVENT_CONFLICT,
    EVENT_CREATED,
    EVENT_DELETED,
    EVENT_FAILED,
    EVENT_MODIFIED,
    EVENT_RESOLVED,
    EVENT_TRANSFERRED,
    EVENT_WARNING,
    MAX_FOLDERS,
    POLICY_ASK,
    STATUS_PAUSED,
    VERSION,
)
from shared.models import Settings

from .dialogs import AddFolderDialog


def friendly_time(value: str | None) -> str:
    """Make an ISO timestamp readable in a compact UI label."""
    if not value:
        return "Never"
    return value.replace("T", " ").replace("Z", " UTC")


class Page(QWidget):
    """Base class for screens that refresh from the engine."""

    def __init__(self, window) -> None:
        super().__init__()
        self.window = window
        self.engine = window.engine
        self.setObjectName("root")

    def refresh(self) -> None:
        """Reload widgets from current metadata."""

    def _make_scrollable(self) -> QWidget:
        """Wrap page content in a scroll area to prevent cramped overlap."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setObjectName("pageScroll")
        scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setObjectName("root")
        scroll.setWidget(content)
        outer.addWidget(scroll)
        return content


def _card(title: str, hint: str = "") -> tuple[QFrame, QLabel, QLabel]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(4)
    label = QLabel(title)
    label.setObjectName("cardTitle")
    value = QLabel("—")
    value.setObjectName("cardValue")
    value.setWordWrap(True)
    hint_label = QLabel(hint)
    hint_label.setObjectName("subtitle")
    hint_label.setWordWrap(True)
    layout.addWidget(label)
    layout.addWidget(value)
    layout.addSpacing(2)
    layout.addWidget(hint_label)
    layout.addStretch(1)
    frame.setMinimumHeight(132)
    return frame, value, hint_label


class HomePage(Page):
    """Dashboard with device status, sync health and recent activity."""

    def __init__(self, window) -> None:
        super().__init__(window)
        content = self._make_scrollable()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(20)

        header = QHBoxLayout()
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        title = QLabel("Home")
        title.setObjectName("title")
        subtitle = QLabel(f"Your offline sync dashboard · Desktop v{VERSION}")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)

        self.sync_button = QPushButton("Sync Now")
        self.sync_button.setObjectName("primary")
        self.sync_button.setMinimumHeight(44)
        self.sync_button.setMinimumWidth(150)
        self.sync_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_button.setToolTip("Run synchronization for all active folder pairs")
        self.sync_button.clicked.connect(lambda: self.window.request_sync(None))
        header.addWidget(self.sync_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self.result = QLabel("Ready when you are. Changes are reviewed before destructive actions.")
        self.result.setObjectName("subtitle")
        self.result.setWordWrap(True)
        layout.addWidget(self.result)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        self.device_card, self.device_value, self.device_hint = _card(
            "DEVICE STATUS", "Local sync engine readiness"
        )
        self.folder_card, self.folder_value, self.folder_hint = _card(
            "SYNCED FOLDERS", "Active / total folder pairs"
        )
        self.pending_card, self.pending_value, self.pending_hint = _card(
            "PENDING CHANGES", "Detected changes waiting for sync"
        )
        self.conflict_card, self.conflict_value, self.conflict_hint = _card(
            "OPEN CONFLICTS", "Items that need your review"
        )
        self.sync_card, self.sync_value, self.sync_hint = _card(
            "LAST SYNC", "Most recent completed sync"
        )
        self.network_card, self.network_value, self.network_hint = _card(
            "NETWORK", "Peer connection state"
        )
        for index, card in enumerate(
            (
                self.device_card,
                self.folder_card,
                self.pending_card,
                self.conflict_card,
                self.sync_card,
                self.network_card,
            )
        ):
            grid.addWidget(card, index // 3, index % 3)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        layout.addLayout(grid)

        activity_header = QHBoxLayout()
        activity_title = QLabel("Recent activity")
        activity_title.setObjectName("cardTitle")
        self.activity_hint = QLabel("")
        self.activity_hint.setObjectName("subtitle")
        activity_header.addWidget(activity_title)
        activity_header.addStretch(1)
        activity_header.addWidget(self.activity_hint)
        layout.addLayout(activity_header)

        self.activity = QListWidget()
        self.activity.setMinimumHeight(170)
        self.activity.setMaximumHeight(220)
        self.activity.setAlternatingRowColors(True)
        self.activity.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        layout.addWidget(self.activity)
        layout.addStretch(1)
        self.refresh()

    def _event_icon(self, event_type: str) -> str:
        icons = {
            EVENT_TRANSFERRED: "↑↓",
            EVENT_MODIFIED: "✎",
            EVENT_CREATED: "+",
            EVENT_DELETED: "−",
            EVENT_CONFLICT: "!",
            EVENT_RESOLVED: "✓",
            EVENT_FAILED: "×",
            EVENT_WARNING: "⚠",
        }
        return icons.get(event_type, "•")

    def refresh(self) -> None:
        status = self.engine.status()
        pairs = status["pairs"]
        roots_ready = bool(pairs) and all(
            Path(pair["laptop_root"]).is_dir() and Path(pair["other_root"]).is_dir()
            for pair in pairs
        )
        self.device_value.setText("Ready" if roots_ready else "Setup needed")
        self.device_hint.setText(
            "All configured folder roots are available"
            if roots_ready
            else "Add a folder pair to start syncing"
        )
        self.folder_value.setText(f"{status['active_folders']} / {status['folders']}")
        self.folder_hint.setText("Paused folders are excluded from auto sync")
        self.pending_value.setText(str(status["pending"]))
        self.pending_hint.setText(
            "No pending changes" if status["pending"] == 0 else "Run Sync Now to process changes"
        )
        self.conflict_value.setText(str(status["conflicts"]))
        self.conflict_hint.setText(
            "Nothing needs review" if status["conflicts"] == 0 else "Review conflicts before they block sync"
        )
        self.sync_value.setText(friendly_time(status["last_sync_at"]))
        self.sync_hint.setText("Local history is stored on this device")
        network = getattr(self.window, "network", None)
        if network is not None:
            peer = network.peer
            if peer is None:
                self.network_value.setText(network.state.upper())
                self.network_hint.setText("No active peer connection")
            else:
                self.network_value.setText(network.state.upper())
                self.network_hint.setText(peer.name)
        else:
            self.network_value.setText("Unavailable")
            self.network_hint.setText("Network manager not available")
        self.sync_button.setEnabled(not self.window.busy)

        self.activity.clear()
        names = {pair["id"]: pair["name"] for pair in pairs}
        entries = self.engine.get_history(limit=8)
        if not entries:
            empty = QListWidgetItem(
                "No activity yet. Add a folder pair, then run Sync Now to see history here."
            )
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setForeground(Qt.GlobalColor.gray)
            empty.setSizeHint(QSize(0, 44))
            self.activity.addItem(empty)
            self.activity_hint.setText("Waiting for first sync")
            return
        self.activity_hint.setText(f"Showing last {len(entries)} events")
        for entry in entries:
            folder = names.get(entry.pair_id, "Removed folder")
            icon = self._event_icon(entry.event_type)
            detail = entry.rel_path or folder
            label = f"{icon}  {friendly_time(entry.timestamp)}   {entry.event_type.replace('_', ' ').title()}   ·   {detail}"
            item = QListWidgetItem(label)
            item.setToolTip(entry.details or detail)
            item.setSizeHint(QSize(0, 36))
            self.activity.addItem(item)

    def show_result(self, reports) -> None:
        """Display a short aggregate of the last sync run."""
        if not reports:
            self.result.setText("No folders registered yet. Add a folder pair to begin.")
            return
        transfers = sum(report.transferred for report in reports)
        conflicts = sum(report.conflicts for report in reports)
        errors = sum(report.errors for report in reports)
        self.result.setText(
            f"Last run: {transfers} transferred · {conflicts} conflicts · {errors} errors"
        )


class FoldersPage(Page):
    """Manage folder pairs with clear status, actions and safe removal."""

    def __init__(self, window) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        title = QLabel("Folders")
        title.setObjectName("title")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("subtitle")
        self.subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(self.subtitle)
        header.addLayout(heading, 1)

        self.add_button = QPushButton("Add Folder")
        self.add_button.setObjectName("primary")
        self.add_button.setMinimumHeight(42)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.setToolTip("Register a new local folder pair")
        self.add_button.clicked.connect(self._add)
        header.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self.helper = QLabel(
            "Each folder pair keeps two local roots in sync. You can pause a pair, sync selected pairs, or remove SyncLink metadata without deleting files."
        )
        self.helper.setObjectName("subtitle")
        self.helper.setWordWrap(True)
        layout.addWidget(self.helper)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setAlternatingRowColors(True)
        self.list.setSpacing(4)
        self.list.setUniformItemSizes(False)
        layout.addWidget(self.list, 1)

        controls = QHBoxLayout()
        controls.setSpacing(10)
        self.sync_selected_button = QPushButton("Sync Selected")
        self.sync_selected_button.clicked.connect(self._sync_selected)
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(lambda: self._set_paused(True))
        self.resume_button = QPushButton("Resume")
        self.resume_button.clicked.connect(lambda: self._set_paused(False))
        self.remove_button = QPushButton("Remove Folder")
        self.remove_button.clicked.connect(self._remove)
        for button in (
            self.sync_selected_button,
            self.pause_button,
            self.resume_button,
            self.remove_button,
        ):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            controls.addWidget(button)
        controls.addStretch(1)
        layout.addLayout(controls)

        note = QLabel("Removing a folder clears SyncLink metadata only — your files are left untouched.")
        note.setObjectName("subtitle")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.refresh()

    def _selected_ids(self) -> list[str]:
        return [item.data(Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()]

    def _add(self) -> None:
        dialog = AddFolderDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        name, laptop, other = dialog.values()
        try:
            self.engine.add_pair(name, laptop, other)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot add folder", str(exc))
        self.refresh()

    def _remove(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        answer = QMessageBox.question(
            self,
            "Remove folders?",
            "Remove the selected folder pairs from SyncLink? Files on disk will not be deleted.",
        )
        if answer != QMessageBox.Yes:
            return
        for pair_id in ids:
            self.engine.remove_pair(pair_id)
        self.window.refresh_all()

    def _set_paused(self, paused: bool) -> None:
        for pair_id in self._selected_ids():
            self.engine.set_paused(pair_id, paused)
        self.refresh()

    def _sync_selected(self) -> None:
        ids = self._selected_ids()
        self.window.request_sync(ids or None)

    def refresh(self) -> None:
        pairs = self.engine.list_pairs()
        self.subtitle.setText(f"{len(pairs)} of {MAX_FOLDERS} folder pairs configured")
        selected = set(self._selected_ids())
        self.list.clear()
        if not pairs:
            empty = QListWidgetItem(
                "No folder pairs yet. Click “Add Folder” to connect two local folders and start syncing."
            )
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            empty.setForeground(Qt.GlobalColor.gray)
            empty.setSizeHint(QSize(0, 56))
            self.list.addItem(empty)
            self.sync_selected_button.setEnabled(False)
            self.pause_button.setEnabled(False)
            self.resume_button.setEnabled(False)
            self.remove_button.setEnabled(False)
            return
        self.sync_selected_button.setEnabled(True)
        self.pause_button.setEnabled(True)
        self.resume_button.setEnabled(True)
        self.remove_button.setEnabled(True)
        for pair in pairs:
            paused = pair.status == STATUS_PAUSED or pair.paused
            status = "Paused" if paused else "Active"
            label = (
                f"{pair.name}\n"
                f"Status: {status}   ·   {pair.pending_count} pending   ·   {pair.conflict_count} conflicts\n"
                f"Laptop: {pair.laptop_root}\n"
                f"Other:  {pair.other_root}"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, pair.id)
            item.setToolTip(f"{pair.name}\nLaptop: {pair.laptop_root}\nOther: {pair.other_root}")
            item.setSizeHint(QSize(0, 96))
            if paused:
                item.setForeground(Qt.GlobalColor.gray)
            self.list.addItem(item)
            if pair.id in selected:
                item.setSelected(True)


class HistoryPage(Page):
    """Chronological activity log straight from the history table."""

    FILTERS = (
        ("All events", None),
        ("Transferred", EVENT_TRANSFERRED),
        ("Modified", EVENT_MODIFIED),
        ("Created", EVENT_CREATED),
        ("Deleted", EVENT_DELETED),
        ("Conflicts", EVENT_CONFLICT),
        ("Resolved", EVENT_RESOLVED),
        ("Failed", EVENT_FAILED),
        ("Warnings", EVENT_WARNING),
    )

    def __init__(self, window) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)

        heading = QVBoxLayout()
        heading.setSpacing(4)
        title = QLabel("History")
        title.setObjectName("title")
        subtitle = QLabel("Local sync activity on this device, newest first.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(subtitle)
        layout.addLayout(heading)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)
        filter_label = QLabel("Filter")
        filter_label.setObjectName("subtitle")
        filter_row.addWidget(filter_label)
        self.filter = QComboBox(self)
        for label, _ in self.FILTERS:
            self.filter.addItem(label)
        self.filter.setMinimumWidth(180)
        self.filter.currentIndexChanged.connect(self.refresh)
        filter_row.addWidget(self.filter)
        filter_row.addStretch(1)
        self.count_label = QLabel("")
        self.count_label.setObjectName("subtitle")
        filter_row.addWidget(self.count_label)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["Time", "Event", "File", "Folder", "Details"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.refresh()

    def refresh(self) -> None:
        event_type = self.FILTERS[self.filter.currentIndex()][1]
        entries = self.engine.get_history(limit=400, event_type=event_type)
        names = {pair.id: pair.name for pair in self.engine.list_pairs()}
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            values = [
                friendly_time(entry.timestamp),
                entry.event_type.replace("_", " ").title(),
                entry.rel_path or "—",
                names.get(entry.pair_id, "Removed folder"),
                entry.details or "—",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (2, 4):
                    item.setToolTip(value)
                self.table.setItem(row, column, item)
        self.count_label.setText(
            f"Showing {len(entries)} event{'s' if len(entries) != 1 else ''}"
        )


class SettingsPage(Page):
    """Persisted preferences: auto sync, conflict policy, startup and logging."""

    def __init__(self, window) -> None:
        super().__init__(window)
        content = self._make_scrollable()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)

        heading = QVBoxLayout()
        heading.setSpacing(4)
        title = QLabel("Settings")
        title.setObjectName("title")
        subtitle = QLabel("Control how SyncLink behaves on this device. Changes are saved locally.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(subtitle)
        layout.addLayout(heading)

        guide_card = QFrame()
        guide_card.setObjectName("card")
        guide_layout = QVBoxLayout(guide_card)
        guide_layout.setContentsMargins(18, 16, 18, 16)
        guide_layout.setSpacing(8)
        guide_title = QLabel("QUICK SETUP GUIDE")
        guide_title.setObjectName("cardTitle")
        guide_layout.addWidget(guide_title)
        guide = QLabel(
            "1. Add folders: open Folders and create a folder pair (local Laptop folder + Other folder).\n"
            "2. Sync locally: press Sync Now on Home (or Sync Selected in Folders) to run synchronization.\n"
            "3. Connect devices (optional): on Devices, Start Service on one device, generate a pairing code, then connect from the other device using its IP/port and code.\n"
            "4. Review safely: if a conflict or deletion needs confirmation, SyncLink asks before applying destructive changes.\n"
            "5. Check results: use History for activity and Settings to adjust auto-sync, conflict handling, and diagnostics."
        )
        guide.setObjectName("subtitle")
        guide.setWordWrap(True)
        guide_layout.addWidget(guide)
        layout.addWidget(guide_card)

        sync_card = QFrame()
        sync_card.setObjectName("card")
        sync_layout = QVBoxLayout(sync_card)
        sync_layout.setContentsMargins(18, 16, 18, 16)
        sync_layout.setSpacing(10)
        sync_title = QLabel("SYNC BEHAVIOR")
        sync_title.setObjectName("cardTitle")
        sync_layout.addWidget(sync_title)
        self.auto_sync = QCheckBox("Auto Sync — run a sync when folder contents change", self)
        self.startup_minimized = QCheckBox("Start minimized to the system tray area", self)
        sync_layout.addWidget(self.auto_sync)
        auto_help = QLabel("When enabled, detected folder changes trigger synchronization automatically.")
        auto_help.setObjectName("subtitle")
        auto_help.setWordWrap(True)
        sync_layout.addWidget(auto_help)
        sync_layout.addWidget(self.startup_minimized)
        startup_help = QLabel("Keeps SyncLink out of the way on launch when your system tray is available.")
        startup_help.setObjectName("subtitle")
        startup_help.setWordWrap(True)
        sync_layout.addWidget(startup_help)
        layout.addWidget(sync_card)

        conflict_card = QFrame()
        conflict_card.setObjectName("card")
        conflict_layout = QVBoxLayout(conflict_card)
        conflict_layout.setContentsMargins(18, 16, 18, 16)
        conflict_layout.setSpacing(10)
        conflict_title = QLabel("CONFLICT HANDLING")
        conflict_title.setObjectName("cardTitle")
        conflict_layout.addWidget(conflict_title)
        policy_row = QHBoxLayout()
        policy_row.setSpacing(10)
        policy_label = QLabel("Default action")
        policy_row.addWidget(policy_label)
        self.policy = QComboBox(self)
        policy_labels = {
            POLICY_ASK: "Ask every time (recommended)",
            "keep_laptop": "Always keep Laptop version",
            "keep_other": "Always keep Other Device version",
            "keep_both": "Always keep both files",
        }
        for key in CONFLICT_POLICIES:
            self.policy.addItem(policy_labels.get(key, key), key)
        self.policy.setMinimumWidth(280)
        policy_row.addWidget(self.policy)
        policy_row.addStretch(1)
        conflict_layout.addLayout(policy_row)
        conflict_help = QLabel(
            "“Ask every time” is safest. Automatic policies apply only to future conflicts."
        )
        conflict_help.setObjectName("subtitle")
        conflict_help.setWordWrap(True)
        conflict_layout.addWidget(conflict_help)
        layout.addWidget(conflict_card)

        diag_card = QFrame()
        diag_card.setObjectName("card")
        diag_layout = QVBoxLayout(diag_card)
        diag_layout.setContentsMargins(18, 16, 18, 16)
        diag_layout.setSpacing(10)
        diag_title = QLabel("DIAGNOSTICS")
        diag_title.setObjectName("cardTitle")
        diag_layout.addWidget(diag_title)
        log_row = QHBoxLayout()
        log_row.setSpacing(10)
        log_row.addWidget(QLabel("Log level"))
        self.log_level = QComboBox(self)
        self.log_level.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        log_row.addWidget(self.log_level)
        log_row.addSpacing(12)
        log_row.addWidget(QLabel("Auto-sync poll interval (s)"))
        self.poll = QSpinBox(self)
        self.poll.setRange(1, 300)
        self.poll.setMinimumWidth(90)
        log_row.addWidget(self.poll)
        log_row.addStretch(1)
        diag_layout.addLayout(log_row)
        diag_help = QLabel("Use DEBUG only when troubleshooting. Poll interval controls how often local changes are checked.")
        diag_help.setObjectName("subtitle")
        diag_help.setWordWrap(True)
        diag_layout.addWidget(diag_help)
        layout.addWidget(diag_card)

        actions = QHBoxLayout()
        self.save_button = QPushButton("Save Settings")
        self.save_button.setObjectName("primary")
        self.save_button.setMinimumHeight(40)
        self.save_button.setMinimumWidth(160)
        self.save_button.clicked.connect(self._save)
        actions.addWidget(self.save_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.message = QLabel("")
        self.message.setObjectName("subtitle")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addStretch(1)
        self.refresh()

    def _save(self) -> None:
        self.engine.update_settings(
            auto_sync=self.auto_sync.isChecked(),
            startup_minimized=self.startup_minimized.isChecked(),
            conflict_policy=self.policy.currentData(),
            log_level=self.log_level.currentText(),
            poll_interval=float(self.poll.value()),
        )
        self.message.setText("Settings saved to the local database.")

    def refresh(self) -> None:
        settings: Settings = self.engine.get_settings()
        self.auto_sync.setChecked(settings.auto_sync)
        self.startup_minimized.setChecked(settings.startup_minimized)
        index = self.policy.findData(settings.conflict_policy)
        if index >= 0:
            self.policy.setCurrentIndex(index)
        self.log_level.setCurrentText(settings.log_level)
        self.poll.setValue(max(1, int(settings.poll_interval)))


class DevicesPage(Page):
    """Real network state, pairing, manual IP connection and controls."""

    def __init__(self, window) -> None:
        super().__init__(window)
        content = self._make_scrollable()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)

        heading = QVBoxLayout()
        heading.setSpacing(4)
        title = QLabel("Devices")
        title.setObjectName("title")
        subtitle = QLabel("Manage local network discovery, pairing, and manual connections.")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(subtitle)
        layout.addLayout(heading)

        info = QFrame()
        info.setObjectName("card")
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(18, 16, 18, 16)
        info_layout.setSpacing(6)
        info_title = QLabel("THIS DEVICE")
        info_title.setObjectName("cardTitle")
        self.state_label = QLabel("Disconnected")
        self.state_label.setObjectName("cardValue")
        self.device_label = QLabel("")
        self.device_label.setObjectName("subtitle")
        self.device_label.setWordWrap(True)
        info_layout.addWidget(info_title)
        info_layout.addWidget(self.state_label)
        info_layout.addWidget(self.device_label)
        layout.addWidget(info)

        service_card = QFrame()
        service_card.setObjectName("card")
        service_layout = QVBoxLayout(service_card)
        service_layout.setContentsMargins(18, 16, 18, 16)
        service_layout.setSpacing(10)
        service_title = QLabel("SERVICE & CONNECTION")
        service_title.setObjectName("cardTitle")
        service_layout.addWidget(service_title)
        service_row = QHBoxLayout()
        service_row.setSpacing(10)
        start = QPushButton("Start Service")
        start.setObjectName("primary")
        start.clicked.connect(self._start)
        stop = QPushButton("Stop Service")
        stop.clicked.connect(self._stop)
        sync = QPushButton("Sync with Peer")
        sync.clicked.connect(self._sync)
        disconnect = QPushButton("Disconnect")
        disconnect.clicked.connect(self._disconnect)
        for button in (start, stop, sync, disconnect):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            service_row.addWidget(button)
        service_row.addStretch(1)
        service_layout.addLayout(service_row)
        service_help = QLabel("Start the service to be discoverable. Manual IP works even when discovery is blocked.")
        service_help.setObjectName("subtitle")
        service_help.setWordWrap(True)
        service_layout.addWidget(service_help)
        layout.addWidget(service_card)

        discovered_card = QFrame()
        discovered_card.setObjectName("card")
        discovered_layout = QVBoxLayout(discovered_card)
        discovered_layout.setContentsMargins(18, 16, 18, 16)
        discovered_layout.setSpacing(10)
        discovered_title = QLabel("DISCOVERED / KNOWN DEVICES")
        discovered_title.setObjectName("cardTitle")
        discovered_layout.addWidget(discovered_title)
        self.devices = QListWidget()
        self.devices.setMaximumHeight(150)
        self.devices.setAlternatingRowColors(True)
        self.devices.itemSelectionChanged.connect(self._prefill_from_selection)
        discovered_layout.addWidget(self.devices)
        discovered_help = QLabel("Select a device to prefill its address and port for manual connection.")
        discovered_help.setObjectName("subtitle")
        discovered_help.setWordWrap(True)
        discovered_layout.addWidget(discovered_help)
        layout.addWidget(discovered_card)

        pairing_card = QFrame()
        pairing_card.setObjectName("card")
        pairing_layout = QVBoxLayout(pairing_card)
        pairing_layout.setContentsMargins(18, 16, 18, 16)
        pairing_layout.setSpacing(10)
        pairing_title = QLabel("PAIRING")
        pairing_title.setObjectName("cardTitle")
        pairing_layout.addWidget(pairing_title)
        pairing = QHBoxLayout()
        pairing.setSpacing(10)
        self.pair_button = QPushButton("Generate Pairing Code")
        self.pair_button.clicked.connect(self._pair)
        self.copy_code_button = QPushButton("Copy Code")
        self.copy_code_button.clicked.connect(self._copy_pairing_code)
        self.code_label = QLabel("No active pairing code")
        self.code_label.setObjectName("subtitle")
        self.code_label.setWordWrap(True)
        pairing.addWidget(self.pair_button)
        pairing.addWidget(self.copy_code_button)
        pairing.addWidget(self.code_label, 1)
        pairing_layout.addLayout(pairing)
        pairing_help = QLabel("Pairing is required before first connection. Discovery alone does not grant trust.")
        pairing_help.setObjectName("subtitle")
        pairing_help.setWordWrap(True)
        pairing_layout.addWidget(pairing_help)
        layout.addWidget(pairing_card)

        manual_card = QFrame()
        manual_card.setObjectName("card")
        manual_layout = QVBoxLayout(manual_card)
        manual_layout.setContentsMargins(18, 16, 18, 16)
        manual_layout.setSpacing(10)
        manual_title = QLabel("MANUAL CONNECTION")
        manual_title.setObjectName("cardTitle")
        manual_layout.addWidget(manual_title)
        manual = QHBoxLayout()
        manual.setSpacing(10)
        self.ip = QLineEdit(self)
        self.ip.setPlaceholderText("Peer IP address")
        self.port = QSpinBox(self)
        self.port.setRange(1, 65535)
        self.port.setValue(47821)
        self.code = QLineEdit(self)
        self.code.setPlaceholderText("Pairing code (first connection)")
        connect = QPushButton("Connect Manually")
        connect.setObjectName("primary")
        connect.clicked.connect(self._connect)
        manual.addWidget(self.ip, 2)
        manual.addWidget(self.port, 1)
        manual.addWidget(self.code, 2)
        manual.addWidget(connect)
        manual_layout.addLayout(manual)
        note = QLabel(
            "Use the peer's local IP address and port. If a code is required, enter the one shown on the peer."
        )
        note.setWordWrap(True)
        note.setObjectName("subtitle")
        manual_layout.addWidget(note)
        layout.addWidget(manual_card)
        layout.addStretch(1)
        self.refresh()

    @property
    def network(self):
        return self.window.network

    def _start(self) -> None:
        try:
            self.network.start_service(port=self.port.value())
        except OSError as exc:
            QMessageBox.warning(self, "Cannot start service", str(exc))
        self.refresh()

    def _stop(self) -> None:
        self.network.stop_service()
        self.refresh()

    def _sync(self) -> None:
        if self.window.busy:
            return
        self.window.busy = True
        try:
            reports = self.network.sync_with_peer(None)
            self.window.home.show_result(reports)
            self.window._on_sync_finished(reports)
        except Exception as exc:
            self.window.busy = False
            QMessageBox.warning(self, "Network sync failed", str(exc))
        self.refresh()

    def _disconnect(self) -> None:
        self.network.disconnect()
        self.refresh()

    def _pair(self) -> None:
        code = self.network.generate_pairing_code()
        self.code_label.setText(f"Active code: {code}")

    def _copy_pairing_code(self) -> None:
        text = self.code_label.text().replace("Active code:", "").strip()
        if not text or text == "No active pairing code":
            QMessageBox.information(self, "No pairing code", "Generate a pairing code first.")
            return
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(text)
            self.window.statusBar().showMessage("Pairing code copied to clipboard", 3000)

    def _prefill_from_selection(self) -> None:
        items = self.devices.selectedItems()
        if not items:
            return
        label = items[0].text()
        # Label format ends with "[address:port]".
        if "[" in label and "]" in label:
            addr_port = label.rsplit("[", 1)[-1].rstrip("]")
            if ":" in addr_port:
                host, port_text = addr_port.rsplit(":", 1)
                if host and host != "manual":
                    self.ip.setText(host)
                if port_text.isdigit():
                    self.port.setValue(int(port_text))

    def _connect(self) -> None:
        host = self.ip.text().strip()
        if not host:
            QMessageBox.warning(self, "Missing address", "Enter the peer IP address.")
            return
        try:
            self.network.connect(host, self.port.value(), self.code.text().strip() or None)
        except Exception as exc:
            QMessageBox.warning(self, "Connection failed", str(exc))
        self.refresh()

    def refresh(self) -> None:
        info = self.network.state_info()
        peer = info.get("peer") or {}
        self.state_label.setText(info["state"].upper())
        self.device_label.setText(
            f"This device: {info['device_name']} ({info['device_id'][:12]}) · "
            f"port {info['port']} · peer: {peer.get('name', 'none')}"
        )
        selected = {
            item.data(Qt.ItemDataRole.UserRole) for item in self.devices.selectedItems()
        }
        self.devices.clear()
        for device in info.get("discovered") or []:
            label = (
                f"{device.get('name', 'Unknown')} — {device.get('device_id', '')[:12]} "
                f"[{device.get('address') or 'manual'}:{device.get('port')}]"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, device.get("device_id"))
            self.devices.addItem(item)
            if device.get("device_id") in selected:
                item.setSelected(True)
