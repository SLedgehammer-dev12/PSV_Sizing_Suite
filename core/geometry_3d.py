"""Parametric 3D PSV & nozzle assembly mesh generator and STL/OBJ/JSON exporters."""

from __future__ import annotations

import math
import os
import struct
import tempfile
from typing import Any, Dict, List, Tuple

import numpy as np

from .constants import SQIN_TO_MM2
from .valve_selection import API_ORIFICE_AREAS

# API 526 nominal dimensions aligned with core/valve_selection.py API_526_DESIGNATIONS:
# (inlet_dn_mm, outlet_dn_mm, center_to_inlet_mm, center_to_outlet_mm)
API_526_FLANGE_DIMS: Dict[str, Tuple[float, float, float, float]] = {
    "D": (25.0, 50.0, 105.0, 114.0),     # 1 D 2
    "E": (25.0, 50.0, 105.0, 114.0),     # 1 E 2
    "F": (40.0, 50.0, 124.0, 121.0),     # 1.5 F 2
    "G": (40.0, 80.0, 124.0, 124.0),     # 1.5 G 3
    "H": (40.0, 80.0, 130.0, 124.0),     # 1.5 H 3
    "J": (50.0, 80.0, 137.0, 124.0),     # 2 J 3
    "K": (80.0, 100.0, 156.0, 162.0),    # 3 K 4
    "L": (80.0, 100.0, 156.0, 165.0),    # 3 L 4
    "M": (100.0, 150.0, 178.0, 184.0),   # 4 M 6
    "N": (100.0, 150.0, 197.0, 210.0),   # 4 N 6
    "P": (100.0, 150.0, 181.0, 229.0),   # 4 P 6
    "Q": (150.0, 200.0, 240.0, 241.0),   # 6 Q 8
    "R": (150.0, 200.0, 240.0, 241.0),   # 6 R 8
    "T": (200.0, 250.0, 276.0, 279.0),   # 8 T 10
}

# ASME B16.5 Class 150 flange (outer_diameter_mm, thickness_mm) by nominal DN [mm]
ASME_B165_CLASS150_DIMS: Dict[float, Tuple[float, float]] = {
    25.0: (108.0, 14.3),
    40.0: (127.0, 17.5),
    50.0: (152.0, 19.1),
    80.0: (191.0, 23.9),
    100.0: (229.0, 23.9),
    150.0: (279.0, 25.4),
    200.0: (343.0, 28.6),
    250.0: (406.0, 30.2),
}


