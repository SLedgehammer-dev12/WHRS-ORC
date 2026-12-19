from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, TYPE_CHECKING

from whrs_orc.equipment.contracts import BoilerDesignDriver, BoilerDesignTarget
from whrs_orc.domain.result_schema import ResultEnvelope, ResultStatus, WarningRecord, WarningSeverity

if TYPE_CHECKING:
    from whrs_orc.equipment.contracts import BoilerConstraints, WasteHeatBoilerRequest
    from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
    from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
    from whrs_orc.equipment.waste_heat_boiler import _build_qt_profile, _design_profile_for_oil_out


@dataclass(slots=True)
class DesignDriverContext:
    """Context passed to design driver solve methods."""
    request: 'WasteHeatBoilerRequest'
    exhaust_provider: 'ExhaustPropertyProvider'
    oil_provider: 'ThermalOilPropertyProvider'
    q_available: float
    exhaust_in_k: float
    oil_in_k: float
    max_oil_k: Optional[float]
    stack_basis_k: float
    design_target: BoilerDesignTarget


@dataclass(slots=True)
class DesignDriverResult:
    """Result from a design driver solve."""
    exhaust_out_k: float
    oil_out_k: float
    q_target: float
    q_gas_actual: float
    profile: dict
    design_basis: str
    warnings: list[WarningRecord]
    assumptions: list[str]


class BoilerDesignDriverBase(ABC):
    """Abstract base class for boiler design drivers."""

    driver_type: BoilerDesignDriver

    @abstractmethod
    def validate_target(self, target: float, ctx: DesignDriverContext) -> Optional[str]:
        """Validate the target value. Return error message if invalid, None if OK."""
        pass

    @abstractmethod
    def solve(self, ctx: DesignDriverContext) -> DesignDriverResult:
        """Solve the design problem. Return result or raise ValueError with blocked code."""
        pass

    def _build_profile(self, ctx: DesignDriverContext, q_total_w: float, exhaust_in_k: float, oil_in_k: float) -> dict:
        """Build Q-T profile using the boiler's profile function."""
        from whrs_orc.equipment.waste_heat_boiler import _build_qt_profile
        return _build_qt_profile(
            ctx.request,
            ctx.exhaust_provider,
            ctx.oil_provider,
            q_total_w=q_total_w,
            exhaust_in_k=exhaust_in_k,
            oil_in_k=oil_in_k,
            stack_min_k=ctx.stack_basis_k,
        )

    def _design_profile_for_oil_out(
        self,
        ctx: DesignDriverContext,
        oil_out_k: float,
    ) -> tuple[dict, float, float, float]:
        """Get profile for a given oil outlet temperature."""
        from whrs_orc.equipment.waste_heat_boiler import _design_profile_for_oil_out
        return _design_profile_for_oil_out(
            ctx.request,
            ctx.exhaust_provider,
            ctx.oil_provider,
            oil_out_k,
            ctx.exhaust_in_k,
            ctx.oil_in_k,
            ctx.stack_basis_k,
        )


class MinimumPinchApproachDriver(BoilerDesignDriverBase):
    """Design driver: solve for minimum pinch approach."""

    driver_type = BoilerDesignDriver.MINIMUM_PINCH_APPROACH

    def validate_target(self, target: float, ctx: DesignDriverContext) -> Optional[str]:
        if target <= 0.0:
            return "Minimum pinch approach must be positive."
        return None

    def solve(self, ctx: DesignDriverContext) -> DesignDriverResult:
        target_pinch = ctx.design_target.target_value_si
        oil_out_low = ctx.oil_in_k + 1.0
        oil_out_high = ctx.max_oil_k if ctx.max_oil_k is not None else ctx.exhaust_in_k - 1.0
        oil_out_high = min(oil_out_high, ctx.exhaust_in_k - 1.0)
        if oil_out_high <= oil_out_low:
            raise ValueError("VAL-BOILER-006: Oil outlet temperature range leaves no design freedom.")

        from whrs_orc.solvers.numeric import bounded_root

        def pinch_func(oil_out_k: float) -> float:
            profile, _, _, _ = self._design_profile_for_oil_out(ctx, oil_out_k)
            return profile["pinch_k"]

        f_low = pinch_func(oil_out_low) - target_pinch
        f_high = pinch_func(oil_out_high) - target_pinch
        if f_high > 0.0:
            raise ValueError(f"VAL-BOILER-007: Selected minimum pinch approach {target_pinch:.1f} K is below achievable.")
        if f_low < 0.0:
            raise ValueError(f"VAL-BOILER-008: Selected minimum pinch approach cannot be reached in allowed range.")

        oil_out_k, _ = bounded_root(pinch_func, oil_out_low, oil_out_high, target_pinch, tolerance=0.05, rel_tolerance=1.0e-6)
        profile, q_target, exhaust_out_k, q_gas_actual = self._design_profile_for_oil_out(ctx, oil_out_k)
        design_basis = f"Transferred heat governed by minimum pinch approach of {target_pinch:.1f} K."

        return DesignDriverResult(
            exhaust_out_k=exhaust_out_k,
            oil_out_k=oil_out_k,
            q_target=q_target,
            q_gas_actual=q_gas_actual,
            profile=profile,
            design_basis=design_basis,
            warnings=[],
            assumptions=[f"ASM-BOILER-DRIVER: {design_basis}"],
        )


