from __future__ import annotations

from whrs_orc.solvers.study import STUDY_KPI_KEYS, ComparisonResult, SensitivityResult, StudyKpi, StudyResult


def _kpi_label(kpi: StudyKpi) -> str:
    if kpi.unit_si in {"1", ""}:
        return kpi.display_name
    return f"{kpi.display_name} [{kpi.unit_si}]"


def _escape_cell(value: object) -> str:
    if value is None:
        return "n/a"
    text = str(value)
    return text.replace("|", "\\|")


def study_to_markdown(study: StudyResult) -> str:
    lines = ["# Scenario Study", ""]
    lines.append(f"Scenarios: {len(study.runs)}")
    lines.append("")
    header = ["Scenario", "Status", *[_kpi_label(kpi) for kpi in STUDY_KPI_KEYS]]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join(["---"] * len(header)) + " |")
    for run in study.runs:
        row = [run.name, run.status]
        row.extend(_escape_cell(value) for value in run.kpi_row().values())
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def sensitivity_to_markdown(sensitivity: SensitivityResult) -> str:
    lines = ["# Sensitivity Study", ""]
    lines.append(f"Parameter: `{sensitivity.spec.param_path}`")
    lines.append(f"Label: {sensitivity.spec.label or sensitivity.spec.param_path}")
    lines.append(f"Points: {len(sensitivity.rows)}")
    lines.append("")
    header = ["Param Value", "Status", *[_kpi_label(kpi) for kpi in STUDY_KPI_KEYS]]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join(["---"] * len(header)) + " |")
    for row in sensitivity.rows:
        line = [str(row.param_value), row.run.status]
        line.extend(_escape_cell(value) for value in row.kpi_row().values())
        lines.append("| " + " | ".join(line) + " |")
    return "\n".join(lines) + "\n"


def comparison_to_markdown(comparison: ComparisonResult) -> str:
    lines = ["# Scenario Comparison", ""]
    lines.append(f"Reference: {comparison.reference_name}")
    lines.append(f"Compared: {', '.join(comparison.other_names)}")
    lines.append("")
    for kpi in STUDY_KPI_KEYS:
        cells = comparison.cells[kpi.key]
        header = ["KPI", "Reference", *[f"{name} value" for name in comparison.other_names]]
        lines.append(f"### {_kpi_label(kpi)}")
        lines.append("")
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join(["---"] * len(header)) + " |")
        values = [str(cells[0].reference_value) if cells[0].reference_value is not None else "n/a"]
        values += [str(cell.other_value) if cell.other_value is not None else "n/a" for cell in cells]
        lines.append("| " + " | ".join([kpi.key, *values]) + " |")
        delta_header = ["", "Delta (abs)", *[f"Delta {name}" for name in comparison.other_names]]
        lines.append("| " + " | ".join(delta_header) + " |")
        delta_row = ["", ""]
        delta_row += [
            _delta_text(cell.delta_abs, cell.delta_pct) for cell in cells
        ]
        lines.append("| " + " | ".join(delta_row) + " |")
        lines.append("")
    return "\n".join(lines) + "\n"


def _delta_text(delta_abs: float | None, delta_pct: float | None) -> str:
    if delta_abs is None:
        return "n/a"
    text = f"{delta_abs:.3g}"
    if delta_pct is not None:
        text += f" ({delta_pct:+.2f}%)"
    return text