from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

from whrs_orc.domain.models import FluidKind, StatePoint
from whrs_orc.domain.result_schema import AssumptionRecord, CalcTraceEntry, MetricValue, ResultEnvelope, ResultStatus, WarningRecord, WarningSeverity
from whrs_orc.equipment.contracts import OrcHeaterStageTarget, OrcScreeningHeatMode, OrcScreeningHeatRequest
from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider
from whrs_orc.properties.working_fluid_screening import WorkingFluidScreeningProvider
from whrs_orc.solvers.numeric import bounded_root
from whrs_orc.solvers.validation_rules import ValidationAction, validate_positive_mass_flow, validate_state_temperature


MODEL_NAME = "orc_screening_heat_uptake"
MODEL_VERSION = "0.2.0"


def solve_orc_screening_heat_uptake(
    request: OrcScreeningHeatRequest,
    *,
    oil_provider: ThermalOilPropertyProvider | None = None,
    wf_provider: WorkingFluidScreeningProvider | WorkingFluidDetailedProvider | None = None,
) -> ResultEnvelope:
    # Faz A: prefer detailed providers (CoolProp HEOS + thermo/ht) when available
    if oil_provider is None:
        try:
            oil_provider = ThermalOilDetailedProvider()
        except Exception:
            oil_provider = ThermalOilPropertyProvider()
    if wf_provider is None:
        # Try detailed first (mandatory deps), fallback to screening for manual fluids
        try:
            wf_provider = WorkingFluidDetailedProvider()
            # probe if fluid is catalog CoolProp; if not, fallback will be handled inside provider
        except Exception:
            wf_provider = WorkingFluidScreeningProvider()

    if request.oil_hot_stream.fluid.kind is not FluidKind.THERMAL_OIL:
        return _blocked("VAL-KIND-OIL", "ORC screening heat uptake requires a thermal-oil hot stream.", request)
    if request.wf_cold_stream.fluid.kind is not FluidKind.WORKING_FLUID:
        return _blocked("VAL-KIND-WF", "ORC screening heat uptake requires a working-fluid cold stream.", request)

    issues = []
    issues.extend(validate_positive_mass_flow(request.oil_hot_stream))
    issues.extend(validate_positive_mass_flow(request.wf_cold_stream))
    issues.extend(validate_state_temperature(request.oil_hot_stream.inlet.temp_k, source="oil_hot_inlet"))
    issues.extend(validate_state_temperature(request.wf_cold_stream.inlet.temp_k, source="wf_inlet"))
    blocking = [issue for issue in issues if issue.action is ValidationAction.BLOCK]
    if blocking:
        first = blocking[0]
        return _blocked(first.code, first.message, request, source=first.source)

    oil_in_k = request.oil_hot_stream.inlet.temp_k
    wf_in_k = request.wf_cold_stream.inlet.temp_k
    assert oil_in_k is not None and wf_in_k is not None

    heater_stages = _resolve_heater_stages(request)
    if not heater_stages:
        return _blocked("VAL-ORC-011", "No valid ORC heater stage definition was provided.", request)
    if request.mode is OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE:
        if request.oil_hot_stream.outlet is None or request.oil_hot_stream.outlet.temp_k is None:
            return _blocked("VAL-ORC-005", "Oil outlet temperature is required for oil-side screening mode.", request)
        specified_total_oil_out_k = request.oil_hot_stream.outlet.temp_k
        if specified_total_oil_out_k >= oil_in_k:
            return _blocked("VAL-HX-001", "Oil outlet temperature must be below oil inlet temperature in screening mode.", request)
        total_requested_heat_w = request.oil_hot_stream.mass_flow_kg_s * oil_provider.heat_gain_j_kg(
            request.oil_hot_stream.fluid,
            specified_total_oil_out_k,
            oil_in_k,
        ).value
        fraction_sum = sum(stage.duty_fraction or 0.0 for stage in heater_stages)
        if fraction_sum <= 0.0:
            return _blocked("VAL-ORC-008", "At least one positive ORC heater stage duty fraction is required.", request)
        if abs(fraction_sum - 1.0) > 1.0e-6:
            return _blocked("VAL-ORC-009", "ORC heater duty fractions must sum to 1.0.", request)
    elif request.mode not in {
        OrcScreeningHeatMode.SINGLE_PHASE_TEMPERATURE_GAIN,
        OrcScreeningHeatMode.KNOWN_ORC_HEAT_INPUT,
    }:
        return _blocked("VAL-MODE-001", f"Unsupported ORC screening heat mode `{request.mode}`.", request)

    # Use sequential solver (Phase 2.3: simultaneous solver framework in place for future)
    current_oil_in_k = oil_in_k
    current_wf_in_k = wf_in_k
    q_orc_absorbed_w = 0.0
    min_approach_k = float("inf")
    stage_breakdown: list[dict[str, object]] = []

    for index, stage in enumerate(heater_stages, start=1):
            stage_name = stage.stage_name.strip() or f"Stage {index}"
            if request.mode is OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE:
                duty_fraction = stage.duty_fraction or 0.0
                if duty_fraction <= 0.0:
                    return _blocked("VAL-ORC-010", f"Stage `{stage_name}` requires a positive duty fraction.", request)
                requested_stage_heat_w = total_requested_heat_w * duty_fraction
                resolved_wf_out_k, achieved_q_per_kg = wf_provider.solve_outlet_temp_k(
                    request.wf_cold_stream.fluid,
                    current_wf_in_k,
                    requested_stage_heat_w / request.wf_cold_stream.mass_flow_kg_s,
                    pressure_pa=request.wf_cold_stream.inlet.pressure_pa,
                    upper_bound_temp_k=request.constraints.max_wf_outlet_temp_k,
                )
                stage_heat_w = achieved_q_per_kg * request.wf_cold_stream.mass_flow_kg_s
                resolved_oil_out_k, achieved_q_per_kg_oil = _solve_oil_cooling_outlet(
                    oil_provider,
                    request.oil_hot_stream.fluid,
                    current_oil_in_k,
                    stage_heat_w / request.oil_hot_stream.mass_flow_kg_s,
                )
                stage_heat_w = achieved_q_per_kg_oil * request.oil_hot_stream.mass_flow_kg_s
            elif request.mode is OrcScreeningHeatMode.SINGLE_PHASE_TEMPERATURE_GAIN:
                target_wf_out_k = stage.target_wf_outlet_temp_k
                if target_wf_out_k is None:
                    return _blocked("VAL-ORC-006", f"Stage `{stage_name}` requires `target_wf_outlet_temp_k`.", request)
                resolved_wf_out_k = float(target_wf_out_k)
                if resolved_wf_out_k <= current_wf_in_k:
                    return _blocked("VAL-HX-002", f"Stage `{stage_name}` outlet temperature must be above the stage inlet temperature.", request)
                upper_bound = request.constraints.max_wf_outlet_temp_k
                if upper_bound is not None and resolved_wf_out_k > upper_bound:
                    return _blocked("VAL-ORC-002", "Requested working-fluid outlet temperature exceeds the supported screening single-phase range.", request)
                stage_heat_w = request.wf_cold_stream.mass_flow_kg_s * wf_provider.heat_gain_j_kg(
                    request.wf_cold_stream.fluid,
                    current_wf_in_k,
                    resolved_wf_out_k,
                    request.wf_cold_stream.inlet.pressure_pa,
                ).value
                resolved_oil_out_k, achieved_q_per_kg = _solve_oil_cooling_outlet(
                    oil_provider,
                    request.oil_hot_stream.fluid,
                    current_oil_in_k,
                    stage_heat_w / request.oil_hot_stream.mass_flow_kg_s,
                )
                stage_heat_w = achieved_q_per_kg * request.oil_hot_stream.mass_flow_kg_s
            else:
                stage_heat_w = float(stage.heat_input_w or 0.0)
                if stage_heat_w <= 0.0:
                    return _blocked("VAL-ORC-007", f"Stage `{stage_name}` requires positive heat input.", request)
                resolved_wf_out_k, achieved_q_per_kg = wf_provider.solve_outlet_temp_k(
                    request.wf_cold_stream.fluid,
                    current_wf_in_k,
                    stage_heat_w / request.wf_cold_stream.mass_flow_kg_s,
                    pressure_pa=request.wf_cold_stream.inlet.pressure_pa,
                    upper_bound_temp_k=request.constraints.max_wf_outlet_temp_k,
                )
                stage_heat_w = achieved_q_per_kg * request.wf_cold_stream.mass_flow_kg_s
                resolved_oil_out_k, achieved_q_per_kg_oil = _solve_oil_cooling_outlet(
                    oil_provider,
                    request.oil_hot_stream.fluid,
                    current_oil_in_k,
                    stage_heat_w / request.oil_hot_stream.mass_flow_kg_s,
                )
                stage_heat_w = achieved_q_per_kg_oil * request.oil_hot_stream.mass_flow_kg_s

            if resolved_oil_out_k >= current_oil_in_k:
                return _blocked("VAL-HX-001", "Resolved oil outlet temperature must be below the oil inlet temperature.", request)

            stage_min_approach_k = min(current_oil_in_k - resolved_wf_out_k, resolved_oil_out_k - current_wf_in_k)
            if request.constraints.min_approach_delta_t_k is not None and stage_min_approach_k < request.constraints.min_approach_delta_t_k:
                return _blocked("VAL-HX-003", f"Stage `{stage_name}` violates the minimum temperature approach.", request)

            stage_breakdown.append(
                {
                    "stage_index": index,
                    "stage_name": stage_name,
                    "q_stage_w": stage_heat_w,
                    "oil_in_k": current_oil_in_k,
                    "oil_out_k": resolved_oil_out_k,
                    "wf_in_k": current_wf_in_k,
                    "wf_out_k": resolved_wf_out_k,
                    "min_approach_k": stage_min_approach_k,
                }
            )
            q_orc_absorbed_w += stage_heat_w
            min_approach_k = min(min_approach_k, stage_min_approach_k)

            # Create per-stage streams
            result_oil_in = StatePoint(
                tag=f"{request.oil_hot_stream.inlet.tag}_{stage_name.lower().replace(' ', '_')}_in",
                temp_k=current_oil_in_k,
                pressure_pa=request.oil_hot_stream.inlet.pressure_pa,
            )
            result_wf_in = StatePoint(
                tag=f"{request.wf_cold_stream.inlet.tag}_{stage_name.lower().replace(' ', '_')}_in",
                temp_k=current_wf_in_k,
                pressure_pa=request.wf_cold_stream.inlet.pressure_pa,
            )
            request_stage_oil = replace(
                request.oil_hot_stream,
                stream_id=f"{request.oil_hot_stream.stream_id}_{index}",
                display_name=f"{stage_name} Oil",
                inlet=result_oil_in,
                outlet=StatePoint(tag=f"{result_oil_in.tag}_out", temp_k=resolved_oil_out_k, pressure_pa=request.oil_hot_stream.inlet.pressure_pa),
            )
            request_stage_wf = replace(
                request.wf_cold_stream,
                stream_id=f"{request.wf_cold_stream.stream_id}_{index}",
                display_name=f"{stage_name} WF",
                inlet=result_wf_in,
                outlet=StatePoint(tag=f"{result_wf_in.tag}_out", temp_k=resolved_wf_out_k, pressure_pa=request.wf_cold_stream.inlet.pressure_pa),
            )
            stage_breakdown[-1]["oil_stream_key"] = f"resolved_oil_stage_{index}"
            stage_breakdown[-1]["wf_stream_key"] = f"resolved_wf_stage_{index}"
            stage_breakdown[-1]["oil_stream"] = request_stage_oil
            stage_breakdown[-1]["wf_stream"] = request_stage_wf

            # Per-stage property source tracking
            try:
                wf_stage_source = wf_provider.cp_j_kg_k(request.wf_cold_stream.fluid, current_wf_in_k, request.wf_cold_stream.inlet.pressure_pa).source
                if wf_stage_source == "manual_correlation":
                    wf_stage_source = "manual"
            except Exception:
                wf_stage_source = "coolprop_heos" if hasattr(wf_provider, "coolprop_name") else "manual"
            try:
                oil_stage_source = oil_provider.cp_j_kg_k(request.oil_hot_stream.fluid, 0.5 * (current_oil_in_k + resolved_oil_out_k), request.oil_hot_stream.inlet.pressure_pa).source
            except Exception:
                oil_stage_source = "unknown"
            stage_breakdown[-1]["wf_property_source"] = wf_stage_source
            stage_breakdown[-1]["oil_property_source"] = oil_stage_source

            current_oil_in_k = resolved_oil_out_k
            current_wf_in_k = resolved_wf_out_k

    # Determine overall property source for traceability via actual fluid probes
    try:
        wf_source_probe = wf_provider.cp_j_kg_k(request.wf_cold_stream.fluid, wf_in_k, request.wf_cold_stream.inlet.pressure_pa).source  # type: ignore
        wf_source = wf_source_probe if wf_source_probe in {"coolprop_heos", "manual", "manual_correlation"} else wf_source_probe
        if wf_source == "manual_correlation":
            wf_source = "manual"
    except Exception:
        wf_source = "coolprop_heos" if hasattr(wf_provider, "coolprop_name") else "manual"
    try:
        oil_source_probe = oil_provider.cp_j_kg_k(request.oil_hot_stream.fluid, 0.5 * (oil_in_k + current_oil_in_k), request.oil_hot_stream.inlet.pressure_pa).source
    except Exception:
        oil_source_probe = "unknown"

    result = ResultEnvelope(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        status=ResultStatus.SUCCESS,
        metadata={
            "calculation_mode": request.mode,
            "phase_path_supported": True,
            "heater_stage_count": len(stage_breakdown),
            "wf_property_source": wf_source,
            "oil_property_source": oil_source_probe,
            "stage_breakdown": [
                {
                    key: value
                    for key, value in stage.items()
                    if key not in {"oil_stream", "wf_stream"}
                }
                for stage in stage_breakdown
            ],
        },
    )
    result.add_metric(MetricValue("q_orc_absorbed_w", "ORC Absorbed Heat", q_orc_absorbed_w, "W"))
    result.add_metric(MetricValue("wf_temp_gain_k", "Working-Fluid Temperature Gain", current_wf_in_k - wf_in_k, "K"))
    result.add_metric(MetricValue("min_approach_k", "Minimum Temperature Approach", min_approach_k, "K"))
    # Enrich solved streams with enthalpy/entropy when detailed provider is available
    wf_out_state_extra: dict[str, float | None] = {}
    oil_out_state_extra: dict[str, float | None] = {}
    try:
        if hasattr(wf_provider, "state"):
            wf_state_in = wf_provider.state(request.wf_cold_stream.fluid, wf_in_k, request.wf_cold_stream.inlet.pressure_pa or 101325.0)  # type: ignore
            wf_state_out = wf_provider.state(request.wf_cold_stream.fluid, current_wf_in_k, request.wf_cold_stream.inlet.pressure_pa or 101325.0)  # type: ignore
            wf_out_state_extra = {
                "enthalpy_j_kg_in": wf_state_in.enthalpy_j_kg,
                "enthalpy_j_kg_out": wf_state_out.enthalpy_j_kg,
                "entropy_j_kg_k_out": wf_state_out.entropy_j_kg_k,
            }
            result.add_metric(MetricValue("wf_enthalpy_gain_j_kg", "WF Specific Enthalpy Gain", wf_state_out.enthalpy_j_kg - wf_state_in.enthalpy_j_kg, "J/kg", source=wf_source))
    except Exception:
        pass
    result.solved_streams["resolved_oil_stream"] = replace(
        request.oil_hot_stream,
        outlet=StatePoint(tag=f"{request.oil_hot_stream.inlet.tag}_out", temp_k=current_oil_in_k, pressure_pa=request.oil_hot_stream.inlet.pressure_pa),
    )
    result.solved_streams["resolved_wf_stream"] = replace(
        request.wf_cold_stream,
        outlet=StatePoint(tag=f"{request.wf_cold_stream.inlet.tag}_out", temp_k=current_wf_in_k, pressure_pa=request.wf_cold_stream.inlet.pressure_pa, enthalpy_j_kg=wf_out_state_extra.get("enthalpy_j_kg_out"), entropy_j_kg_k=wf_out_state_extra.get("entropy_j_kg_k_out")),
    )
    for stage in stage_breakdown:
        stage_index = int(stage["stage_index"])
        result.solved_streams[f"resolved_oil_stage_{stage_index}"] = stage["oil_stream"]
        result.solved_streams[f"resolved_wf_stage_{stage_index}"] = stage["wf_stream"]
    # Critical proximity check for detailed fluids
    try:
        if hasattr(wf_provider, "check_critical_proximity"):
            near, margin, msg = wf_provider.check_critical_proximity(request.wf_cold_stream.fluid, current_wf_in_k, request.wf_cold_stream.inlet.pressure_pa or 101325.0)  # type: ignore
            if near and msg:
                from whrs_orc.domain.result_schema import WarningRecord, WarningSeverity

                result.status = ResultStatus.WARNING
                result.warnings.append(
                    WarningRecord(
                        code="VAL-ORC-CRIT",
                        message=msg,
                        severity=WarningSeverity.HARD_WARNING,
                        source="orc_screening_heat_uptake",
                        recommended_action="Reduce outlet temperature/pressure or select higher critical-temperature fluid.",
                    )
                )
    except Exception:
        pass
    if wf_source == "coolprop_heos":
        result.assumptions.append(
            AssumptionRecord(
                code="ASM-ORC-HEOS",
                message="Working-fluid properties via CoolProp Helmholtz EOS (HEOS) with exact enthalpy difference (includes latent heat). Validated for R245fa, R1233zd(E), Cyclopentane and catalog fluids.",
                source="orc_screening_heat_uptake",
            )
        )
    else:
        result.assumptions.append(
            AssumptionRecord(
                code="ASM-ORC-001",
                message="ORC screening heat uptake is limited to supported single-phase temperature-gain behavior (manual cp).",
                source="orc_screening_heat_uptake",
            )
        )
    if oil_source_probe == "thermo_dippr":
        result.assumptions.append(
            AssumptionRecord(
                code="ASM-OIL-THERMO",
                message="Thermal-oil cp via thermo/chemicals DIPPR (Mixture/Chemical) with temperature-dependent properties; fallback to catalog linear when mapping absent.",
                source="orc_screening_heat_uptake",
            )
        )
    result.calc_trace.append(
        CalcTraceEntry(
            step="orc_screening_heat",
            message="Calculated ORC absorbed heat and working-fluid temperature rise from screening inputs.",
            value_snapshot={
                "q_orc_absorbed_w": q_orc_absorbed_w,
                "oil_in_k": oil_in_k,
                "oil_out_k": current_oil_in_k,
                "wf_in_k": wf_in_k,
                "wf_out_k": current_wf_in_k,
                "min_approach_k": min_approach_k,
                "heater_stage_count": len(stage_breakdown),
            },
        )
    )
    for stage in stage_breakdown:
        result.calc_trace.append(
            CalcTraceEntry(
                step=f"orc_stage_{int(stage['stage_index'])}",
                message=f"Resolved ORC heater stage `{stage['stage_name']}`.",
                value_snapshot={
                    "q_stage_w": float(stage["q_stage_w"]),
                    "oil_in_k": float(stage["oil_in_k"]),
                    "oil_out_k": float(stage["oil_out_k"]),
                    "wf_in_k": float(stage["wf_in_k"]),
                    "wf_out_k": float(stage["wf_out_k"]),
                    "min_approach_k": float(stage["min_approach_k"]),
                },
            )
        )
    return result


