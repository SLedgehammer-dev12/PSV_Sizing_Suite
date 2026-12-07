"""End-to-End (E2E) workflow verification for Desktop (PyQt5), FastAPI, Streamlit, and React."""

import ast
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

try:
    import CoolProp  # noqa: F401
    COOLPROP_AVAILABLE = True
except ImportError:
    COOLPROP_AVAILABLE = False


def _pump_tab_worker(app, tab, timeout_ms=8000):
    worker = getattr(tab, "worker", None)
    if worker is not None:
        worker.wait(timeout_ms)
    for _ in range(10):
        app.processEvents()


class TestDesktopE2EWorkflows(unittest.TestCase):
    """Full offscreen PyQt5 end-to-end UX, validation, calculation, DB, and 3D workflows."""

    @classmethod
    def setUpClass(cls):
        from PyQt5.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_main_window_chrome_shortcuts_status_and_all_six_tabs_e2e(self):
        from desktop.app import PSVSizingApp
        from desktop.theme import TAB_STANDARD_REFS

        win = PSVSizingApp(role="admin")
        try:
            self.assertIn("#1E3A5F", win.styleSheet())
            self.assertIn(TAB_STANDARD_REFS[0], win.status_std_label.text())

            # Before first calculation, post-calc action buttons must be gated disabled
            tabs = [
                win.tab_liquid,
                win.tab_gas,
                win.tab_twophase,
                win.tab_fire_wetted,
                win.tab_fire_unwetted,
                win.tab_thermal,
            ]
            for idx, tab in enumerate(tabs):
                win.tabs.setCurrentIndex(idx)
                self.app.processEvents()
                self.assertIn(TAB_STANDARD_REFS[idx], win.status_std_label.text())
                self.assertFalse(tab.empty_cue.isHidden())
                self.assertFalse(tab.pdf_btn.isEnabled())
                self.assertFalse(tab.graph_btn.isEnabled())
                self.assertFalse(tab.view3d_btn.isEnabled())

                # Execute calculation through active tab (fail fast if any unexpected QMessageBox appears)
                def _fail_modal(*args, **kwargs):
                    raise AssertionError(f"Unexpected modal QMessageBox: {args}")

                with patch("PyQt5.QtWidgets.QMessageBox.warning", side_effect=_fail_modal), \
                     patch("PyQt5.QtWidgets.QMessageBox.critical", side_effect=_fail_modal):
                    tab.run_calculation()
                    _pump_tab_worker(self.app, tab)

                self.assertIsNotNone(tab.last_res)
                self.assertTrue(tab.empty_cue.isHidden())
                self.assertTrue(tab.pdf_btn.isEnabled())
                self.assertTrue(tab.graph_btn.isEnabled())
                self.assertTrue(tab.view3d_btn.isEnabled())
                self.assertNotEqual(tab.res_area.text(), "-")
                self.assertNotEqual(tab.res_area.text(), "Error")

            # Liquid loading bar and reset_defaults workflow
            liq = win.tab_liquid
            self.assertFalse(liq.loading_bar.isHidden())
            self.assertGreater(liq.loading_bar.value(), 0)

            # Fire Unwetted orifice loading gauge consistency
            fu = win.tab_fire_unwetted
            self.assertIsInstance(fu.last_res.get("Orifice_Loading_Pct"), float)
            self.assertGreater(fu.last_res["Orifice_Loading_Pct"], 0)
            self.assertFalse(fu.loading_bar.isHidden())

            liq.preset_combo.setCurrentText("Viskoz Ham Petrol (500 cP)")
            self.assertEqual(liq.mu_input.text(), "500.0")
            liq.reset_defaults()
            self.app.processEvents()
            self.assertIsNone(liq.last_res)
            self.assertFalse(liq.empty_cue.isHidden())
            self.assertFalse(liq.pdf_btn.isEnabled())
            self.assertTrue(liq.loading_bar.isHidden())
            self.assertEqual(liq.res_area.text(), "-")
        finally:
            win.close()
            self.app.processEvents()

    def test_inline_validators_live_gas_previews_and_vendor_filters(self):
        from desktop.tabs import LiquidReliefTab, GasReliefTab, TwoPhaseReliefTab

        liq = LiquidReliefTab()
        liq.flow_input.setText("-5")
        self.assertTrue(bool(liq.flow_input.property("invalid")))
        liq.flow_input.setText("60")
        self.assertFalse(bool(liq.flow_input.property("invalid")))

        gas = GasReliefTab()
        gas.set_p_input.setText("20.0")
        gas.mawp_input.setText("22.0")
        self.app.processEvents()
        self.assertIn("psia", gas.p1_display.text())
        self.assertIn("%", gas.bp_ratio_display.text())

        def _fail_modal(*args, **kwargs):
            raise AssertionError(f"Unexpected modal QMessageBox: {args}")

        # Vendor search & sourced-only filtering E2E
        with patch("PyQt5.QtWidgets.QMessageBox.warning", side_effect=_fail_modal), \
             patch("PyQt5.QtWidgets.QMessageBox.critical", side_effect=_fail_modal):
            gas.run_calculation()
            _pump_tab_worker(self.app, gas)
        total_valves = len(gas.vendor_table_widget.all_valves)
        self.assertGreater(total_valves, 0)
        gas.vendor_table_widget.search_input.setText("ZZZ_NON_EXISTENT_MODEL")
        self.app.processEvents()
        self.assertEqual(gas.vendor_table_widget.table.rowCount(), 0)
        self.assertFalse(gas.vendor_table_widget.empty_label.isHidden())
        gas.vendor_table_widget.search_input.clear()
        self.app.processEvents()
        self.assertEqual(gas.vendor_table_widget.table.rowCount(), total_valves)

        if COOLPROP_AVAILABLE:
            gas.preset_combo.setCurrentText("Yuksek Basinc Metan (Annex B)")
            self.app.processEvents()
            self.assertEqual(gas.method_combo.currentText(), "API 520 Annex B Direct Integration")
            with patch("PyQt5.QtWidgets.QMessageBox.warning", side_effect=_fail_modal), \
                 patch("PyQt5.QtWidgets.QMessageBox.critical", side_effect=_fail_modal):
                gas.run_calculation()
                _pump_tab_worker(self.app, gas)
            self.assertIn("Annex B", gas.last_res["Method"])

            tp = TwoPhaseReliefTab()
            tp.p0_input.setText("15.0")
            tp.p0_unit.setCurrentText("bara")
            tp.flash_fluid_combo.setCurrentText("Propane")
            tp._auto_flash_v0_v9()
            self.assertGreater(float(tp.v9_input.text()), float(tp.v0_input.text()))

    def test_auxiliary_dialogs_fanno_db_3d_selftest_and_login_e2e(self):
        from desktop.piping_window import FannoPipingDialog
        from desktop.db_window import ProjectDbDialog
        from desktop.viewer_3d import PSVViewer3DWindow
        from desktop.self_test_window import SelfTestWindow
        from desktop.app import LoginDialog
        from desktop import auth
        from core.storage import ProjectDatabase

        # Fanno dialog E2E
        fanno = FannoPipingDialog(None)
        fanno.run_calculation()
        self.assertIn("psi", fanno.res_dp.text())
        self.assertIn("PASS", fanno.res_rule.text().upper())
        fanno.close()

        # SQLite browser + export/import + load callback E2E
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "e2e.db")
            db = ProjectDatabase(db_path=db_path)
            pid = db.create_project("E2E Plant", engineer="Lead")
            tid = db.create_psv_tag(pid, "PSV-101", service_type="gas")
            db.save_sizing_case(
                tid, "gas", "conventional",
                {"__tab_name__": "2. Gas/Vapor Relief", "widgets": {"flow_input": "1234"}},
                {"Required_Area_sqin": 0.45, "Selected_Orifice_Letter": "G"},
            )
            loaded = []
            dlg = ProjectDbDialog(None, on_load_case=lambda c: loaded.append(c), db_path=db_path)
            dlg.table.selectRow(0)
            dlg._load_selected_case()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["revision"], 1)

            export_file = os.path.join(tmpdir, "e2e.psvproj.json")
            db.export_project_json(pid, export_file)
            new_pid = db.import_project_json(export_file)
            self.assertNotEqual(new_pid, pid)
            dlg.refresh_projects()
            self.assertEqual(dlg.proj_combo.count(), 2)
            dlg.close()

            # 3D STL/OBJ/PNG export E2E
            v3d = PSVViewer3DWindow(None, orifice_letter="J", valve_type="balanced_bellows")
            v3d.cutaway_check.setChecked(True)
            self.assertTrue(os.path.exists(v3d.save_stl(os.path.join(tmpdir, "j.stl"))))
            self.assertTrue(os.path.exists(v3d.save_obj(os.path.join(tmpdir, "j.obj"))))
            self.assertTrue(os.path.exists(v3d.save_png(os.path.join(tmpdir, "j.png"))))
            v3d.close()

            # Auth + LoginDialog UI E2E
            old_auth = auth.AUTH_FILE
            auth.AUTH_FILE = os.path.join(tmpdir, "auth.json")
            try:
                auth.init_auth()
                login = LoginDialog()
                login.pw_input.setText("wrong-pass")
                with patch("desktop.app.QMessageBox.warning"):
                    login.attempt_login()
                self.assertFalse(login.status_label.isHidden())
                login.show_pw_check.setChecked(True)
                self.assertEqual(login.pw_input.echoMode(), login.pw_input.Normal)
                login.close()
            finally:
                auth.AUTH_FILE = old_auth

        # Self-Test IQ/OQ dialog E2E
        st = SelfTestWindow(None)
        self.assertTrue(st.report_data["all_passed"])
        self.assertEqual(st.report_data["total"], 14)
        st.close()


