"""Quick engineering unit converter dialog (Desktop)."""

from __future__ import annotations

from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from core.units import convert
from desktop.theme import APP_STYLESHEET, attach_numeric_validator

UNIT_CATEGORIES = {
    "Basinc (Pressure)": ["barg", "psia", "bara"],
    "Sicaklik (Temperature)": ["degC", "degF", "degR"],
    "Kutle Debisi (Mass Flow)": ["kg/h", "lb/h", "kg/s"],
    "Hacim Debisi (Vol Flow)": ["m3/h", "US_gpm", "L/min"],
    "Alan (Area)": ["mm2", "sqin", "m2", "sqft"],
    "Isi Akisi (Heat Power)": ["kW", "BTU/h", "kcal/h"],
    "Entalpi (Enthalpy)": ["kJ/kg", "Btu/lb", "kcal/kg"],
}


class UnitConverterDialog(QDialog):
    """Live engineering unit converter using core.units.convert."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hizli Birim Donusturucu (Unit Converter)")
        self.setMinimumSize(460, 290)
        self.setStyleSheet(APP_STYLESHEET)

        layout = QVBoxLayout(self)

        hint = QLabel(
            "API 520 / 521 hesaplamalari icin SI ve USC birimleri arasinda anlik donusum."
        )
        hint.setObjectName("contextHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        group = QGroupBox("Birim Donusumu")
        form = QFormLayout(group)

        self.cat_combo = QComboBox()
        self.cat_combo.addItems(list(UNIT_CATEGORIES.keys()))
        self.cat_combo.currentTextChanged.connect(self._on_category_changed)
        form.addRow("Kategori:", self.cat_combo)

        self.value_input = QLineEdit("10.0")
        attach_numeric_validator(self.value_input, -1e9, 1e12, allow_zero=True)
        self.value_input.textChanged.connect(self._recalculate)
        form.addRow("Deger:", self.value_input)

        unit_row = QHBoxLayout()
        self.from_combo = QComboBox()
        self.to_combo = QComboBox()
        self.swap_btn = QPushButton("<->")
        self.swap_btn.setToolTip("Kaynak ve hedef birimleri degistir")
        self.swap_btn.clicked.connect(self._swap_units)
        unit_row.addWidget(self.from_combo, 1)
        unit_row.addWidget(self.swap_btn)
        unit_row.addWidget(self.to_combo, 1)
        form.addRow("Birimler:", unit_row)

        self.from_combo.currentTextChanged.connect(self._recalculate)
        self.to_combo.currentTextChanged.connect(self._recalculate)

        self.result_label = QLabel("-")
        self.result_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px; font-weight: bold; color: #1E3A5F;"
        )
        form.addRow("Sonuc:", self.result_label)
        layout.addWidget(group)

        btn_row = QHBoxLayout()
        self.copy_btn = QPushButton("Sonucu Kopyala")
        self.copy_btn.setObjectName("primaryButton")
        self.copy_btn.clicked.connect(self._copy_result)
        close_btn = QPushButton("Kapat")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.copy_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._on_category_changed(self.cat_combo.currentText())

    def _on_category_changed(self, category: str):
        units = UNIT_CATEGORIES.get(category, ["barg", "psia"])
        self.from_combo.blockSignals(True)
        self.to_combo.blockSignals(True)
        self.from_combo.clear()
        self.to_combo.clear()
        self.from_combo.addItems(units)
        self.to_combo.addItems(units)
        if len(units) > 1:
            self.to_combo.setCurrentIndex(1)
        self.from_combo.blockSignals(False)
        self.to_combo.blockSignals(False)
        self._recalculate()

    def _swap_units(self):
        idx_from = self.from_combo.currentIndex()
        idx_to = self.to_combo.currentIndex()
        self.from_combo.blockSignals(True)
        self.to_combo.blockSignals(True)
        self.from_combo.setCurrentIndex(idx_to)
        self.to_combo.setCurrentIndex(idx_from)
        self.from_combo.blockSignals(False)
        self.to_combo.blockSignals(False)
        self._recalculate()

    def _recalculate(self):
        try:
            val = float(self.value_input.text())
            u_from = self.from_combo.currentText()
            u_to = self.to_combo.currentText()
            if not u_from or not u_to:
                return
            out = convert(val, u_from, u_to)
            self.result_label.setText(f"{out:.6g} {u_to}")
            self.result_label.setStyleSheet(
                "font-family: Menlo, monospace; font-size: 14px; font-weight: bold; color: #1E3A5F;"
            )
        except Exception as exc:
            self.result_label.setText(f"Hata: {exc}")
            self.result_label.setStyleSheet("font-size: 12px; color: #DC2626;")

    def _copy_result(self):
        app = QApplication.instance()
        txt = self.result_label.text()
        if app is not None and txt and not txt.startswith("Hata:"):
            app.clipboard().setText(txt)
        return txt
