from __future__ import annotations

from uuid import uuid4

from whrs_orc.domain.models import FluidSpec, ProcessStream
from whrs_orc.domain.result_schema import ResultEnvelope
from whrs_orc.equipment.contracts import (
    OrcDetailedCycleConstraints,
    OrcDetailedCycleMode,
    OrcDetailedCycleRequest,
)
from whrs_orc.equipment.orc_detailed_cycle import MODEL_NAME, MODEL_VERSION, solve_orc_detailed_cycle
from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
from whrs_orc.properties.working_fluid_detailed import WorkingFluidDetailedProvider


def build_detailed_orc_request_from_upstream(
    boiler_result: ResultEnvelope,
    loop_result: ResultEnvelope,
    *,
    working_fluid: FluidSpec,
    evaporator_pressure_pa: float,
    condenser_pressure_pa: float,
    superheat_delta_t_k: float = 10.0,
    subcooling_delta_t_k: float = 2.0,
    turbine_isentropic_efficiency: float = 0.82,
    pump_isentropic_efficiency: float = 0.75,
    mech_gen_efficiency: float = 0.96,
    motor_efficiency: float = 0.92,
    recuperator_effectiveness: float = 0.0,
    wf_mass_flow_kg_s: float | None = None,
    oil_return_temp_k: float | None = None,
    fan_acc_power_w: float = 0.0,
    aux_power_w: float = 0.0,
    pump_oil_power_w: float | None = None,
    constraints: OrcDetailedCycleConstraints | None = None,
    oil_provider: ThermalOilPropertyProvider | None = None,
) -> OrcDetailedCycleRequest | ResultEnvelope:
    """Build a coupled Track B OrcDetailedCycleRequest from upstream boiler + oil loop results."""
    if boiler_result.blocked_state.blocked:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code=boiler_result.blocked_state.code or "VAL-UPSTREAM-BOILER",
            reason=f"Upstream boiler is blocked: {boiler_result.blocked_state.reason}",
            source="detailed_orc_case",
            suggested_action=boiler_result.blocked_state.suggested_action,
        )
    if loop_result.blocked_state.blocked:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code=loop_result.blocked_state.code or "VAL-UPSTREAM-LOOP",
            reason=f"Upstream thermal-oil loop is blocked: {loop_result.blocked_state.reason}",
            source="detailed_orc_case",
            suggested_action=loop_result.blocked_state.suggested_action,
        )

    oil_delivered = loop_result.solved_streams.get("oil_delivered_stream")
    if oil_delivered is None:
        return ResultEnvelope.blocked_result(
            result_id=str(uuid4()),
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code="VAL-UPSTREAM-LOOP",
            reason="Upstream thermal-oil loop did not provide `oil_delivered_stream`.",
            source="detailed_orc_case",
        )

    oil_hot_inlet = oil_delivered.outlet or oil_delivered.inlet
    oil_hot_stream = ProcessStream(
        stream_id="oil_to_detailed_orc",
        display_name="Oil To Detailed ORC",
        fluid=oil_delivered.fluid,
        mass_flow_kg_s=oil_delivered.mass_flow_kg_s,
        inlet=oil_hot_inlet,
    )

    q_exhaust_available = (
        boiler_result.values["q_exhaust_available_w"].value_si
        if "q_exhaust_available_w" in boiler_result.values
        else None
    )
    resolved_pump_oil_w = (
        pump_oil_power_w
        if pump_oil_power_w is not None
        else (
            loop_result.values["estimated_pump_power_w"].value_si
            if "estimated_pump_power_w" in loop_result.values
            else 0.0
        )
    )

    if wf_mass_flow_kg_s is not None:
        mode = OrcDetailedCycleMode.SOLVE_FROM_MASS_FLOW
        q_orc_heat_input_w = None
    else:
        mode = OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT
        if oil_return_temp_k is not None and oil_hot_inlet.temp_k is not None and oil_hot_inlet.temp_k > oil_return_temp_k:
            resolved_oil_provider = oil_provider
            if resolved_oil_provider is None:
                try:
                    resolved_oil_provider = ThermalOilDetailedProvider()
                except Exception:
                    resolved_oil_provider = ThermalOilPropertyProvider()
            q_orc_heat_input_w = oil_delivered.mass_flow_kg_s * resolved_oil_provider.heat_gain_j_kg(
                oil_delivered.fluid,
                oil_return_temp_k,
                oil_hot_inlet.temp_k,
            ).value
        elif "q_loop_delivered_w" in loop_result.values:
            q_orc_heat_input_w = loop_result.values["q_loop_delivered_w"].value_si
        else:
            q_orc_heat_input_w = None

    return OrcDetailedCycleRequest(
        equipment_id="orc_detailed_cycle",
        mode=mode,
        working_fluid=working_fluid,
        evaporator_pressure_pa=evaporator_pressure_pa,
        condenser_pressure_pa=condenser_pressure_pa,
        superheat_delta_t_k=superheat_delta_t_k,
        subcooling_delta_t_k=subcooling_delta_t_k,
        turbine_isentropic_efficiency=turbine_isentropic_efficiency,
        pump_isentropic_efficiency=pump_isentropic_efficiency,
        mech_gen_efficiency=mech_gen_efficiency,
        motor_efficiency=motor_efficiency,
        recuperator_effectiveness=recuperator_effectiveness,
        q_orc_heat_input_w=q_orc_heat_input_w,
        wf_mass_flow_kg_s=wf_mass_flow_kg_s,
        oil_hot_stream=oil_hot_stream,
        q_exhaust_available_w=q_exhaust_available,
        pump_oil_power_w=resolved_pump_oil_w,
        fan_acc_power_w=fan_acc_power_w,
        aux_power_w=aux_power_w,
        constraints=constraints or OrcDetailedCycleConstraints(),
    )


