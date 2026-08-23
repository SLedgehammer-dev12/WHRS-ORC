from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import FluidKind, FluidSpec, ProcessStream, PropertyBackend, PropertyModelSpec, StatePoint
from whrs_orc.equipment.contracts import BoilerConstraints, BoilerMode, WasteHeatBoilerRequest
from whrs_orc.equipment.waste_heat_boiler import solve_waste_heat_boiler
from whrs_orc.ui.qt_plot import build_qt_plot, matplotlib_available, qt_profile_table_text


def c_to_k(temp_c: float) -> float:
    return temp_c + 273.15


def build_boiler_result():
    exhaust = ProcessStream(
        stream_id="exhaust",
        display_name="Exhaust",
        fluid=FluidSpec(
            fluid_id="manual_exhaust",
            display_name="Manual Exhaust",
            kind=FluidKind.EXHAUST_GAS,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.MANUAL, payload={"cp_const_j_kg_k": 1100.0}),
        ),
        mass_flow_kg_s=10.0,
        inlet=StatePoint(tag="g_in", temp_k=c_to_k(500.0), pressure_pa=101325.0),
        outlet=StatePoint(tag="g_out", temp_k=c_to_k(200.0), pressure_pa=101325.0),
    )
    oil = ProcessStream(
        stream_id="oil",
        display_name="Oil",
        fluid=FluidSpec(
            fluid_id="manual_oil",
            display_name="Manual Oil",
            kind=FluidKind.THERMAL_OIL,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.MANUAL, payload={"cp_const_j_kg_k": 2200.0}),
        ),
        mass_flow_kg_s=20.0,
        inlet=StatePoint(tag="o_in", temp_k=c_to_k(175.0), pressure_pa=101325.0),
        outlet=StatePoint(tag="o_out", temp_k=c_to_k(250.0), pressure_pa=101325.0),
    )
    return solve_waste_heat_boiler(
        WasteHeatBoilerRequest(
            equipment_id="boiler",
            mode=BoilerMode.PERFORMANCE,
            exhaust_stream=exhaust,
            oil_stream=oil,
            constraints=BoilerConstraints(stack_min_temp_k=c_to_k(150.0), max_closure_fraction=0.01),
        )
    )


class QtPlotTests(unittest.TestCase):
    def test_text_table_renders_profile_points(self) -> None:
        result = build_boiler_result()
        text = qt_profile_table_text(result)
        self.assertIn("Heat Position", text)
        self.assertIn("500.0", text)
        self.assertEqual(len(text.splitlines()), 23)

    def test_text_table_missing_profile(self) -> None:
        text = qt_profile_table_text(ResultEnvelopeStub())
        self.assertIn("No Q-T profile", text)

    def test_build_qt_plot_returns_figure_when_available(self) -> None:
        if not matplotlib_available():
            self.skipTest("matplotlib not installed")
        figure = build_qt_plot(build_boiler_result())
        self.assertIsNotNone(figure.axes)
        self.assertEqual(len(figure.axes[0].get_lines()), 3)


class ResultEnvelopeStub:
    metadata = {}


if __name__ == "__main__":
    unittest.main()