from __future__ import annotations

import math
from dataclasses import replace
from uuid import uuid4

from whrs_orc.domain.models import FluidKind, StatePoint
from whrs_orc.domain.result_schema import (
    AssumptionRecord,
    CalcTraceEntry,
    MetricValue,
    ResultEnvelope,
    ResultStatus,
    WarningRecord,
    WarningSeverity,
)
from whrs_orc.equipment.contracts import BoilerDesignDriver, BoilerMode, WasteHeatBoilerRequest
from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider
from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
from whrs_orc.solvers.numeric import bounded_root
from whrs_orc.solvers.design_drivers import solve_design_driver, DesignDriverResult, get_design_driver
from whrs_orc.solvers.validation_rules import (
    ValidationAction,
    validate_composition_sum,
    validate_fluid_limit,
    validate_hot_cold_temperature_order,
    validate_minimum_temperature_approach,
    validate_positive_mass_flow,
    validate_state_temperature,
)
from whrs_orc.properties.dew_point import check_stack_dew_risk


MODEL_NAME = "waste_heat_boiler"
MODEL_VERSION = "0.2.0"

QT_SEGMENTS = 20


def solve_waste_heat_boiler(
    request: WasteHeatBoilerRequest,
    *,
    exhaust_provider: ExhaustPropertyProvider | None = None,
    oil_provider: ThermalOilPropertyProvider | None = None,
) -> ResultEnvelope:
    exhaust_provider = exhaust_provider or ExhaustPropertyProvider()
    if oil_provider is None:
        try:
            oil_provider = ThermalOilDetailedProvider()
        except Exception:
            oil_provider = ThermalOilPropertyProvider()

    issues = []
    issues.extend(validate_positive_mass_flow(request.exhaust_stream))
    issues.extend(validate_positive_mass_flow(request.oil_stream))
    issues.extend(validate_state_temperature(request.exhaust_stream.inlet.temp_k, source="exhaust_inlet"))
    issues.extend(validate_state_temperature(request.oil_stream.inlet.temp_k, source="oil_inlet"))
    issues.extend(validate_composition_sum(request.exhaust_stream))

    if request.exhaust_stream.fluid.kind is not FluidKind.EXHAUST_GAS:
        return _blocked("VAL-KIND-EXH", "Waste heat boiler requires an exhaust-gas hot stream.", request)
    if request.oil_stream.fluid.kind is not FluidKind.THERMAL_OIL:
        return _blocked("VAL-KIND-OIL", "Waste heat boiler requires a thermal-oil cold stream.", request)

    blocking = [issue for issue in issues if issue.action is ValidationAction.BLOCK]
    if blocking:
        first = blocking[0]
        return _blocked(first.code, first.message, request, source=first.source)

    if request.mode is BoilerMode.PERFORMANCE:
        return _solve_performance(request, exhaust_provider, oil_provider)
    if request.mode is BoilerMode.DESIGN:
        return _solve_design(request, exhaust_provider, oil_provider)
    return _blocked("VAL-MODE-001", f"Unsupported boiler mode `{request.mode}`.", request)


