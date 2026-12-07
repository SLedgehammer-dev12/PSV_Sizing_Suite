"""SQLite Project, PSV Tag, Revision Browser & JSON Export/Import dialog."""

from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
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

from core.storage import ProjectDatabase
from desktop.theme import APP_STYLESHEET


class ProjectDbDialog(QDialog):
    """Browse SQLite projects, PSV tags, case revisions, and export/import .psvproj.json."""

    def __init__(self, parent=None, on_load_case=None, db_path=None):
        super().__init__(parent)
        self.setWindowTitle("Proje Veritabani Tarayicisi (SQLite)")
        self.setMinimumSize(820, 520)
        self.setStyleSheet(APP_STYLESHEET)
        self.on_load_case = on_load_case
        self.db = ProjectDatabase(db_path=db_path)

        layout = QVBoxLayout(self)

        hint = QLabel(
            "Proje, PSV tag ve hesaplama revizyon gecmisini inceleyin; secili revizyonu aktif sekmeye geri yukleyin veya .psvproj.json olarak paylasin."
        )
        hint.setObjectName("contextHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Proje:"))
        self.proj_combo = QComboBox()
        self.proj_combo.currentIndexChanged.connect(self._on_project_changed)
        top_row.addWidget(self.proj_combo, 1)

        top_row.addWidget(QLabel("PSV Tag:"))
        self.tag_combo = QComboBox()
        self.tag_combo.currentIndexChanged.connect(self._on_tag_changed)
        top_row.addWidget(self.tag_combo, 1)

        self.refresh_btn = QPushButton("Yenile")
        self.refresh_btn.clicked.connect(self.refresh_projects)
        top_row.addWidget(self.refresh_btn)
        layout.addLayout(top_row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([
            "Rev", "Servis", "Vana Tipi", "Alan (sq.in)", "Orifis", "Tarih (UTC)"
        ])
        header = self.table.horizontalHeader()
        for col in range(5):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table)

        btn_row = QHBoxLayout()
        self.load_btn = QPushButton("Revizyonu Yukle")
        self.load_btn.setToolTip("Secili revizyonu aktif hesaplama sekmesine geri yukler")
        self.load_btn.setObjectName("primaryButton")
        self.load_btn.clicked.connect(self._load_selected_case)
        btn_row.addWidget(self.load_btn)

        self.export_btn = QPushButton("Disa Aktar (.psvproj.json)")
        self.export_btn.clicked.connect(self._export_project)
        btn_row.addWidget(self.export_btn)

        self.import_btn = QPushButton("Ice Aktar (.psvproj.json)")
        self.import_btn.clicked.connect(self._import_project)
        btn_row.addWidget(self.import_btn)

        close_btn = QPushButton("Kapat")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._cases = []
        self.refresh_projects()

    def refresh_projects(self):
        self.proj_combo.blockSignals(True)
        self.proj_combo.clear()
        for proj in self.db.list_projects():
            self.proj_combo.addItem(f"{proj['name']} (ID:{proj['id']})", proj["id"])
        self.proj_combo.blockSignals(False)
        self._on_project_changed()

    def _on_project_changed(self):
        self.tag_combo.blockSignals(True)
        self.tag_combo.clear()
        proj_id = self.proj_combo.currentData()
        if proj_id is not None:
            for tag in self.db.list_psv_tags(int(proj_id)):
                self.tag_combo.addItem(
                    f"{tag['tag_number']} ({tag['service_type']})", tag["id"]
                )
        self.tag_combo.blockSignals(False)
        self._on_tag_changed()

    def _on_tag_changed(self):
        self._cases = []
        self.table.setRowCount(0)
        tag_id = self.tag_combo.currentData()
        if tag_id is None:
            return
        self._cases = self.db.list_sizing_cases(int(tag_id))
        self.table.setRowCount(len(self._cases))
        for row, case in enumerate(self._cases):
            res = case.get("results") or {}
            area_val = res.get("Required_Area_Final_sqin", res.get("Required_Area_sqin", "-"))
            area_txt = f"{float(area_val):.4f}" if isinstance(area_val, (int, float)) else str(area_val)
            orifice = str(res.get("Selected_Orifice_Letter", "-"))
            vals = [
                f"Rev {case.get('revision', '')}",
                str(case.get("service", "")),
                str(case.get("valve_type", "")),
                area_txt,
                orifice,
                str(case.get("created_at", ""))[:19],
            ]
            for col, txt in enumerate(vals):
                self.table.setItem(row, col, QTableWidgetItem(txt))

    def _load_selected_case(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._cases):
            QMessageBox.information(self, "Secim Yok", "Lutfen yuklemek icin bir revizyon secin.")
            return
        case = self._cases[row]
        if callable(self.on_load_case):
            self.on_load_case(case)
        self.accept()

    def _export_project(self):
        proj_id = self.proj_combo.currentData()
        if proj_id is None:
            QMessageBox.information(self, "Proje Yok", "Disa aktarilacak proje bulunamadi.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Projeyi Disa Aktar", "", "PSV Project (*.psvproj.json);;All Files (*)"
        )
        if not path:
            return
        try:
            out = self.db.export_project_json(int(proj_id), path)
            QMessageBox.information(self, "Basarili", f"Proje disa aktarildi:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Hata", f"Disa aktarma basarisiz: {exc}")

    def _import_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Proje Ice Aktar", "", "PSV Project (*.psvproj.json *.json);;All Files (*)"
        )
        if not path:
            return
        try:
            self.db.import_project_json(path)
            self.refresh_projects()
            QMessageBox.information(self, "Basarili", "Proje veritabanina iceri aktarildi.")
        except Exception as exc:
            QMessageBox.critical(self, "Hata", f"Ice aktarma basarisiz: {exc}")
