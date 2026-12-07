"""
Consistent units system with pint backend and fallback.

Uses pint if available, otherwise falls back to the existing
unit_converter module transparently.
"""
import sys
from typing import Union, Tuple

from .unit_converter import (
    barg_to_psia, bara_to_psia, psia_to_barg,
    kg_h_to_lb_h, lb_h_to_kg_h, kg_s_to_lb_h,
    m3_h_to_gpm, gpm_to_m3_h,
    c_to_rankine, c_to_f, f_to_rankine, rankine_to_f,
    m3_kg_to_ft3_lb, kg_m3_to_lb_ft3,
    kcal_h_to_btu_h, kw_to_btu_h, btu_h_to_kw, btu_h_to_kcal_h,
    m2_to_sqft, sqft_to_m2,
    kcal_kg_to_btu_lb, btu_lb_to_kcal_kg, kj_kgK_to_btu_lbF,
    actual_m3_h_to_lb_h, sm3_h_to_lb_h, nm3_h_to_lb_h,
    ATM_PSIA, PSI_PER_BAR, R_PSIA_FT3_LBMOL_R,
)
from .constants import SECONDS_PER_HOUR

try:
    import pint
    HAS_PINT = True
    _ureg = pint.UnitRegistry()
    _ureg.define('api_orifice = 0.00064516 * m^2 = sqin_api')
    Q_ = _ureg.Quantity
except ImportError:
    HAS_PINT = False
    Q_ = None


def convert(
    value: float,
    from_unit: str,
    to_unit: str,
) -> float:
    """Convert a value between units using pint if available."""
    if HAS_PINT:
        try:
            return float(Q_(value, from_unit).to(to_unit).magnitude)
        except Exception:
            pass

    return _fallback_convert(value, from_unit, to_unit)


def _fallback_convert(value: float, from_unit: str, to_unit: str) -> float:
    """Fallback unit conversions when pint is unavailable."""
    pairs = {
        ("barg", "psia"): barg_to_psia,
        ("psia", "barg"): psia_to_barg,
        ("bara", "psia"): bara_to_psia,
        ("psia", "bara"): lambda v: v / PSI_PER_BAR,
        ("barg", "bara"): lambda v: barg_to_psia(v) / PSI_PER_BAR,
        ("bara", "barg"): lambda v: psia_to_barg(bara_to_psia(v)),
        ("kg/h", "lb/h"): kg_h_to_lb_h,
        ("lb/h", "kg/h"): lb_h_to_kg_h,
        ("kg/s", "lb/h"): kg_s_to_lb_h,
        ("lb/h", "kg/s"): lambda v: lb_h_to_kg_h(v) / SECONDS_PER_HOUR,
        ("kg/h", "kg/s"): lambda v: v / SECONDS_PER_HOUR,
        ("kg/s", "kg/h"): lambda v: v * SECONDS_PER_HOUR,
        ("m3/h", "US_gpm"): m3_h_to_gpm,
        ("US_gpm", "m3/h"): gpm_to_m3_h,
        ("m3/h", "gpm"): m3_h_to_gpm,
        ("gpm", "m3/h"): gpm_to_m3_h,
        ("m3/h", "L/min"): lambda v: v * (1000.0 / 60.0),
        ("L/min", "m3/h"): lambda v: v * (60.0 / 1000.0),
        ("degC", "degR"): c_to_rankine,
        ("degR", "degC"): lambda v: (v - 491.67) / 1.8,
        ("degC", "degF"): c_to_f,
        ("degF", "degC"): lambda v: (v - 32.0) / 1.8,
        ("degF", "degR"): f_to_rankine,
        ("degR", "degF"): rankine_to_f,
        ("m3/kg", "ft3/lb"): m3_kg_to_ft3_lb,
        ("ft3/lb", "m3/kg"): lambda v: v / 16.01846,
        ("m2", "sqft"): m2_to_sqft,
        ("sqft", "m2"): sqft_to_m2,
        ("kcal/h", "BTU/h"): kcal_h_to_btu_h,
        ("BTU/h", "kcal/h"): btu_h_to_kcal_h,
        ("kW", "BTU/h"): kw_to_btu_h,
        ("BTU/h", "kW"): btu_h_to_kw,
        ("kW", "kcal/h"): lambda v: btu_h_to_kcal_h(kw_to_btu_h(v)),
        ("kcal/h", "kW"): lambda v: btu_h_to_kw(kcal_h_to_btu_h(v)),
        ("kcal/kg", "Btu/lb"): kcal_kg_to_btu_lb,
        ("Btu/lb", "kcal/kg"): btu_lb_to_kcal_kg,
        ("kJ/kg", "kcal/kg"): lambda v: btu_lb_to_kcal_kg(v / 2.326),
        ("kcal/kg", "kJ/kg"): lambda v: kcal_kg_to_btu_lb(v) * 2.326,
        ("mm2", "sqin"): lambda v: v / 645.16,
        ("sqin", "mm2"): lambda v: v * 645.16,
        ("mm2", "in2"): lambda v: v / 645.16,
        ("in2", "mm2"): lambda v: v * 645.16,
        ("mm2", "m2"): lambda v: v / 1e6,
        ("m2", "mm2"): lambda v: v * 1e6,
        ("mm2", "sqft"): lambda v: m2_to_sqft(v / 1e6),
        ("sqft", "mm2"): lambda v: sqft_to_m2(v) * 1e6,
        ("sqin", "m2"): lambda v: v * 645.16 / 1e6,
        ("m2", "sqin"): lambda v: v * 1e6 / 645.16,
        ("sqin", "sqft"): lambda v: v / 144.0,
        ("sqft", "sqin"): lambda v: v * 144.0,
        ("L/min", "gpm"): lambda v: v / 3.785411784,
        ("gpm", "L/min"): lambda v: v * 3.785411784,
        ("L/min", "US_gpm"): lambda v: v / 3.785411784,
        ("US_gpm", "L/min"): lambda v: v * 3.785411784,
        ("kJ/kg", "Btu/lb"): lambda v: v / 2.326,
        ("Btu/lb", "kJ/kg"): lambda v: v * 2.326,
    }

    key = (from_unit, to_unit)
    if key in pairs:
        return pairs[key](value)

    if from_unit == to_unit:
        return value

    raise ValueError(f"Unknown conversion: {from_unit} → {to_unit}")


def unit_info() -> dict:
    """Return info about the units system in use."""
    return {
        "backend": "pint" if HAS_PINT else "fallback",
        "atm_psia": ATM_PSIA,
        "psi_per_bar": PSI_PER_BAR,
        "r_psia_ft3_lbmol_R": R_PSIA_FT3_LBMOL_R,
    }


__all__ = [
    "convert",
    "unit_info",
    "HAS_PINT",
    "barg_to_psia",
    "bara_to_psia",
    "psia_to_barg",
    "kg_h_to_lb_h",
    "lb_h_to_kg_h",
    "m3_h_to_gpm",
    "gpm_to_m3_h",
    "c_to_rankine",
    "m3_kg_to_ft3_lb",
    "ATM_PSIA",
    "PSI_PER_BAR",
]