from PyQt5.QtWidgets import (QHBoxLayout, QFormLayout,
                              QLineEdit, QComboBox, QPushButton, QLabel,
                              QMessageBox, QGroupBox, QGridLayout, QCheckBox)

from core.unit_converter import (barg_to_psia, m2_to_sqft,
                                 c_to_rankine, kcal_kg_to_btu_lb, kw_to_btu_h, kcal_h_to_btu_h)
from desktop.workers import FireWettedWorker, FireUnwettedWorker, ThermalWorker
from desktop.base_tab import BaseCalcTab
from desktop.theme import attach_numeric_validator

class FireWettedTab(BaseCalcTab):
    def __init__(self):
        super().__init__("Fire (Wetted)", calc_button_color="#1E3A5F")

    def _context_hint(self):
        return (
            "API 521 §4.4.13 Eq. 7-8 (Islak Yangin): Islanan yuzey alani A, buharlasma gizli isisi hfg ve "
            "cevre faktoru F'yi girin (yalitimsiz: 1.0, uygun yalitimli: 0.3)."
        )

    def init_inputs(self):
        input_group = QGroupBox("Girdiler (Islak Yangin Senaryosu - API 521)")
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        area_layout = QHBoxLayout()
        self.area_input = QLineEdit("12.836")
        attach_numeric_validator(self.area_input, 1e-4, 1e8, allow_zero=False, tip="Yangina maruz kalan islak yuzey alani")
        self.area_unit = QComboBox()
        self.area_unit.addItems(["sq.ft", "m2"])
        area_layout.addWidget(self.area_input)
        area_layout.addWidget(self.area_unit)

        hvap_layout = QHBoxLayout()
        self.hvap_input = QLineEdit("50")
        attach_numeric_validator(self.hvap_input, 0.1, 1e5, allow_zero=False, tip="Tahliye kosulundaki buharlasma gizli isisi")
        self.hvap_unit = QComboBox()
        self.hvap_unit.addItems(["kcal/kg", "Btu/lb"])
        hvap_layout.addWidget(self.hvap_input)
        hvap_layout.addWidget(self.hvap_unit)

        p1_layout = QHBoxLayout()
        self.p1_input = QLineEdit("16.94")
        attach_numeric_validator(self.p1_input, 0.01, 1e6, allow_zero=False, tip="Tahliye basinci P1 (Yanginda %21 asiri basinc)")
        self.p1_unit = QComboBox()
        self.p1_unit.addItems(["barg", "psia"])
        p1_layout.addWidget(self.p1_input)
        p1_layout.addWidget(self.p1_unit)

        self.t_input = QLineEdit("564.67")
        attach_numeric_validator(self.t_input, 1.0, 5000.0, allow_zero=False, tip="Gaz tahliye sicakligi (Rankine)")

        self.z_input = QLineEdit("0.92")
        attach_numeric_validator(self.z_input, 0.05, 3.0, allow_zero=False, tip="Sikistirilabilirlik faktoru Z")

        self.mw_input = QLineEdit("21")
        attach_numeric_validator(self.mw_input, 1.0, 1000.0, allow_zero=False, tip="Buhar molekul agirligi MW")

        self.k_input = QLineEdit("1.3")
        attach_numeric_validator(self.k_input, 1.001, 2.5, allow_zero=False, tip="Ozguel isi orani k = Cp/Cv")

        self.f_input = QLineEdit("1.0")
        attach_numeric_validator(self.f_input, 0.0, 2.0, allow_zero=True, tip="API 521 Cevre Faktoru F: 1.0 (ciplak), 0.3 (yalitimli), 0.03 (toprak alti)")

        p2_layout = QHBoxLayout()
        self.p2_input = QLineEdit("0.0")
        attach_numeric_validator(self.p2_input, 0.0, 1e6, allow_zero=True, tip="Toplam karsi basinc P2")
        self.p2_unit = QComboBox()
        self.p2_unit.addItems(["barg", "psia"])
        p2_layout.addWidget(self.p2_input)
        p2_layout.addWidget(self.p2_unit)

        self.valve_type_combo = QComboBox()
        self.valve_type_combo.addItems(["conventional", "balanced_bellows", "pilot"])

        self.drainage_check = QCheckBox("Yeterli drenaj ve itfaiye mudahalesi (API 521 4.4.13.2.4.2)")
        self.drainage_check.setChecked(False)
        self.drainage_check.setToolTip(
            "Isaretli degilse 34,500 katsayisi (drenaj/itfaiye kredisi yok); "
            "isaretlenirse 21,000 katsayisi kullanilir."
        )

        grid.addWidget(QLabel("Islak Alan (Wetted Area):"), 0, 0)
        grid.addLayout(area_layout, 0, 1)
        grid.addWidget(QLabel("Buharlasma Gizli Isisi (hfg):"), 0, 2)
        grid.addLayout(hvap_layout, 0, 3)

        grid.addWidget(QLabel("Tahliye Basinci (P1):"), 1, 0)
        grid.addLayout(p1_layout, 1, 1)
        grid.addWidget(QLabel("Karsi Basinc (P2):"), 1, 2)
        grid.addLayout(p2_layout, 1, 3)

        grid.addWidget(QLabel("Gaz Sicakligi (°R):"), 2, 0)
        grid.addWidget(self.t_input, 2, 1)
        grid.addWidget(QLabel("Sikistirilabilirlik (Z):"), 2, 2)
        grid.addWidget(self.z_input, 2, 3)

        grid.addWidget(QLabel("Molekul Agirligi (MW):"), 3, 0)
        grid.addWidget(self.mw_input, 3, 1)
        grid.addWidget(QLabel("Ozguel Isi Orani (k):"), 3, 2)
        grid.addWidget(self.k_input, 3, 3)

        grid.addWidget(QLabel("Cevre Faktoru (F):"), 4, 0)
        grid.addWidget(self.f_input, 4, 1)
        grid.addWidget(QLabel("Vana Tipi:"), 4, 2)
        grid.addWidget(self.valve_type_combo, 4, 3)

        grid.addWidget(self.drainage_check, 5, 0, 1, 4)

        input_group.setLayout(grid)
        self.main_layout.insertWidget(0, input_group)

    def _area_row(self):
        return 1

    def _add_result_widgets(self, layout):
        self.res_q = QLabel("-")
        self.res_w = QLabel("-")
        layout.addWidget(QLabel("Heat Absorption (Btu/h):"), 0, 0)
        layout.addWidget(self.res_q, 0, 1)
        layout.addWidget(QLabel("Relief Load (lb/h):"), 0, 2)
        layout.addWidget(self.res_w, 0, 3)

    def _update_extra_results(self, res):
        self.res_q.setText(f"{res['Heat_Absorption_Btu_h']:.2f}")
        self.res_w.setText(f"{res['Relief_Load_lb_h']:.2f}")

    def _get_export_results(self):
        base = super()._get_export_results()
        base.update({"Heat Absorption (Btu/h)": self.res_q.text(), "Relief Load (lb/h)": self.res_w.text()})
        return base

    def _get_graph_results(self):
        return {"res_area": self.res_area.text(), "res_orifice": self.res_orifice.text(), "req_area_sqin": self.last_res.get('Required_Area_sqin', 0), "sel_area_sqin": self.last_res.get('Selected_Orifice_Area_sqin', 0)}

    def run_calculation(self):
        try:
            area = float(self.area_input.text())
            hvap = float(self.hvap_input.text())
            p1 = float(self.p1_input.text())
            t = float(self.t_input.text())
            z = float(self.z_input.text())
            mw = float(self.mw_input.text())
            k = float(self.k_input.text())
            f = float(self.f_input.text())
            p2 = float(self.p2_input.text())

            if self.area_unit.currentText() == "m2":
                area = m2_to_sqft(area)
            if self.hvap_unit.currentText() == "kcal/kg":
                hvap = kcal_kg_to_btu_lb(hvap)
            if self.p1_unit.currentText() == "barg":
                p1 = barg_to_psia(p1)
            if self.p2_unit.currentText() == "barg":
                p2 = barg_to_psia(p2)

            inputs = {
                'a_wetted': area, 'h_vap': hvap, 'p1_psia': p1, 'p2_psia': p2,
                't_rankine': t, 'z': z, 'mw': mw, 'k': k, 'f_factor': f,
                'valve_type': self.valve_type_combo.currentText(),
                'adequate_drainage': self.drainage_check.isChecked(),
            }
            self.last_inputs = inputs

            self.calc_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.res_area.setText("Calculating...")

            self._start_worker(FireWettedWorker(inputs))
        except ValueError:
            QMessageBox.warning(self, "Input Error", "Please enter valid numerical values.")
        except Exception as e:
            QMessageBox.critical(self, "Calculation Error", f"Unexpected error: {str(e)}")



