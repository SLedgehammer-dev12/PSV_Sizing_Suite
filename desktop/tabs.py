from PyQt5.QtWidgets import (QVBoxLayout, QHBoxLayout, QGridLayout,
                              QLineEdit, QComboBox, QPushButton, QLabel,
                              QMessageBox, QGroupBox, QCheckBox, QWidget,
                              QStackedWidget, QSizePolicy,
                              QTableWidget, QTableWidgetItem, QHeaderView)

from core.unit_converter import (barg_to_psia, bara_to_psia, m3_h_to_gpm, kg_h_to_lb_h, c_to_rankine, m3_kg_to_ft3_lb,
                                 kg_s_to_lb_h, actual_m3_h_to_lb_h, sm3_h_to_lb_h, nm3_h_to_lb_h, barg_to_psig, psig_to_barg)
from desktop.workers import LiquidCalcWorker, GasCalcWorker, TwoPhaseCalcWorker
from core.thermo_props import get_coolprop_fluids
from core.two_phase import calculate_two_phase_flash_omega
from desktop.base_tab import BaseCalcTab
from desktop.theme import attach_int_validator, attach_numeric_validator

class LiquidReliefTab(BaseCalcTab):
    def __init__(self):
        super().__init__("Liquid Relief")

    def _context_hint(self):
        return (
            "API 520 Part I §5.8 (Sivi Tahliyesi): Debi, P1/P2, ozgul agirlik G ve viskoziteyi girin. "
            "100 cP uzerinde Kv iteratif olarak hesaplanir; Balanced Bellows icin Kw uygulanir."
        )

    def init_inputs(self):
        input_group = QGroupBox("Isletme Kosullari ve Sivi Ozellikleri")
        grid = QGridLayout()

        preset_row = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.addItems(["Ozel / Varsayilan", "Su (Dusuk Viskozite)", "Viskoz Ham Petrol (500 cP)"])
        self.preset_combo.currentTextChanged.connect(self._apply_preset)
        preset_row.addWidget(self.preset_combo)

        flow_layout = QHBoxLayout()
        self.flow_input = QLineEdit("60")
        attach_numeric_validator(self.flow_input, 1e-6, 1e9, allow_zero=False, tip="Tahliye hacim debisi (pozitif)")
        self.flow_unit = QComboBox()
        self.flow_unit.addItems(["m3/h", "US gpm"])
        flow_layout.addWidget(self.flow_input)
        flow_layout.addWidget(self.flow_unit)

        p1_layout = QHBoxLayout()
        self.p1_input = QLineEdit("52.8")
        attach_numeric_validator(self.p1_input, 1e-6, 1e7, allow_zero=False, tip="Bosaltma basinci P1 = Pset*(1+OP) + Patm")
        self.p1_unit = QComboBox()
        self.p1_unit.addItems(["barg", "psia"])
        p1_layout.addWidget(self.p1_input)
        p1_layout.addWidget(self.p1_unit)

        p2_layout = QHBoxLayout()
        self.p2_input = QLineEdit("1.0")
        attach_numeric_validator(self.p2_input, 0.0, 1e7, allow_zero=True, tip="Toplam karsi basinc P2 (P1'den kucuk olmali)")
        self.p2_unit = QComboBox()
        self.p2_unit.addItems(["barg", "psia"])
        p2_layout.addWidget(self.p2_input)
        p2_layout.addWidget(self.p2_unit)

        self.g_input = QLineEdit("1.1")
        attach_numeric_validator(self.g_input, 0.05, 20.0, allow_zero=False, tip="Ozgul agirlik G (Su = 1.0, hafif hidrokarbon = 0.5-0.8)")
        self.mu_input = QLineEdit("1.0")
        attach_numeric_validator(self.mu_input, 0.001, 1e7, allow_zero=False, tip="Dinamik viskozite (cP). >100 cP icin Eq. 34 Kv iterasyonu uygulanir.")
        self.num_valves_input = QLineEdit("1")
        attach_int_validator(self.num_valves_input, 1, 50, tip="Paralel calisan esit vana sayisi")

        grid.addWidget(QLabel("Ornek Senaryo:"), 0, 0)
        grid.addLayout(preset_row, 0, 1)
        grid.addWidget(QLabel("Debi (Flow Rate):"), 0, 2)
        grid.addLayout(flow_layout, 0, 3)
        grid.addWidget(QLabel("Tahliye Basinci (P1):"), 1, 0)
        grid.addLayout(p1_layout, 1, 1)
        grid.addWidget(QLabel("Toplam Karsi Basinc (P2):"), 1, 2)
        grid.addLayout(p2_layout, 1, 3)
        grid.addWidget(QLabel("Ozgul Agirlik (G):"), 2, 0)
        grid.addWidget(self.g_input, 2, 1)
        grid.addWidget(QLabel("Viskozite (cP):"), 2, 2)
        grid.addWidget(self.mu_input, 2, 3)
        grid.addWidget(QLabel("Paralel Vana Sayisi:"), 3, 0)
        grid.addWidget(self.num_valves_input, 3, 1)

        self.valve_type_combo = QComboBox()
        self.valve_type_combo.addItems(["conventional", "balanced_bellows", "pilot"])
        self.valve_type_combo.setToolTip("conventional: Kw yok | balanced_bellows: Fig. 32 Kw | pilot: yuksek karsi basinc")
        grid.addWidget(QLabel("Vana Tipi:"), 3, 2)
        grid.addWidget(self.valve_type_combo, 3, 3)

        self.kc_check = QCheckBox("Membran / Patlama Diski Mevcut (Kc = 0.9)")
        self.kc_check.setToolTip("PSV girisinde rupture disk varsa API 520 geregi Kc = 0.9 uygulanir")
        grid.addWidget(self.kc_check, 4, 0, 1, 4)

        input_group.setLayout(grid)
        self.main_layout.insertWidget(0, input_group)

    def _apply_preset(self, label: str):
        if "Su" in label:
            self.flow_input.setText("25.0")
            self.flow_unit.setCurrentText("m3/h")
            self.p1_input.setText("11.0")
            self.p1_unit.setCurrentText("barg")
            self.p2_input.setText("0.5")
            self.p2_unit.setCurrentText("barg")
            self.g_input.setText("1.0")
            self.mu_input.setText("1.0")
        elif "Viskoz" in label:
            self.flow_input.setText("45.0")
            self.flow_unit.setCurrentText("m3/h")
            self.p1_input.setText("15.0")
            self.p1_unit.setCurrentText("barg")
            self.p2_input.setText("1.0")
            self.p2_unit.setCurrentText("barg")
            self.g_input.setText("0.9")
            self.mu_input.setText("500.0")

    def _area_row(self):
        return 2

    def _add_result_widgets(self, layout):
        self.res_re = QLabel("-")
        self.res_kv = QLabel("-")
        layout.addWidget(QLabel("Reynolds Number (Re):"), 0, 0)
        layout.addWidget(self.res_re, 0, 1)
        layout.addWidget(QLabel("Viscosity Corr. (Kv):"), 0, 2)
        layout.addWidget(self.res_kv, 0, 3)

    def _update_extra_results(self, res):
        self.res_re.setText(f"{res['Reynolds_Number']:.2f}")
        self.res_kv.setText(f"{res['Kv']:.4f}")

    def _get_export_results(self):
        base = super()._get_export_results()
        base.update({
            "Reynolds Number (Re)": self.res_re.text(),
            "Viscosity Corr. (Kv)": self.res_kv.text()
        })
        return base

    def run_calculation(self):
        try:
            flow = float(self.flow_input.text())
            p1 = float(self.p1_input.text())
            p2 = float(self.p2_input.text())
            g = float(self.g_input.text())
            mu = float(self.mu_input.text())

            if self.flow_unit.currentText() == "m3/h":
                flow = m3_h_to_gpm(flow)
            if self.p1_unit.currentText() == "barg":
                p1 = barg_to_psia(p1)
            if self.p2_unit.currentText() == "barg":
                p2 = barg_to_psia(p2)

            num_valves = int(self.num_valves_input.text())
            if num_valves < 1:
                num_valves = 1

            inputs = {'q_gpm': flow, 'p1_psia': p1, 'p2_psia': p2, 'g': g, 'mu_cp': mu, 'num_valves': num_valves, 'valve_type': self.valve_type_combo.currentText(), 'overpressure_pct': 10.0,
                      'kc': 0.9 if self.kc_check.isChecked() else 1.0}
            self.last_inputs = inputs

            self.calc_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.res_area.setText("Calculating...")

            self._start_worker(LiquidCalcWorker(inputs))
        except ValueError:
            QMessageBox.warning(self, "Input Error", "Please enter valid numerical values.")
        except Exception as e:
            QMessageBox.critical(self, "Calculation Error", f"Unexpected error: {str(e)}")


