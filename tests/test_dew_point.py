from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.result_schema import WarningSeverity
from whrs_orc.properties.dew_point import (
    acid_dew_point_k,
    check_stack_dew_risk,
    estimate_so3_volume_ppm,
    water_dew_point_k,
)


def c_to_k(temp_c: float) -> float:
    return temp_c + 273.15


class DewPointTests(unittest.TestCase):
    def test_water_dew_point_at_one_atm_partial_pressure(self) -> None:
        dew_k = water_dew_point_k(101325.0)
        self.assertAlmostEqual(dew_k, c_to_k(100.0), delta=0.5)

    def test_water_dew_point_increases_with_partial_pressure(self) -> None:
        low = water_dew_point_k(5_000.0)
        high = water_dew_point_k(20_000.0)
        self.assertGreater(high, low)

    def test_acid_dew_point_greater_than_water_dew_point(self) -> None:
        p_h2o = 0.10 * 101325.0
        p_so3 = 5.0e-6 * 101325.0
        acid = acid_dew_point_k(p_h2o, p_so3)
        water = water_dew_point_k(p_h2o)
        self.assertGreater(acid, water)

    def test_so3_estimate_uses_default_conversion(self) -> None:
        self.assertAlmostEqual(estimate_so3_volume_ppm(100.0), 5.0)
        self.assertEqual(estimate_so3_volume_ppm(0.0), 0.0)

    def test_water_dew_warning_never_blocks(self) -> None:
        warnings, assumptions = check_stack_dew_risk(
            c_to_k(30.0),
            101325.0,
            y_h2o=0.10,
        )
        self.assertTrue(any(w.code == "VAL-STACK-DEW" for w in warnings))
        self.assertEqual(warnings[0].severity, WarningSeverity.HARD_WARNING)
        self.assertIsNotNone(warnings[0].recommended_action)
        self.assertTrue(any(a.code == "ASM-DEW-H2O" for a in assumptions))

    def test_no_water_composition_skips_water_check(self) -> None:
        warnings, assumptions = check_stack_dew_risk(c_to_k(30.0), 101325.0, y_h2o=None)
        self.assertEqual(warnings, [])
        self.assertTrue(any(a.code == "ASM-DEW-NO-H2O" for a in assumptions))

    def test_acid_dew_gated_behind_sulfur_input(self) -> None:
        warnings_no_sulfur, assumptions_no_sulfur = check_stack_dew_risk(c_to_k(100.0), 101325.0, y_h2o=0.10)
        self.assertEqual(warnings_no_sulfur, [])
        self.assertTrue(any(a.code == "ASM-DEW-NO-SO3" for a in assumptions_no_sulfur))

        warnings_sulfur, assumptions_sulfur = check_stack_dew_risk(
            c_to_k(100.0),
            101325.0,
            y_h2o=0.10,
            fuel_sulfur_ppm=500.0,
        )
        self.assertTrue(any(w.code == "VAL-STACK-DEW" for w in warnings_sulfur))
        self.assertTrue(any(a.code == "ASM-DEW-SO3-EST" for a in assumptions_sulfur))
        self.assertTrue(any(a.code == "ASM-DEW-SO3" for a in assumptions_sulfur))

    def test_high_stack_temp_raises_no_warning(self) -> None:
        warnings, _ = check_stack_dew_risk(c_to_k(180.0), 101325.0, y_h2o=0.10, fuel_sulfur_ppm=500.0)
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()