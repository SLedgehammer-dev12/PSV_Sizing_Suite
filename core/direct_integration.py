"""API 520 Part I Annex B — Direct Numerical Integration for real-gas / supercritical relief."""

from __future__ import annotations

import math
from typing import Any, Dict, Tuple, Union

import numpy as np

from .constants import KD_MAX, KD_MIN, KW_MAX, KW_MIN
from .thermo_props import COOLPROP_AVAILABLE, SUPPORTED_EOS, _build_coolprop_fluid_string
from .validation import ValidationError, validate_non_negative, validate_positive, validate_range
from .valve_selection import select_orifice

if COOLPROP_AVAILABLE:
    import CoolProp.CoolProp as CP

PA_PER_PSIA = 6894.757
KG_S_PER_LB_H = 0.45359237 / 3600.0
M2_PER_SQIN = 6.4516e-4


def _resolve_fluid_str(fluid: Union[str, Dict[str, float]], eos: str = "HEOS") -> Tuple[str, str, bool]:
    eos_upper = (eos or "HEOS").upper()
    if eos_upper not in SUPPORTED_EOS:
        raise ValidationError(f"Unsupported EOS {eos!r}; expected one of {SUPPORTED_EOS}")
    if isinstance(fluid, dict):
        if not fluid:
            raise ValidationError("Fluid composition must not be empty.")
        clean: Dict[str, float] = {}
        for k, v in fluid.items():
            if not math.isfinite(v) or v < 0:
                raise ValidationError(f"Composition fraction must be finite and non-negative (got {v} for {k}).")
            if v == 0.0:
                continue
            name = "Water" if k == "Water (Steam)" else k
            clean[name] = clean.get(name, 0.0) + float(v)
        tot = sum(clean.values())
        if not math.isfinite(tot) or tot <= 0:
            raise ValidationError("Composition sum must be positive.")
        norm = {k: v / tot for k, v in clean.items()}
        is_mix = len(norm) > 1
        return _build_coolprop_fluid_string(norm, eos=eos_upper), eos_upper, is_mix
    name = "Water" if fluid == "Water (Steam)" else str(fluid).strip()
    if not name:
        raise ValidationError("Fluid name must not be empty.")
    return (name if eos_upper == "HEOS" else f"{eos_upper}::{name}"), eos_upper, False


