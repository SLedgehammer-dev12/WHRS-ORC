from __future__ import annotations

import math
from dataclasses import replace
from typing import Any
from uuid import uuid4

from whrs_orc.domain.result_schema import (
    AssumptionRecord,
    CalcTraceEntry,
    MetricValue,
    ResultEnvelope,
    ResultStatus,
    WarningRecord,
    WarningSeverity,
)
from whrs_orc.equipment.condenser_sizing import solve_air_cooled_condenser
from whrs_orc.equipment.contracts import (
    AirCooledCondenserRequest,
    OffDesignMapParameters,
    OrcDetailedCycleMode,
    OrcDetailedCycleRequest,
)
from whrs_orc.equipment.orc_detailed_cycle import solve_orc_detailed_cycle
from whrs_orc.properties.catalog import backend_status
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider


MODEL_NAME = "orc_off_design"
MODEL_VERSION = "0.1.0"


def _envelope_summary(env: ResultEnvelope) -> dict[str, Any]:
    return {
        "model_name": env.model_name,
        "status": env.status.value,
        "values_si": {k: m.value_si for k, m in env.values.items()},
        "warning_codes": [w.code for w in env.warnings],
    }


def evaluate_part_load_efficiencies(
    load_fraction: float,
    eta_turbine_des: float,
    eta_pump_des: float,
    map_params: OffDesignMapParameters = OffDesignMapParameters(),
) -> tuple[float, float]:
    """Evaluate quadratic part-load isentropic efficiencies for ORC turbine and feed pump."""
    if not (math.isfinite(load_fraction) and load_fraction > 0.0):
        raise ValueError(f"load_fraction must be finite and positive (got {load_fraction}).")
    if not (0.0 < eta_turbine_des <= 1.0 and 0.0 < eta_pump_des <= 1.0):
        raise ValueError("Design efficiencies must lie in (0, 1].")

    eta_t = max(
        0.25 * eta_turbine_des,
        min(
            eta_turbine_des,
            eta_turbine_des * (1.0 - map_params.turbine_part_load_coeff * (1.0 - load_fraction) ** 2),
        ),
    )
    eta_p = max(
        0.20 * eta_pump_des,
        min(
            eta_pump_des,
            eta_pump_des * (1.0 - map_params.pump_part_load_coeff * (1.0 - load_fraction) ** 2),
        ),
    )
    return eta_t, eta_p


def stodola_evaporator_pressure_pa(
    load_fraction: float,
    p_evap_des_pa: float,
    p_cond_des_pa: float,
    p_cond_od_pa: float,
) -> float:
    """Compute sliding evaporator inlet pressure via Stodola's ellipse law."""
    if not (math.isfinite(load_fraction) and load_fraction > 0.0):
        raise ValueError(f"load_fraction must be positive (got {load_fraction}).")
    if not (p_evap_des_pa > p_cond_des_pa > 0.0 and p_cond_od_pa > 0.0):
        raise ValueError("Pressures must satisfy p_evap_des_pa > p_cond_des_pa > 0 and p_cond_od_pa > 0.")

    p_sq = (p_cond_od_pa**2) + (load_fraction**2) * ((p_evap_des_pa**2) - (p_cond_des_pa**2))
    return math.sqrt(max(p_sq, (p_cond_od_pa * 1.05) ** 2))


