import math
from typing import Any, Dict, Optional, Union
from .valve_selection import select_orifice
from .validation import (
    ValidationError,
    validate_finite,
    validate_non_negative,
    validate_positive,
    validate_range,
    validate_two_phase_inputs,
)
from .constants import (
    OMEGA_MULTIPLIER, TWO_PHASE_CRITICAL_CONSTANT, TWO_PHASE_AREA_CONSTANT, M3KG_TO_FT3LB,
    KD_MIN, KD_MAX, KW_MIN, KW_MAX,
)
from .thermo_props import COOLPROP_AVAILABLE, SUPPORTED_EOS, _build_coolprop_fluid_string

OMEGA_THERMO_USC = 144.0 / 778.169  # psi*ft3 / (Btu*lbm), API 520 Annex C factor (~0.18505)

if COOLPROP_AVAILABLE:
    import CoolProp.CoolProp as CP


def calculate_omega_flashing(v0, v9):
    if v0 <= 0:
        raise ValueError("Specific volume at inlet (v0) must be positive.")
    omega = OMEGA_MULTIPLIER * ((v9 / v0) - 1.0)
    if omega < 0:
        raise ValueError(
            "Flashing omega must be non-negative (requires v9 >= v0); v9 < v0 "
            "is not a flashing service — consult the vendor."
        )
    return omega


def calculate_critical_pressure_ratio(omega):
    """
    API 520 Part I 10th Ed. (2020) Annex C, Eq. (C.15) — Critical pressure
    ratio (ηc) for two-phase flow. Single unified correlation for all ω > 0.
    """
    if omega <= 0:
        return 1.0

    base = 1.0 + (1.0446 - 0.0093431 * math.sqrt(omega)) * omega ** (-0.56261)
    if base <= 0:
        return 0.9999
    power = -0.70356 + 0.014685 * math.log(omega)
    return min(base ** power, 0.9999)


def calculate_two_phase_area(w_lb_h, p0_psia, p_back_psia, v0_ft3_lb, omega, kd=0.85, kb=1.0, kc=1.0, num_valves=1):
    """
    Calculate required area for two-phase flow (Omega method) using API 520.

    w_lb_h: Mass flow rate in lb/h
    p0_psia: Stagnation relieving pressure in psia
    p_back_psia: Back pressure in psia
    v0_ft3_lb: Specific volume at inlet in ft3/lb
    omega: Compressibility parameter
    """
    validate_two_phase_inputs(w_lb_h, p0_psia, p_back_psia, v0_ft3_lb, omega, kd, kb=kb, kc=kc)
    if num_valves < 1:
        raise ValueError("num_valves must be >= 1")

    eta_c = calculate_critical_pressure_ratio(omega)
    p_critical_psia = eta_c * p0_psia

    flow_type = "CRITICAL" if p_back_psia <= p_critical_psia else "SUBCRITICAL"

    if flow_type == "CRITICAL":
        g_flux = TWO_PHASE_CRITICAL_CONSTANT * eta_c * math.sqrt(p0_psia / (v0_ft3_lb * omega))
    else:
        eta = p_back_psia / p0_psia
        # API 520 Annex C subcritical mass flux (no 1/sqrt(omega) factor here).
        term_sqrt1 = math.sqrt(p0_psia / v0_ft3_lb)

        inner = -2.0 * (omega * math.log(eta) + (omega - 1.0) * (1.0 - eta))
        if inner < 0:
            raise ValueError(
                f"Subcritical two-phase flow calculation failed: negative discriminant "
                f"(omega={omega:.3f}, eta={eta:.3f}). The back pressure may be too close to "
                f"the relieving pressure or the omega parameter may be invalid."
            )

        term_sqrt2 = math.sqrt(inner)
        denominator = (omega / eta) + 1.0 - omega
        if denominator <= 0:
            raise ValueError("Subcritical two-phase flow calculation failed: denominator is zero or negative.")

        g_flux = (TWO_PHASE_CRITICAL_CONSTANT * term_sqrt1 * term_sqrt2) / denominator

    if g_flux <= 0:
        raise ValueError("Mass flux calculation resulted in zero or negative value.")

    a_req = w_lb_h / (TWO_PHASE_AREA_CONSTANT * g_flux * kd * kb * kc)

    a_req_per_valve = a_req / num_valves

    letter, selected_area = select_orifice(a_req_per_valve)
    loading_pct = (a_req_per_valve / selected_area * 100.0
                   if (letter != 'Multiple Valves Required' and isinstance(selected_area, (int, float))) else None)

    return {
        'Omega': omega,
        'Critical_Pressure_Ratio_hc': eta_c,
        'Critical_Pressure_psia': p_critical_psia,
        'Flow_Type': flow_type,
        'Mass_Flux_G_lb_s_ft2': g_flux,
        'Required_Area_sqin': a_req_per_valve,
        'Selected_Orifice_Letter': letter,
        'Selected_Orifice_Area_sqin': selected_area,
        'Orifice_Loading_Pct': loading_pct,
        'Kd': kd,
        'Num_Valves': num_valves
    }