def _solve_oil_cooling_outlet(
    oil_provider: ThermalOilPropertyProvider,
    fluid,
    inlet_temp_k: float,
    target_heat_loss_j_kg: float,
    *,
    tolerance_j_kg: float = 1.0,
) -> tuple[float, float]:
    if target_heat_loss_j_kg <= 0.0:
        return inlet_temp_k, 0.0
    lower = max(1.0, inlet_temp_k - 400.0)
    upper = inlet_temp_k
    achievable = oil_provider.heat_gain_j_kg(fluid, lower, inlet_temp_k).value
    if achievable <= target_heat_loss_j_kg:
        return lower, achievable
    return bounded_root(
        lambda temp_k: oil_provider.heat_gain_j_kg(fluid, temp_k, inlet_temp_k).value,
        lower,
        upper,
        target_heat_loss_j_kg,
        tolerance=tolerance_j_kg,
        rel_tolerance=1.0e-6,
    )


def _resolve_heater_stages(request: OrcScreeningHeatRequest) -> list[OrcHeaterStageTarget]:
    if request.heater_stages:
        return request.heater_stages
    if request.mode is OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE:
        return [OrcHeaterStageTarget(stage_name="ORC Heater", duty_fraction=1.0)]
    if request.mode is OrcScreeningHeatMode.SINGLE_PHASE_TEMPERATURE_GAIN:
        target_wf_out_k = request.parameters.get("target_wf_outlet_temp_k")
        if target_wf_out_k is None:
            return []
        return [OrcHeaterStageTarget(stage_name="ORC Heater", target_wf_outlet_temp_k=float(target_wf_out_k))]
    q_target_w = request.parameters.get("q_orc_absorbed_target_w")
    if q_target_w is None:
        return []
    return [OrcHeaterStageTarget(stage_name="ORC Heater", heat_input_w=float(q_target_w))]


def _blocked(code: str, reason: str, request: OrcScreeningHeatRequest, *, source: str = "orc_screening_heat_uptake") -> ResultEnvelope:
    return ResultEnvelope.blocked_result(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        code=code,
        reason=reason,
        source=source,
        metadata={"calculation_mode": request.mode},
    )
