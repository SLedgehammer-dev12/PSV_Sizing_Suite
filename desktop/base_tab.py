from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QPushButton, QLabel, QMessageBox, QGroupBox,
                             QProgressBar, QScrollArea, QComboBox, QFileDialog,
                             QLineEdit, QCheckBox)
from PyQt5.QtGui import QFont, QDesktopServices
from PyQt5.QtCore import QUrl

from desktop.vendor_window import VendorTableWidget
from desktop.report_generator import generate_and_open_report, export_report_pdf
from desktop.theme import loading_bar_stylesheet, attach_numeric_validator
from core.unit_converter import sqin_to_mm2
from core.valve_selection import get_api_526_designation, calculate_rated_capacity


class BaseCalcTab(QWidget):
    """Base class for all calculation tabs. Provides common UI patterns,
    result display, vendor table, buttons, and unit conversion."""

    def __init__(self, tab_name, calc_button_text="HESAPLA (CALCULATE)",
                 calc_button_color="#2980b9"):
        super().__init__()
        self.tab_name = tab_name
        self.calc_button_text = calc_button_text
        self.calc_button_color = calc_button_color
        self.last_inputs = None
        self.last_res = None
        self._default_snapshot = {}
        self.main_layout = QVBoxLayout()
        self.main_layout.setSpacing(10)
        self.main_layout.setContentsMargins(12, 12, 12, 12)
        self._build_ui()

    def _context_hint(self):
        return (
            f"{self.tab_name}: Proses girdilerini girin ve Hesapla (Ctrl+Enter) ile "
            "API 520/521 orifis boyutlandirmasini baslatin."
        )

    def _build_ui(self):
        self.init_inputs()
        self.hint_label = QLabel(self._context_hint())
        self.hint_label.setObjectName("contextHint")
        self.hint_label.setWordWrap(True)
        self.main_layout.insertWidget(0, self.hint_label)
        self._capture_default_snapshot()
        self._setup_buttons()
        self._setup_result_group()
        self._setup_vendor_group()
        self._wrap_in_scroll()

    def _capture_default_snapshot(self):
        snap = {}
        for attr_name, obj in self.__dict__.items():
            if isinstance(obj, QLineEdit):
                snap[attr_name] = ("line", obj.text())
            elif isinstance(obj, QComboBox):
                snap[attr_name] = ("combo", obj.currentText())
            elif isinstance(obj, QCheckBox):
                snap[attr_name] = ("check", obj.isChecked())
        self._default_snapshot = snap

    def reset_defaults(self):
        for attr_name, (kind, val) in self._default_snapshot.items():
            obj = getattr(self, attr_name, None)
            if obj is None:
                continue
            if kind == "line":
                obj.setText(str(val))
            elif kind == "combo":
                obj.blockSignals(True)
                obj.setCurrentText(str(val))
                obj.blockSignals(False)
            elif kind == "check":
                obj.setChecked(bool(val))
        if hasattr(self, "comp_table"):
            self.comp_table.setRowCount(0)
            if hasattr(self, "update_property_inputs_state"):
                self.update_property_inputs_state()
        if hasattr(self, "_update_live_pressures"):
            self._update_live_pressures()
        self.last_inputs = None
        self.last_res = None
        self.clear_warning()
        for attr_name in dir(self):
            if attr_name.startswith("res_"):
                lbl = getattr(self, attr_name, None)
                if isinstance(lbl, QLabel):
                    lbl.setText("" if attr_name == "res_note" else "-")
        self.res_orifice.setStyleSheet("color: #1E3A5F; font-weight: bold;")
        self.nonstd_area_input.blockSignals(True)
        self.nonstd_area_input.clear()
        self.nonstd_area_input.blockSignals(False)
        self.loading_bar.setValue(0)
        self.loading_bar.setVisible(False)
        self.empty_cue.setVisible(True)
        self.vendor_table_widget.update_valves("-")
        self._set_post_calc_actions_enabled(False)

    def _set_post_calc_actions_enabled(self, enabled: bool):
        self.pdf_btn.setEnabled(bool(enabled))
        self.graph_btn.setEnabled(bool(enabled))
        self.view3d_btn.setEnabled(bool(enabled))
        self.copy_btn.setEnabled(bool(enabled))

    def init_inputs(self):
        """Override in subclass to create input widgets."""
        pass

    def _setup_buttons(self):
        self.btn_layout = QHBoxLayout()
        self.btn_layout.setSpacing(8)

        self.calc_btn = QPushButton(self.calc_button_text)
        self.calc_btn.setObjectName("primaryButton")
        self.calc_btn.setMinimumHeight(40)
        self.calc_btn.setToolTip("Hesaplamayi calistir (Ctrl+Enter)")
        self.calc_btn.clicked.connect(self.run_calculation)

        self.pdf_btn = QPushButton("PDF Rapor")
        self.pdf_btn.setMinimumHeight(40)
        self.pdf_btn.setToolTip("Hesaplama raporunu PDF veya HTML olarak disa aktar (Ctrl+R)")
        self.pdf_btn.clicked.connect(self.export_report)

        self.graph_btn = QPushButton("Performans Grafigi")
        self.graph_btn.setMinimumHeight(40)
        self.graph_btn.setToolTip("Kapasite ve basinc egri grafigini ac")
        self.graph_btn.clicked.connect(self.show_graph)

        self.view3d_btn = QPushButton("3D Goruntu")
        self.view3d_btn.setMinimumHeight(40)
        self.view3d_btn.setToolTip("Secilen API 526 orifis icin 3D vana modelini ve STL/OBJ ciktisini ac")
        self.view3d_btn.clicked.connect(self.show_3d_view)

        self.copy_btn = QPushButton("Ozet Kopyala")
        self.copy_btn.setMinimumHeight(40)
        self.copy_btn.setToolTip("Hesaplama ozetini duz metin olarak panoya kopyala")
        self.copy_btn.clicked.connect(self.copy_summary)

        self.reset_btn = QPushButton("Sifirla")
        self.reset_btn.setObjectName("dangerSubtle")
        self.reset_btn.setMinimumHeight(40)
        self.reset_btn.setToolTip("Girdileri varsayilan degerlere dondur ve sonuclari temizle")
        self.reset_btn.clicked.connect(self.reset_defaults)

        self.btn_layout.addWidget(self.calc_btn, 2)
        self.btn_layout.addWidget(self.pdf_btn, 1)
        self.btn_layout.addWidget(self.graph_btn, 1)
        self.btn_layout.addWidget(self.view3d_btn, 1)
        self.btn_layout.addWidget(self.copy_btn, 0)
        self.btn_layout.addWidget(self.reset_btn, 0)
        self._set_post_calc_actions_enabled(False)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)

        self.main_layout.addWidget(self.progress)
        self.main_layout.addLayout(self.btn_layout)

    def _setup_result_group(self):
        result_group = QGroupBox("Hesaplama Sonuclari")
        group_layout = QVBoxLayout()
        group_layout.setSpacing(8)

        self.empty_cue = QLabel(
            "Hesaplama bekleniyor -- girdileri kontrol edip 'Hesapla' butonuna basin (Ctrl+Enter)."
        )
        self.empty_cue.setObjectName("emptyCue")
        self.empty_cue.setWordWrap(True)
        group_layout.addWidget(self.empty_cue)

        self.warning_banner = QLabel()
        self.warning_banner.setWordWrap(True)
        self.warning_banner.setStyleSheet(
            "background-color: #FFFBEB; color: #92400E; border: 1px solid #FDE68A; "
            "border-radius: 4px; padding: 8px 12px; font-size: 12px; font-weight: 600;"
        )
        self.warning_banner.setVisible(False)
        group_layout.addWidget(self.warning_banner)

        res_layout = QGridLayout()
        res_layout.setHorizontalSpacing(14)
        res_layout.setVerticalSpacing(6)
        res_layout.setColumnStretch(1, 1)
        res_layout.setColumnStretch(3, 1)

        self.res_area = QLabel("-")
        self.res_orifice = QLabel("-")
        self.res_loading = QLabel("-")
        self.res_rated_flow = QLabel("-")
        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 100)
        self.loading_bar.setValue(0)
        self.loading_bar.setTextVisible(False)
        self.loading_bar.setFixedHeight(10)
        self.loading_bar.setVisible(False)

        res_font = QFont("Menlo", 11, QFont.Bold)
        self.res_area.setFont(res_font)
        self.res_orifice.setFont(res_font)
        self.res_loading.setFont(QFont("Menlo", 10))
        self.res_rated_flow.setFont(QFont("Menlo", 10, QFont.Bold))
        self.res_rated_flow.setMinimumWidth(180)
        self.res_area.setStyleSheet("color: #059669;")
        self.res_orifice.setStyleSheet("color: #1E3A5F;")
        self.res_rated_flow.setStyleSheet("color: #1E3A5F;")

        self.res_area_unit = QComboBox()
        self.res_area_unit.addItems(["mm²", "sq.inch"])
        self.res_area_unit.currentTextChanged.connect(self.update_result_units)

        self.nonstd_area_input = QLineEdit()
        self.nonstd_area_input.setPlaceholderText("Bos = API standart")
        self.nonstd_area_input.setClearButtonEnabled(True)
        self.nonstd_area_input.setToolTip(
            "Ureticiye ozel standart disi orifis alani girerek doluluk ve anma debisini anlik hesaplayin"
        )
        attach_numeric_validator(self.nonstd_area_input, 1e-4, 1e6, allow_zero=False, allow_empty=True)
        self.nonstd_area_input.textChanged.connect(self.update_result_units)

        self._add_result_widgets(res_layout)

        res_layout.addWidget(QLabel("<b>Gerekli Alan (Required Area):</b>"), self._area_row(), 0)
        res_layout.addWidget(self.res_area, self._area_row(), 1)
        res_layout.addWidget(QLabel("<b>Birim:</b>"), self._area_row(), 2)
        res_layout.addWidget(self.res_area_unit, self._area_row(), 3)

        res_layout.addWidget(QLabel("<b>Secilen API Orifis:</b>"), self._area_row() + 1, 0)
        res_layout.addWidget(self.res_orifice, self._area_row() + 1, 1, 1, 3)

        loading_row = QHBoxLayout()
        loading_row.addWidget(self.res_loading, 1)
        loading_row.addWidget(self.loading_bar, 1)
        res_layout.addWidget(QLabel("<b>Orifis Doluluk (Loading):</b>"), self._area_row() + 2, 0)
        res_layout.addLayout(loading_row, self._area_row() + 2, 1, 1, 3)

        res_layout.addWidget(QLabel("<b>Anma Debisi (Rated Flow):</b>"), self._area_row() + 3, 0)
        res_layout.addWidget(self.res_rated_flow, self._area_row() + 3, 1)
        res_layout.addWidget(QLabel("<b>Ozel Orifis (Non-Std):</b>"), self._area_row() + 3, 2)
        res_layout.addWidget(self.nonstd_area_input, self._area_row() + 3, 3)

        group_layout.addLayout(res_layout)
        result_group.setLayout(group_layout)
        self.main_layout.addWidget(result_group)

    def show_warning(self, message: str):
        self.warning_banner.setText(f"UYARI: {message}")
        self.warning_banner.setVisible(True)

    def clear_warning(self):
        self.warning_banner.setText("")
        self.warning_banner.setVisible(False)

    def _area_row(self):
        """Override if extra result widgets are added before the area row."""
        return 0

    def _add_result_widgets(self, layout):
        """Override in subclass to add extra result labels before area/orifice."""
        pass

    def _setup_vendor_group(self):
        vendor_group = QGroupBox("Uygun Ticari Vanalar (Vendor DB)")
        vendor_layout = QVBoxLayout()
        self.vendor_table_widget = VendorTableWidget()
        vendor_layout.addWidget(self.vendor_table_widget)
        vendor_group.setLayout(vendor_layout)
        self.main_layout.addWidget(vendor_group)
        self.main_layout.addStretch()

    def _wrap_in_scroll(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        container = QWidget()
        container.setLayout(self.main_layout)
        scroll.setWidget(container)

        wrapper = QVBoxLayout()
        wrapper.setContentsMargins(0, 0, 0, 0)
        wrapper.addWidget(scroll)
        self.setLayout(wrapper)

    def run_calculation(self):
        """Override in subclass to collect inputs and start worker."""
        pass

    def _start_worker(self, worker):
        if not hasattr(self, "_retired_workers"):
            self._retired_workers = []
        prev = getattr(self, "worker", None)
        if prev is not None and prev.isRunning():
            try:
                prev.finished.disconnect(self.on_calc_success)
            except Exception:
                pass
            try:
                prev.error.disconnect(self.on_calc_error)
            except Exception:
                pass
            if not prev.wait(2000):
                # Keep Python reference alive until OS thread exits to avoid Qt SIGABRT
                self._retired_workers.append(prev)
                prev.finished.connect(lambda w=prev: self._retired_workers.remove(w) if w in self._retired_workers else None)
        self.worker = worker
        self.worker.finished.connect(self.on_calc_success)
        self.worker.error.connect(self.on_calc_error)
        self.worker.start()

    def on_calc_success(self, res):
        self.calc_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.empty_cue.setVisible(False)
        self.last_res = res
        self._set_post_calc_actions_enabled(True)
        self._check_result_warnings(res)
        self._update_extra_results(res)
        self.update_result_units()
        svc_kind = "liquid" if ("Liquid" in self.tab_name or "Thermal" in self.tab_name) else "gas"
        self.vendor_table_widget.update_valves(
            res['Selected_Orifice_Letter'],
            self.last_inputs.get('valve_type') if getattr(self, 'last_inputs', None) else None,
            service=svc_kind,
        )

    def _check_result_warnings(self, res):
        """Inspect calculation result for engineering warnings."""
        warnings = []
        if res.get('Orifice_Iteration_Converged') is False:
            warnings.append(
                "Viskoz sivi orifis secimi maksimum iterasyonda yakinsamadi "
                "(orifis boyutlari arasinda salinim olustu). Muhendislik incelemesi gereklidir."
            )
        if res.get('Re_Below_80'):
            warnings.append(
                "Reynolds sayisi < 80; API 520 Eq 34 gecerlilik siniri asildi."
            )
        raw_warnings = res.get('Warnings')
        if isinstance(raw_warnings, list):
            warnings.extend([str(w) for w in raw_warnings])

        if warnings:
            self.show_warning("; ".join(warnings))
        else:
            self.clear_warning()

    def _update_extra_results(self, res):
        """Override in subclass to update extra result labels."""
        pass

    def _get_relieving_flow_for_rated(self):
        res = getattr(self, 'last_res', None) or {}
        inputs = getattr(self, 'last_inputs', None) or {}
        num_valves = int(inputs.get('num_valves', 1) or 1)
        for container, key, unit_label in (
            (res, 'Relief_Load_lb_h', 'lb/h'),
            (res, 'Relief_Load_gpm', 'US GPM'),
            (inputs, 'w_lb_h', 'lb/h'),
            (inputs, 'q_gpm', 'US GPM'),
        ):
            val = container.get(key)
            if isinstance(val, (int, float)) and val > 0:
                return float(val), unit_label, num_valves
        return None, "", num_valves

    def update_result_units(self):
        if not hasattr(self, 'last_res') or self.last_res is None:
            return
        res = self.last_res
        unit = self.res_area_unit.currentText()
        mult = sqin_to_mm2(1.0) if unit == "mm²" else 1.0

        req_area_sqin = res.get('Required_Area_Final_sqin', res.get('Required_Area_sqin', 0))
        sel_area_sqin = res.get('Selected_Orifice_Area_sqin', 0)
        req_area = req_area_sqin * mult
        sel_area = sel_area_sqin * mult if isinstance(sel_area_sqin, (int, float)) else sel_area_sqin

        self.res_area.setText(f"{req_area:.4f} {unit}")

        letter = res.get('Selected_Orifice_Letter', '-')
        desig = get_api_526_designation(letter)
        if "Multiple" in str(letter):
            self.res_orifice.setStyleSheet(
                "color: #FFFFFF; background-color: #DC2626; font-weight: bold; "
                "padding: 3px 6px; border-radius: 4px;"
            )
            self.res_orifice.setText(
                "DIKKAT: 'T' Orifisini asti! Lutfen Paralel Vana Sayisini artirin."
            )
        elif letter != '-':
            self.res_orifice.setStyleSheet("color: #1E3A5F; font-weight: bold;")
            desig_suffix = f" | API 526: {desig}" if desig else ""
            self.res_orifice.setText(f"{letter} ({sel_area:.2f} {unit}{desig_suffix})")
        else:
            self.res_orifice.setText("-")

        # Effective orifice area: optional non-standard override or selected standard orifice
        eff_area_sqin = sel_area_sqin if isinstance(sel_area_sqin, (int, float)) and sel_area_sqin > 0 else None
        loading = res.get('Orifice_Loading_Pct')
        custom_txt = self.nonstd_area_input.text().strip() if hasattr(self, 'nonstd_area_input') else ""
        if custom_txt:
            try:
                custom_val = float(custom_txt)
                if custom_val > 0 and req_area_sqin > 0:
                    eff_area_sqin = custom_val / mult
                    loading = (req_area_sqin / eff_area_sqin) * 100.0
                    if eff_area_sqin < req_area_sqin:
                        self.show_warning("Ozel (Non-Std) orifis alani gerekli alandan kucuk!")
                    else:
                        self._check_result_warnings(res)
            except ValueError:
                pass
        elif hasattr(self, 'nonstd_area_input'):
            self._check_result_warnings(res)

        if isinstance(loading, (int, float)):
            suffix = "ozel orifis kapasitesi" if custom_txt else "secili orifis kapasitesi"
            self.res_loading.setText(f"{loading:.1f}% {suffix}")
            self.loading_bar.setValue(int(min(max(loading, 0.0), 100.0)))
            self.loading_bar.setStyleSheet(loading_bar_stylesheet(float(loading)))
            self.loading_bar.setVisible(True)
        else:
            self.res_loading.setText("-")
            self.loading_bar.setValue(0)
            self.loading_bar.setVisible(False)

        flow_val, flow_unit, num_valves = self._get_relieving_flow_for_rated()
        if flow_val and req_area_sqin > 0 and eff_area_sqin and eff_area_sqin > 0:
            try:
                rc = calculate_rated_capacity(req_area_sqin, eff_area_sqin, flow_val, num_valves=num_valves)
                if num_valves > 1:
                    self.res_rated_flow.setText(
                        f"{rc['rated_flow_per_valve']:,.2f} / vana (Toplam: {rc['rated_flow_total']:,.2f} {flow_unit})"
                    )
                else:
                    self.res_rated_flow.setText(f"{rc['rated_flow_per_valve']:,.2f} {flow_unit}")
            except ValueError:
                self.res_rated_flow.setText("-")
        else:
            self.res_rated_flow.setText("-")

    def export_report(self):
        if not hasattr(self, 'last_res') or self.last_res is None:
            QMessageBox.warning(self, "Uyari", "Lutfen once HESAPLA butonuna basin.")
            return
        unit_system = "SI" if self.res_area_unit.currentText() == "mm²" else "USC"
        results = self._get_export_results()
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "Raporu Kaydet", "PSV_Sizing_Report.pdf",
            "PDF Files (*.pdf);;HTML Files (*.html)",
        )
        if not file_path:
            return
        if file_path.lower().endswith(".pdf") or "PDF" in selected_filter:
            if not file_path.lower().endswith(".pdf"):
                file_path += ".pdf"
            export_report_pdf(self.tab_name, self.last_inputs, results, file_path, unit_system)
            QDesktopServices.openUrl(QUrl.fromLocalFile(file_path))
        else:
            generate_and_open_report(
                self.tab_name, self.last_inputs, results, unit_system, output_path=file_path
            )

    def copy_summary(self):
        if not hasattr(self, 'last_res') or self.last_res is None:
            return ""
        lines = [f"PSV Sizing Summary - {self.tab_name}"]
        for key, val in self._get_export_results().items():
            lines.append(f"  {key}: {val}")
        summary = "\n".join(lines)
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(summary)
        return summary

    def _get_export_results(self):
        """Override in subclass to return result dict for PDF export."""
        results = {
            "Required Area": self.res_area.text(),
            "Selected API Orifice": self.res_orifice.text(),
            "Orifice Loading": self.res_loading.text(),
        }
        if hasattr(self, 'res_rated_flow') and self.res_rated_flow.text() != "-":
            results["Rated Flow (Anma Debisi)"] = self.res_rated_flow.text()
        if hasattr(self, 'nonstd_area_input') and self.nonstd_area_input.text().strip():
            results["Non-Std Orifice Area"] = (
                f"{self.nonstd_area_input.text().strip()} {self.res_area_unit.currentText()}"
            )
        if hasattr(self, 'warning_banner') and self.warning_banner.isVisible():
            results["Engineering Warning"] = self.warning_banner.text()
        return results

    def show_graph(self):
        if not hasattr(self, 'last_res') or self.last_res is None:
            QMessageBox.warning(self, "Uyari", "Lutfen once HESAPLA butonuna basin.")
            return
        from desktop.graph_window import PlotWindow
        results = self._get_graph_results()
        self.plot_win = PlotWindow(self, self.tab_name, self.last_inputs, results)
        self.plot_win.exec_()

    def show_3d_view(self):
        if not hasattr(self, 'last_res') or self.last_res is None:
            QMessageBox.warning(self, "Uyari", "Lutfen once HESAPLA butonuna basin.")
            return
        from desktop.viewer_3d import PSVViewer3DWindow
        letter = str(self.last_res.get('Selected_Orifice_Letter', 'G'))
        if len(letter) > 2:
            letter = 'T'
        valve_type = (self.last_inputs or {}).get('valve_type', 'conventional')
        self.view3d_win = PSVViewer3DWindow(self, orifice_letter=letter, valve_type=valve_type, tab_name=self.tab_name)
        self.view3d_win.exec_()

    def _get_graph_results(self):
        """Override in subclass to return result dict for graph window."""
        return {
            "res_area": self.res_area.text(),
            "res_orifice": self.res_orifice.text(),
            "req_area_sqin": self.last_res.get('Required_Area_Final_sqin',
                                               self.last_res.get('Required_Area_sqin', 0)),
            "sel_area_sqin": self.last_res.get('Selected_Orifice_Area_sqin', 0)
        }

    def on_calc_error(self, err_msg):
        self.calc_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.empty_cue.setVisible(False)
        self._set_post_calc_actions_enabled(False)
        self.clear_warning()
        self.res_area.setText("Error")
        QMessageBox.critical(self, "Calculation Error", err_msg)
