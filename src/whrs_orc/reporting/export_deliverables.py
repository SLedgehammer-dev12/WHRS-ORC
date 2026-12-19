from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from whrs_orc.domain.result_schema import ResultEnvelope
from whrs_orc.reporting.detailed_orc_report import build_detailed_orc_report_payload
from whrs_orc.reporting.screening_report import build_screening_report_payload
from whrs_orc.solvers.screening_case import ScreeningCaseInputs, ScreeningCaseResult


def reportlab_available() -> bool:
    return importlib.util.find_spec("reportlab") is not None


def openpyxl_available() -> bool:
    return importlib.util.find_spec("openpyxl") is not None


def _require_reportlab() -> None:
    if not reportlab_available():
        raise RuntimeError("reportlab is not installed; PDF export is unavailable.")


def _require_openpyxl() -> None:
    if not openpyxl_available():
        raise RuntimeError("openpyxl is not installed; Excel export is unavailable.")


def _pdf_cell(value: object, style) -> object:
    from reportlab.platypus import Paragraph

    return Paragraph(escape(str(value)), style)


def _styled_pdf_table(rows: list[list[object]], col_widths: list[float], *, header_bg: str = "#1f4e5f") -> object:
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Table, TableStyle

    styles = getSampleStyleSheet()
    body_style = styles["BodyText"].clone("TableCell")
    body_style.fontSize = 8.5
    body_style.leading = 10.5
    header_style = body_style.clone("TableHeader")
    header_style.fontName = "Helvetica-Bold"
    header_style.textColor = colors.white

    formatted_rows: list[list[object]] = []
    for r_idx, row in enumerate(rows):
        cell_style = header_style if r_idx == 0 else body_style
        formatted_rows.append([_pdf_cell(item, cell_style) for item in row])

    table = Table(formatted_rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_bg)),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f7f8")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cfd8dc")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def export_screening_pdf(
    case: ScreeningCaseInputs,
    result: ScreeningCaseResult,
    *,
    generated_at_utc: datetime | None = None,
) -> bytes:
    """Export a Track A screening case study to an A4 engineering PDF."""
    _require_reportlab()
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    payload = build_screening_report_payload(case, result, generated_at_utc=generated_at_utc)
    meta = payload["report_meta"]
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    h2_style = styles["Heading2"]
    note_style = styles["Italic"]
    note_style.fontSize = 8.5

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=f"WHRS ORC Screening - {case.case_name}",
    )

    story: list[object] = [
        Paragraph("WHRS ORC Screening Engineering Report", title_style),
        Spacer(1, 4 * mm),
    ]

    meta_rows = [
        ["Field", "Value"],
        ["Case Name", meta["case_name"]],
        ["Generated UTC", meta["generated_at_utc"]],
        ["App Version", meta["app_version"]],
        ["Exhaust Property Backend", meta["exhaust_backend_id"]],
        ["Boiler Status", result.boiler_result.status.value],
        ["Oil Loop Status", result.loop_result.status.value if result.loop_result else "not_solved"],
        ["ORC Heat Status", result.orc_heat_result.status.value if result.orc_heat_result else "not_solved"],
        ["ORC Power Status", result.orc_power_result.status.value if result.orc_power_result else "not_solved"],
    ]
    story.append(_styled_pdf_table(meta_rows, [60 * mm, 120 * mm]))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("KPI Summary", h2_style))
    kpi_rows: list[list[object]] = [["Metric Key", "Display Value"]]
    if payload["kpis"]:
        for key, val in payload["kpis"].items():
            kpi_rows.append([key, val])
    else:
        kpi_rows.append(["status", "Blocked / No KPIs"])
    story.append(_styled_pdf_table(kpi_rows, [75 * mm, 105 * mm]))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("Study Definition (Inputs)", h2_style))
    inputs_dict = payload["case_inputs"]
    input_rows: list[list[object]] = [["Parameter", "Value"]]
    for key in (
        "boiler_mode",
        "boiler_design_driver",
        "boiler_design_target_si",
        "stack_min_temp_c",
        "closure_tolerance_fraction",
        "exhaust_mass_flow_kg_s",
        "exhaust_inlet_temp_c",
        "exhaust_outlet_temp_c",
        "exhaust_pressure_pa",
        "oil_name",
        "oil_mass_flow_kg_s",
        "oil_inlet_temp_c",
        "oil_outlet_temp_c",
        "loop_mode",
        "wf_name",
        "orc_heat_mode",
        "orc_heater_stage_count",
        "orc_power_mode",
        "eta_orc_gross_target",
        "motor_efficiency",
        "pump_orc_power_w",
        "pump_oil_power_w",
        "fan_acc_power_w",
        "aux_power_w",
    ):
        input_rows.append([key, inputs_dict.get(key, "-")])
    story.append(_styled_pdf_table(input_rows, [75 * mm, 105 * mm]))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("Operator Guidance & Diagnostics", h2_style))
    diag_rows: list[list[object]] = [["Category", "Code / Severity", "Message"]]
    for note in payload["operator_guidance"]:
        diag_rows.append(["Guidance", note["severity"], f"{note['title']}: {note['detail']}"])
    for label, env in [
        ("Boiler", result.boiler_result),
        ("Oil Loop", result.loop_result),
        ("ORC Heat", result.orc_heat_result),
        ("ORC Power", result.orc_power_result),
    ]:
        if env is None:
            continue
        if env.blocked_state.blocked:
            diag_rows.append([label, f"BLOCKED ({env.blocked_state.code})", env.blocked_state.reason or "-"])
        for w in env.warnings:
            diag_rows.append([label, f"WARN {w.code}", w.message])
        for a in env.assumptions:
            diag_rows.append([label, f"ASM {a.code}", a.message])
    story.append(_styled_pdf_table(diag_rows, [28 * mm, 42 * mm, 110 * mm]))
    story.append(Spacer(1, 4 * mm))
    story.append(
        Paragraph(
            "Scope note: Screening-level thermodynamic balance (see STANDARDS_MAPPING.md for reference boundaries and deviations).",
            note_style,
        )
    )

    doc.build(story)
    return buffer.getvalue()


