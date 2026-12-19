from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

from whrs_orc.domain.models import FluidKind, ProcessStream, PropertyBackend, StatePoint
from whrs_orc.domain.result_schema import (
    AssumptionRecord,
    CalcTraceEntry,
    MetricValue,
    ResultEnvelope,
    ResultStatus,
    WarningRecord,
    WarningSeverity,
)
from whrs_orc.equipment.contracts import (
    OrcDetailedCycleMode,
    OrcDetailedCycleRequest,
)
from whrs_orc.properties.catalog import backend_status
from whrs_orc.properties.thermal_oil_detailed import ThermalOilDetailedProvider
from whrs_orc.properties.thermal_oil_properties import ThermalOilPropertyProvider
from whrs_orc.properties.working_fluid_detailed import CoolPropState, WorkingFluidDetailedProvider
from whrs_orc.solvers.stage_solver import _solve_oil_cooling_outlet
from whrs_orc.solvers.validation_rules import (
    ValidationAction,
    validate_positive_mass_flow,
    validate_pressure,
    validate_state_temperature,
)


MODEL_NAME = "orc_detailed_cycle"
MODEL_VERSION = "0.1.0"

_MANUAL_PAYLOAD_KEYS = ("cp_const_j_kg_k", "cp_a", "cp_dippr_a")


