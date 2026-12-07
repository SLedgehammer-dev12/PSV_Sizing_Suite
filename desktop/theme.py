"""Shared Swiss Industrial design tokens, stylesheet, and inline input validators."""

from __future__ import annotations

from PyQt5.QtCore import QLocale
from PyQt5.QtGui import QDoubleValidator, QIntValidator
from PyQt5.QtWidgets import QLineEdit

TOKENS = {
    "primary": "#1E3A5F",
    "primary_hover": "#162D4A",
    "primary_pressed": "#0F2137",
    "canvas": "#F8FAFC",
    "surface": "#FFFFFF",
    "muted_bg": "#F1F5F9",
    "border": "#CBD5E1",
    "border_subtle": "#E2E8F0",
    "text": "#0F172A",
    "text_muted": "#475569",
    "success": "#059669",
    "success_bg": "#ECFDF5",
    "warning": "#B45309",
    "warning_bg": "#FFFBEB",
    "danger": "#DC2626",
    "danger_bg": "#FEF2F2",
}

TAB_STANDARD_REFS = {
    0: "API 520 Part I §5.8 (Sivi Tahliyesi, Kv Eq. 34)",
    1: "API 520 Part I §5.6 & Annex B (Gaz/Buhar ve Gercek Gaz Entegrasyonu)",
    2: "API 520 Part I Annex C (Iki-Fazli Omega Yontemi)",
    3: "API 521 §4.4.13 Eq. 7-8 (Islak Yangin Senaryosu)",
    4: "API 521 §4.4.13.2.4 Eq. 9-11 (Kuru / Islanmayan Yangin)",
    5: "API 521 §4.4.12 Eq. 3 (Hidrolik Termal Genlesme)",
}

APP_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #F8FAFC;
    color: #0F172A;
    font-family: "Segoe UI", "SF Pro Text", "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
}

QMenuBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #E2E8F0;
    padding: 2px 6px;
}
QMenuBar::item {
    padding: 5px 10px;
    border-radius: 4px;
    color: #0F172A;
}
QMenuBar::item:selected {
    background-color: #F1F5F9;
    color: #1E3A5F;
}
QMenu {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    padding: 4px;
}
QMenu::item {
    padding: 6px 20px 6px 12px;
    border-radius: 3px;
}
QMenu::item:selected {
    background-color: #1E3A5F;
    color: #FFFFFF;
}

QTabWidget::pane {
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    background-color: #F8FAFC;
    top: -1px;
}
QTabBar::tab {
    background-color: #E2E8F0;
    color: #475569;
    border: 1px solid #CBD5E1;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 11px;
    margin-right: 3px;
    font-size: 12px;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background-color: #F1F5F9;
    color: #0F172A;
}
QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #1E3A5F;
    border-top: 2px solid #1E3A5F;
}

QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    margin-top: 14px;
    padding: 12px 12px 10px 12px;
    font-weight: 600;
    color: #0F172A;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    background-color: #FFFFFF;
    color: #1E3A5F;
}

QLabel {
    color: #0F172A;
}
QLabel#contextHint {
    background-color: #EFF6FF;
    color: #1E3A5F;
    border: 1px solid #BFDBFE;
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 12px;
    font-weight: 500;
}
QLabel#emptyCue {
    color: #475569;
    background-color: #F1F5F9;
    border: 1px dashed #CBD5E1;
    border-radius: 4px;
    padding: 6px 10px;
    font-size: 12px;
}
QLabel#statusNote {
    color: #475569;
    font-size: 12px;
}

QLineEdit, QComboBox {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    padding: 5px 8px;
    min-height: 22px;
    min-width: 64px;
}
QLineEdit:focus, QComboBox:focus {
    border: 1.5px solid #1E3A5F;
}
QLineEdit:read-only {
    background-color: #F1F5F9;
    color: #475569;
}
QLineEdit[invalid="true"] {
    border: 1.5px solid #DC2626;
    background-color: #FEF2F2;
}

