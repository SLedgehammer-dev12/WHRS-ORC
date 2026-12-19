from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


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

    def test_relative_tolerance_large_target(self) -> None:
        """Relative tolerance should dominate for large targets."""
        # Target = 1e9, rel_tol=1e-6 => effective_tol = 1000
        x, value = bounded_root(lambda t: 1e9 * t, 0.0, 2.0, 1e9, tolerance=1.0, rel_tolerance=1.0e-6)
        self.assertAlmostEqual(x, 1.0, places=3)
        self.assertAlmostEqual(value, 1e9, delta=2000.0)

    def test_absolute_tolerance_small_target(self) -> None:
        """Absolute tolerance should dominate for small targets."""
        # Target = 1e-3, rel_tol=1e-6 => effective_tol = max(1.0, 1e-9) = 1.0
        x, value = bounded_root(lambda t: 2.0 * t, 0.0, 1.0, 1e-3, tolerance=1.0e-6, rel_tolerance=1.0e-6)
        self.assertAlmostEqual(x, 5e-4, places=6)
        self.assertAlmostEqual(value, 1e-3, delta=1.0e-6)

    def test_effective_tolerance_combined(self) -> None:
        """Effective tolerance should be max of absolute and relative."""
        # Target = 1000, abs_tol=1.0, rel_tol=1e-3 => effective = max(1.0, 1.0) = 1.0
        x, value = bounded_root(lambda t: 1000.0 * t, 0.0, 2.0, 1000.0, tolerance=1.0, rel_tolerance=1.0e-3)
        self.assertAlmostEqual(value, 1000.0, delta=1.1)

    def test_bisection_fallback_matches_scipy_precision(self) -> None:
        """Without scipy, bisection should still converge to high bracket precision."""
        with patch("whrs_orc.solvers.numeric.scipy_available", return_value=False):
            x, value = bounded_root(
                lambda t: 2200.0 * (t - 448.15),
                448.15,
                650.0,
                300_000.0,
                tolerance=1.0,
                rel_tolerance=1.0e-6,
            )
        expected_x = 448.15 + 300_000.0 / 2200.0
        self.assertAlmostEqual(x, expected_x, places=9)
        self.assertAlmostEqual(value, 300_000.0, delta=1.0e-6)


if __name__ == "__main__":
    unittest.main()