class TestApiE2ELifecycle(unittest.TestCase):
    """Full FastAPI end-to-end engineering & persistence lifecycle."""

    def test_full_api_engineering_workflow(self):
        from fastapi.testclient import TestClient
        import api.main as api_main

        client = TestClient(api_main.app)
        with tempfile.TemporaryDirectory() as tmpdir:
            old_db = os.environ.get("PSV_DB_FILE")
            old_key = os.environ.get("PSV_API_KEY")
            os.environ["PSV_DB_FILE"] = os.path.join(tmpdir, "api_e2e.db")
            os.environ["PSV_API_KEY"] = "e2e-token-123"
            try:
                # 1. Auth gate check
                self.assertEqual(client.get("/api/v1/orifices").status_code, 401)
                hdr = {"X-API-Key": "e2e-token-123"}

                # 2. Sizing calculations
                liq_resp = client.post("/api/v1/liquid-relief", json={
                    "q_gpm": 100.0, "p1_psia": 150.0, "p2_psia": 15.0, "g": 1.0, "mu_cp": 1.0,
                }, headers=hdr)
                self.assertEqual(liq_resp.status_code, 200)
                liq_data = liq_resp.json()

                gas_resp = client.post("/api/v1/gas-relief", json={
                    "w_lb_h": 50000.0, "p1_psia": 114.7, "p2_psia": 14.7,
                    "t_rankine": 560.0, "z": 0.95, "mw": 28.97, "k": 1.4,
                }, headers=hdr)
                self.assertEqual(gas_resp.status_code, 200)
                gas_data = gas_resp.json()

                pipe_resp = client.post("/api/v1/piping/compressible", json={
                    "w_lb_h": 10000.0, "p_in_psia": 200.0, "t_rankine": 560.0,
                    "mw": 28.97, "k": 1.4, "pipe_id_in": 4.0, "pipe_length_ft": 25.0,
                    "set_pressure_psig": 185.0,
                }, headers=hdr)
                self.assertEqual(pipe_resp.status_code, 200)
                self.assertTrue(pipe_resp.json()["inlet_rule"]["passes"])

                # 3. Vendor service=liquid & 3D STL/OBJ with API key
                valves_resp = client.get(
                    f"/api/v1/valves/{liq_data['Selected_Orifice_Letter']}?service=liquid",
                    headers=hdr,
                )
                self.assertEqual(valves_resp.status_code, 200)
                stl_resp = client.get(
                    f"/api/v1/geometry/3d/{gas_data['Selected_Orifice_Letter']}?format=stl",
                    headers=hdr,
                )
                self.assertEqual(stl_resp.status_code, 200)
                self.assertGreater(len(stl_resp.content), 84)

                # 4. Project -> Tag -> Versioned Case -> Self-Test -> Cleanup
                proj = client.post("/api/v1/projects", json={"name": "E2E Refinery"}, headers=hdr).json()
                tag = client.post(
                    f"/api/v1/projects/{proj['id']}/tags",
                    json={"tag_number": "PSV-202", "service_type": "gas"},
                    headers=hdr,
                ).json()
                c1 = client.post(
                    f"/api/v1/tags/{tag['id']}/cases",
                    json={"service": "gas", "valve_type": "conventional", "inputs": {"w": 50000}, "results": gas_data},
                    headers=hdr,
                )
                self.assertEqual(c1.status_code, 200)
                cases = client.get(f"/api/v1/tags/{tag['id']}/cases", headers=hdr).json()["cases"]
                self.assertEqual(len(cases), 1)
                self.assertEqual(cases[0]["revision"], 1)

                st = client.get("/api/v1/self-test", headers=hdr)
                self.assertEqual(st.status_code, 200)
                self.assertTrue(st.json()["all_passed"])

                self.assertEqual(client.delete(f"/api/v1/projects/{proj['id']}", headers=hdr).status_code, 200)

                # 5. Pilot liquid Kc, thermal-expansion pilot Kd, whitespace 400 & Inf guard
                p_kc1 = client.post("/api/v1/liquid-relief", json={
                    "q_gpm": 100.0, "p1_psia": 150.0, "p2_psia": 15.0, "g": 1.0, "mu_cp": 1.0,
                    "valve_type": "pilot", "kc": 1.0,
                }, headers=hdr)
                p_kc09 = client.post("/api/v1/liquid-relief", json={
                    "q_gpm": 100.0, "p1_psia": 150.0, "p2_psia": 15.0, "g": 1.0, "mu_cp": 1.0,
                    "valve_type": "pilot", "kc": 0.9,
                }, headers=hdr)
                self.assertEqual(p_kc1.status_code, 200)
                self.assertEqual(p_kc09.status_code, 200)
                self.assertAlmostEqual(
                    p_kc09.json()["Required_Area_sqin"] / p_kc1.json()["Required_Area_sqin"],
                    1.0 / 0.9,
                    places=3,
                )

                therm_pilot = client.post("/api/v1/thermal-expansion", json={
                    "b_expansion_coeff": 0.0005, "h_heat_transfer_btu_h": 500000.0,
                    "g_specific_gravity": 0.85, "c_specific_heat": 0.5,
                    "mu_cp": 1.0, "p1_psia": 150.0, "p2_psia": 15.0,
                    "valve_type": "pilot",
                }, headers=hdr)
                self.assertEqual(therm_pilot.status_code, 200)
                self.assertAlmostEqual(therm_pilot.json()["Kd"], 0.80, places=3)
                self.assertIn("Required_Area_Final_sqin", therm_pilot.json())

                blank_proj = client.post("/api/v1/projects", json={"name": "   "}, headers=hdr)
                self.assertEqual(blank_proj.status_code, 400)
                with self.assertRaises(ValueError):
                    api_main._get_db().add_custom_valve("Mfg", "M1", "G", "Conv", float("inf"))
            finally:
                if old_db is None:
                    os.environ.pop("PSV_DB_FILE", None)
                else:
                    os.environ["PSV_DB_FILE"] = old_db
                if old_key is None:
                    os.environ.pop("PSV_API_KEY", None)
                else:
                    os.environ["PSV_API_KEY"] = old_key


