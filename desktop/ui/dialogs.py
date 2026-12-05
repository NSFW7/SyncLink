"""Modal dialogs for adding folders and resolving protection requests."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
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
        self.setMinimumWidth(520)
        layout = QFormLayout(self)
        self.name = QLineEdit(self)
        self.name.setPlaceholderText("e.g. Work documents")
        self.laptop = QLineEdit(self)
        self.laptop.setPlaceholderText("Laptop folder")
        self.other = QLineEdit(self)
        self.other.setPlaceholderText("Other device folder (simulated locally)")

        layout.addRow("Name", self.name)
        layout.addRow("Laptop folder", self._with_browse(self.laptop, "Laptop folder"))
        layout.addRow("Other device folder", self._with_browse(self.other, "Other device folder"))
        note = QLabel(
            "For this milestone both folders are local directories. Files are never "
            "deleted from either folder when a pair is removed."
        )
        note.setWordWrap(True)
        layout.addRow(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _with_browse(self, field: QLineEdit, title: str) -> QHBoxLayout:
        row = QHBoxLayout()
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
        self.setMinimumWidth(600)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"<b>File:</b> {conflict.rel_path}"))
        layout.addWidget(QLabel(f"<b>Detected:</b> {conflict.created_at}"))
        layout.addWidget(
            QLabel(f"<b>Common ancestor SHA-256:</b> {conflict.ancestor_hash or 'unknown'}")
        )
        layout.addWidget(self._side_box("Laptop version", conflict.laptop))
        layout.addWidget(self._side_box("Other Device version", conflict.other))

        rename_row = QHBoxLayout()
        rename_row.addWidget(QLabel("Rename source:"))
        self.rename_source = QComboBox(self)
        self.rename_source.addItem("Laptop version", DEVICE_LAPTOP)
        self.rename_source.addItem("Other Device version", DEVICE_OTHER)
        rename_row.addWidget(self.rename_source)
        layout.addLayout(rename_row)

        buttons = QHBoxLayout()
        for label, action in (
            ("Keep Laptop Version", "keep_laptop"),
            ("Keep Other Device Version", "keep_other"),
            ("Keep Both Files", "keep_both"),
            ("Rename manually…", "rename"),
        ):
            button = QPushButton(label, self)
            button.clicked.connect(lambda checked=False, a=action: self._choose(a))
            buttons.addWidget(button)
        layout.addLayout(buttons)
        cancel = QPushButton("Ask again later", self)
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)

    @staticmethod
    def _side_box(title: str, snapshot) -> QLabel:
        if not snapshot.exists:
            text = f"<b>{title}</b><br>Missing on this device"
        else:
            text = (
                f"<b>{title}</b><br>"
                f"Date: {snapshot.modified_at}<br>"
                f"Size: {snapshot.size} bytes<br>"
                f"Version: {snapshot.version}<br>"
                f"SHA-256: {snapshot.sha256}"
            )
        label = QLabel(text)
        label.setWordWrap(True)
        return label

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
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"<b>File:</b> {conflict.rel_path}"))
        deleted = conflict.source_device
        details = conflict.details or {}
        layout.addWidget(
            QLabel(
                f"Deleted on: <b>{deleted}</b><br>"
                f"Deleted at: {details.get('deleted_at', conflict.created_at)}<br>"
                f"Recorded SHA-256: {details.get('deleted_hash', 'unknown')}"
            )
        )
        survivor = conflict.laptop if conflict.laptop.exists else conflict.other
        if survivor.exists:
            layout.addWidget(
                QLabel(
                    f"Surviving copy: {survivor.device}<br>"
                    f"Date: {survivor.modified_at}<br>"
                    f"Size: {survivor.size} bytes<br>"
                    f"SHA-256: {survivor.sha256}<br>"
                    "The surviving copy has NOT been deleted."
                )
            )
        else:
            layout.addWidget(QLabel("No surviving copy exists; nothing will be deleted."))
        confirm = QPushButton("Delete the other copy (move to quarantine)", self)
        confirm.clicked.connect(lambda: self._answer(True))
        keep = QPushButton("Keep it — restore the deleted copy", self)
        keep.clicked.connect(lambda: self._answer(False))
        later = QPushButton("Ask again later", self)
        later.clicked.connect(self.reject)
        layout.addWidget(confirm)
        layout.addWidget(keep)
        layout.addWidget(later)

    def _answer(self, confirmed: bool) -> None:
        self.confirmed = confirmed
        self.accept()
