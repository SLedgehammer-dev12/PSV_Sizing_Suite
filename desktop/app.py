import sys
import os
import json
import re
import platform
import subprocess
import shutil
import shlex
import tempfile
import time
from pathlib import Path
import urllib.parse
import webbrowser
import traceback
import logging

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtWidgets import (QApplication, QMainWindow, QTabWidget, QAction,
                             QFileDialog, QMessageBox, QLineEdit, QComboBox, QCheckBox, QLabel,
                             QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
                             QDialogButtonBox, QInputDialog, QProgressBar, QPushButton,
                             QShortcut)
from PyQt5.QtGui import QKeySequence
from PyQt5.QtCore import Qt

from desktop.tabs import LiquidReliefTab, GasReliefTab, TwoPhaseReliefTab
from desktop.tabs_extra import FireWettedTab, FireUnwettedTab, ThermalExpansionTab
from desktop.report_generator import generate_and_open_report
from desktop.auth import check_login, change_password, must_change_password, set_password_changed, get_lockout_remaining
from desktop.workers import UpdateCheckWorker, UpdateDownloadWorker
from desktop.theme import APP_STYLESHEET, TAB_STANDARD_REFS
from core import __version_tag__
from core.storage import ProjectDatabase
from core.updater import (
    GITHUB_RELEASES_PAGE as _CORE_RELEASES_PAGE,
    GITHUB_RELEASES_URL as _CORE_RELEASES_URL,
    UPDATE_LOG_NAME,
    append_update_log,
    get_runtime_context,
    parse_version as _core_parse_version,
    safe_extract_zip,
    select_asset as _core_select_asset,
)

APP_VERSION = __version_tag__
SCHEMA_VERSION = '2.5'
GITHUB_RELEASES_URL = _CORE_RELEASES_URL
GITHUB_RELEASES_PAGE = _CORE_RELEASES_PAGE


def _safe_open_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return bool(webbrowser.open(str(url).strip()))
    return False


def parse_version(version_str):
    return _core_parse_version(version_str)


def get_platform_info():
    system = platform.system()
    frozen = getattr(sys, 'frozen', False)
    is_managed = False
    if frozen:
        exe_dir = os.path.dirname(sys.executable)
        if "Program Files" in exe_dir:
            is_managed = True
    return {"os": system, "frozen": frozen, "is_managed": is_managed}


def select_asset(assets, platform_info):
    return _core_select_asset(assets, platform_info)