class TargetUADriver(BoilerDesignDriverBase):
    """Design driver: solve for target UA."""

    driver_type = BoilerDesignDriver.TARGET_UA

    def validate_target(self, target: float, ctx: DesignDriverContext) -> Optional[str]:
        if target <= 0.0:
            return "Target UA must be positive."
        return None

    def solve(self, ctx: DesignDriverContext) -> DesignDriverResult:
        target_ua = ctx.design_target.target_value_si
        oil_out_low = ctx.oil_in_k + 1.0
        oil_out_high = ctx.max_oil_k if ctx.max_oil_k is not None else ctx.exhaust_in_k - 1.0
        oil_out_high = min(oil_out_high, ctx.exhaust_in_k - 1.0)
        if oil_out_high <= oil_out_low:
            raise ValueError("VAL-BOILER-006: Oil outlet temperature range leaves no design freedom.")

        from whrs_orc.solvers.numeric import bounded_root

        def ua_func(oil_out_k: float) -> float:
            profile, _, _, _ = self._design_profile_for_oil_out(ctx, oil_out_k)
            return profile["ua_total_w_k"]

        f_low = ua_func(oil_out_low) - target_ua
        f_high = ua_func(oil_out_high) - target_ua
        if f_low > 0.0:
            raise ValueError(f"VAL-BOILER-007: Target UA {target_ua:.1f} W/K below minimum achievable.")
        if f_high < 0.0:
            raise ValueError(f"VAL-BOILER-008: Target UA exceeds achievable for this design.")

        oil_out_k, _ = bounded_root(ua_func, oil_out_low, oil_out_high, target_ua, tolerance=1.0, rel_tolerance=1.0e-6)
        profile, q_target, exhaust_out_k, q_gas_actual = self._design_profile_for_oil_out(ctx, oil_out_k)
        design_basis = f"Transferred heat governed by target UA of {target_ua:.1f} W/K."

        return DesignDriverResult(
            exhaust_out_k=exhaust_out_k,
            oil_out_k=oil_out_k,
            q_target=q_target,
            q_gas_actual=q_gas_actual,
            profile=profile,
            design_basis=design_basis,
            warnings=[],
            assumptions=[f"ASM-BOILER-DRIVER: {design_basis}"],
        )


class MinimumStackTemperatureDriver(BoilerDesignDriverBase):
    """Design driver: minimum stack temperature (uses all available heat)."""

    driver_type = BoilerDesignDriver.MINIMUM_STACK_TEMPERATURE

    def validate_target(self, target: float, ctx: DesignDriverContext) -> Optional[str]:
        if target <= 0.0:
            return "Stack temperature must be positive."
        if target >= ctx.exhaust_in_k:
            return "Stack temperature must be below exhaust inlet temperature."
        return None

    def solve(self, ctx: DesignDriverContext) -> DesignDriverResult:
        stack_basis_k = ctx.design_target.target_value_si
        q_target = ctx.q_available
        exhaust_out_k = stack_basis_k
        design_basis = "Transferred heat governed by available exhaust heat above selected stack floor."

        # Compute oil outlet for this duty
        oil_out_k, achieved_oil_q = ctx.oil_provider.solve_outlet_temp_k(
            ctx.request.oil_stream.fluid,
            ctx.oil_in_k,
            q_target / ctx.request.oil_stream.mass_flow_kg_s,
            upper_bound_temp_k=ctx.max_oil_k,
        )
        q_oil = achieved_oil_q * ctx.request.oil_stream.mass_flow_kg_s

        if ctx.max_oil_k is not None and oil_out_k >= ctx.max_oil_k and q_oil + 1.0 < q_target:
            raise ValueError("VAL-OIL-001: Required duty exceeds oil bulk temperature limit.")

        q_total = min(q_target, q_oil)
        profile = self._build_profile(ctx, q_total, ctx.exhaust_in_k, ctx.oil_in_k)

        return DesignDriverResult(
            exhaust_out_k=exhaust_out_k,
            oil_out_k=oil_out_k,
            q_target=q_target,
            q_gas_actual=q_target,
            profile=profile,
            design_basis=design_basis,
            warnings=[],
            assumptions=[f"ASM-BOILER-DRIVER: {design_basis}"],
        )