def _solve_performance(
    request: WasteHeatBoilerRequest,
    exhaust_provider: ExhaustPropertyProvider,
    oil_provider: ThermalOilPropertyProvider,
) -> ResultEnvelope:
    if request.exhaust_stream.outlet is None or request.exhaust_stream.outlet.temp_k is None:
        return _blocked("VAL-OUTLET-EXH", "Performance mode requires exhaust outlet temperature.", request)
    if request.oil_stream.outlet is None or request.oil_stream.outlet.temp_k is None:
        return _blocked("VAL-OUTLET-OIL", "Performance mode requires oil outlet temperature.", request)
    if request.constraints.stack_min_temp_k is None:
        return _blocked("VAL-STACK-REQ", "Performance mode requires stack minimum temperature.", request)

    exhaust_in_k = request.exhaust_stream.inlet.temp_k
    exhaust_out_k = request.exhaust_stream.outlet.temp_k
    oil_in_k = request.oil_stream.inlet.temp_k
    oil_out_k = request.oil_stream.outlet.temp_k
    assert exhaust_in_k is not None and exhaust_out_k is not None and oil_in_k is not None and oil_out_k is not None

    ordering_issues = validate_hot_cold_temperature_order(exhaust_in_k, exhaust_out_k, oil_in_k, oil_out_k)
    if ordering_issues:
        first = ordering_issues[0]
        return _blocked(first.code, first.message, request, source=first.source)
    if exhaust_out_k < request.constraints.stack_min_temp_k:
        return _blocked("VAL-STACK-001", "Resolved stack temperature falls below the configured minimum stack temperature.", request)

    oil_limits = request.oil_stream.fluid.limits or oil_provider.limits(request.oil_stream.fluid)
    oil_limit_issues = validate_fluid_limit(oil_out_k, oil_limits, source="oil_outlet")
    if oil_limit_issues:
        first = oil_limit_issues[0]
        return _blocked(first.code, first.message, request, source=first.source)

    q_available = request.exhaust_stream.mass_flow_kg_s * exhaust_provider.heat_release_j_kg(
        request.exhaust_stream.fluid,
        exhaust_in_k,
        request.constraints.stack_min_temp_k,
        request.exhaust_stream.inlet.pressure_pa,
    ).value
    q_gas = request.exhaust_stream.mass_flow_kg_s * exhaust_provider.heat_release_j_kg(
        request.exhaust_stream.fluid,
        exhaust_in_k,
        exhaust_out_k,
        request.exhaust_stream.inlet.pressure_pa,
    ).value
    q_oil = request.oil_stream.mass_flow_kg_s * oil_provider.heat_gain_j_kg(
        request.oil_stream.fluid,
        oil_in_k,
        oil_out_k,
    ).value

    if q_oil > q_available * (1.0 + request.constraints.max_closure_fraction):
        return _blocked("VAL-BOILER-001", "Thermal-oil absorbed heat exceeds physically available exhaust heat.", request)

    eta_boiler = q_oil / q_available if q_available > 0.0 else 0.0
    closure_error = q_gas - q_oil
    closure_ratio = closure_error / max(abs(q_gas), abs(q_oil), 1.0)
    minimum_required_delta_t = request.constraints.min_pinch_delta_t_k or 0.0
    specified_min_delta_t = min(exhaust_in_k - oil_out_k, exhaust_out_k - oil_in_k)
    if specified_min_delta_t < minimum_required_delta_t:
        return _blocked(
            "VAL-HX-003",
            "The entered hot-side and cold-side outlet temperatures cross or fall below the required minimum temperature approach.",
            request,
            source="boiler",
            suggested_action=(
                "Increase exhaust outlet temperature, reduce oil-side duty, or review the measured oil and exhaust temperatures for the same operating point."
            ),
        )

    profile = _build_qt_profile(
        request,
        exhaust_provider,
        oil_provider,
        q_total_w=min(q_gas, q_oil),
        exhaust_in_k=exhaust_in_k,
        oil_in_k=oil_in_k,
        stack_min_k=request.constraints.stack_min_temp_k,
    )
    internal_pinch_k = profile["pinch_k"]
    min_delta_t = min(specified_min_delta_t, internal_pinch_k)
    approach_issues = validate_minimum_temperature_approach(
        min_delta_t,
        minimum_delta_t_k=minimum_required_delta_t,
        source="boiler",
    )
    if approach_issues:
        first = approach_issues[0]
        return _blocked(
            first.code,
            first.message,
            request,
            source=first.source,
            suggested_action=(
                "Increase exhaust outlet temperature, reduce oil-side duty, or review the measured oil and exhaust temperatures for the same operating point."
            ),
        )

    result = _base_boiler_result(request)
    ex_dest, ex_eff = _compute_exergy_destruction(
        request, exhaust_provider, oil_provider,
        exhaust_in_k, exhaust_out_k, oil_in_k, oil_out_k
    )
    _add_boiler_metrics(
        result, q_available, q_gas, q_oil, eta_boiler,
        closure_error, closure_ratio, min_delta_t, profile["ua_total_w_k"],
        exergy_destruction_w=ex_dest, exergy_efficiency=ex_eff
    )
    _add_rough_sizing(result, request, oil_provider, profile, exhaust_in_k, oil_out_k)
    result.solved_streams["resolved_exhaust_stream"] = request.exhaust_stream
    result.solved_streams["resolved_oil_stream"] = request.oil_stream
    result.metadata.update(
        {
            "calculation_mode": request.mode,
            "design_driver": None,
            "qt_profile": _serialize_profile(profile),
        }
    )
    result.assumptions.extend(
        [
            AssumptionRecord(
                code="ASM-BOILER-001",
                message="Performance mode uses entered hot-side and cold-side outlet temperatures.",
                source="waste_heat_boiler",
            ),
            _qt_segmentation_assumption(),
        ]
    )
    result.calc_trace.append(
        CalcTraceEntry(
            step="performance_balance",
            message="Calculated available heat, exhaust-side release, oil absorbed heat, Q-T profile pinch, and closure.",
            value_snapshot={
                "q_available_w": q_available,
                "q_gas_w": q_gas,
                "q_oil_w": q_oil,
                "closure_ratio": closure_ratio,
                "min_delta_t_k": min_delta_t,
                "internal_pinch_k": internal_pinch_k,
                "ua_total_w_k": profile["ua_total_w_k"],
            },
        )
    )
    _maybe_add_closure_warning(result, request, closure_ratio)
    return result


