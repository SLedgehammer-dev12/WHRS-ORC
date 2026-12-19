from __future__ import annotations

from dataclasses import dataclass

from whrs_orc.domain.models import FluidLimitSpec, FluidSpec
from whrs_orc.properties.base import PropertyResolution, evaluate_linear_cp, payload_float, temp_c, evaluate_dippr107_cp_mass
from whrs_orc.properties.catalog import THERMAL_OIL_BY_NAME, find_thermal_oil_record, require_backend
from whrs_orc.properties.thermal_oil_properties import _temp_k as _oil_temp_k  # reuse
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider as BaseOilProvider
from whrs_orc.solvers.numeric import bounded_root


def _temp_k(temp_c_val: float) -> float:
    return temp_c_val + 273.15


# Mapping of catalog thermal oils to thermo/chemicals pseudo-components for DIPPR
# Where exact commercial fluid is not a pure chemical, we map to its dominant chemistry
# for screening property estimation. Source: vendor SDS / literature.
THERMO_PSEUDO_MAP: dict[str, list[tuple[str, float]]] = {
    # Dowtherm A : 26.5% biphenyl + 73.5% diphenyl oxide (eutectic)
    "dowtherm_a": [("biphenyl", 0.265), ("diphenyl oxide", 0.735)],
    "dowtherm_g": [("diethylene glycol", 1.0)],  # representative
    "dowtherm_j": [("diethylbenzene", 1.0)],
    "dowtherm_q": [("diphenyl oxide", 1.0)],
    "dowtherm_t": [("diphenyl oxide", 1.0)],
    "therminol_vp1": [("biphenyl", 0.265), ("diphenyl oxide", 0.735)],
    "marlotherm_lh": [("diphenyl oxide", 1.0)],
    "marlotherm_sh": [("diphenyl oxide", 1.0)],
    # Therminol series
    "therminol_44": [("diphenyl oxide", 0.265), ("biphenyl", 0.735)],  # high-temp
    "therminol_55": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "therminol_59": [("diphenyl oxide", 0.65), ("biphenyl", 0.35)],
    "therminol_66": [("diphenyl oxide", 0.55), ("biphenyl", 0.45)],
    "therminol_72": [("diphenyl oxide", 0.50), ("biphenyl", 0.50)],
    "therminol_75": [("diphenyl oxide", 0.40), ("biphenyl", 0.60)],
    "therminol_d12": [("diethylene glycol", 1.0)],
    "therminol_lt": [("diphenyl oxide", 1.0)],
    # Marlotherm series
    "marlotherm_n": [("diphenyl oxide", 0.50), ("biphenyl", 0.50)],
    "marlotherm_xh": [("diphenyl oxide", 0.60), ("biphenyl", 0.40)],
    "marlotherm_shp": [("diphenyl oxide", 1.0)],
    # Globaltherm / other brands
    "globaltherm_om": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "globaltherm_syn": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "diphyl": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "hytherm_600": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "duratherm_600": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "paratherm_nf": [("white mineral oil", 1.0)],  # paraffinic
    "paratherm_he": [("white mineral oil", 1.0)],
    "multitherm_ig2": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    "syltherm_800": [("dimethyl polysiloxane", 1.0)],  # silicone
    "syltherm_xlt": [("dimethyl polysiloxane", 1.0)],
    "dowtherm_209": [("diphenyl oxide", 0.735), ("biphenyl", 0.265)],
    # For others without mapping we fallback to catalog linear cp
}


def _auto_detect_thermal_oil_composition(fluid: FluidSpec) -> list[tuple[str, float]] | None:
    """Attempt to auto-detect thermal oil composition from fluid metadata/payload.

    Checks for SDS composition data in payload or metadata.
    Expected format: {"sds_composition": [{"name": "biphenyl", "fraction": 0.265}, ...]}
    """
    payload = fluid.property_model.payload
    # Check for explicit SDS composition in payload
    sds_comp = payload.get("sds_composition")
    if isinstance(sds_comp, list) and sds_comp:
        components = []
        for item in sds_comp:
            if isinstance(item, dict) and "name" in item and "fraction" in item:
                components.append((str(item["name"]), float(item["fraction"])))
        if components:
            total = sum(f for _, f in components)
            if abs(total - 1.0) < 1e-6:
                return components
            # Normalize
            return [(n, f/total) for n, f in components]

    # Check metadata for composition
    metadata = fluid.metadata or {}
    sds_comp = metadata.get("sds_composition")
    if isinstance(sds_comp, list) and sds_comp:
        components = []
        for item in sds_comp:
            if isinstance(item, dict) and "name" in item and "fraction" in item:
                components.append((str(item["name"]), float(item["fraction"])))
        if components:
            total = sum(f for _, f in components)
            if abs(total - 1.0) < 1e-6:
                return components
            return [(n, f/total) for n, f in components]

    return None