class TargetBoilerEfficiencyDriver(BoilerDesignDriverBase):
    """Design driver: target boiler efficiency."""

    driver_type = BoilerDesignDriver.TARGET_BOILER_EFFICIENCY

    def validate_target(self, target: float, ctx: DesignDriverContext) -> Optional[str]:
        if not 0.0 <= target <= 1.0:
            return "Target boiler efficiency must be between 0 and 1."
        return None

    def solve(self, ctx: DesignDriverContext) -> DesignDriverResult:
        target_eff = ctx.design_target.target_value_si
        q_target = target_eff * ctx.q_available

        exhaust_out_k, achieved_q = ctx.exhaust_provider.solve_outlet_temp_k(
            ctx.request.exhaust_stream.fluid,
            ctx.exhaust_in_k,
            q_target / ctx.request.exhaust_stream.mass_flow_kg_s,
            pressure_pa=ctx.request.exhaust_stream.inlet.pressure_pa,
            minimum_temp_k=ctx.stack_basis_k,
        )
        q_target = achieved_q * ctx.request.exhaust_stream.mass_flow_kg_s
        design_basis = f"Transferred heat governed by target boiler efficiency of {target_eff:.3f}."

        oil_out_k, achieved_oil_q = ctx.oil_provider.solve_outlet_temp_k(
            ctx.request.oil_stream.fluid,
            ctx.oil_in_k,
            q_target / ctx.request.oil_stream.mass_flow_kg_s,
            upper_bound_temp_k=ctx.max_oil_k,
        )
        q_oil = achieved_oil_q * ctx.request.oil_stream.mass_flow_kg_s

        if ctx.max_oil_k is not None and oil_out_k >= ctx.max_oil_k and q_oil + 1.0 < q_target:
            raise ValueError("VAL-OIL-001: Required duty exceeds oil bulk temperature limit.")

        q_total = min(q_target, q_oil)
        profile = self._build_profile(ctx, q_total, ctx.exhaust_in_k, ctx.oil_in_k)

        return DesignDriverResult(
            exhaust_out_k=exhaust_out_k,
            oil_out_k=oil_out_k,
            q_target=q_target,
            q_gas_actual=q_target,
            profile=profile,
            design_basis=design_basis,
            warnings=[],
            assumptions=[f"ASM-BOILER-DRIVER: {design_basis}"],
        )


class TargetOilOutletTemperatureDriver(BoilerDesignDriverBase):
    """Design driver: target oil outlet temperature."""

    driver_type = BoilerDesignDriver.TARGET_OIL_OUTLET_TEMPERATURE

    def validate_target(self, target: float, ctx: DesignDriverContext) -> Optional[str]:
        if target <= ctx.oil_in_k:
            return "Target oil outlet temperature must be greater than oil inlet temperature."
        if ctx.max_oil_k is not None and target > ctx.max_oil_k:
            return "Target oil outlet temperature exceeds oil bulk temperature limit."
        return None

    def solve(self, ctx: DesignDriverContext) -> DesignDriverResult:
        target_oil_out = ctx.design_target.target_value_si
        q_target = ctx.request.oil_stream.mass_flow_kg_s * ctx.oil_provider.heat_gain_j_kg(
            ctx.request.oil_stream.fluid,
            ctx.oil_in_k,
            target_oil_out,
        ).value

        exhaust_out_k, achieved_q = ctx.exhaust_provider.solve_outlet_temp_k(
            ctx.request.exhaust_stream.fluid,
            ctx.exhaust_in_k,
            q_target / ctx.request.exhaust_stream.mass_flow_kg_s,
            pressure_pa=ctx.request.exhaust_stream.inlet.pressure_pa,
            minimum_temp_k=ctx.stack_basis_k,
        )
        q_target = achieved_q * ctx.request.exhaust_stream.mass_flow_kg_s
        design_basis = f"Transferred heat governed by oil outlet temperature target of {target_oil_out - 273.15:.1f} C."

        oil_out_k, achieved_oil_q = ctx.oil_provider.solve_outlet_temp_k(
            ctx.request.oil_stream.fluid,
            ctx.oil_in_k,
            q_target / ctx.request.oil_stream.mass_flow_kg_s,
            upper_bound_temp_k=ctx.max_oil_k,
        )
        q_oil = achieved_oil_q * ctx.request.oil_stream.mass_flow_kg_s

        if ctx.max_oil_k is not None and oil_out_k >= ctx.max_oil_k and q_oil + 1.0 < q_target:
            raise ValueError("VAL-OIL-001: Required duty exceeds oil bulk temperature limit.")

        q_total = min(q_target, q_oil)
        profile = self._build_profile(ctx, q_total, ctx.exhaust_in_k, ctx.oil_in_k)

        return DesignDriverResult(
            exhaust_out_k=exhaust_out_k,
            oil_out_k=oil_out_k,
            q_target=q_target,
            q_gas_actual=q_target,
            profile=profile,
            design_basis=design_basis,
            warnings=[],
            assumptions=[f"ASM-BOILER-DRIVER: {design_basis}"],
        )


