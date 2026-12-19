from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from whrs_orc.domain.models import FluidSpec, PropertyBackend
from whrs_orc.properties.base import PropertyResolution, payload_float, temp_c, evaluate_dippr107_cp_mass
from whrs_orc.properties.catalog import find_working_fluid_record, require_backend
from whrs_orc.solvers.numeric import bounded_root


def _evaluate_linear_cp(cp_a: float, cp_b: float, temp_c_val: float) -> float:
    return cp_a + cp_b * temp_c_val


def _resolve_coolprop_name(fluid: FluidSpec) -> str | None:
    # priority: metadata coolprop_name > fluid_id/display_name lookup > fluid_id itself
    if fluid.metadata.get("coolprop_name"):
        return str(fluid.metadata["coolprop_name"])
    record = find_working_fluid_record(fluid.fluid_id) or find_working_fluid_record(fluid.display_name)
    if record is not None:
        return str(record["coolprop_name"])
    # fallback: fluid_id may already be CoolProp name (e.g. R245fa)
    candidate = fluid.fluid_id.strip()
    if candidate:
        return candidate
    return None


@dataclass(slots=True)
class SaturationProperties:
    pressure_pa: float
    t_sat_k: float
    h_liq_j_kg: float
    h_vap_j_kg: float
    h_fg_j_kg: float
    s_liq_j_kg_k: float
    s_vap_j_kg_k: float
    rho_liq_kg_m3: float
    rho_vap_kg_m3: float
    source: str = "coolprop_heos"


@dataclass(slots=True)
class CoolPropState:
    temp_k: float
    pressure_pa: float
    enthalpy_j_kg: float
    entropy_j_kg_k: float
    density_kg_m3: float
    cp_j_kg_k: float | None
    quality: float | None
    phase: str | None


