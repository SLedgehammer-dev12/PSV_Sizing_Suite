"""
Piping pressure drop checking per API 520 Part II Section 4.

API 520 Part II limits:
- Inlet piping: ΔP ≤ 3% of set pressure (conventional) / 1.5% (pilot)
- Outlet (tail) piping: ΔP ≤ 10% of gauge set pressure (variable back pressure)
"""
import math
from typing import Any, Dict, List, Optional, Tuple
from .constants import R_PSIA_FT3_LBMOL_R, DEFAULT_STEEL_ROUGHNESS_IN
from .validation import validate_piping_inputs, validate_non_negative, validate_positive, ValidationError

# Speed of sound in gas: a = sqrt(k * Z * R * T * g_c / MW)
# g_c = 32.174 lbm·ft/(lbf·s²)
GC = 32.174
R_UNIVERSAL = 1545.0  # ft·lbf/(lbmol·°R)

def calculate_sonic_velocity(k: float, mw: float, t_rankine: float, z: float = 1.0) -> float:
    r_gas = R_UNIVERSAL / mw
    return math.sqrt(k * z * r_gas * t_rankine * GC)


def calculate_mach_number(
    velocity_fps: float,
    k: float,
    mw: float,
    t_rankine: float,
    z: float = 1.0,
) -> float:
    sonic = calculate_sonic_velocity(k, mw, t_rankine, z=z)
    return velocity_fps / sonic if sonic > 0 else 0.0

# Darcy friction factor for turbulent flow (Colebrook-White)
def darcy_friction_factor(re: float, epsilon_d: float) -> float:
    """
    Calculate Darcy friction factor using Colebrook-White equation.
    
    Parameters
    ----------
    re : Reynolds number
    epsilon_d : Relative roughness (ε/D), dimensionless
    
    Returns
    -------
    Darcy friction factor f
    """
    if not math.isfinite(re) or re <= 0:
        return 0.0
    if re < 2100:
        return 64.0 / re
    # Guard against physically impossible roughness ratio epsilon_d >= 3.7
    eff_eps_d = min(max(epsilon_d, 0.0), 0.5)
    # Colebrook-White (iterative)
    f = 0.02
    for _ in range(20):
        rhs = -2.0 * math.log10(
            (eff_eps_d / 3.7) + (2.51 / (re * math.sqrt(f)))
        )
        if rhs <= 0 or not math.isfinite(rhs):
            break
        f_new = 1.0 / (rhs * rhs)
        if abs(f_new - f) < 1e-8:
            break
        f = f_new
    return f


