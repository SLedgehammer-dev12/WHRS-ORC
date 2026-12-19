from __future__ import annotations

import math
from typing import Any

from whrs_orc import __version__
from whrs_orc.domain.result_schema import ResultEnvelope, ResultStatus
from whrs_orc.solvers.screening_case import ScreeningCaseInputs, ScreeningCaseResult, k_to_c
from whrs_orc.ui.process_diagram import status_color
from whrs_orc.ui.stream_palette import color_for_temperature
from whrs_orc.ui.viewer3d.layout_engine import generate_plant_layout
from whrs_orc.ui.viewer3d.scene_contract import PlantSceneSpec, TelemetryItem3D


def _fmt_kw(envelope: ResultEnvelope | None, key: str) -> str:
    if envelope is None or key not in envelope.values:
        return "—"
    return f"{envelope.values[key].value_si / 1000.0:,.1f}"


def _fmt_pct(envelope: ResultEnvelope | None, key: str) -> str:
    if envelope is None or key not in envelope.values:
        return "—"
    return f"{envelope.values[key].value_si * 100.0:,.2f}"


def _fmt_k(envelope: ResultEnvelope | None, key: str) -> str:
    if envelope is None or key not in envelope.values:
        return "—"
    return f"{envelope.values[key].value_si:,.2f}"


def _fmt_temp_c(temp_k: float | None) -> str:
    if temp_k is None:
        return "—"
    return f"{k_to_c(temp_k):,.1f}"


def _extract_qt_profile(boiler: ResultEnvelope) -> tuple[dict[str, float], ...]:
    raw = boiler.metadata.get("qt_profile")
    if not isinstance(raw, list):
        return ()
    cleaned: list[dict[str, float]] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        q_w = row.get("q_w")
        t_gas_k = row.get("t_gas_k")
        t_oil_k = row.get("t_oil_k")
        delta_t_k = row.get("delta_t_k")
        vals = (q_w, t_gas_k, t_oil_k, delta_t_k)
        if all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in vals):
            cleaned.append(
                {
                    "q_w": float(q_w),
                    "t_gas_k": float(t_gas_k),
                    "t_oil_k": float(t_oil_k),
                    "delta_t_k": float(delta_t_k),
                }
            )
    return tuple(cleaned)


def _extract_state_points(detailed_orc_result: ResultEnvelope | None) -> tuple[dict[str, Any], ...]:
    if detailed_orc_result is None or detailed_orc_result.blocked_state.blocked:
        return ()
    raw = detailed_orc_result.tables.get("state_points")
    if not isinstance(raw, list):
        return ()
    cleaned: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        temp_k = row.get("temp_k")
        pressure_pa = row.get("pressure_pa")
        enthalpy_j_kg = row.get("enthalpy_j_kg")
        entropy_j_kg_k = row.get("entropy_j_kg_k")
        density_kg_m3 = row.get("density_kg_m3")
        quality = row.get("quality")
        numeric = (temp_k, pressure_pa, enthalpy_j_kg, entropy_j_kg_k, density_kg_m3)
        if not all(isinstance(v, (int, float)) and math.isfinite(float(v)) for v in numeric):
            continue
        clean_quality: float | None = None
        if isinstance(quality, (int, float)) and math.isfinite(float(quality)):
            clean_quality = float(quality)
        cleaned.append(
            {
                "state": str(row.get("state", "")),
                "temp_k": float(temp_k),
                "pressure_pa": float(pressure_pa),
                "enthalpy_j_kg": float(enthalpy_j_kg),
                "entropy_j_kg_k": float(entropy_j_kg_k),
                "density_kg_m3": float(density_kg_m3),
                "quality": clean_quality,
                "phase": str(row.get("phase", "")),
            }
        )
    return tuple(cleaned)


def _fmt_bar(pressure_pa: float | None) -> str:
    if pressure_pa is None:
        return "—"
    return f"{pressure_pa / 100_000.0:,.2f}"


