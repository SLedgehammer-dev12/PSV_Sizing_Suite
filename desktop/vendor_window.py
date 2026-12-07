import urllib.parse
import webbrowser

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.vendor_catalog import get_vendor_valves


class VendorTableWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout()
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)

        filter_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Uretici, seri veya model ara...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._render_rows)

        self.sourced_only_check = QCheckBox("Sadece Kaynakli (Sourced)")
        self.sourced_only_check.toggled.connect(self._render_rows)

        self.count_label = QLabel("0 vana")
        self.count_label.setObjectName("statusNote")

        filter_row.addWidget(self.search_input, 2)
        filter_row.addWidget(self.sourced_only_check)
        filter_row.addWidget(self.count_label)
        self.layout.addLayout(filter_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "Uretici",
            "Seri",
            "Model Kodu",
            "Dizayn",
            "Baglanti",
            "Alan (mm2)",
            "Kaynak",
        ])

        header = self.table.horizontalHeader()
        for i in (0, 2, 5, 6):
            header.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        for i in (1, 3, 4):
            header.setSectionResizeMode(i, QHeaderView.Stretch)

        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(160)
        self.table.cellDoubleClicked.connect(self.on_cell_double_clicked)

        self.empty_label = QLabel(
            "Hesaplama sonrasinda secilen API 526 orifisine uygun ticari vanalar burada listelenir."
        )
        self.empty_label.setObjectName("emptyCue")

        self.layout.addWidget(self.table)
        self.layout.addWidget(self.empty_label)
        self.setLayout(self.layout)
        self.all_valves = []
        self.current_valves = []

    def on_cell_double_clicked(self, row, column):
        if row >= len(self.current_valves):
            return

        valve = self.current_valves[row]
        website = valve.get("website")
        if not website:
            QMessageBox.information(self, "Bilgi", "Bu uretici icin web sitesi verisi bulunamadi.")
            return

        reply = QMessageBox.question(
            self,
            "Uretici Sayfasi",
            f"'{valve.get('manufacturer')}' firmasinin web sayfasina gitmek istiyor musunuz?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            parsed = urllib.parse.urlparse(str(website).strip())
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                QMessageBox.warning(self, "Guvenlik", "Yalnizca gecerli HTTP/HTTPS baglantilari acilabilir.")
                return
            webbrowser.open(str(website).strip())

    def update_valves(self, api_letter, valve_type=None, service="gas"):
        api_letter = api_letter.split('(')[0].strip() if api_letter else "-"
        self.all_valves = get_vendor_valves(api_letter, valve_type, service=service)
        self._render_rows()

    def _render_rows(self):
        query = (self.search_input.text() or "").strip().lower()
        sourced_only = self.sourced_only_check.isChecked()
        filtered = []
        for v in self.all_valves:
            if sourced_only and v.get("verification_status") != "sourced":
                continue
            if query:
                hay = " ".join([
                    str(v.get("manufacturer", "")),
                    str(v.get("series", "")),
                    str(v.get("model_code", "")),
                    str(v.get("design_type", "")),
                ]).lower()
                if query not in hay:
                    continue
            filtered.append(v)

        self.current_valves = filtered
        self.table.setRowCount(len(filtered))
        self.count_label.setText(f"{len(filtered)} / {len(self.all_valves)} vana")
        self.empty_label.setVisible(len(filtered) == 0)

        for row, v in enumerate(filtered):
            self.table.setItem(row, 0, QTableWidgetItem(str(v.get("manufacturer", ""))))
            self.table.setItem(row, 1, QTableWidgetItem(str(v.get("series", ""))))
            self.table.setItem(row, 2, QTableWidgetItem(str(v.get("model_code", ""))))
            self.table.setItem(row, 3, QTableWidgetItem(str(v.get("design_type", ""))))
            self.table.setItem(row, 4, QTableWidgetItem(str(v.get("inlet_outlet_size_in", ""))))

            area_item = QTableWidgetItem(str(v.get("actual_area_mm2", "")))
            area_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 5, area_item)

            status = v.get("verification_status", "screening")
            status_item = QTableWidgetItem(
                "Tarama (Screening)" if status == "screening" else "Kaynakli (Sourced)"
            )
            status_item.setTextAlignment(Qt.AlignCenter)
            status_item.setForeground(
                QColor("#B45309") if status == "screening" else QColor("#059669")
            )
            self.table.setItem(row, 6, status_item)

        screening = sum(1 for v in filtered if v.get("verification_status") == "screening")
        if screening:
            self.table.setToolTip(
                f"{screening} kayit tarama amacli placeholder'dir. Nihai secim icin "
                "uretici sertifikali kapasite ve malzeme verisi dogrulanmalidir."
            )