def calculate_two_phase_flash_omega(
    fluid: Union[str, Dict[str, float]],
    p0_psia: float,
    t0_rankine: Optional[float] = None,
    quality_0: Optional[float] = None,
    eos: str = "HEOS",
) -> Dict[str, Any]:
    """
    Compute inlet specific volume v0, isentropic 90%-pressure flash specific
    volume v9, and API 520 Annex C Omega parameter via CoolProp EOS flash.
    """
    if not COOLPROP_AVAILABLE:
        raise RuntimeError("CoolProp is required for automatic two-phase EOS flash.")
    if not (math.isfinite(p0_psia) and p0_psia > 0):
        raise ValueError("Relieving pressure p0_psia must be finite and positive.")

    from .direct_integration import _resolve_fluid_str, _solve_t_isentropic_mixture

    fluid_str, eos_used, is_mix = _resolve_fluid_str(fluid, eos=eos)

    p0_pa = p0_psia * 6894.757
    p9_pa = 0.9 * p0_pa

    def _stagnation(f_str: str):
        if quality_0 is not None:
            if not (math.isfinite(quality_0) and 0.0 <= quality_0 <= 1.0):
                raise ValueError("quality_0 must be between 0.0 and 1.0.")
            r0 = float(CP.PropsSI("D", "P", p0_pa, "Q", quality_0, f_str))
            s_val = float(CP.PropsSI("S", "P", p0_pa, "Q", quality_0, f_str))
            t_val = float(CP.PropsSI("T", "P", p0_pa, "Q", quality_0, f_str))
            return r0, s_val, t_val
        if t0_rankine is not None:
            if not (math.isfinite(t0_rankine) and t0_rankine > 0):
                raise ValueError("t0_rankine must be finite and positive.")
            t_val = t0_rankine * 5.0 / 9.0
            r0 = float(CP.PropsSI("D", "T", t_val, "P", p0_pa, f_str))
            s_val = float(CP.PropsSI("S", "T", t_val, "P", p0_pa, f_str))
            return r0, s_val, t_val
        raise ValueError("Either t0_rankine or quality_0 must be provided.")

    try:
        rho0, s0, t0_k = _stagnation(fluid_str)
    except ValueError:
        raise
    except Exception as exc:
        if eos_used == "HEOS" and is_mix:
            fluid_str, eos_used, is_mix = _resolve_fluid_str(fluid, eos="PR")
            rho0, s0, t0_k = _stagnation(fluid_str)
        else:
            raise ValueError(f"CoolProp two-phase stagnation flash failed ({eos_used}): {exc}") from exc

    if not is_mix:
        rho9 = float(CP.PropsSI("D", "P", p9_pa, "S", s0, fluid_str))
        try:
            q9 = float(CP.PropsSI("Q", "P", p9_pa, "S", s0, fluid_str))
            if q9 < 0 or q9 > 1:
                q9 = None
        except Exception:
            q9 = None
    else:
        t9_k = _solve_t_isentropic_mixture(fluid_str, p9_pa, s0, t0_k)
        rho9 = float(CP.PropsSI("D", "T", t9_k, "P", p9_pa, fluid_str))
        try:
            q9 = float(CP.PropsSI("Q", "T", t9_k, "P", p9_pa, fluid_str))
            if q9 < 0 or q9 > 1:
                q9 = None
        except Exception:
            q9 = None

    v0_ft3_lb = (1.0 / rho0) * M3KG_TO_FT3LB
    v9_ft3_lb = (1.0 / rho9) * M3KG_TO_FT3LB
    omega = calculate_omega_flashing(v0_ft3_lb, v9_ft3_lb)

    return {
        "v0_ft3_lb": v0_ft3_lb,
        "v9_ft3_lb": v9_ft3_lb,
        "omega": omega,
        "p0_psia": p0_psia,
        "p9_psia": 0.9 * p0_psia,
        "quality_9": q9,
        "eos_used": eos_used,
    }