class FireUnwettedTab(BaseCalcTab):
    def __init__(self):
        super().__init__("Fire (Unwetted)", calc_button_color="#1E3A5F")

    def _context_hint(self):
        return (
            "API 521 §4.4.13.2.4 Eq. 9-11 (Kuru / Islanmayan Yangin): Sadece gaz fazli kaplar icin "
            "F' faktorunu C(k) ve duvar sicakligi Tw ile hesaplar (minimum F' >= 0.01 USC)."
        )

    def _area_row(self):
        return 1

    def init_inputs(self):
        input_group = QGroupBox("Girdiler (Kuru Yangin Senaryosu - API 521)")
        form_layout = QFormLayout()

        area_layout = QHBoxLayout()
        self.area_input = QLineEdit("44.177")
        attach_numeric_validator(self.area_input, 1e-4, 1e8, allow_zero=False, tip="Yangina maruz kalan toplam dis yuzey alani")
        self.area_unit = QComboBox()
        self.area_unit.addItems(["sq.ft", "m2"])
        area_layout.addWidget(self.area_input)
        area_layout.addWidget(self.area_unit)
        form_layout.addRow("Maruz Kalan Alan (A):", area_layout)

        p1_layout = QHBoxLayout()
        self.p1_input = QLineEdit("16.94")
        attach_numeric_validator(self.p1_input, 0.01, 1e6, allow_zero=False, tip="Tahliye basinci P1")
        self.p1_unit = QComboBox()
        self.p1_unit.addItems(["barg", "psia"])
        p1_layout.addWidget(self.p1_input)
        p1_layout.addWidget(self.p1_unit)
        form_layout.addRow("Tahliye Basinci (P1):", p1_layout)

        self.tgas_input = QLineEdit("564.67")
        attach_numeric_validator(self.tgas_input, 1.0, 5000.0, allow_zero=False, tip="Ic gaz sicakligi Tg (Rankine)")
        form_layout.addRow("Gaz Sicakligi Tg (°R):", self.tgas_input)

        self.twall_input = QLineEdit("1560")
        attach_numeric_validator(self.twall_input, 1.0, 5000.0, allow_zero=False, tip="Kap cidar sicakligi Tw (Karbon celik icin tipik 1100 F = 1560 R)")
        form_layout.addRow("Duvar Sicakligi Tw (°R):", self.twall_input)

        self.k_input = QLineEdit("1.2")
        attach_numeric_validator(self.k_input, 1.001, 2.5, allow_zero=False, tip="Ozguel isi orani k = Cp/Cv")
        form_layout.addRow("Ozguel Isi Orani (k):", self.k_input)

        input_group.setLayout(form_layout)
        self.main_layout.insertWidget(0, input_group)

    def _add_result_widgets(self, layout):
        self.res_fprime = QLabel("-")
        layout.addWidget(QLabel("F' Factor:"), 0, 0)
        layout.addWidget(self.res_fprime, 0, 1)

    def _update_extra_results(self, res):
        self.res_fprime.setText(f"{res['F_Prime']:.5f}")

    def _get_export_results(self):
        base = super()._get_export_results()
        base["F' Factor"] = self.res_fprime.text()
        return base

    def _get_graph_results(self):
        return {"res_area": self.res_area.text(), "res_orifice": self.res_orifice.text(), "req_area_sqin": self.last_res.get('Required_Area_sqin', 0), "sel_area_sqin": self.last_res.get('Selected_Orifice_Area_sqin', 0)}

    def run_calculation(self):
        try:
            area = float(self.area_input.text())
            p1 = float(self.p1_input.text())
            tgas = float(self.tgas_input.text())
            twall = float(self.twall_input.text())
            k = float(self.k_input.text())

            if self.area_unit.currentText() == "m2":
                area = m2_to_sqft(area)
            if self.p1_unit.currentText() == "barg":
                p1 = barg_to_psia(p1)

            inputs = {
                'a_exposed': area, 'p1_psia': p1,
                't_gas': tgas, 't_wall': twall, 'k': k
            }
            self.last_inputs = inputs

            self.calc_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.res_area.setText("Calculating...")

            self._start_worker(FireUnwettedWorker(inputs))
        except ValueError:
            QMessageBox.warning(self, "Input Error", "Please enter valid numerical values.")
        except Exception as e:
            QMessageBox.critical(self, "Calculation Error", f"Unexpected error: {str(e)}")