def solve_orc_detailed_cycle(
    request: OrcDetailedCycleRequest,
    *,
    wf_provider: WorkingFluidDetailedProvider | None = None,
    oil_provider: ThermalOilPropertyProvider | None = None,
) -> ResultEnvelope:
    """Solve a phase-aware subcritical ORC thermodynamic cycle using CoolProp HEOS."""
    fluid = request.working_fluid
    if fluid.kind is not FluidKind.WORKING_FLUID:
        return _blocked("VAL-KIND-WF", "Detailed ORC cycle requires a working-fluid specification.", request)

    if fluid.property_model.backend_id not in {PropertyBackend.COOLPROP, PropertyBackend.AUTO} or any(
        key in fluid.property_model.payload for key in _MANUAL_PAYLOAD_KEYS
    ):
        return _blocked(
            "VAL-PROP-001",
            "Detailed phase-aware ORC cycle requires a CoolProp HEOS working fluid; manual constant-cp payloads cannot resolve saturation or turbine expansion.",
            request,
            source="property_backend",
            suggested_action="Select a catalog working fluid with COOLPROP or AUTO backend.",
        )

    if not backend_status().get("coolprop", False):
        return _blocked(
            "VAL-PROP-001",
            "Required property backend `coolprop` is not installed for detailed ORC modeling.",
            request,
            source="property_backend",
            suggested_action="Install CoolProp (`pip install CoolProp`) or use Track A duty-based screening.",
        )

    pre_issues = []
    pre_issues.extend(validate_pressure(request.evaporator_pressure_pa, source="evaporator_pressure"))
    pre_issues.extend(validate_pressure(request.condenser_pressure_pa, source="condenser_pressure"))
    blocking_pre = [issue for issue in pre_issues if issue.action is ValidationAction.BLOCK]
    if blocking_pre:
        first = blocking_pre[0]
        return _blocked(first.code, first.message, request, source=first.source)

    if request.evaporator_pressure_pa <= request.condenser_pressure_pa:
        return _blocked(
            "VAL-ORC-PRES",
            "Evaporator pressure must be strictly greater than condenser pressure.",
            request,
            suggested_action="Increase evaporator pressure or reduce condenser pressure.",
        )

    if request.superheat_delta_t_k < 0.0 or request.subcooling_delta_t_k < 0.0:
        return _blocked(
            "VAL-ORC-TEMP",
            "Superheat and subcooling temperature margins must be non-negative.",
            request,
        )

    if not (
        0.0 < request.turbine_isentropic_efficiency <= 1.0
        and 0.0 < request.pump_isentropic_efficiency <= 1.0
        and 0.0 < request.mech_gen_efficiency <= 1.0
        and 0.0 < request.motor_efficiency <= 1.0
        and 0.0 <= request.recuperator_effectiveness < 1.0
        and 0.0 <= request.constraints.min_turbine_exit_quality <= 1.0
    ):
        return _blocked(
            "VAL-ORC-EFF",
            "Cycle component efficiencies must be in (0, 1] and recuperator effectiveness in [0, 1).",
            request,
        )

    if request.mode is OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT:
        if request.q_orc_heat_input_w is None or request.q_orc_heat_input_w <= 0.0:
            return _blocked(
                "VAL-ORC-004",
                "Heat-input mode requires positive `q_orc_heat_input_w`.",
                request,
            )
    elif request.mode is OrcDetailedCycleMode.SOLVE_FROM_MASS_FLOW:
        if request.wf_mass_flow_kg_s is None or request.wf_mass_flow_kg_s <= 0.0:
            return _blocked(
                "VAL-FLOW-001",
                "Mass-flow mode requires positive `wf_mass_flow_kg_s`.",
                request,
            )
    else:
        return _blocked("VAL-MODE-001", f"Unsupported detailed ORC cycle mode `{request.mode}`.", request)

    if request.pump_oil_power_w < 0.0 or request.fan_acc_power_w < 0.0 or request.aux_power_w < 0.0:
        return _blocked(
            "VAL-ORC-PARASITIC",
            "Parasitic power loads must be non-negative.",
            request,
        )

    if request.oil_hot_stream is not None:
        if request.oil_hot_stream.fluid.kind is not FluidKind.THERMAL_OIL:
            return _blocked("VAL-KIND-OIL", "Coupled heater pinch verification requires a thermal-oil hot stream.", request)
        oil_issues = []
        oil_issues.extend(validate_positive_mass_flow(request.oil_hot_stream))
        oil_issues.extend(validate_state_temperature(request.oil_hot_stream.inlet.temp_k, source="oil_hot_inlet"))
        blocking_oil = [issue for issue in oil_issues if issue.action is ValidationAction.BLOCK]
        if blocking_oil:
            first = blocking_oil[0]
            return _blocked(first.code, first.message, request, source=first.source)

    wf_provider = wf_provider or WorkingFluidDetailedProvider()
    p_evap = request.evaporator_pressure_pa
    p_cond = request.condenser_pressure_pa

    try:
        sat_evap = wf_provider.saturation_properties(fluid, p_evap)
        sat_cond = wf_provider.saturation_properties(fluid, p_cond)
        fluid_classification, ds_dt = wf_provider.classify_fluid_slope(fluid, p_evap)
    except ImportError as exc:
        return _blocked("VAL-PROP-001", str(exc), request, source="property_backend")
    except ValueError as exc:
        return _blocked(
            "VAL-ORC-SUBCRIT",
            str(exc),
            request,
            source="working_fluid",
            suggested_action="Keep evaporator and condenser pressures strictly between triple-point and critical pressure.",
        )

    # State 1: Pump inlet / Condenser outlet
    if request.subcooling_delta_t_k == 0.0:
        state1 = CoolPropState(
            temp_k=sat_cond.t_sat_k,
            pressure_pa=p_cond,
            enthalpy_j_kg=sat_cond.h_liq_j_kg,
            entropy_j_kg_k=sat_cond.s_liq_j_kg_k,
            density_kg_m3=sat_cond.rho_liq_kg_m3,
            cp_j_kg_k=None,
            quality=0.0,
            phase="liquid",
        )
    else:
        t1 = sat_cond.t_sat_k - request.subcooling_delta_t_k
        try:
            state1 = wf_provider.state(fluid, t1, p_cond)
        except ValueError as exc:
            return _blocked("VAL-TEMP-001", f"Invalid condenser subcooled state: {exc}", request, source="condenser")

    # State 2: Pump outlet
    try:
        state2s = wf_provider.state_ps(fluid, p_evap, state1.entropy_j_kg_k)
        w_pump_is = state2s.enthalpy_j_kg - state1.enthalpy_j_kg
        if w_pump_is <= 0.0:
            return _blocked("VAL-ORC-PUMP", "Isentropic pump enthalpy rise is non-positive.", request, source="pump")
        w_pump_actual = w_pump_is / request.pump_isentropic_efficiency
        h2 = state1.enthalpy_j_kg + w_pump_actual
        state2 = wf_provider.state_ph(fluid, p_evap, h2)
    except ValueError as exc:
        return _blocked("VAL-ORC-PUMP", f"Pump state lookup failed: {exc}", request, source="pump")

    if state2.enthalpy_j_kg >= sat_evap.h_liq_j_kg:
        return _blocked(
            "VAL-ORC-PUMP",
            "Pump outlet enthalpy reaches or exceeds evaporator saturated liquid enthalpy.",
            request,
            source="pump",
            suggested_action="Increase evaporator pressure or pump efficiency.",
        )

    # State 3: Turbine inlet
    if request.superheat_delta_t_k == 0.0:
        state3 = CoolPropState(
            temp_k=sat_evap.t_sat_k,
            pressure_pa=p_evap,
            enthalpy_j_kg=sat_evap.h_vap_j_kg,
            entropy_j_kg_k=sat_evap.s_vap_j_kg_k,
            density_kg_m3=sat_evap.rho_vap_kg_m3,
            cp_j_kg_k=None,
            quality=1.0,
            phase="gas",
        )
    else:
        t3 = sat_evap.t_sat_k + request.superheat_delta_t_k
        try:
            state3 = wf_provider.state(fluid, t3, p_evap)
        except ValueError as exc:
            return _blocked("VAL-PROP-001", f"Turbine inlet state lookup failed: {exc}", request, source="turbine_inlet")

    # State 4: Turbine outlet
    try:
        state4s = wf_provider.state_ps(fluid, p_cond, state3.entropy_j_kg_k)
        w_turb_is = state3.enthalpy_j_kg - state4s.enthalpy_j_kg
        if w_turb_is <= 0.0:
            return _blocked("VAL-ORC-EXP", "Isentropic turbine enthalpy drop is non-positive.", request, source="turbine")
        w_turb_actual = request.turbine_isentropic_efficiency * w_turb_is
        h4 = state3.enthalpy_j_kg - w_turb_actual
        state4 = wf_provider.state_ph(fluid, p_cond, h4)
    except ValueError as exc:
        return _blocked("VAL-ORC-EXP", f"Turbine outlet state lookup failed: {exc}", request, source="turbine")

    warnings: list[WarningRecord] = []
    if state4.quality is not None:
        if state4.quality < request.constraints.min_turbine_exit_quality:
            return _blocked(
                "VAL-ORC-WET",
                (
                    f"Turbine outlet quality x={state4.quality:.4f} falls below the minimum allowed "
                    f"{request.constraints.min_turbine_exit_quality:.4f} for {fluid_classification} fluid `{fluid.display_name}`."
                ),
                request,
                source="turbine",
                suggested_action="Increase turbine inlet superheat, switch to a dry/isentropic fluid, or lower evaporator pressure.",
            )
        if state4.quality < 1.0:
            warnings.append(
                WarningRecord(
                    code="VAL-ORC-WET-WARN",
                    message=(
                        f"Turbine exhaust enters two-phase region (x={state4.quality:.4f}) while staying above the "
                        f"minimum limit ({request.constraints.min_turbine_exit_quality:.4f})."
                    ),
                    severity=WarningSeverity.HARD_WARNING,
                    source="turbine",
                )
            )

    # Optional Recuperator (IHX)
    q_recup_spec = 0.0
    state2r = state2
    state4r = state4
    recuperated = False
    recup_pinch_k: float | None = None

    if request.recuperator_effectiveness > 0.0:
        if state4.temp_k <= state2.temp_k + request.constraints.min_recuperator_pinch_k or state4.temp_k <= sat_cond.t_sat_k + 0.1:
            warnings.append(
                WarningRecord(
                    code="VAL-ORC-RECUP-INACTIVE",
                    message=(
                        "Recuperator bypassed because turbine exhaust is not sufficiently superheated above "
                        "pump outlet and condenser saturation temperatures."
                    ),
                    severity=WarningSeverity.SOFT_WARNING,
                    source="recuperator",
                )
            )
        else:
            try:
                if state2.temp_k <= sat_cond.t_sat_k:
                    h_hot_limit = sat_cond.h_vap_j_kg
                else:
                    h_hot_limit = wf_provider.state(fluid, state2.temp_k, p_cond).enthalpy_j_kg

                if state4.temp_k >= sat_evap.t_sat_k:
                    h_cold_limit = sat_evap.h_liq_j_kg
                else:
                    h_cold_limit = wf_provider.state(fluid, state4.temp_k, p_evap).enthalpy_j_kg

                q_recup_max = max(0.0, min(state4.enthalpy_j_kg - h_hot_limit, h_cold_limit - state2.enthalpy_j_kg))
                q_recup_spec = request.recuperator_effectiveness * q_recup_max
                state2r = wf_provider.state_ph(fluid, p_evap, state2.enthalpy_j_kg + q_recup_spec)
                state4r = wf_provider.state_ph(fluid, p_cond, state4.enthalpy_j_kg - q_recup_spec)
            except ValueError as exc:
                return _blocked("VAL-PROP-001", f"Recuperator state lookup failed: {exc}", request, source="recuperator")

            recup_pinch_k = min(state4.temp_k - state2r.temp_k, state4r.temp_k - state2.temp_k)
            if recup_pinch_k < request.constraints.min_recuperator_pinch_k:
                return _blocked(
                    "VAL-HX-003",
                    (
                        f"Recuperator pinch {recup_pinch_k:.2f} K falls below minimum required "
                        f"{request.constraints.min_recuperator_pinch_k:.2f} K."
                    ),
                    request,
                    source="recuperator",
                    suggested_action="Lower recuperator effectiveness or increase turbine inlet superheat.",
                )
            recuperated = True

    # Three-zone heater heat duties per kg
    dh_preheater = max(0.0, sat_evap.h_liq_j_kg - state2r.enthalpy_j_kg)
    dh_evaporator = sat_evap.h_fg_j_kg
    dh_superheater = max(0.0, state3.enthalpy_j_kg - sat_evap.h_vap_j_kg)
    dh_heater_total = state3.enthalpy_j_kg - state2r.enthalpy_j_kg
    if dh_heater_total <= 0.0:
        return _blocked("VAL-ORC-004", "Total heater specific enthalpy rise must be positive.", request)

    if request.mode is OrcDetailedCycleMode.SOLVE_FLOW_FROM_HEAT_INPUT:
        assert request.q_orc_heat_input_w is not None
        q_orc_absorbed_w = request.q_orc_heat_input_w
        m_dot_wf = q_orc_absorbed_w / dh_heater_total
    else:
        assert request.wf_mass_flow_kg_s is not None
        m_dot_wf = request.wf_mass_flow_kg_s
        q_orc_absorbed_w = m_dot_wf * dh_heater_total

    q_preheater_w = m_dot_wf * dh_preheater
    q_evaporator_w = m_dot_wf * dh_evaporator
    q_superheater_w = m_dot_wf * dh_superheater
    q_recuperator_w = m_dot_wf * q_recup_spec
    q_condenser_w = m_dot_wf * (state4r.enthalpy_j_kg - state1.enthalpy_j_kg)

    # Optional coupled thermal-oil pinch verification across the 3 heater zones
    oil_pinch_profile: dict[str, float] | None = None
    resolved_oil_stream: ProcessStream | None = None
    if request.oil_hot_stream is not None:
        if oil_provider is None:
            try:
                oil_provider = ThermalOilDetailedProvider()
            except Exception:
                oil_provider = ThermalOilPropertyProvider()
        oil_stream = request.oil_hot_stream
        t_oil_in = oil_stream.inlet.temp_k
        assert t_oil_in is not None

        t_oil_sup_out, q_sup_oil_kg = _solve_oil_cooling_outlet(
            oil_provider, oil_stream.fluid, t_oil_in, q_superheater_w / oil_stream.mass_flow_kg_s
        )
        t_oil_evap_out, q_evap_oil_kg = _solve_oil_cooling_outlet(
            oil_provider, oil_stream.fluid, t_oil_sup_out, q_evaporator_w / oil_stream.mass_flow_kg_s
        )
        t_oil_out, q_pre_oil_kg = _solve_oil_cooling_outlet(
            oil_provider, oil_stream.fluid, t_oil_evap_out, q_preheater_w / oil_stream.mass_flow_kg_s
        )
        achieved_oil_heat_w = (q_sup_oil_kg + q_evap_oil_kg + q_pre_oil_kg) * oil_stream.mass_flow_kg_s
        if achieved_oil_heat_w + 10.0 < q_orc_absorbed_w:
            return _blocked(
                "VAL-HX-003",
                "Thermal-oil stream cannot supply the required ORC heater duty within temperature bounds.",
                request,
                source="orc_heater_pinch",
                suggested_action="Increase thermal-oil mass flow, raise oil supply temperature, or reduce ORC heat input.",
            )

        pinch_superheater_k = t_oil_in - state3.temp_k
        pinch_evaporator_k = t_oil_evap_out - sat_evap.t_sat_k
        pinch_preheater_cold_k = t_oil_out - state2r.temp_k
        min_heater_pinch_k = min(pinch_superheater_k, pinch_evaporator_k, pinch_preheater_cold_k)
        min_required_pinch = request.constraints.min_heater_pinch_k or 0.0
        if min_heater_pinch_k <= 0.0 or min_heater_pinch_k < min_required_pinch:
            return _blocked(
                "VAL-HX-003",
                (
                    f"ORC heater train minimum pinch ({min_heater_pinch_k:.2f} K, evaporator bubble-point pinch "
                    f"{pinch_evaporator_k:.2f} K) violates required approach ({min_required_pinch:.2f} K)."
                ),
                request,
                source="orc_heater_pinch",
                suggested_action="Lower evaporator pressure, raise thermal-oil supply temperature, or reduce ORC duty/flow.",
            )

        oil_pinch_profile = {
            "t_oil_in_k": t_oil_in,
            "t_oil_superheater_out_k": t_oil_sup_out,
            "t_oil_evaporator_out_k": t_oil_evap_out,
            "t_oil_out_k": t_oil_out,
            "pinch_superheater_k": pinch_superheater_k,
            "pinch_evaporator_k": pinch_evaporator_k,
            "pinch_preheater_cold_k": pinch_preheater_cold_k,
            "min_heater_pinch_k": min_heater_pinch_k,
        }
        resolved_oil_stream = replace(
            oil_stream,
            outlet=StatePoint(
                tag=f"{oil_stream.inlet.tag}_out",
                temp_k=t_oil_out,
                pressure_pa=oil_stream.inlet.pressure_pa,
            ),
        )

    # Power, efficiencies, and first-law balance
    w_turbine_shaft_w = m_dot_wf * w_turb_actual
    w_pump_fluid_w = m_dot_wf * w_pump_actual
    p_pump_orc_electric_w = w_pump_fluid_w / request.motor_efficiency
    p_gross_electric_w = request.mech_gen_efficiency * w_turbine_shaft_w
    total_parasitic_electric_w = p_pump_orc_electric_w + request.pump_oil_power_w + request.fan_acc_power_w + request.aux_power_w
    p_net_electric_w = p_gross_electric_w - total_parasitic_electric_w
    back_work_ratio = w_pump_fluid_w / w_turbine_shaft_w
    eta_orc_thermal = (w_turbine_shaft_w - w_pump_fluid_w) / q_orc_absorbed_w
    eta_orc_gross = p_gross_electric_w / q_orc_absorbed_w
    eta_orc_net = p_net_electric_w / q_orc_absorbed_w
    eta_carnot_ref = 1.0 - (sat_cond.t_sat_k / state3.temp_k)
    cycle_energy_residual_w = (q_orc_absorbed_w + w_pump_fluid_w) - (w_turbine_shaft_w + q_condenser_w)

    near_crit, _, crit_msg = wf_provider.check_critical_proximity(fluid, state3.temp_k, p_evap)
    if near_crit and crit_msg:
        warnings.append(
            WarningRecord(
                code="VAL-ORC-CRIT",
                message=crit_msg,
                severity=WarningSeverity.HARD_WARNING,
                source="working_fluid",
            )
        )

    if p_net_electric_w < 0.0:
        warnings.append(
            WarningRecord(
                code="VAL-ORC-NET",
                message="Net electric power is negative; parasitic loads exceed gross generation at this operating point.",
                severity=WarningSeverity.HARD_WARNING,
                source="orc_detailed_cycle",
            )
        )

    status = ResultStatus.WARNING if any(w.severity is WarningSeverity.HARD_WARNING for w in warnings) else ResultStatus.SUCCESS

    state_points_table = [
        _state_row("1_pump_inlet", state1),
        _state_row("2_pump_outlet", state2),
    ]
    if recuperated:
        state_points_table.append(_state_row("2r_recup_cold_out", state2r))
    state_points_table.extend(
        [
            {
                "state": "2f_evap_liq_sat",
                "temp_k": sat_evap.t_sat_k,
                "pressure_pa": p_evap,
                "enthalpy_j_kg": sat_evap.h_liq_j_kg,
                "entropy_j_kg_k": sat_evap.s_liq_j_kg_k,
                "density_kg_m3": sat_evap.rho_liq_kg_m3,
                "quality": 0.0,
                "phase": "twophase",
            },
            {
                "state": "2g_evap_vap_sat",
                "temp_k": sat_evap.t_sat_k,
                "pressure_pa": p_evap,
                "enthalpy_j_kg": sat_evap.h_vap_j_kg,
                "entropy_j_kg_k": sat_evap.s_vap_j_kg_k,
                "density_kg_m3": sat_evap.rho_vap_kg_m3,
                "quality": 1.0,
                "phase": "twophase",
            },
            _state_row("3_turbine_inlet", state3),
            _state_row("4_turbine_outlet", state4),
        ]
    )
    if recuperated:
        state_points_table.append(_state_row("4r_recup_hot_out", state4r))

    assumptions = [
        AssumptionRecord(
            code="ASM-ORC-DET-001",
            message=(
                "Steady-state subcritical ORC cycle with isobaric heat exchange (zero pressure drop in heater, "
                "recuperator, and condenser) solved via CoolProp Helmholtz EOS."
            ),
            source="orc_detailed_cycle",
        )
    ]
    if recuperated:
        assumptions.append(
            AssumptionRecord(
                code="ASM-ORC-RECUP",
                message=f"Internal recuperator modeled with effectiveness {request.recuperator_effectiveness:.3f} constrained to non-condensing/non-boiling bounds.",
                source="orc_detailed_cycle",
            )
        )

    result = ResultEnvelope(
        result_id=str(uuid4()),
        model_name=MODEL_NAME,
        model_version=MODEL_VERSION,
        status=status,
        warnings=warnings,
        assumptions=assumptions,
        metadata={
            "calculation_mode": request.mode,
            "fluid_classification": fluid_classification,
            "saturated_vapor_ds_dt_j_kg_k2": ds_dt,
            "wf_property_source": "coolprop_heos",
            "recuperated": recuperated,
            "recup_pinch_k": recup_pinch_k,
            "heater_zones": {
                "q_preheater_w": q_preheater_w,
                "q_evaporator_w": q_evaporator_w,
                "q_superheater_w": q_superheater_w,
            },
            "oil_pinch_profile": oil_pinch_profile,
        },
        tables={"state_points": state_points_table},
    )

    result.add_metric(MetricValue("wf_mass_flow_kg_s", "Working-Fluid Mass Flow", m_dot_wf, "kg/s", source="coolprop_heos"))
    result.add_metric(MetricValue("q_orc_absorbed_w", "ORC Absorbed Heat", q_orc_absorbed_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("q_preheater_w", "Preheater Heat Duty", q_preheater_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("q_evaporator_w", "Evaporator Heat Duty", q_evaporator_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("q_superheater_w", "Superheater Heat Duty", q_superheater_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("q_recuperator_w", "Recuperator Heat Duty", q_recuperator_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("q_condenser_w", "Condenser Heat Rejection", q_condenser_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("t_sat_evap_k", "Evaporator Saturation Temperature", sat_evap.t_sat_k, "K", source="coolprop_heos"))
    result.add_metric(MetricValue("t_sat_cond_k", "Condenser Saturation Temperature", sat_cond.t_sat_k, "K", source="coolprop_heos"))
    result.add_metric(MetricValue("h_fg_evap_j_kg", "Evaporator Latent Heat", sat_evap.h_fg_j_kg, "J/kg", source="coolprop_heos"))
    result.add_metric(MetricValue("w_turbine_shaft_w", "Turbine Shaft Power", w_turbine_shaft_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("w_pump_fluid_w", "Pump Fluid Power", w_pump_fluid_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("p_pump_orc_electric_w", "ORC Pump Electrical Power", p_pump_orc_electric_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("gross_electric_power_w", "Gross Electric Power", p_gross_electric_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("net_electric_power_w", "Net Electric Power", p_net_electric_w, "W", source="coolprop_heos"))
    result.add_metric(MetricValue("total_parasitic_electric_power_w", "Total Parasitic Electric Power", total_parasitic_electric_w, "W"))
    result.add_metric(MetricValue("back_work_ratio", "Back-Work Ratio", back_work_ratio, "1", source="coolprop_heos"))
    result.add_metric(MetricValue("eta_orc_thermal", "ORC Cycle Thermal Efficiency", eta_orc_thermal, "1", source="coolprop_heos"))
    result.add_metric(MetricValue("eta_orc_gross", "ORC Gross Electric Efficiency", eta_orc_gross, "1", source="coolprop_heos"))
    result.add_metric(MetricValue("eta_orc_net", "ORC Net Electric Efficiency", eta_orc_net, "1", source="coolprop_heos"))
    result.add_metric(MetricValue("eta_carnot_ref", "Carnot Reference Efficiency", eta_carnot_ref, "1", source="coolprop_heos"))
    result.add_metric(MetricValue("cycle_energy_residual_w", "Cycle First-Law Residual", cycle_energy_residual_w, "W", source="coolprop_heos"))
    if state4.quality is not None:
        result.add_metric(MetricValue("turbine_exit_quality", "Turbine Exit Vapor Quality", state4.quality, "1", source="coolprop_heos"))
    if oil_pinch_profile is not None:
        result.add_metric(
            MetricValue("min_heater_pinch_k", "Minimum Heater Train Pinch", oil_pinch_profile["min_heater_pinch_k"], "K")
        )
        result.add_metric(
            MetricValue("pinch_evaporator_k", "Evaporator Bubble-Point Pinch", oil_pinch_profile["pinch_evaporator_k"], "K")
        )
    if request.q_exhaust_available_w is not None and request.q_exhaust_available_w > 0.0:
        result.add_metric(
            MetricValue("eta_system_gross", "Gross System Efficiency", p_gross_electric_w / request.q_exhaust_available_w, "1")
        )
        result.add_metric(
            MetricValue("eta_system_net", "Net System Efficiency", p_net_electric_w / request.q_exhaust_available_w, "1")
        )

    # Solved process streams
    pt1 = _to_state_point("wf_1_pump_in", state1)
    pt2 = _to_state_point("wf_2_pump_out", state2)
    pt2r = _to_state_point("wf_2r_heater_in", state2r)
    pt3 = _to_state_point("wf_3_turb_in", state3)
    pt4 = _to_state_point("wf_4_turb_out", state4)
    pt4r = _to_state_point("wf_4r_cond_in", state4r)

    result.solved_streams["wf_pump_stream"] = ProcessStream("wf_pump", "ORC Feed Pump", fluid, m_dot_wf, pt1, pt2)
    result.solved_streams["wf_heater_stream"] = ProcessStream("wf_heater", "ORC Heater Train", fluid, m_dot_wf, pt2r, pt3)
    result.solved_streams["wf_turbine_stream"] = ProcessStream("wf_turbine", "ORC Turbine", fluid, m_dot_wf, pt3, pt4)
    result.solved_streams["wf_condenser_stream"] = ProcessStream("wf_condenser", "ORC Condenser", fluid, m_dot_wf, pt4r, pt1)
    if resolved_oil_stream is not None:
        result.solved_streams["resolved_oil_stream"] = resolved_oil_stream

    result.calc_trace.append(
        CalcTraceEntry(
            step="orc_detailed_cycle",
            message="Solved phase-aware subcritical ORC cycle with CoolProp HEOS state points.",
            backend_used="coolprop_heos",
            value_snapshot={
                "fluid_classification": fluid_classification,
                "m_dot_wf_kg_s": m_dot_wf,
                "q_orc_absorbed_w": q_orc_absorbed_w,
                "w_turbine_shaft_w": w_turbine_shaft_w,
                "w_pump_fluid_w": w_pump_fluid_w,
                "gross_electric_power_w": p_gross_electric_w,
                "net_electric_power_w": p_net_electric_w,
                "eta_orc_thermal": eta_orc_thermal,
                "cycle_energy_residual_w": cycle_energy_residual_w,
            },
        )
    )
    return result


def _state_row(label: str, state: CoolPropState) -> dict[str, object]:
    return {
        "state": label,
        "temp_k": state.temp_k,
        "pressure_pa": state.pressure_pa,
        "enthalpy_j_kg": state.enthalpy_j_kg,
        "entropy_j_kg_k": state.entropy_j_kg_k,
        "density_kg_m3": state.density_kg_m3,
        "quality": state.quality,
        "phase": state.phase,
    }


def _to_state_point(tag: str, state: CoolPropState) -> StatePoint:
    return StatePoint(
        tag=tag,
        temp_k=state.temp_k,
        pressure_pa=state.pressure_pa,
        enthalpy_j_kg=state.enthalpy_j_kg,
        entropy_j_kg_k=state.entropy_j_kg_k,
        quality_mass=state.quality,
        density_kg_m3=state.density_kg_m3,
        cp_j_kg_k=state.cp_j_kg_k,
        phase_hint=state.phase,
    )


def _blocked(
    code: str,
    reason: str,
    request: OrcDetailedCycleRequest,
    *,
    source: str = "orc_detailed_cycle",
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