QPushButton {
    background-color: #FFFFFF;
    color: #1E3A5F;
    border: 1px solid #CBD5E1;
    border-radius: 5px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
}
QPushButton:pressed {
    background-color: #E2E8F0;
}
QPushButton:disabled {
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}
QPushButton#primaryButton {
    background-color: #1E3A5F;
    color: #FFFFFF;
    border: 1px solid #1E3A5F;
    font-size: 13px;
}
QPushButton#primaryButton:hover {
    background-color: #162D4A;
    border-color: #162D4A;
}
QPushButton#primaryButton:pressed {
    background-color: #0F2137;
}
QPushButton#primaryButton:disabled {
    background-color: #94A3B8;
    border-color: #94A3B8;
    color: #F8FAFC;
}
QPushButton#dangerSubtle {
    color: #475569;
    border: 1px solid #CBD5E1;
}
QPushButton#dangerSubtle:hover {
    color: #DC2626;
    border-color: #FCA5A5;
    background-color: #FEF2F2;
}

QTableWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    gridline-color: #E2E8F0;
}
QHeaderView::section {
    background-color: #F1F5F9;
    color: #0F172A;
    font-weight: 600;
    border: none;
    border-bottom: 1px solid #CBD5E1;
    border-right: 1px solid #E2E8F0;
    padding: 6px 8px;
}

QProgressBar {
    border: 1px solid #CBD5E1;
    border-radius: 4px;
    background-color: #F1F5F9;
    text-align: center;
    height: 10px;
}
QProgressBar::chunk {
    background-color: #1E3A5F;
    border-radius: 3px;
}

QStatusBar {
    background-color: #FFFFFF;
    border-top: 1px solid #E2E8F0;
    color: #475569;
    font-size: 12px;
}

QToolTip {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #334155;
    padding: 6px 8px;
    border-radius: 4px;
}
"""


def _refresh_widget_style(widget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def attach_numeric_validator(
    line_edit: QLineEdit,
    min_val: float = 0.0,
    max_val: float = 1e12,
    decimals: int = 8,
    allow_zero: bool = True,
    tip: str = "",
    allow_empty: bool = False,
) -> QLineEdit:
    """Attach a C-locale QDoubleValidator and live invalid visual indicator."""
    validator = QDoubleValidator(float(min_val), float(max_val), int(decimals), line_edit)
    validator.setNotation(QDoubleValidator.StandardNotation)
    validator.setLocale(QLocale(QLocale.C))
    line_edit.setValidator(validator)
    if tip:
        line_edit.setToolTip(tip)

    def _on_text_changed(text: str) -> None:
        is_valid = True
        stripped = (text or "").strip()
        if not stripped:
            is_valid = allow_empty
        else:
            try:
                val = float(stripped)
                if val < min_val or val > max_val or (not allow_zero and val <= 0):
                    is_valid = False
            except ValueError:
                is_valid = False
        prev = bool(line_edit.property("invalid"))
        if prev != (not is_valid):
            line_edit.setProperty("invalid", not is_valid)
            _refresh_widget_style(line_edit)

    line_edit.textChanged.connect(_on_text_changed)
    _on_text_changed(line_edit.text())
    return line_edit


def attach_int_validator(
    line_edit: QLineEdit,
    min_val: int = 1,
    max_val: int = 100,
    tip: str = "",
) -> QLineEdit:
    """Attach a QIntValidator and live invalid visual indicator."""
    validator = QIntValidator(int(min_val), int(max_val), line_edit)
    line_edit.setValidator(validator)
    if tip:
        line_edit.setToolTip(tip)

    def _on_text_changed(text: str) -> None:
        is_valid = True
        stripped = (text or "").strip()
        try:
            val = int(stripped)
            if val < min_val or val > max_val:
                is_valid = False
        except ValueError:
            is_valid = False
        prev = bool(line_edit.property("invalid"))
        if prev != (not is_valid):
            line_edit.setProperty("invalid", not is_valid)
            _refresh_widget_style(line_edit)

    line_edit.textChanged.connect(_on_text_changed)
    _on_text_changed(line_edit.text())
    return line_edit


def loading_bar_stylesheet(pct: float) -> str:
    """Return subtle threshold color for Orifice Loading gauge."""
    if pct > 95.0:
        chunk = TOKENS["danger"]
    elif pct >= 85.0:
        chunk = TOKENS["warning"]
    else:
        chunk = TOKENS["success"]
    return (
        "QProgressBar { border: 1px solid #CBD5E1; border-radius: 4px; "
        "background-color: #F1F5F9; height: 10px; } "
        f"QProgressBar::chunk {{ background-color: {chunk}; border-radius: 3px; }}"
    )
