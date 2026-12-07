"""In-app automated IQ/OQ verification dialog for API 520/521 benchmarks."""

import json
import os
import tempfile

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QColor, QDesktopServices
from PyQt5.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.self_test import run_benchmark_suite
from desktop.report_generator import export_report_pdf
from desktop.theme import APP_STYLESHEET


class SelfTestWindow(QDialog):
    """Runs API 520/521 benchmark verification checks and exports IQ/OQ reports."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Otomatik Dogrulama (API 520/521 Self-Test)")
        self.resize(1080, 600)
        self.setStyleSheet(APP_STYLESHEET)
        self.report_data = None

        self.summary_label = QLabel("Hazirlaniyor...")
        self.summary_label.setAlignment(Qt.AlignCenter)
        self.summary_label.setStyleSheet("font-size: 14px; font-weight: bold; padding: 8px; border-radius: 4px;")

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([
            "ID", "Test Senaryosu", "Standart", "Beklenen", "Hesaplanan", "Hata %", "Durum"
        ])
        header = self.table.horizontalHeader()
        for col in (0, 3, 4, 5, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        btn_row = QHBoxLayout()
        btn_rerun = QPushButton("Tekrar Calistir")
        btn_rerun.setObjectName("primaryButton")
        btn_rerun.clicked.connect(self.execute_tests)
        btn_json = QPushButton("JSON Rapor Kaydet")
        btn_json.clicked.connect(self.save_json_report)
        btn_pdf = QPushButton("PDF Rapor Kaydet")
        btn_pdf.clicked.connect(self.save_pdf_report)
        btn_close = QPushButton("Kapat")
        btn_close.clicked.connect(self.accept)

        btn_row.addWidget(btn_rerun)
        btn_row.addStretch()
        btn_row.addWidget(btn_json)
        btn_row.addWidget(btn_pdf)
        btn_row.addWidget(btn_close)

        layout = QVBoxLayout(self)
        layout.addWidget(self.summary_label)
        layout.addWidget(self.table)
        layout.addLayout(btn_row)

        self.execute_tests()

    def execute_tests(self):
        self.report_data = run_benchmark_suite()
        total = self.report_data["total"]
        passed = self.report_data["passed"]
        all_ok = self.report_data["all_passed"]

        if all_ok:
            self.summary_label.setText(f"DOGRULAMA BASARILI: {passed}/{total} Benchmark Gecti")
            self.summary_label.setStyleSheet(
                "background-color: #d4edda; color: #155724; font-size: 14px; font-weight: bold; padding: 8px; border-radius: 4px;"
            )
        else:
            self.summary_label.setText(f"DOGRULAMA BASARISIZ: {passed}/{total} Gecti")
            self.summary_label.setStyleSheet(
                "background-color: #f8d7da; color: #721c24; font-size: 14px; font-weight: bold; padding: 8px; border-radius: 4px;"
            )

        cases = self.report_data["cases"]
        self.table.setRowCount(len(cases))
        for row_idx, c in enumerate(cases):
            vals = [
                c["id"],
                c["name"],
                c["standard_ref"],
                f"{c['expected']} {c['unit']}",
                f"{c['computed']} {c['unit']}",
                f"{c['rel_error_pct']:.4f}%",
                "PASS" if c["passed"] else f"FAIL ({c['error']})",
            ]
            for col_idx, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col_idx == 6:
                    item.setForeground(QColor("#155724" if c["passed"] else "#721c24"))
                self.table.setItem(row_idx, col_idx, item)

    def save_json_report(self):
        if not self.report_data:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Dogrulama JSON Kaydet", "psv_self_test_report.json",
            "JSON Files (*.json);;All Files (*)",
        )
        if not path:
            return
        target_dir = os.path.dirname(os.path.abspath(path)) or "."
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=target_dir, prefix=".selftest_", suffix=".tmp",
                delete=False, encoding="utf-8",
            ) as f:
                tmp_path = f.name
                json.dump(self.report_data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
            QMessageBox.information(self, "Basarili", "Dogrulama JSON raporu kaydedildi.")
        except Exception as exc:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            QMessageBox.critical(self, "Hata", f"Kayit basarisiz: {exc}")

    def save_pdf_report(self):
        if not self.report_data:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Dogrulama PDF Kaydet", "psv_self_test_report.pdf",
            "PDF Files (*.pdf);;All Files (*)",
        )
        if not path:
            return
        inputs = {
            "Suite": "API 520 / API 521 IQ/OQ Benchmark",
            "Timestamp (UTC)": self.report_data["timestamp"],
            "Total / Passed": f"{self.report_data['passed']} / {self.report_data['total']}",
        }
        results = {
            f"{c['id']} - {c['name']} ({c['standard_ref']})": (
                f"Expected={c['expected']} {c['unit']}, Computed={c['computed']} {c['unit']}, "
                f"Err={c['rel_error_pct']}% [{'PASS' if c['passed'] else 'FAIL'}]"
            )
            for c in self.report_data["cases"]
        }
        export_report_pdf("Automated IQ/OQ Self-Test", inputs, results, path, unit_system="USC")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
