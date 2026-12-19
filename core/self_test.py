"""In-app IQ/OQ API 520 / API 521 automated benchmark verification suite."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, List

from .advanced_sizing import area_relief_2phase_subcooled, calculate_napier_steam_area
from .direct_integration import calculate_direct_integration_area
from .fire_scenarios import calculate_fire_unwetted_area, calculate_fire_wetted_load
from .gas_relief import calculate_gas_relief_area
from .liquid_relief import calculate_liquid_relief_area
from .piping import calculate_compressible_pipe_drop
from .reaction_force import calculate_gas_reaction_force
from .two_phase import calculate_two_phase_area, calculate_two_phase_flash_omega


def _eval_case(
    case_id: str,
    name: str,
    standard_ref: str,
    unit: str,
    expected: float,
    tolerance_pct: float,
    fn: Callable[[], float],
) -> Dict[str, Any]:
    try:
        computed = float(fn())
        rel_err = abs(computed - expected) / abs(expected) * 100.0 if expected != 0 else abs(computed)
        passed = rel_err <= tolerance_pct
        err_msg = ""
    except Exception as exc:
        computed = 0.0
        rel_err = 100.0
        passed = False
        err_msg = str(exc)

    return {
        "id": case_id,
        "name": name,
        "standard_ref": standard_ref,
        "unit": unit,
        "expected": round(expected, 5),
        "computed": round(computed, 5),
        "rel_error_pct": round(rel_err, 4),
        "tolerance_pct": tolerance_pct,
        "passed": passed,
        "error": err_msg,
    }


def run_benchmark_suite() -> Dict[str, Any]:
    """Execute deterministic API 520 / API 521 benchmark verification checks."""
    rho1_half = 1000.0
    rho9_half = rho1_half / (1.0 + 0.5 / 9.0)

    cases: List[Dict[str, Any]] = [
        _eval_case(
            "BM-01",
            "Gas Critical Relief Area",
            "API 520 Part I 5.6.3 Eq.(6)",
            "sq.in",
            5.38096,
            0.1,
            lambda: calculate_gas_relief_area(
                50000.0, 114.7, 14.7, 560.0, 0.95, 28.97, 1.4
            )["Required_Area_sqin"],
        ),
        _eval_case(
            "BM-02",
            "Gas Subcritical Relief Area",
            "API 520 Part I 5.6.4 Eq.(16)",
            "sq.in",
            1.45349,
            0.1,
            lambda: calculate_gas_relief_area(
                10000.0, 100.0, 80.0, 520.0, 0.95, 28.97, 1.4
            )["Required_Area_sqin"],
        ),
        _eval_case(
            "BM-03",
            "Liquid Certified Relief Area",
            "API 520 Part I 5.8 Eq.(32)",
            "sq.in",
            0.34845,
            0.1,
            lambda: calculate_liquid_relief_area(
                100.0, 150.0, 15.0, 1.0, 1.0
            )["Required_Area_Final_sqin"],
        ),
        _eval_case(
            "BM-04",
            "Viscous Liquid Kv Iteration",
            "API 520 Part I 5.8.1.3 Eq.(34)",
            "sq.in",
            0.70881,
            0.1,
            lambda: calculate_liquid_relief_area(
                200.0, 150.0, 15.0, 0.9, 500.0
            )["Required_Area_Final_sqin"],
        ),
        _eval_case(
            "BM-05",
            "Steam Napier (Kn + Ksh)",
            "API 520 Part I 5.7 Eq.(25)",
            "sq.in",
            0.60210,
            0.1,
            lambda: calculate_napier_steam_area(
                60000.0, 2500.0, 14.7, t_rankine=1459.67
            )["Required_Area_sqin"],
        ),
        _eval_case(
            "BM-06",
            "Two-Phase Omega Flashing",
            "API 520 Part I Annex C",
            "sq.in",
            1.85914,
            0.1,
            lambda: calculate_two_phase_area(
                50000.0, 200.0, 50.0, 0.05, 8.0
            )["Required_Area_sqin"],
        ),
        _eval_case(
            "BM-07",
            "Subcooled Flashing (ws = 0.5) Critical P",
            "API 520 Part I Annex C.2.3",
            "bara",
            10.0,
            0.1,
            lambda: area_relief_2phase_subcooled(
                100.0, 20.0, 1.0, 15.0, rho1_half, rho9_half
            )["Critical_Pressure_bara"],
        ),
        _eval_case(
            "BM-07B",
            "Subcooled Flashing (ws = 0.5) Area",
            "API 520 Part I Annex C.2.3",
            "mm2",
            69.81948,
            0.1,
            lambda: area_relief_2phase_subcooled(
                100.0, 20.0, 1.0, 15.0, rho1_half, rho9_half
            )["Required_Area_mm2"],
        ),
        _eval_case(
            "BM-08",
            "Fire Wetted Vapor Load",
            "API 521 4.4.13 Eq.(8)",
            "lb/h",
            10043.202,
            0.1,
            lambda: calculate_fire_wetted_load(100.0, 1.0, 150.0, adequate_drainage=False)[0],
        ),
        _eval_case(
            "BM-09",
            "Fire Unwetted Gas Area",
            "API 521 4.4.13.2.4 Eq.(9-11)",
            "sq.in",
            0.19364,
            0.1,
            lambda: calculate_fire_unwetted_area(200.0, 250.0, 600.0, 1100.0, 1.3)[0],
        ),
        _eval_case(
            "BM-10",
            "Gas Discharge Reaction Force",
            "API 520 Part II 5.8.2.1 Eq.(1)",
            "lbf",
            506.5785,
            0.1,
            lambda: calculate_gas_reaction_force(
                50000.0, 1.4, 660.0, 28.0, 14.7, 1.838
            )["Total_Reaction_Force_lbf"],
        ),
        _eval_case(
            "BM-11",
            "Annex B Direct Integration (Methane)",
            "API 520 Part I Annex B",
            "sq.in",
            0.08214,
            0.2,
            lambda: calculate_direct_integration_area(
                "Methane", 10000.0, 2000.0, 14.7, 600.0
            )["Required_Area_sqin"],
        ),
        _eval_case(
            "BM-12",
            "Two-Phase EOS Flash Omega (Propane)",
            "API 520 Part I Annex C (EOS Flash)",
            "-",
            5.65198,
            0.2,
            lambda: calculate_two_phase_flash_omega(
                "Propane", p0_psia=200.0, quality_0=0.0
            )["omega"],
        ),
        _eval_case(
            "BM-13",
            "Compressible Fanno Pipe Pressure Drop",
            "API 520 Part II §4.2.1 (Fanno, commercial steel e=0.0018 in)",
            "psi",
            0.28696,
            0.1,
            lambda: calculate_compressible_pipe_drop(
                10000.0, 200.0, 560.0, 28.97, 1.4, pipe_id_in=4.0, pipe_length_ft=50.0
            )["delta_p_psi"],
        ),
    ]

    passed_count = sum(1 for c in cases if c["passed"])
    total_count = len(cases)
    return {
        "total": total_count,
        "passed": passed_count,
        "failed": total_count - passed_count,
        "all_passed": passed_count == total_count,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cases": cases,
    }


__all__ = ["run_benchmark_suite"]