def run_orc_off_design_point(
    design_request: OrcDetailedCycleRequest,
    design_result: ResultEnvelope,
    *,
    load_fraction: float,
    ambient_temp_k: float,
    acc_template: AirCooledCondenserRequest | None = None,
    map_params: OffDesignMapParameters = OffDesignMapParameters(),
    wf_provider: WorkingFluidDetailedProvider | None = None,
    oil_provider: ThermalOilPropertyProvider | None = None,
) -> ResultEnvelope:
    """Solve one coupled Track B ORC + ACC off-design operating point at (load_fraction, ambient_temp_k)."""
    if not (math.isfinite(load_fraction) and load_fraction > 0.0 and math.isfinite(ambient_temp_k) and ambient_temp_k > 0.0):
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-OD-INPUT",
            reason="Off-design evaluation requires positive finite load_fraction and ambient_temp_k.",
            source="orc_off_design",
        )

    if design_result.blocked_state.blocked:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-OD-DESIGN-BLK",
            reason=f"Design baseline is blocked: {design_result.blocked_state.reason}",
            source="orc_off_design",
            suggested_action="Resolve design-point cycle errors before running off-design sweeps.",
        )

    if not backend_status().get("coolprop", False):
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-PROP-001",
            reason="Required property backend `coolprop` is not installed for off-design ORC evaluation.",
            source="property_backend",
            suggested_action="Install CoolProp (`pip install CoolProp`).",
        )

    wf = wf_provider or WorkingFluidDetailedProvider()
    eta_t_od, eta_p_od = evaluate_part_load_efficiencies(
        load_fraction,
        design_request.turbine_isentropic_efficiency,
        design_request.pump_isentropic_efficiency,
        map_params,
    )

    air_rise = acc_template.air_temp_rise_k if acc_template is not None else 12.0
    min_pinch = acc_template.constraints.min_pinch_k if acc_template is not None else 5.0
    t_cond_target_k = max(map_params.min_condensing_temp_k, ambient_temp_k + air_rise + min_pinch)

    try:
        sat_cond = wf.saturation_by_temperature(design_request.working_fluid, t_cond_target_k)
    except ValueError as exc:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-OD-COND",
            reason=str(exc),
            source="orc_off_design",
            suggested_action="Lower ambient temperature or ACC approach/rise target below fluid critical temperature.",
        )

    p_cond_od_pa = sat_cond.pressure_pa
    if map_params.stodola_enabled:
        p_evap_od_pa = stodola_evaporator_pressure_pa(
            load_fraction,
            design_request.evaporator_pressure_pa,
            design_request.condenser_pressure_pa,
            p_cond_od_pa,
        )
    else:
        p_evap_od_pa = design_request.evaporator_pressure_pa

    scaled_exh = (
        design_request.q_exhaust_available_w * load_fraction
        if design_request.q_exhaust_available_w is not None
        else None
    )
    req_kwargs: dict[str, Any] = {
        "evaporator_pressure_pa": p_evap_od_pa,
        "condenser_pressure_pa": p_cond_od_pa,
        "turbine_isentropic_efficiency": eta_t_od,
        "pump_isentropic_efficiency": eta_p_od,
        "ambient_temp_k": ambient_temp_k,
        "q_exhaust_available_w": scaled_exh,
    }
    if design_request.mode is OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT and design_request.q_orc_heat_input_w is not None:
        req_kwargs["q_orc_heat_input_w"] = design_request.q_orc_heat_input_w * load_fraction
    elif design_request.mode is OrcDetailedCycleMode.SOLVE_FROM_MASS_FLOW and design_request.wf_mass_flow_kg_s is not None:
        req_kwargs["wf_mass_flow_kg_s"] = design_request.wf_mass_flow_kg_s * load_fraction
    if design_request.oil_hot_stream is not None:
        req_kwargs["oil_hot_stream"] = replace(
            design_request.oil_hot_stream,
            mass_flow_kg_s=design_request.oil_hot_stream.mass_flow_kg_s * load_fraction,
        )

    od_req = replace(design_request, **req_kwargs)
    cycle_res = solve_orc_detailed_cycle(od_req, wf_provider=wf, oil_provider=oil_provider)
    if cycle_res.blocked_state.blocked:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code=cycle_res.blocked_state.code or "VAL-OD-CYCLE",
            reason=cycle_res.blocked_state.reason or "Off-design ORC cycle blocked.",
            source=cycle_res.blocked_state.source or "orc_detailed_cycle",
            suggested_action=cycle_res.blocked_state.suggested_action,
        )

    state_rows = cycle_res.tables.get("state_points", [])
    vap_row = next((r for r in state_rows if r.get("state") == "4r_recup_hot_out"), None)
    if vap_row is None:
        vap_row = next((r for r in state_rows if r.get("state") == "4_turbine_outlet"), None)
    t_vapor_in_k = float(vap_row["temp_k"]) if vap_row is not None else sat_cond.t_sat_k
    h_vapor_in = float(vap_row["enthalpy_j_kg"]) if vap_row is not None else sat_cond.h_vap_j_kg

    m_wf = cycle_res.values["wf_mass_flow_kg_s"].value_si
    q_cond_w = cycle_res.values["q_condenser_w"].value_si
    q_desup_w = min(q_cond_w, m_wf * max(0.0, h_vapor_in - sat_cond.h_vap_j_kg))

    if acc_template is not None:
        acc_req = replace(
            acc_template,
            equipment_id=f"{design_request.equipment_id}_acc_od",
            q_condenser_w=q_cond_w,
            t_cond_sat_k=sat_cond.t_sat_k,
            t_vapor_in_k=max(sat_cond.t_sat_k, t_vapor_in_k),
            q_desuperheat_w=q_desup_w,
            ambient_temp_k=ambient_temp_k,
        )
    else:
        acc_req = AirCooledCondenserRequest(
            equipment_id=f"{design_request.equipment_id}_acc_od",
            q_condenser_w=q_cond_w,
            t_cond_sat_k=sat_cond.t_sat_k,
            t_vapor_in_k=max(sat_cond.t_sat_k, t_vapor_in_k),
            q_desuperheat_w=q_desup_w,
            ambient_temp_k=ambient_temp_k,
        )

    acc_res = solve_air_cooled_condenser(acc_req)
    if acc_res.blocked_state.blocked:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code=acc_res.blocked_state.code or "VAL-OD-ACC",
            reason=acc_res.blocked_state.reason or "Off-design air-cooled condenser blocked.",
            source=acc_res.blocked_state.source or "air_cooled_condenser",
            suggested_action=acc_res.blocked_state.suggested_action,
        )

    gross_el = cycle_res.values["gross_electric_power_w"].value_si
    pump_orc_el = cycle_res.values["p_pump_orc_electric_w"].value_si
    fan_electric_w = acc_res.values["fan_electric_power_w"].value_si
    total_parasitic_w = pump_orc_el + design_request.pump_oil_power_w + fan_electric_w + design_request.aux_power_w
    net_el = gross_el - total_parasitic_w
    q_absorbed_w = cycle_res.values["q_orc_absorbed_w"].value_si
    eta_orc_net = net_el / q_absorbed_w if q_absorbed_w > 0.0 else 0.0
    eta_orc_gross = cycle_res.values["eta_orc_gross"].value_si

    warnings: list[WarningRecord] = []
    if load_fraction < map_params.min_load_fraction:
        warnings.append(
            WarningRecord(
                code="VAL-OD-LOWLOAD",
                message=f"Part-load fraction ({load_fraction:.2f}) is below minimum stable turbine map limit ({map_params.min_load_fraction:.2f}).",
                severity=WarningSeverity.HARD_WARNING,
                source="orc_off_design",
            )
        )
    elif load_fraction > map_params.max_load_fraction:
        warnings.append(
            WarningRecord(
                code="VAL-OD-OVERLOAD",
                message=f"Overload fraction ({load_fraction:.2f}) exceeds turbine swallowing map limit ({map_params.max_load_fraction:.2f}).",
                severity=WarningSeverity.HARD_WARNING,
                source="orc_off_design",
            )
        )

    for warn in (*cycle_res.warnings, *acc_res.warnings):
        if warn.code == "VAL-ORC-NET" and net_el >= 0.0:
            continue
        warnings.append(warn)

    if net_el < 0.0 and not any(w.code == "VAL-ORC-NET" for w in warnings):
        warnings.append(
            WarningRecord(
                code="VAL-ORC-NET",
                message="Net electric power is negative after coupled ACC fan parasitic loads.",
                severity=WarningSeverity.HARD_WARNING,
                source="orc_off_design",
            )
        )

    assumptions = [
        AssumptionRecord(
            code="ASM-OD-STODOLA",
            message=(
                "Stodola ellipse pressure-flow relation applied to sliding evaporator pressure; "
                "disabled if `stodola_enabled=False`."
            ),
            source="orc_off_design",
        ),
        AssumptionRecord(
            code="ASM-OD-MAP",
            message=(
                f"Quadratic part-load efficiency curves applied around design point "
                f"(c_turb={map_params.turbine_part_load_coeff:.2f}, c_pump={map_params.pump_part_load_coeff:.2f}) "
                "coupled with 2-zone ACC fan power."
            ),
            source="orc_off_design",
        ),
    ]

    status = ResultStatus.WARNING if any(w.severity is WarningSeverity.HARD_WARNING for w in warnings) else ResultStatus.SUCCESS
    result = ResultEnvelope(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        status=status,
        warnings=warnings,
        assumptions=assumptions,
        metadata={
            "load_fraction": load_fraction,
            "ambient_temp_k": ambient_temp_k,
            "stodola_enabled": map_params.stodola_enabled,
            "cycle_result": _envelope_summary(cycle_res),
            "acc_result": _envelope_summary(acc_res),
        },
    )

    result.add_metric(MetricValue("load_fraction", "Thermal Load Fraction", load_fraction, "1"))
    result.add_metric(MetricValue("ambient_temp_k", "Ambient Dry-Bulb Temperature", ambient_temp_k, "K"))
    result.add_metric(MetricValue("p_evap_od_pa", "Off-Design Evaporator Pressure", p_evap_od_pa, "Pa"))
    result.add_metric(MetricValue("p_cond_od_pa", "Off-Design Condenser Pressure", p_cond_od_pa, "Pa"))
    result.add_metric(MetricValue("t_sat_cond_od_k", "Off-Design Condensing Temperature", sat_cond.t_sat_k, "K"))
    result.add_metric(MetricValue("eta_turbine_od", "Off-Design Turbine Isentropic Eff.", eta_t_od, "1"))
    result.add_metric(MetricValue("eta_pump_od", "Off-Design Pump Isentropic Eff.", eta_p_od, "1"))
    result.add_metric(MetricValue("wf_mass_flow_kg_s", "Working-Fluid Mass Flow", m_wf, "kg/s"))
    result.add_metric(MetricValue("q_orc_absorbed_w", "ORC Absorbed Heat", q_absorbed_w, "W"))
    result.add_metric(MetricValue("q_condenser_w", "Condenser Heat Rejection", q_cond_w, "W"))
    result.add_metric(MetricValue("acc_area_total_m2", "ACC Required Surface Area", acc_res.values["area_total_m2"].value_si, "m2"))
    result.add_metric(MetricValue("acc_fan_electric_power_w", "ACC Fan Electric Power", fan_electric_w, "W"))
    result.add_metric(MetricValue("gross_electric_power_w", "Gross Electric Power", gross_el, "W"))
    result.add_metric(MetricValue("total_parasitic_electric_power_w", "Total Parasitic Electric Power", total_parasitic_w, "W"))
    result.add_metric(MetricValue("net_electric_power_w", "Net Electric Power", net_el, "W"))
    result.add_metric(MetricValue("eta_orc_gross", "ORC Gross Electric Efficiency", eta_orc_gross, "1"))
    result.add_metric(MetricValue("eta_orc_net", "ORC Net Electric Efficiency", eta_orc_net, "1"))

    result.calc_trace.append(
        CalcTraceEntry(
            step="orc_off_design_point",
            message="Solved coupled off-design ORC cycle + 2-zone ACC fan power.",
            backend_used="coolprop_heos+ideal_air_lmtd",
            value_snapshot={
                "load_fraction": load_fraction,
                "ambient_temp_k": ambient_temp_k,
                "p_evap_od_pa": p_evap_od_pa,
                "p_cond_od_pa": p_cond_od_pa,
                "gross_electric_power_w": gross_el,
                "acc_fan_electric_power_w": fan_electric_w,
                "net_electric_power_w": net_el,
            },
        )
    )
    return result


