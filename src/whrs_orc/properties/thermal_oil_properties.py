from __future__ import annotations

import math
from dataclasses import dataclass

from whrs_orc.domain.models import FluidLimitSpec, FluidSpec
from whrs_orc.properties.catalog import THERMAL_OIL_BY_NAME, find_thermal_oil_record
from whrs_orc.solvers.numeric import bounded_root


def _temp_c(temp_k: float) -> float:
    return temp_k - 273.15


def _temp_k(temp_c: float) -> float:
    return temp_c + 273.15


def _integrate_entropy(temp_start_k: float, temp_end_k: float, cp_function, *, segments: int = 32) -> float:
    """Integrate Cp/T dT for entropy change of incompressible substance."""
    import math
    if temp_start_k == temp_end_k:
        return 0.0
    step = (temp_end_k - temp_start_k) / segments
    total = 0.0
    for index in range(segments):
        t_1 = temp_start_k + index * step
        t_2 = t_1 + step
        cp_avg = 0.5 * (cp_function(t_1) + cp_function(t_2))
        total += cp_avg * math.log(t_2 / t_1) if t_2 > t_1 else 0.0
    return total


def _walther_viscosity_cst(record: dict[str, object], temp_k: float) -> float | None:
    v40 = record.get("viscosity_cst_40c")
    v100 = record.get("viscosity_cst_100c")
    if v40 is None or v100 is None or float(v40) <= 0.0 or float(v100) <= 0.0:
        return None
    import math

    def loglog(viscosity: float) -> float:
        return math.log10(math.log10(viscosity + 0.7))

    t_40_k = 313.15
    t_100_k = 373.15
    slope = (loglog(float(v100)) - loglog(float(v40))) / (math.log10(t_100_k) - math.log10(t_40_k))
    intercept = loglog(float(v40)) - slope * math.log10(t_40_k)
    temp_k_clamped = max(t_40_k, temp_k)
    viscosity_cst = 10.0 ** (10.0 ** (intercept + slope * math.log10(temp_k_clamped))) - 0.7
    return max(viscosity_cst, 0.1)


def _evaluate_linear_cp(cp_a: float, cp_b: float, temp_c: float) -> float:
    return cp_a + cp_b * temp_c


def _integrate(temp_start_k: float, temp_end_k: float, cp_function, *, segments: int = 32) -> float:
    if temp_start_k == temp_end_k:
        return 0.0
    step = (temp_end_k - temp_start_k) / segments
    total = 0.0
    for index in range(segments):
        t_1 = temp_start_k + index * step
        t_2 = t_1 + step
        total += 0.5 * (cp_function(t_1) + cp_function(t_2)) * (t_2 - t_1)
    return total


def _payload_float(payload: dict[str, float | int | str | bool], key: str) -> float | None:
    value = payload.get(key)
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


@dataclass(slots=True)
class PropertyResolution:
    value: float
    source: str


