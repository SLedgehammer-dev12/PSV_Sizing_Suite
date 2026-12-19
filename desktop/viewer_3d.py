"""Interactive 3D PSV & nozzle assembly viewer and STL/OBJ/PNG exporter."""

import logging
import traceback

import matplotlib
import numpy as np

try:
    if matplotlib.get_backend().lower() != "qt5agg":
        matplotlib.use("Qt5Agg")
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
    from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT as NavigationToolbar
    from matplotlib.figure import Figure
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
except Exception:
    logging.error("matplotlib 3D Qt5Agg import failed:\n%s", traceback.format_exc())
    raise

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from core.geometry_3d import build_psv_3d_mesh, export_obj, export_stl
from desktop.theme import APP_STYLESHEET


class PSVViewer3DWindow(QDialog):
    """Interactive 3D PSV preview with cutaway toggle and PNG/STL/OBJ export."""

    def __init__(self, parent, orifice_letter="G", valve_type="conventional", tab_name=""):
        super().__init__(parent)
        self.orifice_letter = orifice_letter or "G"
        self.valve_type = valve_type or "conventional"
        self.tab_name = tab_name
        self.mesh = None
        self.setAttribute(Qt.WA_DeleteOnClose, True)

        self.setWindowTitle(f"3D PSV Modeli - Orifis {self.orifice_letter} ({self.valve_type})")
        self.resize(920, 720)
        self.setStyleSheet(APP_STYLESHEET)

        self.info_label = QLabel("")
        self.info_label.setStyleSheet("font-weight: 600; color: #1E3A5F; padding: 4px;")

        controls_row = QHBoxLayout()
        self.cutaway_check = QCheckBox("Kesit Gorunumu (Cutaway)")
        self.cutaway_check.stateChanged.connect(self.render_mesh)
        controls_row.addWidget(self.cutaway_check)

        btn_iso = QPushButton("Izometrik")
        btn_iso.clicked.connect(lambda: self.set_view(24, -48))
        btn_front = QPushButton("On (Front)")
        btn_front.clicked.connect(lambda: self.set_view(0, -90))
        btn_top = QPushButton("Ust (Top)")
        btn_top.clicked.connect(lambda: self.set_view(90, -90))
        controls_row.addWidget(btn_iso)
        controls_row.addWidget(btn_front)
        controls_row.addWidget(btn_top)
        controls_row.addStretch()

        self.btn_save_png = QPushButton("PNG Kaydet")
        self.btn_save_png.clicked.connect(self.save_png)
        self.btn_save_stl = QPushButton("STL Kaydet")
        self.btn_save_stl.clicked.connect(self.save_stl)
        self.btn_save_obj = QPushButton("OBJ Kaydet")
        self.btn_save_obj.clicked.connect(self.save_obj)
        controls_row.addWidget(self.btn_save_png)
        controls_row.addWidget(self.btn_save_stl)
        controls_row.addWidget(self.btn_save_obj)

        self.figure = Figure(figsize=(8, 6), dpi=100)
        self.canvas = FigureCanvas(self.figure)
        self.toolbar = NavigationToolbar(self.canvas, self)

        layout = QVBoxLayout(self)
        layout.addWidget(self.info_label)
        layout.addLayout(controls_row)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)

        self.render_mesh()

    def render_mesh(self):
        prev_elev = getattr(self.ax, "elev", 24) if hasattr(self, "ax") else 24
        prev_azim = getattr(self.ax, "azim", -48) if hasattr(self, "ax") else -48
        cutaway = self.cutaway_check.isChecked()
        self.mesh = build_psv_3d_mesh(
            orifice_letter=self.orifice_letter,
            valve_type=self.valve_type,
            cutaway=cutaway,
        )
        eff_letter = self.mesh["orifice_letter"]
        title_suffix = f" - {self.tab_name}" if self.tab_name else ""
        self.setWindowTitle(f"3D PSV Modeli - Orifis {eff_letter} ({self.mesh['valve_type']}){title_suffix}")
        dims = self.mesh["dimensions_mm"]
        self.info_label.setText(
            f"Orifis: {eff_letter} | Tip: {self.mesh['valve_type']} | "
            f"DN{int(dims['inlet_dn_mm'])} x DN{int(dims['outlet_dn_mm'])} mm | "
            f"Ucgen: {self.mesh['triangle_count']}"
        )

        self.figure.clear()
        ax = self.figure.add_subplot(111, projection="3d")
        all_pts = []
        all_tris = []
        all_colors = []
        for part in self.mesh["parts"]:
            verts = part["vertices"]
            faces = part["faces"]
            all_pts.append(verts)
            tris = verts[faces]
            all_tris.append(tris)
            all_colors.extend([part["color"]] * len(tris))

        # Single Poly3DCollection ensures global per-triangle Z-sorting across parts
        merged_tris = np.vstack(all_tris)
        poly = Poly3DCollection(
            merged_tris,
            facecolors=all_colors,
            edgecolors="#1c2833",
            linewidths=0.25,
            alpha=0.94,
        )
        ax.add_collection3d(poly)

        pts = np.vstack(all_pts)
        mins = pts.min(axis=0)
        maxs = pts.max(axis=0)
        centers = 0.5 * (mins + maxs)
        half_span = max(float(np.max(maxs - mins)) * 0.55, 50.0)
        ax.set_xlim(centers[0] - half_span, centers[0] + half_span)
        ax.set_ylim(centers[1] - half_span, centers[1] + half_span)
        ax.set_zlim(centers[2] - half_span, centers[2] + half_span)
        if hasattr(ax, "set_box_aspect"):
            ax.set_box_aspect((1, 1, 1))
        ax.set_xlabel("X [mm] (Outlet)")
        ax.set_ylabel("Y [mm]")
        ax.set_zlabel("Z [mm] (Inlet -> Bonnet)")
        ax.set_title(f"PSV 3D Montaj Gorunumu - {eff_letter} ({self.mesh['valve_type']})")
        ax.view_init(elev=prev_elev, azim=prev_azim)
        self.ax = ax
        self.canvas.draw()

    def set_view(self, elev, azim):
        if hasattr(self, "ax"):
            self.ax.view_init(elev=elev, azim=azim)
            self.canvas.draw()

    def save_png(self, file_path=None):
        path = file_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "3D Goruntuyu Kaydet", f"PSV_{self.orifice_letter}_3d.png",
                "PNG Files (*.png);;All Files (*)",
            )
        if path:
            try:
                self.figure.savefig(path, dpi=150, bbox_inches="tight")
                return path
            except Exception as exc:
                QMessageBox.critical(self, "Hata", f"PNG kaydedilemedi: {exc}")
        return None

    def closeEvent(self, event):
        if hasattr(self, "figure") and self.figure is not None:
            self.figure.clear()
        super().closeEvent(event)

    def save_stl(self, file_path=None):
        if not self.mesh:
            return None
        path = file_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "STL Dosyasi Kaydet", f"PSV_{self.orifice_letter}_{self.valve_type}.stl",
                "STL Files (*.stl);;All Files (*)",
            )
        if path:
            try:
                return export_stl(self.mesh, path)
            except Exception as exc:
                QMessageBox.critical(self, "Hata", f"STL kaydedilemedi: {exc}")
        return None

    def save_obj(self, file_path=None):
        if not self.mesh:
            return None
        path = file_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "OBJ Dosyasi Kaydet", f"PSV_{self.orifice_letter}_{self.valve_type}.obj",
                "OBJ Files (*.obj);;All Files (*)",
            )
        if path:
            try:
                return export_obj(self.mesh, path)
            except Exception as exc:
                QMessageBox.critical(self, "Hata", f"OBJ kaydedilemedi: {exc}")
        return None