def solve_detailed_orc_from_upstream(
    boiler_result: ResultEnvelope,
    loop_result: ResultEnvelope,
    *,
    working_fluid: FluidSpec,
    evaporator_pressure_pa: float,
    condenser_pressure_pa: float,
    superheat_delta_t_k: float = 10.0,
    subcooling_delta_t_k: float = 2.0,
    turbine_isentropic_efficiency: float = 0.82,
    pump_isentropic_efficiency: float = 0.75,
    mech_gen_efficiency: float = 0.96,
    motor_efficiency: float = 0.92,
    recuperator_effectiveness: float = 0.0,
    wf_mass_flow_kg_s: float | None = None,
    oil_return_temp_k: float | None = None,
    fan_acc_power_w: float = 0.0,
    aux_power_w: float = 0.0,
    pump_oil_power_w: float | None = None,
    constraints: OrcDetailedCycleConstraints | None = None,
    wf_provider: WorkingFluidDetailedProvider | None = None,
    oil_provider: ThermalOilPropertyProvider | None = None,
) -> ResultEnvelope:
    """Chain Track B detailed ORC cycle onto solved upstream boiler and thermal-oil loop results."""
    req_or_blocked = build_detailed_orc_request_from_upstream(
        boiler_result,
        loop_result,
        working_fluid=working_fluid,
        evaporator_pressure_pa=evaporator_pressure_pa,
        condenser_pressure_pa=condenser_pressure_pa,
        superheat_delta_t_k=superheat_delta_t_k,
        subcooling_delta_t_k=subcooling_delta_t_k,
        turbine_isentropic_efficiency=turbine_isentropic_efficiency,
        pump_isentropic_efficiency=pump_isentropic_efficiency,
        mech_gen_efficiency=mech_gen_efficiency,
        motor_efficiency=motor_efficiency,
        recuperator_effectiveness=recuperator_effectiveness,
        wf_mass_flow_kg_s=wf_mass_flow_kg_s,
        oil_return_temp_k=oil_return_temp_k,
        fan_acc_power_w=fan_acc_power_w,
        aux_power_w=aux_power_w,
        pump_oil_power_w=pump_oil_power_w,
        constraints=constraints,
        oil_provider=oil_provider,
    )
    if isinstance(req_or_blocked, ResultEnvelope):
        return req_or_blocked
    return solve_orc_detailed_cycle(req_or_blocked, wf_provider=wf_provider, oil_provider=oil_provider)
