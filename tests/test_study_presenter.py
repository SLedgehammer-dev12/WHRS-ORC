from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.solvers.study import SensitivitySpec, run_scenarios
from whrs_orc.ui.benchmark_cases import get_benchmark_case
from whrs_orc.ui.study_presenter import (
    SENSITIVITY_PARAM_OPTIONS,
    benchmark_comparison_markdown,
    build_demo_study_definitions,
    build_sensitivity_values,
    scenario_definitions_for_benchmarks,
    sensitivity_markdown,
)


class StudyPresenterTests(unittest.TestCase):
    def test_build_sensitivity_values_spans_range(self) -> None:
        values = build_sensitivity_values(6.0, 14.0, 5)
        self.assertEqual(values[0], 6.0)
        self.assertEqual(values[-1], 14.0)
        self.assertEqual(len(values), 5)
        self.assertEqual(values[2], 10.0)

    def test_build_sensitivity_values_reversed_range(self) -> None:
        values = build_sensitivity_values(14.0, 6.0, 3)
        self.assertEqual(values[0], 6.0)
        self.assertEqual(values[-1], 14.0)

    def test_build_sensitivity_values_requires_steps(self) -> None:
        with self.assertRaises(ValueError):
            build_sensitivity_values(1.0, 2.0, 1)

    def test_benchmark_scenarios_cover_all_cases(self) -> None:
        definitions = scenario_definitions_for_benchmarks()
        self.assertEqual(len(definitions), 3)

    def test_benchmark_comparison_markdown_reference_present(self) -> None:
        reference = get_benchmark_case("balanced_performance")
        markdown = benchmark_comparison_markdown(
            run_study_single(reference.inputs, reference.display_name)
        )
        self.assertIn("Scenario Comparison", markdown)
        self.assertIn(reference.display_name, markdown)

    def test_sensitivity_markdown_table(self) -> None:
        base = get_benchmark_case("balanced_performance").inputs
        spec = SensitivitySpec(
            param_path="eta_orc_gross_target",
            values=[0.16, 0.18, 0.20],
            label="ORC efficiency",
        )
        markdown = sensitivity_markdown(base, spec)
        self.assertIn("Sensitivity Study", markdown)
        self.assertIn("0.16", markdown)

    def test_param_options_point_at_real_fields(self) -> None:
        from dataclasses import fields

        from whrs_orc.solvers.screening_case import ScreeningCaseInputs

        allowed = {f.name for f in fields(ScreeningCaseInputs)}
        for option in SENSITIVITY_PARAM_OPTIONS:
            self.assertIn(option.param_path, allowed)

    def test_demo_study_definitions_exceed_ten(self) -> None:
        definitions = build_demo_study_definitions()
        self.assertGreaterEqual(len(definitions), 10)

    def test_demo_study_all_scenarios_run_without_error(self) -> None:
        definitions = build_demo_study_definitions()
        study = run_scenarios(definitions)
        self.assertEqual(study.status_summary().get("error", 0), 0)
        self.assertEqual(len(study.runs), len(definitions))


def run_study_single(inputs, name):
    from whrs_orc.solvers.study import run_scenarios

    from whrs_orc.solvers.study import ScenarioDefinition

    return run_scenarios([ScenarioDefinition(name=name, inputs=inputs)]).runs[0]


if __name__ == "__main__":
    unittest.main()