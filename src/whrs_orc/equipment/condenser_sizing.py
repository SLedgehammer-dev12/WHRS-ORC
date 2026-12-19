from __future__ import annotations

import math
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
from whrs_orc.equipment.contracts import AirCooledCondenserRequest


MODEL_NAME = "air_cooled_condenser"
MODEL_VERSION = "0.1.0"

_R_AIR_DRY_J_KG_K = 287.058
_P_STD_PA = 101_325.0


def _is_pos(value: float) -> bool:
    return math.isfinite(value) and value > 0.0


def _is_non_neg(value: float) -> bool:
    return math.isfinite(value) and value >= 0.0


def _lmtd(dt1: float, dt2: float) -> float:
    if abs(dt1 - dt2) < 1e-9:
        return 0.5 * (dt1 + dt2)
    return (dt1 - dt2) / math.log(dt1 / dt2)


def solve_air_cooled_condenser(request: AirCooledCondenserRequest) -> ResultEnvelope:
    """Size a two-zone (desuperheating + condensing) air-cooled ORC condenser in SI units."""
    valid_inputs = (
        _is_pos(request.q_condenser_w)
        and _is_pos(request.t_cond_sat_k)
        and _is_pos(request.t_vapor_in_k)
        and _is_pos(request.ambient_temp_k)
        and _is_pos(request.air_temp_rise_k)
        and _is_pos(request.air_cp_j_kg_k)
        and _is_non_neg(request.air_pressure_drop_pa)
        and (math.isfinite(request.fan_efficiency) and 0.0 < request.fan_efficiency <= 1.0)
        and (math.isfinite(request.motor_efficiency) and 0.0 < request.motor_efficiency <= 1.0)
        and _is_pos(request.u_overall_condensing_w_m2_k)
        and _is_pos(request.u_overall_desuperheat_w_m2_k)
        and (_is_non_neg(request.q_desuperheat_w) and request.q_desuperheat_w <= request.q_condenser_w)
        and (request.air_density_kg_m3 is None or _is_pos(request.air_density_kg_m3))
        and not (request.q_desuperheat_w > 0.0 and request.t_vapor_in_k < request.t_cond_sat_k)
    )
    if not valid_inputs:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-ACC-INPUT",
            reason="Air-cooled condenser inputs contain non-positive, out-of-range, or thermally inconsistent parameters.",
            source="air_cooled_condenser",
            suggested_action="Verify positive condenser heat load, air temperature rise, efficiencies in (0, 1], and 0 <= q_desuperheat_w <= q_condenser_w.",
        )

    rho_air = (
        request.air_density_kg_m3
        if request.air_density_kg_m3 is not None
        else _P_STD_PA / (_R_AIR_DRY_J_KG_K * request.ambient_temp_k)
    )
    m_air_kg_s = request.q_condenser_w / (request.air_cp_j_kg_k * request.air_temp_rise_k)
    v_air_m3_s = m_air_kg_s / rho_air

    t_air_in_k = request.ambient_temp_k
    t_air_out_k = t_air_in_k + request.air_temp_rise_k
    q_desup_w = request.q_desuperheat_w
    q_condensing_w = request.q_condenser_w - q_desup_w
    t_air_mid_k = t_air_in_k + request.air_temp_rise_k * (q_condensing_w / request.q_condenser_w)

    dt_pinch_k = request.t_cond_sat_k - t_air_mid_k
    dt_cold_end_k = request.t_cond_sat_k - t_air_in_k
    if q_desup_w > 0.0:
        dt_hot_end_k = request.t_vapor_in_k - t_air_out_k
        min_approach_k = min(dt_pinch_k, dt_cold_end_k, dt_hot_end_k)
    else:
        dt_hot_end_k = request.t_cond_sat_k - t_air_out_k
        min_approach_k = min(dt_pinch_k, dt_cold_end_k)

    if min_approach_k <= 0.0:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-ACC-CROSS",
            reason=(
                f"Air-cooled condenser temperature cross detected (min approach = {min_approach_k:.2f} K "
                f"between T_sat={request.t_cond_sat_k - 273.15:.1f} C and air {t_air_in_k - 273.15:.1f}->{t_air_out_k - 273.15:.1f} C)."
            ),
            source="air_cooled_condenser",
            suggested_action="Increase condensing saturation pressure/temperature or reduce cooling air temperature rise.",
        )

    warnings: list[WarningRecord] = []
    if min_approach_k < request.constraints.min_pinch_k:
        warnings.append(
            WarningRecord(
                code="VAL-ACC-PINCH",
                message=(
                    f"ACC minimum temperature approach ({min_approach_k:.2f} K) is below target "
                    f"{request.constraints.min_pinch_k:.2f} K."
                ),
                severity=WarningSeverity.HARD_WARNING,
                source="air_cooled_condenser",
            )
        )

    ua_cond_w_k = 0.0
    area_cond_m2 = 0.0
    lmtd_cond_k = 0.0
    if q_condensing_w > 0.0:
        lmtd_cond_k = _lmtd(request.t_cond_sat_k - t_air_mid_k, request.t_cond_sat_k - t_air_in_k)
        ua_cond_w_k = q_condensing_w / lmtd_cond_k
        area_cond_m2 = ua_cond_w_k / request.u_overall_condensing_w_m2_k

    ua_desup_w_k = 0.0
    area_desup_m2 = 0.0
    lmtd_desup_k = 0.0
    if q_desup_w > 0.0:
        lmtd_desup_k = _lmtd(request.t_vapor_in_k - t_air_out_k, request.t_cond_sat_k - t_air_mid_k)
        ua_desup_w_k = q_desup_w / lmtd_desup_k
        area_desup_m2 = ua_desup_w_k / request.u_overall_desuperheat_w_m2_k

    ua_total_w_k = ua_cond_w_k + ua_desup_w_k
    area_total_m2 = area_cond_m2 + area_desup_m2
    lmtd_effective_k = request.q_condenser_w / ua_total_w_k

    fan_shaft_power_w = v_air_m3_s * request.air_pressure_drop_pa / request.fan_efficiency
    fan_electric_power_w = fan_shaft_power_w / request.motor_efficiency
    fan_power_to_heat_ratio = fan_electric_power_w / request.q_condenser_w

    if fan_power_to_heat_ratio > request.constraints.max_fan_power_ratio:
        warnings.append(
            WarningRecord(
                code="VAL-ACC-FAN",
                message=(
                    f"ACC fan electric power ratio ({fan_power_to_heat_ratio:.4f}) exceeds limit "
                    f"{request.constraints.max_fan_power_ratio:.4f}."
                ),
                severity=WarningSeverity.HARD_WARNING,
                source="air_cooled_condenser",
            )
        )

    assumptions = [
        AssumptionRecord(
            code="ASM-ACC-U",
            message=(
                f"Rough ACC fin-tube sizing uses fixed zone overall HTCs "
                f"(U_cond={request.u_overall_condensing_w_m2_k:.1f} W/m2-K, "
                f"U_desup={request.u_overall_desuperheat_w_m2_k:.1f} W/m2-K) and counterflow air temperature profile."
            ),
            source="air_cooled_condenser",
        ),
        AssumptionRecord(
            code="ASM-ACC-AIR",
            message=f"Cooling air density evaluated at 101.325 kPa dry ideal gas ({rho_air:.3f} kg/m3) unless overridden.",
            source="air_cooled_condenser",
        ),
    ]

    status = ResultStatus.WARNING if warnings else ResultStatus.SUCCESS
    result = ResultEnvelope(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        status=status,
        warnings=warnings,
        assumptions=assumptions,
        metadata={
            "equipment_id": request.equipment_id,
            "two_zone": q_desup_w > 0.0,
            "case_context": dict(request.case_context),
        },
    )

    result.add_metric(MetricValue("q_condenser_w", "Total Condenser Heat Rejection", request.q_condenser_w, "W"))
    result.add_metric(MetricValue("q_condensing_w", "Condensing Zone Heat Duty", q_condensing_w, "W"))
    result.add_metric(MetricValue("q_desuperheat_w", "Desuperheating Zone Heat Duty", q_desup_w, "W"))
    result.add_metric(MetricValue("air_mass_flow_kg_s", "Cooling Air Mass Flow", m_air_kg_s, "kg/s"))
    result.add_metric(MetricValue("air_vol_flow_m3_s", "Cooling Air Volumetric Flow", v_air_m3_s, "m3/s"))
    result.add_metric(MetricValue("air_density_kg_m3", "Cooling Air Density", rho_air, "kg/m3"))
    result.add_metric(MetricValue("t_air_in_k", "Cooling Air Inlet Temperature", t_air_in_k, "K"))
    result.add_metric(MetricValue("t_air_mid_k", "Zone Interface Air Temperature", t_air_mid_k, "K"))
    result.add_metric(MetricValue("t_air_out_k", "Cooling Air Outlet Temperature", t_air_out_k, "K"))
    result.add_metric(MetricValue("min_approach_k", "Minimum Air-Side Approach", min_approach_k, "K"))
    result.add_metric(MetricValue("lmtd_cond_k", "Condensing Zone LMTD", lmtd_cond_k, "K"))
    result.add_metric(MetricValue("lmtd_desup_k", "Desuperheating Zone LMTD", lmtd_desup_k, "K"))
    result.add_metric(MetricValue("lmtd_effective_k", "Effective Overall LMTD", lmtd_effective_k, "K"))
    result.add_metric(MetricValue("ua_cond_w_k", "Condensing Zone UA", ua_cond_w_k, "W/K"))
    result.add_metric(MetricValue("ua_desup_w_k", "Desuperheating Zone UA", ua_desup_w_k, "W/K"))
    result.add_metric(MetricValue("ua_total_w_k", "Total ACC UA", ua_total_w_k, "W/K"))
    result.add_metric(MetricValue("area_cond_m2", "Condensing Zone Fin-Tube Area", area_cond_m2, "m2"))
    result.add_metric(MetricValue("area_desup_m2", "Desuperheating Zone Fin-Tube Area", area_desup_m2, "m2"))
    result.add_metric(MetricValue("area_total_m2", "Total Rough ACC Surface Area", area_total_m2, "m2"))
    result.add_metric(MetricValue("fan_shaft_power_w", "ACC Fan Shaft Power", fan_shaft_power_w, "W"))
    result.add_metric(MetricValue("fan_electric_power_w", "ACC Fan Electric Power", fan_electric_power_w, "W"))
    result.add_metric(MetricValue("fan_power_to_heat_ratio", "ACC Fan Power to Heat Ratio", fan_power_to_heat_ratio, "1"))

    result.calc_trace.append(
        CalcTraceEntry(
            step="air_cooled_condenser_sizing",
            message="Solved counterflow 2-zone ACC air balance, LMTD/UA rough area, and fan power.",
            backend_used="ideal_air_lmtd",
            value_snapshot={
                "air_mass_flow_kg_s": m_air_kg_s,
                "air_vol_flow_m3_s": v_air_m3_s,
                "min_approach_k": min_approach_k,
                "ua_total_w_k": ua_total_w_k,
                "area_total_m2": area_total_m2,
                "fan_electric_power_w": fan_electric_power_w,
            },
        )
    )
    return result
