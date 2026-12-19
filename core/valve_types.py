"""
Pilot-operated pressure relief valve sizing (API 520 Part I Section 7).

Pilot-operated valves have distinct Kd values:
- Gas/Vapor: Kd = 0.99
- Liquid: Kd = 0.80
- Two-phase: Kd = 0.85

Also, pilot valves can operate closer to set pressure and
have lower blowdown (typically 3-5% vs 7-15% for conventional).
"""
import math
from typing import Dict, Optional, Union
from .valve_selection import select_orifice
from .constants import (
    LIQUID_FORMULA_CONSTANT, GAS_SUBCRITICAL_CONSTANT, KV_REYNOLDS_MIN,
    KD_MIN, KD_MAX, KW_MIN, KW_MAX,
)
from .validation import ValidationError, validate_gas_inputs, validate_liquid_inputs, validate_range


# API 520 Table 13 — Pilot-operated discharge coefficients
KD_GAS = 0.99
KD_LIQUID = 0.80
KD_TWO_PHASE = 0.85


def calculate_pilot_gas_area(
    w_lb_h: float,
    p1_psia: float,
    p2_psia: float,
    t_rankine: float,
    z: float,
    mw: float,
    k: float,
    kc: float = 1.0,
    kb: Optional[float] = None,
    set_pressure_psig: Optional[float] = None,
    num_valves: int = 1,
    overpressure_pct: float = 10.0,
    kd: float = KD_GAS,
) -> Dict[str, Union[float, str]]:
    """
    Calculate required orifice area for a pilot-operated gas relief valve.

    Uses Kd = 0.99 per API 520 Section 7 (unless overridden by certified Kd).
    Pilot-operated capacity is essentially independent of backpressure, so
    Kb = 1.0 unless the caller supplies an explicit engineering override.
    In particular the subcritical equation (F2 form) already accounts for
    backpressure and takes no Kb term — mirroring the conventional-valve
    treatment in ``core.gas_relief``.
    """
    from .gas_relief import calculate_c_coefficient, calculate_f2_coefficient

    validate_gas_inputs(w_lb_h, p1_psia, p2_psia, t_rankine, z, mw, k, kd=kd)
    validate_range(kc, "Combination Factor (Kc)", KD_MIN, KD_MAX)
    kb_eff = 1.0 if kb is None else kb
    validate_range(kb_eff, "Back Pressure Factor (Kb)", KW_MIN, KW_MAX)
    if num_valves < 1:
        raise ValidationError("num_valves must be >= 1")

    p_cf = p1_psia * ((2.0 / (k + 1.0)) ** (k / (k - 1.0)))
    flow_type = "CRITICAL" if p2_psia <= p_cf else "SUBCRITICAL"

    c = None
    f2 = None
    if flow_type == "CRITICAL":
        c = calculate_c_coefficient(k)
        term_sqrt = math.sqrt((z * t_rankine) / mw)
        a_req = (w_lb_h / (c * kd * p1_psia * kb_eff * kc)) * term_sqrt
    else:
        # Subcritical gas relief per API 520 Part I Eq 16:
        # Kb does NOT appear because F2 directly accounts for backpressure
        r = p2_psia / p1_psia
        f2 = calculate_f2_coefficient(k, r)
        if f2 <= 0:
            raise ValidationError("F2 coefficient must be positive (P2/P1 too close to 1.0)")
        term_sqrt = math.sqrt((z * t_rankine) / (mw * p1_psia * (p1_psia - p2_psia)))
        a_req = (w_lb_h / (GAS_SUBCRITICAL_CONSTANT * f2 * kd * kc)) * term_sqrt

    a_req_per_valve = a_req / num_valves
    letter, selected_area = select_orifice(a_req_per_valve)
    loading_pct = (
        a_req_per_valve / selected_area * 100.0
        if (letter != 'Multiple Valves Required' and isinstance(selected_area, (int, float)) and selected_area > 0)
        else None
    )

    return {
        'Flow_Type': flow_type,
        'Critical_Pressure_psia': p_cf,
        'C_Coefficient': c,
        'F2_Coefficient': f2,
        'Kd': kd,
        'Kb': kb_eff,
        'Kc': kc,
        'Required_Area_sqin': a_req_per_valve,
        'Selected_Orifice_Letter': letter,
        'Selected_Orifice_Area_sqin': selected_area,
        'Orifice_Loading_Pct': loading_pct,
        'Num_Valves': num_valves,
    }


