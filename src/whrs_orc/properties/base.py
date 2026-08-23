from __future__ import annotations

from dataclasses import dataclass


def temp_c(temp_k: float) -> float:
    return temp_k - 273.15


def temp_k(temp_c_val: float) -> float:
    return temp_c_val + 273.15


def evaluate_linear_cp(cp_a: float, cp_b: float, temp_c_val: float) -> float:
    return cp_a + cp_b * temp_c_val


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