def _style_excel_header(ws, row_idx: int, col_count: int) -> None:
    from openpyxl.styles import Font, PatternFill

    fill = PatternFill(start_color="1F4E5F", end_color="1F4E5F", fill_type="solid")
    font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.fill = fill
        cell.font = font


def _autofit_excel_columns(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(val))
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 54)


def _display_conversion_formula(key: str, unit_si: str, cell_ref: str) -> tuple[str, str]:
    if unit_si == "W" or key.endswith("_w"):
        return "kW", f"={cell_ref}/1000"
    if unit_si == "J/kg" or key.endswith("_j_kg"):
        return "kJ/kg", f"={cell_ref}/1000"
    if unit_si == "K" and ("temp" in key or key.startswith("t_")):
        return "degC", f"={cell_ref}-273.15"
    if unit_si == "1" and (key.startswith("eta_") or key.endswith("_ratio")):
        return "%", f"={cell_ref}*100"
    return unit_si, f"={cell_ref}"


def export_screening_excel(
    case: ScreeningCaseInputs,
    result: ScreeningCaseResult,
    *,
    generated_at_utc: datetime | None = None,
) -> bytes:
    """Export a Track A screening case study to a multi-sheet .xlsx workbook with live formulas."""
    _require_openpyxl()
    from openpyxl import Workbook

    payload = build_screening_report_payload(case, result, generated_at_utc=generated_at_utc)
    meta = payload["report_meta"]

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append(["Field", "Value"])
    _style_excel_header(ws_sum, 1, 2)
    for field_name, field_val in [
        ("Case Name", meta["case_name"]),
        ("Generated UTC", meta["generated_at_utc"]),
        ("App Version", meta["app_version"]),
        ("Exhaust Backend", meta["exhaust_backend_id"]),
        ("Boiler Status", result.boiler_result.status.value),
        ("Oil Loop Status", result.loop_result.status.value if result.loop_result else "not_solved"),
        ("ORC Heat Status", result.orc_heat_result.status.value if result.orc_heat_result else "not_solved"),
        ("ORC Power Status", result.orc_power_result.status.value if result.orc_power_result else "not_solved"),
    ]:
        ws_sum.append([field_name, field_val])

    ws_sum.append([])
    kpi_header_row = ws_sum.max_row + 1
    ws_sum.append(["Module", "Metric Key", "Description", "SI Value", "SI Unit", "Display Value (Formula)", "Display Unit"])
    _style_excel_header(ws_sum, kpi_header_row, 7)

    for label, env in [
        ("Boiler", result.boiler_result),
        ("Oil Loop", result.loop_result),
        ("ORC Heat", result.orc_heat_result),
        ("ORC Power", result.orc_power_result),
    ]:
        if env is None:
            continue
        for key, metric in env.values.items():
            row_num = ws_sum.max_row + 1
            disp_unit, formula = _display_conversion_formula(key, metric.unit_si, f"D{row_num}")
            ws_sum.append([label, key, metric.display_name, metric.value_si, metric.unit_si, formula, disp_unit])
    _autofit_excel_columns(ws_sum)

    ws_in = wb.create_sheet("Inputs")
    ws_in.append(["Parameter", "Value"])
    _style_excel_header(ws_in, 1, 2)
    for k, v in payload["case_inputs"].items():
        ws_in.append([k, str(v) if isinstance(v, (list, dict)) else v])
    _autofit_excel_columns(ws_in)

    ws_qt = wb.create_sheet("QT_Profile")
    ws_qt.append(["Q [W]", "Q [kW]", "T_gas [K]", "T_gas [degC]", "T_oil [K]", "T_oil [degC]", "dT [K]"])
    _style_excel_header(ws_qt, 1, 7)
    qt_profile = result.boiler_result.metadata.get("qt_profile") or []
    for pt in qt_profile:
        r = ws_qt.max_row + 1
        ws_qt.append(
            [
                float(pt["q_w"]),
                f"=A{r}/1000",
                float(pt["t_gas_k"]),
                f"=C{r}-273.15",
                float(pt["t_oil_k"]),
                f"=E{r}-273.15",
                float(pt["delta_t_k"]),
            ]
        )
    _autofit_excel_columns(ws_qt)

    ws_diag = wb.create_sheet("Diagnostics")
    ws_diag.append(["Module / Source", "Category", "Code / Severity", "Message"])
    _style_excel_header(ws_diag, 1, 4)
    for note in payload["operator_guidance"]:
        ws_diag.append(["Guidance", "operator_guidance", note["severity"], f"{note['title']}: {note['detail']}"])
    for label, env in [
        ("Boiler", result.boiler_result),
        ("Oil Loop", result.loop_result),
        ("ORC Heat", result.orc_heat_result),
        ("ORC Power", result.orc_power_result),
    ]:
        if env is None:
            continue
        if env.blocked_state.blocked:
            ws_diag.append([label, "blocked", env.blocked_state.code or "-", env.blocked_state.reason or "-"])
        for w in env.warnings:
            ws_diag.append([label, f"warning ({w.severity.value})", w.code, w.message])
        for a in env.assumptions:
            ws_diag.append([label, "assumption", a.code, a.message])
    _autofit_excel_columns(ws_diag)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def export_detailed_orc_pdf(
    result: ResultEnvelope,
    *,
    case_name: str = "Detailed ORC Study",
    generated_at_utc: datetime | None = None,
) -> bytes:
    """Export a Track B detailed ORC ResultEnvelope to an A4 engineering PDF."""
    _require_reportlab()
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    payload = build_detailed_orc_report_payload(result, case_name=case_name, generated_at_utc=generated_at_utc)
    meta = payload["report_meta"]
    styles = getSampleStyleSheet()
    title_style = styles["Title"]
    h2_style = styles["Heading2"]
    note_style = styles["Italic"]
    note_style.fontSize = 8.5

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"WHRS ORC Detailed Cycle - {case_name}",
    )

    story: list[object] = [
        Paragraph("WHRS ORC Detailed Thermodynamic Cycle Report (Track B)", title_style),
        Spacer(1, 4 * mm),
    ]

    meta_rows = [
        ["Field", "Value"],
        ["Case Name", meta["case_name"]],
        ["Generated UTC", meta["generated_at_utc"]],
        ["App Version", meta["app_version"]],
        ["Model", f"{meta['model_name']} {meta['model_version']}"],
        ["Status", payload["status"]],
        ["Calculation Mode", meta.get("calculation_mode") or "-"],
        ["Fluid Classification", meta.get("fluid_classification") or "-"],
        ["Property Backend", meta.get("wf_property_source") or "-"],
        ["Recuperated", "Yes" if meta.get("recuperated") else "No"],
    ]
    story.append(_styled_pdf_table(meta_rows, [58 * mm, 124 * mm]))
    story.append(Spacer(1, 5 * mm))

    if payload["blocked"]:
        blocked = payload["blocked_state"]
        story.append(Paragraph("Blocked State", h2_style))
        blocked_rows = [
            ["Field", "Value"],
            ["Code", blocked["code"] or "-"],
            ["Source", blocked["source"] or "-"],
            ["Reason", blocked["reason"] or "-"],
            ["Suggested Action", blocked["suggested_action"] or "-"],
        ]
        story.append(_styled_pdf_table(blocked_rows, [45 * mm, 137 * mm], header_bg="#8b1e24"))
        story.append(Spacer(1, 5 * mm))
    else:
        kpis: dict[str, float] = payload["kpis"]
        story.append(Paragraph("Power & Efficiency Summary", h2_style))
        kpi_rows: list[list[object]] = [["Metric", "SI Value", "Unit"]]
        for key, metric in result.values.items():
            kpi_rows.append([f"{metric.display_name} ({key})", f"{metric.value_si:,.4g}", metric.unit_si])
        story.append(_styled_pdf_table(kpi_rows, [102 * mm, 50 * mm, 30 * mm]))
        story.append(Spacer(1, 5 * mm))

        pinch = payload.get("oil_pinch_profile")
        if isinstance(pinch, dict):
            story.append(Paragraph("Thermal-Oil Heater Pinch Profile", h2_style))
            pinch_rows = [
                ["Point / Approach", "Value"],
                ["Oil Supply In [degC]", f"{pinch['t_oil_in_k'] - 273.15:.2f}"],
                ["Oil Superheater Out [degC]", f"{pinch['t_oil_superheater_out_k'] - 273.15:.2f}"],
                ["Oil Evaporator Out [degC]", f"{pinch['t_oil_evaporator_out_k'] - 273.15:.2f}"],
                ["Oil Return Out [degC]", f"{pinch['t_oil_out_k'] - 273.15:.2f}"],
                ["Evaporator Bubble-Point Pinch [K]", f"{pinch['pinch_evaporator_k']:.2f}"],
                ["Minimum Heater Pinch [K]", f"{pinch['min_heater_pinch_k']:.2f}"],
            ]
            story.append(_styled_pdf_table(pinch_rows, [90 * mm, 92 * mm]))
            story.append(Spacer(1, 5 * mm))

        state_points = payload.get("state_points", [])
        if state_points:
            story.append(Paragraph("Thermodynamic State Points", h2_style))
            sp_rows: list[list[object]] = [["State", "T [degC]", "P [bar]", "h [kJ/kg]", "s [kJ/kg/K]", "Q [-]", "Phase"]]
            for row in state_points:
                q_val = row.get("quality")
                q_str = f"{q_val:.4f}" if isinstance(q_val, (int, float)) else "-"
                sp_rows.append(
                    [
                        row["state"],
                        f"{row['temp_k'] - 273.15:.2f}",
                        f"{row['pressure_pa'] / 1e5:.3f}",
                        f"{row['enthalpy_j_kg'] / 1000.0:.2f}",
                        f"{row['entropy_j_kg_k'] / 1000.0:.4f}",
                        q_str,
                        row.get("phase") or "-",
                    ]
                )
            story.append(_styled_pdf_table(sp_rows, [38 * mm, 22 * mm, 22 * mm, 26 * mm, 28 * mm, 20 * mm, 26 * mm]))
            story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("Warnings & Assumptions", h2_style))
    diag_rows: list[list[object]] = [["Type", "Code", "Message"]]
    for w in payload["warnings"]:
        diag_rows.append([f"WARNING ({w['severity']})", w["code"], w["message"]])
    for a in payload["assumptions"]:
        diag_rows.append(["ASSUMPTION", a["code"], a["message"]])
    if len(diag_rows) == 1:
        diag_rows.append(["-", "-", "No warnings or assumptions."])
    story.append(_styled_pdf_table(diag_rows, [36 * mm, 36 * mm, 110 * mm]))
    story.append(Spacer(1, 4 * mm))
    story.append(
        Paragraph(
            "Scope note: Track B steady-state subcritical ORC model via CoolProp HEOS (see STANDARDS_MAPPING.md for deviations).",
            note_style,
        )
    )

    doc.build(story)
    return buffer.getvalue()


