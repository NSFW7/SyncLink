"""Design tokens and Qt stylesheet for the SyncLink desktop UI.

This module is the single source of visual truth for the desktop shell.
It intentionally keeps the existing object names/selectors used by the UI.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Brand / color tokens
# ---------------------------------------------------------------------------
PRIMARY = "#2F7CF6"
PRIMARY_HOVER = "#4A93FF"
PRIMARY_PRESSED = "#1F67D6"
PRIMARY_SOFT = "#1A3A63"

NAVY = "#0B1F3A"
BG = "#0E1A2B"
BG_ELEVATED = "#132235"
CARD = "#16263C"
CARD_ALT = "#1A2C44"
BORDER = "#243A57"
BORDER_STRONG = "#34557D"

TEXT = "#EAF1FA"
TEXT_MUTED = "#9AB0C9"
TEXT_SUBTLE = "#7E95AE"

SUCCESS = "#1F9D63"
WARNING = "#D48A1D"
DANGER = "#D9534F"
DANGER_HOVER = "#E36A66"

WHITE = "#FFFFFF"
FOCUS = "#6AA9FF"
SELECTION = "#23466F"

# Typography / spacing tokens (used as reference; QSS consumes the values).
FONT_FAMILY = '"Segoe UI", "Inter", "Noto Sans", "DejaVu Sans", sans-serif'
RADIUS_SM = 6
RADIUS_MD = 10
RADIUS_LG = 14


def stylesheet() -> str:
    """Return the global Qt stylesheet for the application."""
    return f"""
    /* ------------------------------------------------------------------ */
    /* Base                                                               */
    /* ------------------------------------------------------------------ */
    QMainWindow, QWidget#root {{
        background: {BG};
        color: {TEXT};
        font-family: {FONT_FAMILY};
        font-size: 13px;
    }}
    QScrollArea#pageScroll {{
        background: transparent;
        border: none;
    }}
    QScrollArea#pageScroll > QWidget > QWidget {{
        background: {BG};
    }}
    QWidget {{
        outline: none;
    }}
    QLabel {{
        color: {TEXT};
        background: transparent;
    }}
    QToolTip {{
        background: {CARD_ALT};
        color: {TEXT};
        border: 1px solid {BORDER_STRONG};
        padding: 6px 8px;
        border-radius: 6px;
    }}

    /* ------------------------------------------------------------------ */
    /* Sidebar / brand                                                    */
    /* ------------------------------------------------------------------ */
    QFrame#sidebar {{
        background: {NAVY};
        border-right: 1px solid {BORDER};
    }}
    QLabel#brand {{
        color: {TEXT};
        font-size: 24px;
        font-weight: 700;
        letter-spacing: 0.5px;
    }}
    QLabel#brandMark {{
        color: {PRIMARY};
        font-size: 22px;
        font-weight: 700;
        background: rgba(47, 124, 246, 0.14);
        border: 1px solid rgba(47, 124, 246, 0.28);
        border-radius: 12px;
        padding: 0px;
        min-width: 40px;
        max-width: 40px;
        min-height: 40px;
        max-height: 40px;
    }}
    QLabel#tagline {{
        color: #8FB4E8;
        font-size: 10px;
        font-weight: 600;
        letter-spacing: 2px;
    }}
    QLabel#sidebarSection {{
        color: {TEXT_SUBTLE};
        font-size: 10px;
        font-weight: 700;
        letter-spacing: 1.4px;
        padding: 4px 10px;
    }}
    QLabel#sidebarMeta {{
        color: {TEXT_MUTED};
        font-size: 11px;
    }}
    QLabel#versionPill {{
        color: {TEXT_MUTED};
        background: {BG_ELEVATED};
        border: 1px solid {BORDER};
        border-radius: 10px;
        padding: 5px 10px;
        font-size: 11px;
    }}

    /* ------------------------------------------------------------------ */
    /* Navigation                                                         */
    /* ------------------------------------------------------------------ */
    QPushButton#nav {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 10px;
        text-align: left;
        padding: 10px 14px;
        color: {TEXT_MUTED};
        font-size: 14px;
        font-weight: 500;
    }}
    QPushButton#nav:hover {{
        background: rgba(255, 255, 255, 0.04);
        color: {TEXT};
        border-color: rgba(255, 255, 255, 0.03);
    }}
    QPushButton#nav:checked {{
        background: {PRIMARY_SOFT};
        color: {WHITE};
        border: 1px solid rgba(47, 124, 246, 0.35);
        font-weight: 600;
    }}
    QPushButton#nav:checked:hover {{
        background: #1E4472;
    }}
    QPushButton#nav:focus {{
        border: 1px solid {FOCUS};
    }}
    QPushButton#nav:pressed {{
        background: #18395F;
    }}
    QPushButton#nav:disabled {{
        color: {TEXT_SUBTLE};
        background: transparent;
    }}

    /* ------------------------------------------------------------------ */
    /* Page headers / text                                                */
    /* ------------------------------------------------------------------ */
    QLabel#title {{
        color: {TEXT};
        font-size: 26px;
        font-weight: 700;
    }}
    QLabel#subtitle {{
        color: {TEXT_MUTED};
        font-size: 13px;
        line-height: 1.4;
    }}
    QLabel#cardTitle {{
        color: {TEXT_MUTED};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    QLabel#cardValue {{
        color: {TEXT};
        font-size: 24px;
        font-weight: 700;
    }}
    QLabel#badge {{
        color: {PRIMARY};
        font-weight: 600;
    }}

    /* ------------------------------------------------------------------ */
    /* Cards / containers                                                 */
    /* ------------------------------------------------------------------ */
    QFrame#card {{
        background: {CARD};
        border: 1px solid {BORDER};
        border-radius: 14px;
    }}

    /* ------------------------------------------------------------------ */
    /* Buttons                                                            */
    /* ------------------------------------------------------------------ */
    QPushButton {{
        background: {CARD_ALT};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 9px 16px;
        font-weight: 500;
        min-height: 20px;
    }}
    QPushButton:hover {{
        background: #223A5A;
        border-color: {BORDER_STRONG};
    }}
    QPushButton:pressed {{
        background: #1A2F49;
    }}
    QPushButton:focus {{
        border: 1px solid {FOCUS};
    }}
    QPushButton:disabled {{
        color: {TEXT_SUBTLE};
        background: #142338;
        border-color: #1D3048;
    }}
    QPushButton#primary {{
        background: {PRIMARY};
        color: {WHITE};
        border: 1px solid {PRIMARY};
        font-weight: 600;
    }}
    QPushButton#primary:hover {{
        background: {PRIMARY_HOVER};
        border-color: {PRIMARY_HOVER};
    }}
    QPushButton#primary:pressed {{
        background: {PRIMARY_PRESSED};
        border-color: {PRIMARY_PRESSED};
    }}
    QPushButton#primary:focus {{
        border: 1px solid #B7D4FF;
    }}
    QPushButton#primary:disabled {{
        background: #29486F;
        border-color: #29486F;
        color: #A9BDD6;
    }}
    QPushButton#danger {{
        background: #6A2B31;
        color: #FFF5F5;
        border: 1px solid #A8454D;
        font-weight: 600;
    }}
    QPushButton#danger:hover {{
        background: #7D343B;
        border-color: #D06068;
    }}
    QPushButton#danger:pressed {{
        background: #5A2328;
    }}
    QPushButton#danger:focus {{
        border: 1px solid #F08A90;
    }}

    /* ------------------------------------------------------------------ */
    /* Inputs                                                             */
    /* ------------------------------------------------------------------ */
    QLineEdit, QComboBox, QSpinBox {{
        background: #102033;
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 8px 12px;
        min-height: 20px;
        selection-background-color: {SELECTION};
        selection-color: {TEXT};
    }}
    QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{
        border-color: {BORDER_STRONG};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {FOCUS};
        background: #12263D;
    }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
        color: {TEXT_SUBTLE};
        background: #121D2D;
        border-color: #1D2E44;
    }}
    QComboBox::drop-down {{
        border: 0;
        width: 28px;
    }}
    QComboBox::down-arrow {{
        image: none;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
        border-top: 5px solid {TEXT_MUTED};
        margin-right: 10px;
    }}
    QComboBox QAbstractItemView {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER};
        selection-background-color: {SELECTION};
        selection-color: {TEXT};
        outline: none;
        padding: 4px;
    }}
    QSpinBox::up-button, QSpinBox::down-button {{
        background: transparent;
        border: 0;
        width: 18px;
    }}

    /* ------------------------------------------------------------------ */
    /* Checks / lists / tables                                            */
    /* ------------------------------------------------------------------ */
    QCheckBox {{
        color: {TEXT};
        spacing: 10px;
    }}
    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border: 1px solid {BORDER_STRONG};
        border-radius: 5px;
        background: #102033;
    }}
    QCheckBox::indicator:hover {{
        border-color: {FOCUS};
    }}
    QCheckBox::indicator:checked {{
        background: {PRIMARY};
        border-color: {PRIMARY};
    }}
    QCheckBox::indicator:disabled {{
        background: #121D2D;
        border-color: #22344C;
    }}
    QListWidget, QTableWidget {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER};
        border-radius: 12px;
        gridline-color: {BORDER};
        selection-background-color: {SELECTION};
        selection-color: {TEXT};
        padding: 4px;
        alternate-background-color: #182A42;
    }}
    QListWidget::item {{
        padding: 10px;
        border-bottom: 1px solid {BORDER};
        border-radius: 6px;
        margin: 1px;
    }}
    QListWidget::item:selected, QTableWidget::item:selected {{
        background: {SELECTION};
        color: {TEXT};
    }}
    QListWidget::item:hover {{
        background: #1B304A;
    }}
    QHeaderView::section {{
        background: #13273F;
        color: {TEXT_MUTED};
        border: 0;
        border-bottom: 1px solid {BORDER};
        padding: 9px 10px;
        font-weight: 600;
    }}
    QTableCornerButton::section {{
        background: #13273F;
        border: 0;
        border-bottom: 1px solid {BORDER};
    }}

    /* ------------------------------------------------------------------ */
    /* Scrollbars / status / dialogs                                      */
    /* ------------------------------------------------------------------ */
    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: #35506F;
        border-radius: 5px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #4A6A90;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: #35506F;
        border-radius: 5px;
        min-width: 28px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: transparent;
        width: 0px;
    }}
    QStatusBar {{
        color: {TEXT_MUTED};
        background: #0C1828;
        border-top: 1px solid {BORDER};
        padding: 4px 10px;
    }}
    QStatusBar::item {{
        border: 0;
    }}
    QDialog, QMessageBox {{
        background: {BG};
        color: {TEXT};
    }}
    QMessageBox QLabel {{
        color: {TEXT};
    }}
    """