class WorkingFluidDetailedProvider:
    """CoolProp HEOS based working-fluid property provider (Faz A mandatory).

    Provides true enthalpy/entropy/density via Helmholtz EOS, supporting
    two-phase and supercritical regions. Falls back to linear cp only when
    CoolProp route is explicitly disabled (MANUAL backend).
    """

    def _require_coolprop(self) -> None:
        require_backend("coolprop")

    @staticmethod
    @lru_cache(maxsize=1)
    def _coolprop_props():
        from CoolProp.CoolProp import PropsSI  # type: ignore

        return PropsSI

    @staticmethod
    @lru_cache(maxsize=1)
    def _coolprop_phase_si():
        from CoolProp.CoolProp import PhaseSI  # type: ignore

        return PhaseSI

    def coolprop_name(self, fluid: FluidSpec) -> str:
        name = _resolve_coolprop_name(fluid)
        if not name:
            raise ValueError(f"Working-fluid CoolProp mapping not found for `{fluid.display_name}` (id={fluid.fluid_id}).")
        return name

    def _safe_props(self, name: str, output: str, temp_k: float, pressure_pa: float) -> float | None:
        props = self._coolprop_props()
        try:
            return float(props(output, "T", temp_k, "P", pressure_pa, name))
        except Exception:
            # Handle saturation ambiguity: if T is within 0.5K of Tsat, fallback to saturated liquid
            try:
                tsat = float(props("T", "P", pressure_pa, "Q", 0, name))
                if abs(temp_k - tsat) < 0.5:
                    # Choose saturated liquid for subcooled approach
                    return float(props(output, "P", pressure_pa, "Q", 0, name))
            except Exception:
                pass
            return None

    def state(self, fluid: FluidSpec, temp_k: float, pressure_pa: float) -> CoolPropState:
        self._require_coolprop()
        name = self.coolprop_name(fluid)
        props = self._coolprop_props()
        h = self._safe_props(name, "H", temp_k, pressure_pa)
        s = self._safe_props(name, "S", temp_k, pressure_pa)
        rho = self._safe_props(name, "D", temp_k, pressure_pa)
        cp = self._safe_props(name, "C", temp_k, pressure_pa)
        if h is None or s is None or rho is None or cp is None:
            raise ValueError(f"CoolProp HEOS lookup failed for `{name}` at T={temp_k:.1f} K P={pressure_pa:.0f} Pa")
        try:
            q = float(props("Q", "T", temp_k, "P", pressure_pa, name))
            if q < -1e-6 or q > 1.000001:
                q = None
            elif q < 0.0:
                q = 0.0
            elif q > 1.0:
                q = 1.0
        except Exception:
            q = None
        try:
            phase = str(props("Phase", "T", temp_k, "P", pressure_pa, name))
        except Exception:
            phase = None
        return CoolPropState(
            temp_k=temp_k,
            pressure_pa=pressure_pa,
            enthalpy_j_kg=h,
            entropy_j_kg_k=s,
            density_kg_m3=rho,
            cp_j_kg_k=cp,
            quality=q,
            phase=phase,
        )

    def cp_j_kg_k(self, fluid: FluidSpec, temp_k: float, pressure_pa: float | None = None) -> PropertyResolution:
        payload = fluid.property_model.payload
        cp_const = payload_float(payload, "cp_const_j_kg_k")
        if cp_const is not None:
            return PropertyResolution(cp_const, "manual")
        cp_a = payload_float(payload, "cp_a")
        cp_b = payload_float(payload, "cp_b")
        if cp_a is not None and cp_b is not None:
            return PropertyResolution(_evaluate_linear_cp(cp_a, cp_b, temp_c(temp_k)), "manual_correlation")
        # DIPPR Eq 107: cp = A + B*T + C*T^2 + D*T^3 (in J/mol/K)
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
        # COOLPROP path: respect backend selection
        if fluid.property_model.backend_id in {PropertyBackend.COOLPROP, PropertyBackend.AUTO}:
            state = self.state(fluid, temp_k, pressure_pa or 101_325.0)
            if state.cp_j_kg_k is None:
                raise ValueError(f"Specific heat cp is undefined for `{fluid.display_name}` at T={temp_k:.1f} K.")
            return PropertyResolution(state.cp_j_kg_k, "coolprop_heos")
        # MANUAL without payload -> error (no silent fallback)
        raise ValueError(
            f"Working-fluid properties not available for `{fluid.display_name}`. "
            "Provide manual cp payload or use COOLPROP/AUTO backend with a catalog fluid."
        )

    def enthalpy_j_kg(self, fluid: FluidSpec, temp_k: float, pressure_pa: float) -> PropertyResolution:
        payload = fluid.property_model.payload
        # manual payload does not carry enthalpy EOS, use linear cp integration fallback
        if payload_float(payload, "cp_const_j_kg_k") is not None or (
            payload_float(payload, "cp_a") is not None and payload_float(payload, "cp_b") is not None
        ):
            # For manual case we cannot provide absolute h; return cp-based surrogate with warning source
            # Caller should use heat_gain_j_kg instead for manual.
            state = None
            raise ValueError("Manual cp backend does not support absolute enthalpy; use heat_gain_j_kg.")
        self._require_coolprop()
        state = self.state(fluid, temp_k, pressure_pa)
        return PropertyResolution(state.enthalpy_j_kg, "coolprop_heos")

    def entropy_j_kg_k(self, fluid: FluidSpec, temp_k: float, pressure_pa: float) -> PropertyResolution:
        self._require_coolprop()
        state = self.state(fluid, temp_k, pressure_pa)
        return PropertyResolution(state.entropy_j_kg_k, "coolprop_heos")

    def density_kg_m3(self, fluid: FluidSpec, temp_k: float, pressure_pa: float) -> PropertyResolution:
        self._require_coolprop()
        state = self.state(fluid, temp_k, pressure_pa)
        return PropertyResolution(state.density_kg_m3, "coolprop_heos")

    def _safe_enthalpy(self, fluid_name: str, temp_k: float, pressure_pa: float) -> float | None:
        props = self._coolprop_props()
        try:
            return float(props("H", "T", temp_k, "P", pressure_pa, fluid_name))
        except Exception:
            # Saturation point ambiguity: try to resolve via Q
            try:
                # Determine Tsat at this pressure
                tsat = float(props("T", "P", pressure_pa, "Q", 0, fluid_name))
                if abs(temp_k - tsat) < 0.5:
                    # At saturation, choose vapor enthalpy if temp slightly above tsat
                    if temp_k >= tsat:
                        return float(props("H", "P", pressure_pa, "Q", 1, fluid_name))
                    return float(props("H", "P", pressure_pa, "Q", 0, fluid_name))
            except Exception:
                pass
            return None

    def heat_gain_j_kg(
        self,
        fluid: FluidSpec,
        inlet_temp_k: float,
        outlet_temp_k: float,
        pressure_pa: float | None = None,
    ) -> PropertyResolution:
        """Heat gain per mass between two states at same pressure (isobaric).

        For CoolProp fluids uses enthalpy difference (exact, includes latent heat).
        For manual fluids uses cp integration.
        DIPPR Eq 107: polynomial Cp integration.
        """
        pressure_pa = pressure_pa or 101_325.0
        payload = fluid.property_model.payload
        cp_const = payload_float(payload, "cp_const_j_kg_k")
        cp_a = payload_float(payload, "cp_a")
        cp_b = payload_float(payload, "cp_b")
        if cp_const is not None:
            # constant cp exact
            return PropertyResolution(cp_const * (outlet_temp_k - inlet_temp_k), "manual")
        if cp_a is not None and cp_b is not None:
            # linear cp integration
            from whrs_orc.properties.base import integrate_trapezoidal

            def cp_fn(tk: float) -> float:
                return _evaluate_linear_cp(cp_a, cp_b, temp_c(tk))

            val = integrate_trapezoidal(inlet_temp_k, outlet_temp_k, cp_fn, segments=64)
            return PropertyResolution(val, "manual_correlation")
        # DIPPR Eq 107
        cp_dippr_a = payload_float(payload, "cp_dippr_a")
        cp_dippr_b = payload_float(payload, "cp_dippr_b")
        cp_dippr_c = payload_float(payload, "cp_dippr_c")
        cp_dippr_d = payload_float(payload, "cp_dippr_d")
        mol_weight = payload_float(payload, "mol_weight_kg_mol")
        if cp_dippr_a is not None and cp_dippr_b is not None and cp_dippr_c is not None and cp_dippr_d is not None and mol_weight is not None:
            from whrs_orc.properties.base import integrate_trapezoidal

            def cp_fn(tk: float) -> float:
                return evaluate_dippr107_cp_mass(cp_dippr_a, cp_dippr_b, cp_dippr_c, cp_dippr_d, tk, mol_weight)

            val = integrate_trapezoidal(inlet_temp_k, outlet_temp_k, cp_fn, segments=64)
            return PropertyResolution(val, "manual_dippr107")
        # CoolProp HEOS enthalpy difference
        self._require_coolprop()
        name = self.coolprop_name(fluid)
        h_in = self._safe_enthalpy(name, inlet_temp_k, pressure_pa)
        h_out = self._safe_enthalpy(name, outlet_temp_k, pressure_pa)
        if h_in is None or h_out is None:
            raise ValueError(f"CoolProp enthalpy lookup failed for `{name}` at T={inlet_temp_k:.1f}->{outlet_temp_k:.1f} K P={pressure_pa:.0f} Pa")
        return PropertyResolution(h_out - h_in, "coolprop_heos")

    def solve_outlet_temp_k(
        self,
        fluid: FluidSpec,
        inlet_temp_k: float,
        target_heat_gain_j_kg: float,
        *,
        pressure_pa: float | None = None,
        upper_bound_temp_k: float | None = None,
        tolerance_j_kg: float = 1.0,
    ) -> tuple[float, float]:
        """Solve outlet T for isobaric heat gain (includes two-phase via enthalpy inversion)."""
        if target_heat_gain_j_kg <= 0.0:
            return inlet_temp_k, 0.0
        pressure_pa = pressure_pa or 101_325.0
        payload = fluid.property_model.payload
        cp_const = payload_float(payload, "cp_const_j_kg_k")
        cp_a = payload_float(payload, "cp_a")
        cp_b = payload_float(payload, "cp_b")
        # DIPPR Eq 107 check
        cp_dippr_a = payload_float(payload, "cp_dippr_a")
        cp_dippr_b = payload_float(payload, "cp_dippr_b")
        cp_dippr_c = payload_float(payload, "cp_dippr_c")
        cp_dippr_d = payload_float(payload, "cp_dippr_d")
        mol_weight = payload_float(payload, "mol_weight_kg_mol")
        has_dippr = cp_dippr_a is not None and cp_dippr_b is not None and cp_dippr_c is not None and cp_dippr_d is not None and mol_weight is not None
        # Manual path (constant/linear cp or DIPPR)
        if cp_const is not None or (cp_a is not None and cp_b is not None) or has_dippr:
            max_temp_k = upper_bound_temp_k or (fluid.limits.max_bulk_temp_k if fluid.limits and fluid.limits.max_bulk_temp_k else None) or (inlet_temp_k + 300.0)
            lower = inlet_temp_k
            upper = max(max_temp_k, inlet_temp_k)
            achievable = self.heat_gain_j_kg(fluid, inlet_temp_k, upper, pressure_pa).value
            if achievable <= target_heat_gain_j_kg:
                return upper, achievable
            return bounded_root(
                lambda tk: self.heat_gain_j_kg(fluid, inlet_temp_k, tk, pressure_pa).value,
                lower,
                upper,
                target_heat_gain_j_kg,
                tolerance=tolerance_j_kg,
                rel_tolerance=1.0e-6,
            )
        # CoolProp HEOS path: enthalpy inversion (robust for two-phase dome)
        self._require_coolprop()
        name = self.coolprop_name(fluid)
        props = self._coolprop_props()
        # Get saturated enthalpies at this pressure for dome check
        try:
            tsat = float(props("T", "P", pressure_pa, "Q", 0, name))
            h_liq_sat = float(props("H", "P", pressure_pa, "Q", 0, name))
            h_vap_sat = float(props("H", "P", pressure_pa, "Q", 1, name))
            has_dome = True
        except Exception:
            has_dome = False
            tsat = None
            h_liq_sat = None
            h_vap_sat = None

        record = find_working_fluid_record(fluid.fluid_id) or find_working_fluid_record(fluid.display_name)
        t_crit = float(record["t_crit_k"]) if record and record.get("t_crit_k") else 600.0
        max_temp_k = upper_bound_temp_k or (fluid.limits.max_bulk_temp_k if fluid.limits and fluid.limits.max_bulk_temp_k else None) or min(t_crit - 1.0, inlet_temp_k + 300.0)
        max_temp_k = min(max_temp_k, t_crit - 0.5)
        if max_temp_k <= inlet_temp_k:
            max_temp_k = inlet_temp_k + 10.0
        lower = inlet_temp_k
        upper = max(max_temp_k, inlet_temp_k)
        h_lower = self._safe_enthalpy(name, lower, pressure_pa)
        if h_lower is None:
            # fallback direct
            try:
                h_lower = float(props("H", "T", lower, "P", pressure_pa, name))
            except Exception as exc:
                raise ValueError(f"CoolProp inlet enthalpy failed for `{name}` at T={lower:.1f} K P={pressure_pa:.0f} Pa: {exc}") from exc
        h_target = h_lower + target_heat_gain_j_kg

        # Dome interior handling: if h_target lies inside dome, return Tsat
        if has_dome and h_liq_sat is not None and h_vap_sat is not None:
            if h_liq_sat < h_target < h_vap_sat:
                # For subcooled inlet, heating into dome lands at Tsat with quality <1
                # Achievable is exactly target (since we can vary quality)
                return tsat, target_heat_gain_j_kg
            # If h_target is beyond dome, superheated path; continue

        h_upper = self._safe_enthalpy(name, upper, pressure_pa)
        if h_upper is None:
            try:
                h_upper = float(props("H", "T", upper, "P", pressure_pa, name))
            except Exception as exc:
                raise ValueError(f"CoolProp upper enthalpy failed for `{name}`: {exc}") from exc
        achievable = h_upper - h_lower
        if achievable <= target_heat_gain_j_kg:
            return upper, achievable
        # Direct inversion via P-H (handles superheated and dome)
        try:
            t_out = float(props("T", "P", pressure_pa, "H", h_target, name))
            # Validate
            # For dome, t_out will be Tsat and h_check will be h_target (since P-H defines quality)
            # No need to check _safe_enthalpy
            return t_out, target_heat_gain_j_kg
        except Exception:
            pass
        # Fallback bounded_root (should rarely be needed)
        def func(tk: float) -> float:
            h = self._safe_enthalpy(name, tk, pressure_pa)
            if h is None:
                try:
                    h = float(props("H", "T", tk, "P", pressure_pa, name))
                except Exception:
                    return float("inf")
            return h

        return bounded_root(
            lambda tk: (self._safe_enthalpy(name, tk, pressure_pa) or float(props("H", "T", tk, "P", pressure_pa, name))) - h_lower,
            lower,
            upper,
            target_heat_gain_j_kg,
            tolerance=tolerance_j_kg,
            rel_tolerance=1.0e-6,
        )

    def check_critical_proximity(
        self, fluid: FluidSpec, temp_k: float, pressure_pa: float
    ) -> tuple[bool, float | None, str | None]:
        """Return (near_critical, margin_k, message) for validation."""
        record = find_working_fluid_record(fluid.fluid_id) or find_working_fluid_record(fluid.display_name)
        if record is None or record.get("t_crit_k") is None or record.get("p_crit_pa") is None:
            return False, None, None
        t_crit = float(record["t_crit_k"])
        p_crit = float(record["p_crit_pa"])
        margin_k = t_crit - temp_k
        margin_pa = p_crit - pressure_pa
        # Consider near-critical if within 5K or 5% of pcrit
        if margin_k < 5.0 or abs(margin_pa) / p_crit < 0.05:
            return True, margin_k, f"State {temp_k-273.15:.1f} C / {pressure_pa/1e3:.0f} kPa is within 5K/5% of critical point ({t_crit-273.15:.1f} C, {p_crit/1e3:.0f} kPa) for {record['display_name']}."
        return False, margin_k, None

    def saturation_properties(self, fluid: FluidSpec, pressure_pa: float) -> SaturationProperties:
        """Return subcritical saturated liquid and vapor properties at pressure_pa."""
        self._require_coolprop()
        if pressure_pa <= 0.0:
            raise ValueError(f"Pressure must be positive for saturation lookup (got {pressure_pa} Pa).")
        name = self.coolprop_name(fluid)
        props = self._coolprop_props()
        p_crit = float(props("pcrit", name))
        p_triple = float(props("ptriple", name))
        if pressure_pa >= p_crit:
            raise ValueError(
                f"Pressure {pressure_pa:.0f} Pa is at or above critical pressure ({p_crit:.0f} Pa) for `{name}`; "
                "subcritical saturation is undefined."
            )
        if pressure_pa <= p_triple:
            raise ValueError(
                f"Pressure {pressure_pa:.0f} Pa is at or below triple pressure ({p_triple:.0f} Pa) for `{name}`."
            )
        t_sat = float(props("T", "P", pressure_pa, "Q", 0, name))
        h_liq = float(props("H", "P", pressure_pa, "Q", 0, name))
        h_vap = float(props("H", "P", pressure_pa, "Q", 1, name))
        s_liq = float(props("S", "P", pressure_pa, "Q", 0, name))
        s_vap = float(props("S", "P", pressure_pa, "Q", 1, name))
        rho_liq = float(props("D", "P", pressure_pa, "Q", 0, name))
        rho_vap = float(props("D", "P", pressure_pa, "Q", 1, name))
        return SaturationProperties(
            pressure_pa=pressure_pa,
            t_sat_k=t_sat,
            h_liq_j_kg=h_liq,
            h_vap_j_kg=h_vap,
            h_fg_j_kg=h_vap - h_liq,
            s_liq_j_kg_k=s_liq,
            s_vap_j_kg_k=s_vap,
            rho_liq_kg_m3=rho_liq,
            rho_vap_kg_m3=rho_vap,
        )

    def saturation_by_temperature(self, fluid: FluidSpec, temp_k: float) -> SaturationProperties:
        """Return subcritical saturated liquid and vapor properties at temp_k."""
        self._require_coolprop()
        if temp_k <= 0.0:
            raise ValueError(f"Temperature must be positive for saturation lookup (got {temp_k} K).")
        name = self.coolprop_name(fluid)
        props = self._coolprop_props()
        t_crit = float(props("Tcrit", name))
        t_triple = float(props("Ttriple", name))
        if temp_k >= t_crit:
            raise ValueError(
                f"Temperature {temp_k:.2f} K is at or above critical temperature ({t_crit:.2f} K) for `{name}`."
            )
        if temp_k <= t_triple:
            raise ValueError(
                f"Temperature {temp_k:.2f} K is at or below triple temperature ({t_triple:.2f} K) for `{name}`."
            )
        p_sat = float(props("P", "T", temp_k, "Q", 0, name))
        return self.saturation_properties(fluid, p_sat)

    def _state_from_pair(self, name: str, key1: str, val1: float, key2: str, val2: float) -> CoolPropState:
        props = self._coolprop_props()
        phase_si = self._coolprop_phase_si()
        try:
            temp_k = float(props("T", key1, val1, key2, val2, name))
            pressure_pa = float(props("P", key1, val1, key2, val2, name))
            h = float(props("H", key1, val1, key2, val2, name))
            s = float(props("S", key1, val1, key2, val2, name))
            rho = float(props("D", key1, val1, key2, val2, name))
        except Exception as exc:
            raise ValueError(
                f"CoolProp HEOS state lookup failed for `{name}` at ({key1}={val1}, {key2}={val2}): {exc}"
            ) from exc

        cp_val: float | None
        try:
            raw_cp = float(props("C", key1, val1, key2, val2, name))
            cp_val = raw_cp if math.isfinite(raw_cp) and raw_cp > 0.0 else None
        except Exception:
            cp_val = None

        q: float | None
        try:
            raw_q = float(props("Q", key1, val1, key2, val2, name))
            if raw_q < -1e-6 or raw_q > 1.000001:
                q = None
            elif raw_q < 0.0:
                q = 0.0
            elif raw_q > 1.0:
                q = 1.0
            else:
                q = raw_q
        except Exception:
            q = None

        try:
            phase: str | None = str(phase_si(key1, val1, key2, val2, name))
        except Exception:
            phase = None

        return CoolPropState(
            temp_k=temp_k,
            pressure_pa=pressure_pa,
            enthalpy_j_kg=h,
            entropy_j_kg_k=s,
            density_kg_m3=rho,
            cp_j_kg_k=cp_val,
            quality=q,
            phase=phase,
        )

    def state_ps(self, fluid: FluidSpec, pressure_pa: float, entropy_j_kg_k: float) -> CoolPropState:
        """Resolve thermodynamic state from (pressure_pa, entropy_j_kg_k)."""
        self._require_coolprop()
        name = self.coolprop_name(fluid)
        return self._state_from_pair(name, "P", pressure_pa, "S", entropy_j_kg_k)

    def state_ph(self, fluid: FluidSpec, pressure_pa: float, enthalpy_j_kg: float) -> CoolPropState:
        """Resolve thermodynamic state from (pressure_pa, enthalpy_j_kg)."""
        self._require_coolprop()
        name = self.coolprop_name(fluid)
        return self._state_from_pair(name, "P", pressure_pa, "H", enthalpy_j_kg)

    def classify_fluid_slope(self, fluid: FluidSpec, pressure_pa: float) -> tuple[str, float]:
        """Classify saturated vapor curve slope dS/dT at pressure_pa as dry, wet, or isentropic."""
        sat = self.saturation_properties(fluid, pressure_pa)
        name = self.coolprop_name(fluid)
        props = self._coolprop_props()
        t_crit = float(props("Tcrit", name))
        t_triple = float(props("Ttriple", name))
        dt = min(0.5, 0.25 * (t_crit - sat.t_sat_k), 0.25 * (sat.t_sat_k - t_triple))
        if dt <= 1e-4:
            raise ValueError(f"Saturation temperature {sat.t_sat_k:.2f} K is too close to bounds to evaluate dS/dT for `{name}`.")
        s_low = float(props("S", "T", sat.t_sat_k - dt, "Q", 1, name))
        s_high = float(props("S", "T", sat.t_sat_k + dt, "Q", 1, name))
        ds_dt = (s_high - s_low) / (2.0 * dt)
        if ds_dt > 0.5:
            classification = "dry"
        elif ds_dt < -0.5:
            classification = "wet"
        else:
            classification = "isentropic"
        return classification, ds_dt