class TestWebUiDesignAndContractE2E(unittest.TestCase):
    """Verify Streamlit & React anti-AI-slop, design system, and XSS contracts."""

    def test_streamlit_no_emojis_liquid_service_and_xss_safe(self):
        web_src = pathlib.Path(ROOT_DIR, "web_app.py").read_text(encoding="utf-8")
        ast.parse(web_src)
        self.assertNotIn("⚠️", web_src)
        self.assertIn("#1E3A5F", web_src)
        self.assertIn('service="liquid"', web_src)
        self.assertIn("7. Otomatik Dogrulama (Self-Test)", web_src)
        self.assertIn("export_stl_bytes", web_src)
        self.assertIn("run_benchmark_suite", web_src)

        from web_app import render_vendor_table
        with patch("streamlit.markdown") as mock_md, patch("streamlit.warning"):
            render_vendor_table([{
                "manufacturer": '<script>alert(1)</script>',
                "series": "S1",
                "model_code": "M1",
                "design_type": "Conventional",
                "inlet_outlet_size_in": "1x2",
                "actual_area_mm2": 71.0,
                "verification_status": "sourced",
                "website": "javascript:alert(1)",
            }])
            rendered = mock_md.call_args[0][0]
            self.assertNotIn("<script>", rendered)
            self.assertNotIn("javascript:", rendered)

    def test_react_swiss_industrial_design_system_and_empty_states(self):
        app_js = pathlib.Path(ROOT_DIR, "frontend/src/App.js").read_text(encoding="utf-8")
        app_css = pathlib.Path(ROOT_DIR, "frontend/src/App.css").read_text(encoding="utf-8")
        self.assertIn("ConfigProvider", app_js)
        self.assertIn("#1E3A5F", app_js)
        self.assertIn("#1E3A5F", app_css)
        self.assertIn("prefers-reduced-motion", app_css)
        self.assertNotIn("#8e44ad", app_css)

        for comp_name in (
            "LiquidReliefForm.js",
            "GasReliefForm.js",
            "TwoPhaseForm.js",
            "FireWettedForm.js",
            "FireUnwettedForm.js",
            "ThermalExpansionForm.js",
        ):
            src = pathlib.Path(ROOT_DIR, "frontend/src/components", comp_name).read_text(encoding="utf-8")
            self.assertIn("psv-empty-state", src, f"Missing guided empty state in {comp_name}")
            self.assertIn("downloadGeometry3D", src, f"Missing authenticated 3D download in {comp_name}")
            self.assertNotIn("⚠️", src)

        piping_src = pathlib.Path(ROOT_DIR, "frontend/src/components/PipingCheckForm.js").read_text(encoding="utf-8")
        self.assertIn("psv-empty-state", piping_src)
        self.assertIn("calculateCompressiblePipe", piping_src)
        self.assertIn("FireUnwettedForm", app_js)
        self.assertIn("PipingCheckForm", app_js)
        panel_src = pathlib.Path(ROOT_DIR, "frontend/src/components/SelfTestAndApiPanel.js").read_text(encoding="utf-8")
        self.assertIn("14-case", panel_src)
        self.assertIn("/api/v1/piping/compressible", panel_src)

    def test_report_chart_and_clipboard_copy_e2e(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.report_generator import build_report_html
        from desktop.graph_window import PlotWindow
        from desktop.tabs import LiquidReliefTab

        app = QApplication.instance() or QApplication([])
        html_doc = build_report_html(
            "Liquid Relief",
            {"Fluid": "<script>xss()</script>"},
            {"Required Area": "0.50 sq.in"},
            unit_system="SI",
        )
        self.assertIn("#1E3A5F", html_doc)
        self.assertIn("Kv = (1 + 170/Re)^-0.5", html_doc)
        self.assertNotIn("<script>", html_doc)

        tab = LiquidReliefTab()
        self.assertFalse(tab.copy_btn.isEnabled())
        with patch("PyQt5.QtWidgets.QMessageBox.warning"), patch("PyQt5.QtWidgets.QMessageBox.critical"):
            tab.run_calculation()
            _pump_tab_worker(app, tab)
        self.assertTrue(tab.copy_btn.isEnabled())
        summary = tab.copy_summary()
        self.assertIn("PSV Sizing Summary", summary)
        self.assertEqual(app.clipboard().text(), summary)

        pw = PlotWindow(None, "Liquid Relief", tab.last_inputs, tab._get_graph_results())
        _pump_tab_worker(app, pw)
        self.assertGreater(len(pw._last_p_vals), 0)
        self.assertTrue(pw.btn_save_img.isEnabled())
        pw.close()

    def test_unit_converter_comp_sum_ascii_strings_and_react_parities(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.unit_converter_window import UnitConverterDialog
        from desktop.tabs import GasReliefTab

        app = QApplication.instance() or QApplication([])
        uc = UnitConverterDialog(None)
        uc.cat_combo.setCurrentText("Sicaklik (Temperature)")
        uc.from_combo.setCurrentText("degC")
        uc.to_combo.setCurrentText("degF")
        uc.value_input.setText("0")
        self.assertIn("32", uc.result_label.text())
        uc.cat_combo.setCurrentText("Alan (Area)")
        uc.from_combo.setCurrentText("mm2")
        uc.to_combo.setCurrentText("sqin")
        uc.value_input.setText("645.16")
        self.assertIn("1 sqin", uc.result_label.text())
        uc._swap_units()
        self.assertEqual(uc.from_combo.currentText(), "sqin")
        self.assertEqual(uc._copy_result(), uc.result_label.text())
        uc.close()

        gas = GasReliefTab()
        self.assertTrue(gas.comp_sum_label.isHidden())
        gas.add_fluid_row()
        gas.comp_table.cellWidget(0, 1).setText("60")
        app.processEvents()
        self.assertFalse(gas.comp_sum_label.isHidden())
        self.assertIn("60.00%", gas.comp_sum_label.text())
        self.assertIn("100% olmali", gas.comp_sum_label.text())
        gas.comp_table.cellWidget(0, 1).setText("100")
        app.processEvents()
        self.assertIn("Uygun", gas.comp_sum_label.text())

        # ASCII-only Turkish check on desktop/app.py & unit_converter_window.py
        for rel in ("desktop/app.py", "desktop/unit_converter_window.py", "desktop/vendor_window.py"):
            src = pathlib.Path(ROOT_DIR, rel).read_text(encoding="utf-8")
            bad = [ch for ch in "ışçğüöİŞÇĞÜÖ" if ch in src]
            self.assertEqual(bad, [], f"Non-ASCII Turkish characters {bad} found in {rel}")

        # React UnitConverterPanel & GasReliefForm Annex B contracts
        uc_js = pathlib.Path(ROOT_DIR, "frontend/src/components/UnitConverterPanel.js").read_text(encoding="utf-8")
        gas_js = pathlib.Path(ROOT_DIR, "frontend/src/components/GasReliefForm.js").read_text(encoding="utf-8")
        app_js = pathlib.Path(ROOT_DIR, "frontend/src/App.js").read_text(encoding="utf-8")
        self.assertIn("convertUnits", uc_js)
        self.assertIn("psv-empty-state", uc_js)
        self.assertIn("calculateDirectIntegration", gas_js)
        self.assertIn("UnitConverterPanel", app_js)

    def test_desktop_all_ascii_and_plot_window_overlays_e2e(self):
        from PyQt5.QtWidgets import QApplication
        from desktop.tabs import GasReliefTab
        from desktop.graph_window import PlotWindow

        # Every desktop/*.py file must remain free of non-ASCII Turkish characters
        for py_path in sorted(pathlib.Path(ROOT_DIR, "desktop").glob("*.py")):
            src = py_path.read_text(encoding="utf-8")
            bad = [ch for ch in "ışçğüöİŞÇĞÜÖ" if ch in src]
            self.assertEqual(bad, [], f"Non-ASCII Turkish characters {bad} found in {py_path.name}")

        app = QApplication.instance() or QApplication([])
        gas = GasReliefTab()
        gas.run_calculation()
        _pump_tab_worker(app, gas)
        self.assertIsNotNone(gas.last_res)

        # Verify PlotWindow supports raw worker result keys and draws curve + reference overlays
        pw = PlotWindow(None, "Gas/Vapor Relief", gas.last_inputs, gas.last_res)
        _pump_tab_worker(app, pw)
        self.assertTrue(pw.btn_save_img.isEnabled())
        self.assertTrue(pw.btn_save_csv.isEnabled())
        self.assertEqual(len(pw.figure.axes), 1)
        self.assertGreaterEqual(len(pw.figure.axes[0].lines), 2)
        pw.close()
        gas.close()

        # Verify every unit pair exposed by UNIT_CATEGORIES converts without error
        import math
        from core.units import convert
        from desktop.unit_converter_window import UNIT_CATEGORIES
        for cat, units_list in UNIT_CATEGORIES.items():
            for u1 in units_list:
                for u2 in units_list:
                    val = convert(10.0, u1, u2)
                    self.assertTrue(math.isfinite(val), f"Conversion {cat}: {u1}->{u2} gave {val}")

        # Verify GasReliefTab CoolProp mixture backfills last_inputs for PlotWindow
        if COOLPROP_AVAILABLE:
            gas_mix = GasReliefTab()
            gas_mix.add_fluid_row()
            gas_mix.comp_table.cellWidget(0, 0).setCurrentText("Methane")
            gas_mix.comp_table.cellWidget(0, 1).setText("100")
            gas_mix.run_calculation()
            _pump_tab_worker(app, gas_mix)
            self.assertIsNotNone(gas_mix.last_res)
            self.assertGreater(gas_mix.last_inputs.get("w_lb_h") or 0.0, 0.0)
            self.assertGreater(gas_mix.last_inputs.get("z") or 0.0, 0.0)
            self.assertGreater(gas_mix.last_inputs.get("mw") or 0.0, 0.0)
            self.assertGreater(gas_mix.last_inputs.get("k") or 0.0, 1.0)
            pw_mix = PlotWindow(None, "Gas/Vapor Relief", gas_mix.last_inputs, gas_mix.last_res)
            _pump_tab_worker(app, pw_mix)
            self.assertTrue(pw_mix.btn_save_img.isEnabled())
            pw_mix.close()
            gas_mix.close()

    def test_paket1_rated_flow_api526_bellows_and_epc_datasheet_e2e(self):
        from PyQt5.QtWidgets import QApplication
        from core.valve_selection import (
            get_api_526_designation,
            calculate_rated_capacity,
            check_bellows_low_set_pressure,
        )
        from core.engine import ReliefCase, size_relief_case
        from desktop.report_generator import build_report_html
        from desktop.tabs import LiquidReliefTab

        self.assertEqual(get_api_526_designation("P"), "4 P 6")
        rc = calculate_rated_capacity(4.936, 6.38, 53500.0, num_valves=1)
        self.assertAlmostEqual(rc["rated_flow_per_valve"], (6.38 / 4.936) * 53500.0, places=2)
        self.assertFalse(rc["undersized"])
        self.assertIsNotNone(check_bellows_low_set_pressure("balanced_bellows", 40.0))
        self.assertIsNone(check_bellows_low_set_pressure("balanced_bellows", 75.0))

        # Engine surfaces balanced_bellows <= 50 psig warning
        eng_res = size_relief_case(ReliefCase(
            service="gas", w_lb_h=10000.0, p1_psia=55.0, p2_psia=20.0,
            t_rankine=560.0, mw=28.97, k=1.4, valve_type="balanced_bellows",
            set_pressure_psig=40.0,
        ))
        self.assertTrue(any("50 psig" in w for w in eng_res["Result_Meta"]["Warnings"]))

        # Desktop BaseCalcTab displays API 526 designation, Rated Flow & Non-Std override
        app = QApplication.instance() or QApplication([])
        tab = LiquidReliefTab()
        tab.run_calculation()
        _pump_tab_worker(app, tab)
        self.assertIn("API 526:", tab.res_orifice.text())
        self.assertNotEqual(tab.res_rated_flow.text(), "-")
        self.assertIn("US GPM", tab.res_rated_flow.text())

        tab.nonstd_area_input.setText("50.0")
        app.processEvents()
        self.assertFalse(tab.warning_banner.isHidden())
        self.assertIn("Non-Std", tab.warning_banner.text())
        tab.close()

        # EPC Datasheet Document Control & Sign-Off escaping
        epc_html = build_report_html(
            "Gas Relief",
            {"Fluid": "Methane"},
            {"Required Area": "4.936 sq.in"},
            unit_system="USC",
            epc_meta={"document_no": "PR-100", "client": "<script>x</script>", "prepared_by": "Eng"},
        )
        self.assertIn("Document No.", epc_html)
        self.assertIn("Revision &amp; Approval Sign-Off", epc_html)
        self.assertIn("PR-100", epc_html)
        self.assertNotIn("<script>x</script>", epc_html)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", epc_html)

    def test_paket2_annex_c_regimes_core_api_and_desktop_e2e(self):
        from PyQt5.QtWidgets import QApplication
        from fastapi.testclient import TestClient
        import api.main as api_main
        from core.two_phase import (
            calculate_two_phase_non_flashing_area,
            calculate_two_phase_close_boiling_area,
            calculate_two_phase_non_condensable_area,
        )
        from desktop.tabs import TwoPhaseReliefTab

        # 1. Core solvers: Non-flashing (critical & subcritical)
        nf_crit = calculate_two_phase_non_flashing_area(
            w_lb_h=50000.0, p0_psia=200.0, p_back_psia=20.0,
            x0=0.2, rho_g0_lb_ft3=1.5, rho_l0_lb_ft3=50.0, k=1.4,
        )
        self.assertEqual(nf_crit["Flow_Type"], "CRITICAL")
        self.assertAlmostEqual(nf_crit["Omega"], nf_crit["Void_Fraction_a0"] / 1.4, places=6)

        nf_sub = calculate_two_phase_non_flashing_area(
            w_lb_h=50000.0, p0_psia=200.0, p_back_psia=180.0,
            x0=0.2, rho_g0_lb_ft3=1.5, rho_l0_lb_ft3=50.0, k=1.4,
        )
        self.assertEqual(nf_sub["Flow_Type"], "SUBCRITICAL")
        self.assertGreater(nf_sub["Required_Area_sqin"], nf_crit["Required_Area_sqin"])

        # 2. Core solvers: Close-boiling analytical omega (saturated x0=0 & two-phase x0=0.1)
        cb0 = calculate_two_phase_close_boiling_area(
            w_lb_h=50000.0, p0_psia=200.0, p_back_psia=20.0, t0_rankine=600.0,
            x0=0.0, rho_v0_lb_ft3=1.8, rho_l0_lb_ft3=45.0, cp_l_btu_lb_r=0.65, h_vl0_btu_lb=140.0,
        )
        cb1 = calculate_two_phase_close_boiling_area(
            w_lb_h=50000.0, p0_psia=200.0, p_back_psia=20.0, t0_rankine=600.0,
            x0=0.1, rho_v0_lb_ft3=1.8, rho_l0_lb_ft3=45.0, cp_l_btu_lb_r=0.65, h_vl0_btu_lb=140.0,
        )
        self.assertGreater(cb0["Omega"], 0.0)
        self.assertGreater(cb1["Required_Area_sqin"], 0.0)

        # 3. Core solvers: Flashing + Non-condensable gas (critical & subcritical bisection)
        nc_crit = calculate_two_phase_non_condensable_area(
            w_lb_h=50000.0, p0_psia=200.0, p_back_psia=20.0, t0_rankine=600.0,
            x0=0.05, rho_vg0_lb_ft3=1.2, rho_v0_lb_ft3=1.0, rho_l0_lb_ft3=52.0,
            cp_l_btu_lb_r=0.65, h_vl0_btu_lb=150.0, pv0_psia=120.0, pg0_psia=40.0, k=1.4,
        )
        self.assertEqual(nc_crit["Flow_Type"], "CRITICAL")
        nc_sub = calculate_two_phase_non_condensable_area(
            w_lb_h=50000.0, p0_psia=200.0, p_back_psia=185.0, t0_rankine=600.0,
            x0=0.05, rho_vg0_lb_ft3=1.2, rho_v0_lb_ft3=1.0, rho_l0_lb_ft3=52.0,
            cp_l_btu_lb_r=0.65, h_vl0_btu_lb=150.0, pv0_psia=120.0, pg0_psia=40.0, k=1.4,
        )
        self.assertEqual(nc_sub["Flow_Type"], "SUBCRITICAL")
        g_min = min(nc_sub["Mass_Flux_Gas_Gg"], nc_sub["Mass_Flux_Vapor_Gv"])
        g_max = max(nc_sub["Mass_Flux_Gas_Gg"], nc_sub["Mass_Flux_Vapor_Gv"])
        self.assertTrue(g_min <= nc_sub["Mass_Flux_G_lb_s_ft2"] <= g_max)

        # 4. FastAPI endpoints
        client = TestClient(api_main.app)
        old_key = os.environ.get("PSV_API_KEY")
        os.environ["PSV_API_KEY"] = "e2e-paket2"
        hdr = {"X-API-Key": "e2e-paket2"}
        try:
            r1 = client.post("/api/v1/two-phase-non-flashing", json={
                "w_lb_h": 50000.0, "p0_psia": 200.0, "p_back_psia": 20.0,
                "x0": 0.2, "rho_g0_lb_ft3": 1.5, "rho_l0_lb_ft3": 50.0, "k": 1.4,
            }, headers=hdr)
            r2 = client.post("/api/v1/two-phase-close-boiling", json={
                "w_lb_h": 50000.0, "p0_psia": 200.0, "p_back_psia": 20.0, "t0_rankine": 600.0,
                "x0": 0.05, "rho_v0_lb_ft3": 1.8, "rho_l0_lb_ft3": 45.0,
                "cp_l_btu_lb_r": 0.65, "h_vl0_btu_lb": 140.0,
            }, headers=hdr)
            r3 = client.post("/api/v1/two-phase-non-condensable", json={
                "w_lb_h": 50000.0, "p0_psia": 200.0, "p_back_psia": 20.0, "t0_rankine": 600.0,
                "x0": 0.05, "rho_vg0_lb_ft3": 1.2, "rho_v0_lb_ft3": 1.0, "rho_l0_lb_ft3": 52.0,
                "cp_l_btu_lb_r": 0.65, "h_vl0_btu_lb": 150.0, "pv0_psia": 120.0, "pg0_psia": 40.0,
            }, headers=hdr)
            for resp in (r1, r2, r3):
                self.assertEqual(resp.status_code, 200)
                self.assertIn("Selected_Orifice_Letter", resp.json())
        finally:
            if old_key is None:
                os.environ.pop("PSV_API_KEY", None)
            else:
                os.environ["PSV_API_KEY"] = old_key

        # 5. Desktop TwoPhaseReliefTab all 5 regimes offscreen E2E
        app = QApplication.instance() or QApplication([])
        tp = TwoPhaseReliefTab()
        for idx in range(5):
            tp.regime_combo.setCurrentIndex(idx)
            app.processEvents()
            tp.run_calculation()
            _pump_tab_worker(app, tp)
            self.assertIsNotNone(tp.last_res, f"Regime index {idx} returned None")
            self.assertGreater(tp.last_res["Required_Area_sqin"], 0)
            self.assertNotEqual(tp.res_rated_flow.text(), "-")
        tp.close()


class TestUpdateManagementE2E(unittest.TestCase):
    """End-to-end verification of Ed25519 signing CLI, workers, source guard, and safe extraction."""

    def test_update_cli_worker_signature_extraction_and_source_guard_e2e(self):
        import shutil
        import subprocess
        import zipfile
        from PyQt5.QtWidgets import QApplication, QMessageBox
        from core import updater
        from desktop.app import PSVSizingApp
        from desktop.workers import UpdateCheckWorker, UpdateDownloadWorker

        app = QApplication.instance() or QApplication([])
        cli_path = os.path.join(ROOT_DIR, "scripts", "update_signing.py")

        with tempfile.TemporaryDirectory(prefix="psv_upd_e2e_") as tmp_root:
            tmp_dir = pathlib.Path(tmp_root)
            key_path = tmp_dir / "signing.pem"
            pkg_path = tmp_dir / "PSV_Sizing_Suite_Desktop_v2.6.0_Windows.zip"
            with zipfile.ZipFile(pkg_path, "w") as zf:
                zf.writestr("PSV_Sizing_Suite_v2.6.0/version.txt", "v2.6.0\n")

            # 1. Signing CLI subprocess E2E: generate -> sign -> verify -> fingerprint
            gen = subprocess.run(
                [sys.executable, cli_path, "generate", "--out", str(key_path)],
                capture_output=True, text=True, check=True, shell=False,
            )
            pub_b64 = gen.stdout.strip().splitlines()[-1].strip()
            self.assertTrue(key_path.is_file())

            subprocess.run(
                [sys.executable, cli_path, "sign", str(pkg_path), "--key", str(key_path), "--sha256"],
                capture_output=True, text=True, check=True, shell=False,
            )
            sig_path = pkg_path.with_name(f"{pkg_path.name}.sig")
            sha_path = pkg_path.with_name(f"{pkg_path.name}.sha256.txt")
            self.assertTrue(sig_path.is_file())
            self.assertTrue(sha_path.is_file())

            subprocess.run(
                [sys.executable, cli_path, "verify", str(pkg_path), "--pubkey", pub_b64],
                capture_output=True, text=True, check=True, shell=False,
            )
            fp = subprocess.run(
                [sys.executable, cli_path, "fingerprint", "--pubkey", pub_b64],
                capture_output=True, text=True, check=True, shell=False,
            )
            self.assertIn(pub_b64, fp.stdout)

            # 2. Desktop UpdateDownloadWorker E2E with Ed25519 + .sha256.txt sidecar
            sha_bytes = sha_path.read_bytes()
            sig_bytes = sig_path.read_bytes()
            asset_url = (
                "https://github.com/SLedgehammer-dev12/PSV_Sizing_Suite/"
                "releases/download/v2.6.0/PSV_Sizing_Suite_Desktop_v2.6.0_Windows.zip"
            )

            def _mock_download_bytes(url, headers=None, timeout=20):
                if url.endswith(".sha256.txt"):
                    return sha_bytes
                if url.endswith(".sig"):
                    return sig_bytes
                return None

            def _mock_download_asset(url, dest_path, timeout=60, progress_cb=None, cancel_cb=None):
                shutil.copy2(pkg_path, dest_path)
                if progress_cb:
                    sz = pkg_path.stat().st_size
                    progress_cb(sz, sz, pathlib.Path(dest_path).name)
                return sha_bytes.decode("utf-8").split()[0]

            dl_dir = tmp_dir / "dl_ok"
            old_pub = os.environ.get(updater.SIGNATURE_ENV_PUBKEY)
            old_allow = os.environ.get(updater.SIGNATURE_ENV_ALLOW_UNSIGNED)
            old_req = os.environ.get(updater.SIGNATURE_ENV_REQUIRED)
            os.environ[updater.SIGNATURE_ENV_PUBKEY] = pub_b64
            os.environ.pop(updater.SIGNATURE_ENV_ALLOW_UNSIGNED, None)
            os.environ.pop(updater.SIGNATURE_ENV_REQUIRED, None)
            try:
                worker_ok = UpdateDownloadWorker(asset_url, expected_sha256=None, dest_dir=str(dl_dir))
                finished_paths, error_msgs = [], []
                worker_ok.finished.connect(finished_paths.append)
                worker_ok.error.connect(error_msgs.append)
                with patch("core.updater.download_bytes", side_effect=_mock_download_bytes), \
                     patch("desktop.workers.download_asset_to_file", side_effect=_mock_download_asset):
                    worker_ok.run()

                self.assertEqual(error_msgs, [])
                self.assertEqual(len(finished_paths), 1)
                self.assertTrue(pathlib.Path(finished_paths[0]).is_file())

                # Safe zip extraction + apply_update.log E2E
                extract_dir = tmp_dir / "extracted"
                extracted = updater.safe_extract_zip(pathlib.Path(finished_paths[0]), extract_dir)
                self.assertEqual(len(extracted), 1)
                self.assertEqual((extract_dir / "PSV_Sizing_Suite_v2.6.0" / "version.txt").read_text(), "v2.6.0\n")
                log_file = tmp_dir / updater.UPDATE_LOG_NAME
                updater.append_update_log(log_file, "E2E signed update verified")
                self.assertIn("E2E signed update verified", log_file.read_text(encoding="utf-8"))

                # Tampered payload must fail closed and delete partial download
                tampered_pkg = tmp_dir / "tampered.zip"
                tampered_pkg.write_bytes(pkg_path.read_bytes() + b"TAMPER")

                def _mock_tampered_asset(url, dest_path, timeout=60, progress_cb=None, cancel_cb=None):
                    shutil.copy2(tampered_pkg, dest_path)
                    return "0" * 64

                dl_bad = tmp_dir / "dl_bad"
                worker_bad = UpdateDownloadWorker(asset_url, expected_sha256=None, dest_dir=str(dl_bad))
                bad_finished, bad_errors = [], []
                worker_bad.finished.connect(bad_finished.append)
                worker_bad.error.connect(bad_errors.append)
                with patch("core.updater.download_bytes", side_effect=_mock_download_bytes), \
                     patch("desktop.workers.download_asset_to_file", side_effect=_mock_tampered_asset):
                    worker_bad.run()

                self.assertEqual(bad_finished, [])
                self.assertGreater(len(bad_errors), 0)
                self.assertFalse((dl_bad / pkg_path.name).exists())
            finally:
                if old_pub is None:
                    os.environ.pop(updater.SIGNATURE_ENV_PUBKEY, None)
                else:
                    os.environ[updater.SIGNATURE_ENV_PUBKEY] = old_pub
                if old_allow is None:
                    os.environ.pop(updater.SIGNATURE_ENV_ALLOW_UNSIGNED, None)
                else:
                    os.environ[updater.SIGNATURE_ENV_ALLOW_UNSIGNED] = old_allow
                if old_req is None:
                    os.environ.pop(updater.SIGNATURE_ENV_REQUIRED, None)
                else:
                    os.environ[updater.SIGNATURE_ENV_REQUIRED] = old_req

            # 3. UpdateCheckWorker + PSVSizingApp._install_macos source guard E2E
            chk = UpdateCheckWorker("https://api.github.com/repos/SLedgehammer-dev12/PSV_Sizing_Suite/releases/latest")
            chk_data, chk_errs = [], []
            chk.finished.connect(chk_data.append)
            chk.error.connect(chk_errs.append)
            with patch("desktop.workers.fetch_release_json", return_value={"tag_name": "v9.9.0", "assets": []}):
                chk.run()
            self.assertEqual(chk_errs, [])
            self.assertEqual(chk_data[0]["tag_name"], "v9.9.0")

            win = PSVSizingApp(role="user")
            try:
                with patch.object(QMessageBox, "information") as mock_info, \
                     patch("subprocess.Popen") as mock_popen:
                    win._install_macos("/tmp/fake.dmg", tag="v9.9.0")
                    mock_info.assert_called_once()
                    mock_popen.assert_not_called()
            finally:
                win.close()
                app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
