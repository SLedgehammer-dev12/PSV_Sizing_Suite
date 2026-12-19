import logging
import math
from .constants import (
    COOLPROP_FALLBACK_Z, COOLPROP_FALLBACK_MW, COOLPROP_FALLBACK_K,
    COOLPROP_REF_TEMP_K, COOLPROP_REF_PRESSURE_PA,
)

logger = logging.getLogger(__name__)

try:
    import CoolProp.CoolProp as CP
    COOLPROP_AVAILABLE = True
except ImportError:
    COOLPROP_AVAILABLE = False
    logger.warning("CoolProp not available. Mixture property auto-calculation disabled.")

COOLPROP_FALLBACK_DEFAULTS = {
    'Z': COOLPROP_FALLBACK_Z,
    'MW': COOLPROP_FALLBACK_MW,
    'k': COOLPROP_FALLBACK_K
}

_MW_CACHE = {}
SUPPORTED_EOS = ("HEOS", "PR", "SRK")
R_UNIVERSAL_J_MOL_K = 8.314462618


def _build_coolprop_fluid_string(composition_normalized, eos="HEOS"):
    eos_upper = (eos or "HEOS").upper()
    if len(composition_normalized) == 1:
        fluid = list(composition_normalized.keys())[0]
        return fluid if eos_upper == "HEOS" else f"{eos_upper}::{fluid}"
    return f"{eos_upper}::" + "&".join([f"{f}[{v}]" for f, v in composition_normalized.items()])


def _query_eos_properties(fluid_str, t_k, p_pa, eos_label):
    z = float(CP.PropsSI('Z', 'T', t_k, 'P', p_pa, fluid_str))
    mw = float(CP.PropsSI('molar_mass', 'T', t_k, 'P', p_pa, fluid_str)) * 1000.0
    cp = float(CP.PropsSI('Cpmass', 'T', t_k, 'P', p_pa, fluid_str))
    cv = float(CP.PropsSI('Cvmass', 'T', t_k, 'P', p_pa, fluid_str))
    if not (math.isfinite(cp) and math.isfinite(cv) and cv > 0):
        raise ValueError(f"Non-physical heat capacity from {eos_label} (Cp={cp}, Cv={cv}).")
    k_cp_cv = cp / cv
    if not math.isfinite(k_cp_cv) or k_cp_cv <= 1.0:
        raise ValueError(f"Non-physical specific heat ratio k={k_cp_cv} from {eos_label}.")

    try:
        a = float(CP.PropsSI('speed_of_sound', 'T', t_k, 'P', p_pa, fluid_str))
        rho = float(CP.PropsSI('D', 'T', t_k, 'P', p_pa, fluid_str))
        n_isen = (a ** 2 * rho) / p_pa if p_pa > 0 else k_cp_cv
    except Exception:
        n_isen = k_cp_cv

    try:
        phase = str(CP.PhaseSI('T', t_k, 'P', p_pa, fluid_str))
    except Exception:
        phase = "unknown"

    div_pct = abs(k_cp_cv - n_isen) / max(n_isen, 1e-6) * 100.0
    return {
        "Z": z,
        "MW": mw,
        "k": k_cp_cv,
        "k_cp_cv": k_cp_cv,
        "n_isentropic": n_isen,
        "k_divergence_pct": div_pct,
        "phase": phase,
        "eos_used": eos_label,
    }