class GasReliefTab(BaseCalcTab):
    def __init__(self):
        self.coolprop_fluids = get_coolprop_fluids()
        super().__init__("Gas/Vapor Relief")

    def _context_hint(self):
        return (
            "API 520 Part I §5.6 & Annex B: CoolProp bilesim tablosu doldurulursa Z, MW ve k otomatik hesaplanir; "
            "yuksek basinc / superkritik kosullar icin Annex B Dogrudan Entegrasyon secilebilir."
        )

    def init_inputs(self):
        comp_group = QGroupBox("Akiskan Bilesimi ve Termodinamik Model (CoolProp)")
        comp_layout = QVBoxLayout()
        
        frac_type_layout = QHBoxLayout()
        frac_type_layout.addWidget(QLabel("Kesir Tipi:"))
        self.frac_type_combo = QComboBox()
        self.frac_type_combo.addItems(["Mole %", "Mass %"])
        frac_type_layout.addWidget(self.frac_type_combo)
        frac_type_layout.addWidget(QLabel("EOS:"))
        self.eos_combo = QComboBox()
        self.eos_combo.addItems(["HEOS", "PR", "SRK"])
        self.eos_combo.setToolTip("HEOS: yuksek hassasiyet (mevcutsa); PR/SRK: hidrokarbon ve BIP eksik karisimlar")
        frac_type_layout.addWidget(self.eos_combo)
        frac_type_layout.addWidget(QLabel("Yontem:"))
        self.method_combo = QComboBox()
        self.method_combo.addItems(["API 520 Gas", "API 520 Annex B Direct Integration"])
        self.method_combo.setToolTip("Annex B: kritik nokta yakini / superkritik akiskanlar icin izentropik sayisal entegrasyon")
        frac_type_layout.addWidget(self.method_combo)
        frac_type_layout.addWidget(QLabel("Ornek:"))
        self.preset_combo = QComboBox()
        self.preset_combo.addItems(["Ozel / Manuel", "Dogalgaz (C1/C2)", "Yuksek Basinc Metan (Annex B)"])
        self.preset_combo.currentTextChanged.connect(self._apply_preset)
        frac_type_layout.addWidget(self.preset_combo)
        frac_type_layout.addStretch()
        comp_layout.addLayout(frac_type_layout)

        self.comp_table = QTableWidget(0, 2)
        self.comp_table.setHorizontalHeaderLabels(["Fluid", "Fraction (%)"])
        self.comp_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.comp_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.comp_table.horizontalHeader().setMinimumSectionSize(95)
        self.comp_table.setMaximumHeight(92)
        
        btn_layout = QHBoxLayout()
        self.btn_add_fluid = QPushButton("+ Add Fluid")
        self.btn_add_fluid.clicked.connect(self.add_fluid_row)
        self.btn_remove_fluid = QPushButton("- Remove Selected")
        self.btn_remove_fluid.clicked.connect(self.remove_fluid_row)
        self.comp_sum_label = QLabel("")
        self.comp_sum_label.setVisible(False)
        btn_layout.addWidget(self.btn_add_fluid)
        btn_layout.addWidget(self.btn_remove_fluid)
        btn_layout.addStretch()
        btn_layout.addWidget(self.comp_sum_label)
        
        comp_layout.addWidget(self.comp_table)
        comp_layout.addLayout(btn_layout)
        comp_group.setLayout(comp_layout)
        self.main_layout.insertWidget(0, comp_group)

        input_group = QGroupBox("Isletme Kosullari ve Gaz Ozellikleri")
        grid = QGridLayout()

        flow_layout = QHBoxLayout()
        self.flow_input = QLineEdit("9633")
        attach_numeric_validator(self.flow_input, 1e-6, 1e9, allow_zero=False, tip="Tahliye kutle/hacim debisi")
        self.flow_unit = QComboBox()
        self.flow_unit.addItems(["kg/h", "lb/h", "kg/s", "m3/h", "sm3/h", "Nm3/h"])
        flow_layout.addWidget(self.flow_input)
        flow_layout.addWidget(self.flow_unit)

        self.set_p_input = QLineEdit("14.0")
        attach_numeric_validator(self.set_p_input, 0.01, 1e6, allow_zero=False, tip="Vana acma (set) basinci Pset")
        self.set_p_unit = QComboBox()
        self.set_p_unit.addItems(["barg", "psig"])
        set_p_layout = QHBoxLayout()
        set_p_layout.addWidget(self.set_p_input)
        set_p_layout.addWidget(self.set_p_unit)

        self.mawp_input = QLineEdit("16.0")
        attach_numeric_validator(self.mawp_input, 0.01, 1e6, allow_zero=False, tip="Ekipman tasarim basinci MAWP (Pset <= MAWP olmali)")
        self.mawp_unit = QComboBox()
        self.mawp_unit.addItems(["barg", "psig"])
        mawp_layout = QHBoxLayout()
        mawp_layout.addWidget(self.mawp_input)
        mawp_layout.addWidget(self.mawp_unit)

        self.atm_input = QLineEdit("1.01325")
        attach_numeric_validator(self.atm_input, 0.1, 25.0, allow_zero=False, tip="Yerel atmosferik basinc (deniz seviyesi: 1.01325 bara / 14.6959 psia)")
        self.atm_unit = QComboBox()
        self.atm_unit.addItems(["bara", "psia"])
        atm_layout = QHBoxLayout()
        atm_layout.addWidget(self.atm_input)
        atm_layout.addWidget(self.atm_unit)

        self.op_input = QLineEdit("10.0")
        attach_numeric_validator(self.op_input, 0.0, 50.0, allow_zero=True, tip="Asiri basinc % (Tek vana: %10, coklu: %16, yangin: %21)")

        p2_layout = QHBoxLayout()
        self.p2_input = QLineEdit("1.2")
        attach_numeric_validator(self.p2_input, 0.0, 1e6, allow_zero=True, tip="Toplam karsi basinc P2 (superempoze + built-up)")
        self.p2_unit = QComboBox()
        self.p2_unit.addItems(["barg", "psia"])
        p2_layout.addWidget(self.p2_input)
        p2_layout.addWidget(self.p2_unit)

        self.sup_bp_input = QLineEdit("0.0")
        attach_numeric_validator(self.sup_bp_input, 0.0, 1e6, allow_zero=True, tip="Sabit/degisken superempoze karsi basinc (P2'den buyuk olamaz)")
        self.sup_bp_unit = QComboBox()
        self.sup_bp_unit.addItems(["barg", "psig"])
        sup_bp_layout = QHBoxLayout()
        sup_bp_layout.addWidget(self.sup_bp_input)
        sup_bp_layout.addWidget(self.sup_bp_unit)

        t_layout = QHBoxLayout()
        self.t_input = QLineEdit("35")
        attach_numeric_validator(self.t_input, -250.0, 3000.0, allow_zero=True, tip="Tahliye sicakligi T")
        self.t_unit = QComboBox()
        self.t_unit.addItems(["°C", "°R"])
        t_layout.addWidget(self.t_input)
        t_layout.addWidget(self.t_unit)

        self.z_input = QLineEdit("0.85")
        attach_numeric_validator(self.z_input, 0.05, 3.0, allow_zero=False, tip="Sikistirilabilirlik faktoru Z (CoolProp tablosu doluysa otomatik)")
        self.z_input.setPlaceholderText("Auto or manual")
        self.mw_input = QLineEdit("21")
        attach_numeric_validator(self.mw_input, 1.0, 1000.0, allow_zero=False, tip="Molekul agirligi MW (g/mol)")

        k_layout = QHBoxLayout()
        self.k_input = QLineEdit("1.3")
        attach_numeric_validator(self.k_input, 1.001, 2.5, allow_zero=False, tip="Ozguel isi orani k = Cp/Cv")
        k_layout.addWidget(self.k_input)

        self.num_valves_input = QLineEdit("1")
        attach_int_validator(self.num_valves_input, 1, 50, tip="Paralel vana sayisi (>1 icin OP %16 onerilir)")
        self.num_valves_input.textChanged.connect(self._update_overpressure)

        self.p1_display = QLabel("— psia")
        self.p1_display.setStyleSheet("font-weight: bold; color: #1E3A5F;")

        self.bp_ratio_display = QLabel("— %")
        self.bp_ratio_display.setStyleSheet("font-weight: bold; color: #B45309;")

        for w in (self.set_p_input, self.op_input, self.atm_input, self.p2_input):
            w.textChanged.connect(self._update_live_pressures)
        for c in (self.set_p_unit, self.atm_unit, self.p2_unit):
            c.currentTextChanged.connect(self._update_live_pressures)
        self._update_live_pressures()

        grid.addWidget(QLabel("Flow Rate:"), 0, 0)
        grid.addLayout(flow_layout, 0, 1)
        grid.addWidget(QLabel("Set Pressure (Pset):"), 0, 2)
        grid.addLayout(set_p_layout, 0, 3)

        grid.addWidget(QLabel("Atmospheric Pressure:"), 1, 0)
        grid.addLayout(atm_layout, 1, 1)
        grid.addWidget(QLabel("Overpressure %:"), 1, 2)
        grid.addWidget(self.op_input, 1, 3)

        grid.addWidget(QLabel("MAWP (Design Pressure):"), 2, 0)
        grid.addLayout(mawp_layout, 2, 1)
        grid.addWidget(QLabel("Relieving Temp (T):"), 2, 2)
        grid.addLayout(t_layout, 2, 3)

        grid.addWidget(QLabel("Superimposed Back Pressure:"), 3, 0)
        grid.addLayout(sup_bp_layout, 3, 1)
        grid.addWidget(QLabel("Total Back Pressure (P2):"), 3, 2)
        grid.addLayout(p2_layout, 3, 3)

        grid.addWidget(QLabel("Compressibility (Z):"), 4, 0)
        grid.addWidget(self.z_input, 4, 1)
        grid.addWidget(QLabel("Molecular Weight (MW):"), 4, 2)
        grid.addWidget(self.mw_input, 4, 3)

        grid.addWidget(QLabel("Specific Heat Ratio (k):"), 5, 0)
        grid.addLayout(k_layout, 5, 1)
        grid.addWidget(QLabel("Valve Type:"), 5, 2)
        self.valve_type_combo = QComboBox()
        self.valve_type_combo.addItems(["conventional", "balanced_bellows", "pilot"])
        grid.addWidget(self.valve_type_combo, 5, 3)

        grid.addWidget(QLabel("Number of Parallel Valves:"), 6, 0)
        grid.addWidget(self.num_valves_input, 6, 1)

        self.kc_check = QCheckBox("Rupture Disk Upstream (Kc = 0.9)")
        grid.addWidget(self.kc_check, 6, 2, 1, 2)

        grid.addWidget(QLabel("Relieving P1 (auto-calc):"), 7, 0)
        grid.addWidget(self.p1_display, 7, 1)
        grid.addWidget(QLabel("BP Ratio % (P2/Pset):"), 7, 2)
        grid.addWidget(self.bp_ratio_display, 7, 3)

        input_group.setLayout(grid)
        self.main_layout.insertWidget(1, input_group)

    def _update_overpressure(self):
        try:
            n = int(self.num_valves_input.text())
        except ValueError:
            return
        self.op_input.setText("10.0" if n == 1 else "16.0")

    def _update_live_pressures(self):
        try:
            set_p_raw = float(self.set_p_input.text())
            atm_raw = float(self.atm_input.text())
            op_pct = float(self.op_input.text())
            p2_raw = float(self.p2_input.text())
        except ValueError:
            self.p1_display.setText("- psia")
            self.bp_ratio_display.setText("- %")
            return
        atm_psia = bara_to_psia(atm_raw) if self.atm_unit.currentText() == "bara" else atm_raw
        set_psig = set_p_raw if self.set_p_unit.currentText() == "psig" else barg_to_psig(set_p_raw)
        p1 = set_psig * (1.0 + op_pct / 100.0) + atm_psia
        p2 = barg_to_psia(p2_raw, atm_psia) if self.p2_unit.currentText() == "barg" else p2_raw
        bp_ratio = max((p2 - atm_psia), 0.0) / max(set_psig, 0.001) * 100.0
        self.p1_display.setText(f"{p1:.2f} psia ({set_p_raw:.2f} {self.set_p_unit.currentText()})")
        self.bp_ratio_display.setText(f"{bp_ratio:.1f}% (P2={p2:.2f} psia)")

    def _apply_preset(self, label: str):
        if "Dogalgaz" in label:
            self.comp_table.setRowCount(0)
            for fl, pct in (("Methane", "90"), ("Ethane", "10")):
                self.add_fluid_row()
                r = self.comp_table.rowCount() - 1
                self.comp_table.cellWidget(r, 0).setCurrentText(fl)
                self.comp_table.cellWidget(r, 1).setText(pct)
            self.eos_combo.setCurrentText("PR")
            self.method_combo.setCurrentText("API 520 Gas")
            self.flow_input.setText("12000")
            self.flow_unit.setCurrentText("kg/h")
            self.set_p_input.setText("25.0")
            self.set_p_unit.setCurrentText("barg")
            self.mawp_input.setText("28.0")
            self.mawp_unit.setCurrentText("barg")
            self.t_input.setText("40")
            self.t_unit.setCurrentText("°C")
        elif "Yuksek Basinc Metan" in label:
            self.comp_table.setRowCount(0)
            self.add_fluid_row()
            self.comp_table.cellWidget(0, 0).setCurrentText("Methane")
            self.comp_table.cellWidget(0, 1).setText("100")
            self.eos_combo.setCurrentText("HEOS")
            self.method_combo.setCurrentText("API 520 Annex B Direct Integration")
            self.flow_input.setText("15000")
            self.flow_unit.setCurrentText("kg/h")
            self.set_p_input.setText("100.0")
            self.set_p_unit.setCurrentText("barg")
            self.mawp_input.setText("110.0")
            self.mawp_unit.setCurrentText("barg")
            self.t_input.setText("25")
            self.t_unit.setCurrentText("°C")
        elif "Ozel" in label:
            self.comp_table.setRowCount(0)
            self.update_property_inputs_state()

    def _area_row(self):
        return 2

    def _add_result_widgets(self, layout):
        self.res_flow_type = QLabel("-")
        self.res_flow_type.setStyleSheet("color: #1E3A5F; font-weight: bold;")
        layout.addWidget(QLabel("Flow Regime:"), 0, 0)
        layout.addWidget(self.res_flow_type, 0, 1, 1, 3)

        self.res_note = QLabel("")
        self.res_note.setWordWrap(True)
        self.res_note.setStyleSheet("color: #B45309; font-weight: bold;")
        layout.addWidget(self.res_note, 1, 0, 1, 4)

    def _update_extra_results(self, res):
        inputs = getattr(self, 'last_inputs', None)
        if 'Computed_w_lb_h' in res and isinstance(inputs, dict):
            inputs['w_lb_h'] = res['Computed_w_lb_h']
        if 'Computed_Z' in res:
            self.z_input.setText(f"{res['Computed_Z']:.4f}")
            if isinstance(inputs, dict):
                inputs['z'] = res['Computed_Z']
        if 'Computed_MW' in res:
            self.mw_input.setText(f"{res['Computed_MW']:.2f}")
            if isinstance(inputs, dict):
                inputs['mw'] = res['Computed_MW']
        if 'Computed_k' in res:
            self.k_input.setText(f"{res['Computed_k']:.4f}")
            if isinstance(inputs, dict):
                inputs['k'] = res['Computed_k']
        flow_txt = res['Flow_Type']
        if res.get('EOS_Used'):
            flow_txt = f"{flow_txt} ({res['EOS_Used']})"
        self.res_flow_type.setText(flow_txt)
        self.res_note.setText(res.get('Backpressure_Note', ""))

    def _get_export_results(self):
        base = super()._get_export_results()
        base["Flow Regime"] = self.res_flow_type.text()
        return base

    def add_fluid_row(self):
        row = self.comp_table.rowCount()
        self.comp_table.insertRow(row)
        
        combo = QComboBox()
        combo.addItems(self.coolprop_fluids)
        if "Methane" in self.coolprop_fluids:
            combo.setCurrentText("Methane")
            
        self.comp_table.setCellWidget(row, 0, combo)
        
        frac_input = QLineEdit("100" if row == 0 else "0")
        frac_input.textChanged.connect(self._update_comp_sum)
        self.comp_table.setCellWidget(row, 1, frac_input)
        self.update_property_inputs_state()

    def remove_fluid_row(self):
        current_row = self.comp_table.currentRow()
        if current_row >= 0:
            self.comp_table.removeRow(current_row)
        self.update_property_inputs_state()

    def _update_comp_sum(self):
        if self.comp_table.rowCount() == 0:
            self.comp_sum_label.setText("")
            self.comp_sum_label.setVisible(False)
            return
        total = 0.0
        for row in range(self.comp_table.rowCount()):
            edit = self.comp_table.cellWidget(row, 1)
            if edit is not None:
                try:
                    total += max(0.0, float(edit.text()))
                except ValueError:
                    pass
        if 99.9 <= total <= 100.1:
            self.comp_sum_label.setText(f"Toplam: {total:.2f}% (Uygun)")
            self.comp_sum_label.setStyleSheet("font-weight: bold; color: #059669;")
        else:
            self.comp_sum_label.setText(f"Toplam: {total:.2f}% (100% olmali)")
            self.comp_sum_label.setStyleSheet("font-weight: bold; color: #DC2626;")
        self.comp_sum_label.setVisible(True)

    def update_property_inputs_state(self):
        has_fluids = self.comp_table.rowCount() > 0
        self.z_input.setReadOnly(has_fluids)
        self.mw_input.setReadOnly(has_fluids)
        self.k_input.setReadOnly(has_fluids)
        
        style = "background-color: #f0f0f0; color: #7f8c8d;" if has_fluids else ""
        self.z_input.setStyleSheet(style)
        self.mw_input.setStyleSheet(style)
        self.k_input.setStyleSheet(style)
        self._update_comp_sum()

    def get_composition(self):
        comp = {}
        for row in range(self.comp_table.rowCount()):
            fluid_combo = self.comp_table.cellWidget(row, 0)
            frac_input = self.comp_table.cellWidget(row, 1)
            if fluid_combo and frac_input:
                fluid = fluid_combo.currentText()
                if fluid == "Water (Steam)":
                    fluid = "Water"
                try:
                    frac_percent = float(frac_input.text())
                    if frac_percent > 0:
                        comp[fluid] = comp.get(fluid, 0.0) + (frac_percent / 100.0)
                except ValueError:
                    pass
        return comp

    def run_calculation(self):
        try:
            comp = self.get_composition()

            flow = float(self.flow_input.text())
            set_p_raw = float(self.set_p_input.text())
            mawp_raw = float(self.mawp_input.text())
            atm_raw = float(self.atm_input.text())
            op_pct = float(self.op_input.text())
            p2_raw = float(self.p2_input.text())
            sup_bp_raw = float(self.sup_bp_input.text())
            t_raw = float(self.t_input.text())

            set_p_unit = self.set_p_unit.currentText()
            mawp_unit = self.mawp_unit.currentText()
            atm_unit = self.atm_unit.currentText()

            atm_psia = bara_to_psia(atm_raw) if atm_unit == "bara" else atm_raw
            set_psig = set_p_raw if set_p_unit == "psig" else barg_to_psig(set_p_raw)
            mawp_psig = mawp_raw if mawp_unit == "psig" else barg_to_psig(mawp_raw)

            if set_psig > mawp_psig:
                QMessageBox.warning(self, "Set Pressure > MAWP",
                    f"Set Pressure ({set_psig:.2f} psig) exceeds "
                    f"MAWP ({mawp_psig:.2f} psig). Please verify.")

            p1 = set_psig * (1.0 + op_pct / 100.0) + atm_psia
            self.p1_display.setText(f"{p1:.2f} psia (Set={set_p_raw:.2f} {set_p_unit}, "
                                    f"OP={op_pct:.1f}%, Atm={atm_raw:.4f} {atm_unit})")

            p2 = barg_to_psia(p2_raw, atm_psia) if self.p2_unit.currentText() == "barg" else p2_raw
            if self.sup_bp_unit.currentText() == "barg":
                sup_bp = barg_to_psia(sup_bp_raw, atm_psia)
            else:
                sup_bp = sup_bp_raw + atm_psia
            if sup_bp > p2 + 1e-6:
                QMessageBox.warning(self, "Back Pressure Inconsistent",
                    f"Superimposed back pressure ({sup_bp:.2f} psia) exceeds the total "
                    f"back pressure P2 ({p2:.2f} psia). Please verify the inputs.")

            bp_ratio = max((p2 - atm_psia), 0.0) / max(set_psig, 0.001) * 100.0
            self.bp_ratio_display.setText(f"{bp_ratio:.1f}% (P2={p2:.2f} psia)")

            t = c_to_rankine(t_raw) if self.t_unit.currentText() == "°C" else t_raw
            eos = self.eos_combo.currentText()
            sizing_method = self.method_combo.currentText()
            fraction_type = "mass" if "Mass" in self.frac_type_combo.currentText() else "mole"
            flow_unit = self.flow_unit.currentText()

            if sizing_method == "API 520 Annex B Direct Integration" and not comp:
                QMessageBox.warning(
                    self, "Input Error",
                    "Annex B Direct Integration requires at least one fluid in the Fluid Composition table."
                )
                return

            if comp:
                z = None
                mw = None
                k = None
                flow_lb_h = None
            else:
                try:
                    z = float(self.z_input.text())
                    mw = float(self.mw_input.text())
                    k = float(self.k_input.text())
                except ValueError:
                    QMessageBox.warning(self, "Input Error",
                        "Gaz kompozisyonu bos oldugundan manuel Z, MW ve k degerleri gereklidir.")
                    return

                if flow_unit == "kg/h":
                    flow_lb_h = kg_h_to_lb_h(flow)
                elif flow_unit == "kg/s":
                    flow_lb_h = kg_s_to_lb_h(flow)
                elif flow_unit == "m3/h":
                    flow_lb_h = actual_m3_h_to_lb_h(flow, p1, t, mw, z)
                elif flow_unit == "sm3/h":
                    flow_lb_h = sm3_h_to_lb_h(flow, mw)
                elif flow_unit == "Nm3/h":
                    flow_lb_h = nm3_h_to_lb_h(flow, mw)
                else:
                    flow_lb_h = flow

            num_valves = int(self.num_valves_input.text())
            if num_valves < 1:
                num_valves = 1

            sp_psig = set_psig
            inputs = {
                'w_lb_h': flow_lb_h, 'flow_raw': flow, 'flow_unit': flow_unit,
                'p1_psia': p1, 'p2_psia': p2,
                't_rankine': t, 'z': z, 'mw': mw, 'k': k,
                'composition': comp, 'fraction_type': fraction_type,
                'eos': eos, 'sizing_method': sizing_method,
                'num_valves': num_valves,
                'valve_type': self.valve_type_combo.currentText(),
                'set_pressure_psig': sp_psig,
                'overpressure_pct': op_pct,
                'atm_psia': atm_psia,
                'superimposed_backpressure_psia': sup_bp,
                'kc': 0.9 if self.kc_check.isChecked() else 1.0,
            }
            self.last_inputs = inputs

            self.calc_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.res_area.setText("Calculating...")
            
            self._start_worker(GasCalcWorker(inputs))
        except ValueError:
            QMessageBox.warning(self, "Input Error", "Please enter valid numerical values.")
        except Exception as e:
            QMessageBox.critical(self, "Calculation Error", f"Unexpected error: {str(e)}")