def calculate_inlet_pressure_drop(
    flow_gpm: Optional[float],
    fluid_density_lb_ft3: float,
    viscosity_cp: float,
    pipe_id_in: float,
    pipe_length_ft: float,
    fittings_90deg: int = 0,
    fittings_45deg: int = 0,
    gate_valves: int = 0,
    roughness_in: float = DEFAULT_STEEL_ROUGHNESS_IN,
    flow_rate_lb_h: Optional[float] = None,
    entrance_k: float = 0.0,
) -> Dict[str, float]:
    """
    Calculate inlet line pressure drop per API 520 Part II.
    
    Parameters
    ----------
    flow_gpm : Flow rate (US GPM) - optional if flow_rate_lb_h is provided
    fluid_density_lb_ft3 : Fluid density (lb/ft3)
    viscosity_cp : Fluid viscosity (cP)
    pipe_id_in : Pipe inner diameter (inches)
    pipe_length_ft : Straight pipe length (ft)
    fittings_90deg : Number of 90° elbows
    fittings_45deg : Number of 45° elbows
    gate_valves : Number of fully open gate valves
    roughness_in : Pipe wall roughness (inches, default 0.00015 for steel)
    flow_rate_lb_h : Mass flow rate (lb/h) - optional, used for gas/two-phase
    entrance_k : Pipe entrance loss coefficient (e.g. 0.5 sharp, 0.25 rounded)
    
    Returns
    -------
    dict with keys: delta_p_psi, velocity_fps, reynolds, friction_factor
    """
    validate_piping_inputs(
        fluid_density_lb_ft3, viscosity_cp, pipe_id_in, pipe_length_ft,
        fittings_90deg, fittings_45deg, gate_valves, roughness_in,
    )
    validate_non_negative(entrance_k, "Entrance Loss Coefficient (K_ent)")
    pipe_area_ft2 = math.pi * (pipe_id_in / 24.0) ** 2
    
    # Calculate volumetric flow rate in CFS
    if flow_rate_lb_h is not None and flow_rate_lb_h > 0:
        flow_cfs = flow_rate_lb_h / (3600.0 * fluid_density_lb_ft3)
        flow_gpm = flow_cfs * 7.48052 * 60.0
    elif flow_gpm is not None and flow_gpm > 0:
        flow_cfs = flow_gpm / (7.48052 * 60.0)
        flow_rate_lb_h = flow_cfs * 3600.0 * fluid_density_lb_ft3
    else:
        flow_cfs = 0.0
        flow_gpm = 0.0
        flow_rate_lb_h = 0.0
        
    velocity_fps = flow_cfs / pipe_area_ft2 if pipe_area_ft2 > 0 else 0.0
    
    # Reynolds number
    pipe_id_ft = pipe_id_in / 12.0
    viscosity_lb_ft_s = viscosity_cp * 0.000672
    if viscosity_lb_ft_s > 0:
        re = (fluid_density_lb_ft3 * velocity_fps * pipe_id_ft) / viscosity_lb_ft_s
    else:
        re = float('inf')
    
    # Friction factor
    epsilon_d = roughness_in / pipe_id_in if pipe_id_in > 0 else 0
    f = darcy_friction_factor(re, epsilon_d)
    
    # Minor loss equivalent lengths (Crane TP-410)
    equiv_length_ft = pipe_length_ft
    equiv_length_ft += fittings_90deg * 30.0 * pipe_id_in / 12.0
    equiv_length_ft += fittings_45deg * 16.0 * pipe_id_in / 12.0
    equiv_length_ft += gate_valves * 8.0 * pipe_id_in / 12.0
    
    # Darcy-Weisbach + optional pipe entrance loss
    delta_p_psi = (
        f * equiv_length_ft * fluid_density_lb_ft3 * velocity_fps ** 2
    ) / (2.0 * GC * pipe_id_ft * 144.0)
    if entrance_k > 0:
        delta_p_psi += (
            entrance_k * fluid_density_lb_ft3 * velocity_fps ** 2
        ) / (2.0 * GC * 144.0)
    
    return {
        "delta_p_psi": delta_p_psi,
        "velocity_fps": velocity_fps,
        "reynolds": re,
        "friction_factor": f,
        "equivalent_length_ft": equiv_length_ft,
        "flow_gpm": flow_gpm,
        "flow_rate_lb_h": flow_rate_lb_h,
    }


def check_mach_limit(mach: float, limit: float = 0.7) -> Tuple[bool, float, str]:
    if mach >= limit:
        return (False, mach, f"Exceeds {limit:.2f} Mach limit (Ma={mach:.3f})")
    marginal = min(0.5, limit * 0.75)
    if mach >= marginal:
        return (True, mach, f"Marginal — consider larger pipe (Ma={mach:.3f})")
    return (True, mach, f"Adequate (Ma={mach:.3f})")


INLET_LIMIT_PCT = 3.0