def export_detailed_orc_excel(
    result: ResultEnvelope,
    *,
    case_name: str = "Detailed ORC Study",
    generated_at_utc: datetime | None = None,
) -> bytes:
    """Export a Track B detailed ORC ResultEnvelope to a multi-sheet .xlsx workbook with live formulas."""
    _require_openpyxl()
    from openpyxl import Workbook

    payload = build_detailed_orc_report_payload(result, case_name=case_name, generated_at_utc=generated_at_utc)
    meta = payload["report_meta"]

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append(["Field", "Value"])
    _style_excel_header(ws_sum, 1, 2)
    for k, v in [
        ("Case Name", meta["case_name"]),
        ("Generated UTC", meta["generated_at_utc"]),
        ("App Version", meta["app_version"]),
        ("Model", f"{meta['model_name']} {meta['model_version']}"),
        ("Status", payload["status"]),
        ("Blocked", payload["blocked"]),
        ("Fluid Classification", meta.get("fluid_classification") or "-"),
        ("dS/dT [J/kg/K^2]", meta.get("saturated_vapor_ds_dt_j_kg_k2")),
        ("Property Backend", meta.get("wf_property_source") or "-"),
        ("Recuperated", meta.get("recuperated")),
    ]:
        ws_sum.append([k, v])

    if payload["blocked"]:
        blocked = payload["blocked_state"]
        ws_sum.append([])
        hdr = ws_sum.max_row + 1
        ws_sum.append(["Blocked Field", "Detail"])
        _style_excel_header(ws_sum, hdr, 2)
        for bk in ("code", "source", "reason", "suggested_action"):
            ws_sum.append([bk, blocked.get(bk) or "-"])
    else:
        ws_sum.append([])
        kpi_hdr = ws_sum.max_row + 1
        ws_sum.append(["Metric Key", "Description", "SI Value", "SI Unit", "Display Value (Formula)", "Display Unit"])
        _style_excel_header(ws_sum, kpi_hdr, 6)
        for key, metric in result.values.items():
            r = ws_sum.max_row + 1
            disp_unit, formula = _display_conversion_formula(key, metric.unit_si, f"C{r}")
            ws_sum.append([key, metric.display_name, metric.value_si, metric.unit_si, formula, disp_unit])

        zones = payload.get("heater_zones")
        if isinstance(zones, dict):
            ws_sum.append([])
            z_hdr = ws_sum.max_row + 1
            ws_sum.append(["Heater Zone", "Duty [W]", "Duty [kW]"])
            _style_excel_header(ws_sum, z_hdr, 3)
            first_z_row = ws_sum.max_row + 1
            for label, z_key in [
                ("Preheater", "q_preheater_w"),
                ("Evaporator", "q_evaporator_w"),
                ("Superheater", "q_superheater_w"),
            ]:
                zr = ws_sum.max_row + 1
                ws_sum.append([label, float(zones.get(z_key, 0.0)), f"=B{zr}/1000"])
            last_z_row = ws_sum.max_row
            tot_r = ws_sum.max_row + 1
            ws_sum.append(["Total Heater Duty (Formula)", f"=SUM(B{first_z_row}:B{last_z_row})", f"=B{tot_r}/1000"])

        pinch = payload.get("oil_pinch_profile")
        if isinstance(pinch, dict):
            ws_sum.append([])
            p_hdr = ws_sum.max_row + 1
            ws_sum.append(["Oil Pinch Metric", "Value [K]", "Value [degC]"])
            _style_excel_header(ws_sum, p_hdr, 3)
            for label, p_key, is_temp in [
                ("Oil Supply In", "t_oil_in_k", True),
                ("Oil Superheater Out", "t_oil_superheater_out_k", True),
                ("Oil Evaporator Out", "t_oil_evaporator_out_k", True),
                ("Oil Return Out", "t_oil_out_k", True),
                ("Superheater Approach", "pinch_superheater_k", False),
                ("Evaporator Bubble-Point Pinch", "pinch_evaporator_k", False),
                ("Preheater Cold Approach", "pinch_preheater_cold_k", False),
                ("Minimum Heater Pinch", "min_heater_pinch_k", False),
            ]:
                pr = ws_sum.max_row + 1
                ws_sum.append([label, float(pinch[p_key]), f"=B{pr}-273.15" if is_temp else "-"])

    _autofit_excel_columns(ws_sum)

    ws_sp = wb.create_sheet("State_Points")
    ws_sp.append(["State", "T [K]", "T [degC]", "P [Pa]", "P [bar]", "h [J/kg]", "h [kJ/kg]", "s [J/kg/K]", "s [kJ/kg/K]", "rho [kg/m3]", "Q [-]", "Phase"])
    _style_excel_header(ws_sp, 1, 12)
    for row in payload.get("state_points", []):
        r = ws_sp.max_row + 1
        ws_sp.append(
            [
                row["state"],
                float(row["temp_k"]),
                f"=B{r}-273.15",
                float(row["pressure_pa"]),
                f"=D{r}/100000",
                float(row["enthalpy_j_kg"]),
                f"=F{r}/1000",
                float(row["entropy_j_kg_k"]),
                f"=H{r}/1000",
                float(row["density_kg_m3"]),
                row.get("quality"),
                row.get("phase") or "-",
            ]
        )
    _autofit_excel_columns(ws_sp)

    ws_diag = wb.create_sheet("Diagnostics")
    ws_diag.append(["Category", "Code / Step", "Severity / Backend", "Message"])
    _style_excel_header(ws_diag, 1, 4)
    for w in payload["warnings"]:
        ws_diag.append(["warning", w["code"], w["severity"], w["message"]])
    for a in payload["assumptions"]:
        ws_diag.append(["assumption", a["code"], a.get("source") or "-", a["message"]])
    for tr in payload["calc_trace"]:
        ws_diag.append(["calc_trace", tr["step"], tr.get("backend_used") or "-", tr["message"]])
    _autofit_excel_columns(ws_diag)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