class PSVSizingApp(QMainWindow):
    def __init__(self, role="user"):
        super().__init__()
        self.role = role
        self.setWindowTitle(f"PSV Sizing Suite - Advanced Engineering {APP_VERSION} ({self.role.upper()})")
        self.setMinimumSize(1080, 780)
        self.setStyleSheet(APP_STYLESHEET)
        self.init_ui()
        self.create_menus()
        self._init_status_and_shortcuts()

    def init_ui(self):
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.ElideNone)
        
        self.tab_liquid = LiquidReliefTab()
        self.tab_gas = GasReliefTab()
        self.tab_twophase = TwoPhaseReliefTab()
        self.tab_fire_wetted = FireWettedTab()
        self.tab_fire_unwetted = FireUnwettedTab()
        self.tab_thermal = ThermalExpansionTab()
        
        self.tabs.addTab(self.tab_liquid, "1. Liquid Relief")
        self.tabs.addTab(self.tab_gas, "2. Gas/Vapor Relief")
        self.tabs.addTab(self.tab_twophase, "3. Two-Phase (Flashing)")
        self.tabs.addTab(self.tab_fire_wetted, "4. Fire (Wetted)")
        self.tabs.addTab(self.tab_fire_unwetted, "5. Fire (Unwetted)")
        self.tabs.addTab(self.tab_thermal, "6. Thermal Expansion")
        self.tabs.currentChanged.connect(self._update_status_bar)

        self.setCentralWidget(self.tabs)

    def _init_status_and_shortcuts(self):
        self.status_std_label = QLabel("")
        self.status_shortcut_label = QLabel("Ctrl+Enter: Hesapla | Ctrl+S: Kaydet | Ctrl+U: Birim | Ctrl+1..6")
        self.status_shortcut_label.setStyleSheet("color: #64748B; padding-right: 8px;")
        sb = self.statusBar()
        sb.addWidget(self.status_std_label, 1)
        sb.addPermanentWidget(self.status_shortcut_label)
        self._update_status_bar(self.tabs.currentIndex())

        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(self._run_active_tab)
        for idx in range(6):
            sc_tab = QShortcut(QKeySequence(f"Ctrl+{idx + 1}"), self)
            sc_tab.activated.connect(lambda i=idx: self.tabs.setCurrentIndex(i))

    def _run_active_tab(self):
        widget = self.tabs.currentWidget()
        if hasattr(widget, "run_calculation") and getattr(widget, "calc_btn", None) is not None:
            if widget.calc_btn.isEnabled():
                widget.run_calculation()

    def _update_status_bar(self, index: int):
        ref = TAB_STANDARD_REFS.get(index, "API 520 / API 521")
        self.status_std_label.setText(f"  Standart: {ref}   |   Rol: {self.role.upper()}")

    def create_menus(self):
        menubar = self.menuBar()

        # DOSYA (FILE) MENU
        file_menu = menubar.addMenu("Dosya (File)")
        
        save_action = QAction("Kaydet (Save Inputs)", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_state)
        file_menu.addAction(save_action)

        load_action = QAction("Yukle (Load Inputs)", self)
        load_action.setShortcut("Ctrl+O")
        load_action.triggered.connect(self.load_state)
        file_menu.addAction(load_action)

        file_menu.addSeparator()
        db_save_action = QAction("Veritabanina Kaydet (Save to SQLite DB)", self)
        db_save_action.triggered.connect(self.save_to_db)
        file_menu.addAction(db_save_action)

        db_load_action = QAction("Veritabanindan Yukle (Load from SQLite DB)", self)
        db_load_action.triggered.connect(self.load_from_db)
        file_menu.addAction(db_load_action)

        db_browser_action = QAction("Proje Veritabani Tarayicisi (SQLite)", self)
        db_browser_action.triggered.connect(self.show_db_browser)
        file_menu.addAction(db_browser_action)

        # RAPOR (REPORT) MENU
        report_menu = menubar.addMenu("Rapor (Report)")
        
        gen_report_action = QAction("HTML Raporu Olustur (Generate Report)", self)
        gen_report_action.setShortcut("Ctrl+R")
        gen_report_action.triggered.connect(self.generate_report)
        report_menu.addAction(gen_report_action)

        # GRAFIK (GRAPHS) MENU
        graph_menu = menubar.addMenu("Grafik (Graphs)")
        
        plot_action = QAction("Egri ve Performans Grafigi (Show Graph)", self)
        plot_action.triggered.connect(self.show_graph)
        graph_menu.addAction(plot_action)

        view3d_action = QAction("3D Vana Goruntuleyici (3D View)", self)
        view3d_action.triggered.connect(self.show_3d_view)
        graph_menu.addAction(view3d_action)

        # ARACLAR (TOOLS) MENU
        tools_menu = menubar.addMenu("Araclar (Tools)")

        self_test_action = QAction("Otomatik Dogrulama (API 520/521 Self-Test)", self)
        self_test_action.triggered.connect(self.show_self_test)
        tools_menu.addAction(self_test_action)

        fanno_action = QAction("Fanno Boru Basinc Dusumu (API 520 Part II)", self)
        fanno_action.triggered.connect(self.show_fanno_piping)
        tools_menu.addAction(fanno_action)

        unit_conv_action = QAction("Hizli Birim Donusturucu (Unit Converter)", self)
        unit_conv_action.setShortcut("Ctrl+U")
        unit_conv_action.triggered.connect(self.show_unit_converter)
        tools_menu.addAction(unit_conv_action)

        # GUNCELLEME (UPDATE) MENU
        update_menu = menubar.addMenu("Guncelleme (Update)")
        
        check_update_action = QAction("Guncellemeleri Kontrol Et (Check for Updates)", self)
        check_update_action.triggered.connect(self.check_update)
        update_menu.addAction(check_update_action)

        # YARDIM (HELP) MENU
        help_menu = menubar.addMenu("Yardim (Help)")
        
        about_action = QAction("Hakkinda (About)", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

        if self.role == "admin":
            admin_menu = menubar.addMenu("Yonetici (Admin)")
            change_pw_action = QAction("Kullanici Sifresini Degistir", self)
            change_pw_action.triggered.connect(self.change_user_pw)
            admin_menu.addAction(change_pw_action)

    # --- MENU ACTION METHODS ---

    def extract_tab_data(self, tab_widget):
        """Extract user inputs and computed results from a tab widget."""
        inputs = {}
        results = {}

        SKIP_ATTRS = {
            'calc_btn', 'pdf_btn', 'graph_btn', 'view3d_btn', 'progress', 'btn_layout',
            'main_layout', 'vendor_table_widget', 'tab_name',
            'calc_button_text', 'calc_button_color', 'last_inputs',
            'last_res', 'worker', 'plot_win', 'view3d_win', 'coolprop_fluids',
            'comp_table', 'btn_add_fluid', 'btn_remove_fluid',
            'res_area_unit',
        }

        for attr_name, obj in tab_widget.__dict__.items():
            if attr_name in SKIP_ATTRS:
                continue
            if isinstance(obj, QLineEdit):
                inputs[attr_name] = obj.text()
            elif isinstance(obj, QComboBox):
                inputs[attr_name] = obj.currentText()
            elif isinstance(obj, QCheckBox):
                inputs[attr_name] = obj.isChecked()
            elif isinstance(obj, QLabel) and attr_name.startswith("res_"):
                results[attr_name] = obj.text()

        if hasattr(tab_widget, 'comp_table'):
            table_data = []
            for row in range(tab_widget.comp_table.rowCount()):
                combo = tab_widget.comp_table.cellWidget(row, 0)
                edit = tab_widget.comp_table.cellWidget(row, 1)
                if combo and edit:
                    table_data.append({
                        "fluid": combo.currentText(),
                        "fraction": edit.text()
                    })
            inputs['__comp_table__'] = table_data

        return inputs, results

    def restore_tab_data(self, tab_widget, data):
        """Helper to restore data to a tab's widgets and clear stale results."""
        if not isinstance(data, dict):
            return
        if hasattr(tab_widget, 'last_res'):
            tab_widget.last_res = None
        if hasattr(tab_widget, 'last_inputs'):
            tab_widget.last_inputs = None
        if hasattr(tab_widget, 'clear_warning'):
            tab_widget.clear_warning()
        for attr_name in dir(tab_widget):
            if attr_name.startswith('res_'):
                lbl = getattr(tab_widget, attr_name, None)
                if isinstance(lbl, QLabel):
                    lbl.setText("" if attr_name == 'res_note' else "-")
        if hasattr(tab_widget, 'loading_bar'):
            tab_widget.loading_bar.setValue(0)
            tab_widget.loading_bar.setVisible(False)
        if hasattr(tab_widget, 'empty_cue'):
            tab_widget.empty_cue.setVisible(True)
        if hasattr(tab_widget, '_set_post_calc_actions_enabled'):
            tab_widget._set_post_calc_actions_enabled(False)
        if hasattr(tab_widget, 'vendor_table_widget') and tab_widget.vendor_table_widget is not None:
            tab_widget.vendor_table_widget.update_valves("-")

        for attr_name, val in data.items():
            if attr_name == '__comp_table__' and hasattr(tab_widget, 'comp_table'):
                if not isinstance(val, list):
                    continue
                tab_widget.comp_table.setRowCount(0)
                for row_data in val:
                    if not isinstance(row_data, dict):
                        continue
                    tab_widget.add_fluid_row()
                    row = tab_widget.comp_table.rowCount() - 1
                    tab_widget.comp_table.cellWidget(row, 0).setCurrentText(str(row_data.get('fluid', '')))
                    tab_widget.comp_table.cellWidget(row, 1).setText(str(row_data.get('fraction', '')))
                if hasattr(tab_widget, 'update_property_inputs_state'):
                    tab_widget.update_property_inputs_state()
            elif hasattr(tab_widget, attr_name):
                obj = getattr(tab_widget, attr_name)
                if isinstance(obj, QLineEdit):
                    obj.setText(str(val))
                elif isinstance(obj, QComboBox):
                    obj.setCurrentText(str(val))
                elif isinstance(obj, QCheckBox):
                    obj.setChecked(bool(val))

    def save_state(self):
        try:
            all_tabs_data = {}
            tab_names = ["liquid", "gas", "twophase", "fire_wetted", "fire_unwetted", "thermal"]
            tab_widgets = [self.tab_liquid, self.tab_gas, self.tab_twophase,
                           self.tab_fire_wetted, self.tab_fire_unwetted, self.tab_thermal]

            for name, widget in zip(tab_names, tab_widgets):
                inputs, _ = self.extract_tab_data(widget)
                all_tabs_data[name] = inputs

            all_tabs_data['__schema_version__'] = SCHEMA_VERSION
            all_tabs_data['__current_tab__'] = self.tabs.tabText(self.tabs.currentIndex())

            options = QFileDialog.Options()
            file_path, _ = QFileDialog.getSaveFileName(self, "Projeyi Kaydet", "", "JSON Files (*.json);;All Files (*)", options=options)
            if file_path:
                target_dir = os.path.dirname(os.path.abspath(file_path)) or "."
                os.makedirs(target_dir, exist_ok=True)
                tmp_path = None
                try:
                    with tempfile.NamedTemporaryFile(
                        mode='w', dir=target_dir, prefix='.psv_save_', suffix='.tmp',
                        delete=False, encoding='utf-8'
                    ) as f:
                        tmp_path = f.name
                        json.dump(all_tabs_data, f, indent=4)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp_path, file_path)
                except Exception:
                    if tmp_path and os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    raise
                QMessageBox.information(self, "Basarili", "Tum girdi degerleri basariyla kaydedildi!")
        except Exception:
            logging.error("save_state failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Proje kaydedilirken bir hata olustu. Dosyanin yazilabilecegi bir konum sectiginizden emin olun.")

    def load_state(self):
        options = QFileDialog.Options()
        file_path, _ = QFileDialog.getOpenFileName(self, "Projeyi Yukle", "", "JSON Files (*.json);;All Files (*)", options=options)
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    raise ValueError("Proje dosyasi gecerli bir JSON nesnesi icermiyor.")

                schema_ver = data.get('__schema_version__', '1.0')
                try:
                    schema_num = float(schema_ver)
                except (ValueError, TypeError):
                    schema_num = 1.0
                if schema_num < 2.0:
                    reply = QMessageBox.question(self, "Uyumluluk",
                        f"Bu dosya v{schema_ver} formatinda. Yuklenebilir ancak bazi alanlar eksik olabilir. Devam etmek istiyor musunuz?",
                        QMessageBox.Yes | QMessageBox.No)
                    if reply == QMessageBox.No:
                        return

                tab_names = ["liquid", "gas", "twophase", "fire_wetted", "fire_unwetted", "thermal"]
                tab_widgets = [self.tab_liquid, self.tab_gas, self.tab_twophase,
                               self.tab_fire_wetted, self.tab_fire_unwetted, self.tab_thermal]

                restored_any = False
                if isinstance(data.get('tabs'), dict):
                    for name, widget in zip(tab_names, tab_widgets):
                        if name in data['tabs']:
                            self.restore_tab_data(widget, data['tabs'][name])
                            restored_any = True
                else:
                    for name, widget in zip(tab_names, tab_widgets):
                        if name in data:
                            self.restore_tab_data(widget, data[name])
                            restored_any = True

                if not restored_any:
                    # Legacy single-tab flat JSON fallback
                    self.restore_tab_data(self.tabs.currentWidget(), data)

                current_tab_name = data.get('__current_tab__', data.get('__tab_name__'))
                if current_tab_name:
                    for i in range(self.tabs.count()):
                        if self.tabs.tabText(i) == current_tab_name:
                            self.tabs.setCurrentIndex(i)
                            break

                QMessageBox.information(self, "Basarili", "Tum girdi degerleri yuklendi!")
            except Exception as e:
                QMessageBox.critical(self, "Hata", f"Dosya okunamadi: {e}")

    def save_to_db(self):
        try:
            current_tab = self.tabs.currentWidget()
            tab_name = self.tabs.tabText(self.tabs.currentIndex())
            proj_name, ok = QInputDialog.getText(self, "SQLite Kayit", "Proje Adi:", text="Default Project")
            if not ok or not proj_name.strip():
                return
            tag_num, ok = QInputDialog.getText(self, "SQLite Kayit", "PSV Tag Numarasi:", text="PSV-101")
            if not ok or not tag_num.strip():
                return

            db = ProjectDatabase()
            existing_projects = [p for p in db.list_projects() if p["name"] == proj_name.strip()]
            proj_id = existing_projects[0]["id"] if existing_projects else db.create_project(proj_name.strip(), engineer=self.role)
            existing_tags = [t for t in db.list_psv_tags(proj_id) if t["tag_number"] == tag_num.strip()]
            if "Gas" in tab_name:
                service_guess = "gas"
            elif "Liquid" in tab_name:
                service_guess = "liquid"
            elif "Two-Phase" in tab_name:
                service_guess = "two_phase"
            elif "Wetted" in tab_name:
                service_guess = "fire_wetted"
            elif "Unwetted" in tab_name:
                service_guess = "fire_unwetted"
            elif "Thermal" in tab_name:
                service_guess = "thermal_expansion"
            else:
                service_guess = "other"
            tag_id = existing_tags[0]["id"] if existing_tags else db.create_psv_tag(proj_id, tag_num.strip(), service_type=service_guess)

            widget_inputs, widget_results = self.extract_tab_data(current_tab)
            last_res = getattr(current_tab, "last_res", None) or {}
            db.save_sizing_case(
                psv_tag_id=tag_id,
                service=service_guess,
                valve_type=str(widget_inputs.get("valve_type_combo", "conventional")),
                inputs={"__tab_name__": tab_name, "widgets": widget_inputs, "calc_inputs": getattr(current_tab, "last_inputs", None) or {}},
                results=last_res if last_res else widget_results,
                meta=last_res.get("Result_Meta", {}) if isinstance(last_res, dict) else {},
                verification_status=last_res.get("Verification_Status", "preliminary-verified") if isinstance(last_res, dict) else "preliminary-verified",
            )
            QMessageBox.information(self, "Basarili", f"'{proj_name.strip()} / {tag_num.strip()}' veritabanina kaydedildi.")
        except Exception as e:
            logging.error("save_to_db failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", f"Veritabani kaydi basarisiz: {e}")

    def load_from_db(self):
        try:
            db = ProjectDatabase()
            projects = db.list_projects()
            if not projects:
                QMessageBox.information(self, "Bilgi", "Veritabaninda kayitli proje bulunamadi.")
                return
            items = [f"{p['id']}: {p['name']} ({p['engineer'] or '-'})" for p in projects]
            choice, ok = QInputDialog.getItem(self, "Proje Sec", "Proje:", items, 0, False)
            if not ok or not choice:
                return
            proj_id = int(choice.split(":", 1)[0])
            tags = db.list_psv_tags(proj_id)
            if not tags:
                QMessageBox.information(self, "Bilgi", "Bu projede kayitli PSV tag bulunamadi.")
                return
            tag_items = [f"{t['id']}: {t['tag_number']}" for t in tags]
            t_choice, ok = QInputDialog.getItem(self, "PSV Tag Sec", "PSV Tag:", tag_items, 0, False)
            if not ok or not t_choice:
                return
            tag_id = int(t_choice.split(":", 1)[0])
            latest = db.get_latest_case(tag_id)
            if not latest:
                QMessageBox.information(self, "Bilgi", "Bu tag icin hesaplama revizyonu bulunamadi.")
                return
            payload = latest.get("inputs", {})
            target_tab_name = payload.get("__tab_name__")
            if target_tab_name:
                for i in range(self.tabs.count()):
                    if self.tabs.tabText(i) == target_tab_name:
                        self.tabs.setCurrentIndex(i)
                        break
            widgets_data = payload.get("widgets", payload)
            self.restore_tab_data(self.tabs.currentWidget(), widgets_data)
            QMessageBox.information(self, "Basarili", f"Revizyon #{latest['revision']} yuklendi.")
        except Exception as e:
            logging.error("load_from_db failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", f"Veritabanindan yukleme basarisiz: {e}")

    def generate_report(self):
        try:
            current_tab = self.tabs.currentWidget()
            if hasattr(current_tab, "export_report"):
                current_tab.export_report()
                return
            current_tab_name = self.tabs.tabText(self.tabs.currentIndex())
            inputs, results = self.extract_tab_data(current_tab)
            has_results = any(v != "-" and v != "Error" and v != "Calculating..." for v in results.values())
            if not has_results:
                QMessageBox.warning(self, "Uyari", "Lutfen rapor olusturmadan once HESAPLA butonuna basin.")
                return
            generate_and_open_report(current_tab_name, inputs, results)
        except Exception:
            logging.error("generate_report failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Rapor olusturulurken beklenmeyen bir hata olustu.")

    def closeEvent(self, event):
        for tab in (
            self.tab_liquid, self.tab_gas, self.tab_twophase,
            self.tab_fire_wetted, self.tab_fire_unwetted, self.tab_thermal,
        ):
            w = getattr(tab, "worker", None)
            if w and w.isRunning():
                w.wait(2000)
        uw = getattr(self, "update_worker", None)
        if uw and uw.isRunning():
            uw.wait(2000)
        super().closeEvent(event)

    def show_graph(self):
        try:
            current_tab_name = self.tabs.tabText(self.tabs.currentIndex())
            current_tab = self.tabs.currentWidget()
            
            if not hasattr(current_tab, 'last_inputs'):
                QMessageBox.warning(self, "Uyari", "Lutfen grafik olusturmadan once HESAPLA butonuna basarak sonuclari elde edin.")
                return
                
            _, results = self.extract_tab_data(current_tab)
            
            has_results = any(v != "-" and v != "Error" and v != "Calculating..." for v in results.values())
            if not has_results:
                QMessageBox.warning(self, "Uyari", "Lutfen grafik olusturmadan once HESAPLA butonuna basarak sonuclari elde edin.")
                return

            from desktop.graph_window import PlotWindow
            graph_results = current_tab._get_graph_results()
            self.plot_win = PlotWindow(self, current_tab_name, current_tab.last_inputs, graph_results)
            self.plot_win.exec_()
        except Exception:
            logging.error("show_graph failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Grafik olusturulurken beklenmeyen bir hata olustu.")

    def show_3d_view(self):
        try:
            current_tab = self.tabs.currentWidget()
            if hasattr(current_tab, 'show_3d_view'):
                current_tab.show_3d_view()
        except Exception:
            logging.error("show_3d_view failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "3D goruntuleyici acilirken hata olustu.")

    def _apply_db_case(self, case_record):
        payload = case_record.get("inputs", {})
        target_tab_name = payload.get("__tab_name__")
        if target_tab_name:
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i) == target_tab_name:
                    self.tabs.setCurrentIndex(i)
                    break
        widgets_data = payload.get("widgets", payload)
        self.restore_tab_data(self.tabs.currentWidget(), widgets_data)
        QMessageBox.information(self, "Basarili", f"Revizyon #{case_record.get('revision', '?')} yuklendi.")

    def show_db_browser(self):
        try:
            from desktop.db_window import ProjectDbDialog
            dlg = ProjectDbDialog(self, on_load_case=self._apply_db_case)
            dlg.exec_()
        except Exception:
            logging.error("show_db_browser failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Proje veritabani tarayicisi acilirken hata olustu.")

    def show_fanno_piping(self):
        try:
            from desktop.piping_window import FannoPipingDialog
            current_tab = self.tabs.currentWidget()
            defaults = {}
            li = getattr(current_tab, "last_inputs", None) or {}
            if li.get("w_lb_h"):
                defaults["w_lb_h"] = f"{li['w_lb_h']:.2f}"
            if li.get("p1_psia"):
                defaults["p_in_psia"] = f"{li['p1_psia']:.2f}"
            if li.get("set_pressure_psig"):
                defaults["set_pressure_psig"] = f"{li['set_pressure_psig']:.2f}"
            if li.get("t_rankine"):
                defaults["t_rankine"] = f"{li['t_rankine']:.2f}"
            if li.get("mw"):
                defaults["mw"] = f"{li['mw']:.2f}"
            if li.get("k"):
                defaults["k"] = f"{li['k']:.4f}"
            if li.get("z"):
                defaults["z"] = f"{li['z']:.4f}"
            dlg = FannoPipingDialog(self, defaults=defaults)
            dlg.exec_()
        except Exception:
            logging.error("show_fanno_piping failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Fanno boru hesabi penceresi acilirken hata olustu.")

    def show_unit_converter(self):
        try:
            from desktop.unit_converter_window import UnitConverterDialog
            dlg = UnitConverterDialog(self)
            dlg.exec_()
        except Exception:
            logging.error("show_unit_converter failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Birim donusturucu penceresi acilirken hata olustu.")

    def show_self_test(self):
        try:
            from desktop.self_test_window import SelfTestWindow
            dlg = SelfTestWindow(self)
            dlg.exec_()
        except Exception:
            logging.error("show_self_test failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Otomatik dogrulama penceresi acilirken hata olustu.")

    def check_update(self):
        try:
            self.calc_btn_update = self.sender()
            if self.calc_btn_update:
                self.calc_btn_update.setEnabled(False)
            self._update_status = QLabel("Guncelleme kontrol ediliyor...", self)
            self._update_status.setStyleSheet("color: #475569; font-style: italic;")
            self.statusBar().addWidget(self._update_status)

            self.update_worker = UpdateCheckWorker(GITHUB_RELEASES_URL)
            self.update_worker.finished.connect(self._on_update_check_success)
            self.update_worker.error.connect(self._on_update_check_error)
            self.update_worker.start()
        except Exception:
            logging.error("check_update failed:\n%s", traceback.format_exc())
            self._show_update_error("Guncelleme kontrolu baslatilamadi.")

    def _on_update_check_success(self, data):
        try:
            if hasattr(self, '_update_status'):
                self.statusBar().removeWidget(self._update_status)
                del self._update_status
            if self.calc_btn_update:
                self.calc_btn_update.setEnabled(True)

            latest_tag = data.get("tag_name", "")
            release_notes = data.get("body", "")
            html_url = data.get("html_url", GITHUB_RELEASES_PAGE)
            assets = data.get("assets", [])

            if not latest_tag:
                self._show_update_error("Surum bilgisi alinamadi.")
                return

            current = parse_version(APP_VERSION)
            latest = parse_version(latest_tag)

            if latest > current:
                self._show_update_available(latest_tag, release_notes, html_url, assets)
            else:
                QMessageBox.information(self, "Guncelleme", f"PSV Sizing Suite ({APP_VERSION})\n\nPrograminiz guncel.")
        except Exception:
            logging.error("_on_update_check_success failed:\n%s", traceback.format_exc())
            self._show_update_error("Guncelleme kontrolu sonucu islenemedi.")

    def _on_update_check_error(self, err_msg):
        try:
            if hasattr(self, '_update_status'):
                self.statusBar().removeWidget(self._update_status)
                del self._update_status
            if self.calc_btn_update:
                self.calc_btn_update.setEnabled(True)
            self._show_update_error(err_msg)
        except Exception:
            logging.error("_on_update_check_error failed:\n%s", traceback.format_exc())
            self._show_update_error(err_msg)

    def _show_update_available(self, tag, notes, url, assets):
        notes_preview = (notes[:300] + "...") if len(notes) > 300 else notes
        asset = select_asset(assets, get_platform_info())
        download_text = ""
        if asset:
            size_mb = asset.get("size", 0) // 1048576
            download_text = f"\nDosya: {asset.get('name', '')} ({size_mb} MB)"
        msg = (
            f"Yeni surum mevcut: {tag}\n"
            f"Mevcut surum: {APP_VERSION}\n\n"
            f"Degisiklikler:\n{notes_preview}\n\n"
            f"Indirilip kurulsun mu?{download_text}"
        )
        reply = QMessageBox.question(self, "Guncelleme Mevcut", msg, QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            if not asset:
                if not _safe_open_url(url):
                    QMessageBox.warning(self, "Guvenlik", "Gecersiz guncelleme adresi.")
                return
            dialog = DownloadDialog(tag, asset, self)
            dialog.start_download()
            if dialog.exec_() == QDialog.Accepted and dialog.downloaded_path:
                self._install_downloaded_update(dialog.downloaded_path, asset.get("name", ""), tag=tag)

    def _install_downloaded_update(self, file_path, asset_name, tag=None):
        system = platform.system()
        info = get_platform_info()
        reply = QMessageBox.question(
            self, "Kurulum",
            "Kurulum baslatilacak. Program kapatilacak.\nDevam etmek istiyor musunuz?",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        backup_dir = None
        if info["frozen"]:
            backup_dir = self._backup_current_version()

        if system == "Windows":
            if info["is_managed"] and asset_name.endswith(".exe"):
                self._install_windows_managed(file_path)
            elif info["frozen"]:
                self._install_windows_portable(file_path, tag=tag)
            else:
                QMessageBox.information(
                    self, "Guncelleme",
                    "Kaynak kod/gelistirme ortaminda otomatik tasinabilir guncelleme devre disidir. "
                    "Lutfen 'git pull' veya surum paketini kullanin.",
                )
        elif system == "Darwin":
            self._install_macos(file_path, tag=tag)
        else:
            QMessageBox.warning(self, "Hata", f"Bu isletim sistemi icin otomatik kurulum desteklenmiyor: {system}")
            if backup_dir:
                self._show_rollback_option(backup_dir)

    def _backup_current_version(self):
        exe_path = sys.executable
        exe_dir = os.path.dirname(exe_path)
        backup_root = os.path.join(
            os.environ.get('APPDATA', os.path.expanduser('~')),
            'PSV Sizing Suite', 'backups'
        )
        os.makedirs(backup_root, exist_ok=True)
        ts = int(time.time())
        backup_dir = os.path.join(backup_root, f'{APP_VERSION}_{ts}')
        try:
            shutil.copytree(exe_dir, backup_dir,
                            ignore=shutil.ignore_patterns('backups', '__pycache__'))
            return backup_dir
        except Exception:
            return None

    def _install_windows_managed(self, setup_path):
        try:
            subprocess.Popen([setup_path, "/S"], shell=False)
            QApplication.quit()
        except Exception as e:
            QMessageBox.critical(self, "Hata", f"Kurulum baslatilamadi: {e}")

    def _install_windows_portable(self, zip_path, tag=None):
        exe_dir = os.path.dirname(sys.executable)
        target_ver = re.sub(r"[^A-Za-z0-9._-]", "_", tag or APP_VERSION)
        staging_dir = tempfile.mkdtemp(prefix="psv_stage_")
        log_path = Path(exe_dir) / UPDATE_LOG_NAME
        append_update_log(log_path, f"Windows portable update started (target={target_ver}).")
        try:
            safe_extract_zip(Path(zip_path), Path(staging_dir))
            append_update_log(log_path, f"Zip verified and extracted cleanly to {staging_dir}.")

            batch_path = os.path.join(exe_dir, "update_psv.bat")
            safe_exe = f"PSV_Sizing_Suite_{target_ver}.exe"
            batch_content = (
                "@echo off\n"
                "title PSV Sizing Suite - Guncelleme\n"
                "echo Guncelleme uygulaniyor, lutfen bekleyin...\n"
                "timeout /t 3 /nobreak >nul\n"
                f'xcopy /E /Y /I "{staging_dir}\\*" "%~dp0"\n'
                f'rmdir /S /Q "{staging_dir}"\n'
                f'start "" "%~dp0{safe_exe}"\n'
                'del "%~f0"\n'
            )
            with open(batch_path, "w", encoding="utf-8") as f:
                f.write(batch_content)
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(["cmd.exe", "/c", batch_path],
                             shell=False, creationflags=creation_flags)
            append_update_log(log_path, "Swap script launched; quitting application.")
            QApplication.quit()
        except Exception as e:
            append_update_log(log_path, f"ERROR: Windows portable update failed: {e}")
            QMessageBox.critical(self, "Hata", f"Guncelleme baslatilamadi: {e}")

    def _install_macos(self, dmg_path, tag=None):
        ctx = get_runtime_context()
        if not ctx.frozen:
            QMessageBox.information(
                self, "Guncelleme",
                "Kaynak kod/gelistirme ortaminda otomatik macOS DMG kurulumu devre disidir. "
                "Indirilen paketi elle kurabilir veya 'git pull' kullanabilirsiniz.",
            )
            return
        if "/AppTranslocation/" in str(ctx.executable_path):
            QMessageBox.warning(
                self, "Guvenlik",
                "Uygulama AppTranslocation gecici klasorunden calistigi icin otomatik guncelleme yapilamaz. "
                "Lutfen uygulamayi /Applications klasorune tasiyip tekrar deneyin.",
            )
            return

        target_ver = re.sub(r"[^A-Za-z0-9._-]", "_", tag or APP_VERSION)
        app_name = f"PSV_Sizing_Suite_{target_ver}"
        script_dir = tempfile.mkdtemp(prefix="psv_upd_script_")
        os.chmod(script_dir, 0o700)
        script_path = os.path.join(script_dir, "update_psv.sh")
        log_path = Path(script_dir) / UPDATE_LOG_NAME
        append_update_log(log_path, f"macOS DMG update started (target={target_ver}).")

        q_dmg = shlex.quote(dmg_path)
        q_dmg_dir = shlex.quote(os.path.dirname(dmg_path))
        q_vol = shlex.quote(f"/Volumes/{app_name}")
        q_vol_app = shlex.quote(f"/Volumes/{app_name}/{app_name}.app")
        q_dest_app = shlex.quote(f"/Applications/{app_name}.app")
        q_script_dir = shlex.quote(script_dir)
        admin_cmd = f"cp -R {q_vol_app} /Applications/"
        q_admin_osa = shlex.quote(f'do shell script {json.dumps(admin_cmd)} with administrator privileges')

        script = f"""#!/bin/bash

sleep 3
hdiutil attach {q_dmg} -nobrowse -quiet
cp -R {q_vol_app} /Applications/ 2>/dev/null
if [ $? -ne 0 ]; then
    osascript -e {q_admin_osa}
fi
hdiutil detach {q_vol} -quiet
open {q_dest_app}
rm -rf {q_dmg} {q_dmg_dir} {q_script_dir}
"""
        try:
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(script)
            os.chmod(script_path, 0o700)
            subprocess.Popen(["bash", script_path],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            QApplication.quit()
        except Exception as e:
            QMessageBox.critical(self, "Hata", f"Guncelleme baslatilamadi: {e}")

    def _show_rollback_option(self, backup_dir):
        reply = QMessageBox.question(
            self, "Geri Yukleme",
            "Kurulum basarisiz. Eski surume donulsun mu?",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes and backup_dir and os.path.exists(backup_dir):
            try:
                exe_dir = os.path.dirname(sys.executable)
                for item in os.listdir(backup_dir):
                    src = os.path.join(backup_dir, item)
                    dst = os.path.join(exe_dir, item)
                    if os.path.isdir(src):
                        shutil.copytree(src, dst, dirs_exist_ok=True)
                    else:
                        shutil.copy2(src, dst)
                QMessageBox.information(self, "Basarili", "Eski surume geri donuldu.")
            except Exception:
                QMessageBox.warning(self, "Hata", "Geri yukleme basarisiz. Manuel olarak tekrar kurun.")

    def _show_update_error(self, reason):
        QMessageBox.warning(
            self, "Guncelleme Hatasi",
            f"{reason}\n\nLutfen internet baglantinizi kontrol edin veya "
            f"{GITHUB_RELEASES_PAGE} adresini ziyaret edin."
        )

    def show_about(self):
        try:
            about_text = (
                f"<h2>PSV Sizing Suite {APP_VERSION}</h2>"
                f"<p><b>Advanced Engineering Calculation Platform</b><br>"
                f"Pressure Safety Valve (PSV) sizing based on API 520 Part I and API 521.</p>"
                f"<hr>"
                f"<h3>Standards Compliance — API 2020 Edition</h3>"
                f"<table>"
                f"<tr><td><b>API 520 Part I</b></td><td>10th Ed. (October 2020)</td></tr>"
                f"<tr><td>§5.6</td><td>Gas/Vapor Sizing (C=520, F2=735, Eq.12-16)</td></tr>"
                f"<tr><td>§5.7</td><td>Steam Sizing — Napier (51.5, Kn, Ksh, Tables 12-13)</td></tr>"
                f"<tr><td>§5.8</td><td>Liquid Sizing (38, Re=2800, Eq.32-35)</td></tr>"
                f"<tr><td>§5.8.1.3</td><td>Viscosity Correction Kv = (1 + 170/Re)^-0.5, Eq.34</td></tr>"
                f"<tr><td>§5.3</td><td>Backpressure Kb — Fig.31/32/37, Fig.C.3</td></tr>"
                f"<tr><td>§4.2 / §5.2</td><td>Prelim Kd: Gas=0.975, Liquid=0.65; Pilot Kd: Gas=0.99, Liquid=0.80, 2-Phase=0.85</td></tr>"
                f"<tr><td>Annex C</td><td>Two-Phase Omega Method (ηc Eq.C.15, G=68.09, A=W/(25·G·Kd))</td></tr>"
                f"<tr><td>Annex C §C.2.3</td><td>Subcooled Flashing Two-Phase</td></tr>"
                f"<tr><td><b>API 520 Part II</b></td><td>7th Ed. (October 2020)</td></tr>"
                f"<tr><td>§4.2.1</td><td>Inlet ΔP ≤ 3% Set (Darcy-Weisbach + Colebrook-White)</td></tr>"
                f"<tr><td>§5.3</td><td>Outlet Built-up BP ≤ 10% Set</td></tr>"
                f"<tr><td><b>API 521</b></td><td>7th Ed. (June 2020)</td></tr>"
                f"<tr><td>§4.4.13 Eq.7-8</td><td>Fire Wetted: Q = 21000·F·A^0.82, W = Q/hfg</td></tr>"
                f"<tr><td>§4.4.13.2.4.3 Eq.10</td><td>Fire Unwetted: F' = 0.1406...(Tw-Tg)^1.25/Tg^0.6506</td></tr>"
                f"<tr><td>§4.4.12 Eq.3</td><td>Thermal Expansion: Q = β·H/(500·G·Cp)</td></tr>"
                f"<tr><td><b>API 526</b></td><td>2023 Ed. — Orifices D(0.110) through T(26.0) sq.in</td></tr>"
                f"</table>"
                f"<hr>"
                f"<p><b>Version:</b> {APP_VERSION}<br>"
                f"<b>GitHub:</b> github.com/SLedgehammer-dev12/PSV_Sizing_Suite</p>"
            )
            msg = QMessageBox(self)
            msg.setWindowTitle("Hakkinda — PSV Sizing Suite")
            msg.setTextFormat(1)  # RichText
            msg.setText(about_text)
            msg.setIcon(QMessageBox.Information)
            msg.setStyleSheet("QLabel{min-width: 600px;}")
            msg.exec_()
        except Exception:
            logging.error("show_about failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Hakkinda penceresi gosterilemedi.")

    def change_user_pw(self):
        try:
            admin_pw, ok = QInputDialog.getText(self, "Admin Dogrulama", "Admin sifrenizi tekrar girin:", QLineEdit.Password)
            if not ok:
                return
            if not check_login("admin", admin_pw):
                QMessageBox.warning(self, "Hata", "Admin sifresi dogrulanamadi!")
                return
            new_pw, ok = QInputDialog.getText(self, "Sifre Degistir", "Yeni Kullanici Sifresini Girin (en az 8 karakter):", QLineEdit.Password)
            if ok and new_pw and len(new_pw) >= 8:
                change_password("user", new_pw)
                QMessageBox.information(self, "Basarili", "Kullanici sifresi basariyla degistirildi!")
            elif ok:
                QMessageBox.warning(self, "Hata", "Sifre en az 8 karakter olmalidir.")
        except Exception:
            logging.error("change_user_pw failed:\n%s", traceback.format_exc())
            QMessageBox.critical(self, "Hata", "Sifre degistirilirken bir hata olustu.")

class LoginDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sisteme Giris — PSV Sizing Suite")
        self.setFixedSize(440, 270)
        self.setStyleSheet(APP_STYLESHEET)
        self.role = None
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.setContentsMargins(18, 16, 18, 16)

        title_lbl = QLabel(f"PSV Sizing Suite {APP_VERSION}")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #1E3A5F;")
        sub_lbl = QLabel("API 520 / API 521 Basinc Emniyet Vanasi Boyutlandirma Platformu")
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet("font-size: 11px; color: #475569;")
        layout.addWidget(title_lbl)
        layout.addWidget(sub_lbl)

        form = QFormLayout()
        form.setSpacing(8)

        self.user_input = QComboBox()
        self.user_input.addItems(["user", "admin"])

        self.pw_input = QLineEdit()
        self.pw_input.setEchoMode(QLineEdit.Password)
        self.pw_input.setPlaceholderText("Sifrenizi girin")
        self.pw_input.returnPressed.connect(self.attempt_login)

        self.show_pw_check = QCheckBox("Sifreyi goster")
        self.show_pw_check.toggled.connect(
            lambda checked: self.pw_input.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)
        )

        form.addRow("Kullanici:", self.user_input)
        form.addRow("Sifre:", self.pw_input)
        form.addRow("", self.show_pw_check)
        layout.addLayout(form)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #DC2626; font-size: 11px; font-weight: 600;")
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = self.buttons.button(QDialogButtonBox.Ok)
        if ok_btn is not None:
            ok_btn.setText("Giris Yap")
            ok_btn.setObjectName("primaryButton")
        cancel_btn = self.buttons.button(QDialogButtonBox.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("Iptal")
        self.buttons.accepted.connect(self.attempt_login)
        self.buttons.rejected.connect(self.reject)

        layout.addWidget(self.buttons)
        self.setLayout(layout)

    def attempt_login(self):
        username = self.user_input.currentText()
        password = self.pw_input.text()
        self.status_label.setVisible(False)

        lockout = get_lockout_remaining(username)
        if lockout > 0:
            mins = lockout // 60
            secs = lockout % 60
            msg = f"Cok fazla hatali giris denemesi. Lutfen {mins} dk {secs} sn sonra tekrar deneyin."
            self.status_label.setText(msg)
            self.status_label.setVisible(True)
            QMessageBox.warning(self, "Hesap Kilitlendi", msg)
            return

        if check_login(username, password):
            self.role = username
            if must_change_password(username):
                self._prompt_password_change(username)
            else:
                self.accept()
        else:
            self.status_label.setText("Hatali sifre! Lutfen tekrar deneyin.")
            self.status_label.setVisible(True)
            QMessageBox.warning(self, "Hata", "Hatali sifre! Lutfen tekrar deneyin.")

    def _prompt_password_change(self, username):
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Warning)
        msg.setWindowTitle("Sifre Degisimi Gerekli")
        msg.setText("Guvenlik nedeniyle sifrenizi degistirmeniz gerekmektedir.")
        msg.setInformativeText("Varsayilan sifre ile giris yapilamaz. Lutfen yeni bir sifre belirleyin.")
        msg.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)

        if msg.exec_() != QMessageBox.Ok:
            return

        while True:
            new_pw, ok = QInputDialog.getText(self, "Yeni Sifre", "Yeni sifrenizi girin (en az 8 karakter):", QLineEdit.Password)
            if not ok:
                return
            if not new_pw:
                QMessageBox.warning(self, "Hata", "Sifre bos birakilamaz.")
                continue
            if len(new_pw) < 8:
                QMessageBox.warning(self, "Hata", "Sifre en az 8 karakter olmalidir.")
                continue
            change_password(username, new_pw)
            set_password_changed(username)
            QMessageBox.information(self, "Basarili", "Sifreniz basariyla degistirildi!")
            self.accept()
            break


class DownloadDialog(QDialog):
    def __init__(self, tag, asset, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Guncelleme Indiriliyor")
        self.setMinimumWidth(450)
        self.asset = asset
        self.downloaded_path = None
        self.worker = None

        layout = QVBoxLayout(self)

        info = QLabel(f"Yeni surum: {tag}\nDosya: {asset.get('name', '')}\nBoyut: {asset.get('size', 0) // 1048576} MB")
        layout.addWidget(info)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        layout.addWidget(self.progress)

        self.status_label = QLabel("Hazir")
        layout.addWidget(self.status_label)

        btn_layout = QHBoxLayout()
        self.cancel_btn = QPushButton("Iptal")
        self.cancel_btn.clicked.connect(self._cancel)
        btn_layout.addStretch()
        btn_layout.addWidget(self.cancel_btn)
        layout.addLayout(btn_layout)

    def start_download(self):
        self.status_label.setText("Indiriliyor...")
        self.cancel_btn.setEnabled(True)
        self.worker = UpdateDownloadWorker(
            self.asset["browser_download_url"],
            self.asset.get("digest")
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.error.connect(self._on_error)
        self.worker.start()

    def _on_progress(self, current, total, filename):
        if total > 0:
            pct = int(current * 100 / total)
            self.progress.setValue(pct)
            self.status_label.setText(f"Indiriliyor... {current // 1048576}.{current % 1048576 * 10 // 1048576}/{total // 1048576} MB")
        else:
            self.status_label.setText(f"Indiriliyor... {current // 1024} KB")

    def _on_finished(self, path):
        self.status_label.setText("SHA256/imza dogrulandi. Kurulum hazir.")
        self.downloaded_path = path
        self.accept()

    def _on_error(self, msg):
        self.status_label.setText(f"Hata: {msg}")
        self.cancel_btn.setText("Kapat")

    def _cancel(self):
        if self.worker:
            self.worker.cancel()
            if self.worker.isRunning():
                self.worker.wait(2000)
        self.reject()

    def closeEvent(self, event):
        if getattr(self, "worker", None) and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(2000)
        super().closeEvent(event)