def evaluate_inlet_rule(
    delta_p_psi: float,
    set_pressure_psig: float,
    valve_type: str = "conventional",
    remote_sensing: bool = False,
    thermal_relief: bool = False,
) -> Dict[str, object]:
    """
    Evaluate the inlet pressure drop against API 520 Part II 7.3.4.

    The 3 % nonrecoverable loss criterion applies to the protected equipment
    to PRV inlet. Thermal relief valves (7.3.8) and remotely sensed
    pilot-operated PRVs (7.3.9) are exceptions but still require the capacity
    reduction to be accounted for; they are therefore never auto-passed.

    Returns a dict: passes, delta_p_pct, limit_pct, exempt, status, message.
    """
    exempt = bool(thermal_relief or (valve_type == "pilot" and remote_sensing))
    if set_pressure_psig <= 0:
        return {
            "passes": False,
            "delta_p_pct": 0.0,
            "limit_pct": INLET_LIMIT_PCT,
            "exempt": exempt,
            "status": "invalid_set_pressure",
            "message": "Set pressure must be positive to evaluate the 3% inlet rule.",
        }
    pct = (delta_p_psi / set_pressure_psig) * 100.0
    if pct <= INLET_LIMIT_PCT:
        return {
            "passes": True,
            "delta_p_pct": pct,
            "limit_pct": INLET_LIMIT_PCT,
            "exempt": exempt,
            "status": "pass",
            "message": "",
        }
    if thermal_relief:
        message = (
            "Inlet loss exceeds 3 %; thermal relief inlet piping is exempt per API 520 Part II 7.3.8 "
            "only when rated capacity is >10x the required relief rate. Engineering review required."
        )
        status = "exempt_requires_analysis"
    elif valve_type == "pilot" and remote_sensing:
        message = (
            "Inlet loss exceeds 3 %; remote sensing is exempt per API 520 Part II 7.3.9, but the "
            "capacity reduction due to inlet loss shall be accounted for and the sensing line loss "
            "limited to 3 %. Engineering review required."
        )
        status = "exempt_requires_analysis"
    else:
        message = (
            "Inlet loss exceeds 3 % of set pressure (API 520 Part II 7.3.4). Perform an engineering "
            "analysis per 7.3.6 or reduce the loss."
        )
        status = "exceeds_limit"
    return {
        "passes": False,
        "delta_p_pct": pct,
        "limit_pct": INLET_LIMIT_PCT,
        "exempt": exempt,
        "status": status,
        "message": message,
    }


def check_inlet_rule(
    delta_p_psi: float,
    set_pressure_psig: float,
    valve_type: str = "conventional",
    remote_sensing: bool = False,
) -> Tuple[bool, float]:
    """
    Backward-compatible wrapper for evaluate_inlet_rule.

    Returns
    -------
    (passes: bool, delta_p_pct: float)
    """
    result = evaluate_inlet_rule(delta_p_psi, set_pressure_psig, valve_type, remote_sensing)
    return bool(result["passes"]), float(result["delta_p_pct"])


def check_outlet_rule(
    back_pressure_psi: float,
    set_pressure_psig: float,
    valve_type: str = "conventional",
    overpressure_pct: float = 10.0,
) -> Tuple[bool, float]:
    """
    Check if back pressure is within API 520 Part I/II limits.
    (Conventional: <= allowable overpressure [10% normal, 21% fire],
     Balanced Bellows: <= 50% per API 520 §5.3.3.2.3, Pilot: <= 50%).

    Returns
    -------
    (passes: bool, back_pressure_pct: float)
    """
    if set_pressure_psig <= 0:
        return False, 0.0
    bp_pct = (back_pressure_psi / set_pressure_psig) * 100.0
    if valve_type in ("pilot", "balanced_bellows"):
        limit_pct = 50.0
    else:
        limit_pct = max(float(overpressure_pct), 10.0)
    return bp_pct <= limit_pct, bp_pct


def _fanno_phi(mach: float, k: float) -> float:
    m2 = mach * mach
    return (1.0 - m2) / (k * m2) + ((k + 1.0) / (2.0 * k)) * math.log(
        ((k + 1.0) * m2) / (2.0 + (k - 1.0) * m2)
    )


