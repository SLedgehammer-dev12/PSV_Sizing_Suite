"""SQLite project, PSV tag, sizing-case revision, and custom vendor database."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .validation import validate_finite, validate_positive

SCHEMA_VERSION = 1
EXPORT_SCHEMA_VERSION = "2.5"
MAX_IMPORT_BYTES = 10 * 1024 * 1024


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_db_path() -> str:
    return os.environ.get("PSV_DB_FILE") or os.path.join(
        os.path.expanduser("~"), ".psv_sizing_suite", "projects.db"
    )


class ProjectDatabase:
    """Thread-safe SQLite storage for PSV sizing projects and custom catalogs."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or default_db_path()
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(self.db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()
        if os.name == "posix" and os.path.exists(self.db_path):
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    @contextmanager
    def _connect(self, immediate: bool = False):
        conn = sqlite3.connect(
            self.db_path,
            timeout=15.0,
            isolation_level=None if immediate else "",
        )
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            if immediate:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    engineer TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS psv_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    tag_number TEXT NOT NULL,
                    equipment_id TEXT DEFAULT '',
                    service_type TEXT DEFAULT 'gas',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, tag_number)
                );

                CREATE TABLE IF NOT EXISTS sizing_cases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    psv_tag_id INTEGER NOT NULL REFERENCES psv_tags(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL,
                    service TEXT NOT NULL,
                    valve_type TEXT NOT NULL,
                    inputs_json TEXT NOT NULL,
                    results_json TEXT NOT NULL,
                    meta_json TEXT NOT NULL,
                    selected_vendor_json TEXT,
                    verification_status TEXT DEFAULT 'preliminary-verified',
                    created_at TEXT NOT NULL,
                    UNIQUE(psv_tag_id, revision)
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_sizing_cases_tag_rev
                ON sizing_cases(psv_tag_id, revision);

                CREATE TABLE IF NOT EXISTS custom_vendor_valves (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    manufacturer TEXT NOT NULL,
                    model_code TEXT NOT NULL,
                    api526_equivalent TEXT NOT NULL,
                    design_type TEXT NOT NULL,
                    effective_area_mm2 REAL NOT NULL,
                    certified_kd_gas REAL,
                    certified_kd_liquid REAL,
                    set_pressure_max_pa REAL,
                    inlet_outlet_size_in TEXT DEFAULT '',
                    body_material TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------
    def create_project(self, name: str, description: str = "", engineer: str = "") -> int:
        if not name or not name.strip():
            raise ValueError("Project name must not be empty.")
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO projects (name, description, engineer, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (name.strip(), description, engineer, now, now),
            )
            return int(cur.lastrowid)

    def list_projects(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_project(self, project_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return dict(row) if row else None

    def update_project(
        self,
        project_id: int,
        name: Optional[str] = None,
        description: Optional[str] = None,
        engineer: Optional[str] = None,
    ) -> bool:
        existing = self.get_project(project_id)
        if not existing:
            return False
        new_name = name.strip() if name is not None else existing["name"]
        if not new_name:
            raise ValueError("Project name must not be empty.")
        new_desc = description if description is not None else existing["description"]
        new_eng = engineer if engineer is not None else existing["engineer"]
        with self._connect() as conn:
            conn.execute(
                "UPDATE projects SET name = ?, description = ?, engineer = ?, updated_at = ? WHERE id = ?",
                (new_name, new_desc, new_eng, _utc_now(), project_id),
            )
        return True

    def delete_project(self, project_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # PSV Tags
    # ------------------------------------------------------------------
    def create_psv_tag(
        self,
        project_id: int,
        tag_number: str,
        equipment_id: str = "",
        service_type: str = "gas",
        notes: str = "",
    ) -> int:
        if not tag_number or not tag_number.strip():
            raise ValueError("PSV tag number must not be empty.")
        now = _utc_now()
        try:
            with self._lock, self._connect(immediate=True) as conn:
                cur = conn.execute(
                    "INSERT INTO psv_tags (project_id, tag_number, equipment_id, service_type, notes, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (project_id, tag_number.strip(), equipment_id, service_type, notes, now, now),
                )
                conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_id))
                return int(cur.lastrowid)
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate or invalid PSV tag {tag_number!r} in project {project_id}.") from exc

    def list_psv_tags(self, project_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM psv_tags WHERE project_id = ? ORDER BY tag_number ASC, id ASC",
                (project_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_psv_tag(self, tag_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM psv_tags WHERE id = ?", (tag_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Sizing Cases (versioned revisions per PSV tag)
    # ------------------------------------------------------------------
    @staticmethod
    def _deserialize_case(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["inputs"] = json.loads(item.pop("inputs_json"))
        item["results"] = json.loads(item.pop("results_json"))
        item["meta"] = json.loads(item.pop("meta_json"))
        vendor_raw = item.pop("selected_vendor_json")
        item["selected_vendor"] = json.loads(vendor_raw) if vendor_raw else None
        return item

    def save_sizing_case(
        self,
        psv_tag_id: int,
        service: str,
        valve_type: str,
        inputs: Dict[str, Any],
        results: Dict[str, Any],
        meta: Optional[Dict[str, Any]] = None,
        selected_vendor: Optional[Dict[str, Any]] = None,
        verification_status: str = "preliminary-verified",
    ) -> int:
        now = _utc_now()
        with self._lock, self._connect(immediate=True) as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(revision), 0) AS max_rev FROM sizing_cases WHERE psv_tag_id = ?",
                (psv_tag_id,),
            ).fetchone()
            next_rev = int(row["max_rev"]) + 1
            cur = conn.execute(
                "INSERT INTO sizing_cases "
                "(psv_tag_id, revision, service, valve_type, inputs_json, results_json, meta_json, selected_vendor_json, verification_status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    psv_tag_id,
                    next_rev,
                    service,
                    valve_type,
                    json.dumps(inputs, default=str),
                    json.dumps(results, default=str),
                    json.dumps(meta or {}, default=str),
                    json.dumps(selected_vendor, default=str) if selected_vendor is not None else None,
                    verification_status,
                    now,
                ),
            )
            conn.execute("UPDATE psv_tags SET updated_at = ? WHERE id = ?", (now, psv_tag_id))
            return int(cur.lastrowid)

    def list_sizing_cases(self, psv_tag_id: int) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sizing_cases WHERE psv_tag_id = ? ORDER BY revision DESC, id DESC",
                (psv_tag_id,),
            ).fetchall()
            return [self._deserialize_case(r) for r in rows]

    def get_latest_case(self, psv_tag_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sizing_cases WHERE psv_tag_id = ? ORDER BY revision DESC, id DESC LIMIT 1",
                (psv_tag_id,),
            ).fetchone()
            return self._deserialize_case(row) if row else None

    # ------------------------------------------------------------------
    # Custom Vendor Valves
    # ------------------------------------------------------------------
    def add_custom_valve(
        self,
        manufacturer: str,
        model_code: str,
        api526_equivalent: str,
        design_type: str,
        effective_area_mm2: float,
        certified_kd_gas: Optional[float] = None,
        certified_kd_liquid: Optional[float] = None,
        set_pressure_max_pa: Optional[float] = None,
        inlet_outlet_size_in: str = "",
        body_material: str = "",
        notes: str = "",
    ) -> int:
        validate_positive(float(effective_area_mm2), "effective_area_mm2")
        if certified_kd_gas is not None:
            validate_finite(float(certified_kd_gas), "certified_kd_gas")
        if certified_kd_liquid is not None:
            validate_finite(float(certified_kd_liquid), "certified_kd_liquid")
        if set_pressure_max_pa is not None:
            validate_finite(float(set_pressure_max_pa), "set_pressure_max_pa")
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO custom_vendor_valves "
                "(manufacturer, model_code, api526_equivalent, design_type, effective_area_mm2, "
                "certified_kd_gas, certified_kd_liquid, set_pressure_max_pa, inlet_outlet_size_in, "
                "body_material, notes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    manufacturer,
                    model_code,
                    api526_equivalent.upper(),
                    design_type,
                    float(effective_area_mm2),
                    certified_kd_gas,
                    certified_kd_liquid,
                    set_pressure_max_pa,
                    inlet_outlet_size_in,
                    body_material,
                    notes,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def list_custom_valves(self, api_letter: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if api_letter:
                rows = conn.execute(
                    "SELECT * FROM custom_vendor_valves WHERE api526_equivalent = ? ORDER BY id DESC",
                    (api_letter.upper(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM custom_vendor_valves ORDER BY id DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def delete_custom_valve(self, valve_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_vendor_valves WHERE id = ?", (valve_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Atomic Project JSON Export / Import
    # ------------------------------------------------------------------
    def export_project_json(self, project_id: int, file_path: str) -> str:
        project = self.get_project(project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found.")

        tags_out = []
        for tag in self.list_psv_tags(project_id):
            cases = self.list_sizing_cases(tag["id"])
            tags_out.append({
                "tag_number": tag["tag_number"],
                "equipment_id": tag["equipment_id"],
                "service_type": tag["service_type"],
                "notes": tag["notes"],
                "cases": [
                    {
                        "revision": c["revision"],
                        "service": c["service"],
                        "valve_type": c["valve_type"],
                        "inputs": c["inputs"],
                        "results": c["results"],
                        "meta": c["meta"],
                        "selected_vendor": c["selected_vendor"],
                        "verification_status": c["verification_status"],
                        "created_at": c["created_at"],
                    }
                    for c in sorted(cases, key=lambda x: x["revision"])
                ],
            })

        payload = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "exported_at": _utc_now(),
            "project": {
                "name": project["name"],
                "description": project["description"],
                "engineer": project["engineer"],
            },
            "psv_tags": tags_out,
        }

        target_dir = os.path.dirname(os.path.abspath(file_path)) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=target_dir, prefix=".psvproj_", suffix=".tmp",
                delete=False, encoding="utf-8",
            ) as f:
                tmp_path = f.name
                json.dump(payload, f, indent=2, ensure_ascii=False)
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
        return file_path

    def import_project_json(self, file_path: str) -> int:
        if os.path.getsize(file_path) > MAX_IMPORT_BYTES:
            raise ValueError(f"Project JSON exceeds maximum size limit ({MAX_IMPORT_BYTES} bytes).")
        with open(file_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, dict) or "project" not in payload or not isinstance(payload["project"], dict):
            raise ValueError("Invalid project JSON format.")
        proj_meta = payload["project"]
        name = str(proj_meta.get("name", "")).strip()
        if not name:
            raise ValueError("Project JSON is missing project.name.")
        tags_list = payload.get("psv_tags", [])
        if not isinstance(tags_list, list):
            raise ValueError("Project JSON psv_tags must be a list.")

        now = _utc_now()
        try:
            with self._lock, self._connect(immediate=True) as conn:
                cur = conn.execute(
                    "INSERT INTO projects (name, description, engineer, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        name,
                        str(proj_meta.get("description", "")),
                        str(proj_meta.get("engineer", "")),
                        now,
                        now,
                    ),
                )
                project_id = int(cur.lastrowid)

                for tag in tags_list:
                    if not isinstance(tag, dict):
                        raise ValueError("Each psv_tags item must be a JSON object.")
                    tag_num = str(tag.get("tag_number", "")).strip()
                    if not tag_num:
                        raise ValueError("PSV tag entry missing tag_number.")
                    cases_list = tag.get("cases", [])
                    if not isinstance(cases_list, list):
                        raise ValueError(f"Cases for PSV tag {tag_num!r} must be a list.")
                    t_cur = conn.execute(
                        "INSERT INTO psv_tags (project_id, tag_number, equipment_id, service_type, notes, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            project_id,
                            tag_num,
                            str(tag.get("equipment_id", "")),
                            str(tag.get("service_type", "gas")),
                            str(tag.get("notes", "")),
                            now,
                            now,
                        ),
                    )
                    tag_id = int(t_cur.lastrowid)
                    for idx, case in enumerate(cases_list, start=1):
                        if not isinstance(case, dict):
                            raise ValueError(f"Case entry for PSV tag {tag_num!r} must be a JSON object.")
                        rev = int(case.get("revision", idx))
                        conn.execute(
                            "INSERT INTO sizing_cases "
                            "(psv_tag_id, revision, service, valve_type, inputs_json, results_json, meta_json, selected_vendor_json, verification_status, created_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (
                                tag_id,
                                rev,
                                str(case.get("service", tag.get("service_type", "gas"))),
                                str(case.get("valve_type", "conventional")),
                                json.dumps(case.get("inputs", {}), default=str),
                                json.dumps(case.get("results", {}), default=str),
                                json.dumps(case.get("meta", {}), default=str),
                                json.dumps(case["selected_vendor"], default=str) if case.get("selected_vendor") is not None else None,
                                str(case.get("verification_status", "preliminary-verified")),
                                str(case.get("created_at", now)),
                            ),
                        )
                return project_id
        except sqlite3.IntegrityError as exc:
            raise ValueError("Duplicate PSV tag number or case revision in imported project JSON.") from exc


__all__ = ["ProjectDatabase", "SCHEMA_VERSION", "EXPORT_SCHEMA_VERSION", "default_db_path"]