def _solve_design(
    request: WasteHeatBoilerRequest,
    exhaust_provider: ExhaustPropertyProvider,
    oil_provider: ThermalOilPropertyProvider,
) -> ResultEnvelope:
    if request.design_target is None:
        return _blocked("VAL-BOILER-003", "Design mode requires exactly one governing design driver.", request, source="boiler_design")

    driver_type = request.design_target.design_driver
    driver = get_design_driver(driver_type)
    if driver is None:
        return _blocked("VAL-BOILER-005", f"Design driver `{driver_type}` not implemented.", request, source="boiler_design")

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
        return _blocked("VAL-STACK-REQ", "Design mode requires a stack minimum basis.", request)
    if exhaust_in_k <= stack_basis_k:
        return _blocked("VAL-STACK-001", "Exhaust inlet temperature must be above the selected stack minimum temperature.", request)

    q_available = request.exhaust_stream.mass_flow_kg_s * exhaust_provider.heat_release_j_kg(
        request.exhaust_stream.fluid,
        exhaust_in_k,
        stack_basis_k,
        request.exhaust_stream.inlet.pressure_pa,
    ).value

    try:
        driver_result: DesignDriverResult = solve_design_driver(request, exhaust_provider, oil_provider)
    except ValueError as e:
        msg = str(e)
        if msg.startswith("VAL-"):
            code, _, reason = msg.partition(": ")
            return _blocked(code, reason, request, source="boiler_design")
        return _blocked("VAL-BOILER-009", msg, request, source="boiler_design")

    # Validate pinch after solve
    min_delta_t = min(
        request.exhaust_stream.inlet.temp_k - driver_result.oil_out_k,
        driver_result.exhaust_out_k - request.oil_stream.inlet.temp_k,
        driver_result.profile["pinch_k"]
    )
    from whrs_orc.solvers.validation_rules import validate_minimum_temperature_approach
    minimum_required_delta_t = request.constraints.min_pinch_delta_t_k or 0.0
    approach_issues = validate_minimum_temperature_approach(
        min_delta_t,
        minimum_delta_t_k=minimum_required_delta_t,
        source="boiler",
    )
    if approach_issues:
        first = approach_issues[0]
        return _blocked(
            first.code,
            first.message,
            request,
            source=first.source,
            suggested_action=(
                "Relax the requested boiler duty, increase the allowed stack outlet temperature, or adjust the oil target so the exchanger minimum approach stays positive."
            ),
        )

    return _compose_design_result(
        request,
        exhaust_provider,
        oil_provider,
        q_available=q_available,
        q_target=driver_result.q_target,
        exhaust_out_k=driver_result.exhaust_out_k,
        oil_out_k=driver_result.oil_out_k,
        design_basis=driver_result.design_basis,
        driver=request.design_target.design_driver,
        target=request.design_target.target_value_si,
        profile=driver_result.profile,
    )


def _attach_design_dew_risk(
    result: ResultEnvelope,
    request: WasteHeatBoilerRequest,
    stack_temp_k: float,
) -> None:
    """Attach dew-point risk warnings/assumptions to design mode result (never blocks)."""
    resolved = result.solved_streams.get("resolved_exhaust_stream")
    if resolved is None or resolved.outlet is None or resolved.outlet.temp_k is None:
        return
    y_h2o = None
    composition = resolved.fluid.composition
    if composition is not None:
        for component in composition.components:
            if component.component_id.lower() in {"h2o", "water"}:
                y_h2o = component.fraction
                break
    p_exhaust_pa = resolved.outlet.pressure_pa or request.exhaust_stream.inlet.pressure_pa
    # Get fuel sulfur and SO3 from request parameters or case_context
    fuel_sulfur_ppm = request.parameters.get("fuel_sulfur_ppm") or request.case_context.get("fuel_sulfur_ppm")
    so3_ppm = request.parameters.get("so3_ppm") or request.case_context.get("so3_ppm")
    warnings, assumptions = check_stack_dew_risk(
        stack_temp_k,
        p_exhaust_pa,
        y_h2o=y_h2o,
        fuel_sulfur_ppm=fuel_sulfur_ppm,
        so3_ppm=so3_ppm,
    )
    if warnings:
        result.status = ResultStatus.WARNING
        result.warnings.extend(warnings)
    result.assumptions.extend(assumptions)