def calculate_compressible_pipe_drop(
    w_lb_h: float,
    p_in_psia: float,
    t_rankine: float,
    mw: float,
    k: float,
    z: float = 1.0,
    viscosity_cp: float = 0.015,
    pipe_id_in: float = 2.0,
    pipe_length_ft: float = 10.0,
    fittings_90deg: int = 0,
    fittings_45deg: int = 0,
    gate_valves: int = 0,
    roughness_in: float = DEFAULT_STEEL_ROUGHNESS_IN,
    entrance_k: float = 0.0,
) -> Dict[str, Any]:
    """
    Adiabatic compressible gas pipe pressure drop (Fanno flow, API 520 Part II).
    Detects sonic choking (Ma_out = 1.0) when total resistance exceeds phi(Ma_in).
    """
    validate_positive(w_lb_h, "Mass Flow Rate (W)")
    validate_positive(p_in_psia, "Inlet Pressure (psia)")
    validate_positive(t_rankine, "Temperature (Rankine)")
    validate_positive(mw, "Molecular Weight (MW)")
    validate_positive(z, "Compressibility (Z)")
    if not math.isfinite(k) or k <= 1.0:
        raise ValidationError(f"Specific heat ratio k must be finite and > 1.0 (got {k})")

    rho_in = (p_in_psia * mw) / (z * R_PSIA_FT3_LBMOL_R * t_rankine)
    validate_piping_inputs(
        rho_in, viscosity_cp, pipe_id_in, pipe_length_ft,
        fittings_90deg, fittings_45deg, gate_valves, roughness_in,
    )
    validate_non_negative(entrance_k, "Entrance Loss Coefficient (K_ent)")

    pipe_area_ft2 = math.pi * (pipe_id_in / 24.0) ** 2
    pipe_id_ft = pipe_id_in / 12.0
    flow_cfs = w_lb_h / (3600.0 * rho_in)
    velocity_in_fps = flow_cfs / pipe_area_ft2

    viscosity_lb_ft_s = viscosity_cp * 0.000672
    re = (rho_in * velocity_in_fps * pipe_id_ft) / viscosity_lb_ft_s
    f = darcy_friction_factor(re, roughness_in / pipe_id_in)

    equiv_length_ft = pipe_length_ft
    equiv_length_ft += fittings_90deg * 30.0 * pipe_id_ft
    equiv_length_ft += fittings_45deg * 16.0 * pipe_id_ft
    equiv_length_ft += gate_valves * 8.0 * pipe_id_ft
    k_total = f * (equiv_length_ft / pipe_id_ft) + entrance_k

    mach_in = calculate_mach_number(velocity_in_fps, k, mw, t_rankine, z=z)
    if mach_in >= 1.0:
        raise ValidationError(
            f"Inlet velocity exceeds sonic velocity (Ma_in = {mach_in:.3f} >= 1.0); "
            "pipe is choked at inlet -- increase pipe diameter."
        )
    phi_in = _fanno_phi(mach_in, k)
    phi_target = phi_in - k_total
    if phi_target <= 0.0:
        choked = True
        mach_out = 1.0
    else:
        choked = False
        lo, hi = mach_in, 1.0
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if _fanno_phi(mid, k) > phi_target:
                lo = mid
            else:
                hi = mid
        mach_out = 0.5 * (lo + hi)

    p_out_psia = p_in_psia * (mach_in / mach_out) * math.sqrt(
        (2.0 + (k - 1.0) * mach_in ** 2) / (2.0 + (k - 1.0) * mach_out ** 2)
    )
    delta_p_psi = max(p_in_psia - p_out_psia, 0.0)

    return {
        "p_in_psia": p_in_psia,
        "p_out_psia": p_out_psia,
        "delta_p_psi": delta_p_psi,
        "mach_in": mach_in,
        "mach_out": mach_out,
        "choked": choked,
        "velocity_in_fps": velocity_in_fps,
        "reynolds": re,
        "friction_factor": f,
        "k_total": k_total,
        "equivalent_length_ft": equiv_length_ft,
    }


__all__ = [
    "calculate_inlet_pressure_drop",
    "calculate_compressible_pipe_drop",
    "calculate_sonic_velocity",
    "calculate_mach_number",
    "check_inlet_rule",
    "evaluate_inlet_rule",
    "check_outlet_rule",
    "darcy_friction_factor",
    "INLET_LIMIT_PCT",
]