from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from whrs_orc.domain.models import FluidKind, FluidSpec, PropertyBackend, PropertyModelSpec
from whrs_orc.domain.result_schema import ResultEnvelope
from whrs_orc.equipment.contracts import OrcDetailedCycleConstraints
from whrs_orc.equipment.orc_detailed_cycle import MODEL_NAME, MODEL_VERSION
from whrs_orc.properties.catalog import WORKING_FLUIDS
from whrs_orc.solvers.detailed_orc_case import (
    build_detailed_orc_request_from_upstream,
    solve_detailed_orc_from_upstream,
)
from whrs_orc.solvers.orc_off_design import run_orc_off_design_matrix
from whrs_orc.solvers.screening_case import ScreeningCaseInputs, ScreeningCaseResult, c_to_k, k_to_c


@dataclass(frozen=True, slots=True)
class DetailedOrcFluidOption:
    fluid_id: str
    display_name: str
    coolprop_name: str
    default_p_evap_bar: float
    default_p_cond_bar: float
    default_superheat_k: float = 15.0
    default_subcooling_k: float = 2.0


_DEFAULT_PRESSURES_BAR: dict[str, tuple[float, float]] = {
    "cyclopentane": (14.0, 1.5),
    "r245fa": (18.0, 3.0),
    "r1233zde": (18.0, 2.5),
    "r123": (16.0, 2.0),
    "isopentane": (15.0, 1.8),
    "n-pentane": (14.0, 1.5),
    "isobutane": (22.0, 6.0),
    "butane": (22.0, 4.5),
    "toluene": (8.0, 0.35),
    "mm": (6.0, 0.30),
}


def detailed_orc_fluid_options() -> tuple[DetailedOrcFluidOption, ...]:
    ordered = sorted(WORKING_FLUIDS, key=lambda rec: int(rec.get("priority", 99)))
    options: list[DetailedOrcFluidOption] = []
    for rec in ordered:
        fid = str(rec["id"])
        p_evap, p_cond = _DEFAULT_PRESSURES_BAR.get(fid, (12.0, 1.5))
        options.append(
            DetailedOrcFluidOption(
                fluid_id=fid,
                display_name=str(rec["display_name"]),
                coolprop_name=str(rec["coolprop_name"]),
                default_p_evap_bar=p_evap,
                default_p_cond_bar=p_cond,
            )
        )
    return tuple(options)


def get_detailed_orc_fluid_option(fluid_id_or_name: str) -> DetailedOrcFluidOption:
    needle = fluid_id_or_name.strip().lower()
    for option in detailed_orc_fluid_options():
        if option.fluid_id.lower() == needle or option.display_name.lower() == needle:
            return option
    raise KeyError(f"Unknown detailed ORC working fluid `{fluid_id_or_name}`.")


@dataclass(slots=True)
class DetailedOrcFormInputs:
    fluid_id: str = "cyclopentane"
    evaporator_pressure_bar: float = 14.0
    condenser_pressure_bar: float = 1.5
    superheat_delta_t_k: float = 15.0
    subcooling_delta_t_k: float = 2.0
    turbine_isentropic_efficiency: float = 0.82
    pump_isentropic_efficiency: float = 0.75
    mech_gen_efficiency: float = 0.96
    motor_efficiency: float = 0.92
    recuperator_effectiveness: float = 0.50
    min_heater_pinch_k: float = 5.0
    min_turbine_exit_quality: float = 0.95
    fan_acc_power_kw: float = 0.0
    aux_power_kw: float = 0.0


def build_detailed_orc_fluid_spec(fluid_id_or_name: str) -> FluidSpec:
    option = get_detailed_orc_fluid_option(fluid_id_or_name)
    return FluidSpec(
        fluid_id=option.fluid_id,
        display_name=option.display_name,
        kind=FluidKind.WORKING_FLUID,
        property_model=PropertyModelSpec(backend_id=PropertyBackend.COOLPROP),
        metadata={"coolprop_name": option.coolprop_name},
    )


