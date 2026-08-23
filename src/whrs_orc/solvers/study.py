from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any

from whrs_orc.domain.result_schema import ResultEnvelope, ResultStatus
from whrs_orc.solvers.screening_case import ScreeningCaseInputs, ScreeningCaseResult, run_screening_case


@dataclass(frozen=True, slots=True)
class StudyKpi:
    key: str
    display_name: str
    unit_si: str
    envelope: str


STUDY_KPI_KEYS: tuple[StudyKpi, ...] = (
    StudyKpi("q_exhaust_available_w", "Exhaust Available Heat", "W", "boiler"),
    StudyKpi("q_boiler_transferred_w", "Boiler Transferred Heat", "W", "boiler"),
    StudyKpi("eta_boiler", "Boiler Efficiency", "1", "boiler"),
    StudyKpi("ua_total_w_k", "Boiler UA", "W/K", "boiler"),
    StudyKpi("internal_pinch_k", "Internal Pinch", "K", "boiler"),
    StudyKpi("q_orc_absorbed_w", "ORC Absorbed Heat", "W", "orc_heat"),
    StudyKpi("gross_electric_power_w", "Gross Electric Power", "W", "orc_power"),
    StudyKpi("net_electric_power_w", "Net Electric Power", "W", "orc_power"),
    StudyKpi("total_parasitic_electric_power_w", "Total Parasitic Power", "W", "orc_power"),
    StudyKpi("eta_system_gross", "System Efficiency (Gross)", "1", "orc_power"),
    StudyKpi("eta_system_net", "System Efficiency (Net)", "1", "orc_power"),
)


@dataclass(slots=True)
class ScenarioDefinition:
    name: str
    inputs: ScreeningCaseInputs


@dataclass(slots=True)
class ScenarioRun:
    name: str
    inputs: ScreeningCaseInputs
    result: ScreeningCaseResult | None
    error: str | None = None

    @property
    def status(self) -> str:
        if self.error is not None:
            return ResultStatus.ERROR.value
        if self.result is None:
            return ResultStatus.ERROR.value
        envelopes = [
            self.result.boiler_result,
            self.result.loop_result,
            self.result.orc_heat_result,
            self.result.orc_power_result,
        ]
        if any(envelope is not None and envelope.status is ResultStatus.BLOCKED for envelope in envelopes):
            return ResultStatus.BLOCKED.value
        if any(envelope is not None and envelope.status is ResultStatus.ERROR for envelope in envelopes):
            return ResultStatus.ERROR.value
        if any(envelope is not None and envelope.status is ResultStatus.WARNING for envelope in envelopes):
            return ResultStatus.WARNING.value
        return ResultStatus.SUCCESS.value

    def kpi(self, key: str) -> float | None:
        if self.result is None:
            return None
        for kpi in STUDY_KPI_KEYS:
            if kpi.key == key:
                envelope = _envelope_for(self.result, kpi.envelope)
                if envelope is None:
                    return None
                metric = envelope.values.get(key)
                return None if metric is None else metric.value_si
        raise KeyError(f"Unknown study KPI `{key}`.")

    def kpi_row(self) -> dict[str, float | None]:
        return {kpi.key: self.kpi(kpi.key) for kpi in STUDY_KPI_KEYS}


def _envelope_for(result: ScreeningCaseResult, envelope: str) -> ResultEnvelope | None:
    if envelope == "boiler":
        return result.boiler_result
    if envelope == "orc_heat":
        return result.orc_heat_result
    if envelope == "orc_power":
        return result.orc_power_result
    raise KeyError(f"Unknown envelope `{envelope}`.")


@dataclass(slots=True)
class StudyResult:
    runs: list[ScenarioRun]

    def kpi_rows(self) -> list[dict[str, float | None]]:
        return [run.kpi_row() for run in self.runs]

    def status_summary(self) -> dict[str, int]:
        summary = {status.value: 0 for status in ResultStatus}
        for run in self.runs:
            summary[run.status] = summary.get(run.status, 0) + 1
        return summary

    def run(self, name: str) -> ScenarioRun:
        for run in self.runs:
            if run.name == name:
                return run
        raise KeyError(f"Unknown scenario `{name}`.")


