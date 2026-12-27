"""Modal dialogs for adding folders and resolving protection requests."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from desktop.file_safety import PathValidationError, validate_relative_path
from shared.constants import DEVICE_LAPTOP, DEVICE_OTHER
from shared.models import Conflict


class AddFolderDialog(QDialog):
    """Collect two local roots that simulate two devices."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add folder pair")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("Add a folder pair")
        title.setObjectName("title")
        subtitle = QLabel(
            "Choose two local folders to keep in sync. SyncLink stores only metadata for the pair; your files stay where they are."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        form_card = QFrame()
        form_card.setObjectName("card")
        form = QFormLayout(form_card)
        form.setContentsMargins(16, 16, 16, 16)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(12)

        self.name = QLineEdit(self)
        self.name.setPlaceholderText("e.g. Work documents")
        self.laptop = QLineEdit(self)
        self.laptop.setPlaceholderText("Laptop folder")
        self.other = QLineEdit(self)
        self.other.setPlaceholderText("Other device folder (simulated locally)")

        form.addRow("Name", self.name)
        form.addRow("Laptop folder", self._with_browse(self.laptop, "Laptop folder"))
        form.addRow("Other device folder", self._with_browse(self.other, "Other device folder"))
        layout.addWidget(form_card)

        note = QLabel(
            "For this milestone both folders are local directories. Removing a pair later never deletes files on disk."
        )
        note.setWordWrap(True)
        note.setObjectName("subtitle")
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _with_browse(self, field: QLineEdit, title: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(field)
        browse = QPushButton("Browse…", self)
        browse.clicked.connect(lambda: self._browse(field, title))
        row.addWidget(browse)
        return row

    @staticmethod
    def _browse(field: QLineEdit, title: str) -> None:
        chosen = QFileDialog.getExistingDirectory(None, title)
        if chosen:
            field.setText(chosen)

    def _accept(self) -> None:
        if not self.name.text().strip() or not self.laptop.text().strip() or not self.other.text().strip():
            QMessageBox.warning(self, "Missing information", "All three fields are required.")
            return
        self.accept()

    def values(self) -> tuple[str, str, str]:
        return self.name.text().strip(), self.laptop.text().strip(), self.other.text().strip()


class ConflictDialog(QDialog):
    """Show both versions and ask the user which version to keep."""

    def __init__(self, conflict: Conflict, parent=None) -> None:
        super().__init__(parent)
        self.conflict = conflict
        self.action: str | None = None
        self.new_path: str | None = None
        self.setWindowTitle("Resolve file conflict")
        self.setMinimumWidth(680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("Resolve file conflict")
        title.setObjectName("title")
        summary = QLabel(
            "Both versions changed. Choose which version to keep. Your choice is applied safely and recorded in history."
        )
        summary.setObjectName("subtitle")
        summary.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(summary)

        meta = QFrame()
        meta.setObjectName("card")
        meta_layout = QVBoxLayout(meta)
        meta_layout.setContentsMargins(14, 12, 14, 12)
        meta_layout.setSpacing(4)
        meta_layout.addWidget(QLabel(f"<b>File:</b> {conflict.rel_path}"))
        meta_layout.addWidget(QLabel(f"<b>Detected:</b> {conflict.created_at}"))
        meta_layout.addWidget(
            QLabel(f"<b>Common ancestor SHA-256:</b> {conflict.ancestor_hash or 'unknown'}")
        )
        layout.addWidget(meta)

        versions = QHBoxLayout()
        versions.setSpacing(12)
        versions.addWidget(self._side_card("Laptop version", conflict.laptop))
        versions.addWidget(self._side_card("Other Device version", conflict.other))
        layout.addLayout(versions)

        rename_row = QHBoxLayout()
        rename_row.setSpacing(10)
        rename_row.addWidget(QLabel("Rename source:"))
        self.rename_source = QComboBox(self)
        self.rename_source.addItem("Laptop version", DEVICE_LAPTOP)
        self.rename_source.addItem("Other Device version", DEVICE_OTHER)
        rename_row.addWidget(self.rename_source)
        rename_row.addStretch(1)
        layout.addLayout(rename_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for label, action, primary in (
            ("Keep Laptop Version", "keep_laptop", False),
            ("Keep Other Device Version", "keep_other", False),
            ("Keep Both Files", "keep_both", True),
            ("Rename manually…", "rename", False),
        ):
            button = QPushButton(label, self)
            if primary:
                button.setObjectName("primary")
            button.clicked.connect(lambda checked=False, a=action: self._choose(a))
            buttons.addWidget(button)
        layout.addLayout(buttons)

        cancel = QPushButton("Ask again later", self)
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)

    @staticmethod
    def _side_card(title: str, snapshot) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(6)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        card_layout.addWidget(heading)
        if not snapshot.exists:
            body = QLabel("Missing on this device")
            body.setWordWrap(True)
            card_layout.addWidget(body)
        else:
            for label, value in (
                ("Date", snapshot.modified_at),
                ("Size", f"{snapshot.size} bytes"),
                ("Version", str(snapshot.version)),
                ("SHA-256", str(snapshot.sha256)),
            ):
                row = QLabel(f"<b>{label}:</b> {value}")
                row.setWordWrap(True)
                row.setTextInteractionFlags(row.textInteractionFlags())
                card_layout.addWidget(row)
        card_layout.addStretch(1)
        return card

    def _choose(self, action: str) -> None:
        if action == "rename":
            default = Path(self.conflict.rel_path).stem + " (resolved)" + Path(self.conflict.rel_path).suffix
            name, accepted = QInputDialog.getText(
                self, "Rename conflicted file", "New file name (relative to folder root):", text=default
            )
            if not accepted:
                return
            try:
                self.new_path = validate_relative_path(name)
            except PathValidationError as exc:
                QMessageBox.warning(self, "Invalid name", str(exc))
                return
        self.action = action
        self.accept()

    def resolution_kwargs(self) -> dict[str, str]:
        kwargs: dict[str, str] = {}
        if self.action == "rename" and self.new_path:
            kwargs["new_path"] = self.new_path
            kwargs["source"] = self.rename_source.currentData()
        return kwargs


class DeletionDialog(QDialog):
    """Ask whether the surviving copy of a deleted file should be removed."""

    def __init__(self, conflict: Conflict, parent=None) -> None:
        super().__init__(parent)
        self.conflict = conflict
        self.confirmed: bool | None = None
        self.setWindowTitle("Deletion needs confirmation")
        self.setMinimumWidth(580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("Deletion needs confirmation")
        title.setObjectName("title")
        subtitle = QLabel(
            "A file was deleted on one side but still exists on the other. SyncLink will not delete anything without your choice."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        details_card = QFrame()
        details_card.setObjectName("card")
        details_layout = QVBoxLayout(details_card)
        details_layout.setContentsMargins(14, 12, 14, 12)
        details_layout.setSpacing(6)
        details_layout.addWidget(QLabel(f"<b>File:</b> {conflict.rel_path}"))
        deleted = conflict.source_device
        details = conflict.details or {}
        details_layout.addWidget(
            QLabel(
                f"<b>Deleted on:</b> {deleted}<br>"
                f"<b>Deleted at:</b> {details.get('deleted_at', conflict.created_at)}<br>"
                f"<b>Recorded SHA-256:</b> {details.get('deleted_hash', 'unknown')}"
            )
        )
        layout.addWidget(details_card)

        survivor = conflict.laptop if conflict.laptop.exists else conflict.other
        survivor_card = QFrame()
        survivor_card.setObjectName("card")
        survivor_layout = QVBoxLayout(survivor_card)
        survivor_layout.setContentsMargins(14, 12, 14, 12)
        survivor_layout.setSpacing(6)
        survivor_title = QLabel("SURVIVING COPY")
        survivor_title.setObjectName("cardTitle")
        survivor_layout.addWidget(survivor_title)
        if survivor.exists:
            survivor_layout.addWidget(
                QLabel(
                    f"<b>Location:</b> {survivor.device}<br>"
                    f"<b>Date:</b> {survivor.modified_at}<br>"
                    f"<b>Size:</b> {survivor.size} bytes<br>"
                    f"<b>SHA-256:</b> {survivor.sha256}"
                )
            )
            survivor_layout.addWidget(QLabel("The surviving copy has NOT been deleted."))
        else:
            survivor_layout.addWidget(QLabel("No surviving copy exists; nothing will be deleted."))
        layout.addWidget(survivor_card)

        confirm = QPushButton("Delete the other copy (move to quarantine)", self)
        confirm.setObjectName("danger")
        confirm.clicked.connect(lambda: self._answer(True))
        keep = QPushButton("Keep it — restore the deleted copy", self)
        keep.setObjectName("primary")
        keep.clicked.connect(lambda: self._answer(False))
        later = QPushButton("Ask again later", self)
        later.clicked.connect(self.reject)
        layout.addWidget(confirm)
        layout.addWidget(keep)
        layout.addWidget(later)

    def _answer(self, confirmed: bool) -> None:
        self.confirmed = confirmed
        self.accept()
