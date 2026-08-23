from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import CompositionSpec, ComponentFraction, FluidKind, FluidSpec, PropertyBackend, PropertyModelSpec
from whrs_orc.properties.exhaust_properties import ExhaustPropertyProvider


def pure_fluid(component_id: str, fraction: float = 1.0) -> FluidSpec:
    return FluidSpec(
        fluid_id=component_id,
        display_name=component_id,
        kind=FluidKind.EXHAUST_GAS,
        property_model=PropertyModelSpec(backend_id=PropertyBackend.CORRELATION),
        composition=CompositionSpec(components=[ComponentFraction(component_id=component_id, fraction=fraction)]),
    )


class Nasa7Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = ExhaustPropertyProvider()

    def test_correlation_uses_nasa7_source(self) -> None:
        result = self.provider.cp_j_kg_k(pure_fluid("N2"), 773.15, 101325.0)
        self.assertEqual(result.source, "correlation_nasa7")

    def test_nitrogen_cp_matches_known_values(self) -> None:
        low = self.provider.cp_j_kg_k(pure_fluid("N2"), 300.0 + 273.15, 101325.0).value
        high = self.provider.cp_j_kg_k(pure_fluid("N2"), 1500.0 + 273.15, 101325.0).value
        self.assertAlmostEqual(low, 1068.9, delta=1.0)
        self.assertAlmostEqual(high, 1268.4, delta=1.0)
        self.assertGreater(high, low)

    def test_monatomic_argon_constant_cp(self) -> None:
        cp_400 = self.provider.cp_j_kg_k(pure_fluid("Ar"), 400.0 + 273.15, 101325.0).value
        cp_1200 = self.provider.cp_j_kg_k(pure_fluid("Ar"), 1200.0 + 273.15, 101325.0).value
        self.assertAlmostEqual(cp_400, cp_1200, places=3)

    def test_co2_cp_sensible_range(self) -> None:
        cp = self.provider.cp_j_kg_k(pure_fluid("CO2"), 400.0 + 273.15, 101325.0).value
        self.assertGreater(cp, 850.0)
        self.assertLess(cp, 1200.0)


if __name__ == "__main__":
    unittest.main()