class TwoPhaseReliefTab(BaseCalcTab):
    def __init__(self):
        super().__init__("Two-Phase Relief")

    def _context_hint(self):
        return (
            "API 520 Part I Annex C (Iki-Fazli Omega Yontemi): Giris ozgul hacmi (v0) ve %90 P0 izentropik "
            "flash ozgul hacmini (v9 >= v0) girin veya CoolProp Flash yardimcisi ile otomatik hesaplayin."
        )

    def init_inputs(self):
        input_group = QGroupBox("Girdiler (Iki-Fazli Akis - API 520 Annex C)")
        outer_layout = QVBoxLayout()
        outer_layout.setSpacing(6)
        grid = QGridLayout()

        self.regime_combo = QComboBox()
        self.regime_combo.addItems([
            "1. Flashing Omega (v0/v9 - Genis Kaynama)",
            "2. Non-Flashing / Frozen (Gaz + Buharlasmayan Sivi)",
            "3. Close-Boiling Analitik (Dar Kaynama - Flashsiz)",
            "4. Subcooled Liquid Flashing (Annex C.2.3)",
            "5. Flashing + Non-Condensable Gas (Annex C.2.2)",
        ])
        self.regime_combo.currentIndexChanged.connect(self._on_regime_changed)

        self.regime_hint = QLabel()
        self.regime_hint.setWordWrap(True)
        self.regime_hint.setStyleSheet("color: #475569; font-size: 11px;")

        flow_layout = QHBoxLayout()
        self.flow_input = QLineEdit("466259.5")
        attach_numeric_validator(self.flow_input, 1e-6, 1e9, allow_zero=False, tip="Toplam iki-fazli kutle debisi")
        self.flow_unit = QComboBox()
        self.flow_unit.addItems(["kg/h", "lb/h"])
        flow_layout.addWidget(self.flow_input)
        flow_layout.addWidget(self.flow_unit)

        p0_layout = QHBoxLayout()
        self.p0_input = QLineEdit("136.14")
        attach_numeric_validator(self.p0_input, 1e-3, 1e7, allow_zero=False, tip="Tahliye basinci P0")
        self.p0_unit = QComboBox()
        self.p0_unit.addItems(["bara", "psia"])
        p0_layout.addWidget(self.p0_input)
        p0_layout.addWidget(self.p0_unit)

        pback_layout = QHBoxLayout()
        self.pback_input = QLineEdit("14.0")
        attach_numeric_validator(self.pback_input, 0.0, 1e7, allow_zero=True, tip="Karsi basinc Pa")
        self.pback_unit = QComboBox()
        self.pback_unit.addItems(["barg", "psia"])
        pback_layout.addWidget(self.pback_input)
        pback_layout.addWidget(self.pback_unit)

        self.kd_input = QLineEdit("0.85")
        attach_numeric_validator(self.kd_input, 0.1, 1.0, allow_zero=False, tip="Iki-fazli etkin bosaltma katsayisi Kd (tipik 0.85, subcooled 0.65)")
        self.num_valves_input = QLineEdit("1")
        attach_int_validator(self.num_valves_input, 1, 50, tip="Paralel vana sayisi")

        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        grid.addWidget(QLabel("Iki-Fazli Rejim:"), 0, 0)
        grid.addWidget(self.regime_combo, 0, 1, 1, 3)
        grid.addWidget(QLabel("Kutle Debisi (W):"), 1, 0)
        grid.addLayout(flow_layout, 1, 1)
        grid.addWidget(QLabel("Tahliye Basinci (P0):"), 1, 2)
        grid.addLayout(p0_layout, 1, 3)
        grid.addWidget(QLabel("Karsi Basinc:"), 2, 0)
        grid.addLayout(pback_layout, 2, 1)
        grid.addWidget(QLabel("Bosaltma Katsayisi (Kd):"), 2, 2)
        grid.addWidget(self.kd_input, 2, 3)
        grid.addWidget(QLabel("Paralel Vana Sayisi:"), 3, 0)
        grid.addWidget(self.num_valves_input, 3, 1)
        grid.addWidget(self.regime_hint, 3, 2, 1, 2)

        outer_layout.addLayout(grid)

        self.regime_stack = QStackedWidget()

        # Page 0: Flashing Omega (v0/v9 + CoolProp flash helper)
        p_flash = QWidget()
        g0 = QGridLayout(p_flash)
        g0.setContentsMargins(0, 2, 0, 0)
        g0.setColumnStretch(1, 1)
        g0.setColumnStretch(3, 1)

        v0_layout = QHBoxLayout()
        self.v0_input = QLineEdit("0.00841175")
        attach_numeric_validator(self.v0_input, 1e-7, 1e5, allow_zero=False, tip="Giris kosulundaki ozgul hacim v0")
        self.v0_unit = QComboBox()
        self.v0_unit.addItems(["m3/kg", "ft3/lb"])
        v0_layout.addWidget(self.v0_input)
        v0_layout.addWidget(self.v0_unit)

        v9_layout = QHBoxLayout()
        self.v9_input = QLineEdit("0.0090111")
        attach_numeric_validator(self.v9_input, 1e-7, 1e5, allow_zero=False, tip="0.90*P0 izentropik flash ozgul hacmi v9 (v9 >= v0)")
        self.v9_unit = QComboBox()
        self.v9_unit.addItems(["m3/kg", "ft3/lb"])
        v9_layout.addWidget(self.v9_input)
        v9_layout.addWidget(self.v9_unit)

        flash_row = QHBoxLayout()
        self.flash_fluid_combo = QComboBox()
        self.flash_fluid_combo.setMinimumWidth(110)
        self.flash_fluid_combo.addItems(["Propane", "n-Butane", "Water", "Methane", "Ammonia", "CO2"])
        self.flash_btn = QPushButton("CoolProp Flash (x=0)")
        self.flash_btn.setToolTip("Secili akiskan icin mevcut P0 basincinda x0=0 izentropik 0.90*P0 flash v0/v9 degerlerini doldurur")
        self.flash_btn.clicked.connect(self._auto_flash_v0_v9)
        flash_row.addWidget(self.flash_fluid_combo)
        flash_row.addWidget(self.flash_btn)

        g0.addWidget(QLabel("Giris Ozgul Hacmi (v0):"), 0, 0)
        g0.addLayout(v0_layout, 0, 1)
        g0.addWidget(QLabel("90% P0 Ozgul Hacim (v9):"), 0, 2)
        g0.addLayout(v9_layout, 0, 3)
        g0.addWidget(QLabel("Otomatik Flash:"), 1, 0)
        g0.addLayout(flash_row, 1, 1, 1, 3)
        self.regime_stack.addWidget(p_flash)

        # Page 1: Non-Flashing / Frozen
        p_nf = QWidget()
        g1 = QGridLayout(p_nf)
        g1.setContentsMargins(0, 2, 0, 0)
        g1.setColumnStretch(1, 1)
        g1.setColumnStretch(3, 1)
        self.nf_x0_input = attach_numeric_validator(QLineEdit("0.20"), 1e-6, 1.0, allow_zero=False, tip="Giris buhar/gaz kutle kesri x0 (0 < x0 <= 1)")
        self.nf_k_input = attach_numeric_validator(QLineEdit("1.4"), 1.01, 2.5, allow_zero=False, tip="Gaz faz ozgul isi orani k = Cp/Cv")
        self.nf_rhog_input = attach_numeric_validator(QLineEdit("1.5"), 1e-4, 500.0, allow_zero=False, tip="Giris gaz yogunlugu rho_g0 (lb/ft3)")
        self.nf_rhol_input = attach_numeric_validator(QLineEdit("50.0"), 1e-3, 500.0, allow_zero=False, tip="Giris sivi yogunlugu rho_l0 (lb/ft3)")
        g1.addWidget(QLabel("Buhar Kesri x0 (0..1):"), 0, 0)
        g1.addWidget(self.nf_x0_input, 0, 1)
        g1.addWidget(QLabel("Gaz Ozgul Isi Orani (k):"), 0, 2)
        g1.addWidget(self.nf_k_input, 0, 3)
        g1.addWidget(QLabel("Gaz Yogunlugu rho_g0 [lb/ft3]:"), 1, 0)
        g1.addWidget(self.nf_rhog_input, 1, 1)
        g1.addWidget(QLabel("Sivi Yogunlugu rho_l0 [lb/ft3]:"), 1, 2)
        g1.addWidget(self.nf_rhol_input, 1, 3)
        self.regime_stack.addWidget(p_nf)

        # Page 2: Close-Boiling Analytical
        p_cb = QWidget()
        g2 = QGridLayout(p_cb)
        g2.setContentsMargins(0, 2, 0, 0)
        g2.setColumnStretch(1, 1)
        g2.setColumnStretch(3, 1)
        self.cb_t0_input = attach_numeric_validator(QLineEdit("600.0"), 1.0, 5000.0, allow_zero=False, tip="Giris tahliye sicakligi T0 (°R)")
        self.cb_x0_input = attach_numeric_validator(QLineEdit("0.05"), 0.0, 0.999, allow_zero=True, tip="Giris buhar kutle kesri x0 (0..0.99)")
        self.cb_rhov_input = attach_numeric_validator(QLineEdit("1.8"), 1e-4, 500.0, allow_zero=False, tip="Doymus buhar yogunlugu rho_v0 (lb/ft3)")
        self.cb_rhol_input = attach_numeric_validator(QLineEdit("45.0"), 1e-3, 500.0, allow_zero=False, tip="Sivi yogunlugu rho_l0 (lb/ft3)")
        self.cb_cp_input = attach_numeric_validator(QLineEdit("0.65"), 1e-3, 20.0, allow_zero=False, tip="Sivi ozgul isisi Cp (Btu/lb°R)")
        self.cb_hvl_input = attach_numeric_validator(QLineEdit("140.0"), 1e-2, 5000.0, allow_zero=False, tip="Buharlasma gizli isisi h_vl0 (Btu/lb)")
        g2.addWidget(QLabel("Sicaklik T0 (°R):"), 0, 0)
        g2.addWidget(self.cb_t0_input, 0, 1)
        g2.addWidget(QLabel("Giris Buhar Kesri (x0):"), 0, 2)
        g2.addWidget(self.cb_x0_input, 0, 3)
        g2.addWidget(QLabel("Buhar Yog. rho_v0 [lb/ft3]:"), 1, 0)
        g2.addWidget(self.cb_rhov_input, 1, 1)
        g2.addWidget(QLabel("Sivi Yog. rho_l0 [lb/ft3]:"), 1, 2)
        g2.addWidget(self.cb_rhol_input, 1, 3)
        g2.addWidget(QLabel("Sivi Cp [Btu/lb°R]:"), 2, 0)
        g2.addWidget(self.cb_cp_input, 2, 1)
        g2.addWidget(QLabel("Gizli Isi h_vl0 [Btu/lb]:"), 2, 2)
        g2.addWidget(self.cb_hvl_input, 2, 3)
        self.regime_stack.addWidget(p_cb)

        # Page 3: Subcooled Liquid Flashing (Annex C.2.3)
        p_sub = QWidget()
        g3 = QGridLayout(p_sub)
        g3.setContentsMargins(0, 2, 0, 0)
        g3.setColumnStretch(1, 1)
        g3.setColumnStretch(3, 1)
        self.sub_ps_input = attach_numeric_validator(QLineEdit("95.0"), 0.01, 1e6, allow_zero=False, tip="T0 sicakligindaki doyma basinci Ps < P0 (psia)")
        self.sub_rho1_input = attach_numeric_validator(QLineEdit("52.0"), 1e-2, 500.0, allow_zero=False, tip="Giris sivi yogunlugu rho1 (lb/ft3)")
        self.sub_rho9_input = attach_numeric_validator(QLineEdit("44.0"), 1e-2, 500.0, allow_zero=False, tip="%90 Ps flash karisim yogunlugu rho9 <= rho1 (lb/ft3)")
        g3.addWidget(QLabel("Doyma Basinci Ps [psia]:"), 0, 0)
        g3.addWidget(self.sub_ps_input, 0, 1)
        g3.addWidget(QLabel("Sivi Yog. rho1 [lb/ft3]:"), 0, 2)
        g3.addWidget(self.sub_rho1_input, 0, 3)
        g3.addWidget(QLabel("90% Ps Yog. rho9 [lb/ft3]:"), 1, 0)
        g3.addWidget(self.sub_rho9_input, 1, 1)
        g3.addWidget(QLabel("Subcooled Q (GPM) = W / (8.021 * rho1)"), 1, 2, 1, 2)
        self.regime_stack.addWidget(p_sub)

        # Page 4: Flashing + Non-Condensable Gas (Annex C.2.2)
        p_nc = QWidget()
        g4 = QGridLayout(p_nc)
        g4.setContentsMargins(0, 2, 0, 0)
        g4.setColumnStretch(1, 1)
        g4.setColumnStretch(3, 1)
        self.nc_t0_input = attach_numeric_validator(QLineEdit("600.0"), 1.0, 5000.0, allow_zero=False, tip="Giris tahliye sicakligi T0 (°R)")
        self.nc_x0_input = attach_numeric_validator(QLineEdit("0.05"), 1e-6, 0.999, allow_zero=False, tip="Giris gaz+buhar kutle kesri x0")
        self.nc_rhovg_input = attach_numeric_validator(QLineEdit("1.2"), 1e-4, 500.0, allow_zero=False, tip="Karisim gaz+buhar yogunlugu rho_vg0 (lb/ft3)")
        self.nc_rhov_input = attach_numeric_validator(QLineEdit("1.0"), 1e-4, 500.0, allow_zero=False, tip="Saf buhar yogunlugu rho_v0 (lb/ft3)")
        self.nc_rhol_input = attach_numeric_validator(QLineEdit("52.0"), 1e-3, 500.0, allow_zero=False, tip="Sivi yogunlugu rho_l0 (lb/ft3)")
        self.nc_cp_input = attach_numeric_validator(QLineEdit("0.65"), 1e-3, 20.0, allow_zero=False, tip="Sivi ozgul isisi Cp (Btu/lb°R)")
        self.nc_hvl_input = attach_numeric_validator(QLineEdit("150.0"), 1e-2, 5000.0, allow_zero=False, tip="Gizli isi h_vl0 (Btu/lb)")
        self.nc_pv0_input = attach_numeric_validator(QLineEdit("120.0"), 1e-4, 1e6, allow_zero=False, tip="Buhar kismi basinci Pv0 (psia)")
        self.nc_pg0_input = attach_numeric_validator(QLineEdit("40.0"), 1e-4, 1e6, allow_zero=False, tip="Yogusmayan gaz kismi basinci Pg0 (psia)")
        self.nc_k_input = attach_numeric_validator(QLineEdit("1.4"), 1.01, 2.5, allow_zero=False, tip="Yogusmayan gaz k = Cp/Cv")
        g4.addWidget(QLabel("T0 (°R) / x0:"), 0, 0)
        r_nc0 = QHBoxLayout()
        r_nc0.addWidget(self.nc_t0_input)
        r_nc0.addWidget(self.nc_x0_input)
        g4.addLayout(r_nc0, 0, 1)
        g4.addWidget(QLabel("rho_vg0 / rho_v0 / rho_l0:"), 0, 2)
        r_nc1 = QHBoxLayout()
        r_nc1.addWidget(self.nc_rhovg_input)
        r_nc1.addWidget(self.nc_rhov_input)
        r_nc1.addWidget(self.nc_rhol_input)
        g4.addLayout(r_nc1, 0, 3)
        g4.addWidget(QLabel("Cp / h_vl0 [Btu]:"), 1, 0)
        r_nc2 = QHBoxLayout()
        r_nc2.addWidget(self.nc_cp_input)
        r_nc2.addWidget(self.nc_hvl_input)
        g4.addLayout(r_nc2, 1, 1)
        g4.addWidget(QLabel("Pv0 / Pg0 [psia] / k:"), 1, 2)
        r_nc3 = QHBoxLayout()
        r_nc3.addWidget(self.nc_pv0_input)
        r_nc3.addWidget(self.nc_pg0_input)
        r_nc3.addWidget(self.nc_k_input)
        g4.addLayout(r_nc3, 1, 3)
        self.regime_stack.addWidget(p_nc)

        outer_layout.addWidget(self.regime_stack)
        input_group.setLayout(outer_layout)
        self.main_layout.insertWidget(0, input_group)
        self._on_regime_changed(0)

    def _on_regime_changed(self, idx: int):
        hints = [
            "Wide Boiling / CoolProp Flash (v0 ve 90% P0 flash v9 ile).",
            "Frozen gaz + sivi akisi (buharlasma yok; w = a0 / k).",
            "Dar kaynama araligi / flash verisi yokken analitik w.",
            "Doymamis sivi flash (Ps < P0; Low vs High subcooling).",
            "Buharlasan sivi + yogusmayan gaz (iki bilesenli kritik/altkritik).",
        ]
        self.regime_hint.setText(hints[idx] if 0 <= idx < len(hints) else "")
        self.regime_stack.setCurrentIndex(idx)
        for i in range(self.regime_stack.count()):
            pol = QSizePolicy.Preferred if i == idx else QSizePolicy.Ignored
            self.regime_stack.widget(i).setSizePolicy(QSizePolicy.Preferred, pol)
        self.regime_stack.adjustSize()

    def _auto_flash_v0_v9(self):
        try:
            p0 = float(self.p0_input.text())
            p0_psia = bara_to_psia(p0) if self.p0_unit.currentText() == "bara" else p0
            fluid = self.flash_fluid_combo.currentText()
            res = calculate_two_phase_flash_omega(fluid, p0_psia=p0_psia, quality_0=0.0)
            v0_val = res["v0_ft3_lb"]
            v9_val = res["v9_ft3_lb"]
            if self.v0_unit.currentText() == "m3/kg":
                v0_val = v0_val / m3_kg_to_ft3_lb(1.0)
            if self.v9_unit.currentText() == "m3/kg":
                v9_val = v9_val / m3_kg_to_ft3_lb(1.0)
            self.v0_input.setText(f"{v0_val:.6f}")
            self.v9_input.setText(f"{v9_val:.6f}")
        except Exception as exc:
            QMessageBox.warning(self, "Flash Hatasi", f"v0/v9 hesaplanamadi: {exc}")

    def _area_row(self):
        return 2

    def _add_result_widgets(self, layout):
        self.res_omega = QLabel("-")
        self.res_hc = QLabel("-")
        self.res_g = QLabel("-")
        layout.addWidget(QLabel("Omega Parameter (w):"), 0, 0)
        layout.addWidget(self.res_omega, 0, 1)
        layout.addWidget(QLabel("Critical Pressure Ratio (hc):"), 0, 2)
        layout.addWidget(self.res_hc, 0, 3)
        layout.addWidget(QLabel("Mass Flux (G) [lb/s/ft2]:"), 1, 0)
        layout.addWidget(self.res_g, 1, 1, 1, 3)

    def _update_extra_results(self, res):
        omega = res.get('Omega', res.get('Omega_s'))
        hc = res.get('Critical_Pressure_Ratio_hc')
        g_flux = res.get('Mass_Flux_G_lb_s_ft2')
        self.res_omega.setText(f"{omega:.5f}" if isinstance(omega, (int, float)) else "-")
        self.res_hc.setText(f"{hc:.5f}" if isinstance(hc, (int, float)) else "-")
        self.res_g.setText(f"{g_flux:.2f}" if isinstance(g_flux, (int, float)) else "-")

    def _get_export_results(self):
        base = super()._get_export_results()
        base.update({
            "Regime": self.regime_combo.currentText(),
            "Omega Parameter": self.res_omega.text(),
            "Critical Pressure Ratio": self.res_hc.text(),
            "Mass Flux (G)": self.res_g.text()
        })
        return base

    def run_calculation(self):
        try:
            flow = float(self.flow_input.text())
            p0 = float(self.p0_input.text())
            pback = float(self.pback_input.text())
            kd = float(self.kd_input.text())

            if self.flow_unit.currentText() == "kg/h":
                flow = kg_h_to_lb_h(flow)
            if self.p0_unit.currentText() == "bara":
                p0 = bara_to_psia(p0)
            if self.pback_unit.currentText() == "barg":
                pback = barg_to_psia(pback)

            num_valves = int(self.num_valves_input.text())
            if num_valves < 1:
                num_valves = 1

            idx = self.regime_combo.currentIndex()
            regime_map = {
                0: 'flashing',
                1: 'non_flashing',
                2: 'close_boiling',
                3: 'subcooled',
                4: 'non_condensable',
            }
            regime = regime_map.get(idx, 'flashing')
            inputs = {
                'regime': regime,
                'w_lb_h': flow,
                'p0_psia': p0,
                'p_back_psia': pback,
                'kd': kd,
                'num_valves': num_valves,
            }

            if regime == 'flashing':
                v0 = float(self.v0_input.text())
                v9 = float(self.v9_input.text())
                if self.v0_unit.currentText() == "m3/kg":
                    v0 = m3_kg_to_ft3_lb(v0)
                if self.v9_unit.currentText() == "m3/kg":
                    v9 = m3_kg_to_ft3_lb(v9)
                inputs.update({'v0': v0, 'v9': v9})
            elif regime == 'non_flashing':
                inputs.update({
                    'x0': float(self.nf_x0_input.text()),
                    'k': float(self.nf_k_input.text()),
                    'rho_g0_lb_ft3': float(self.nf_rhog_input.text()),
                    'rho_l0_lb_ft3': float(self.nf_rhol_input.text()),
                })
            elif regime == 'close_boiling':
                inputs.update({
                    't0_rankine': float(self.cb_t0_input.text()),
                    'x0': float(self.cb_x0_input.text()),
                    'rho_v0_lb_ft3': float(self.cb_rhov_input.text()),
                    'rho_l0_lb_ft3': float(self.cb_rhol_input.text()),
                    'cp_l_btu_lb_r': float(self.cb_cp_input.text()),
                    'h_vl0_btu_lb': float(self.cb_hvl_input.text()),
                })
            elif regime == 'subcooled':
                inputs.update({
                    'ps_psia': float(self.sub_ps_input.text()),
                    'rho1_lb_ft3': float(self.sub_rho1_input.text()),
                    'rho9_lb_ft3': float(self.sub_rho9_input.text()),
                })
            elif regime == 'non_condensable':
                inputs.update({
                    't0_rankine': float(self.nc_t0_input.text()),
                    'x0': float(self.nc_x0_input.text()),
                    'rho_vg0_lb_ft3': float(self.nc_rhovg_input.text()),
                    'rho_v0_lb_ft3': float(self.nc_rhov_input.text()),
                    'rho_l0_lb_ft3': float(self.nc_rhol_input.text()),
                    'cp_l_btu_lb_r': float(self.nc_cp_input.text()),
                    'h_vl0_btu_lb': float(self.nc_hvl_input.text()),
                    'pv0_psia': float(self.nc_pv0_input.text()),
                    'pg0_psia': float(self.nc_pg0_input.text()),
                    'k': float(self.nc_k_input.text()),
                })

            self.last_inputs = inputs

            self.calc_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.res_area.setText("Calculating...")
            
            self._start_worker(TwoPhaseCalcWorker(inputs))
        except ValueError:
            QMessageBox.warning(self, "Input Error", "Please enter valid numerical values.")
        except Exception as e:
            QMessageBox.critical(self, "Calculation Error", f"Unexpected error: {str(e)}")
