from __future__ import annotations

from dataclasses import dataclass


def temp_c(temp_k: float) -> float:
    return temp_k - 273.15


def temp_k(temp_c_val: float) -> float:
    return temp_c_val + 273.15


def evaluate_linear_cp(cp_a: float, cp_b: float, temp_c_val: float) -> float:
    return cp_a + cp_b * temp_c_val


def evaluate_dippr107_cp(cp_a: float, cp_b: float, cp_c: float, cp_d: float, temp_k: float) -> float:
    """DIPPR Equation 107: Cp = A + B*T + C*T^2 + D*T^3

    Args:
        cp_a, cp_b, cp_c, cp_d: Coefficients (A, B, C, D) in J/mol/K, with T in K
        temp_k: Temperature in Kelvin

    Returns:
        Cp in J/mol/K
    """
    return cp_a + cp_b * temp_k + cp_c * temp_k**2 + cp_d * temp_k**3


def evaluate_dippr107_cp_mass(
    cp_a: float, cp_b: float, cp_c: float, cp_d: float, temp_k: float, mol_weight_kg_mol: float
) -> float:
    """DIPPR Eq 107 converted to mass basis (J/kg/K).

    Args:
        cp_a, cp_b, cp_c, cp_d: DIPPR 107 coefficients in J/mol/K
        temp_k: Temperature in K
        mol_weight_kg_mol: Molecular weight in kg/mol

    Returns:
        Cp in J/kg/K
    """
    cp_molar = evaluate_dippr107_cp(cp_a, cp_b, cp_c, cp_d, temp_k)
    return cp_molar / mol_weight_kg_mol


def payload_float(payload: dict[str, float | int | str | bool], key: str) -> float | None:
    value = payload.get(key)
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def integrate_trapezoidal(
    temp_start_k: float,
    temp_end_k: float,
    cp_function,
    *,
    segments: int = 32,
) -> float:
    if temp_start_k == temp_end_k:
        return 0.0
    step = (temp_end_k - temp_start_k) / segments
    total = 0.0
    for index in range(segments):
        t_1 = temp_start_k + index * step
        t_2 = t_1 + step
        total += 0.5 * (cp_function(t_1) + cp_function(t_2)) * (t_2 - t_1)
    return total


@dataclass(slots=True)
class PropertyResolution:
    value: float
    source: str