def _run_safe(name: str, inputs: ScreeningCaseInputs) -> ScenarioRun:
    try:
        return ScenarioRun(name=name, inputs=inputs, result=run_screening_case(inputs))
    except Exception as exc:  # noqa: BLE001 - study must survive one failing point
        return ScenarioRun(name=name, inputs=inputs, result=None, error=str(exc))


def run_scenarios(definitions: list[ScenarioDefinition]) -> StudyResult:
    return StudyResult(runs=[_run_safe(definition.name, definition.inputs) for definition in definitions])


@dataclass(frozen=True, slots=True)
class SensitivitySpec:
    param_path: str
    values: list[Any]
    label: str | None = None


@dataclass(slots=True)
class SensitivityRow:
    param_value: Any
    run: ScenarioRun

    def kpi(self, key: str) -> float | None:
        return self.run.kpi(key)

    def kpi_row(self) -> dict[str, float | None]:
        return {kpi.key: self.kpi(kpi.key) for kpi in STUDY_KPI_KEYS}


@dataclass(slots=True)
class SensitivityResult:
    base_inputs: ScreeningCaseInputs
    spec: SensitivitySpec
    rows: list[SensitivityRow]

    def kpi_rows(self) -> list[dict[str, float | None]]:
        return [row.kpi_row() for row in self.rows]


def run_sensitivity(base_inputs: ScreeningCaseInputs, spec: SensitivitySpec) -> SensitivityResult:
    rows: list[SensitivityRow] = []
    for value in spec.values:
        varied = _apply_param_path(base_inputs, spec.param_path, value)
        run = _run_safe(f"{spec.label or spec.param_path}={value}", varied)
        rows.append(SensitivityRow(param_value=value, run=run))
    return SensitivityResult(base_inputs=base_inputs, spec=spec, rows=rows)


def _apply_param_path(inputs: ScreeningCaseInputs, param_path: str, value: Any) -> ScreeningCaseInputs:
    parts = param_path.split(".")
    current = inputs
    if len(parts) > 1:
        raise ValueError("Only top-level ScreeningCaseInputs fields are supported for now.")
    field_name = parts[0]
    allowed = {f.name for f in fields(inputs)}
    if field_name not in allowed:
        raise ValueError(f"Unknown ScreeningCaseInputs field `{field_name}`.")
    return replace(inputs, **{field_name: value})


@dataclass(frozen=True, slots=True)
class ComparisonCell:
    kpi_key: str
    reference_value: float | None
    other_value: float | None
    delta_abs: float | None
    delta_pct: float | None

    @classmethod
    def build(cls, key: str, reference: float | None, other: float | None) -> "ComparisonCell":
        delta_abs = None
        delta_pct = None
        if reference is not None and other is not None:
            delta_abs = other - reference
            if abs(reference) > 0.0:
                delta_pct = (delta_abs / reference) * 100.0
        return cls(
            kpi_key=key,
            reference_value=reference,
            other_value=other,
            delta_abs=delta_abs,
            delta_pct=delta_pct,
        )


@dataclass(slots=True)
class ComparisonResult:
    reference_name: str
    other_names: list[str]
    cells: dict[str, list[ComparisonCell]]

    def cell(self, kpi_key: str, other_name: str) -> ComparisonCell:
        return self.cells[kpi_key][self.other_names.index(other_name)]


def compare_scenarios(reference: ScenarioRun, others: list[ScenarioRun]) -> ComparisonResult:
    reference_row = reference.kpi_row()
    cells: dict[str, list[ComparisonCell]] = {}
    for kpi in STUDY_KPI_KEYS:
        cells[kpi.key] = [
            ComparisonCell.build(kpi.key, reference_row[kpi.key], other.kpi_row()[kpi.key]) for other in others
        ]
    return ComparisonResult(
        reference_name=reference.name,
        other_names=[other.name for other in others],
        cells=cells,
    )