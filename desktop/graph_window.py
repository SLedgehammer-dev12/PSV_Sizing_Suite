import csv
import traceback
import logging

import numpy as np
import matplotlib

try:
    if matplotlib.get_backend().lower() != 'qt5agg':
        matplotlib.use('Qt5Agg')
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
    from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT as NavigationToolbar
    from matplotlib.figure import Figure
except Exception:
    logging.error("matplotlib Qt5Agg import failed:\n%s", traceback.format_exc())
    raise

from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QMessageBox,
                             QLabel, QPushButton, QFileDialog)
from PyQt5.QtCore import Qt

from desktop.theme import APP_STYLESHEET
from desktop.workers import GraphCalcWorker


class PlotWindow(QDialog):
    def __init__(self, parent, tab_name, inputs, results):
        super().__init__(parent)
        self.setWindowTitle(f"Performans ve Hassasiyet Grafigi - {tab_name}")
        self.resize(900, 690)
        self.setStyleSheet(APP_STYLESHEET)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.tab_name = tab_name
        self.inputs = inputs
        self.results = results
        self._last_p_vals = []
        self._last_a_vals = []

        self.figure = Figure(figsize=(8, 6), dpi=100, facecolor="#FFFFFF")
        self.canvas = FigureCanvas(self.figure)
        self.toolbar = NavigationToolbar(self.canvas, self)

        self.status_label = QLabel("Hesaplaniyor...", self)
        self.status_label.setAlignment(Qt.AlignCenter)

        export_row = QHBoxLayout()
        self.btn_save_img = QPushButton("PNG / SVG Kaydet")
        self.btn_save_img.setObjectName("primaryButton")
        self.btn_save_img.setEnabled(False)
        self.btn_save_img.clicked.connect(self.save_image)
        self.btn_save_csv = QPushButton("CSV Kaydet")
        self.btn_save_csv.setEnabled(False)
        self.btn_save_csv.clicked.connect(self.save_csv)
        export_row.addStretch()
        export_row.addWidget(self.btn_save_img)
        export_row.addWidget(self.btn_save_csv)
        btn_close = QPushButton("Kapat")
        btn_close.clicked.connect(self.close)
        export_row.addWidget(btn_close)

        layout = QVBoxLayout()
        layout.addWidget(self.status_label)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)
        layout.addLayout(export_row)
        self.setLayout(layout)

        self.worker = GraphCalcWorker(self.tab_name, self.inputs)
        self.worker.finished.connect(self.on_calc_finished)
        self.worker.error.connect(self.on_calc_error)
        self.worker.start()

    def on_calc_finished(self, p_vals, a_vals, base_p1):
        self.status_label.hide()
        self._last_p_vals = list(p_vals)
        self._last_a_vals = list(a_vals)
        self.btn_save_img.setEnabled(True)
        self.btn_save_csv.setEnabled(True)
        ax = self.figure.add_subplot(111)
        ax.clear()

        try:
            selected_area = (
                self.results.get('sel_area_sqin')
                or self.results.get('sel_area_sqin_fallback')
                or self.results.get('Selected_Orifice_Area_sqin')
                or 0
            )

            orifice_label = str(
                self.results.get('res_orifice')
                or self.results.get('Selected_Orifice_Letter')
                or ''
            )
            has_single_orifice = selected_area > 0 and 'Multiple' not in orifice_label

            ax.plot(p_vals, a_vals, color="#1E3A5F", linewidth=2.4, label="Gerekli Kesit Alani (Required Area)")

            if has_single_orifice:
                ax.axhline(y=selected_area, color="#DC2626", linestyle="--", linewidth=1.8, label=f"Secilen API Orifis Alani ({selected_area:.4f} sq.in)")
                a_arr = np.array(a_vals)
                ax.fill_between(p_vals, a_arr, selected_area, where=(a_arr <= selected_area), interpolate=True, color="#059669", alpha=0.12, label="Guvenlik Marji (Safety Margin)")
                ax.fill_between(p_vals, a_arr, selected_area, where=(a_arr > selected_area), interpolate=True, color="#DC2626", alpha=0.12, label="Tehlike Bolgesi (Undersized)")

            calc_area = (
                self.results.get('req_area_sqin')
                or self.results.get('req_area_sqin_fallback')
                or self.results.get('Required_Area_Final_sqin')
                or self.results.get('Required_Area_sqin')
                or 0
            )

            if calc_area > 0:
                ax.axvline(x=base_p1, color="#475569", linestyle=":", linewidth=1.4, label=f"Hesaplanan Tahliye Basinci ({base_p1:.2f} psia)")
                ax.plot(base_p1, calc_area, "o", color="#0F172A", markersize=7, label="Calisma Noktasi")

            ax.set_title(f"PSV Performans ve Hassasiyet Egrisi — {self.tab_name}", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
            ax.set_xlabel("Tahliye Basinci / Relieving Pressure (psia)", fontsize=10, color="#475569")
            ax.set_ylabel("Kesit Alani / Area (sq.inch)", fontsize=10, color="#475569")
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(True, linestyle="--", alpha=0.5, color="#CBD5E1")
            ax.legend(loc="upper right", framealpha=0.95, edgecolor="#CBD5E1")

            self.figure.tight_layout()
            self.canvas.draw()

        except Exception as e:
            logging.error("Graph render failed:\n%s", traceback.format_exc())
            QMessageBox.warning(self, "Grafik Cizim Hatasi", f"Egri olusturulurken bir hata meydana geldi:\n{str(e)}")
            self.close()

    def on_calc_error(self, err_msg):
        logging.error("Graph calc error: %s", err_msg)
        QMessageBox.warning(self, "Grafik Hatasi", f"Hesaplama sirasinda hata:\n{err_msg}")
        self.close()

    def closeEvent(self, event):
        w = getattr(self, "worker", None)
        if w is not None:
            try:
                w.finished.disconnect(self.on_calc_finished)
            except Exception:
                pass
            try:
                w.error.disconnect(self.on_calc_error)
            except Exception:
                pass
            if w.isRunning():
                w.wait(2000)
        if hasattr(self, "figure") and self.figure is not None:
            self.figure.clear()
        super().closeEvent(event)

    def save_image(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Grafigi Kaydet", "psv_curve.png",
            "PNG Files (*.png);;SVG Files (*.svg);;All Files (*)",
        )
        if path:
            try:
                self.figure.savefig(path, dpi=150, bbox_inches="tight")
            except Exception as exc:
                QMessageBox.critical(self, "Hata", f"Grafik kaydedilemedi: {exc}")

    def save_csv(self):
        if not self._last_p_vals:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Egri Verisini Kaydet", "psv_curve.csv",
            "CSV Files (*.csv);;All Files (*)",
        )
        if path:
            try:
                with open(path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow(["Pressure_psia", "Required_Area_sqin"])
                    for p, a in zip(self._last_p_vals, self._last_a_vals):
                        writer.writerow([f"{p:.6f}", f"{a:.6f}"])
            except Exception as exc:
                QMessageBox.critical(self, "Hata", f"CSV kaydedilemedi: {exc}")
