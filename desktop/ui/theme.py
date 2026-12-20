"""Dark navy theme shared by all SyncLink screens."""

from __future__ import annotations

NAVY = "#0B1628"
PANEL = "#111F35"
PANEL_LIGHT = "#172943"
ACCENT = "#3B82F6"
ACCENT_HOVER = "#5B9BFF"
TEXT = "#E8EEF7"
MUTED = "#93A6C4"
BORDER = "#223654"
DANGER = "#EF6B73"
SUCCESS = "#43D18A"
WARNING = "#F5B942"


def stylesheet() -> str:
    """Return the Qt stylesheet for the application."""
    return f"""
    QMainWindow, QWidget#root {{
        background: {NAVY};
        color: {TEXT};
        font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif;
        font-size: 13px;
    }}
    QFrame#sidebar {{
        background: {PANEL};
        border-right: 1px solid {BORDER};
    }}
    QFrame#card {{
        background: {PANEL};
        border: 1px solid {BORDER};
        border-radius: 10px;
    }}
    QLabel#brand {{
        color: {TEXT};
        font-size: 22px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    QLabel#tagline {{
        color: {ACCENT};
        font-size: 11px;
        letter-spacing: 2px;
    }}
    QLabel#title {{ color: {TEXT}; font-size: 20px; font-weight: 600; }}
    QLabel#subtitle {{ color: {MUTED}; font-size: 12px; }}
    QLabel#cardTitle {{ color: {MUTED}; font-size: 11px; letter-spacing: 1px; }}
    QLabel#cardValue {{ color: {TEXT}; font-size: 26px; font-weight: 600; }}
    QLabel#badge {{ color: {ACCENT}; font-weight: 600; }}
    QPushButton {{
        background: {PANEL_LIGHT};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 7px;
        padding: 8px 14px;
    }}
    QPushButton:hover {{ background: {BORDER}; }}
    QPushButton:disabled {{ color: {MUTED}; background: {PANEL}; }}
    QPushButton#primary {{
        background: {ACCENT};
        color: #FFFFFF;
        border: 1px solid {ACCENT};
        font-weight: 600;
    }}
    QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#nav {{
        background: transparent;
        border: 0;
        border-radius: 7px;
        text-align: left;
        padding: 11px 16px;
        color: {MUTED};
        font-size: 14px;
    }}
    QPushButton#nav:checked {{ background: {PANEL_LIGHT}; color: {ACCENT}; font-weight: 600; }}
    QPushButton#nav:hover {{ color: {TEXT}; }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {PANEL_LIGHT};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 6px;
        padding: 7px 10px;
    }}
    QComboBox::drop-down {{ border: 0; }}
    QCheckBox {{ color: {TEXT}; spacing: 8px; }}
    QCheckBox::indicator {{
        width: 17px; height: 17px;
        border: 1px solid {BORDER};
        border-radius: 4px;
        background: {PANEL_LIGHT};
    }}
    QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
    QListWidget, QTableWidget {{
        background: {PANEL};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 8px;
        gridline-color: {BORDER};
        selection-background-color: {PANEL_LIGHT};
        selection-color: {ACCENT};
        padding: 4px;
    }}
    QListWidget::item {{ padding: 9px; border-bottom: 1px solid {BORDER}; }}
    QHeaderView::section {{
        background: {PANEL_LIGHT};
        color: {MUTED};
        border: 0;
        padding: 8px;
        font-weight: 600;
    }}
    QScrollBar:vertical {{ background: {PANEL}; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; }}
    QStatusBar {{ color: {MUTED}; background: {NAVY}; }}
    QMessageBox {{ background: {NAVY}; }}
    """
