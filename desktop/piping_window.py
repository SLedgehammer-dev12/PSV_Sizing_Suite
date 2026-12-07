"""API 520 Part II compressible Fanno pipe pressure drop dialog."""

from __future__ import annotations

from PyQt5.QtWidgets import (
    QDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from core.piping import calculate_compressible_pipe_drop, evaluate_inlet_rule
from desktop.theme import APP_STYLESHEET, attach_numeric_validator


class FannoPipingDialog(QDialog):
    """Interactive Fanno compressible pipe pressure drop & 3% inlet rule checker."""

    def __init__(self, parent=None, defaults=None):
        super().__init__(parent)
        self.setWindowTitle("Fanno Sikistirilabilir Boru Basinc Dusumu (API 520 Part II)")
        self.setMinimumSize(720, 500)
        self.setStyleSheet(APP_STYLESHEET)
        defaults = defaults or {}

        layout = QVBoxLayout(self)

        hint = QLabel(
            "API 520 Part II §4.2.1: Giris hatti kayiplari vana set basincinin %3'unu asmamalidir (Choked Ma=1 kontrolu dahil)."
        )
        hint.setObjectName("contextHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        inp_group = QGroupBox("Boru ve Akis Girdileri (USC / API 520 Part II)")
        grid = QGridLayout(inp_group)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        self.w_input = QLineEdit(str(defaults.get("w_lb_h", "10000")))
        attach_numeric_validator(self.w_input, 1e-3, 1e9, allow_zero=False)
        self.p_in_input = QLineEdit(str(defaults.get("p_in_psia", "200.0")))
        attach_numeric_validator(self.p_in_input, 0.01, 1e6, allow_zero=False)
        self.set_p_input = QLineEdit(str(defaults.get("set_pressure_psig", "185.0")))
        attach_numeric_validator(self.set_p_input, 0.01, 1e6, allow_zero=False)
        self.t_input = QLineEdit(str(defaults.get("t_rankine", "560.0")))
        attach_numeric_validator(self.t_input, 1.0, 5000.0, allow_zero=False)
        self.mw_input = QLineEdit(str(defaults.get("mw", "28.97")))
        attach_numeric_validator(self.mw_input, 1.0, 1000.0, allow_zero=False)
        self.k_input = QLineEdit(str(defaults.get("k", "1.4")))
        attach_numeric_validator(self.k_input, 1.001, 2.5, allow_zero=False)
        self.z_input = QLineEdit(str(defaults.get("z", "1.0")))
        attach_numeric_validator(self.z_input, 0.05, 3.0, allow_zero=False)
        self.visc_input = QLineEdit(str(defaults.get("viscosity_cp", "0.015")))
        attach_numeric_validator(self.visc_input, 1e-4, 1e4, allow_zero=False)
        self.id_input = QLineEdit(str(defaults.get("pipe_id_in", "4.0")))
        attach_numeric_validator(self.id_input, 0.1, 200.0, allow_zero=False)
        self.len_input = QLineEdit(str(defaults.get("pipe_length_ft", "25.0")))
        attach_numeric_validator(self.len_input, 0.0, 1e5, allow_zero=True)
        self.ent_k_input = QLineEdit(str(defaults.get("entrance_k", "0.5")))
        attach_numeric_validator(self.ent_k_input, 0.0, 100.0, allow_zero=True)

        grid.addWidget(QLabel("Kutle Debisi W (lb/h):"), 0, 0)
        grid.addWidget(self.w_input, 0, 1)
        grid.addWidget(QLabel("Giris Basinci P_in (psia):"), 1, 0)
        grid.addWidget(self.p_in_input, 1, 1)
        grid.addWidget(QLabel("Set Basinci Pset (psig):"), 2, 0)
        grid.addWidget(self.set_p_input, 2, 1)
        grid.addWidget(QLabel("Sicaklik T (Rankine):"), 3, 0)
        grid.addWidget(self.t_input, 3, 1)
        grid.addWidget(QLabel("Molekul Agirligi (MW):"), 4, 0)
        grid.addWidget(self.mw_input, 4, 1)
        grid.addWidget(QLabel("Ozgul Isi Orani (k):"), 5, 0)
        grid.addWidget(self.k_input, 5, 1)

        grid.addWidget(QLabel("Sikistirilabilirlik (Z):"), 0, 2)
        grid.addWidget(self.z_input, 0, 3)
        grid.addWidget(QLabel("Viskozite (cP):"), 1, 2)
        grid.addWidget(self.visc_input, 1, 3)
        grid.addWidget(QLabel("Boru Ic Capi (inch):"), 2, 2)
        grid.addWidget(self.id_input, 2, 3)
        grid.addWidget(QLabel("Boru Uzunlugu (ft):"), 3, 2)
        grid.addWidget(self.len_input, 3, 3)
        grid.addWidget(QLabel("Giris Kayip Katsayisi (K_ent):"), 4, 2)
        grid.addWidget(self.ent_k_input, 4, 3)
        layout.addWidget(inp_group)

        btn_row = QHBoxLayout()
        self.calc_btn = QPushButton("Fanno Basinc Dusumu Hesapla")
        self.calc_btn.setObjectName("primaryButton")
        self.calc_btn.clicked.connect(self.run_calculation)
        btn_row.addWidget(self.calc_btn)
        close_btn = QPushButton("Kapat")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        res_group = QGroupBox("Sonuclar")
        res_form = QFormLayout(res_group)
        self.res_dp = QLabel("-")
        self.res_pout = QLabel("-")
        self.res_mach = QLabel("-")
        self.res_choked = QLabel("-")
        self.res_rule = QLabel("-")
        self.res_rule.setWordWrap(True)

        res_form.addRow("Basinc Dusumu (deltaP):", self.res_dp)
        res_form.addRow("Cikis Basinci (P_out):", self.res_pout)
        res_form.addRow("Mach (Giris / Cikis):", self.res_mach)
        res_form.addRow("Sonik Bogulma (Choked):", self.res_choked)
        res_form.addRow("API 520 %3 Giris Kurali:", self.res_rule)
        layout.addWidget(res_group)

    def run_calculation(self):
        try:
            res = calculate_compressible_pipe_drop(
                w_lb_h=float(self.w_input.text()),
                p_in_psia=float(self.p_in_input.text()),
                t_rankine=float(self.t_input.text()),
                mw=float(self.mw_input.text()),
                k=float(self.k_input.text()),
                pipe_id_in=float(self.id_input.text()),
                pipe_length_ft=float(self.len_input.text()),
                z=float(self.z_input.text()),
                viscosity_cp=float(self.visc_input.text()),
                entrance_k=float(self.ent_k_input.text()),
            )
            set_psig = float(self.set_p_input.text())
            rule = evaluate_inlet_rule(res["delta_p_psi"], set_psig)

            self.res_dp.setText(f"{res['delta_p_psi']:.3f} psi")
            self.res_pout.setText(f"{res['p_out_psia']:.3f} psia")
            self.res_mach.setText(f"{res['mach_in']:.4f} / {res['mach_out']:.4f}")
            self.res_choked.setText("EVET (Ma=1.0)" if res["choked"] else "HAYIR (Altses)")
            passes = bool(rule.get("passes"))
            pct = float(rule.get("delta_p_pct", 0.0))
            limit_pct = float(rule.get("limit_pct", 3.0))
            rule_txt = (
                f"PASS (deltaP/Pset = {pct:.2f}% <= {limit_pct:.1f}%)"
                if passes
                else (rule.get("message") or f"FAIL (deltaP/Pset = {pct:.2f}% > {limit_pct:.1f}%)")
            )
            self.res_rule.setText(rule_txt)
            color = "#059669" if passes else "#DC2626"
            self.res_rule.setStyleSheet(f"font-weight: bold; color: {color};")
        except Exception as exc:
            QMessageBox.warning(self, "Hesaplama Hatasi", str(exc))
