"""The four SyncLink screens, populated from real engine state."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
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


def _card(title: str) -> tuple[QFrame, QLabel]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    label = QLabel(title)
    label.setObjectName("cardTitle")
    value = QLabel("—")
    value.setObjectName("cardValue")
    layout.addWidget(label)
    layout.addWidget(value)
    frame.setMinimumHeight(94)
    return frame, value


class HomePage(Page):
    """Dashboard with device status and live synchronization counters."""

    def __init__(self, window) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(18)
        title = QLabel("Home")
        title.setObjectName("title")
        subtitle = QLabel("Your Offline Sync App · Desktop Core v0.1")
        subtitle.setObjectName("subtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.device_card, self.device_value = _card("DEVICE STATUS")
        self.folder_card, self.folder_value = _card("SYNCED FOLDERS")
        self.pending_card, self.pending_value = _card("PENDING CHANGES")
        self.conflict_card, self.conflict_value = _card("OPEN CONFLICTS")
        self.sync_card, self.sync_value = _card("LAST SYNCHRONIZATION")
        self.network_card, self.network_value = _card("NETWORK STATE")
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
        layout.addLayout(grid)

        actions = QHBoxLayout()
        self.sync_button = QPushButton("Sync Now")
        self.sync_button.setObjectName("primary")
        self.sync_button.setMinimumHeight(42)
        self.sync_button.clicked.connect(lambda: self.window.request_sync(None))
        actions.addWidget(self.sync_button)
        actions.addStretch(1)
        self.result = QLabel("")
        self.result.setObjectName("subtitle")
        actions.addWidget(self.result)
        layout.addLayout(actions)

        self.history_label = QLabel("Recent activity")
        self.history_label.setObjectName("cardTitle")
        layout.addWidget(self.history_label)
        self.activity = QListWidget()
        self.activity.setMaximumHeight(180)
        layout.addWidget(self.activity)
        layout.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        status = self.engine.status()
        pairs = status["pairs"]
        roots_ready = bool(pairs) and all(
            Path(pair["laptop_root"]).is_dir() and Path(pair["other_root"]).is_dir()
            for pair in pairs
        )
        self.device_value.setText("Ready" if roots_ready else "Not configured")
        self.folder_value.setText(f"{status['active_folders']} / {status['folders']}")
        self.pending_value.setText(str(status["pending"]))
        self.conflict_value.setText(str(status["conflicts"]))
        self.sync_value.setText(friendly_time(status["last_sync_at"]))
        network = getattr(self.window, "network", None)
        if network is not None:
            peer = network.peer
            self.network_value.setText(
                network.state.upper() if peer is None else f"{network.state.upper()}\n{peer.name}"
            )
        else:
            self.network_value.setText("Unavailable")
        self.sync_button.setEnabled(not self.window.busy)
        self.activity.clear()
        names = {pair["id"]: pair["name"] for pair in pairs}
        for entry in self.engine.get_history(limit=6):
            folder = names.get(entry.pair_id, "Removed folder")
            label = f"{friendly_time(entry.timestamp)}  ·  {entry.event_type}  ·  {entry.rel_path or folder}"
            self.activity.addItem(label)

    def show_result(self, reports) -> None:
        """Display a short aggregate of the last sync run."""
        if not reports:
            self.result.setText("No folders registered")
            return
        transfers = sum(report.transferred for report in reports)
        conflicts = sum(report.conflicts for report in reports)
        errors = sum(report.errors for report in reports)
        self.result.setText(
            f"Last run: {transfers} transferred · {conflicts} conflicts · {errors} errors"
        )


class FoldersPage(Page):
    """Manage up to ten folder pairs with pause/resume controls."""

    def __init__(self, window) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        title = QLabel("Folders")
        title.setObjectName("title")
        self.subtitle = QLabel("")
        self.subtitle.setObjectName("subtitle")
        layout.addWidget(title)
        layout.addWidget(self.subtitle)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.list)

        controls = QHBoxLayout()
        add = QPushButton("Add Folder")
        add.setObjectName("primary")
        add.clicked.connect(self._add)
        remove = QPushButton("Remove Folder")
        remove.clicked.connect(self._remove)
        pause = QPushButton("Pause")
        pause.clicked.connect(lambda: self._set_paused(True))
        resume = QPushButton("Resume")
        resume.clicked.connect(lambda: self._set_paused(False))
        sync = QPushButton("Sync Selected")
        sync.clicked.connect(self._sync_selected)
        for button in (add, remove, pause, resume, sync):
            controls.addWidget(button)
        controls.addStretch(1)
        layout.addLayout(controls)
        note = QLabel("Removing a folder clears SyncLink metadata only — your files are left untouched.")
        note.setObjectName("subtitle")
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
        self.subtitle.setText(f"{len(pairs)} of {MAX_FOLDERS} folder pairs")
        selected = set(self._selected_ids())
        self.list.clear()
        for pair in pairs:
            label = (
                f"{pair.name}  [{pair.status.upper()}]\n"
                f"   Laptop: {pair.laptop_root}\n"
                f"   Other:  {pair.other_root}   ·   {pair.pending_count} pending, "
                f"{pair.conflict_count} conflicts"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, pair.id)
            if pair.status == STATUS_PAUSED or pair.paused:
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
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        title = QLabel("History")
        title.setObjectName("title")
        layout.addWidget(title)
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Filter:"))
        self.filter = QComboBox(self)
        for label, _ in self.FILTERS:
            self.filter.addItem(label)
        self.filter.currentIndexChanged.connect(self.refresh)
        filter_row.addWidget(self.filter)
        filter_row.addStretch(1)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(["Time", "Event", "File", "Folder", "Details"])
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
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
                entry.event_type,
                entry.rel_path or "—",
                names.get(entry.pair_id, "Removed folder"),
                entry.details,
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))


class SettingsPage(Page):
    """Persisted preferences: auto sync, conflict policy, startup and logging."""

    def __init__(self, window) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        title = QLabel("Settings")
        title.setObjectName("title")
        layout.addWidget(title)

        self.auto_sync = QCheckBox("Auto Sync — run a sync when folder contents change", self)
        self.startup_minimized = QCheckBox("Start minimized to the system tray area", self)
        layout.addWidget(self.auto_sync)
        layout.addWidget(self.startup_minimized)

        policy_row = QHBoxLayout()
        policy_row.addWidget(QLabel("Conflict handling:"))
        self.policy = QComboBox(self)
        policy_labels = {
            POLICY_ASK: "Ask every time (recommended)",
            "keep_laptop": "Always keep Laptop version",
            "keep_other": "Always keep Other Device version",
            "keep_both": "Always keep both files",
        }
        for key in CONFLICT_POLICIES:
            self.policy.addItem(policy_labels.get(key, key), key)
        policy_row.addWidget(self.policy)
        policy_row.addStretch(1)
        layout.addLayout(policy_row)

        log_row = QHBoxLayout()
        log_row.addWidget(QLabel("Log level:"))
        self.log_level = QComboBox(self)
        self.log_level.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        log_row.addWidget(self.log_level)
        log_row.addWidget(QLabel("Auto-sync poll interval (s):"))
        self.poll = QSpinBox(self)
        self.poll.setRange(1, 300)
        log_row.addWidget(self.poll)
        log_row.addStretch(1)
        layout.addLayout(log_row)

        save = QPushButton("Save Settings")
        save.setObjectName("primary")
        save.setMaximumWidth(180)
        save.clicked.connect(self._save)
        layout.addWidget(save)
        self.message = QLabel("")
        self.message.setObjectName("subtitle")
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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        title = QLabel("Devices")
        title.setObjectName("title")
        layout.addWidget(title)

        info = QFrame()
        info.setObjectName("card")
        info_layout = QVBoxLayout(info)
        self.state_label = QLabel("Network: disconnected")
        self.state_label.setObjectName("cardValue")
        self.device_label = QLabel("")
        self.device_label.setObjectName("subtitle")
        info_layout.addWidget(self.state_label)
        info_layout.addWidget(self.device_label)
        layout.addWidget(info)

        layout.addWidget(QLabel("Discovered / known devices"))
        self.devices = QListWidget()
        self.devices.setMaximumHeight(150)
        layout.addWidget(self.devices)

        service_row = QHBoxLayout()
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
            service_row.addWidget(button)
        layout.addLayout(service_row)

        pairing = QHBoxLayout()
        self.pair_button = QPushButton("Generate Pairing Code")
        self.pair_button.clicked.connect(self._pair)
        self.code_label = QLabel("No active pairing code")
        self.code_label.setObjectName("subtitle")
        pairing.addWidget(self.pair_button)
        pairing.addWidget(self.code_label)
        layout.addLayout(pairing)

        manual = QHBoxLayout()
        self.ip = QLineEdit(self)
        self.ip.setPlaceholderText("Peer IP address")
        self.port = QSpinBox(self)
        self.port.setRange(1, 65535)
        self.port.setValue(47821)
        self.code = QLineEdit(self)
        self.code.setPlaceholderText("Pairing code (first connection)")
        connect = QPushButton("Connect Manually")
        connect.clicked.connect(self._connect)
        manual.addWidget(self.ip)
        manual.addWidget(self.port)
        manual.addWidget(self.code)
        manual.addWidget(connect)
        layout.addLayout(manual)
        note = QLabel(
            "Discovery uses UDP broadcast and may be blocked by routers or phone hotspots. "
            "Manual IP always works when the peer service is reachable. Discovery does not "
            "grant trust — pair with the code shown on the peer."
        )
        note.setWordWrap(True)
        note.setObjectName("subtitle")
        layout.addWidget(note)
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
        self.state_label.setText(f"Network: {info['state'].upper()}")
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