def _compose_design_result(
    request: WasteHeatBoilerRequest,
    exhaust_provider: ExhaustPropertyProvider,
    oil_provider: ThermalOilPropertyProvider,
    *,
    q_available: float,
    q_target: float,
    exhaust_out_k: float,
    oil_out_k: float,
    design_basis: str,
    driver: BoilerDesignDriver,
    target: float,
    profile: dict,
) -> ResultEnvelope:
    exhaust_in_k = request.exhaust_stream.inlet.temp_k
    oil_in_k = request.oil_stream.inlet.temp_k
    assert exhaust_in_k is not None and oil_in_k is not None

    q_oil = request.oil_stream.mass_flow_kg_s * oil_provider.heat_gain_j_kg(
        request.oil_stream.fluid,
        oil_in_k,
        oil_out_k,
    ).value
    q_gas = min(q_target, q_available)
    eta_boiler = q_oil / q_available if q_available > 0.0 else 0.0
    closure_error = q_gas - q_oil
    closure_ratio = closure_error / max(abs(q_gas), abs(q_oil), 1.0)
    specified_min_delta_t = min(exhaust_in_k - oil_out_k, exhaust_out_k - oil_in_k)
    internal_pinch_k = profile["pinch_k"]
    min_delta_t = min(specified_min_delta_t, internal_pinch_k)
    minimum_required_delta_t = request.constraints.min_pinch_delta_t_k or 0.0
    approach_issues = validate_minimum_temperature_approach(
        min_delta_t,
        minimum_delta_t_k=minimum_required_delta_t,
        source="boiler",
    )
    if approach_issues:
        first = approach_issues[0]
        return _blocked(
            first.code,
            first.message,
            request,
            source=first.source,
            suggested_action=(
                "Relax the requested boiler duty, increase the allowed stack outlet temperature, or adjust the oil target so the exchanger minimum approach stays positive."
            ),
        )

    result = _base_boiler_result(request)
    ex_dest, ex_eff = _compute_exergy_destruction(
        request, exhaust_provider, oil_provider,
        exhaust_in_k, exhaust_out_k, oil_in_k, oil_out_k
    )
    _add_boiler_metrics(
        result, q_available, q_gas, q_oil, eta_boiler,
        closure_error, closure_ratio, min_delta_t, profile["ua_total_w_k"],
        exergy_destruction_w=ex_dest, exergy_efficiency=ex_eff
    )
    _add_rough_sizing(result, request, oil_provider, profile, exhaust_in_k, oil_out_k)
    result.solved_streams["resolved_exhaust_stream"] = replace(
        request.exhaust_stream,
        outlet=StatePoint(tag=f"{request.exhaust_stream.inlet.tag}_out", temp_k=exhaust_out_k, pressure_pa=request.exhaust_stream.inlet.pressure_pa),
    )
    result.solved_streams["resolved_oil_stream"] = replace(
        request.oil_stream,
        outlet=StatePoint(tag=f"{request.oil_stream.inlet.tag}_out", temp_k=oil_out_k, pressure_pa=request.oil_stream.inlet.pressure_pa),
    )

    # Dew-point validation for design mode (warning only, never blocks)
    _attach_design_dew_risk(result, request, exhaust_out_k)

    result.metadata.update(
        {
            "calculation_mode": request.mode,
            "design_driver": driver,
            "design_target_value": target,
            "resolved_design_basis": design_basis,
            "qt_profile": _serialize_profile(profile),
        }
    )
    result.assumptions.extend(
        [
            AssumptionRecord(
                code="ASM-BOILER-002",
                message="Design mode solves a single governing target chosen by the user.",
                source="waste_heat_boiler",
            ),
            AssumptionRecord(
                code="ASM-BOILER-003",
                message=design_basis,
                source="waste_heat_boiler",
            ),
            _qt_segmentation_assumption(),
        ]
    )
    result.calc_trace.append(
        CalcTraceEntry(
            step="design_balance",
            message="Solved boiler design target and predicted exhaust and oil outlet temperatures.",
            value_snapshot={
                "driver": str(driver),
                "target_value_si": target,
                "q_available_w": q_available,
                "q_target_w": q_target,
                "oil_out_k": oil_out_k,
                "exhaust_out_k": exhaust_out_k,
                "closure_ratio": closure_ratio,
                "min_delta_t_k": min_delta_t,
                "internal_pinch_k": internal_pinch_k,
                "ua_total_w_k": profile["ua_total_w_k"],
            },
        )
    )
    _maybe_add_closure_warning(result, request, closure_ratio)
    return result


def _qt_segmentation_assumption() -> AssumptionRecord:
    return AssumptionRecord(
        code="ASM-BOILER-QT",
        message=(
            f"Boiler heat release is discretized into {QT_SEGMENTS} equal-heat Q-T segments; "
            "pinch and UA are evaluated from the segmented counterflow profile."
        ),
        source="waste_heat_boiler",
    )


