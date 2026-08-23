from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.solvers.screening_case import run_screening_case
from whrs_orc.ui.benchmark_cases import get_benchmark_case


class KnownCaseValidationTests(unittest.TestCase):
    """Deterministic regression pins and hand-calculable physics checks.

    All benchmark cases pin `PropertyBackend.CORRELATION` (NASA-7 exhaust cp),
    so the expected values below are reproducible without any external property
    package. Tolerance is kept tight because the model is deterministic.
    """

    def _run(self, key: str):
        return run_screening_case(get_benchmark_case(key).inputs)

    # --- Hand-calculable physics checks ------------------------------------

    def test_balanced_energy_balance_closes(self) -> None:
        result = self._run("balanced_performance")
        boiler = result.boiler_result
        self.assertAlmostEqual(boiler.values["closure_ratio"].value_si, 0.0, places=6)
        self.assertAlmostEqual(
            boiler.values["q_boiler_transferred_w"].value_si,
            boiler.values["q_exhaust_available_w"].value_si * boiler.values["eta_boiler"].value_si,
            places=3,
        )

    def test_boiler_efficiency_is_transferred_over_available(self) -> None:
        result = self._run("balanced_performance")
        boiler = result.boiler_result
        expected = (
            boiler.values["q_boiler_transferred_w"].value_si
            / boiler.values["q_exhaust_available_w"].value_si
        )
        self.assertAlmostEqual(boiler.values["eta_boiler"].value_si, expected, places=6)

    def test_orc_gross_power_equals_absorbed_heat_times_efficiency(self) -> None:
        result = self._run("balanced_performance")
        power = result.orc_power_result
        expected = result.orc_heat_result.values["q_orc_absorbed_w"].value_si * power.values["eta_orc_gross"].value_si
        self.assertAlmostEqual(power.values["gross_electric_power_w"].value_si, expected, places=3)

    def test_net_power_subtracts_parasitics(self) -> None:
        from dataclasses import replace

        case = get_benchmark_case("balanced_performance")
        case = replace(
            case.inputs,
            motor_efficiency=0.90,
            pump_orc_power_w=12_000.0,
            pump_oil_power_w=8_000.0,
            auto_feed_oil_pump=False,
            fan_acc_power_w=3_000.0,
            aux_power_w=1_000.0,
        )
        result = run_screening_case(case)
        power = result.orc_power_result
        expected_net = power.values["gross_electric_power_w"].value_si - 12_000.0 / 0.90 - 8_000.0 - 3_000.0 - 1_000.0
        self.assertAlmostEqual(power.values["net_electric_power_w"].value_si, expected_net, places=3)
        self.assertLess(power.values["net_electric_power_w"].value_si, power.values["gross_electric_power_w"].value_si)

    # --- Physical invariants -----------------------------------------------

    def test_transferred_heat_never_exceeds_available_heat(self) -> None:
        for definition in [get_benchmark_case(k) for k in ("balanced_performance", "high_recovery_performance", "design_efficiency_target")]:
            with self.subTest(case=definition.key):
                result = run_screening_case(definition.inputs)
                boiler = result.boiler_result
                self.assertLessEqual(
                    boiler.values["q_boiler_transferred_w"].value_si,
                    boiler.values["q_exhaust_available_w"].value_si * (1.0 + 1e-9),
                )
                self.assertLessEqual(boiler.values["eta_boiler"].value_si, 1.0)
                self.assertGreater(boiler.values["min_delta_t_k"].value_si, 0.0)

    # --- Regression pins ---------------------------------------------------

    def test_balanced_performance_regression_pins(self) -> None:
        result = self._run("balanced_performance")
        boiler = result.boiler_result
        power = result.orc_power_result
        self.assertAlmostEqual(boiler.values["q_exhaust_available_w"].value_si, 3943768.660391, delta=1.0)
        self.assertAlmostEqual(boiler.values["q_boiler_transferred_w"].value_si, 3399649.771179, delta=1.0)
        self.assertAlmostEqual(boiler.values["eta_boiler"].value_si, 0.862031, delta=1e-5)
        self.assertAlmostEqual(power.values["gross_electric_power_w"].value_si, 252000.0, delta=0.5)
        self.assertAlmostEqual(power.values["eta_system_net"].value_si, 0.063898, delta=1e-5)
        self.assertEqual(result.boiler_result.status.value, "success")

    def test_design_efficiency_target_regression_pins(self) -> None:
        result = self._run("design_efficiency_target")
        boiler = result.boiler_result
        self.assertAlmostEqual(boiler.values["eta_boiler"].value_si, 0.50, places=6)
        self.assertAlmostEqual(boiler.values["q_boiler_transferred_w"].value_si, 1971884.330195, delta=1.0)

    def test_high_recovery_reports_warning_not_blocked(self) -> None:
        result = self._run("high_recovery_performance")
        self.assertEqual(result.boiler_result.status.value, "warning")
        self.assertFalse(result.boiler_result.blocked_state.blocked)


if __name__ == "__main__":
    unittest.main()