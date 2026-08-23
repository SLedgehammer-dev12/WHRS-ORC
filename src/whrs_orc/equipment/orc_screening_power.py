from __future__ import annotations

from uuid import uuid4

from whrs_orc.domain.result_schema import AssumptionRecord, CalcTraceEntry, MetricValue, ResultEnvelope, ResultStatus, WarningRecord, WarningSeverity
from whrs_orc.equipment.contracts import OrcScreeningPowerMode, OrcScreeningPowerRequest


MODEL_NAME = "orc_screening_power"
MODEL_VERSION = "0.2.0"

DEFAULT_MOTOR_EFFICIENCY = 0.92


def solve_orc_screening_power(request: OrcScreeningPowerRequest) -> ResultEnvelope:
    if request.q_orc_absorbed_w <= 0.0:
        return _blocked("VAL-ORC-004", "ORC absorbed heat must be positive for screening power calculation.", request)

    if request.mode is OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY:
        if request.eta_orc_gross_target is None:
            return _blocked("VAL-ORC-008", "Gross-power-from-efficiency mode requires `eta_orc_gross_target`.", request)
        eta_orc_gross = request.eta_orc_gross_target
        if eta_orc_gross < 0.0 or eta_orc_gross > 1.0:
            return _blocked("VAL-ORC-003", "ORC gross efficiency must be between 0 and 1.", request)
        gross_electric_power_w = eta_orc_gross * request.q_orc_absorbed_w
    elif request.mode is OrcScreeningPowerMode.GROSS_EFFICIENCY_FROM_POWER:
        if request.gross_electric_power_target_w is None:
            return _blocked("VAL-ORC-009", "Gross-efficiency-from-power mode requires `gross_electric_power_target_w`.", request)
        gross_electric_power_w = request.gross_electric_power_target_w
        if gross_electric_power_w < 0.0 or gross_electric_power_w > request.q_orc_absorbed_w:
            return _blocked("VAL-ORC-004", "Gross electric power cannot exceed absorbed ORC heat in screening mode.", request)
        eta_orc_gross = gross_electric_power_w / request.q_orc_absorbed_w
    else:
        return _blocked("VAL-MODE-001", f"Unsupported ORC screening power mode `{request.mode}`.", request)

    motor_efficiency = request.motor_efficiency
    if motor_efficiency is None:
        motor_efficiency = DEFAULT_MOTOR_EFFICIENCY
    if not 0.0 < motor_efficiency <= 1.0:
        return _blocked("VAL-ORC-010", "Motor efficiency must be between 0 and 1.", request)

    pump_orc_electric_w = request.pump_orc_power_w / motor_efficiency
    net_electric_power_w = (
        gross_electric_power_w
        - pump_orc_electric_w
        - request.pump_oil_power_w
        - request.fan_acc_power_w
        - request.aux_power_w
    )

    result = ResultEnvelope(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        status=ResultStatus.SUCCESS,
        metadata={"calculation_mode": request.mode},
    )
    result.add_metric(MetricValue("gross_electric_power_w", "Gross Electric Power", gross_electric_power_w, "W"))
    result.add_metric(MetricValue("net_electric_power_w", "Net Electric Power", net_electric_power_w, "W"))
    result.add_metric(MetricValue("eta_orc_gross", "ORC Gross Efficiency", eta_orc_gross, "1"))
    if request.q_exhaust_available_w is not None and request.q_exhaust_available_w > 0.0:
        result.add_metric(
            MetricValue(
                "eta_system_gross",
                "Gross System Efficiency",
                gross_electric_power_w / request.q_exhaust_available_w,
                "1",
            )
        )
        result.add_metric(
            MetricValue(
                "eta_system_net",
                "Net System Efficiency",
                net_electric_power_w / request.q_exhaust_available_w,
                "1",
            )
        )
    if request.pump_orc_power_w > 0.0 or request.pump_oil_power_w > 0.0 or request.fan_acc_power_w > 0.0 or request.aux_power_w > 0.0:
        result.add_metric(
            MetricValue("total_parasitic_electric_power_w", "Total Parasitic Electric Power", net_electric_power_w - gross_electric_power_w, "W")
        )

    assumptions = [
        AssumptionRecord(
            code="ASM-ORC-002",
            message="Gross electric power is estimated from absorbed ORC heat using a screening efficiency basis and is referenced at the generator terminals.",
            source="orc_screening_power",
        ),
        AssumptionRecord(
            code="ASM-ORC-NET",
            message=(
                "Net electric power subtracts ORC pump (divided by motor efficiency), thermal-oil pump, air-cooler fan, "
                "and auxiliary loads from gross generator power without applying an additional generator efficiency."
            ),
            source="orc_screening_power",
        ),
    ]
    if motor_efficiency != DEFAULT_MOTOR_EFFICIENCY:
        assumptions.append(
            AssumptionRecord(
                code="ASM-ORC-MOTOR",
                message=f"Motor efficiency used for the ORC pump electrical draw is {motor_efficiency:.3f}.",
                source="orc_screening_power",
            )
        )
    if not (request.pump_orc_power_w > 0.0 or request.pump_oil_power_w > 0.0 or request.fan_acc_power_w > 0.0 or request.aux_power_w > 0.0):
        assumptions.append(
            AssumptionRecord(
                code="ASM-ORC-PARASITIC",
                message="All parasitic loads (ORC pump, oil pump, fan, auxiliaries) default to zero because no values were provided.",
                source="orc_screening_power",
            )
        )
    result.assumptions.extend(assumptions)
    result.calc_trace.append(
        CalcTraceEntry(
            step="orc_screening_power",
            message="Calculated ORC screening gross and net power from parasitic loads.",
            value_snapshot={
                "q_orc_absorbed_w": request.q_orc_absorbed_w,
                "gross_electric_power_w": gross_electric_power_w,
                "pump_orc_electric_w": pump_orc_electric_w,
                "pump_oil_power_w": request.pump_oil_power_w,
                "fan_acc_power_w": request.fan_acc_power_w,
                "aux_power_w": request.aux_power_w,
                "net_electric_power_w": net_electric_power_w,
                "eta_orc_gross": eta_orc_gross,
            },
        )
    )
    if net_electric_power_w < 0.0:
        result.status = ResultStatus.WARNING
        result.warnings.append(
            WarningRecord(
                code="VAL-ORC-NET",
                message="Net electric power is negative; parasitic loads exceed gross generation at this operating point.",
                severity=WarningSeverity.HARD_WARNING,
                source="orc_screening_power",
            )
        )
    return result


def _blocked(code: str, reason: str, request: OrcScreeningPowerRequest, *, source: str = "orc_screening_power") -> ResultEnvelope:
    return ResultEnvelope.blocked_result(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        code=code,
        reason=reason,
        source=source,
        metadata={"calculation_mode": request.mode},
    )