def _add_rough_sizing(
    result: ResultEnvelope,
    request: WasteHeatBoilerRequest,
    oil_provider: ThermalOilPropertyProvider,
    profile: dict,
    exhaust_in_k: float,
    oil_out_k: float,
) -> None:
    u_typical = request.constraints.u_typical_w_m2k
    ua_total = profile["ua_total_w_k"]
    a_approx_m2 = ua_total / u_typical if u_typical > 0.0 else 0.0
    result.add_metric(MetricValue("u_typical_w_m2k", "Assumed Overall U", u_typical, "W/m2/K"))
    result.add_metric(MetricValue("a_approx_m2", "Approximate Area", a_approx_m2, "m2"))
    result.assumptions.append(
        AssumptionRecord(
            code="ASM-BOILER-UA",
            message=(
                f"Rough sizing uses U_typical = {u_typical:.1f} W/m2/K and A = UA/U from the segmented profile; "
                "this is a screening estimate, not a mechanical design."
            ),
            source="waste_heat_boiler",
        )
    )

    max_film_k = None
    fluid_limits = request.oil_stream.fluid.limits
    if fluid_limits is not None and fluid_limits.max_film_temp_k is not None:
        max_film_k = fluid_limits.max_film_temp_k
    if max_film_k is None:
        max_film_k = oil_provider.max_film_temp_k(request.oil_stream.fluid)
    if max_film_k is not None:
        # Improved film temperature correlation (API 530 / ISO 13705 style)
        # For counterflow heat exchanger, oil film temperature on the cold side:
        # T_film ≈ T_oil_bulk + 0.5 * (T_wall - T_oil_bulk)
        # Wall temperature approximated from heat transfer coefficients:
        # T_wall ≈ (h_gas * T_gas_bulk + h_oil * T_oil_bulk) / (h_gas + h_oil)
        # For screening, use typical HTC ratio: h_gas ≈ 30-50 W/m2/K, h_oil ≈ 500-2000 W/m2/K
        # Simplified: T_wall ≈ T_gas_bulk * (1 - R) + T_oil_bulk * R where R ≈ h_oil/(h_gas+h_oil) ≈ 0.9
        # Thus: T_film ≈ T_oil_bulk + 0.5 * (0.9*T_oil_bulk + 0.1*T_gas_bulk - T_oil_bulk)
        #       = T_oil_bulk + 0.5 * (0.1*T_gas_bulk - 0.1*T_oil_bulk)
        #       = T_oil_bulk + 0.05 * (T_gas_bulk - T_oil_bulk)
        # For conservative screening, use the hot-side inlet gas temperature
        gas_bulk_k = exhaust_in_k  # Conservative: use hot-side inlet
        oil_bulk_k = 0.5 * (request.oil_stream.inlet.temp_k + oil_out_k)
        if oil_bulk_k is None:
            oil_bulk_k = oil_out_k

        # Simplified correlation: T_film = T_oil_bulk + 0.3 * (T_gas_hot - T_oil_bulk)
        # This is a conservative screening estimate accounting for higher gas-side HTC
        film_estimate_k = oil_bulk_k + 0.3 * (gas_bulk_k - oil_bulk_k)

        result.assumptions.append(
            AssumptionRecord(
                code="ASM-OIL-FILM",
                message=(
                    f"Estimated oil film temperature {film_estimate_k - 273.15:.1f} C using screening correlation: "
                    f"T_film = T_oil_bulk + 0.3*(T_gas_hot - T_oil_bulk). "
                    f"T_gas_hot={gas_bulk_k-273.15:.1f}C, T_oil_bulk={oil_bulk_k-273.15:.1f}C."
                ),
                source="waste_heat_boiler",
            )
        )
        if film_estimate_k > max_film_k:
            result.status = ResultStatus.WARNING
            result.warnings.append(
                WarningRecord(
                    code="VAL-OIL-FILM",
                    message=(
                        f"Estimated oil film temperature {film_estimate_k - 273.15:.1f} C exceeds the "
                        f"maximum film temperature {max_film_k - 273.15:.1f} C; oil degradation and coking risk."
                    ),
                    severity=WarningSeverity.HARD_WARNING,
                    source="waste_heat_boiler",
                    recommended_action=(
                        "Reduce the hot-side inlet temperature, lower the oil outlet target, or select a higher film-limit oil."
                    ),
                )
            )


def _build_qt_profile(
    request: WasteHeatBoilerRequest,
    exhaust_provider: ExhaustPropertyProvider,
    oil_provider: ThermalOilPropertyProvider,
    *,
    q_total_w: float,
    exhaust_in_k: float,
    oil_in_k: float,
    stack_min_k: float,
    segments: int = QT_SEGMENTS,
    adaptive: bool = True,
    refine_tol_k: float = 0.5,
) -> dict:
    """Build Q-T profile with adaptive segmentation and spline-based pinch detection.

    Args:
        adaptive: If True, use adaptive segmentation based on temperature gradients.
        refine_tol_k: Target temperature resolution for adaptive refinement (K).
    """
    mass_exh = request.exhaust_stream.mass_flow_kg_s
    mass_oil = request.oil_stream.mass_flow_kg_s
    pressure_pa = request.exhaust_stream.inlet.pressure_pa
    exhaust_fluid = request.exhaust_stream.fluid
    oil_fluid = request.oil_stream.fluid

    # Phase 1: Coarse equal-heat segmentation
    boundaries = _compute_qt_boundaries(
        exhaust_provider, exhaust_fluid, exhaust_in_k, mass_exh,
        oil_provider, oil_fluid, oil_in_k, mass_oil,
        q_total_w, pressure_pa, stack_min_k, segments
    )

    # Phase 2: Adaptive refinement where ΔT gradient is high
    if adaptive:
        boundaries = _adaptive_refine_boundaries(
            boundaries, exhaust_provider, exhaust_fluid, exhaust_in_k, mass_exh,
            oil_provider, oil_fluid, oil_in_k, mass_oil,
            q_total_w, pressure_pa, stack_min_k, refine_tol_k
        )

    # Phase 3: Spline-based pinch detection (finds true minimum between nodes)
    pinch_k = _spline_pinch_detection(boundaries)

    # Phase 4: UA integration using refined segments
    ua_total_w_k = _compute_ua_from_boundaries(boundaries)

    return {
        "q_total_w": q_total_w,
        "segments": len(boundaries) - 1,
        "boundaries": boundaries,
        "pinch_k": pinch_k,
        "ua_total_w_k": ua_total_w_k,
    }