def _fmt_flow(flow_kg_s: float | None) -> str:
    if flow_kg_s is None:
        return "—"
    return f"{flow_kg_s:,.2f}"


def _env_status(envelope: ResultEnvelope | None) -> tuple[str, str]:
    if envelope is None:
        return "idle", status_color("idle")
    if envelope.blocked_state.blocked:
        return "blocked", status_color("blocked")
    st = envelope.status.value
    return st, status_color(st)


def _env_warnings(envelope: ResultEnvelope | None) -> tuple[str, ...]:
    if envelope is None:
        return ()
    return tuple(f"{w.code}: {w.message}" for w in envelope.warnings)


def _env_blocked_reason(envelope: ResultEnvelope | None) -> str | None:
    if envelope is None or not envelope.blocked_state.blocked:
        return None
    return envelope.blocked_state.reason


def _norm_speed(mass_flow_kg_s: float | None, *, ref_flow: float = 20.0, active: bool = True) -> float:
    if not active or mass_flow_kg_s is None or mass_flow_kg_s <= 0.0:
        return 0.0
    return max(0.25, min(1.0, mass_flow_kg_s / ref_flow))


def build_plant_scene_spec(
    screening_inputs: ScreeningCaseInputs,
    screening_result: ScreeningCaseResult,
    *,
    detailed_orc_result: ResultEnvelope | None = None,
) -> PlantSceneSpec:
    """Build a verified 3D PlantSceneSpec from Track A (and optional Track B) solver results."""
    boiler = screening_result.boiler_result
    loop = screening_result.loop_result
    orc_heat = screening_result.orc_heat_result
    orc_power = screening_result.orc_power_result

    is_track_b = detailed_orc_result is not None
    mode = "track_b" if is_track_b else "track_a"

    boiler_blocked = boiler.blocked_state.blocked
    loop_blocked = loop is None or loop.blocked_state.blocked
    orc_blocked = (
        detailed_orc_result.blocked_state.blocked
        if detailed_orc_result is not None
        else (orc_heat is None or orc_heat.blocked_state.blocked)
    )

    exh_stream = boiler.solved_streams.get("resolved_exhaust_stream")
    oil_boiler_stream = boiler.solved_streams.get("resolved_oil_stream")
    oil_delivered = loop.solved_streams.get("oil_delivered_stream") if loop is not None else None

    exh_in_c = k_to_c(exh_stream.inlet.temp_k) if exh_stream and exh_stream.inlet.temp_k else screening_inputs.exhaust_inlet_temp_c
    exh_out_c = (
        k_to_c(exh_stream.outlet.temp_k)
        if exh_stream and exh_stream.outlet and exh_stream.outlet.temp_k
        else (screening_inputs.exhaust_outlet_temp_c or exh_in_c - 100.0)
    )
    oil_hot_c = (
        k_to_c(oil_delivered.outlet.temp_k)
        if oil_delivered and oil_delivered.outlet and oil_delivered.outlet.temp_k
        else (
            k_to_c(oil_boiler_stream.outlet.temp_k)
            if oil_boiler_stream and oil_boiler_stream.outlet and oil_boiler_stream.outlet.temp_k
            else (screening_inputs.oil_outlet_temp_c or screening_inputs.oil_inlet_temp_c + 40.0)
        )
    )
    oil_cold_c = screening_inputs.oil_inlet_temp_c

    statuses: dict[str, tuple[str, str]] = {}
    telemetries: dict[str, tuple[TelemetryItem3D, ...]] = {}
    warnings_map: dict[str, tuple[str, ...]] = {}
    blocked_map: dict[str, str | None] = {}

    # Exhaust source & Stack & WHRB
    exh_status = _env_status(boiler)
    statuses["exhaust_source"] = ("success", status_color("success")) if not boiler_blocked else exh_status
    statuses["whrb"] = exh_status
    statuses["stack"] = exh_status

    telemetries["exhaust_source"] = (
        TelemetryItem3D("Mass Flow", _fmt_flow(screening_inputs.exhaust_mass_flow_kg_s), "kg/s"),
        TelemetryItem3D("Inlet Temp", _fmt_temp_c(exh_stream.inlet.temp_k if exh_stream else None), "degC"),
        TelemetryItem3D("Available Heat", _fmt_kw(boiler, "q_exhaust_available_w"), "kW"),
    )
    telemetries["whrb"] = (
        TelemetryItem3D("Transferred Heat", _fmt_kw(boiler, "q_boiler_transferred_w"), "kW"),
        TelemetryItem3D("Boiler Efficiency", _fmt_pct(boiler, "eta_boiler"), "%"),
        TelemetryItem3D("Min Pinch / Approach", _fmt_k(boiler, "min_delta_t_k"), "K"),
        TelemetryItem3D("Approx. Area (screening)", f"{boiler.values['a_approx_m2'].value_si:,.1f}" if "a_approx_m2" in boiler.values else "—", "m2"),
    )
    telemetries["stack"] = (
        TelemetryItem3D("Stack Outlet Temp", _fmt_temp_c(exh_stream.outlet.temp_k if exh_stream and exh_stream.outlet else None), "degC"),
        TelemetryItem3D("Min Stack Limit", f"{screening_inputs.stack_min_temp_c:,.1f}", "degC"),
    )
    warnings_map["whrb"] = _env_warnings(boiler)
    warnings_map["stack"] = tuple(w for w in _env_warnings(boiler) if "DEW" in w or "STACK" in w)
    blocked_map["whrb"] = _env_blocked_reason(boiler)
    blocked_map["stack"] = _env_blocked_reason(boiler)

    # Oil pump
    statuses["oil_pump"] = _env_status(loop)
    telemetries["oil_pump"] = (
        TelemetryItem3D("Oil Mass Flow", _fmt_flow(screening_inputs.oil_mass_flow_kg_s), "kg/s"),
        TelemetryItem3D("Delivered Temp", f"{oil_hot_c:,.1f}" if not boiler_blocked else "—", "degC"),
        TelemetryItem3D("Pump Power", _fmt_kw(loop, "estimated_pump_power_w"), "kW"),
        TelemetryItem3D("Loop Heat Loss", _fmt_kw(loop, "q_loop_loss_w"), "kW"),
    )
    warnings_map["oil_pump"] = _env_warnings(loop)
    blocked_map["oil_pump"] = _env_blocked_reason(loop)

    # Heater stages, Recuperator, Turbine, Generator, Condenser, ORC Pump
    include_recuperator = False
    fluid_classification: str | None = None
    wf_cold_c = screening_inputs.wf_inlet_temp_c
    wf_hot_c = screening_inputs.orc_target_wf_outlet_temp_c

    if is_track_b and detailed_orc_result is not None:
        fluid_classification = detailed_orc_result.metadata.get("fluid_classification")
        include_recuperator = bool(detailed_orc_result.metadata.get("recuperated", False))
        heater_stage_labels = ["Preheater", "Evaporator", "Superheater"]
        det_status = _env_status(detailed_orc_result)
        det_warnings = _env_warnings(detailed_orc_result)
        det_blocked = _env_blocked_reason(detailed_orc_result)

        pinch_prof = detailed_orc_result.metadata.get("oil_pinch_profile") or {}
        zone_keys = [
            ("q_preheater_w", "Preheater Duty", "pinch_preheater_cold_k"),
            ("q_evaporator_w", "Evaporator Duty", "pinch_evaporator_k"),
            ("q_superheater_w", "Superheater Duty", "pinch_superheater_k"),
        ]
        for idx, (q_key, duty_lbl, p_key) in enumerate(zone_keys, start=1):
            eq_id = f"orc_heater_{idx}"
            statuses[eq_id] = det_status
            items = [
                TelemetryItem3D(duty_lbl, _fmt_kw(detailed_orc_result, q_key), "kW"),
                TelemetryItem3D("T_sat (Evap)", _fmt_temp_c(detailed_orc_result.values["t_sat_evap_k"].value_si if "t_sat_evap_k" in detailed_orc_result.values else None), "degC"),
            ]
            if isinstance(pinch_prof, dict) and p_key in pinch_prof:
                items.append(TelemetryItem3D("Zone Approach", f"{float(pinch_prof[p_key]):,.2f}", "K"))
            telemetries[eq_id] = tuple(items)
            warnings_map[eq_id] = det_warnings
            blocked_map[eq_id] = det_blocked

        if include_recuperator:
            statuses["recuperator"] = det_status
            telemetries["recuperator"] = (
                TelemetryItem3D("Recuperator Duty", _fmt_kw(detailed_orc_result, "q_recuperator_w"), "kW"),
                TelemetryItem3D("Pinch", f"{float(detailed_orc_result.metadata['recup_pinch_k']):,.2f}" if detailed_orc_result.metadata.get("recup_pinch_k") is not None else "—", "K"),
            )
            warnings_map["recuperator"] = det_warnings
            blocked_map["recuperator"] = det_blocked

        turb_stream = detailed_orc_result.solved_streams.get("wf_turbine_stream")
        cond_stream = detailed_orc_result.solved_streams.get("wf_condenser_stream")
        pump_stream = detailed_orc_result.solved_streams.get("wf_pump_stream")
        if turb_stream and turb_stream.inlet.temp_k:
            wf_hot_c = k_to_c(turb_stream.inlet.temp_k)
        if cond_stream and cond_stream.outlet and cond_stream.outlet.temp_k:
            wf_cold_c = k_to_c(cond_stream.outlet.temp_k)

        statuses["turbine"] = det_status
        telemetries["turbine"] = (
            TelemetryItem3D("Shaft Power", _fmt_kw(detailed_orc_result, "w_turbine_shaft_w"), "kW"),
            TelemetryItem3D("Inlet Temp / P", f"{_fmt_temp_c(turb_stream.inlet.temp_k if turb_stream else None)} C / {_fmt_bar(turb_stream.inlet.pressure_pa if turb_stream else None)} bar", ""),
            TelemetryItem3D("Exit Quality", f"{detailed_orc_result.values['turbine_exit_quality'].value_si:.4f}" if "turbine_exit_quality" in detailed_orc_result.values else "Superheated", "-"),
            TelemetryItem3D("Thermal Eff.", _fmt_pct(detailed_orc_result, "eta_orc_thermal"), "%"),
        )
        warnings_map["turbine"] = det_warnings
        blocked_map["turbine"] = det_blocked

        statuses["generator"] = det_status
        telemetries["generator"] = (
            TelemetryItem3D("Gross Electric", _fmt_kw(detailed_orc_result, "gross_electric_power_w"), "kW"),
            TelemetryItem3D("Net Electric", _fmt_kw(detailed_orc_result, "net_electric_power_w"), "kW"),
            TelemetryItem3D("System Net Eff.", _fmt_pct(detailed_orc_result, "eta_system_net"), "%"),
        )
        warnings_map["generator"] = det_warnings
        blocked_map["generator"] = det_blocked

        statuses["condenser"] = det_status
        telemetries["condenser"] = (
            TelemetryItem3D("Heat Rejected", _fmt_kw(detailed_orc_result, "q_condenser_w"), "kW"),
            TelemetryItem3D("T_sat (Cond)", _fmt_temp_c(detailed_orc_result.values["t_sat_cond_k"].value_si if "t_sat_cond_k" in detailed_orc_result.values else None), "degC"),
            TelemetryItem3D("Condenser P", _fmt_bar(cond_stream.inlet.pressure_pa if cond_stream else None), "bar"),
        )

        statuses["orc_pump"] = det_status
        telemetries["orc_pump"] = (
            TelemetryItem3D("WF Mass Flow", _fmt_flow(detailed_orc_result.values["wf_mass_flow_kg_s"].value_si if "wf_mass_flow_kg_s" in detailed_orc_result.values else None), "kg/s"),
            TelemetryItem3D("Pump Fluid / Elec", f"{_fmt_kw(detailed_orc_result, 'w_pump_fluid_w')} / {_fmt_kw(detailed_orc_result, 'p_pump_orc_electric_w')}", "kW"),
            TelemetryItem3D("Outlet P", _fmt_bar(pump_stream.outlet.pressure_pa if pump_stream and pump_stream.outlet else None), "bar"),
        )
        wf_mass_flow = detailed_orc_result.values["wf_mass_flow_kg_s"].value_si if "wf_mass_flow_kg_s" in detailed_orc_result.values else 0.0
        headline = (
            f"Blocked at {detailed_orc_result.model_name}: {det_blocked}"
            if detailed_orc_result.blocked_state.blocked
            else f"Track B Net Electric Power: {_fmt_kw(detailed_orc_result, 'net_electric_power_w')} kW ({fluid_classification or '-'})"
        )
    else:
        # Track A screening mode
        stage_rows = (orc_heat.metadata.get("stage_breakdown") or []) if orc_heat is not None else []
        if stage_rows:
            heater_stage_labels = [str(row.get("stage_name") or f"Stage {i}") for i, row in enumerate(stage_rows, start=1)]
        elif screening_inputs.orc_heater_stages:
            heater_stage_labels = [s.stage_name for s in screening_inputs.orc_heater_stages]
        else:
            heater_stage_labels = ["ORC Heater"]

        heat_status = _env_status(orc_heat)
        power_status = _env_status(orc_power)
        heat_warnings = _env_warnings(orc_heat)
        power_warnings = _env_warnings(orc_power)
        heat_blocked = _env_blocked_reason(orc_heat)
        power_blocked = _env_blocked_reason(orc_power)

        for idx in range(1, len(heater_stage_labels) + 1):
            eq_id = f"orc_heater_{idx}"
            statuses[eq_id] = heat_status
            if idx - 1 < len(stage_rows):
                row = stage_rows[idx - 1]
                telemetries[eq_id] = (
                    TelemetryItem3D("Stage Duty", f"{float(row['q_stage_w']) / 1000.0:,.1f}", "kW"),
                    TelemetryItem3D("WF Outlet Temp", _fmt_temp_c(float(row["wf_out_k"])), "degC"),
                    TelemetryItem3D("Min Approach", f"{float(row['min_approach_k']):,.2f}", "K"),
                )
            else:
                telemetries[eq_id] = (TelemetryItem3D("ORC Absorbed Heat", _fmt_kw(orc_heat, "q_orc_absorbed_w"), "kW"),)
            warnings_map[eq_id] = heat_warnings
            blocked_map[eq_id] = heat_blocked

        wf_stream = orc_heat.solved_streams.get("resolved_wf_stream") if orc_heat is not None else None
        if wf_stream and wf_stream.outlet and wf_stream.outlet.temp_k:
            wf_hot_c = k_to_c(wf_stream.outlet.temp_k)
        wf_mass_flow = wf_stream.mass_flow_kg_s if wf_stream is not None else 0.0

        statuses["turbine"] = heat_status
        telemetries["turbine"] = (
            TelemetryItem3D("ORC Absorbed Heat", _fmt_kw(orc_heat, "q_orc_absorbed_w"), "kW"),
            TelemetryItem3D("WF Temp Gain", _fmt_k(orc_heat, "wf_temp_gain_k"), "K"),
            TelemetryItem3D("WF Outlet Temp", _fmt_temp_c(wf_stream.outlet.temp_k if wf_stream and wf_stream.outlet else None), "degC"),
        )
        warnings_map["turbine"] = heat_warnings
        blocked_map["turbine"] = heat_blocked

        statuses["generator"] = power_status
        telemetries["generator"] = (
            TelemetryItem3D("Gross Electric", _fmt_kw(orc_power, "gross_electric_power_w"), "kW"),
            TelemetryItem3D("Net Electric", _fmt_kw(orc_power, "net_electric_power_w"), "kW"),
            TelemetryItem3D("ORC Gross Eff.", _fmt_pct(orc_power, "eta_orc_gross"), "%"),
            TelemetryItem3D("System Net Eff.", _fmt_pct(orc_power, "eta_system_net"), "%"),
        )
        warnings_map["generator"] = power_warnings
        blocked_map["generator"] = power_blocked

        statuses["condenser"] = power_status
        telemetries["condenser"] = (
            TelemetryItem3D("ACC Fan Load", f"{screening_inputs.fan_acc_power_w / 1000.0:,.1f}", "kW"),
            TelemetryItem3D("System Gross Eff.", _fmt_pct(orc_power, "eta_system_gross"), "%"),
        )
        statuses["orc_pump"] = power_status
        telemetries["orc_pump"] = (
            TelemetryItem3D("ORC Pump Load", f"{screening_inputs.pump_orc_power_w / 1000.0:,.1f}", "kW"),
            TelemetryItem3D("Aux Loads", f"{screening_inputs.aux_power_w / 1000.0:,.1f}", "kW"),
        )

        if boiler_blocked:
            headline = f"Blocked at boiler: {boiler.blocked_state.reason}"
        elif loop_blocked and loop is not None:
            headline = f"Blocked at thermal-oil loop: {loop.blocked_state.reason}"
        elif orc_heat is not None and orc_heat.blocked_state.blocked:
            headline = f"Blocked at ORC heater: {orc_heat.blocked_state.reason}"
        else:
            headline = f"Track A Net Electric Power: {_fmt_kw(orc_power, 'net_electric_power_w')} kW"

    pipe_colors = {
        "exhaust_in": color_for_temperature("exhaust", exh_in_c),
        "oil_hot": color_for_temperature("oil", oil_hot_c),
        "oil_mid": color_for_temperature("oil", 0.5 * (oil_hot_c + oil_cold_c)),
        "oil_cold": color_for_temperature("oil", oil_cold_c),
        "wf_cold": color_for_temperature("working_fluid", wf_cold_c),
        "wf_mid": color_for_temperature("working_fluid", 0.5 * (wf_cold_c + wf_hot_c)),
        "wf_hot": color_for_temperature("working_fluid", wf_hot_c),
        "wf_exhaust": color_for_temperature("working_fluid", 0.5 * (wf_cold_c + wf_hot_c)),
    }
    pipe_speeds = {
        "exhaust_in": _norm_speed(screening_inputs.exhaust_mass_flow_kg_s, ref_flow=12.0, active=not boiler_blocked),
        "oil_hot": _norm_speed(screening_inputs.oil_mass_flow_kg_s, ref_flow=25.0, active=not boiler_blocked and not loop_blocked),
        "oil_cold": _norm_speed(screening_inputs.oil_mass_flow_kg_s, ref_flow=25.0, active=not boiler_blocked and not loop_blocked),
        "wf_cold": _norm_speed(wf_mass_flow, ref_flow=12.0, active=not boiler_blocked and not loop_blocked and not orc_blocked),
        "wf_hot": _norm_speed(wf_mass_flow, ref_flow=12.0, active=not boiler_blocked and not loop_blocked and not orc_blocked),
    }

    q_avail = boiler.values["q_exhaust_available_w"].value_si if "q_exhaust_available_w" in boiler.values else 3_000_000.0
    whrb_scale = 0.85 + 0.40 * min(max(q_avail / 10_000_000.0, 0.0), 1.0)
    qt_profile = _extract_qt_profile(boiler)
    state_points = _extract_state_points(detailed_orc_result)

    return generate_plant_layout(
        case_name=screening_inputs.case_name,
        mode=mode,
        app_version=__version__,
        headline=headline,
        fluid_classification=fluid_classification,
        heater_stage_labels=heater_stage_labels,
        include_recuperator=include_recuperator,
        whrb_scale_factor=whrb_scale,
        statuses=statuses,
        telemetries=telemetries,
        warnings_map=warnings_map,
        blocked_map=blocked_map,
        pipe_colors=pipe_colors,
        pipe_speeds=pipe_speeds,
        qt_profile=qt_profile,
        state_points=state_points,
    )
