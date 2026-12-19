"""
FastAPI application for PSV Sizing Suite.

Provides REST endpoints for all core engineering calculations.
"""
import os
import secrets
import sqlite3
import sys
from typing import Any, Dict, List, Literal, Optional, Union

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core import __version__
from core.direct_integration import calculate_direct_integration_area
from core.geometry_3d import build_psv_3d_mesh, export_obj_text, export_stl_bytes, mesh_to_json
from core.self_test import run_benchmark_suite
from core.storage import ProjectDatabase, default_db_path
from core.models import (
    LiquidReliefInput, GasReliefInput, TwoPhaseInput,
    FireWettedInput, FireUnwettedInput, ThermalExpansionInput,
    PipingInletInput, ConvertInput, TwoPhaseSubcooledInput,
)
from core.liquid_relief import calculate_liquid_relief_area
from core.gas_relief import calculate_gas_relief_area
from core.two_phase import (
    calculate_two_phase_area,
    calculate_omega_flashing,
    calculate_two_phase_flash_omega,
    calculate_two_phase_non_flashing_area,
    calculate_two_phase_close_boiling_area,
    calculate_two_phase_non_condensable_area,
)
from core.fire_scenarios import (
    calculate_fire_wetted_load,
    calculate_fire_unwetted_area,
    ENV_FACTORS,
)
from core.thermal_expansion import calculate_thermal_expansion_load
from core.valve_selection import select_orifice, API_ORIFICE_AREAS
from core.vendor_catalog import get_vendor_valves, get_family_data, catalog_quality_summary
from core.kb_coefficient import get_kb, select_kb_curve
from core.piping import (
    calculate_inlet_pressure_drop,
    calculate_compressible_pipe_drop,
    evaluate_inlet_rule,
)
from core.valve_types import calculate_pilot_gas_area, calculate_pilot_liquid_area
from core.units import convert, HAS_PINT
from core.constants import ATMOSPHERIC_PSIA
from core.validation import ValidationError
from core.engine import ReliefCase, size_relief_case, STANDARD_EDITION

app = FastAPI(
    title="PSV Sizing Suite API",
    description="Pressure Safety Valve sizing calculations per API 520/521",
    version=__version__,
)