def _solve_t_isentropic_mixture(
    fluid_str: str,
    p_pa: float,
    s_target: float,
    t_guess: float,
) -> float:
    """Solve S(T, P) = s_target for a CoolProp mixture via damped Newton + bisection."""
    s_scale = max(abs(s_target), 1.0)
    t_min_bound = 50.0
    t_max_bound = max(t_guess * 2.5, 1500.0)

    t_solve = max(t_guess, t_min_bound)
    for _ in range(10):
        try:
            s_cur = float(CP.PropsSI("S", "T", t_solve, "P", p_pa, fluid_str))
        except Exception:
            break
        if abs(s_cur - s_target) / s_scale < 1e-4:
            return t_solve
        try:
            cp_cur = float(CP.PropsSI("Cpmass", "T", t_solve, "P", p_pa, fluid_str))
        except Exception:
            break
        if not math.isfinite(cp_cur) or cp_cur <= 0:
            break
        dt = (s_target - s_cur) * t_solve / max(cp_cur, 1.0)
        max_step = 0.25 * t_solve
        dt = max(-max_step, min(max_step, dt))
        t_next = max(t_solve + dt, t_min_bound)
        if abs(t_next - t_solve) < 1e-4:
            try:
                s_check = float(CP.PropsSI("S", "T", t_next, "P", p_pa, fluid_str))
                if abs(s_check - s_target) / s_scale < 1e-4:
                    return t_next
            except Exception:
                pass
            break
        t_solve = t_next

    # Bracketed bisection fallback: S(T, P) is monotonically increasing with T at fixed P
    def _s_of_t(t_val: float) -> float:
        return float(CP.PropsSI("S", "T", t_val, "P", p_pa, fluid_str))

    t_anchor = max(t_guess, t_min_bound)
    try:
        s_anchor = _s_of_t(t_anchor)
    except Exception:
        t_anchor = 300.0
        s_anchor = _s_of_t(t_anchor)

    if abs(s_anchor - s_target) / s_scale < 1e-4:
        return t_anchor

    if s_anchor > s_target:
        t_hi, s_hi = t_anchor, s_anchor
        t_lo = t_hi
        s_lo = s_hi
        for factor in (0.9, 0.8, 0.65, 0.5, 0.35, 0.25, 0.15):
            cand = max(t_anchor * factor, t_min_bound)
            try:
                s_cand = _s_of_t(cand)
                t_lo, s_lo = cand, s_cand
                if s_lo <= s_target:
                    break
            except Exception:
                continue
            if cand <= t_min_bound:
                break
        if s_lo > s_target:
            raise RuntimeError(f"Could not bracket lower temperature bound for S={s_target:.2f} at P={p_pa:.1f} Pa.")
    else:
        t_lo, s_lo = t_anchor, s_anchor
        t_hi, s_hi = t_lo, s_lo
        for factor in (1.1, 1.25, 1.5, 2.0, 2.5):
            cand = min(t_anchor * factor, t_max_bound)
            try:
                s_cand = _s_of_t(cand)
                t_hi, s_hi = cand, s_cand
                if s_hi >= s_target:
                    break
            except Exception:
                continue
        if s_hi < s_target:
            raise RuntimeError(f"Could not bracket upper temperature bound for S={s_target:.2f} at P={p_pa:.1f} Pa.")

    for _ in range(45):
        t_mid = 0.5 * (t_lo + t_hi)
        s_mid = _s_of_t(t_mid)
        if abs(s_mid - s_target) / s_scale < 1e-4:
            return t_mid
        if s_mid < s_target:
            t_lo = t_mid
        else:
            t_hi = t_mid
        if (t_hi - t_lo) < 1e-4:
            break

    t_final = 0.5 * (t_lo + t_hi)
    s_final = _s_of_t(t_final)
    if abs(s_final - s_target) / s_scale >= 1e-3:
        raise RuntimeError(
            f"Isentropic T-P mixture flash did not converge (|dS|/S={abs(s_final - s_target) / s_scale:.3e})."
        )
    return t_final


