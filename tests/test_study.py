from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.reporting.study_report import comparison_to_markdown, sensitivity_to_markdown, study_to_markdown
from whrs_orc.solvers.screening_case import ScreeningCaseInputs
from whrs_orc.solvers.study import (
    STUDY_KPI_KEYS,
    ScenarioDefinition,
    SensitivitySpec,
    compare_scenarios,
    run_scenarios,
    run_sensitivity,
)
from whrs_orc.ui.benchmark_cases import get_benchmark_case


class StudyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = get_benchmark_case("balanced_performance").inputs

    def test_run_scenarios_collects_runs(self) -> None:
        study = run_scenarios(
            [
                ScenarioDefinition(name="A", inputs=self.base),
                ScenarioDefinition(name="B", inputs=replace_cp(self.base, 2300.0)),
            ]
        )
        self.assertEqual(len(study.runs), 2)
        self.assertEqual(study.runs[0].status, "success")
        self.assertEqual(study.status_summary()["success"], 2)

    def test_kpi_extraction_net_power(self) -> None:
        run = run_scenarios([ScenarioDefinition(name="A", inputs=self.base)]).run("A")
        net = run.kpi("net_electric_power_w")
        self.assertIsNotNone(net)
        self.assertGreater(net, 0.0)

    def test_kpi_unknown_key_raises(self) -> None:
        run = run_scenarios([ScenarioDefinition(name="A", inputs=self.base)]).run("A")
        with self.assertRaises(KeyError):
            run.kpi("not_a_kpi")

    def test_sensitivity_sweep_varies_eta(self) -> None:
        spec = SensitivitySpec(
            param_path="eta_orc_gross_target",
            values=[0.15, 0.18, 0.20],
            label="ORC efficiency",
        )
        result = run_sensitivity(self.base, spec)
        self.assertEqual(len(result.rows), 3)
        etas = [row.param_value for row in result.rows]
        self.assertEqual(etas, [0.15, 0.18, 0.20])
        net_values = [row.kpi("net_electric_power_w") for row in result.rows]
        self.assertTrue(all(v is not None for v in net_values))
        self.assertGreater(net_values[2], net_values[0])

    def test_sensitivity_bad_param_path_raises(self) -> None:
        spec = SensitivitySpec(param_path="does_not_exist", values=[1.0])
        with self.assertRaises(ValueError):
            run_sensitivity(self.base, spec)

    def test_sensitivity_error_point_is_collected_not_raised(self) -> None:
        from dataclasses import replace

        from whrs_orc.equipment.contracts import BoilerMode

        base = replace(self.base, boiler_mode=BoilerMode.DESIGN)
        spec = SensitivitySpec(param_path="boiler_design_target_si", values=[0.5])
        result = run_sensitivity(base, spec)
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0].run.status, "error")
        self.assertIsNotNone(result.rows[0].run.error)

    def test_comparison_deltas(self) -> None:
        study = run_scenarios(
            [
                ScenarioDefinition(name="Ref", inputs=self.base),
                ScenarioDefinition(name="Hotter", inputs=replace_cp(self.base, 2300.0)),
            ]
        )
        comparison = compare_scenarios(study.run("Ref"), [study.run("Hotter")])
        cell = comparison.cell("net_electric_power_w", "Hotter")
        self.assertIsNotNone(cell.delta_abs)
        self.assertIsNotNone(cell.delta_pct)

    def test_markdown_exports_are_nonempty(self) -> None:
        study = run_scenarios([ScenarioDefinition(name="A", inputs=self.base)])
        md = study_to_markdown(study)
        self.assertIn("Scenario Study", md)
        self.assertIn("A", md)

        spec = SensitivitySpec(param_path="exhaust_mass_flow_kg_s", values=[9.0, 10.0], label="Flow")
        sensitivity = run_sensitivity(self.base, spec)
        smd = sensitivity_to_markdown(sensitivity)
        self.assertIn("Sensitivity Study", smd)

        comparison = compare_scenarios(study.run("A"), [study.run("A")])
        cmd = comparison_to_markdown(comparison)
        self.assertIn("Scenario Comparison", cmd)

    def test_study_kpi_keys_are_defined(self) -> None:
        keys = {kpi.key for kpi in STUDY_KPI_KEYS}
        self.assertIn("net_electric_power_w", keys)
        self.assertIn("q_exhaust_available_w", keys)


def replace_cp(inputs: ScreeningCaseInputs, cp: float) -> ScreeningCaseInputs:
    from dataclasses import replace

    return replace(inputs, oil_cp_const_j_kg_k=cp)


if __name__ == "__main__":
    unittest.main()