def run_orc_off_design_matrix(
    design_request: OrcDetailedCycleRequest,
    design_result: ResultEnvelope,
    *,
    load_fractions: tuple[float, ...] = (0.5, 0.75, 1.0, 1.1),
    ambient_temps_k: tuple[float, ...] = (283.15, 298.15, 313.15),
    acc_template: AirCooledCondenserRequest | None = None,
    map_params: OffDesignMapParameters = OffDesignMapParameters(),
    wf_provider: WorkingFluidDetailedProvider | None = None,
    oil_provider: ThermalOilPropertyProvider | None = None,
) -> list[dict[str, Any]]:
    """Run an off-design sweep across load_fractions and ambient_temps_k, returning flat JSON-safe rows."""
    wf = wf_provider or WorkingFluidDetailedProvider()
    rows: list[dict[str, Any]] = []
    for load_frac in load_fractions:
        for amb_k in ambient_temps_k:
            res = run_orc_off_design_point(
                design_request,
                design_result,
                load_fraction=load_frac,
                ambient_temp_k=amb_k,
                acc_template=acc_template,
                map_params=map_params,
                wf_provider=wf,
                oil_provider=oil_provider,
            )
            if res.blocked_state.blocked:
                rows.append(
                    {
                        "load_fraction": float(load_frac),
                        "ambient_temp_k": float(amb_k),
                        "status": res.status.value,
                        "blocked": True,
                        "blocked_code": res.blocked_state.code,
                        "blocked_reason": res.blocked_state.reason,
                    }
                )
            else:
                rows.append(
                    {
                        "load_fraction": float(load_frac),
                        "ambient_temp_k": float(amb_k),
                        "status": res.status.value,
                        "blocked": False,
                        "p_evap_od_pa": res.values["p_evap_od_pa"].value_si,
                        "p_cond_od_pa": res.values["p_cond_od_pa"].value_si,
                        "t_sat_cond_od_k": res.values["t_sat_cond_od_k"].value_si,
                        "eta_turbine_od": res.values["eta_turbine_od"].value_si,
                        "acc_fan_electric_power_w": res.values["acc_fan_electric_power_w"].value_si,
                        "acc_area_total_m2": res.values["acc_area_total_m2"].value_si,
                        "gross_electric_power_w": res.values["gross_electric_power_w"].value_si,
                        "net_electric_power_w": res.values["net_electric_power_w"].value_si,
                        "eta_orc_net": res.values["eta_orc_net"].value_si,
                    }
                )
    return rows
