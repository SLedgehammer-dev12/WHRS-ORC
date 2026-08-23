from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.result_schema import ResultStatus
from whrs_orc.equipment.contracts import OrcScreeningPowerMode, OrcScreeningPowerRequest
from whrs_orc.equipment.orc_screening_power import solve_orc_screening_power


def base_request(**overrides) -> OrcScreeningPowerRequest:
    fields = {
        "equipment_id": "orc_power",
        "mode": OrcScreeningPowerMode.GROSS_POWER_FROM_EFFICIENCY,
        "q_orc_absorbed_w": 1_000_000.0,
        "eta_orc_gross_target": 0.20,
        "q_exhaust_available_w": 3_850_000.0,
    }
    fields.update(overrides)
    return OrcScreeningPowerRequest(**fields)


class OrcScreeningPowerTests(unittest.TestCase):
    def test_zero_parasitics_yield_net_equal_gross(self) -> None:
        result = solve_orc_screening_power(base_request())

        self.assertEqual(result.status, ResultStatus.SUCCESS)
        self.assertAlmostEqual(result.values["gross_electric_power_w"].value_si, 200_000.0)
        self.assertAlmostEqual(result.values["net_electric_power_w"].value_si, 200_000.0)
        self.assertAlmostEqual(result.values["eta_system_net"].value_si, 200_000.0 / 3_850_000.0)
        self.assertTrue(any(a.code == "ASM-ORC-PARASITIC" for a in result.assumptions))
        self.assertTrue(any(a.code == "ASM-ORC-NET" for a in result.assumptions))

    def test_parasitics_subtracted_with_motor_efficiency(self) -> None:
        result = solve_orc_screening_power(
            base_request(
                motor_efficiency=0.90,
                pump_orc_power_w=50_000.0,
                pump_oil_power_w=10_000.0,
                fan_acc_power_w=5_000.0,
                aux_power_w=2_000.0,
            )
        )

        pump_orc_electric = 50_000.0 / 0.90
        expected_net = 200_000.0 - pump_orc_electric - 10_000.0 - 5_000.0 - 2_000.0
        self.assertAlmostEqual(result.values["net_electric_power_w"].value_si, expected_net, places=3)
        self.assertTrue(any(a.code == "ASM-ORC-MOTOR" for a in result.assumptions))

    def test_default_motor_efficiency_applied_when_unspecified(self) -> None:
        result = solve_orc_screening_power(base_request(pump_orc_power_w=10_000.0))

        self.assertAlmostEqual(result.values["net_electric_power_w"].value_si, 200_000.0 - 10_000.0 / 0.92, places=3)

    def test_custom_motor_efficiency_recorded_as_assumption(self) -> None:
        result = solve_orc_screening_power(base_request(motor_efficiency=0.90, pump_orc_power_w=10_000.0))

        self.assertTrue(any(a.code == "ASM-ORC-MOTOR" for a in result.assumptions))
        self.assertAlmostEqual(result.values["net_electric_power_w"].value_si, 200_000.0 - 10_000.0 / 0.90, places=3)

    def test_negative_net_power_warns(self) -> None:
        result = solve_orc_screening_power(base_request(motor_efficiency=0.5, pump_orc_power_w=120_000.0))

        self.assertEqual(result.status, ResultStatus.WARNING)
        self.assertTrue(any(w.code == "VAL-ORC-NET" for w in result.warnings))

    def test_invalid_motor_efficiency_blocks(self) -> None:
        result = solve_orc_screening_power(base_request(motor_efficiency=1.5))

        self.assertEqual(result.status, ResultStatus.BLOCKED)
        self.assertEqual(result.blocked_state.code, "VAL-ORC-010")


if __name__ == "__main__":
    unittest.main()