# Driver registry
_DRIVER_REGISTRY: Dict[BoilerDesignDriver, BoilerDesignDriverBase] = {
    BoilerDesignDriver.MINIMUM_PINCH_APPROACH: MinimumPinchApproachDriver(),
    BoilerDesignDriver.TARGET_UA: TargetUADriver(),
    BoilerDesignDriver.MINIMUM_STACK_TEMPERATURE: MinimumStackTemperatureDriver(),
    BoilerDesignDriver.TARGET_BOILER_EFFICIENCY: TargetBoilerEfficiencyDriver(),
    BoilerDesignDriver.TARGET_OIL_OUTLET_TEMPERATURE: TargetOilOutletTemperatureDriver(),
}


def get_design_driver(driver_type: BoilerDesignDriver) -> Optional[BoilerDesignDriverBase]:
    """Get design driver instance by type."""
    return _DRIVER_REGISTRY.get(driver_type)


def register_design_driver(driver: BoilerDesignDriverBase) -> None:
    """Register a custom design driver (for extensibility)."""
    _DRIVER_REGISTRY[driver.driver_type] = driver


def solve_design_driver(
    request: 'WasteHeatBoilerRequest',
    exhaust_provider: 'ExhaustPropertyProvider',
    oil_provider: 'ThermalOilPropertyProvider',
) -> DesignDriverResult:
    """Main entry point for design driver solving."""
    if request.design_target is None:
        raise ValueError("VAL-BOILER-003: Design mode requires a design target.")

    driver_type = request.design_target.design_driver
    driver = get_design_driver(driver_type)
    if driver is None:
        raise ValueError(f"VAL-BOILER-005: Design driver `{driver_type}` not implemented.")

    # Validate
    error = driver.validate_target(request.design_target.target_value_si, DesignDriverContext(
        request=request,
        exhaust_provider=exhaust_provider,
        oil_provider=oil_provider,
        q_available=0.0,  # Will be set below
        exhaust_in_k=0.0,
        oil_in_k=0.0,
        max_oil_k=None,
        stack_basis_k=0.0,
        design_target=request.design_target,
    ))
    if error:
        raise ValueError(f"VAL-BOILER-004: {error}")

    # Compute common context values
    exhaust_in_k = request.exhaust_stream.inlet.temp_k
    oil_in_k = request.oil_stream.inlet.temp_k
    assert exhaust_in_k is not None and oil_in_k is not None

    oil_limits = request.oil_stream.fluid.limits or oil_provider.limits(request.oil_stream.fluid)
    max_oil_k = request.constraints.max_oil_bulk_temp_k or (oil_limits.max_bulk_temp_k if oil_limits is not None else None)

    stack_basis_k = request.constraints.stack_min_temp_k
    if driver_type is BoilerDesignDriver.MINIMUM_STACK_TEMPERATURE:
        stack_basis_k = request.design_target.target_value_si
    if stack_basis_k is None:
        raise ValueError("VAL-STACK-REQ: Design mode requires stack minimum basis.")
    if exhaust_in_k <= stack_basis_k:
        raise ValueError("VAL-STACK-001: Exhaust inlet must be above stack minimum.")

    q_available = request.exhaust_stream.mass_flow_kg_s * exhaust_provider.heat_release_j_kg(
        request.exhaust_stream.fluid,
        exhaust_in_k,
        stack_basis_k,
        request.exhaust_stream.inlet.pressure_pa,
    ).value

    ctx = DesignDriverContext(
        request=request,
        exhaust_provider=exhaust_provider,
        oil_provider=oil_provider,
        q_available=q_available,
        exhaust_in_k=exhaust_in_k,
        oil_in_k=oil_in_k,
        max_oil_k=max_oil_k,
        stack_basis_k=stack_basis_k,
        design_target=request.design_target,
    )

    # Solve
    result = driver.solve(ctx)

    # Check against available heat
    if result.q_target > ctx.q_available * (1.0 + request.constraints.max_closure_fraction):
        raise ValueError("VAL-BOILER-001: Requested design duty exceeds available exhaust heat.")

    return result