def calculate_pilot_liquid_area(
    q_gpm: float,
    p1_psia: float,
    p2_psia: float,
    g: float,
    mu_cp: float,
    kw: float = 1.0,
    num_valves: int = 1,
    kc: float = 1.0,
    kd: float = KD_LIQUID,
) -> Dict[str, Union[float, str]]:
    """
    Calculate required orifice area for a pilot-operated liquid relief valve.
    
    Uses Kd = 0.80 per API 520 Section 7 (unless overridden by certified Kd).
    """
    from .liquid_relief import calculate_reynolds, viscosity_correction_factor, select_orifice as _select

    validate_liquid_inputs(q_gpm, p1_psia, p2_psia, g, mu_cp, kd=kd, kw=kw)
    validate_range(kc, "Combination Factor (Kc)", KD_MIN, KD_MAX)
    if num_valves < 1:
        raise ValidationError("num_valves must be >= 1")

    delta_p = p1_psia - p2_psia

    a_req_no_visc = (q_gpm / (LIQUID_FORMULA_CONSTANT * kd * kw * kc * 1.0)) * math.sqrt(g / delta_p)
    a_req_no_visc_per_valve = a_req_no_visc / num_valves

    letter, selected_area = _select(a_req_no_visc_per_valve)

    if isinstance(selected_area, float):
        re = calculate_reynolds(q_gpm / num_valves, g, mu_cp, selected_area)
        kv, kv_basis = viscosity_correction_factor(re, mu_cp)
        a_req_final = (q_gpm / (LIQUID_FORMULA_CONSTANT * kd * kw * kc * kv)) * math.sqrt(g / delta_p)
        a_req_final_per_valve = a_req_final / num_valves
        final_letter, final_selected_area = _select(a_req_final_per_valve)

        converged = False
        for _ in range(10):
            if isinstance(final_selected_area, float):
                prev_area = a_req_final_per_valve
                re = calculate_reynolds(q_gpm / num_valves, g, mu_cp, final_selected_area)
                kv, kv_basis = viscosity_correction_factor(re, mu_cp)
                a_req_final = (q_gpm / (LIQUID_FORMULA_CONSTANT * kd * kw * kc * kv)) * math.sqrt(g / delta_p)
                a_req_final_per_valve = a_req_final / num_valves
                new_letter, new_selected_area = _select(a_req_final_per_valve)
                if new_letter == 'Multiple Valves Required':
                    is_converged = abs(a_req_final_per_valve - prev_area) / max(prev_area, 1e-12) < 1e-4
                else:
                    is_converged = (new_letter == final_letter)
                if is_converged:
                    final_letter, final_selected_area = new_letter, new_selected_area
                    converged = True
                    break
                final_letter, final_selected_area = new_letter, new_selected_area
    else:
        kv = 1.0
        kv_basis = "Kv = 1.0 (viscosity <= 100 cP per 5.8.1.3)"
        re = float('inf')
        a_req_final = a_req_no_visc
        a_req_final_per_valve = a_req_no_visc_per_valve
        final_letter = letter
        final_selected_area = selected_area
        converged = True

    loading_pct = (
        a_req_final_per_valve / final_selected_area * 100.0
        if (final_letter != 'Multiple Valves Required' and isinstance(final_selected_area, (int, float)) and final_selected_area > 0)
        else None
    )

    return {
        'Required_Area_No_Visc_sqin': a_req_no_visc_per_valve,
        'Kd': kd,
        'Kc': kc,
        'Kw': kw,
        'Kp': 1.0,
        'Overpressure_Pct': 10.0,
        'Valve_Type': 'pilot',
        'Method': 'certified',
        'Reynolds_Number': re,
        'Kv': kv,
        'Kv_Basis': kv_basis,
        'Re_Below_80': re < KV_REYNOLDS_MIN,
        'Required_Area_sqin': a_req_final_per_valve,
        'Required_Area_Final_sqin': a_req_final_per_valve,
        'Selected_Orifice_Letter': final_letter,
        'Selected_Orifice_Area_sqin': final_selected_area,
        'Orifice_Loading_Pct': loading_pct,
        'Num_Valves': num_valves,
        'Orifice_Iteration_Converged': converged,
    }


__all__ = [
    "calculate_pilot_gas_area",
    "calculate_pilot_liquid_area",
    "KD_GAS",
    "KD_LIQUID",
    "KD_TWO_PHASE",
]