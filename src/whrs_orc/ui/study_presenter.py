from __future__ import annotations

from dataclasses import dataclass, replace

from whrs_orc.reporting.study_report import comparison_to_markdown, sensitivity_to_markdown, study_to_markdown
from whrs_orc.solvers.screening_case import ScreeningCaseInputs
from whrs_orc.solvers.study import ScenarioDefinition, ScenarioRun, SensitivitySpec, StudyResult, compare_scenarios, run_scenarios, run_sensitivity
from whrs_orc.ui.benchmark_cases import BenchmarkCaseDefinition, get_benchmark_case, list_benchmark_cases


@dataclass(frozen=True, slots=True)
class SensitivityParamOption:
    label: str
    param_path: str
    unit_label: str
    default_min: float
    default_max: float
    default_steps: int


SENSITIVITY_PARAM_OPTIONS: tuple[SensitivityParamOption, ...] = (
    SensitivityParamOption("Egzoz debisi", "exhaust_mass_flow_kg_s", "kg/s", 6.0, 14.0, 5),
    SensitivityParamOption("Egzoz giris sicakligi", "exhaust_inlet_temp_c", "degC", 450.0, 550.0, 5),
    SensitivityParamOption("Yag debisi", "oil_mass_flow_kg_s", "kg/s", 14.0, 26.0, 5),
    SensitivityParamOption("Yag cp", "oil_cp_const_j_kg_k", "J/kg/K", 1800.0, 2600.0, 5),
    SensitivityParamOption("Yag giris sicakligi", "oil_inlet_temp_c", "degC", 150.0, 200.0, 5),
    SensitivityParamOption("ORC brut verim", "eta_orc_gross_target", "1", 0.12, 0.22, 5),
    SensitivityParamOption("Motor verimi", "motor_efficiency", "1", 0.85, 0.98, 4),
)


def build_sensitivity_values(start: float, stop: float, steps: int) -> list[float]:
    if steps < 2:
        raise ValueError("steps must be >= 2")
    if stop < start:
        start, stop = stop, start
    span = stop - start
    return [start + span * (index / (steps - 1)) for index in range(steps)]


def scenario_definitions_for_benchmarks() -> list[ScenarioDefinition]:
    return [ScenarioDefinition(name=case.display_name, inputs=case.inputs) for case in list_benchmark_cases()]


def build_benchmark_study() -> list[ScenarioRun]:
    return run_scenarios(scenario_definitions_for_benchmarks()).runs


def benchmark_comparison_markdown(reference: ScenarioRun) -> str:
    others = [run for run in build_benchmark_study() if run.name != reference.name]
    comparison = compare_scenarios(reference, others)
    return comparison_to_markdown(comparison)


def sensitivity_markdown(base_inputs: ScreeningCaseInputs, spec: SensitivitySpec) -> str:
    result = run_sensitivity(base_inputs, spec)
    return sensitivity_to_markdown(result)


def kpi_table_markdown(runs: list[ScenarioRun]) -> str:
    return study_to_markdown(StudyResult(runs=runs))


def build_demo_study_definitions() -> list[ScenarioDefinition]:
    """A batch of named scenarios covering the benchmarks plus parameter sweeps.

    Returns a grid of >= 10 scenarios (3 benchmarks + exhaust-flow sweep +
    ORC-efficiency sweep + oil-flow sweep) for end-to-end study runs.
    """
    definitions = scenario_definitions_for_benchmarks()
    base = get_benchmark_case("balanced_performance").inputs

    for flow in (8.0, 9.0, 10.0, 11.0, 12.0, 13.0):
        definitions.append(
            ScenarioDefinition(
                name=f"ExhaustFlow {flow:g} kg/s",
                inputs=replace(base, exhaust_mass_flow_kg_s=flow, case_name=f"ExhaustFlow {flow:g}"),
            )
        )
    for eta in (0.12, 0.15, 0.18, 0.21, 0.24):
        definitions.append(
            ScenarioDefinition(
                name=f"ORCeta {eta:.2f}",
                inputs=replace(base, eta_orc_gross_target=eta, case_name=f"ORCeta {eta:.2f}"),
            )
        )
    for oil_flow in (14.0, 17.0, 20.0, 23.0, 26.0):
        definitions.append(
            ScenarioDefinition(
                name=f"OilFlow {oil_flow:g} kg/s",
                inputs=replace(base, oil_mass_flow_kg_s=oil_flow, case_name=f"OilFlow {oil_flow:g}"),
            )
        )
    return definitions