def calculate_mixture_properties_detailed(composition_dict, t_rankine, p_psia, fraction_type="mole", eos="HEOS"):
    """
    Calculate real-gas mixture properties and EOS diagnostics.

    Returns dict with Z, MW, k, k_cp_cv, n_isentropic, k_divergence_pct,
    phase, and eos_used.
    """
    if not composition_dict:
        raise ValueError("No composition provided.")

    eos_upper = (eos or "HEOS").upper()
    if eos_upper not in SUPPORTED_EOS:
        raise ValueError(f"Unsupported EOS {eos!r}; expected one of {SUPPORTED_EOS}")

    if not COOLPROP_AVAILABLE:
        raise RuntimeError("CoolProp is not available; cannot calculate mixture properties automatically.")

    if not (math.isfinite(t_rankine) and t_rankine > 0):
        raise ValueError(f"Temperature must be finite and positive (got {t_rankine}).")
    if not (math.isfinite(p_psia) and p_psia > 0):
        raise ValueError(f"Pressure must be finite and positive (got {p_psia}).")

    t_k = t_rankine * 5.0 / 9.0
    p_pa = p_psia * 6894.757

    clean_comp = {}
    for f, v in composition_dict.items():
        if not math.isfinite(v) or v < 0:
            raise ValueError(f"Composition fractions must be finite and non-negative (got {v} for {f}).")
        name = "Water" if f == "Water (Steam)" else f
        clean_comp[name] = clean_comp.get(name, 0.0) + float(v)
    composition_dict = clean_comp

    total_input = sum(composition_dict.values())
    if not math.isfinite(total_input) or abs(total_input - 1.0) > 1e-3:
        raise ValueError(f"Sum of fractions must be 1.0 (or 100%). Current sum: {total_input*100:.2f}%")

    composition_normalized = {k: v / total_input for k, v in composition_dict.items()}

    if fraction_type.lower() == "mass":
        mole_fractions = {}
        total_moles = 0.0
        for fluid, mass_frac in composition_normalized.items():
            try:
                if fluid not in _MW_CACHE:
                    _MW_CACHE[fluid] = CP.PropsSI('molar_mass', 'T', COOLPROP_REF_TEMP_K, 'P', COOLPROP_REF_PRESSURE_PA, fluid)
                mw_pure = _MW_CACHE[fluid]
                moles = mass_frac / mw_pure
                mole_fractions[fluid] = moles
                total_moles += moles
            except Exception as e:
                raise ValueError(f"Could not get properties for {fluid}: {str(e)}")

        composition_normalized = {k: v / total_moles for k, v in mole_fractions.items()}

    fluid_str = _build_coolprop_fluid_string(composition_normalized, eos=eos_upper)
    try:
        return _query_eos_properties(fluid_str, t_k, p_pa, eos_upper)
    except Exception as e:
        error_msg = str(e).lower()
        is_bip_issue = "binary pair" in error_msg or "interaction" in error_msg or "not match" in error_msg
        if eos_upper == "HEOS" and is_bip_issue:
            # Try cubic Peng-Robinson EOS before falling back to ideal mixing
            try:
                pr_str = _build_coolprop_fluid_string(composition_normalized, eos="PR")
                return _query_eos_properties(pr_str, t_k, p_pa, "PR")
            except Exception:
                z_id, mw_id, k_id = calculate_ideal_mixture_properties(composition_normalized, t_k, p_pa)
                return {
                    "Z": z_id,
                    "MW": mw_id,
                    "k": k_id,
                    "k_cp_cv": k_id,
                    "n_isentropic": k_id,
                    "k_divergence_pct": 0.0,
                    "phase": "ideal_mixture",
                    "eos_used": "ideal_mixture",
                }
        raise ValueError(f"CoolProp calculation failed ({eos_upper}): {e}") from e


def calculate_mixture_properties(composition_dict, t_rankine, p_psia, fraction_type="mole", eos="HEOS"):
    """
    composition_dict: dict of fluid fractions (0 to 1) e.g. {'Methane': 0.8, 'Ethane': 0.2}
    t_rankine: Temperature in Rankine
    p_psia: Pressure in psia
    fraction_type: "mole" or "mass"
    eos: "HEOS", "PR", or "SRK"
    Returns: Z (Compressibility), MW (Molecular Weight g/mol), k (Specific Heat Ratio)
    """
    res = calculate_mixture_properties_detailed(
        composition_dict, t_rankine, p_psia, fraction_type=fraction_type, eos=eos
    )
    return res["Z"], res["MW"], res["k"]


def calculate_ideal_mixture_properties(mole_fractions, t_k, p_pa):
    """Fallback calculation using linear combination (Kay's rule) for missing interaction params."""
    z_mix = 0.0
    mw_mix = 0.0
    cp_mix = 0.0
    cv_mix = 0.0

    for fluid, y in mole_fractions.items():
        clean_fluid = "Water" if fluid == "Water (Steam)" else fluid
        try:
            mw_i = CP.PropsSI('molar_mass', 'T', t_k, 'P', p_pa, clean_fluid) * 1000.0
            phase = CP.PhaseSI('T', t_k, 'P', p_pa, clean_fluid)
            if 'liquid' in phase.lower() or 'twophase' in phase.lower():
                # Component is liquid at mixture (T, P); use ideal-gas Cp0 instead of 1-atm fluid state
                cp_i = CP.PropsSI('Cp0molar', 'T', t_k, 'P', 101325, clean_fluid)
                cv_i = max(cp_i - R_UNIVERSAL_J_MOL_K, 1e-6)
                z_i = 1.0
            else:
                z_i = CP.PropsSI('Z', 'T', t_k, 'P', p_pa, clean_fluid)
                cp_i = CP.PropsSI('Cpmolar', 'T', t_k, 'P', p_pa, clean_fluid)
                cv_i = CP.PropsSI('Cvmolar', 'T', t_k, 'P', p_pa, clean_fluid)

            z_mix += y * z_i
            mw_mix += y * mw_i
            cp_mix += y * cp_i
            cv_mix += y * cv_i
        except Exception as pure_err:
            raise ValueError(f"Could not calculate pure properties for {fluid} at this state: {pure_err}")

    k_mix = cp_mix / cv_mix if cv_mix > 0 else COOLPROP_FALLBACK_DEFAULTS['k']
    return z_mix, mw_mix, k_mix


def get_coolprop_fluids():
    """Return a sorted list of all available CoolProp pure fluids."""
    if not COOLPROP_AVAILABLE:
        return []
    fluids_str = CP.get_global_param_string("FluidsList")
    fluids = sorted(fluids_str.split(","))
    if "Water" in fluids:
        fluids[fluids.index("Water")] = "Water (Steam)"
    return fluids