def _orthonormal_basis(axis: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    norm = float(np.linalg.norm(axis))
    if norm <= 1e-12:
        raise ValueError("Cylinder axis length must be positive.")
    w = axis / norm
    if abs(w[2]) > 0.9:
        # Vertical (Z-aligned) parts: u = +X, v = +Y so cutaway t in (0, 1.5*pi)
        # removes t in (1.5*pi, 2*pi) -> (+X, -Y) front-right quadrant.
        u = np.array([1.0, 0.0, 0.0])
        v = np.array([0.0, 1.0, 0.0])
        return u, v, w
    if abs(w[0]) > 0.9:
        # Horizontal (X-aligned) outlet nozzle: u = -Y, v = +Z so cutaway
        # removes (-Y, +Z) front-top quadrant aligned with isometric/front views.
        u = np.array([0.0, 0.0, 1.0])
        v = np.array([0.0, 1.0, 0.0])
        return u, v, w
    ref = np.array([1.0, 0.0, 0.0])
    u = np.cross(w, ref)
    u /= np.linalg.norm(u)
    v = np.cross(w, u)
    return u, v, w


def _cylinder_mesh(
    p0: Tuple[float, float, float],
    p1: Tuple[float, float, float],
    r0: float,
    r1: float,
    segments: int = 24,
    cutaway: bool = False,
    cap_ends: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Generate a triangle mesh for a frustum/cylinder between p0 and p1."""
    if int(segments) < 3:
        raise ValueError(f"segments must be >= 3 (got {segments}).")
    a0 = np.asarray(p0, dtype=float)
    a1 = np.asarray(p1, dtype=float)
    u, v, _ = _orthonormal_basis(a1 - a0)

    if cutaway:
        # Leave front-right quadrant (+X, -Y) open for vertical parts and
        # front-top (-Y, +Z) open for horizontal X-aligned outlet nozzle.
        angles = np.linspace(0.0, 1.5 * np.pi, segments + 1)
    else:
        angles = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)

    n = len(angles)
    ring0 = np.array([a0 + r0 * (np.cos(t) * u + np.sin(t) * v) for t in angles])
    ring1 = np.array([a1 + r1 * (np.cos(t) * u + np.sin(t) * v) for t in angles])

    verts: List[np.ndarray] = [ring0, ring1]
    faces: List[List[int]] = []

    pair_count = n - 1 if cutaway else n
    for i in range(pair_count):
        j = (i + 1) % n
        faces.append([i, j, n + j])
        faces.append([i, n + j, n + i])

    if cap_ends and not cutaway:
        c0_idx = 2 * n
        c1_idx = 2 * n + 1
        verts.append(a0.reshape(1, 3))
        verts.append(a1.reshape(1, 3))
        for i in range(n):
            j = (i + 1) % n
            faces.append([c0_idx, j, i])
            faces.append([c1_idx, n + i, n + j])

    return np.vstack(verts), np.asarray(faces, dtype=np.int32)


def build_psv_3d_mesh(
    orifice_letter: str = "G",
    valve_type: str = "conventional",
    cutaway: bool = False,
    segments: int = 24,
) -> Dict[str, Any]:
    """Build a parametric 3D PSV & flange assembly mesh for an API 526 orifice."""
    if int(segments) < 3:
        raise ValueError(f"segments must be >= 3 (got {segments}).")
    letter = (orifice_letter or "G").upper()
    if letter not in API_526_FLANGE_DIMS:
        letter = "G"
    vtype = (valve_type or "conventional").lower()

    inlet_dn, outlet_dn, h_in, l_out = API_526_FLANGE_DIMS[letter]
    in_od, in_ft = ASME_B165_CLASS150_DIMS.get(inlet_dn, (inlet_dn * 2.2, max(16.0, inlet_dn * 0.22)))
    out_od, out_ft = ASME_B165_CLASS150_DIMS.get(outlet_dn, (outlet_dn * 1.8, max(18.0, outlet_dn * 0.16)))
    r_in = inlet_dn * 0.55
    r_out = outlet_dn * 0.55
    r_in_flange = in_od * 0.5
    r_out_flange = out_od * 0.5
    flange_t = in_ft
    out_flange_t = out_ft
    body_r = min(max(r_in, r_out) * 1.25, h_in * 0.72)

    # True API 520 orifice bore radius from effective area
    orifice_area_mm2 = API_ORIFICE_AREAS.get(letter, 0.503) * SQIN_TO_MM2
    r_orifice = math.sqrt(orifice_area_mm2 / math.pi)
    r_disc = min(max(r_orifice * 1.25, r_orifice + 2.0), r_in * 0.92)

    parts_spec = [
        ("inlet_flange", "#34495e", (0.0, 0.0, -h_in), (0.0, 0.0, -h_in + flange_t), r_in_flange, r_in_flange, False),
        ("inlet_nozzle", "#5d6d7e", (0.0, 0.0, -h_in + flange_t), (0.0, 0.0, -body_r * 0.35), r_in, r_in, cutaway),
        ("valve_body", "#7f8c8d", (0.0, 0.0, -body_r * 0.55), (0.0, 0.0, body_r * 0.75), body_r, body_r * 0.92, cutaway),
        ("disc_and_orifice", "#d4ac0d", (0.0, 0.0, -body_r * 0.35), (0.0, 0.0, body_r * 0.15), r_disc, r_orifice, False),
        ("outlet_nozzle", "#5d6d7e", (body_r * 0.7, 0.0, 0.0), (l_out - out_flange_t, 0.0, 0.0), r_out, r_out, cutaway),
        ("outlet_flange", "#34495e", (l_out - out_flange_t, 0.0, 0.0), (l_out, 0.0, 0.0), r_out_flange, r_out_flange, False),
    ]

    if vtype == "balanced_bellows":
        bonnet_h = h_in * 1.55
        parts_spec.append(("bonnet_bellows", "#2980b9", (0.0, 0.0, body_r * 0.75), (0.0, 0.0, bonnet_h), body_r * 0.75, body_r * 0.58, cutaway))
        parts_spec.append(("cap", "#2c3e50", (0.0, 0.0, bonnet_h), (0.0, 0.0, bonnet_h + flange_t * 1.6), body_r * 0.45, body_r * 0.35, False))
    elif vtype == "pilot":
        dome_h = body_r * 1.35
        pilot_r = max(r_in * 0.42, 8.0)
        pilot_x = -(body_r + pilot_r * 0.85)
        parts_spec.append(("pilot_dome", "#16a085", (0.0, 0.0, body_r * 0.75), (0.0, 0.0, dome_h), body_r * 0.72, body_r * 0.48, False))
        parts_spec.append(("pilot_control_block", "#1abc9c", (pilot_x, 0.0, body_r * 0.1), (pilot_x, 0.0, dome_h * 0.95), pilot_r, pilot_r, False))
        # Structural manifold / sensing tube connecting pilot block to valve body
        parts_spec.append(("pilot_sensing_manifold", "#148f77", (pilot_x, 0.0, body_r * 0.45), (-body_r * 0.85, 0.0, body_r * 0.45), pilot_r * 0.38, pilot_r * 0.38, False))
    else:
        bonnet_h = h_in * 1.35
        parts_spec.append(("bonnet_spring", "#2e86c1", (0.0, 0.0, body_r * 0.75), (0.0, 0.0, bonnet_h), body_r * 0.68, body_r * 0.46, cutaway))
        parts_spec.append(("cap", "#2c3e50", (0.0, 0.0, bonnet_h), (0.0, 0.0, bonnet_h + flange_t * 1.4), body_r * 0.38, body_r * 0.30, False))

    parts: List[Dict[str, Any]] = []
    total_tris = 0
    for name, color, p0, p1, r0, r1, part_cut in parts_spec:
        verts, faces = _cylinder_mesh(p0, p1, r0, r1, segments=segments, cutaway=part_cut)
        total_tris += int(len(faces))
        parts.append({
            "name": name,
            "color": color,
            "vertices": verts,
            "faces": faces,
        })

    return {
        "orifice_letter": letter,
        "valve_type": vtype,
        "cutaway": bool(cutaway),
        "dimensions_mm": {
            "inlet_dn_mm": inlet_dn,
            "outlet_dn_mm": outlet_dn,
            "center_to_inlet_mm": h_in,
            "center_to_outlet_mm": l_out,
        },
        "parts": parts,
        "triangle_count": total_tris,
    }


def export_stl_bytes(mesh: Dict[str, Any]) -> bytes:
    """Serialize a 3D PSV mesh dict to binary STL bytes."""
    total_tris = sum(len(p["faces"]) for p in mesh["parts"])
    header = f"PSV Sizing Suite 3D Orifice {mesh['orifice_letter']} ({mesh['valve_type']})".encode("ascii", errors="ignore")
    header = header.ljust(80, b"\x00")[:80]
    chunks = [header, struct.pack("<I", total_tris)]

    for part in mesh["parts"]:
        verts = part["vertices"]
        for tri in part["faces"]:
            v0, v1, v2 = verts[tri[0]], verts[tri[1]], verts[tri[2]]
            normal = np.cross(v1 - v0, v2 - v0)
            n_len = float(np.linalg.norm(normal))
            if n_len > 1e-12:
                normal = normal / n_len
            else:
                normal = np.zeros(3, dtype=float)
            chunks.append(
                struct.pack(
                    "<3f3f3f3fH",
                    float(normal[0]), float(normal[1]), float(normal[2]),
                    float(v0[0]), float(v0[1]), float(v0[2]),
                    float(v1[0]), float(v1[1]), float(v1[2]),
                    float(v2[0]), float(v2[1]), float(v2[2]),
                    0,
                )
            )
    return b"".join(chunks)


def export_stl(mesh: Dict[str, Any], file_path: str) -> str:
    data = export_stl_bytes(mesh)
    _atomic_write(file_path, data, binary=True)
    return file_path


def export_obj_text(mesh: Dict[str, Any]) -> str:
    """Serialize a 3D PSV mesh dict to Wavefront OBJ text."""
    lines = [
        f"# PSV Sizing Suite 3D Model - Orifice {mesh['orifice_letter']} ({mesh['valve_type']})"
    ]
    vertex_offset = 1
    for part in mesh["parts"]:
        lines.append(f"o {part['name']}")
        verts = part["vertices"]
        for v in verts:
            lines.append(f"v {v[0]:.4f} {v[1]:.4f} {v[2]:.4f}")
        for f in part["faces"]:
            lines.append(f"f {int(f[0]) + vertex_offset} {int(f[1]) + vertex_offset} {int(f[2]) + vertex_offset}")
        vertex_offset += len(verts)
    return "\n".join(lines) + "\n"


def export_obj(mesh: Dict[str, Any], file_path: str) -> str:
    text = export_obj_text(mesh)
    _atomic_write(file_path, text.encode("utf-8"), binary=True)
    return file_path


def mesh_to_json(mesh: Dict[str, Any]) -> Dict[str, Any]:
    """Convert numpy arrays in a mesh dict into JSON-serializable Python lists."""
    return {
        "orifice_letter": mesh["orifice_letter"],
        "valve_type": mesh["valve_type"],
        "cutaway": mesh["cutaway"],
        "dimensions_mm": mesh["dimensions_mm"],
        "triangle_count": mesh["triangle_count"],
        "parts": [
            {
                "name": p["name"],
                "color": p["color"],
                "vertices": np.round(p["vertices"], 4).tolist(),
                "faces": p["faces"].tolist(),
            }
            for p in mesh["parts"]
        ],
    }


def _atomic_write(file_path: str, data: bytes, binary: bool = True) -> None:
    target_dir = os.path.dirname(os.path.abspath(file_path)) or "."
    os.makedirs(target_dir, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb" if binary else "w",
            dir=target_dir,
            prefix=".psv3d_",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = f.name
            f.write(data)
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


__all__ = [
    "API_526_FLANGE_DIMS",
    "build_psv_3d_mesh",
    "export_stl_bytes",
    "export_stl",
    "export_obj_text",
    "export_obj",
    "mesh_to_json",
]
