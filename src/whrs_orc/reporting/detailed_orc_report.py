from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from whrs_orc import __version__
from whrs_orc.domain.result_schema import ResultEnvelope


def build_detailed_orc_report_payload(
    result: ResultEnvelope,
    *,
    case_name: str = "Detailed ORC Study",
    generated_at_utc: datetime | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable report payload from a Track B detailed ORC ResultEnvelope."""
    timestamp = generated_at_utc or datetime.now(UTC)
    meta = result.metadata or {}
    raw_mode = meta.get("calculation_mode")
    mode_str = raw_mode.value if hasattr(raw_mode, "value") else (str(raw_mode) if raw_mode is not None else None)
    return {
        "report_meta": {
            "report_type": "detailed_orc_cycle",
            "generated_at_utc": timestamp.isoformat(),
            "app_version": __version__,
            "case_name": case_name,
            "model_name": result.model_name,
            "model_version": result.model_version,
            "fluid_classification": meta.get("fluid_classification"),
            "saturated_vapor_ds_dt_j_kg_k2": meta.get("saturated_vapor_ds_dt_j_kg_k2"),
            "wf_property_source": meta.get("wf_property_source"),
            "recuperated": bool(meta.get("recuperated", False)),
            "calculation_mode": mode_str,
        },
        "status": result.status.value,
        "blocked": result.blocked_state.blocked,
        "blocked_state": {
            "blocked": result.blocked_state.blocked,
            "code": result.blocked_state.code,
            "reason": result.blocked_state.reason,
            "source": result.blocked_state.source,
            "suggested_action": result.blocked_state.suggested_action,
        },
        "kpis": {key: metric.value_si for key, metric in result.values.items()},
        "heater_zones": meta.get("heater_zones"),
        "oil_pinch_profile": meta.get("oil_pinch_profile"),
        "state_points": list(result.tables.get("state_points", [])),
        "warnings": [
            {
                "code": warning.code,
                "severity": warning.severity.value,
                "source": warning.source,
                "message": warning.message,
            }
            for warning in result.warnings
        ],
        "assumptions": [
            {
                "code": assumption.code,
                "source": assumption.source,
                "message": assumption.message,
            }
            for assumption in result.assumptions
        ],
        "calc_trace": [
            {
                "step": entry.step,
                "message": entry.message,
                "backend_used": entry.backend_used,
                "value_snapshot": dict(entry.value_snapshot),
            }
            for entry in result.calc_trace
        ],
    }


def build_detailed_orc_markdown_report(
    result: ResultEnvelope,
    *,
    case_name: str = "Detailed ORC Study",
    generated_at_utc: datetime | None = None,
) -> str:
    """Render a Track B detailed ORC ResultEnvelope as an engineering Markdown report."""
    payload = build_detailed_orc_report_payload(result, case_name=case_name, generated_at_utc=generated_at_utc)
    meta = payload["report_meta"]
    ds_dt = meta.get("saturated_vapor_ds_dt_j_kg_k2")
    ds_dt_str = f" (dS/dT = {ds_dt:.3f} J/kg/K^2)" if isinstance(ds_dt, (int, float)) else ""

    lines = [
        "# WHRS ORC Detailed Cycle Report (Track B)",
        "",
        f"- Case name: {meta['case_name']}",
        f"- Generated at UTC: {meta['generated_at_utc']}",
        f"- App version: {meta['app_version']}",
        f"- Model: {meta['model_name']} {meta['model_version']}",
        f"- Status: {payload['status']}",
        f"- Calculation mode: {meta.get('calculation_mode') or '-'}",
        f"- Fluid classification: {meta.get('fluid_classification') or '-'}{ds_dt_str}",
        f"- Working-fluid property backend: {meta.get('wf_property_source') or '-'}",
        f"- Recuperator active: {'Yes' if meta.get('recuperated') else 'No'}",
        "",
    ]

    if payload["blocked"]:
        blocked = payload["blocked_state"]
        lines.extend(
            [
                "## Blocked State",
                "",
                f"- Code: {blocked['code'] or '-'}",
                f"- Source: {blocked['source'] or '-'}",
                f"- Reason: {blocked['reason'] or '-'}",
                f"- Suggested action: {blocked['suggested_action'] or '-'}",
                "",
            ]
        )
        _append_warnings_and_assumptions(lines, payload)
        return "\n".join(lines)

    kpis: dict[str, float] = payload["kpis"]
    lines.extend(["## Power & Efficiency Summary", ""])
    power_rows = [
        ("ORC Absorbed Heat", "q_orc_absorbed_w", "kW", 1e-3),
        ("Turbine Shaft Power", "w_turbine_shaft_w", "kW", 1e-3),
        ("ORC Pump Fluid Power", "w_pump_fluid_w", "kW", 1e-3),
        ("ORC Pump Electrical Power", "p_pump_orc_electric_w", "kW", 1e-3),
        ("Gross Electric Power", "gross_electric_power_w", "kW", 1e-3),
        ("Net Electric Power", "net_electric_power_w", "kW", 1e-3),
        ("Total Parasitic Electric Power", "total_parasitic_electric_power_w", "kW", 1e-3),
        ("Condenser Heat Rejection", "q_condenser_w", "kW", 1e-3),
        ("Recuperator Duty", "q_recuperator_w", "kW", 1e-3),
        ("Working-Fluid Mass Flow", "wf_mass_flow_kg_s", "kg/s", 1.0),
        ("Back-Work Ratio", "back_work_ratio", "%", 100.0),
        ("ORC Cycle Thermal Efficiency", "eta_orc_thermal", "%", 100.0),
        ("ORC Gross Electric Efficiency", "eta_orc_gross", "%", 100.0),
        ("ORC Net Electric Efficiency", "eta_orc_net", "%", 100.0),
        ("Carnot Reference Efficiency", "eta_carnot_ref", "%", 100.0),
        ("Gross System Efficiency", "eta_system_gross", "%", 100.0),
        ("Net System Efficiency", "eta_system_net", "%", 100.0),
        ("Cycle First-Law Residual", "cycle_energy_residual_w", "W", 1.0),
    ]
    for label, key, unit, scale in power_rows:
        if key in kpis:
            lines.append(f"- {label} [{unit}]: {kpis[key] * scale:.3f}")

    lines.extend(["", "## Three-Zone Heater Duty Breakdown", ""])
    q_total = kpis.get("q_orc_absorbed_w", 0.0)
    for label, key in [
        ("Preheater", "q_preheater_w"),
        ("Evaporator", "q_evaporator_w"),
        ("Superheater", "q_superheater_w"),
    ]:
        val_w = kpis.get(key, 0.0)
        share = (100.0 * val_w / q_total) if q_total > 0.0 else 0.0
        lines.append(f"- {label}: {val_w / 1000.0:.2f} kW ({share:.1f}%)")
    if "t_sat_evap_k" in kpis:
        lines.append(f"- Evaporator T_sat [degC]: {kpis['t_sat_evap_k'] - 273.15:.2f}")
    if "t_sat_cond_k" in kpis:
        lines.append(f"- Condenser T_sat [degC]: {kpis['t_sat_cond_k'] - 273.15:.2f}")
    if "h_fg_evap_j_kg" in kpis:
        lines.append(f"- Evaporator latent heat h_fg [kJ/kg]: {kpis['h_fg_evap_j_kg'] / 1000.0:.2f}")

    pinch = payload.get("oil_pinch_profile")
    if isinstance(pinch, dict):
        lines.extend(
            [
                "",
                "## Thermal-Oil Heater Pinch Profile",
                "",
                f"- Oil Supply In [degC]: {pinch['t_oil_in_k'] - 273.15:.2f}",
                f"- Oil Superheater Out [degC]: {pinch['t_oil_superheater_out_k'] - 273.15:.2f}",
                f"- Oil Evaporator Out [degC]: {pinch['t_oil_evaporator_out_k'] - 273.15:.2f}",
                f"- Oil Return Out [degC]: {pinch['t_oil_out_k'] - 273.15:.2f}",
                f"- Superheater Approach [K]: {pinch['pinch_superheater_k']:.2f}",
                f"- Evaporator Bubble-Point Pinch [K]: {pinch['pinch_evaporator_k']:.2f}",
                f"- Preheater Cold-End Approach [K]: {pinch['pinch_preheater_cold_k']:.2f}",
                f"- Minimum Heater Pinch [K]: {pinch['min_heater_pinch_k']:.2f}",
            ]
        )

    state_points = payload.get("state_points", [])
    lines.extend(["", "## Thermodynamic State Points", ""])
    if state_points:
        lines.append("| State | T [degC] | P [bar] | h [kJ/kg] | s [kJ/kg/K] | rho [kg/m3] | Q [-] | Phase |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
        for row in state_points:
            q_val = row.get("quality")
            q_str = f"{q_val:.4f}" if isinstance(q_val, (int, float)) else "-"
            lines.append(
                f"| {row['state']} | {row['temp_k'] - 273.15:.2f} | {row['pressure_pa'] / 1e5:.3f} | "
                f"{row['enthalpy_j_kg'] / 1000.0:.2f} | {row['entropy_j_kg_k'] / 1000.0:.4f} | "
                f"{row['density_kg_m3']:.2f} | {q_str} | {row.get('phase') or '-'} |"
            )
    else:
        lines.append("- No state points recorded.")

    lines.append("")
    _append_warnings_and_assumptions(lines, payload)
    return "\n".join(lines)


def _append_warnings_and_assumptions(lines: list[str], payload: dict[str, Any]) -> None:
    lines.extend(["## Warnings & Assumptions", ""])
    warnings = payload.get("warnings", [])
    if warnings:
        for warning in warnings:
            lines.append(f"- [WARNING {warning['code']}] ({warning['severity']}): {warning['message']}")
    else:
        lines.append("- No warnings.")

    assumptions = payload.get("assumptions", [])
    if assumptions:
        for assumption in assumptions:
            lines.append(f"- [ASSUMPTION {assumption['code']}]: {assumption['message']}")
    else:
        lines.append("- No assumptions.")