def run_detailed_orc_from_screening_result(
    screening_inputs: ScreeningCaseInputs,
    screening_result: ScreeningCaseResult,
    form: DetailedOrcFormInputs,
) -> tuple[FluidSpec, ResultEnvelope]:
    fluid_spec = build_detailed_orc_fluid_spec(form.fluid_id)

    if screening_result.boiler_result.blocked_state.blocked:
        return fluid_spec, ResultEnvelope.blocked_result(
            result_id="blocked-upstream-boiler",
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code=screening_result.boiler_result.blocked_state.code or "VAL-UPSTREAM-BOILER",
            reason=f"Upstream boiler is blocked: {screening_result.boiler_result.blocked_state.reason}",
            source="detailed_orc_presenter",
            suggested_action=screening_result.boiler_result.blocked_state.suggested_action,
        )

    if screening_result.loop_result is None or screening_result.loop_result.blocked_state.blocked:
        reason = (
            screening_result.loop_result.blocked_state.reason
            if screening_result.loop_result is not None
            else "Upstream thermal-oil loop result is missing."
        )
        code = (
            screening_result.loop_result.blocked_state.code
            if screening_result.loop_result is not None and screening_result.loop_result.blocked_state.code
            else "VAL-UPSTREAM-LOOP"
        )
        return fluid_spec, ResultEnvelope.blocked_result(
            result_id="blocked-upstream-loop",
            model_name=MODEL_NAME,
            model_version=MODEL_VERSION,
            code=code,
            reason=reason,
            source="detailed_orc_presenter",
        )

    fan_w = form.fan_acc_power_kw * 1000.0 if form.fan_acc_power_kw > 0.0 else screening_inputs.fan_acc_power_w
    aux_w = form.aux_power_kw * 1000.0 if form.aux_power_kw > 0.0 else screening_inputs.aux_power_w

    result = solve_detailed_orc_from_upstream(
        screening_result.boiler_result,
        screening_result.loop_result,
        working_fluid=fluid_spec,
        evaporator_pressure_pa=form.evaporator_pressure_bar * 100_000.0,
        condenser_pressure_pa=form.condenser_pressure_bar * 100_000.0,
        superheat_delta_t_k=form.superheat_delta_t_k,
        subcooling_delta_t_k=form.subcooling_delta_t_k,
        turbine_isentropic_efficiency=form.turbine_isentropic_efficiency,
        pump_isentropic_efficiency=form.pump_isentropic_efficiency,
        mech_gen_efficiency=form.mech_gen_efficiency,
        motor_efficiency=form.motor_efficiency,
        recuperator_effectiveness=form.recuperator_effectiveness,
        oil_return_temp_k=c_to_k(screening_inputs.oil_inlet_temp_c),
        fan_acc_power_w=fan_w,
        aux_power_w=aux_w,
        constraints=OrcDetailedCycleConstraints(
            min_turbine_exit_quality=form.min_turbine_exit_quality,
            min_heater_pinch_k=form.min_heater_pinch_k,
        ),
    )
    return fluid_spec, result