def calculate_two_phase_non_flashing_area(
    w_lb_h: float,
    p0_psia: float,
    p_back_psia: float,
    x0: float,
    rho_g0_lb_ft3: float,
    rho_l0_lb_ft3: float,
    k: float = 1.4,
    kd: float = 0.85,
    kb: float = 1.0,
    kc: float = 1.0,
    num_valves: int = 1,
) -> Dict[str, Any]:
    """API 520 Part I Annex C two-phase non-flashing (frozen) flow sizing (omega = alpha0 / k)."""
    validate_positive(w_lb_h, "Mass Flow Rate (W)")
    validate_positive(p0_psia, "Relieving Pressure (P0)")
    validate_non_negative(p_back_psia, "Back Pressure")
    if p_back_psia >= p0_psia:
        raise ValidationError("Back Pressure must be less than Relieving Pressure (P0).")
    validate_range(x0, "Inlet Vapor Mass Fraction (x0)", 1e-6, 1.0)
    validate_positive(rho_g0_lb_ft3, "Vapor Density (rho_g0)")
    validate_positive(rho_l0_lb_ft3, "Liquid Density (rho_l0)")
    validate_finite(k, "Specific Heat Ratio (k)")
    if k <= 1.0:
        raise ValidationError("Specific heat ratio (k) must be > 1.0.")

    vvg0 = 1.0 / rho_g0_lb_ft3
    vl0 = 1.0 / rho_l0_lb_ft3
    v0 = x0 * vvg0 + (1.0 - x0) * vl0
    alpha0 = (x0 * vvg0) / v0
    omega = alpha0 / k

    res = calculate_two_phase_area(
        w_lb_h=w_lb_h,
        p0_psia=p0_psia,
        p_back_psia=p_back_psia,
        v0_ft3_lb=v0,
        omega=omega,
        kd=kd,
        kb=kb,
        kc=kc,
        num_valves=num_valves,
    )
    res["Void_Fraction_a0"] = alpha0
    res["v0_ft3_lb"] = v0
    res["Regime"] = "Non-Flashing (Frozen)"
    return res


def calculate_omega_close_boiling(
    p0_psia: float,
    t0_rankine: float,
    x0: float,
    rho_v0_lb_ft3: float,
    rho_l0_lb_ft3: float,
    cp_l_btu_lb_r: float,
    h_vl0_btu_lb: float,
) -> tuple:
    """API 520 Part I Annex C analytical Omega for close-boiling flashing mixtures."""
    validate_positive(p0_psia, "Relieving Pressure (P0)")
    validate_positive(t0_rankine, "Relieving Temperature (T0)")
    validate_range(x0, "Inlet Vapor Mass Fraction (x0)", 0.0, 0.999999)
    validate_positive(rho_v0_lb_ft3, "Vapor Density (rho_v0)")
    validate_positive(rho_l0_lb_ft3, "Liquid Density (rho_l0)")
    if rho_l0_lb_ft3 <= rho_v0_lb_ft3:
        raise ValidationError("Liquid density (rho_l0) must exceed vapor density (rho_v0).")
    validate_positive(cp_l_btu_lb_r, "Liquid Specific Heat (Cp)")
    validate_positive(h_vl0_btu_lb, "Latent Heat of Vaporization (h_vl0)")

    vv0 = 1.0 / rho_v0_lb_ft3
    vl0 = 1.0 / rho_l0_lb_ft3
    vvl0 = vv0 - vl0
    v0 = x0 * vv0 + (1.0 - x0) * vl0
    alpha0 = (x0 * vv0) / v0

    vapor_term = alpha0 * (1.0 - 2.0 * OMEGA_THERMO_USC * p0_psia * vvl0 / h_vl0_btu_lb)
    flash_term = OMEGA_THERMO_USC * cp_l_btu_lb_r * t0_rankine * p0_psia / v0 * ((vvl0 / h_vl0_btu_lb) ** 2)
    omega = vapor_term + flash_term
    if omega <= 0:
        raise ValidationError("Analytical close-boiling omega must be positive; check fluid thermal properties.")
    return omega, v0, alpha0


