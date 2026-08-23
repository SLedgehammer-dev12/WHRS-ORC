from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.solvers.numeric import bounded_root


class NumericSolverTests(unittest.TestCase):
    def test_increasing_function_hits_target(self) -> None:
        x, value = bounded_root(lambda t: 2.0 * t, 0.0, 100.0, 50.0, tolerance=1.0e-9)
        self.assertAlmostEqual(x, 25.0, places=6)
        self.assertAlmostEqual(value, 50.0, places=6)

    def test_decreasing_function_hits_target(self) -> None:
        x, value = bounded_root(lambda t: 3000.0 - 2.0 * t, 0.0, 100.0, 2900.0, tolerance=1.0e-9)
        self.assertAlmostEqual(x, 50.0, places=6)
        self.assertAlmostEqual(value, 2900.0, places=6)

    def test_exact_endpoint_is_returned(self) -> None:
        x, value = bounded_root(lambda t: 2.0 * t, 0.0, 100.0, 200.0, tolerance=1.0e-9)
        self.assertEqual(x, 100.0)
        self.assertEqual(value, 200.0)

    def test_outside_bracket_returns_closest_endpoint(self) -> None:
        x, value = bounded_root(lambda t: 2.0 * t, 10.0, 20.0, 100.0, tolerance=1.0e-9)
        self.assertEqual(x, 20.0)
        self.assertEqual(value, 40.0)

    def test_tolerance_stops_early_with_bounded_residual(self) -> None:
        x, value = bounded_root(lambda t: 3.0 * t, 0.0, 100.0, 100.0, tolerance=1.0e-3)
        self.assertLessEqual(abs(value - 100.0), 1.0e-3)

    def test_reversed_bracket_is_normalized(self) -> None:
        x, value = bounded_root(lambda t: 2.0 * t, 100.0, 0.0, 50.0, tolerance=1.0e-9)
        self.assertAlmostEqual(x, 25.0, places=6)
        self.assertAlmostEqual(value, 50.0, places=6)


if __name__ == "__main__":
    unittest.main()