def run_off_design_matrix_from_screening(
    screening_inputs: ScreeningCaseInputs,
    screening_result: ScreeningCaseResult,
    form: DetailedOrcFormInputs,
    design_result: ResultEnvelope,
    *,
    load_fractions: tuple[float, ...] = (0.50, 0.75, 1.00, 1.10),
    ambient_temps_c: tuple[float, ...] = (10.0, 25.0, 40.0),
) -> list[dict[str, Any]]:
    """Run an off-design & ACC matrix sweep around a solved Track B design point."""
    if screening_result.boiler_result.blocked_state.blocked or screening_result.loop_result is None or design_result.blocked_state.blocked:
        return []

    fluid_spec = build_detailed_orc_fluid_spec(form.fluid_id)
    fan_w = form.fan_acc_power_kw * 1000.0 if form.fan_acc_power_kw > 0.0 else screening_inputs.fan_acc_power_w
    aux_w = form.aux_power_kw * 1000.0 if form.aux_power_kw > 0.0 else screening_inputs.aux_power_w

    req_or_blocked = build_detailed_orc_request_from_upstream(
        screening_result.boiler_result,
        screening_result.loop_result,
        working_fluid=fluid_spec,
        evaporator_pressure_pa=form.evaporator_pressure_bar * 100_000.0,
        condenser_pressure_pa=form.condenser_pressure_bar * 100_000.0,
        superheat_delta_t_k=form.superheat_delta_t_k,
        subcooling_delta_t_k=form.subcooling_delta_t_k,
        turbine_isentropic_efficiency=form.turbine_isentropic_efficiency,
        pump_isentropic_efficiency=form.pump_isentropic_efficiency,
        mech_gen_efficiency=form.mech_gen_efficiency,
        motor_efficiency=form.motor_efficiency,
        recuperator_effectiveness=form.recuperator_effectiveness,
        oil_return_temp_k=c_to_k(screening_inputs.oil_inlet_temp_c),
        fan_acc_power_w=fan_w,
        aux_power_w=aux_w,
        constraints=OrcDetailedCycleConstraints(
            min_turbine_exit_quality=form.min_turbine_exit_quality,
            min_heater_pinch_k=form.min_heater_pinch_k,
        ),
    )
    if isinstance(req_or_blocked, ResultEnvelope):
        return []

    return run_orc_off_design_matrix(
        req_or_blocked,
        design_result,
        load_fractions=load_fractions,
        ambient_temps_k=tuple(c_to_k(tc) for tc in ambient_temps_c),
    )


def format_off_design_matrix_markdown(
    rows: list[dict[str, Any]],
    *,
    case_name: str,
    fluid_name: str,
) -> str:
    """Format coupled off-design & ACC sizing sweep rows as an engineering Markdown table."""
    lines = [
        f"# ORC Off-Design & ACC Matrix — {case_name or 'Untitled'} ({fluid_name})",
        "",
        "| Load [%] | T_amb [C] | P_evap [bar] | P_cond [bar] | T_cond [C] | ACC Fan [kW] | ACC Area [m2] | Gross [kW] | Net [kW] | Net Eff [%] | Status |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---|",
    ]
    for row in rows:
        load_pct = float(row.get("load_fraction", 0.0)) * 100.0
        t_amb_c = k_to_c(float(row.get("ambient_temp_k", 298.15)))
        if row.get("blocked"):
            code = row.get("blocked_code") or "BLOCKED"
            lines.append(
                f"| {load_pct:.0f} | {t_amb_c:.1f} | — | — | — | — | — | — | — | — | BLOCKED ({code}) |"
            )
            continue
        p_evap_bar = float(row["p_evap_od_pa"]) / 100_000.0
        p_cond_bar = float(row["p_cond_od_pa"]) / 100_000.0
        t_cond_c = k_to_c(float(row["t_sat_cond_od_k"]))
        fan_kw = float(row["acc_fan_electric_power_w"]) / 1000.0
        area_m2 = float(row["acc_area_total_m2"])
        gross_kw = float(row["gross_electric_power_w"]) / 1000.0
        net_kw = float(row["net_electric_power_w"]) / 1000.0
        eta_pct = float(row["eta_orc_net"]) * 100.0
        status = str(row.get("status", "success"))
        lines.append(
            f"| {load_pct:.0f} | {t_amb_c:.1f} | {p_evap_bar:.2f} | {p_cond_bar:.2f} | {t_cond_c:.1f} "
            f"| {fan_kw:.1f} | {area_m2:,.0f} | {gross_kw:,.1f} | {net_kw:,.1f} | {eta_pct:.2f} | {status} |"
        )
    return "\n".join(lines) + "\n"
