import math

# API 520 Standard Effective Orifice Areas (sq. inch)
API_ORIFICE_AREAS = {
    'D': 0.110,
    'E': 0.196,
    'F': 0.307,
    'G': 0.503,
    'H': 0.785,
    'J': 1.287,
    'K': 1.838,
    'L': 2.853,
    'M': 3.60,
    'N': 4.34,
    'P': 6.38,
    'Q': 11.05,
    'R': 16.0,
    'T': 26.0
}

def select_orifice(required_area_sq_in):
    """
    Selects the next largest standard API orifice area.
    Raises ValueError if input is NaN, inf, or negative.
    """
    if not isinstance(required_area_sq_in, (int, float)):
        raise ValueError(f"Required area must be a number (got {type(required_area_sq_in).__name__})")
    if math.isnan(required_area_sq_in) or math.isinf(required_area_sq_in):
        raise ValueError(f"Required area is invalid: {required_area_sq_in}")
    if required_area_sq_in < 0:
        raise ValueError(f"Required area must be non-negative (got {required_area_sq_in})")

    selected_letter = None
    selected_area = None
    
    for letter, area in API_ORIFICE_AREAS.items():
        if area >= required_area_sq_in:
            selected_letter = letter
            selected_area = area
            break
            
    if selected_letter is None:
        return 'Multiple Valves Required', required_area_sq_in
        
    return selected_letter, selected_area


API_526_DESIGNATIONS = {
    'D': '1 D 2',
    'E': '1 E 2',
    'F': '1.5 F 2',
    'G': '1.5 G 3',
    'H': '1.5 H 3',
    'J': '2 J 3',
    'K': '3 K 4',
    'L': '3 L 4',
    'M': '4 M 6',
    'N': '4 N 6',
    'P': '4 P 6',
    'Q': '6 Q 8',
    'R': '6 R 8',
    'T': '8 T 10',
}


def get_api_526_designation(letter: str) -> str:
    """Return standard API 526 inlet x orifice x outlet designation (e.g. '4 P 6')."""
    if not letter:
        return ""
    return API_526_DESIGNATIONS.get(str(letter).strip().upper(), "")


def calculate_rated_capacity(
    required_area_sqin: float,
    selected_area_sqin: float,
    relieving_flow: float,
    num_valves: int = 1,
) -> dict:
    """Compute rated capacity scaled by selected (or non-standard) orifice area."""
    for name, val in (
        ("required_area_sqin", required_area_sqin),
        ("selected_area_sqin", selected_area_sqin),
        ("relieving_flow", relieving_flow),
    ):
        if not isinstance(val, (int, float)) or math.isnan(val) or math.isinf(val) or val <= 0:
            raise ValueError(f"{name} must be a positive finite number (got {val!r})")
    if not isinstance(num_valves, int) or num_valves < 1:
        raise ValueError(f"num_valves must be >= 1 (got {num_valves!r})")

    capacity_ratio = float(selected_area_sqin) / float(required_area_sqin)
    per_valve_flow = float(relieving_flow) / num_valves
    rated_flow_per_valve = per_valve_flow * capacity_ratio
    rated_flow_total = rated_flow_per_valve * num_valves
    return {
        "rated_flow_per_valve": rated_flow_per_valve,
        "rated_flow_total": rated_flow_total,
        "capacity_ratio": capacity_ratio,
        "undersized": float(selected_area_sqin) < float(required_area_sqin),
    }


def check_bellows_low_set_pressure(valve_type: str, set_pressure_psig) -> str | None:
    """Warn when balanced bellows valve is specified at set pressure <= 50 psig."""
    if valve_type == "balanced_bellows" and set_pressure_psig is not None:
        try:
            pset = float(set_pressure_psig)
        except (TypeError, ValueError):
            return None
        if math.isfinite(pset) and pset <= 50.0:
            return (
                "Balanced Bellows vanalar 50 psig (3.45 barg) ve alti set basinclarinda onerilmez; "
                "Conventional veya Pilot vana degerlendirin."
            )
    return None