class ThermalOilPropertyProvider:
    def list_thermal_oils(self) -> list[dict[str, object]]:
        return list(THERMAL_OIL_BY_NAME.values())

    def metadata(self, fluid: FluidSpec) -> dict[str, object] | None:
        return find_thermal_oil_record(fluid.fluid_id) or find_thermal_oil_record(fluid.display_name)

    def density_kg_m3(self, fluid: FluidSpec) -> float | None:
        payload_density = _payload_float(fluid.property_model.payload, "density_kg_m3")
        if payload_density is not None:
            return payload_density
        record = self.metadata(fluid)
        if record is not None and record.get("density_kg_m3") is not None:
            return float(record["density_kg_m3"])
        return None

    def limits(self, fluid: FluidSpec) -> FluidLimitSpec | None:
        if fluid.limits is not None:
            return fluid.limits
        record = self.metadata(fluid)
        if record is None:
            return None
        return FluidLimitSpec(
            min_bulk_temp_k=_temp_k(float(record["t_min_c"])) if record.get("t_min_c") is not None else None,
            max_bulk_temp_k=_temp_k(float(record["max_bulk_temp_c"])) if record.get("max_bulk_temp_c") is not None else None,
            max_film_temp_k=_temp_k(float(record["max_film_temp_c"])) if record.get("max_film_temp_c") is not None else None,
        )

    def dynamic_viscosity_pa_s(self, fluid: FluidSpec, temp_k: float) -> float | None:
        record = self.metadata(fluid)
        if record is None:
            return None
        viscosity_cst = _walther_viscosity_cst(record, temp_k)
        if viscosity_cst is None:
            return None
        density = self.density_kg_m3(fluid)
        if density is None:
            return None
        return viscosity_cst * density * 1.0e-6

    def thermal_conductivity_w_mk(self, fluid: FluidSpec) -> float | None:
        record = self.metadata(fluid)
        if record is None or record.get("thermal_conductivity_w_mk") is None:
            return None
        return float(record["thermal_conductivity_w_mk"])

    def vapor_pressure_pa(self, fluid: FluidSpec) -> float | None:
        record = self.metadata(fluid)
        if record is None or record.get("p_sat_pa_at_max_bulk_temp") is None:
            return None
        return float(record["p_sat_pa_at_max_bulk_temp"])

    def max_film_temp_k(self, fluid: FluidSpec) -> float | None:
        record = self.metadata(fluid)
        if record is None or record.get("max_film_temp_c") is None:
            return None
        return _temp_k(float(record["max_film_temp_c"]))

    def cp_j_kg_k(self, fluid: FluidSpec, temp_k: float, pressure_pa: float | None = None) -> PropertyResolution:
        payload = fluid.property_model.payload
        cp_const = _payload_float(payload, "cp_const_j_kg_k")
        if cp_const is not None:
            return PropertyResolution(cp_const, "manual")

        cp_a = _payload_float(payload, "cp_a")
        cp_b = _payload_float(payload, "cp_b")
        if cp_a is not None and cp_b is not None:
            return PropertyResolution(_evaluate_linear_cp(cp_a, cp_b, _temp_c(temp_k)), "manual_correlation")

        record = self.metadata(fluid)
        if record is not None:
            return PropertyResolution(
                _evaluate_linear_cp(float(record["cp_a"]), float(record["cp_b"]), _temp_c(temp_k)),
                str(record.get("backend", "correlation")),
            )

        raise ValueError(f"Thermal oil properties are not available for `{fluid.display_name}`.")

    def entropy_j_kg_k(self, fluid: FluidSpec, temp_k: float) -> PropertyResolution:
        """Entropy of thermal oil at given temperature (incompressible liquid, ref at 298.15 K)."""
        payload = fluid.property_model.payload
        cp_const = _payload_float(payload, "cp_const_j_kg_k")
        if cp_const is not None:
            return PropertyResolution(cp_const * math.log(temp_k / 298.15), "manual")

        cp_a = _payload_float(payload, "cp_a")
        cp_b = _payload_float(payload, "cp_b")
        if cp_a is not None and cp_b is not None:
            return PropertyResolution(cp_a * math.log(temp_k / 298.15) + cp_b * (temp_k - 298.15), "manual_correlation")

        record = self.metadata(fluid)
        if record is not None:
            cp_a_rec = float(record["cp_a"])
            cp_b_rec = float(record["cp_b"])
            return PropertyResolution(cp_a_rec * math.log(temp_k / 298.15) + cp_b_rec * (temp_k - 298.15), str(record.get("backend", "correlation")))

        raise ValueError(f"Thermal oil properties are not available for `{fluid.display_name}`.")

    def heat_gain_j_kg(self, fluid: FluidSpec, inlet_temp_k: float, outlet_temp_k: float) -> PropertyResolution:
        value = _integrate(inlet_temp_k, outlet_temp_k, lambda temp_k: self.cp_j_kg_k(fluid, temp_k).value)
        cp_mid = self.cp_j_kg_k(fluid, 0.5 * (inlet_temp_k + outlet_temp_k))
        return PropertyResolution(value, cp_mid.source)

    def solve_outlet_temp_k(
        self,
        fluid: FluidSpec,
        inlet_temp_k: float,
        target_heat_gain_j_kg: float,
        *,
        upper_bound_temp_k: float | None = None,
        tolerance_j_kg: float = 1.0,
    ) -> tuple[float, float]:
        if target_heat_gain_j_kg <= 0.0:
            return inlet_temp_k, 0.0

        record_limits = self.limits(fluid)
        max_bulk_temp_k = upper_bound_temp_k or (record_limits.max_bulk_temp_k if record_limits is not None else None) or (inlet_temp_k + 400.0)
        lower = inlet_temp_k
        upper = max(max_bulk_temp_k, inlet_temp_k)
        achievable = self.heat_gain_j_kg(fluid, inlet_temp_k, upper).value
        if achievable <= target_heat_gain_j_kg:
            return upper, achievable

        return bounded_root(
            lambda temp_k: self.heat_gain_j_kg(fluid, inlet_temp_k, temp_k).value,
            lower,
            upper,
            target_heat_gain_j_kg,
            tolerance=tolerance_j_kg,
            rel_tolerance=1.0e-6,
        )