def _compute_qt_boundaries(
    exhaust_provider: ExhaustPropertyProvider,
    exhaust_fluid,
    exhaust_in_k: float,
    mass_exh: float,
    oil_provider: ThermalOilPropertyProvider,
    oil_fluid,
    oil_in_k: float,
    mass_oil: float,
    q_total_w: float,
    pressure_pa: float,
    stack_min_k: float,
    segments: int,
) -> list[tuple[float, float, float, float]]:
    """Compute initial Q-T boundaries at equal-heat intervals."""
    step_w = q_total_w / segments
    boundaries = []
    for index in range(segments + 1):
        q_w = index * step_w
        if index == 0:
            t_gas_k = exhaust_in_k
        else:
            t_gas_k, _ = exhaust_provider.solve_outlet_temp_k(
                exhaust_fluid,
                exhaust_in_k,
                q_w / mass_exh,
                pressure_pa=pressure_pa,
                minimum_temp_k=stack_min_k,
            )
        cold_q_w = q_total_w - q_w
        if cold_q_w <= 0.0:
            t_oil_k = oil_in_k
        else:
            t_oil_k, _ = oil_provider.solve_outlet_temp_k(oil_fluid, oil_in_k, cold_q_w / mass_oil)
        boundaries.append((q_w, t_gas_k, t_oil_k, t_gas_k - t_oil_k))
    return boundaries


def _adaptive_refine_boundaries(
    boundaries: list[tuple[float, float, float, float]],
    exhaust_provider: ExhaustPropertyProvider,
    exhaust_fluid,
    exhaust_in_k: float,
    mass_exh: float,
    oil_provider: ThermalOilPropertyProvider,
    oil_fluid,
    oil_in_k: float,
    mass_oil: float,
    q_total_w: float,
    pressure_pa: float,
    stack_min_k: float,
    refine_tol_k: float,
) -> list[tuple[float, float, float, float]]:
    """Refine Q-T profile adaptively where ΔT gradient exceeds threshold."""
    if len(boundaries) < 3:
        return boundaries

    refined = []
    for i in range(len(boundaries) - 1):
        q1, tg1, to1, dt1 = boundaries[i]
        q2, tg2, to2, dt2 = boundaries[i + 1]

        refined.append((q1, tg1, to1, dt1))

        # Check if linear interpolation would miss a pinch
        dt_grad = abs(dt2 - dt1) / (q2 - q1) if q2 > q1 else 0.0
        if dt_grad > 0.05:  # Gradient threshold (K per unit Q)
            # Midpoint refinement
            q_mid = 0.5 * (q1 + q2)
            t_gas_mid, _ = exhaust_provider.solve_outlet_temp_k(
                exhaust_fluid, exhaust_in_k, q_mid / mass_exh,
                pressure_pa=pressure_pa, minimum_temp_k=stack_min_k
            )
            cold_q_mid = q_total_w - q_mid
            t_oil_mid, _ = oil_provider.solve_outlet_temp_k(
                oil_fluid, oil_in_k, cold_q_mid / mass_oil
            )
            dt_mid = t_gas_mid - t_oil_mid

            # Check if midpoint reveals tighter pinch
            if dt_mid < min(dt1, dt2) - refine_tol_k:
                refined.append((q_mid, t_gas_mid, t_oil_mid, dt_mid))

    refined.append(boundaries[-1])
    return refined


def _spline_pinch_detection(boundaries: list[tuple[float, float, float, float]]) -> float:
    """Find true minimum ΔT using cubic spline interpolation between nodes.

    Uses piecewise cubic Hermite interpolation (PCHIP) to preserve monotonicity
    and avoid overshoot near the pinch point.
    """
    if len(boundaries) < 2:
        return min(delta for _, _, _, delta in boundaries)

    # Extract Q and ΔT arrays
    q_vals = [b[0] for b in boundaries]
    dt_vals = [b[3] for b in boundaries]

    # Discrete minimum (fallback)
    discrete_min = min(dt_vals)

    # For small profiles, just return discrete minimum
    if len(q_vals) < 4:
        return discrete_min

    # PCHIP interpolation for robust pinch detection
    try:
        pinch_k = _pchip_minimum(q_vals, dt_vals)
        # Validate: interpolated pinch should be within bounds
        if pinch_k < min(dt_vals) - 1.0 or pinch_k > max(dt_vals) + 1.0:
            return discrete_min
        return pinch_k
    except Exception:
        return discrete_min


