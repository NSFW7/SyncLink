"""Smoke test proving the UI reads and updates real engine state."""

from __future__ import annotations

import time

import pytest

from conftest import write_file


def test_ui_reflects_real_sync_state(engine_pair, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from desktop.ui.main_window import MainWindow

    engine, pair, laptop, other = engine_pair
    write_file(laptop / "ui.txt", "from UI test")
    app = QApplication.instance() or QApplication([])
    window = MainWindow(engine)
    try:
        assert window.home.folder_value.text() == "1 / 1"
        window.request_sync(None)
        deadline = time.time() + 5
        while window.busy and time.time() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert not window.busy
        assert (other / "ui.txt").read_text() == "from UI test"
        window.stack.setCurrentIndex(3)
        window.pages[3].refresh()
        assert window.pages[3].auto_sync.isChecked() is False
        devices_page = window.pages[4]
        devices_page.refresh()
        assert "DISCONNECTED" in devices_page.state_label.text()
        devices_page.pair_button.click()
        assert "Active code" in devices_page.code_label.text()
        assert window.network.pairing_pending()
        assert window.home.network_value.text().startswith("DISCONNECTED")
    finally:
        window.close()
    _ = qtWidgets