_cors_origins = os.environ.get(
    "PSV_CORS_ORIGINS",
    "http://localhost:3000,http://localhost:8501,http://127.0.0.1:3000,http://127.0.0.1:8501",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _cors_origins.split(",") if o.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


@app.exception_handler(ValidationError)
async def validation_error_handler(request: Request, exc: ValidationError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


_api_key: Optional[str] = None


@app.middleware("http")
async def api_key_middleware(request: Request, call_next):
    """Optional API-key protection.

    When PSV_API_KEY is set, all endpoints except /health, /, and CORS
    preflight OPTIONS require the matching X-API-Key header.
    """
    configured_key = (_api_key if _api_key is not None else (os.environ.get("PSV_API_KEY") or "")).strip()
    if configured_key and request.method != "OPTIONS" and request.url.path not in ("/health", "/"):
        provided = request.headers.get("X-API-Key") or ""
        if not secrets.compare_digest(provided, configured_key):
            return JSONResponse(status_code=401, content={"detail": "Invalid or missing API key"})
    return await call_next(request)


# All request/response models are imported from core.models.
# Endpoint-specific aliases kept for backward compatibility.
LiquidReliefRequest = LiquidReliefInput
GasReliefRequest = GasReliefInput
TwoPhaseRequest = TwoPhaseInput
FireWettedRequest = FireWettedInput
FireUnwettedRequest = FireUnwettedInput
ThermalExpansionRequest = ThermalExpansionInput
PipingCheckRequest = PipingInletInput
ConvertRequest = ConvertInput
TwoPhaseSubcooledRequest = TwoPhaseSubcooledInput


# =============================================================================
# API Endpoints
# =============================================================================

@app.get("/")
async def root():
    return {
        "app": "PSV Sizing Suite API",
        "version": __version__,
        "standards": ["API 520 Part I", "API 521", "ASME Section VIII"],
        "units_backend": "pint" if HAS_PINT else "fallback",
        "endpoints": {
            "/api/v1/size": "Unified relief sizing engine",
            "/api/v1/liquid-relief": "Liquid relief sizing",
            "/api/v1/gas-relief": "Gas/vapor relief sizing",
            "/api/v1/direct-integration": "API 520 Annex B direct integration",
            "/api/v1/two-phase": "Two-phase (Omega method) sizing",
            "/api/v1/two-phase-subcooled": "Subcooled flashing (Annex C.2.3) sizing",
            "/api/v1/two-phase-non-flashing": "Non-flashing (frozen) two-phase sizing",
            "/api/v1/two-phase-close-boiling": "Close-boiling analytical Omega sizing",
            "/api/v1/two-phase-non-condensable": "Flashing with non-condensable gas sizing",
            "/api/v1/two-phase-flash": "EOS two-phase flash Omega helper",
            "/api/v1/fire-wetted": "Fire wetted relief sizing",
            "/api/v1/fire-unwetted": "Fire unwetted relief sizing",
            "/api/v1/thermal-expansion": "Thermal expansion relief sizing",
            "/api/v1/piping-check": "Inlet/outlet piping pressure drop check",
            "/api/v1/piping/compressible": "Compressible Fanno piping check",
            "/api/v1/geometry/3d/{letter}": "Parametric 3D PSV mesh (JSON/STL/OBJ)",
            "/api/v1/self-test": "Engineering benchmark verification suite",
            "/api/v1/projects": "SQLite project & tag database",
            "/api/v1/convert": "Unit conversion",
            "/api/v1/orifices": "List API orifice areas",
            "/api/v1/valves/{letter}": "Vendor valves for orifice letter",
            "/api/v1/kb-curve": "Kb back pressure correction curve",
        },
    }


@app.post("/api/v1/size")
def size_relief(case: ReliefCase):
    """Unified sizing endpoint: routes by service, valve type and
    certification and returns full method provenance."""
    try:
        return size_relief_case(case)
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/liquid-relief")
def liquid_relief(req: LiquidReliefRequest):
    try:
        if req.valve_type == "pilot":
            case = ReliefCase(
                service="liquid", q_gpm=req.q_gpm, g=req.g, p1_psia=req.p1_psia,
                p2_psia=req.p2_psia, mu_cp=req.mu_cp, kd=req.kd, kw=req.kw, kc=req.kc,
                num_valves=req.num_valves,
                valve_type="pilot", capacity_certified=req.capacity_certified,
                overpressure_pct=req.overpressure_pct,
                set_pressure_psig=req.set_pressure_psig,
            )
            return size_relief_case(case)
        return calculate_liquid_relief_area(
            q_gpm=req.q_gpm,
            p1_psia=req.p1_psia,
            p2_psia=req.p2_psia,
            g=req.g,
            mu_cp=req.mu_cp,
            kd=req.kd,
            kw=req.kw,
            kc=req.kc,
            num_valves=req.num_valves,
            overpressure_pct=req.overpressure_pct,
            valve_type=req.valve_type,
            set_pressure_psig=req.set_pressure_psig,
            capacity_certified=req.capacity_certified,
        )
    except ValidationError:
        raise
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/gas-relief")
def gas_relief(req: GasReliefRequest):
    try:
        if req.use_napier or req.is_steam:
            case = ReliefCase(
                service="steam", w_lb_h=req.w_lb_h, p1_psia=req.p1_psia,
                p2_psia=req.p2_psia, t_rankine=req.t_rankine,
                num_valves=req.num_valves, valve_type=req.valve_type,
                kc=req.kc, kd=req.kd, kb=req.kb,
                set_pressure_psig=req.set_pressure_psig,
                overpressure_pct=req.overpressure_pct,
            )
            return size_relief_case(case)
        if req.valve_type == "pilot":
            case = ReliefCase(
                service="gas", w_lb_h=req.w_lb_h, p1_psia=req.p1_psia,
                p2_psia=req.p2_psia, t_rankine=req.t_rankine, z=req.z,
                mw=req.mw, k=req.k, kc=req.kc, kd=req.kd, kb=req.kb,
                num_valves=req.num_valves, valve_type="pilot",
                set_pressure_psig=req.set_pressure_psig,
                overpressure_pct=req.overpressure_pct,
            )
            return size_relief_case(case)
        kb = req.kb
        if kb is None and req.set_pressure_psig:
            kb = get_kb(req.p2_psia, req.set_pressure_psig, req.valve_type, req.overpressure_pct)
        if kb is None:
            kb = 1.0
        return calculate_gas_relief_area(
            w_lb_h=req.w_lb_h,
            p1_psia=req.p1_psia,
            p2_psia=req.p2_psia,
            t_rankine=req.t_rankine,
            z=req.z,
            mw=req.mw,
            k=req.k,
            kd=req.kd,
            kb=kb,
            kc=req.kc,
            num_valves=req.num_valves,
        )
    except ValidationError:
        raise
    except (ValueError, ZeroDivisionError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/two-phase")
def two_phase(req: TwoPhaseRequest):
    try:
        if req.omega is None:
            omega = calculate_omega_flashing(req.v0_ft3_lb, req.v9_ft3_lb)
        else:
            omega = req.omega

        kb = req.kb
        if kb is None:
            if req.valve_type == "balanced_bellows" and req.set_pressure_psig:
                kb = get_kb(req.p_back_psia, req.set_pressure_psig,
                            "balanced_bellows", req.overpressure_pct)
            else:
                kb = 1.0

        return calculate_two_phase_area(
            w_lb_h=req.w_lb_h,
            p0_psia=req.p0_psia,
            p_back_psia=req.p_back_psia,
            v0_ft3_lb=req.v0_ft3_lb,
            omega=omega,
            kd=req.kd,
            kb=kb,
            kc=req.kc,
            num_valves=req.num_valves,
        )
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/two-phase-subcooled")
def two_phase_subcooled(req: TwoPhaseSubcooledRequest):
    """Subcooled-liquid flashing relief (API 520 Part I Annex C.2.3)."""
    try:
        case = ReliefCase(
            service="two_phase_subcooled", q_gpm=req.q_gpm,
            p1_psia=req.p1_psia, p2_psia=req.p2_psia,
            ps_psia=req.ps_psia, rho1_lb_ft3=req.rho1_lb_ft3,
            rho9_lb_ft3=req.rho9_lb_ft3, kd=req.kd, kb=req.kb,
            kc=req.kc, num_valves=req.num_valves,
            valve_type=req.valve_type,
        )
        return size_relief_case(case)
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class TwoPhaseNonFlashingRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    w_lb_h: float = Field(gt=0)
    p0_psia: float = Field(gt=0)
    p_back_psia: float = Field(ge=0)
    x0: float = Field(gt=0, le=1.0)
    rho_g0_lb_ft3: float = Field(gt=0)
    rho_l0_lb_ft3: float = Field(gt=0)
    k: float = Field(default=1.4, gt=1.0, le=2.5)
    kd: float = Field(default=0.85, ge=0.1, le=1.0)
    kb: float = Field(default=1.0, ge=0.1, le=1.0)
    kc: float = Field(default=1.0, ge=0.1, le=1.0)
    num_valves: int = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def _check_pressures(self):
        if self.p_back_psia >= self.p0_psia:
            raise ValueError("p_back_psia must be less than p0_psia")
        return self


class TwoPhaseCloseBoilingRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    w_lb_h: float = Field(gt=0)
    p0_psia: float = Field(gt=0)
    p_back_psia: float = Field(ge=0)
    t0_rankine: float = Field(gt=0)
    x0: float = Field(ge=0.0, lt=1.0)
    rho_v0_lb_ft3: float = Field(gt=0)
    rho_l0_lb_ft3: float = Field(gt=0)
    cp_l_btu_lb_r: float = Field(gt=0)
    h_vl0_btu_lb: float = Field(gt=0)
    kd: float = Field(default=0.85, ge=0.1, le=1.0)
    kb: float = Field(default=1.0, ge=0.1, le=1.0)
    kc: float = Field(default=1.0, ge=0.1, le=1.0)
    num_valves: int = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def _check_pressures(self):
        if self.p_back_psia >= self.p0_psia:
            raise ValueError("p_back_psia must be less than p0_psia")
        return self


class TwoPhaseNonCondensableRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    w_lb_h: float = Field(gt=0)
    p0_psia: float = Field(gt=0)
    p_back_psia: float = Field(ge=0)
    t0_rankine: float = Field(gt=0)
    x0: float = Field(gt=0.0, lt=1.0)
    rho_vg0_lb_ft3: float = Field(gt=0)
    rho_v0_lb_ft3: float = Field(gt=0)
    rho_l0_lb_ft3: float = Field(gt=0)
    cp_l_btu_lb_r: float = Field(gt=0)
    h_vl0_btu_lb: float = Field(gt=0)
    pv0_psia: float = Field(gt=0)
    pg0_psia: float = Field(gt=0)
    k: float = Field(default=1.4, gt=1.0, le=2.5)
    kd: float = Field(default=0.85, ge=0.1, le=1.0)
    kb: float = Field(default=1.0, ge=0.1, le=1.0)
    kc: float = Field(default=1.0, ge=0.1, le=1.0)
    num_valves: int = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def _check_pressures(self):
        if self.p_back_psia >= self.p0_psia:
            raise ValueError("p_back_psia must be less than p0_psia")
        return self


@app.post("/api/v1/two-phase-non-flashing")
def two_phase_non_flashing(req: TwoPhaseNonFlashingRequest):
    """Non-flashing (frozen) two-phase flow relief sizing (API 520 Annex C)."""
    try:
        return calculate_two_phase_non_flashing_area(
            w_lb_h=req.w_lb_h,
            p0_psia=req.p0_psia,
            p_back_psia=req.p_back_psia,
            x0=req.x0,
            rho_g0_lb_ft3=req.rho_g0_lb_ft3,
            rho_l0_lb_ft3=req.rho_l0_lb_ft3,
            k=req.k,
            kd=req.kd,
            kb=req.kb,
            kc=req.kc,
            num_valves=req.num_valves,
        )
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/two-phase-close-boiling")
def two_phase_close_boiling(req: TwoPhaseCloseBoilingRequest):
    """Analytical Omega close-boiling two-phase relief sizing (API 520 Annex C)."""
    try:
        return calculate_two_phase_close_boiling_area(
            w_lb_h=req.w_lb_h,
            p0_psia=req.p0_psia,
            p_back_psia=req.p_back_psia,
            t0_rankine=req.t0_rankine,
            x0=req.x0,
            rho_v0_lb_ft3=req.rho_v0_lb_ft3,
            rho_l0_lb_ft3=req.rho_l0_lb_ft3,
            cp_l_btu_lb_r=req.cp_l_btu_lb_r,
            h_vl0_btu_lb=req.h_vl0_btu_lb,
            kd=req.kd,
            kb=req.kb,
            kc=req.kc,
            num_valves=req.num_valves,
        )
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/two-phase-non-condensable")
def two_phase_non_condensable(req: TwoPhaseNonCondensableRequest):
    """Flashing liquid with non-condensable gas relief sizing (API 520 Annex C.2.2)."""
    try:
        return calculate_two_phase_non_condensable_area(
            w_lb_h=req.w_lb_h,
            p0_psia=req.p0_psia,
            p_back_psia=req.p_back_psia,
            t0_rankine=req.t0_rankine,
            x0=req.x0,
            rho_vg0_lb_ft3=req.rho_vg0_lb_ft3,
            rho_v0_lb_ft3=req.rho_v0_lb_ft3,
            rho_l0_lb_ft3=req.rho_l0_lb_ft3,
            cp_l_btu_lb_r=req.cp_l_btu_lb_r,
            h_vl0_btu_lb=req.h_vl0_btu_lb,
            pv0_psia=req.pv0_psia,
            pg0_psia=req.pg0_psia,
            k=req.k,
            kd=req.kd,
            kb=req.kb,
            kc=req.kc,
            num_valves=req.num_valves,
        )
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/fire-wetted")
def fire_wetted(req: FireWettedRequest):
    try:
        w_lb_h, q_btu_h = calculate_fire_wetted_load(
            a_wetted_sqft=req.a_wetted_sqft,
            f_factor=req.f_factor,
            heat_of_vap_btu_lb=req.heat_of_vap_btu_lb,
            adequate_drainage=req.adequate_drainage,
        )

        if req.valve_type == "pilot":
            gas_res = calculate_pilot_gas_area(
                w_lb_h=w_lb_h,
                p1_psia=req.p1_psia,
                p2_psia=req.p2_psia,
                t_rankine=req.t_rankine,
                z=req.z,
                mw=req.mw,
                k=req.k,
                kb=req.kb,
            )
        else:
            if req.kb is not None:
                kb_eff = req.kb
            elif req.valve_type == "balanced_bellows":
                p1_gauge = max(req.p1_psia - ATMOSPHERIC_PSIA, 0.0)
                set_psig = p1_gauge / 1.21  # API 521 fire case: 21% overpressure
                kb_eff = get_kb(req.p2_psia, set_psig, req.valve_type, 21.0, ATMOSPHERIC_PSIA)
            else:
                kb_eff = 1.0
            gas_res = calculate_gas_relief_area(
                w_lb_h=w_lb_h,
                p1_psia=req.p1_psia,
                p2_psia=req.p2_psia,
                t_rankine=req.t_rankine,
                z=req.z,
                mw=req.mw,
                k=req.k,
                kb=kb_eff,
            )
        gas_res['valve_type'] = req.valve_type
        gas_res['Relief_Load_lb_h'] = w_lb_h
        gas_res['Heat_Absorption_Btu_h'] = q_btu_h
        return gas_res
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/fire-unwetted")
def fire_unwetted(req: FireUnwettedRequest):
    try:
        a_req, f_prime = calculate_fire_unwetted_area(
            a_exposed_sqft=req.a_exposed_sqft,
            p1_psia=req.p1_psia,
            t_gas_rankine=req.t_gas_rankine,
            t_wall_rankine=req.t_wall_rankine,
            k=req.k,
            kd=req.kd,
        )
        letter, selected_area = select_orifice(a_req)
        return {
            'F_Prime': f_prime,
            'Required_Area_sqin': a_req,
            'Selected_Orifice_Letter': letter,
            'Selected_Orifice_Area_sqin': selected_area,
        }
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/thermal-expansion")
def thermal_expansion(req: ThermalExpansionRequest):
    try:
        q_gpm = calculate_thermal_expansion_load(
            b_expansion_coeff=req.b_expansion_coeff,
            h_heat_transfer_btu_h=req.h_heat_transfer_btu_h,
            g_specific_gravity=req.g_specific_gravity,
            c_specific_heat=req.c_specific_heat,
        )
        if req.valve_type == "pilot":
            res = calculate_pilot_liquid_area(
                q_gpm=q_gpm,
                p1_psia=req.p1_psia,
                p2_psia=req.p2_psia,
                g=req.g_specific_gravity,
                mu_cp=req.mu_cp,
                num_valves=req.num_valves,
            )
        else:
            res = calculate_liquid_relief_area(
                q_gpm=q_gpm,
                p1_psia=req.p1_psia,
                p2_psia=req.p2_psia,
                g=req.g_specific_gravity,
                mu_cp=req.mu_cp,
                num_valves=req.num_valves,
                valve_type=req.valve_type,
                capacity_certified=req.capacity_certified,
            )
        res['Relief_Load_gpm'] = q_gpm
        return res
    except ValidationError:
        raise
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/piping-check")
def piping_check(req: PipingCheckRequest):
    try:
        inlet = calculate_inlet_pressure_drop(
            flow_gpm=req.flow_gpm,
            flow_rate_lb_h=req.flow_rate_lb_h,
            fluid_density_lb_ft3=req.fluid_density_lb_ft3,
            viscosity_cp=req.viscosity_cp,
            pipe_id_in=req.pipe_id_in,
            pipe_length_ft=req.pipe_length_ft,
            fittings_90deg=req.fittings_90deg,
            fittings_45deg=req.fittings_45deg,
            gate_valves=req.gate_valves,
            roughness_in=req.roughness_in,
        )
        rule = evaluate_inlet_rule(
            inlet["delta_p_psi"],
            req.set_pressure_psig,
            req.valve_type,
            remote_sensing=req.remote_sensing,
        )
        return {
            **inlet,
            "api_520_rule_pass": rule["passes"],
            "delta_p_pct_of_set": rule["delta_p_pct"],
            "limit_pct": rule["limit_pct"],
            "inlet_status": rule["status"],
            "inlet_note": rule["message"],
        }
    except ValidationError:
        raise
    except (ValueError, TypeError, ZeroDivisionError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/orifices")
async def list_orifices():
    return {
        "standard": "API 526 / API 520",
        "orifices": [{"letter": k, "area_sqin": v} for k, v in API_ORIFICE_AREAS.items()],
    }


@app.get("/api/v1/valves/{api_letter}")
def get_valves(
    api_letter: str,
    valve_type: Optional[str] = None,
    set_pressure_pa: Optional[float] = None,
    required_area_mm2: Optional[float] = None,
    include_screening: bool = True,
    service: Literal["gas", "liquid"] = "gas",
):
    letter = api_letter.upper()
    valves = get_vendor_valves(
        letter,
        valve_type=valve_type,
        set_pressure_pa=set_pressure_pa,
        required_area_mm2=required_area_mm2,
        include_screening=include_screening,
        service=service,
    )
    if not valves:
        raise HTTPException(status_code=404, detail=f"No valves found for orifice {api_letter}")
    return {
        "api_letter": letter,
        "count": len(valves),
        "quality_summary": catalog_quality_summary(),
        "manufacturer_sourced": get_family_data(letter),
        "valves": valves,
    }


@app.get("/api/v1/kb-curve")
def kb_curve(valve_type: Literal["conventional", "balanced_bellows", "pilot"] = "balanced_bellows", overpressure: float = 10.0):
    if valve_type in ("conventional", "pilot"):
        return {"valve_type": valve_type, "kb": 1.0}
    curve, basis = select_kb_curve(overpressure)
    return {
        "valve_type": valve_type,
        "overpressure_pct": overpressure,
        "overpressure_basis_pct": basis,
        "curve": curve,
    }


@app.post("/api/v1/convert")
def unit_convert(req: ConvertRequest):
    try:
        result = convert(req.value, req.from_unit, req.to_unit)
        return {"value": req.value, "from": req.from_unit, "to": req.to_unit, "result": result}
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/env-factors")
def env_factors():
    return ENV_FACTORS


# -----------------------------------------------------------------------------
# Project & Custom Vendor Database Endpoints (SQLite)
# -----------------------------------------------------------------------------
_db_cache: Dict[str, ProjectDatabase] = {}


def _get_db() -> ProjectDatabase:
    path = str(default_db_path())
    db = _db_cache.get(path)
    if db is None:
        db = ProjectDatabase(path)
        _db_cache[path] = db
    return db


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=4096)
    engineer: str = Field(default="", max_length=256)


class PsvTagCreateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    tag_number: str = Field(min_length=1, max_length=256)
    equipment_id: str = Field(default="", max_length=256)
    service_type: str = Field(default="gas", max_length=64)
    notes: str = Field(default="", max_length=4096)


class SizingCaseCreateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    service: str = Field(min_length=1, max_length=64)
    valve_type: str = Field(default="conventional", max_length=64)
    inputs: Dict[str, Any] = Field(default_factory=dict)
    results: Dict[str, Any] = Field(default_factory=dict)
    meta: Dict[str, Any] = Field(default_factory=dict)
    selected_vendor: Optional[Dict[str, Any]] = None
    verification_status: str = Field(default="preliminary-verified", max_length=64)


class CustomValveCreateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    manufacturer: str = Field(min_length=1, max_length=256)
    model_code: str = Field(min_length=1, max_length=256)
    api526_equivalent: str = Field(min_length=1, max_length=32)
    design_type: str = Field(min_length=1, max_length=128)
    effective_area_mm2: float = Field(gt=0)
    certified_kd_gas: Optional[float] = Field(default=None, gt=0, le=1.0)
    certified_kd_liquid: Optional[float] = Field(default=None, gt=0, le=1.0)
    set_pressure_max_pa: Optional[float] = Field(default=None, gt=0)
    inlet_outlet_size_in: str = Field(default="", max_length=128)
    body_material: str = Field(default="", max_length=128)
    notes: str = Field(default="", max_length=4096)


@app.get("/api/v1/projects")
def list_projects():
    return {"projects": _get_db().list_projects()}


@app.post("/api/v1/projects")
def create_project(req: ProjectCreateRequest):
    try:
        db = _get_db()
        pid = db.create_project(req.name, req.description, req.engineer)
        return db.get_project(pid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sqlite3.Error:
        raise HTTPException(status_code=400, detail="Database error while creating project")


@app.delete("/api/v1/projects/{project_id}")
def delete_project(project_id: int):
    if not _get_db().delete_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True, "project_id": project_id}


@app.get("/api/v1/projects/{project_id}/tags")
def list_project_tags(project_id: int):
    db = _get_db()
    if not db.get_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"tags": db.list_psv_tags(project_id)}


@app.post("/api/v1/projects/{project_id}/tags")
def create_project_tag(project_id: int, req: PsvTagCreateRequest):
    db = _get_db()
    if not db.get_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        tid = db.create_psv_tag(
            project_id, req.tag_number, req.equipment_id, req.service_type, req.notes
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sqlite3.Error:
        raise HTTPException(status_code=500, detail="Database error while creating PSV tag")
    return {"id": tid, "project_id": project_id, "tag_number": req.tag_number}


@app.get("/api/v1/tags/{tag_id}/cases")
def list_tag_cases(tag_id: int):
    return {"cases": _get_db().list_sizing_cases(tag_id)}


@app.post("/api/v1/tags/{tag_id}/cases")
def save_tag_case(tag_id: int, req: SizingCaseCreateRequest):
    try:
        cid = _get_db().save_sizing_case(
            psv_tag_id=tag_id,
            service=req.service,
            valve_type=req.valve_type,
            inputs=req.inputs,
            results=req.results,
            meta=req.meta,
            selected_vendor=req.selected_vendor,
            verification_status=req.verification_status,
        )
        return {"id": cid, "psv_tag_id": tag_id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sqlite3.Error:
        raise HTTPException(status_code=400, detail="Invalid PSV tag reference or database constraint")


@app.get("/api/v1/custom-valves")
def list_custom_valves(api_letter: Optional[str] = None):
    return {"valves": _get_db().list_custom_valves(api_letter=api_letter)}


@app.post("/api/v1/custom-valves")
def add_custom_valve(req: CustomValveCreateRequest):
    try:
        vid = _get_db().add_custom_valve(
            manufacturer=req.manufacturer,
            model_code=req.model_code,
            api526_equivalent=req.api526_equivalent,
            design_type=req.design_type,
            effective_area_mm2=req.effective_area_mm2,
            certified_kd_gas=req.certified_kd_gas,
            certified_kd_liquid=req.certified_kd_liquid,
            set_pressure_max_pa=req.set_pressure_max_pa,
            inlet_outlet_size_in=req.inlet_outlet_size_in,
            body_material=req.body_material,
            notes=req.notes,
        )
        return {"id": vid}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sqlite3.Error:
        raise HTTPException(status_code=400, detail="Invalid custom valve definition or database constraint")


@app.delete("/api/v1/custom-valves/{valve_id}")
def delete_custom_valve(valve_id: int):
    if not _get_db().delete_custom_valve(valve_id):
        raise HTTPException(status_code=404, detail="Custom valve not found")
    return {"deleted": True, "valve_id": valve_id}


@app.get("/api/v1/geometry/3d/{orifice_letter}")
def get_psv_3d_geometry(
    orifice_letter: str,
    valve_type: Literal["conventional", "balanced_bellows", "pilot"] = "conventional",
    cutaway: bool = False,
    format: Literal["json", "stl", "obj"] = "json",
):
    letter = orifice_letter.upper()
    if letter not in API_ORIFICE_AREAS:
        raise HTTPException(status_code=422, detail=f"Invalid API 526 orifice letter: {orifice_letter}")
    mesh = build_psv_3d_mesh(orifice_letter=letter, valve_type=valve_type, cutaway=cutaway)
    fmt = format.lower()
    if fmt == "stl":
        return Response(
            content=export_stl_bytes(mesh),
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="PSV_{mesh["orifice_letter"]}_{valve_type}.stl"'},
        )
    if fmt == "obj":
        return Response(
            content=export_obj_text(mesh),
            media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="PSV_{mesh["orifice_letter"]}_{valve_type}.obj"'},
        )
    return mesh_to_json(mesh)


class CompressiblePipeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    w_lb_h: float = Field(gt=0)
    p_in_psia: float = Field(gt=0)
    t_rankine: float = Field(gt=0)
    mw: float = Field(gt=0)
    k: float = Field(gt=1.0)
    pipe_id_in: float = Field(gt=0)
    pipe_length_ft: float = Field(ge=0)
    z: float = Field(default=1.0, gt=0)
    viscosity_cp: float = Field(default=0.015, gt=0)
    fittings_90deg: int = Field(default=0, ge=0)
    fittings_45deg: int = Field(default=0, ge=0)
    gate_valves: int = Field(default=0, ge=0)
    roughness_in: float = Field(default=0.0018, ge=0)
    entrance_k: float = Field(default=0.5, ge=0)
    set_pressure_psig: Optional[float] = Field(default=None, gt=0)


@app.post("/api/v1/piping/compressible")
def api_compressible_pipe(req: CompressiblePipeRequest):
    try:
        res = calculate_compressible_pipe_drop(
            w_lb_h=req.w_lb_h,
            p_in_psia=req.p_in_psia,
            t_rankine=req.t_rankine,
            mw=req.mw,
            k=req.k,
            pipe_id_in=req.pipe_id_in,
            pipe_length_ft=req.pipe_length_ft,
            z=req.z,
            viscosity_cp=req.viscosity_cp,
            fittings_90deg=req.fittings_90deg,
            fittings_45deg=req.fittings_45deg,
            gate_valves=req.gate_valves,
            roughness_in=req.roughness_in,
            entrance_k=req.entrance_k,
        )
        if req.set_pressure_psig is not None:
            res["inlet_rule"] = evaluate_inlet_rule(res["delta_p_psi"], req.set_pressure_psig)
        return res
    except ValidationError:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/self-test")
def api_self_test():
    return run_benchmark_suite()


class DirectIntegrationRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    fluid: Union[str, Dict[str, float]]
    w_lb_h: float = Field(gt=0)
    p1_psia: float = Field(gt=0)
    p2_psia: float = Field(ge=0)
    t1_rankine: float = Field(gt=0)
    kd: float = Field(default=0.975, ge=0.1, le=1.0)
    kb: float = Field(default=1.0, ge=0.1, le=1.0)
    kc: float = Field(default=1.0, ge=0.1, le=1.0)
    num_valves: int = Field(default=1, ge=1, le=100)
    eos: Literal["HEOS", "PR", "SRK"] = "HEOS"

    @model_validator(mode="after")
    def _check_pressures(self):
        if self.p2_psia >= self.p1_psia:
            raise ValueError("p2_psia must be less than p1_psia")
        return self


class TwoPhaseFlashRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    fluid: Union[str, Dict[str, float]]
    p0_psia: float = Field(gt=0)
    t0_rankine: Optional[float] = Field(default=None, gt=0)
    quality_0: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    eos: Literal["HEOS", "PR", "SRK"] = "HEOS"


@app.post("/api/v1/direct-integration")
def api_direct_integration(req: DirectIntegrationRequest):
    try:
        return calculate_direct_integration_area(
            fluid=req.fluid,
            w_lb_h=req.w_lb_h,
            p1_psia=req.p1_psia,
            p2_psia=req.p2_psia,
            t1_rankine=req.t1_rankine,
            kd=req.kd,
            kb=req.kb,
            kc=req.kc,
            num_valves=req.num_valves,
            eos=req.eos,
        )
    except ValidationError:
        raise
    except (ValueError, RuntimeError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/v1/two-phase-flash")
def api_two_phase_flash(req: TwoPhaseFlashRequest):
    try:
        return calculate_two_phase_flash_omega(
            fluid=req.fluid,
            p0_psia=req.p0_psia,
            t0_rankine=req.t0_rankine,
            quality_0=req.quality_0,
            eos=req.eos,
        )
    except ValidationError:
        raise
    except (ValueError, RuntimeError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/health")
async def health():
    return {"status": "healthy", "units_backend": "pint" if HAS_PINT else "fallback"}


if __name__ == "__main__":
    import uvicorn
    host = os.environ.get("PSV_API_HOST", "127.0.0.1")
    port = int(os.environ.get("PSV_API_PORT", "8000"))
    api_key = (_api_key if _api_key is not None else (os.environ.get("PSV_API_KEY") or "")).strip()
    allow_unauth = os.environ.get("PSV_ALLOW_UNAUTHENTICATED", "") == "1"
    if host not in ("127.0.0.1", "localhost", "::1") and not api_key and not allow_unauth:
        raise RuntimeError(
            "PSV_API_KEY must be set when binding to a non-loopback address "
            "(or explicitly set PSV_ALLOW_UNAUTHENTICATED=1 for local dev)."
        )
    uvicorn.run(app, host=host, port=port)