def _pchip_minimum(x: list[float], y: list[float]) -> float:
    """Piecewise Cubic Hermite Interpolating Polynomial (PCHIP) minimum finder.

    Uses Fritsch-Carlson method for monotone-preserving interpolation.
    Returns the minimum y value of the interpolant.
    """
    n = len(x)
    if n < 2:
        return min(y)

    # Compute slopes
    h = [x[i + 1] - x[i] for i in range(n - 1)]
    delta = [(y[i + 1] - y[i]) / h[i] for i in range(n - 1)]

    # Compute derivatives at nodes (Fritsch-Carlson)
    d = [0.0] * n
    d[0] = delta[0]
    d[-1] = delta[-1]
    for i in range(1, n - 1):
        if delta[i - 1] * delta[i] <= 0.0:
            d[i] = 0.0
        else:
            w1 = 2.0 * h[i] + h[i - 1]
            w2 = h[i] + 2.0 * h[i - 1]
            d[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])

    # Find minimum in each segment
    min_val = min(y)
    for i in range(n - 1):
        if h[i] == 0.0:
            continue
        # PCHIP coefficients
        a = y[i]
        b = d[i]
        c = (3.0 * delta[i] - 2.0 * d[i] - d[i + 1]) / h[i]
        d_coeff = (d[i] + d[i + 1] - 2.0 * delta[i]) / (h[i] * h[i])

        # Find critical points in [0, h[i]]
        # Derivative: b + 2*c*t + 3*d*t^2 = 0
        # Solve quadratic for t in [0, h[i]]
        disc = 4.0 * c * c - 12.0 * b * d_coeff
        if disc >= 0.0:
            sqrt_disc = math.sqrt(disc)
            for sign in (-1.0, 1.0):
                t = (-2.0 * c + sign * sqrt_disc) / (6.0 * d_coeff) if abs(d_coeff) > 1e-12 else -b / (2.0 * c) if abs(c) > 1e-12 else 0.0
                if 0.0 < t < h[i]:
                    val = a + b * t + c * t * t + d_coeff * t * t * t
                    if val < min_val:
                        min_val = val

    return min_val


def _compute_ua_from_boundaries(boundaries: list[tuple[float, float, float, float]]) -> float:
    """Compute total UA from refined boundaries using LMTD per segment."""
    ua_total_w_k = 0.0
    for i in range(1, len(boundaries)):
        q_prev, _, _, delta_prev = boundaries[i - 1]
        q_cur, _, _, delta_cur = boundaries[i]
        step_w = q_cur - q_prev
        if delta_prev <= 0.0 or delta_cur <= 0.0:
            lmtd_k = 0.0
        elif abs(delta_prev - delta_cur) < 1.0e-6:
            lmtd_k = delta_prev
        else:
            lmtd_k = (delta_prev - delta_cur) / math.log(delta_prev / delta_cur)
        if lmtd_k > 0.0:
            ua_total_w_k += step_w / lmtd_k
    return ua_total_w_k


def _design_profile_for_oil_out(
    request: WasteHeatBoilerRequest,
    exhaust_provider: ExhaustPropertyProvider,
    oil_provider: ThermalOilPropertyProvider,
    oil_out_k: float,
    exhaust_in_k: float,
    oil_in_k: float,
    stack_basis_k: float,
) -> tuple[dict, float, float, float]:
    q_target = request.oil_stream.mass_flow_kg_s * oil_provider.heat_gain_j_kg(
        request.oil_stream.fluid,
        oil_in_k,
        oil_out_k,
    ).value
    exhaust_out_k, achieved_per_kg = exhaust_provider.solve_outlet_temp_k(
        request.exhaust_stream.fluid,
        exhaust_in_k,
        q_target / request.exhaust_stream.mass_flow_kg_s,
        pressure_pa=request.exhaust_stream.inlet.pressure_pa,
        minimum_temp_k=stack_basis_k,
    )
    q_gas_actual = achieved_per_kg * request.exhaust_stream.mass_flow_kg_s
    q_total = min(q_target, q_gas_actual)
    profile = _build_qt_profile(
        request,
        exhaust_provider,
        oil_provider,
        q_total_w=q_total,
        exhaust_in_k=exhaust_in_k,
        oil_in_k=oil_in_k,
        stack_min_k=stack_basis_k,
    )
    return profile, q_target, exhaust_out_k, q_gas_actual


def _serialize_profile(profile: dict) -> list[dict]:
    return [
        {"q_w": q_w, "t_gas_k": t_gas_k, "t_oil_k": t_oil_k, "delta_t_k": delta}
        for q_w, t_gas_k, t_oil_k, delta in profile["boundaries"]
    ]


def _base_boiler_result(request: WasteHeatBoilerRequest) -> ResultEnvelope:
    return ResultEnvelope(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        status=ResultStatus.SUCCESS,
        metadata={"calculation_mode": request.mode},
    )