def calculate_direct_integration_area(
    fluid: Union[str, Dict[str, float]],
    w_lb_h: float,
    p1_psia: float,
    p2_psia: float,
    t1_rankine: float,
    kd: float = 0.975,
    kb: float = 1.0,
    kc: float = 1.0,
    num_valves: int = 1,
    eos: str = "HEOS",
    n_steps: int = 80,
) -> Dict[str, Any]:
    """
    Calculate required PRV orifice area using API 520 Part I Annex B
    isentropic numerical integration:

        G(P) = rho(P, s1) * sqrt( -2 * integral_{P1}^{P} v(p, s1) dp )
    """
    if not COOLPROP_AVAILABLE:
        raise RuntimeError("CoolProp is required for Annex B Direct Integration.")

    validate_positive(w_lb_h, "Mass Flow Rate (W)")
    validate_positive(p1_psia, "Relieving Pressure (P1)")
    validate_non_negative(p2_psia, "Back Pressure (P2)")
    if p2_psia >= p1_psia:
        raise ValidationError("Back Pressure (P2) must be less than Relieving Pressure (P1).")
    validate_positive(t1_rankine, "Temperature (Rankine)")
    validate_range(kd, "Discharge Coefficient (Kd)", KD_MIN, KD_MAX)
    validate_range(kb, "Back Pressure Factor (Kb)", KW_MIN, KW_MAX)
    validate_range(kc, "Combination Factor (Kc)", KD_MIN, KD_MAX)
    if num_valves < 1:
        raise ValidationError("num_valves must be >= 1")
    if n_steps < 20:
        raise ValidationError("n_steps must be >= 20")

    fluid_str, eos_used, is_mix = _resolve_fluid_str(fluid, eos=eos)

    p1_pa = p1_psia * PA_PER_PSIA
    p2_pa = max(p2_psia * PA_PER_PSIA, min(100.0, 0.01 * p1_pa))
    t1_k = t1_rankine * 5.0 / 9.0
    w_kg_s = w_lb_h * KG_S_PER_LB_H

    try:
        s1 = float(CP.PropsSI("S", "T", t1_k, "P", p1_pa, fluid_str))
        rho1 = float(CP.PropsSI("D", "T", t1_k, "P", p1_pa, fluid_str))
    except Exception as exc:
        if eos_used == "HEOS" and is_mix:
            fluid_str, eos_used, is_mix = _resolve_fluid_str(fluid, eos="PR")
            s1 = float(CP.PropsSI("S", "T", t1_k, "P", p1_pa, fluid_str))
            rho1 = float(CP.PropsSI("D", "T", t1_k, "P", p1_pa, fluid_str))
        else:
            raise ValueError(f"CoolProp stagnation state failed ({eos_used}): {exc}") from exc

    p_grid = np.linspace(p1_pa, p2_pa, n_steps)
    rho_list = [rho1]
    p_valid = [float(p_grid[0])]
    t_curr = t1_k
    truncated = False
    consecutive_failures = 0
    for i in range(1, n_steps):
        p_val = float(p_grid[i])
        try:
            if not is_mix:
                rho_val = float(CP.PropsSI("D", "P", p_val, "S", s1, fluid_str))
            else:
                t_curr = _solve_t_isentropic_mixture(fluid_str, p_val, s1, t_curr)
                rho_val = float(CP.PropsSI("D", "T", t_curr, "P", p_val, fluid_str))
            if not math.isfinite(rho_val) or rho_val <= 0:
                raise ValueError(f"CoolProp returned invalid density {rho_val!r}")
            rho_list.append(rho_val)
            p_valid.append(p_val)
            consecutive_failures = 0
        except Exception:
            consecutive_failures += 1
            if consecutive_failures >= 3 or i == (n_steps - 1):
                truncated = True
                break
            continue

    n_valid = len(rho_list)
    if n_valid < 2:
        raise ValueError("Direct integration failed to evaluate sufficient valid states.")
    g_arr = np.zeros(n_valid, dtype=float)
    integral_vdp = 0.0
    for i in range(1, n_valid):
        dp = p_valid[i - 1] - p_valid[i]
        v_prev = 1.0 / rho_list[i - 1]
        v_curr = 1.0 / rho_list[i]
        integral_vdp += 0.5 * (v_prev + v_curr) * dp
        g_arr[i] = rho_list[i] * np.sqrt(max(2.0 * integral_vdp, 0.0))

    idx_max = int(np.argmax(g_arr))
    g_max = float(g_arr[idx_max])
    if not math.isfinite(g_max) or g_max <= 0:
        raise ValueError("Direct integration resulted in invalid or zero mass flux.")
    if truncated and idx_max == (n_valid - 1):
        raise ValueError(
            "Direct integration terminated before reaching backpressure or finding a critical mass-flux peak."
        )

    p_crit_psia = float(p_valid[idx_max] / PA_PER_PSIA)
    flow_type = "CRITICAL" if idx_max < (n_valid - 1) else "SUBCRITICAL"

    a_req_m2 = w_kg_s / (g_max * kd * kb * kc)
    a_req_sqin_per_valve = (a_req_m2 / M2_PER_SQIN) / num_valves
    a_req_mm2_per_valve = a_req_sqin_per_valve * 645.16

    letter, selected_area = select_orifice(a_req_sqin_per_valve)
    loading_pct = (
        a_req_sqin_per_valve / selected_area * 100.0
        if (letter != "Multiple Valves Required" and isinstance(selected_area, (int, float)))
        else None
    )

    return {
        "Method": "API 520 Part I Annex B Direct Numerical Integration",
        "EOS_Used": eos_used,
        "Flow_Type": flow_type,
        "Critical_Pressure_psia": p_crit_psia,
        "Mass_Flux_G_kg_s_m2": g_max,
        "Required_Area_sqin": a_req_sqin_per_valve,
        "Required_Area_mm2": a_req_mm2_per_valve,
        "Selected_Orifice_Letter": letter,
        "Selected_Orifice_Area_sqin": selected_area,
        "Orifice_Loading_Pct": loading_pct,
        "Stagnation_Density_kg_m3": rho1,
        "Stagnation_Entropy_J_kgK": s1,
        "Truncated_At_Lower_Bound": truncated,
        "Kd": kd,
        "Kb": kb,
        "Kc": kc,
        "Num_Valves": num_valves,
    }


__all__ = ["calculate_direct_integration_area"]