def calculate_two_phase_close_boiling_area(
    w_lb_h: float,
    p0_psia: float,
    p_back_psia: float,
    t0_rankine: float,
    x0: float,
    rho_v0_lb_ft3: float,
    rho_l0_lb_ft3: float,
    cp_l_btu_lb_r: float,
    h_vl0_btu_lb: float,
    kd: float = 0.85,
    kb: float = 1.0,
    kc: float = 1.0,
    num_valves: int = 1,
) -> Dict[str, Any]:
    """API 520 Part I Annex C close-boiling two-phase sizing using analytical Omega."""
    omega, v0, alpha0 = calculate_omega_close_boiling(
        p0_psia=p0_psia,
        t0_rankine=t0_rankine,
        x0=x0,
        rho_v0_lb_ft3=rho_v0_lb_ft3,
        rho_l0_lb_ft3=rho_l0_lb_ft3,
        cp_l_btu_lb_r=cp_l_btu_lb_r,
        h_vl0_btu_lb=h_vl0_btu_lb,
    )
    res = calculate_two_phase_area(
        w_lb_h=w_lb_h,
        p0_psia=p0_psia,
        p_back_psia=p_back_psia,
        v0_ft3_lb=v0,
        omega=omega,
        kd=kd,
        kb=kb,
        kc=kc,
        num_valves=num_valves,
    )
    res["Void_Fraction_a0"] = alpha0
    res["v0_ft3_lb"] = v0
    res["Regime"] = "Close-Boiling Analytical"
    return res


def _subcritical_omega_flux(p0_psia: float, v0_ft3_lb: float, omega_i: float, eta_i: float) -> float:
    inner = -2.0 * (omega_i * math.log(eta_i) + (omega_i - 1.0) * (1.0 - eta_i))
    denom = omega_i * (1.0 / eta_i - 1.0) + 1.0
    if inner <= 0 or denom <= 0:
        raise ValidationError(
            f"Subcritical mass-flux evaluation failed (omega={omega_i:.4f}, eta={eta_i:.4f})."
        )
    return (TWO_PHASE_CRITICAL_CONSTANT * math.sqrt(inner) * math.sqrt(p0_psia / v0_ft3_lb)) / denom