from functools import lru_cache


@lru_cache(maxsize=1024)
def _thermo_mixture_cp_j_kg_k_cached(key: str, temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    # key is "name1:frac1,name2:frac2"
    components: list[tuple[str, float]] = []
    for part in key.split(","):
        if not part:
            continue
        name, frac = part.split(":")
        components.append((name, float(frac)))
    return _thermo_mixture_cp_j_kg_k_no_cache(components, temp_k, pressure_pa)


def _thermo_mixture_cp_j_kg_k_no_cache(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    try:
        from thermo import Chemical, Mixture  # type: ignore

        if len(components) == 1:
            chem = Chemical(components[0][0], T=temp_k, P=pressure_pa)
            if chem.Cp is None:
                return None
            return float(chem.Cp)
        names = [c[0] for c in components]
        zs = [c[1] for c in components]
        mix = Mixture(names, zs=zs, T=temp_k, P=pressure_pa)
        if mix.Cp is None:
            return None
        return float(mix.Cp)
    except Exception:
        return None


def _thermo_mixture_cp_j_kg_k(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    # Round temp to 0.2K for cache effectiveness (screening integral step ~ few K)
    key = ",".join(f"{n}:{f:.4f}" for n, f in components)
    return _thermo_mixture_cp_j_kg_k_cached(key, round(temp_k, 1), round(pressure_pa, -2))


@lru_cache(maxsize=1024)
def _thermo_density_kg_m3_cached(key: str, temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    components: list[tuple[str, float]] = []
    for part in key.split(","):
        if not part:
            continue
        name, frac = part.split(":")
        components.append((name, float(frac)))
    return _thermo_density_kg_m3_no_cache(components, temp_k, pressure_pa)


def _thermo_density_kg_m3_no_cache(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    try:
        from thermo import Chemical, Mixture  # type: ignore

        if len(components) == 1:
            chem = Chemical(components[0][0], T=temp_k, P=pressure_pa)
            return float(chem.rho) if chem.rho is not None else None
        names = [c[0] for c in components]
        zs = [c[1] for c in components]
        mix = Mixture(names, zs=zs, T=temp_k, P=pressure_pa)
        return float(mix.rho) if mix.rho is not None else None
    except Exception:
        return None


def _thermo_density_kg_m3(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    key = ",".join(f"{n}:{f:.4f}" for n, f in components)
    return _thermo_density_kg_m3_cached(key, round(temp_k, 1), round(pressure_pa, -2))


@lru_cache(maxsize=1024)
def _thermo_viscosity_pa_s_cached(key: str, temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    components: list[tuple[str, float]] = []
    for part in key.split(","):
        if not part:
            continue
        name, frac = part.split(":")
        components.append((name, float(frac)))
    return _thermo_viscosity_pa_s_no_cache(components, temp_k, pressure_pa)


def _thermo_viscosity_pa_s_no_cache(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    try:
        from thermo import Chemical, Mixture  # type: ignore

        if len(components) == 1:
            chem = Chemical(components[0][0], T=temp_k, P=pressure_pa)
            return float(chem.mu) if chem.mu is not None else None
        names = [c[0] for c in components]
        zs = [c[1] for c in components]
        mix = Mixture(names, zs=zs, T=temp_k, P=pressure_pa)
        return float(mix.mu) if mix.mu is not None else None
    except Exception:
        return None


def _thermo_viscosity_pa_s(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    key = ",".join(f"{n}:{f:.4f}" for n, f in components)
    return _thermo_viscosity_pa_s_cached(key, round(temp_k, 1), round(pressure_pa, -2))


@lru_cache(maxsize=1024)
def _thermo_conductivity_w_mk_cached(key: str, temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    components: list[tuple[str, float]] = []
    for part in key.split(","):
        if not part:
            continue
        name, frac = part.split(":")
        components.append((name, float(frac)))
    return _thermo_conductivity_w_mk_no_cache(components, temp_k, pressure_pa)


def _thermo_conductivity_w_mk_no_cache(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    try:
        from thermo import Chemical, Mixture  # type: ignore

        if len(components) == 1:
            chem = Chemical(components[0][0], T=temp_k, P=pressure_pa)
            return float(chem.k) if chem.k is not None else None
        names = [c[0] for c in components]
        zs = [c[1] for c in components]
        mix = Mixture(names, zs=zs, T=temp_k, P=pressure_pa)
        return float(mix.k) if mix.k is not None else None
    except Exception:
        return None


def _thermo_conductivity_w_mk(components: list[tuple[str, float]], temp_k: float, pressure_pa: float = 101325.0) -> float | None:
    key = ",".join(f"{n}:{f:.4f}" for n, f in components)
    return _thermo_conductivity_w_mk_cached(key, round(temp_k, 1), round(pressure_pa, -2))


@dataclass(slots=True)
class ThermoOilState:
    temp_k: float
    cp_j_kg_k: float
    rho_kg_m3: float | None
    mu_pa_s: float | None
    k_w_mk: float | None
    pr: float | None
    source: str


class ThermalOilDetailedProvider(BaseOilProvider):
    """Faz A mandatory thermo/ht based thermal-oil provider.

    Extends the base catalog linear provider with DIPPR via thermo/chemicals
    and ht correlations. Falls back to catalog correlation when no thermo mapping
    exists, but records source as `correlation` vs `thermo_dippr`.
    """

    def _thermo_components(self, fluid: FluidSpec) -> list[tuple[str, float]] | None:
        # check payload thermo_name first
        payload_name = fluid.property_model.payload.get("thermo_name")
        if payload_name and isinstance(payload_name, str):
            return [(payload_name, 1.0)]
        # check catalog record's thermo_name
        record = self.metadata(fluid)
        if record and record.get("thermo_name"):
            return [(str(record["thermo_name"]), 1.0)]
        # check pseudo map by id
        fluid_id_lower = fluid.fluid_id.lower()
        if fluid_id_lower in THERMO_PSEUDO_MAP:
            return THERMO_PSEUDO_MAP[fluid_id_lower]
        display_lower = fluid.display_name.lower().replace(" ", "_").replace("-", "_")
        if display_lower in THERMO_PSEUDO_MAP:
            return THERMO_PSEUDO_MAP[display_lower]
        # check for auto-detected SDS composition
        auto_comp = _auto_detect_thermal_oil_composition(fluid)
        if auto_comp is not None:
            return auto_comp
        return None

    def cp_j_kg_k(self, fluid: FluidSpec, temp_k: float, pressure_pa: float | None = None) -> PropertyResolution:
        # payload overrides always first (manual)
        payload = fluid.property_model.payload
        cp_const = payload_float(payload, "cp_const_j_kg_k")
        if cp_const is not None:
            return PropertyResolution(cp_const, "manual")
        cp_a = payload_float(payload, "cp_a")
        cp_b = payload_float(payload, "cp_b")
        if cp_a is not None and cp_b is not None:
            return PropertyResolution(evaluate_linear_cp(cp_a, cp_b, temp_c(temp_k)), "manual_correlation")
        # DIPPR Eq 107 for manual fluids
        cp_dippr_a = payload_float(payload, "cp_dippr_a")
        cp_dippr_b = payload_float(payload, "cp_dippr_b")
        cp_dippr_c = payload_float(payload, "cp_dippr_c")
        cp_dippr_d = payload_float(payload, "cp_dippr_d")
        mol_weight = payload_float(payload, "mol_weight_kg_mol")
        if cp_dippr_a is not None and cp_dippr_b is not None and cp_dippr_c is not None and cp_dippr_d is not None and mol_weight is not None:
            return PropertyResolution(
                evaluate_dippr107_cp_mass(cp_dippr_a, cp_dippr_b, cp_dippr_c, cp_dippr_d, temp_k, mol_weight),
                "manual_dippr107"
            )

        components = self._thermo_components(fluid)
        if components is not None:
            # require thermo for this path, but if not installed we fallback (already mandatory)
            try:
                require_backend("thermo")
                require_backend("chemicals")
                val = _thermo_mixture_cp_j_kg_k(components, temp_k, pressure_pa or 101325.0)
                if val is not None and 500.0 < val < 5000.0:  # sanity bounds for thermal oil cp
                    return PropertyResolution(val, "thermo_dippr")
            except Exception:
                pass

        # fallback to catalog linear
        record = self.metadata(fluid)
        if record is not None:
            return PropertyResolution(
                evaluate_linear_cp(float(record["cp_a"]), float(record["cp_b"]), temp_c(temp_k)),
                str(record.get("backend", "correlation")),
            )
        raise ValueError(f"Thermal oil properties are not available for `{fluid.display_name}`.")

    def density_kg_m3_detailed(self, fluid: FluidSpec, temp_k: float) -> float | None:
        components = self._thermo_components(fluid)
        if components is not None:
            val = _thermo_density_kg_m3(components, temp_k)
            # thermo may return vapor density at high T/low P; validate liquid range
            if val is not None and 500.0 < val < 1500.0:
                return val
        return super().density_kg_m3(fluid)

    def dynamic_viscosity_pa_s_detailed(self, fluid: FluidSpec, temp_k: float) -> float | None:
        components = self._thermo_components(fluid)
        if components is not None:
            val = _thermo_viscosity_pa_s(components, temp_k)
            if val is not None and 1e-5 < val < 0.1:
                return val
        return super().dynamic_viscosity_pa_s(fluid, temp_k)

    def thermal_conductivity_w_mk_detailed(self, fluid: FluidSpec, temp_k: float) -> float | None:
        components = self._thermo_components(fluid)
        if components is not None:
            val = _thermo_conductivity_w_mk(components, temp_k)
            if val is not None and 0.05 < val < 0.5:
                return val
        return super().thermal_conductivity_w_mk(fluid)

    def state(self, fluid: FluidSpec, temp_k: float, pressure_pa: float = 400_000.0) -> ThermoOilState:
        cp_res = self.cp_j_kg_k(fluid, temp_k)
        # For high-T oil, use elevated pressure to stay liquid (avoid vapor extrapolation at 1 atm)
        effective_p = pressure_pa if temp_k < 500.0 else max(pressure_pa, 400_000.0)
        rho = self.density_kg_m3_detailed(fluid, temp_k)
        # If rho indicates vapor (low), retry with higher pressure
        if rho is None or rho < 500.0:
            rho = _thermo_density_kg_m3(self._thermo_components(fluid) or [], temp_k, pressure_pa=400_000.0)  # type: ignore
            if rho is None or rho < 500.0:
                rho = super().density_kg_m3(fluid)
        mu = self.dynamic_viscosity_pa_s_detailed(fluid, temp_k)
        if mu is None or mu < 5e-05:
            # retry with higher pressure for liquid viscosity
            comps = self._thermo_components(fluid)
            if comps is not None:
                mu_candidate = _thermo_viscosity_pa_s(comps, temp_k, pressure_pa=400_000.0)
                if mu_candidate is not None and mu_candidate > 5e-05:
                    mu = mu_candidate
                else:
                    mu = super().dynamic_viscosity_pa_s(fluid, temp_k)
        k = self.thermal_conductivity_w_mk_detailed(fluid, temp_k)
        pr = None
        if mu is not None and k is not None and rho is not None:
            # Pr = mu*cp/k
            try:
                pr = mu * cp_res.value / k if k > 0 else None
            except Exception:
                pr = None
        return ThermoOilState(
            temp_k=temp_k,
            cp_j_kg_k=cp_res.value,
            rho_kg_m3=rho,
            mu_pa_s=mu,
            k_w_mk=k,
            pr=pr,
            source=cp_res.source,
        )

    def prandtl_number(self, fluid: FluidSpec, temp_k: float) -> float | None:
        return self.state(fluid, temp_k).pr

    def heat_transfer_coefficient_w_m2k(
        self,
        fluid: FluidSpec,
        temp_k: float,
        velocity_m_s: float,
        hydraulic_diameter_m: float,
        pressure_pa: float = 101325.0,
    ) -> float | None:
        """Screening HTC via ht correlations (Nu_conv_internal).

        Uses ht.Nu_conv_internal for turbulent internal flow as screening estimate.
        Returns None if properties insufficient.
        """
        try:
            require_backend("ht")
            import ht  # type: ignore

            state = self.state(fluid, temp_k, pressure_pa)
            if state.rho_kg_m3 is None or state.mu_pa_s is None or state.k_w_mk is None or state.pr is None:
                return None
            if state.mu_pa_s <= 0 or state.k_w_mk <= 0:
                return None
            re = state.rho_kg_m3 * velocity_m_s * hydraulic_diameter_m / state.mu_pa_s
            if re <= 0:
                return None
            nu = ht.Nu_conv_internal(re, state.pr)
            h = nu * state.k_w_mk / hydraulic_diameter_m
            return float(h) if h is not None and h > 0 else None
        except Exception:
            return None

    # Override heat_gain to use detailed cp if available (still integrated)
    def heat_gain_j_kg(self, fluid: FluidSpec, inlet_temp_k: float, outlet_temp_k: float) -> PropertyResolution:
        from whrs_orc.properties.base import integrate_trapezoidal

        # Use detailed cp integration with 16 segments (screening accuracy, 4x faster)
        cp_mid_source = self.cp_j_kg_k(fluid, 0.5 * (inlet_temp_k + outlet_temp_k)).source

        def cp_fn(tk: float) -> float:
            return self.cp_j_kg_k(fluid, tk).value

        val = integrate_trapezoidal(inlet_temp_k, outlet_temp_k, cp_fn, segments=16)
        return PropertyResolution(val, cp_mid_source)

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
            lambda tk: self.heat_gain_j_kg(fluid, inlet_temp_k, tk).value,
            lower,
            upper,
            target_heat_gain_j_kg,
            tolerance=tolerance_j_kg,
            rel_tolerance=1.0e-6,
        )