class ThermalExpansionTab(BaseCalcTab):
    def __init__(self):
        super().__init__("Thermal Expansion")

    def _context_hint(self):
        return (
            "API 521 §4.4.12 Eq. 3 (Hidrolik Termal Genlesme): Kilitli hatta isi girisi H ve genlesme "
            "katsayisi B ile gereken tahliye debisi Q ve sivi orifis alani hesaplanir."
        )

    def init_inputs(self):
        input_group = QGroupBox("Girdiler (Hidrolik Termal Genlesme - API 521)")
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        h_layout = QHBoxLayout()
        self.h_input = QLineEdit("2100")
        attach_numeric_validator(self.h_input, 1e-4, 1e10, allow_zero=False, tip="Sisteme giren toplam isi akisi H")
        self.h_unit = QComboBox()
        self.h_unit.addItems(["kW", "BTU/h", "kcal/h"])
        h_layout.addWidget(self.h_input)
        h_layout.addWidget(self.h_unit)

        self.b_input = QLineEdit("0.0005")
        attach_numeric_validator(self.b_input, 1e-6, 0.1, allow_zero=False, tip="Kubik termal genlesme katsayisi B (tipik hidrokarbon: 0.0004-0.0008 /F)")

        self.g_input = QLineEdit("0.85")
        attach_numeric_validator(self.g_input, 0.05, 20.0, allow_zero=False, tip="Sivinin ozgul agirligi G")

        self.c_input = QLineEdit("0.599")
        attach_numeric_validator(self.c_input, 0.01, 10.0, allow_zero=False, tip="Sivi ozgul isisi Cp (Btu/lb-F)")

        self.mu_input = QLineEdit("51.0")
        attach_numeric_validator(self.mu_input, 0.001, 1e7, allow_zero=False, tip="Viskozite (cP)")

        p1_layout = QHBoxLayout()
        self.p1_input = QLineEdit("16.94")
        attach_numeric_validator(self.p1_input, 0.01, 1e6, allow_zero=False, tip="Tahliye basinci P1")
        self.p1_unit = QComboBox()
        self.p1_unit.addItems(["barg", "psia"])
        p1_layout.addWidget(self.p1_input)
        p1_layout.addWidget(self.p1_unit)

        p2_layout = QHBoxLayout()
        self.p2_input = QLineEdit("0.5")
        attach_numeric_validator(self.p2_input, 0.0, 1e6, allow_zero=True, tip="Karsi basinc P2")
        self.p2_unit = QComboBox()
        self.p2_unit.addItems(["barg", "psia"])
        p2_layout.addWidget(self.p2_input)
        p2_layout.addWidget(self.p2_unit)

        self.valve_type_combo = QComboBox()
        self.valve_type_combo.addItems(["conventional", "balanced_bellows", "pilot"])

        grid.addWidget(QLabel("Toplam Isi Aktarimi (H):"), 0, 0)
        grid.addLayout(h_layout, 0, 1)
        grid.addWidget(QLabel("Genlesme Katsayisi (B) [1/°F]:"), 0, 2)
        grid.addWidget(self.b_input, 0, 3)

        grid.addWidget(QLabel("Ozgul Agirlik (G):"), 1, 0)
        grid.addWidget(self.g_input, 1, 1)
        grid.addWidget(QLabel("Ozgul Isi (Cp) [Btu/lb°F]:"), 1, 2)
        grid.addWidget(self.c_input, 1, 3)

        grid.addWidget(QLabel("Viskozite (cP):"), 2, 0)
        grid.addWidget(self.mu_input, 2, 1)
        grid.addWidget(QLabel("Tahliye Basinci (P1):"), 2, 2)
        grid.addLayout(p1_layout, 2, 3)

        grid.addWidget(QLabel("Karsi Basinc (P2):"), 3, 0)
        grid.addLayout(p2_layout, 3, 1)
        grid.addWidget(QLabel("Vana Tipi:"), 3, 2)
        grid.addWidget(self.valve_type_combo, 3, 3)

        input_group.setLayout(grid)
        self.main_layout.insertWidget(0, input_group)

    def _area_row(self):
        return 1

    def _add_result_widgets(self, layout):
        self.res_q = QLabel("-")
        layout.addWidget(QLabel("Relief Load (US GPM):"), 0, 0)
        layout.addWidget(self.res_q, 0, 1)

    def _update_extra_results(self, res):
        self.res_q.setText(f"{res['Relief_Load_gpm']:.3f}")

    def _get_export_results(self):
        base = super()._get_export_results()
        base["Relief Load (US GPM)"] = self.res_q.text()
        return base

    def run_calculation(self):
        try:
            h = float(self.h_input.text())
            b = float(self.b_input.text())
            g = float(self.g_input.text())
            c = float(self.c_input.text())
            mu = float(self.mu_input.text())
            p1 = float(self.p1_input.text())
            p2 = float(self.p2_input.text())

            if self.h_unit.currentText() == "kW":
                h = kw_to_btu_h(h)
            elif self.h_unit.currentText() == "kcal/h":
                h = kcal_h_to_btu_h(h)

            if self.p1_unit.currentText() == "barg":
                p1 = barg_to_psia(p1)
            if self.p2_unit.currentText() == "barg":
                p2 = barg_to_psia(p2)

            inputs = {
                'h_btu': h, 'b': b, 'g': g, 'c': c, 'mu_cp': mu,
                'p1_psia': p1, 'p2_psia': p2,
                'valve_type': self.valve_type_combo.currentText()
            }
            self.last_inputs = inputs

            self.calc_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.res_area.setText("Calculating...")

            self._start_worker(ThermalWorker(inputs))
        except ValueError:
            QMessageBox.warning(self, "Input Error", "Please enter valid numerical values.")
        except Exception as e:
            QMessageBox.critical(self, "Calculation Error", f"Unexpected error: {str(e)}")