def _add_boiler_metrics(
    result: ResultEnvelope,
    q_available: float,
    q_gas: float,
    q_oil: float,
    eta_boiler: float,
    closure_error: float,
    closure_ratio: float,
    min_delta_t: float,
    ua_total_w_k: float,
    exergy_destruction_w: float | None = None,
    exergy_efficiency: float | None = None,
) -> None:
    result.add_metric(MetricValue("q_exhaust_available_w", "Available Exhaust Heat", q_available, "W"))
    result.add_metric(MetricValue("q_boiler_transferred_w", "Transferred Boiler Heat", q_gas, "W"))
    result.add_metric(MetricValue("q_oil_absorbed_w", "Oil Absorbed Heat", q_oil, "W"))
    result.add_metric(MetricValue("eta_boiler", "Boiler Efficiency", eta_boiler, "1"))
    result.add_metric(MetricValue("closure_error_w", "Closure Error", closure_error, "W"))
    result.add_metric(MetricValue("closure_ratio", "Closure Ratio", closure_ratio, "1"))
    result.add_metric(MetricValue("min_delta_t_k", "Minimum Temperature Approach", min_delta_t, "K"))
    result.add_metric(MetricValue("ua_total_w_k", "Segmented Total UA", ua_total_w_k, "W/K"))
    if exergy_destruction_w is not None:
        result.add_metric(MetricValue("exergy_destruction_w", "Exergy Destruction", exergy_destruction_w, "W"))
    if exergy_efficiency is not None:
        result.add_metric(MetricValue("exergy_efficiency", "Exergy Efficiency", exergy_efficiency, "1"))


def _maybe_add_closure_warning(result: ResultEnvelope, request: WasteHeatBoilerRequest, closure_ratio: float) -> None:
    if abs(closure_ratio) > request.constraints.max_closure_fraction:
        result.status = ResultStatus.WARNING
        result.warnings.append(
            WarningRecord(
                code="VAL-BOILER-002",
                message="Energy balance closure exceeds the configured tolerance.",
                severity=WarningSeverity.HARD_WARNING,
                source="waste_heat_boiler",
            )
        )


def _blocked(
    code: str,
    reason: str,
    request: WasteHeatBoilerRequest,
    *,
    source: str = "boiler",
    suggested_action: str | None = None,
) -> ResultEnvelope:
    return ResultEnvelope.blocked_result(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        code=code,
        reason=reason,
        source=source,
        suggested_action=suggested_action,
        metadata={"calculation_mode": request.mode},
    )


def _compute_exergy_destruction(
    request: WasteHeatBoilerRequest,
    exhaust_provider: ExhaustPropertyProvider,
    oil_provider: ThermalOilPropertyProvider,
    exhaust_in_k: float,
    exhaust_out_k: float,
    oil_in_k: float,
    oil_out_k: float,
) -> tuple[float, float]:
    """Compute exergy destruction and efficiency for the boiler.

    Exergy at constant pressure: Ex = m * [cp*(T2-T1) - T0*cp*ln(T2/T1)]
    Exergy destruction: Ex_dest = Ex_exh_loss - Ex_oil_gain
    Exergy efficiency: η_ex = Ex_oil_gain / Ex_exh_loss

    Returns: (exergy_destruction_w, exergy_efficiency)
    """
    ambient_k = request.constraints.ambient_temp_k or 298.15
    mass_exh = request.exhaust_stream.mass_flow_kg_s
    mass_oil = request.oil_stream.mass_flow_kg_s

    # Get average Cp for each stream over the temperature range
    cp_exh_avg = exhaust_provider.cp_j_kg_k(request.exhaust_stream.fluid, 0.5 * (exhaust_in_k + exhaust_out_k), request.exhaust_stream.inlet.pressure_pa).value
    cp_oil_avg = oil_provider.cp_j_kg_k(request.oil_stream.fluid, 0.5 * (oil_in_k + oil_out_k), request.oil_stream.inlet.pressure_pa).value

    # Exhaust exergy loss (hot stream cooling)
    q_exh = mass_exh * cp_exh_avg * (exhaust_in_k - exhaust_out_k)
    ex_exh_loss = mass_exh * cp_exh_avg * ((exhaust_in_k - exhaust_out_k) - ambient_k * math.log(exhaust_in_k / exhaust_out_k))

    # Oil exergy gain (cold stream heating)
    q_oil = mass_oil * cp_oil_avg * (oil_out_k - oil_in_k)
    ex_oil_gain = mass_oil * cp_oil_avg * ((oil_out_k - oil_in_k) - ambient_k * math.log(oil_out_k / oil_in_k))

    # Exergy destruction
    ex_dest = ex_exh_loss - ex_oil_gain

    # Exergy efficiency
    ex_eff = ex_oil_gain / ex_exh_loss if ex_exh_loss > 0 else 0.0

    return max(0.0, ex_dest), min(1.0, max(0.0, ex_eff))