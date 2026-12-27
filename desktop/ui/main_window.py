"""Main window: navigation, live status, background sync and protection dialogs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from shared.constants import APP_NAME, TAGLINE, VERSION

from desktop.network.manager import NetworkManager

from .dialogs import ConflictDialog, DeletionDialog
from .pages import DevicesPage, FoldersPage, HistoryPage, HomePage, SettingsPage
from .theme import stylesheet


class SyncWorker(QObject):
    """Runs engine.sync() off the GUI thread."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, engine) -> None:
        super().__init__()
        self.engine = engine

    @Slot(object)
    def run_sync(self, pair_ids) -> None:
        try:
            reports = self.engine.sync(pair_ids)
        except Exception as exc:
            self.failed.emit(str(exc))
            self.finished.emit([])
        else:
            self.finished.emit(reports)


class MainWindow(QMainWindow):
    """SyncLink desktop shell."""

    sync_requested = Signal(object)
    folder_changed = Signal(object)

    def __init__(self, engine) -> None:
        super().__init__()
        self.engine = engine
        self.busy = False
        self._dialog_open = False
        self.network = NetworkManager(
            engine, Path(engine.db.db_path).parent, logger=engine.logger
        )
        self.setWindowTitle(f"{APP_NAME} — {TAGLINE}")
        self.setMinimumSize(980, 680)
        self.setStyleSheet(stylesheet())

        central = QWidget()
        central.setObjectName("root")
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(248)
        sidebar.setMaximumWidth(292)
        sidebar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(20, 24, 20, 20)
        side_layout.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(12)
        mark = QLabel("⇄")
        mark.setObjectName("brandMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setToolTip(APP_NAME)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(2)
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        tagline = QLabel(TAGLINE.upper())
        tagline.setObjectName("tagline")
        tagline.setWordWrap(True)
        brand_text.addWidget(brand)
        brand_text.addWidget(tagline)
        brand_row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        brand_row.addLayout(brand_text, 1)
        side_layout.addLayout(brand_row)

        side_layout.addSpacing(22)
        nav_label = QLabel("NAVIGATION")
        nav_label.setObjectName("sidebarSection")
        side_layout.addWidget(nav_label)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.pages: list[QWidget] = []
        nav_items = (
            ("Home", "⌂", HomePage),
            ("Folders", "▣", FoldersPage),
            ("History", "◷", HistoryPage),
            ("Settings", "⚙", SettingsPage),
            ("Devices", "◈", DevicesPage),
        )
        for index, (label, icon, page_cls) in enumerate(nav_items):
            button = QPushButton(f"{icon}   {label}")
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setChecked(index == 0)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(42)
            button.setToolTip(f"Open {label}")
            self.nav_group.addButton(button, index)
            button.clicked.connect(lambda checked=False, i=index: self._navigate(i))
            side_layout.addWidget(button)
            self.pages.append(page_cls(self))
        side_layout.addStretch(1)

        meta = QLabel("Local sync · Stage 6")
        meta.setObjectName("sidebarMeta")
        side_layout.addWidget(meta)
        version = QLabel(f"v{VERSION}")
        version.setObjectName("versionPill")
        version.setToolTip(f"{APP_NAME} desktop v{VERSION}")
        side_layout.addWidget(version, 0, Qt.AlignmentFlag.AlignLeft)
        root_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        for page in self.pages:
            self.stack.addWidget(page)
        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar(self))
        self.refresh_all()

        self.thread = QThread(self)
        self.worker = SyncWorker(engine)
        self.worker.moveToThread(self.thread)
        self.sync_requested.connect(self.worker.run_sync)
        self.worker.finished.connect(self._on_sync_finished)
        self.worker.failed.connect(self._on_sync_failed)
        self.thread.start()

        from desktop.file_watcher import FileWatcher

        self.watcher = FileWatcher(engine, interval=max(1.0, engine.get_settings().poll_interval))
        self.watcher.start(lambda ids: self.folder_changed.emit(ids))
        self.folder_changed.connect(self._on_folder_changed)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._periodic_refresh)
        self.timer.start(2000)
        status = self.statusBar()
        status.setSizeGripEnabled(False)
        status.showMessage(f"Ready · SyncLink v{VERSION} · Offline-first synchronization")

    # ------------------------------------------------------------------ actions
    def _navigate(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.pages[index].refresh()

    def request_sync(self, pair_ids) -> None:
        if self.busy:
            return
        self.busy = True
        self.home.sync_button.setEnabled(False)
        self.statusBar().showMessage("Synchronizing…")
        self.sync_requested.emit(pair_ids)

    @property
    def home(self) -> HomePage:
        return self.pages[0]

    @Slot(object)
    def _on_folder_changed(self, pair_ids) -> None:
        network = getattr(self.engine, "network", None)
        if network is not None:
            network.notify_folder_changed(pair_ids or [])
        if self.busy or not self.engine.get_settings().auto_sync:
            return
        self.request_sync(pair_ids or None)

    @Slot(object)
    def _on_sync_finished(self, reports) -> None:
        self.busy = False
        self.home.show_result(reports)
        self.refresh_all()
        transfers = sum(report.transferred for report in reports)
        conflicts = sum(report.conflicts for report in reports)
        errors = sum(report.errors for report in reports)
        self.statusBar().showMessage(
            f"Sync complete — {transfers} transferred, {conflicts} conflicts, {errors} errors"
        )
        QTimer.singleShot(150, self._show_pending_requests)

    @Slot(str)
    def _on_sync_failed(self, message: str) -> None:
        self.busy = False
        self.statusBar().showMessage(f"Sync failed: {message}")
        QMessageBox.warning(self, "Synchronization failed", message)

    def _show_pending_requests(self) -> None:
        if self._dialog_open:
            return
        conflicts = self.engine.get_conflicts()
        if not conflicts:
            return
        conflict = conflicts[0]
        self._dialog_open = True
        try:
            if conflict.is_deletion:
                dialog = DeletionDialog(conflict, self)
                if dialog.exec() == dialog.Accepted and dialog.confirmed is not None:
                    self.engine.conflicts.resolve_deletion(conflict.id, dialog.confirmed)
            else:
                dialog = ConflictDialog(conflict, self)
                if dialog.exec() == dialog.Accepted and dialog.action:
                    self.engine.conflicts.resolve(
                        conflict.id, dialog.action, **dialog.resolution_kwargs()
                    )
        except Exception as exc:
            QMessageBox.warning(self, "Could not resolve", str(exc))
        finally:
            self._dialog_open = False
            self.refresh_all()
        QTimer.singleShot(150, self._show_pending_requests)

    def refresh_all(self) -> None:
        for page in self.pages:
            page.refresh()

    def _periodic_refresh(self) -> None:
        if self.busy or self._dialog_open:
            return
        self.pages[self.stack.currentIndex()].refresh()
        status = self.engine.status()
        self.statusBar().showMessage(
            f"{status['folders']} folders · {status['pending']} pending · "
            f"{status['conflicts']} conflicts · network {self.network.state} · "
            f"last sync {status['last_sync_at'] or 'never'}"
        )

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.network.stop_service()
        self.watcher.stop()
        self.thread.quit()
        self.thread.wait(3000)
        super().closeEvent(event)