def calculate_two_phase_non_condensable_area(
    w_lb_h: float,
    p0_psia: float,
    p_back_psia: float,
    t0_rankine: float,
    x0: float,
    rho_vg0_lb_ft3: float,
    rho_v0_lb_ft3: float,
    rho_l0_lb_ft3: float,
    cp_l_btu_lb_r: float,
    h_vl0_btu_lb: float,
    pv0_psia: float,
    pg0_psia: float,
    k: float = 1.4,
    kd: float = 0.85,
    kb: float = 1.0,
    kc: float = 1.0,
    num_valves: int = 1,
) -> Dict[str, Any]:
    """API 520 Part I Annex C.2.2 flashing two-phase flow with non-condensable gas."""
    validate_positive(w_lb_h, "Mass Flow Rate (W)")
    validate_positive(p0_psia, "Relieving Pressure (P0)")
    validate_non_negative(p_back_psia, "Back Pressure")
    if p_back_psia >= p0_psia:
        raise ValidationError("Back Pressure must be less than Relieving Pressure (P0).")
    validate_positive(t0_rankine, "Relieving Temperature (T0)")
    validate_range(x0, "Inlet Vapor Mass Fraction (x0)", 1e-6, 0.999999)
    validate_positive(rho_vg0_lb_ft3, "Mixed Vapor-Gas Density (rho_vg0)")
    validate_positive(rho_v0_lb_ft3, "Pure Vapor Density (rho_v0)")
    validate_positive(rho_l0_lb_ft3, "Liquid Density (rho_l0)")
    if rho_l0_lb_ft3 <= rho_v0_lb_ft3:
        raise ValidationError("Liquid density (rho_l0) must exceed pure vapor density (rho_v0).")
    validate_positive(cp_l_btu_lb_r, "Liquid Specific Heat (Cp)")
    validate_positive(h_vl0_btu_lb, "Latent Heat of Vaporization (h_vl0)")
    validate_positive(pv0_psia, "Vapor Partial Pressure (Pv0)")
    validate_positive(pg0_psia, "Non-Condensable Gas Partial Pressure (Pg0)")
    validate_finite(k, "Gas Specific Heat Ratio (k)")
    if k <= 1.0:
        raise ValidationError("Specific heat ratio (k) must be > 1.0.")
    validate_range(kd, "Discharge Coefficient (Kd)", KD_MIN, KD_MAX)
    validate_range(kb, "Back Pressure Factor (Kb)", KW_MIN, KW_MAX)
    validate_range(kc, "Combination Factor (Kc)", KD_MIN, KD_MAX)
    if num_valves < 1:
        raise ValidationError("num_valves must be >= 1")

    yg0 = pg0_psia / (pv0_psia + pg0_psia)
    if not (0.0 < yg0 < 1.0):
        raise ValidationError("Gas partial pressure ratio yg0 must be strictly between 0 and 1.")

    vvg0 = 1.0 / rho_vg0_lb_ft3
    vl0 = 1.0 / rho_l0_lb_ft3
    vvl0 = (1.0 / rho_v0_lb_ft3) - vl0
    v0 = x0 * vvg0 + (1.0 - x0) * vl0
    alpha0 = (x0 * vvg0) / v0

    omega_g = alpha0 / k
    omega = omega_g + OMEGA_THERMO_USC * (1.0 - alpha0) * rho_l0_lb_ft3 * cp_l_btu_lb_r * t0_rankine * pv0_psia * (
        (vvl0 / h_vl0_btu_lb) ** 2
    )

    eta_gc = calculate_critical_pressure_ratio(omega_g)
    eta_vc = calculate_critical_pressure_ratio(omega)
    eta_c = yg0 * eta_gc + (1.0 - yg0) * eta_vc
    p_critical_psia = eta_c * p0_psia

    if p_back_psia <= p_critical_psia:
        flow_type = "CRITICAL"
        g_g = TWO_PHASE_CRITICAL_CONSTANT * eta_gc * math.sqrt(p0_psia / (v0 * omega_g))
        g_v = TWO_PHASE_CRITICAL_CONSTANT * eta_vc * math.sqrt(p0_psia / (v0 * omega))
    else:
        flow_type = "SUBCRITICAL"
        eta_a = p_back_psia / p0_psia
        nv_low = max(1e-7, (eta_a - yg0) / (1.0 - yg0) + 1e-7)
        nv_high = min(1.0 - 1e-7, eta_a / (1.0 - yg0) - 1e-7)
        if nv_low >= nv_high:
            raise ValidationError("Invalid backpressure ratio for non-condensable subcritical solver.")

        ratio = omega_g / omega
        for _ in range(80):
            nv_mid = 0.5 * (nv_low + nv_high)
            ng_mid = (eta_a - (1.0 - yg0) * nv_mid) / yg0
            f_mid = (1.0 / nv_mid - 1.0) - ratio * (1.0 / ng_mid - 1.0)
            if f_mid > 0:
                nv_low = nv_mid
            else:
                nv_high = nv_mid
        nv = 0.5 * (nv_low + nv_high)
        ng = (eta_a - (1.0 - yg0) * nv) / yg0
        g_g = _subcritical_omega_flux(p0_psia, v0, omega_g, ng)
        g_v = _subcritical_omega_flux(p0_psia, v0, omega, nv)

    g_flux = math.sqrt(yg0 * (g_g ** 2) + (1.0 - yg0) * (g_v ** 2))
    a_req_per_valve = (w_lb_h / (TWO_PHASE_AREA_CONSTANT * g_flux * kd * kb * kc)) / num_valves
    letter, selected_area = select_orifice(a_req_per_valve)
    loading_pct = (
        a_req_per_valve / selected_area * 100.0
        if (letter != "Multiple Valves Required" and isinstance(selected_area, (int, float)))
        else None
    )

    return {
        "Omega": omega,
        "Omega_Gas": omega_g,
        "Void_Fraction_a0": alpha0,
        "Gas_Fraction_yg0": yg0,
        "v0_ft3_lb": v0,
        "Critical_Pressure_Ratio_hc": eta_c,
        "Critical_Pressure_psia": p_critical_psia,
        "Flow_Type": flow_type,
        "Mass_Flux_G_lb_s_ft2": g_flux,
        "Mass_Flux_Gas_Gg": g_g,
        "Mass_Flux_Vapor_Gv": g_v,
        "Required_Area_sqin": a_req_per_valve,
        "Selected_Orifice_Letter": letter,
        "Selected_Orifice_Area_sqin": selected_area,
        "Orifice_Loading_Pct": loading_pct,
        "Kd": kd,
        "Num_Valves": num_valves,
        "Regime": "Flashing + Non-Condensable Gas",
    }
